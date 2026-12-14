"""Case graph (Problem 1): tickets linked by TBOH, agency and intent.

Conservative by design:
  * exact TBOH match within the same agency  -> linked automatically
  * same agency + same intent within 14 days -> only *suggested*; an agent confirms
Links never cross agencies.

A *case* is one booking: tickets joined by same-TBOH links, plus links an agent made
by hand (or a follow-up email made to its closed ticket). A confirmed same-intent
link says "related", not "same case": it shows the other ticket, but never pulls in
that ticket's booking, so two bookings cannot chain into one oversized case.
"""

from collections import deque
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS
from app.db.models import Booking, Ticket, TicketLink

SUGGEST_WINDOW = timedelta(days=14)
MAX_SUGGESTIONS = 3
CASE_STATUSES = ("auto", "confirmed")
CASE_KINDS = ("tboh", "group", "manual")  # "intent" links are related, never part of the case


def _pair(x: int, y: int) -> tuple[int, int]:
    return (x, y) if x < y else (y, x)


def existing_partner_ids(db: Session, ticket_id: int) -> set[int]:
    rows = db.execute(
        select(TicketLink.a_id, TicketLink.b_id).where(
            or_(TicketLink.a_id == ticket_id, TicketLink.b_id == ticket_id)
        )
    ).all()
    return {b if a == ticket_id else a for a, b in rows}


def add_link(db: Session, t1: Ticket, t2: Ticket, kind: str, status: str, reason: str) -> TicketLink:
    if t1.agency_id != t2.agency_id:
        raise ValueError("Tickets from different agencies cannot be linked")
    a, b = _pair(t1.id, t2.id)
    link = TicketLink(agency_id=t1.agency_id, a_id=a, b_id=b, kind=kind, status=status, reason=reason)
    db.add(link)
    return link


def link_on_create(db: Session, ticket: Ticket, auto: bool = True) -> tuple[list[Ticket], list[Ticket]]:
    """Returns (auto-linked tickets, suggested tickets).

    With ``auto=False`` (auto-linking paused) same-booking matches are only suggested.
    """
    already = existing_partner_ids(db, ticket.id)
    linked: list[Ticket] = []
    suggested: list[Ticket] = []
    if ticket.tboh:
        same_booking = db.scalars(
            select(Ticket)
            .where(
                Ticket.agency_id == ticket.agency_id,
                Ticket.tboh == ticket.tboh,
                Ticket.id != ticket.id,
            )
            .order_by(Ticket.created_at)
        )
        for other in same_booking:
            if other.id in already:
                continue
            if auto:
                add_link(db, ticket, other, "tboh", "auto", f"Same TBOH {ticket.tboh}")
                linked.append(other)
            else:
                add_link(db, ticket, other, "tboh", "suggested", f"Same TBOH {ticket.tboh} (auto-linking paused)")
                suggested.append(other)
            already.add(other.id)

    # Rooms booked as one group (a wedding, a conference) are one case: link the group's other tickets.
    ref = db.scalar(select(Booking.group_ref).where(Booking.tboh == ticket.tboh)) if ticket.tboh else None
    if ref:
        siblings = select(Booking.tboh).where(Booking.group_ref == ref, Booking.tboh != ticket.tboh)
        for other in db.scalars(
            select(Ticket).where(Ticket.agency_id == ticket.agency_id, Ticket.tboh.in_(siblings), Ticket.id != ticket.id)
            .order_by(Ticket.created_at)
        ):
            if other.id in already:
                continue
            add_link(db, ticket, other, "group", "auto" if auto else "suggested",
                     f"Same group booking {ref}" + ("" if auto else " (auto-linking paused)"))
            (linked if auto else suggested).append(other)
            already.add(other.id)

    if ticket.intent:
        stmt = (
            select(Ticket)
            .where(
                Ticket.agency_id == ticket.agency_id,
                Ticket.intent == ticket.intent,
                Ticket.id != ticket.id,
                Ticket.created_at >= ticket.created_at - SUGGEST_WINDOW,
            )
            .order_by(Ticket.created_at.desc())
            .limit(MAX_SUGGESTIONS + len(already))
        )
        if ticket.tboh:
            stmt = stmt.where(or_(Ticket.tboh.is_(None), Ticket.tboh != ticket.tboh))
        intent_suggestions = 0
        for other in db.scalars(stmt):
            if other.id in already or intent_suggestions >= MAX_SUGGESTIONS:
                continue
            intent_suggestions += 1
            add_link(
                db,
                ticket,
                other,
                "intent",
                "suggested",
                f"Same agency and intent ({INTENTS.get(ticket.intent, ticket.intent)}) within 14 days",
            )
            already.add(other.id)
            suggested.append(other)
    return linked, suggested


def case_ticket_ids(db: Session, ticket_id: int) -> set[int]:
    """All tickets connected to ``ticket_id`` through same-booking or hand-made links (auto or confirmed)."""
    seen = {ticket_id}
    queue = deque([ticket_id])
    while queue:
        current = queue.popleft()
        rows = db.execute(
            select(TicketLink.a_id, TicketLink.b_id).where(
                TicketLink.status.in_(CASE_STATUSES),
                TicketLink.kind.in_(CASE_KINDS),
                or_(TicketLink.a_id == current, TicketLink.b_id == current),
            )
        ).all()
        for a, b in rows:
            other = b if a == current else a
            if other not in seen:
                seen.add(other)
                queue.append(other)
    return seen


def related_ticket_ids(db: Session, ticket_id: int) -> set[int]:
    """Tickets an agent confirmed as related (same intent) to this one directly: no chaining."""
    rows = db.execute(
        select(TicketLink.a_id, TicketLink.b_id).where(
            TicketLink.kind == "intent",
            TicketLink.status == "confirmed",
            or_(TicketLink.a_id == ticket_id, TicketLink.b_id == ticket_id),
        )
    ).all()
    return {b if a == ticket_id else a for a, b in rows}
