"""Supplier portal by magic link (USP #10).

Suppliers and hotels answer side conversations by email today, and an agent copies
each reply into OpsDesk by hand ("Log a reply received"). A magic link removes that
step: the agent copies a link for one recipient of one side conversation, and that
person can, without an account:

- read the conversation (only that thread: no agency name, no ticket, no other threads);
- reply in their own words, or in one click: **Confirmed** (with the confirmation
  number), **Cannot honour** (with the reason) or **Need more time** (with a time).

The answer lands in the thread as that recipient's reply, the ticket's owner is
alerted, and a confirmation also marks an unconfirmed booking confirmed and tells the
agency. The link is signed, expires in 7 days, works only while the person is still a
recipient, and the agent can revoke it (which also revokes every earlier link).
"""

import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Booking, SideThread, SideThreadMessage, SideThreadParticipant, Ticket
from app.db.session import utcnow
from app.platform import alerts
from app.tickets import side_threads
from app.tickets.timeline import add_event

LINK_TTL = timedelta(days=7)
ACTIONS = ("reply", "confirmed", "cannot_honour", "more_time")
UNCONFIRMED = ("on request", "on_request", "pending")
PORTAL_KINDS = ("supplier", "hotel")


class PortalError(ValueError):
    pass


def _sig(payload: str) -> str:
    mac = hmac.new(get_settings().jwt_secret.encode(), f"supplier:{payload}".encode(), hashlib.sha256).digest()[:18]
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make_link(p: SideThreadParticipant, now: datetime | None = None) -> tuple[str, datetime]:
    expires = (now or utcnow()) + LINK_TTL
    payload = f"{p.id}.{p.portal_version}.{int(expires.timestamp())}"
    return f"{payload}.{_sig(payload)}", expires


@dataclass(frozen=True)
class LinkClaim:
    participant_id: int
    version: int


def read_link(token: str, now: datetime | None = None) -> LinkClaim | None:
    parts = token.split(".")
    if len(parts) != 4 or not all(x.isdigit() for x in parts[:3]):
        return None
    payload = ".".join(parts[:3])
    if not hmac.compare_digest(parts[3], _sig(payload)):
        return None
    if int(parts[2]) < (now or utcnow()).timestamp():
        return None
    return LinkClaim(int(parts[0]), int(parts[1]))


def resolve(db: Session, token: str) -> tuple[SideThreadParticipant, SideThread, Ticket]:
    """The recipient, thread and ticket a link is for, or PortalError (forged, expired, revoked, removed)."""
    claim = read_link(token)
    p = db.get(SideThreadParticipant, claim.participant_id) if claim else None
    if claim is None or p is None or p.portal_version != claim.version:
        raise PortalError("This link is invalid, has expired or was withdrawn. Ask TBO for a new one.")
    thread = db.get(SideThread, p.thread_id)
    ticket = db.get(Ticket, thread.ticket_id) if thread else None
    if thread is None or ticket is None:
        raise PortalError("This conversation no longer exists.")
    return p, thread, ticket


def view(p: SideThreadParticipant, thread: SideThread, t: Ticket) -> dict[str, Any]:
    return {
        "you": {"name": p.name, "kind": p.kind},
        "subject": thread.subject,
        "status": thread.status,
        "closed": t.status == "closed",
        "booking": {"tboh": t.tboh, "hotel_name": t.hotel_name, "check_in": t.check_in, "hotel_tz": t.hotel_tz},
        "messages": [
            {"at": m.at, "from": "TBO Ops Desk" if m.direction == "outbound" else m.author_label,
             "mine": m.direction == "inbound" and (m.from_email or "").lower() == p.email.lower(), "body": m.body}
            for m in thread.messages
        ],
    }


def compose(action: str, body: str, confirmation_number: str | None, until: str | None) -> tuple[str, str]:
    """(message body, one-line summary) for an answer. Pure."""
    body = (body or "").strip()
    if action == "confirmed":
        number = (confirmation_number or "").strip()
        if not number:
            raise PortalError("Give the confirmation number")
        text = f"CONFIRMED. Confirmation number: {number}" + (f"\n\n{body}" if body else "")
        return text, f"confirmed (confirmation number {number})"
    if action == "cannot_honour":
        if not body:
            raise PortalError("Say why the booking cannot be honoured")
        return f"CANNOT HONOUR THIS BOOKING.\n\n{body}", "cannot honour the booking"
    if action == "more_time":
        when = (until or "").strip()
        if not when:
            raise PortalError("Say when you expect to answer")
        return f"NEED MORE TIME: answer expected by {when}" + (f"\n\n{body}" if body else ""), f"needs more time (until {when})"
    if action == "reply":
        if not body:
            raise PortalError("Write a reply")
        return body, "replied"
    raise PortalError("Unknown action")


def answer(
    db: Session, p: SideThreadParticipant, thread: SideThread, t: Ticket, *, action: str, body: str,
    confirmation_number: str | None = None, until: str | None = None,
) -> SideThreadMessage:
    if t.status == "closed":
        raise PortalError("This request is closed.")
    text, summary = compose(action, body, confirmation_number, until)
    now = utcnow()
    msg = SideThreadMessage(
        agency_id=thread.agency_id, thread_id=thread.id, direction="inbound", author_id=None,
        author_label=p.name, from_email=p.email, recipients=[], body=text, at=now, via="portal",
    )
    db.add(msg)
    thread.updated_at = now
    if thread.status == "closed":
        thread.status = "open"
    side_threads.supplier_answered(db, t, p.name)
    add_event(
        db, t, "side_reply", f"{p.name} {summary} on “{thread.subject}” (supplier portal)",
        actor_label=f"{p.name} (supplier portal)", data={"thread_id": thread.id, "from": p.email, "action": action},
        at=now,
    )
    alerts.alert(
        db, user_id=t.assignee_id, ticket=t, kind="supplier_reply",
        text_=f"{p.name} {summary}: {alerts.snippet(text)}", actor_label=p.name,
    )
    if action == "confirmed" and t.tboh:
        b = db.get(Booking, t.tboh)
        if b is not None and (b.status or "").lower() in UNCONFIRMED:
            b.status = "confirmed"
            add_event(
                db, t, "booking_confirmed",
                f"The hotel's supplier confirmed booking {t.tboh} (confirmation number {(confirmation_number or '').strip()})",
                actor_label=p.name, public=True, at=now,
            )
    return msg
