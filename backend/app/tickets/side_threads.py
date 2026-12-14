"""Side conversations with suppliers, hotels and agencies (Problem 3).

Today's ticketing tool ties side-conversation recipients to the ticket's group, so
a transfer silently changes who gets the next message. Here the recipient list is
owned by the thread:

* it is set explicitly when the thread starts and changed only by an explicit edit;
* transfers, reroutes and escalations never touch it, and the timeline says so;
* every outbound message stores a snapshot of exactly who it was delivered to.

Delivery is a mock outbox: nothing leaves the system. Suppliers and hotels answer
through the no-login supplier portal (supplier_portal.py), or an agent logs a reply
received another way (production would also parse the reply-to mailbox).
"""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import SideThread, SideThreadMessage, SideThreadParticipant, Ticket, User
from app.db.session import utcnow
from app.tickets.timeline import add_event

MAX_RECIPIENTS = 10
RECIPIENT_KINDS = ("supplier", "hotel", "agency", "internal")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ThreadError(ValueError):
    pass


@dataclass(frozen=True)
class Recipient:
    name: str
    email: str
    kind: str

    def label(self) -> str:
        return f"{self.name} <{self.email}>"

    def as_dict(self) -> dict[str, str]:
        return {"name": self.name, "email": self.email, "kind": self.kind}


def normalize_recipients(raw: list[Recipient]) -> list[Recipient]:
    """Validate, trim and de-duplicate (by email, case-insensitive). Keeps the given order."""
    seen: set[str] = set()
    out: list[Recipient] = []
    for r in raw:
        email = r.email.strip().lower()
        name = r.name.strip() or email
        if not _EMAIL.match(email):
            raise ThreadError(f"Not a valid email address: {r.email!r}")
        if r.kind not in RECIPIENT_KINDS:
            raise ThreadError(f"Unknown recipient type: {r.kind!r}")
        if email in seen:
            continue
        seen.add(email)
        out.append(Recipient(name[:200], email, r.kind))
    if not out:
        raise ThreadError("A side conversation needs at least one recipient")
    if len(out) > MAX_RECIPIENTS:
        raise ThreadError(f"At most {MAX_RECIPIENTS} recipients")
    return out


def recipient_diff(before: list[Recipient], after: list[Recipient]) -> tuple[list[Recipient], list[Recipient]]:
    """(added, removed), compared by email."""
    b = {r.email for r in before}
    a = {r.email for r in after}
    return [r for r in after if r.email not in b], [r for r in before if r.email not in a]


def _current(thread: SideThread) -> list[Recipient]:
    return [Recipient(p.name, p.email, p.kind) for p in thread.participants]


def _names(recipients: list[Recipient]) -> str:
    return ", ".join(r.name for r in recipients)


def get_thread(db: Session, ticket: Ticket, thread_id: int) -> SideThread:
    thread = db.scalar(
        select(SideThread)
        .options(selectinload(SideThread.participants), selectinload(SideThread.messages))
        .where(SideThread.id == thread_id, SideThread.ticket_id == ticket.id)
    )
    if thread is None:
        raise LookupError("Side conversation not found")
    return thread


def threads_for(db: Session, ticket_id: int) -> list[SideThread]:
    return list(
        db.scalars(
            select(SideThread)
            .options(selectinload(SideThread.participants), selectinload(SideThread.messages))
            .where(SideThread.ticket_id == ticket_id)
            .order_by(SideThread.created_at, SideThread.id)
        )
    )


def _send(db: Session, thread: SideThread, *, body: str, author: User | None, author_label: str, at=None) -> SideThreadMessage:  # noqa: ANN001
    if thread.status != "open":
        raise ThreadError("This side conversation is closed; reopen it to send")
    now = at or utcnow()
    msg = SideThreadMessage(
        agency_id=thread.agency_id,
        thread_id=thread.id,
        direction="outbound",
        author_id=author.id if author else None,
        author_label=author_label,
        recipients=[r.as_dict() for r in _current(thread)],
        body=body,
        at=now,
    )
    db.add(msg)
    thread.updated_at = now
    return msg


def start_thread(
    db: Session,
    ticket: Ticket,
    *,
    subject: str,
    recipients: list[Recipient],
    body: str,
    actor: User,
    at=None,  # noqa: ANN001
) -> SideThread:
    recipients = normalize_recipients(recipients)
    now = at or utcnow()
    thread = SideThread(
        agency_id=ticket.agency_id,
        ticket_id=ticket.id,
        subject=subject.strip(),
        status="open",
        created_by_id=actor.id,
        created_at=now,
        updated_at=now,
    )
    thread.participants = [
        SideThreadParticipant(agency_id=ticket.agency_id, kind=r.kind, name=r.name, email=r.email) for r in recipients
    ]
    db.add(thread)
    db.flush()
    _send(db, thread, body=body, author=actor, author_label=actor.name, at=now)
    add_event(
        db,
        ticket,
        "side_thread",
        f"Side conversation “{thread.subject}” started with {_names(recipients)}",
        actor_label=actor.name,
        actor_id=actor.id,
        data={"thread_id": thread.id, "recipients": [r.email for r in recipients]},
        at=now,
    )
    return thread


def send_message(db: Session, ticket: Ticket, thread: SideThread, *, body: str, actor: User, at=None) -> SideThreadMessage:  # noqa: ANN001
    msg = _send(db, thread, body=body, author=actor, author_label=actor.name, at=at)
    add_event(
        db,
        ticket,
        "side_message",
        f"Sent on “{thread.subject}” to {len(msg.recipients)} recipient(s): {', '.join(r['name'] for r in msg.recipients)}",
        actor_label=actor.name,
        actor_id=actor.id,
        data={"thread_id": thread.id, "recipients": [r["email"] for r in msg.recipients]},
        at=msg.at,
    )
    return msg


def log_reply(db: Session, ticket: Ticket, thread: SideThread, *, participant_id: int, body: str, actor: User, at=None) -> SideThreadMessage:  # noqa: ANN001
    sender = next((p for p in thread.participants if p.id == participant_id), None)
    if sender is None:
        raise ThreadError("Replies can only be logged from a current recipient")
    now = at or utcnow()
    msg = SideThreadMessage(
        agency_id=thread.agency_id,
        thread_id=thread.id,
        direction="inbound",
        author_id=None,
        author_label=sender.name,
        from_email=sender.email,
        recipients=[],
        body=body,
        at=now,
    )
    db.add(msg)
    thread.updated_at = now
    if thread.status == "closed":
        thread.status = "open"
    supplier_answered(db, ticket, sender.name)
    add_event(
        db,
        ticket,
        "side_reply",
        f"{sender.name} replied on “{thread.subject}”",
        actor_label=f"Logged by {actor.name}",
        actor_id=actor.id,
        data={"thread_id": thread.id, "from": sender.email},
        at=now,
    )
    return msg


def set_recipients(db: Session, ticket: Ticket, thread: SideThread, recipients: list[Recipient], *, actor: User) -> tuple[list[Recipient], list[Recipient]]:
    after = normalize_recipients(recipients)
    before = _current(thread)
    added, removed = recipient_diff(before, after)
    if not added and not removed:
        # Names or kinds may still have changed; update in place.
        by_email = {r.email: r for r in after}
        for p in thread.participants:
            r = by_email[p.email]
            p.name, p.kind = r.name, r.kind
        return [], []
    keep = {r.email for r in after}
    thread.participants = [p for p in thread.participants if p.email in keep]
    for r in added:
        thread.participants.append(
            SideThreadParticipant(agency_id=thread.agency_id, kind=r.kind, name=r.name, email=r.email)
        )
    thread.updated_at = utcnow()
    parts = []
    if added:
        parts.append("added " + _names(added))
    if removed:
        parts.append("removed " + _names(removed))
    add_event(
        db,
        ticket,
        "side_recipients",
        f"Recipients of “{thread.subject}” changed by {actor.name}: {'; '.join(parts)}",
        actor_label=actor.name,
        actor_id=actor.id,
        data={"thread_id": thread.id, "added": [r.email for r in added], "removed": [r.email for r in removed]},
    )
    return added, removed


def set_status(db: Session, ticket: Ticket, thread: SideThread, status: str, *, actor: User) -> None:
    if status not in ("open", "closed") or status == thread.status:
        return
    thread.status = status
    thread.updated_at = utcnow()
    verb = "closed" if status == "closed" else "reopened"
    add_event(
        db, ticket, "side_thread", f"Side conversation “{thread.subject}” {verb}",
        actor_label=actor.name, actor_id=actor.id, data={"thread_id": thread.id},
    )


def note_transfer(
    db: Session, ticket: Ticket, from_id: int | None, to_id: int | None, *, actor_label: str, at=None  # noqa: ANN001
) -> None:
    """Record on the timeline that open side conversations kept their recipients across a transfer."""
    if from_id == to_id:
        return
    open_threads = [t for t in threads_for(db, ticket.id) if t.status == "open"]
    if not open_threads:
        return
    def name(uid: int | None) -> str:
        if uid is None:
            return "triage"
        u = db.get(User, uid)
        return u.name if u else f"user {uid}"

    details = "; ".join(f"“{t.subject}” → {_names(_current(t))}" for t in open_threads)
    add_event(
        db,
        ticket,
        "side_transfer",
        f"Transferred {name(from_id)} → {name(to_id)}. "
        f"{len(open_threads)} side conversation(s) kept their recipients: {details}",
        actor_label=actor_label,
        data={
            "from": from_id,
            "to": to_id,
            "threads": [{"id": t.id, "recipients": [p.email for p in t.participants]} for t in open_threads],
        },
        at=at,
    )


def supplier_answered(db: Session, t: Ticket, who: str) -> None:
    """A ticket waiting on a supplier goes back to open when a supplier or hotel answers."""
    if t.status == "pending" and t.pending_on == "supplier":
        t.status = "open"
        add_event(db, t, "status", f"{who} answered; status pending → open", actor_label=who, public=True)
