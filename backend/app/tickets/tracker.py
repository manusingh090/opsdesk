"""Self-service tracker (USP #6): agencies check a booking or refund themselves.

"Where is my refund?" is the commonest ticket and the easiest to avoid: the answer is
already in the booking system. The tracker shows it in plain words:

- the booking's state and, after a cancellation, the refund's four stages (requested,
  claimed from the supplier, approved, credited) with the expected date and whether it
  is late;
- advice: when the refund is on track or a case is already open, the agency is told it
  does not need to raise a ticket; when it is late and nobody is on it, it is told to;
- a read-only link the agency can send its traveller (signed, expires in 14 days). It
  hides the amount (agencies sell at their own price), the supplier and the cases.

Every agency lookup is counted, so the lead can see how many "any update?" tickets the
tracker saved: a lookup with no ticket on that booking from that agency within a day.
When the booking system moves a refund on, each open ticket on that booking gets the
update too, and a refund a day past its expected date opens a proactive case.
"""

import base64
import hashlib
import hmac
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import ACTIVE_STATUSES, Booking, Comment, Ticket, TrackerLookup
from app.db.session import utcnow
from app.mail import outbox
from app.tickets.money import fmt
from app.tickets.timeline import add_event

STAGES: list[tuple[str, str]] = [
    ("requested", "Refund requested"),
    ("with_supplier", "Claimed from the supplier"),
    ("approved", "Supplier approved"),
    ("credited", "Credited to your wallet"),
]
STAGE_KEYS = [k for k, _ in STAGES]
IN_PROGRESS = tuple(STAGE_KEYS[:-1])
LINK_TTL = timedelta(days=14)
DEFLECTION_WINDOW = timedelta(hours=24)
BOOKING_LABEL = {
    "confirmed": "Confirmed",
    "on request": "Waiting for the hotel to confirm",
    "on_request": "Waiting for the hotel to confirm",
    "pending": "Waiting for the hotel to confirm",
    "cancelled": "Cancelled",
    "supplier_cancelled": "Cancelled by the supplier",
}
DESK = "TBO Ops Desk"


def _days(td: timedelta) -> str:
    d = td.total_seconds() / 86400
    if d < 1:
        return f"{max(td.total_seconds() / 3600, 1):.0f}h"
    return f"{d:.0f} day{'s' if round(d) != 1 else ''}"


def refund_view(b: Booking, now: datetime) -> dict[str, Any] | None:
    """Pure: the refund's stages, expected date and lateness (None when there is no refund)."""
    if b.refund_status not in STAGE_KEYS:
        return None
    reached = STAGE_KEYS.index(b.refund_status)
    steps = [
        {"key": k, "label": label, "done": i <= reached, "current": i == reached, "at": getattr(b, f"refund_{k}_at")}
        for i, (k, label) in enumerate(STAGES)
    ]
    credited = b.refund_status == "credited"
    late = not credited and b.refund_eta is not None and now > b.refund_eta
    return {
        "status": b.refund_status,
        "label": dict(STAGES)[b.refund_status],
        "amount": b.refund_amount,
        "currency": b.currency,
        "eta": b.refund_eta,
        "late": late,
        "late_by": _days(now - b.refund_eta) if late and b.refund_eta else None,
        "steps": steps,
    }


def advice(b: Booking, refund: dict[str, Any] | None, open_cases: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    """Pure: does the agency need to raise a ticket, and what to tell it."""
    if open_cases:
        c = open_cases[0]
        return {"needs_ticket": False, "tone": "info",
                "text": f"Case #{c['id']} is already open on this booking. Add to it instead of raising a new ticket; updates appear there."}
    if refund:
        if refund["status"] == "credited":
            return {"needs_ticket": False, "tone": "ok", "text": "The refund has been credited to your wallet. Nothing more to do."}
        if refund["late"]:
            return {"needs_ticket": True, "tone": "bad",
                    "text": f"This refund is {refund['late_by']} past its expected date. Raise a ticket and we will chase it with the supplier."}
        eta = f" by {refund['eta']:%a %d %b}" if refund["eta"] else ""
        return {"needs_ticket": False, "tone": "ok",
                "text": f"On track: {refund['label'].lower()}, expected in your wallet{eta}. You don't need to raise a ticket; this page updates as it moves."}
    status = (b.status or "").lower()
    if status in ("on request", "on_request", "pending"):
        return {"needs_ticket": False, "tone": "info",
                "text": "Waiting for the hotel's confirmation. If it is still unconfirmed 24 hours before check-in, OpsDesk opens a case for you automatically."}
    if status == "supplier_cancelled":
        return {"needs_ticket": True, "tone": "bad", "text": "The supplier cancelled this booking. Raise a ticket if we haven't contacted you yet."}
    if status == "cancelled":
        return {"needs_ticket": False, "tone": "info", "text": "Cancelled. No refund is due on this booking."}
    if b.check_in and b.check_in < now:
        return {"needs_ticket": False, "tone": "info", "text": "This stay has started or finished. Raise a ticket only if something went wrong."}
    return {"needs_ticket": False, "tone": "ok", "text": "Confirmed with the hotel. Nothing is pending."}


def open_cases(db: Session, tboh: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Ticket).where(Ticket.tboh == tboh, Ticket.status.in_(ACTIVE_STATUSES)).order_by(Ticket.created_at.desc())
    ).all()
    return [{"id": t.id, "title": t.title, "status": t.status, "updated_at": t.updated_at} for t in rows]


def track(db: Session, b: Booking, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    refund = refund_view(b, now)
    cases = open_cases(db, b.tboh)
    return {
        "tboh": b.tboh, "agency_id": b.agency_id, "hotel_name": b.hotel_name, "city": b.city,
        "supplier_name": b.supplier_name, "check_in": b.check_in, "lcd": b.lcd, "hotel_tz": b.hotel_tz,
        "status": b.status, "status_label": BOOKING_LABEL.get((b.status or "").lower(), (b.status or "").capitalize()),
        "refund": refund, "open_cases": cases, "advice": advice(b, refund, cases, now),
    }


def public_view(b: Booking, agency_name: str | None, now: datetime | None = None) -> dict[str, Any]:
    """What a traveller sees: no amount, supplier, cases or internal detail."""
    now = now or utcnow()
    refund = refund_view(b, now)
    if refund:
        refund = {k: v for k, v in refund.items() if k not in ("amount", "currency")}
        refund["steps"] = [  # the traveller has no wallet with TBO; the agency does
            {**s, "label": "Refunded to your travel agency"} if s["key"] == "credited" else s for s in refund["steps"]
        ]
    return {
        "tboh": b.tboh, "hotel_name": b.hotel_name, "city": b.city, "check_in": b.check_in, "hotel_tz": b.hotel_tz,
        "status_label": BOOKING_LABEL.get((b.status or "").lower(), (b.status or "").capitalize()),
        "refund": refund, "shared_by": agency_name,
    }


# ---------------- share links ----------------


def _sig(payload: str) -> str:
    key = get_settings().jwt_secret.encode()
    mac = hmac.new(key, f"tracker:{payload}".encode(), hashlib.sha256).digest()[:18]
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make_link(tboh: str, now: datetime | None = None) -> tuple[str, datetime]:
    expires = (now or utcnow()) + LINK_TTL
    payload = f"{tboh}.{int(expires.timestamp())}"
    return f"{payload}.{_sig(payload)}", expires


def read_link(token: str, now: datetime | None = None) -> str | None:
    """The TBOH a link is for, or None when it is forged, malformed or expired."""
    parts = token.split(".")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    payload = f"{parts[0]}.{parts[1]}"
    if not hmac.compare_digest(parts[2], _sig(payload)):
        return None
    if int(parts[1]) < (now or utcnow()).timestamp():
        return None
    return parts[0]


# ---------------- lookups and deflection ----------------


def record(db: Session, b: Booking, source: str) -> None:
    db.add(TrackerLookup(agency_id=b.agency_id, tboh=b.tboh, source=source, at=utcnow()))


def deflection(lookups: list[tuple[int, str, datetime]], tickets: list[tuple[int, str, datetime]]) -> dict[str, int]:
    """Pure: of the agency lookups, how many were followed by no ticket on that booking within a day."""
    by_key: dict[tuple[int, str], list[datetime]] = {}
    for agency, tboh, at in tickets:
        by_key.setdefault((agency, tboh), []).append(at)
    avoided = sum(
        1 for agency, tboh, at in lookups
        if not any(at <= t <= at + DEFLECTION_WINDOW for t in by_key.get((agency, tboh), []))
    )
    return {"lookups": len(lookups), "avoided": avoided, "became_tickets": len(lookups) - avoided}


def stats(db: Session, days: int, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    since = now - timedelta(days=days)
    rows = db.execute(select(TrackerLookup.agency_id, TrackerLookup.tboh, TrackerLookup.at, TrackerLookup.source).where(TrackerLookup.at >= since)).all()
    agency = [(a, tb, at) for a, tb, at, src in rows if src != "link"]
    tickets = db.execute(
        select(Ticket.agency_id, Ticket.tboh, Ticket.created_at).where(Ticket.created_at >= since, Ticket.tboh.is_not(None))
    ).all()
    out = deflection(agency, [(a, tb, at) for a, tb, at in tickets if tb is not None])
    out["traveller_views"] = sum(1 for *_x, src in rows if src == "link")
    out["days"] = days
    return out


# ---------------- refund moves (booking system events) ----------------


def _money(amount: float | None, currency: str | None) -> str:
    return "the refund" if amount is None else fmt(amount, currency)


def advance(db: Session, b: Booking, stage: str, *, eta: datetime | None = None) -> int:
    """The booking system moved the refund to ``stage``. Tells each open ticket on the booking; returns how many."""
    if stage not in STAGE_KEYS:
        raise ValueError("Unknown refund stage")
    now = utcnow()
    reached = STAGE_KEYS.index(stage)
    for k in STAGE_KEYS[: reached + 1]:
        if getattr(b, f"refund_{k}_at") is None:
            setattr(b, f"refund_{k}_at", now)
    for k in STAGE_KEYS[reached + 1:]:
        setattr(b, f"refund_{k}_at", None)
    b.refund_status = stage
    if eta is not None:
        b.refund_eta = eta
    if b.refund_amount is None:
        b.refund_amount = b.amount
    label = dict(STAGES)[stage]
    if stage == "credited":
        body = f"Good news: {_money(b.refund_amount, b.currency)} for booking {b.tboh} has been credited to your wallet."
    else:
        when = f" It is expected in your wallet by {b.refund_eta:%a %d %b}." if b.refund_eta else ""
        body = f"Refund update for booking {b.tboh}: {label.lower()}.{when}"
    told = 0
    for t in db.scalars(select(Ticket).where(Ticket.tboh == b.tboh, Ticket.status.in_(ACTIVE_STATUSES))):
        c = Comment(agency_id=t.agency_id, ticket_id=t.id, author_id=None, author_label=DESK,
                    visibility="external", body=body, created_at=now)
        db.add(c)
        db.flush()
        outbox.queue_reply(db, t, c)
        add_event(db, t, "refund", f"Booking system: refund {label.lower()}", actor_label="Booking system", public=True,
                  data={"stage": stage})
        told += 1
    return told
