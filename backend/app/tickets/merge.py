"""Merge a duplicate ticket into the main one, so the agency gets one reply on one ticket.

Rules:
- staff only (the route checks the role); both tickets belong to the same agency;
- both tickets are still active (new, open, pending or escalated);
- the duplicate has no open side threads (supplier or hotel conversations), because those
  would be cut off; close or finish them first.

What happens, in one transaction, with both rows locked in id order (no deadlock with a
merge running the other way):
- the main ticket gets one internal note holding the duplicate's request and every message
  on it, with authors and times, so nothing the agency wrote is lost;
- the duplicate is closed, with a public timeline note "Merged into #N" so the agency can
  see where its request went; both tickets get a confirmed link and a timeline note.

The duplicate's messages stay on it as they were. Nothing is deleted.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_STATUSES, Comment, SideThread, Ticket, TicketLink
from app.tickets import linkage
from app.tickets.timeline import add_event


class MergeError(Exception):
    """The merge is not allowed; the message says why, for the user."""


def _note(dup: Ticket, comments: list[Comment]) -> str:
    lines = [f"Merged from #{dup.id} ({dup.title}).", "", "Original request:", dup.description.strip() or "(empty)"]
    for c in comments:
        seen = "seen by the agency" if c.visibility == "external" else "internal note"
        lines += ["", f"{c.author_label}, {c.created_at:%d %b %H:%M} UTC ({seen}):", c.body.strip()]
    return "\n".join(lines)


def merge(db: Session, dup_id: int, into_id: int, *, actor_label: str, actor_id: int | None) -> Ticket:
    """Merge ticket ``dup_id`` into ``into_id``; returns the main ticket. The caller commits."""
    if dup_id == into_id:
        raise MergeError("A ticket cannot be merged into itself")
    rows = {t.id: t for t in db.scalars(select(Ticket).where(Ticket.id.in_(sorted((dup_id, into_id)))).order_by(Ticket.id).with_for_update())}
    if dup_id not in rows or into_id not in rows:
        raise LookupError(f"Ticket #{into_id if dup_id in rows else dup_id} not found")
    dup, into = rows[dup_id], rows[into_id]
    if dup.agency_id != into.agency_id:
        raise MergeError("Tickets from different agencies cannot be merged")
    for t in (dup, into):
        if t.status not in ACTIVE_STATUSES:
            raise MergeError(f"#{t.id} is already {t.status}; only open tickets can be merged")
    open_threads = db.scalar(
        select(SideThread.id).where(SideThread.ticket_id == dup.id, SideThread.status == "open").limit(1)
    )
    if open_threads is not None:
        raise MergeError(f"#{dup.id} has an open side conversation; finish or close it before merging")

    comments = list(db.scalars(select(Comment).where(Comment.ticket_id == dup.id).order_by(Comment.created_at, Comment.id)))
    db.add(Comment(agency_id=into.agency_id, ticket_id=into.id, author_id=actor_id, author_label=actor_label, visibility="internal", body=_note(dup, comments)))

    a, b = linkage._pair(dup.id, into.id)
    link = db.scalar(select(TicketLink).where(TicketLink.a_id == a, TicketLink.b_id == b))
    reason = f"Merged by {actor_label}"
    if link is None:
        linkage.add_link(db, dup, into, "manual", "confirmed", reason)
    else:
        link.status, link.reason = "confirmed", reason

    old = dup.status
    dup.status = "closed"
    add_event(
        db, dup, "merged", f"Merged into #{into.id} by {actor_label}; replies continue on #{into.id}",
        actor_label=actor_label, actor_id=actor_id, public=True, data={"into": into.id, "from_status": old},
    )
    add_event(
        db, into, "merged", f"#{dup.id} ({dup.title}) merged into this ticket by {actor_label}; its messages are in an internal note",
        actor_label=actor_label, actor_id=actor_id, data={"from": dup.id},
    )
    if dup.priority < into.priority:  # "P1" < "P3": the duplicate was more urgent; say so, don't change it silently
        add_event(
            db, into, "note", f"#{dup.id} was {dup.priority}, higher than this ticket's {into.priority}; check the priority",
            actor_label="OpsDesk",
        )
    return into
