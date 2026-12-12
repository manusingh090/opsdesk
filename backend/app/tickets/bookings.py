"""Booking numbers in a complaint: finding them, keeping only the agency's own, attaching one.

Used by email intake and by the portal's background reading, so both treat a booking
number the same way: a number only counts if it is one of the sender's own bookings.
"""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_STATUSES, Booking, Ticket
from app.db.session import utcnow
from app.tickets import linkage
from app.tickets.priority import resolve_travel_dates, travel_priority
from app.tickets.timeline import add_event

TBOH_RE = re.compile(r"\bTBOH\s*[:#-]?\s*(\d{5,12})\b", re.IGNORECASE)
BARE_REF_RE = re.compile(r"(?<![\d.])(\d{7})(?![\d.])")


def tboh_candidates(subject: str, body: str) -> list[str]:
    text = f"{subject}\n{body}"
    explicit = TBOH_RE.findall(text)
    bare = [r for r in BARE_REF_RE.findall(text) if r not in explicit]
    return explicit + bare  # explicit "TBOH 1234567" first, then bare 7-digit numbers


def own_bookings(db: Session, agency_id: int, refs: list[str]) -> list[Booking]:
    """The agency's own bookings among ``refs``, in order, without repeats. Others are ignored."""
    out: list[Booking] = []
    for ref in dict.fromkeys(refs):
        b = db.get(Booking, ref)
        if b is not None and b.agency_id == agency_id:
            out.append(b)
    return out


def attach(db: Session, t: Ticket, booking: Booking) -> None:
    """Give a ticket that had no booking the one found in its text: hotel, supplier and the
    booking's own travel dates (they replace any the agency typed), and the P1 rule if travel
    is within 24 hours. The caller recomputes the SLA deadline and runs linking."""
    t.tboh = booking.tboh
    t.hotel_name, t.supplier_name, t.hotel_tz = booking.hotel_name, booking.supplier_name, booking.hotel_tz
    dates = resolve_travel_dates(booking, t.check_in, t.lcd)
    t.check_in, t.lcd = dates.check_in, dates.lcd
    add_event(db, t, "booking", f"Booking {booking.tboh} ({booking.hotel_name}) found in the request and attached", public=True)
    before = t.priority
    t.priority, raised_because = travel_priority(t.priority, utcnow(), t.check_in, t.lcd)
    if raised_because:
        add_event(
            db, t, "priority", f"Priority raised from {before} to P1: {raised_because}",
            data={"from": before, "to": "P1", "rule": "travel_within_24h"}, public=True,
        )


def note_others(db: Session, t: Ticket, others: list[Booking]) -> None:
    """Further bookings the complaint mentions. A ticket keeps one main booking; the others are
    noted, and an open ticket on one of them is suggested as a link (never linked silently)."""
    others = [b for b in others if b.tboh != t.tboh]
    if not others:
        return
    already = linkage.existing_partner_ids(db, t.id)
    suggested: list[int] = []
    for b in others:
        for o in db.scalars(
            select(Ticket)
            .where(Ticket.agency_id == t.agency_id, Ticket.tboh == b.tboh, Ticket.id != t.id, Ticket.status.in_(ACTIVE_STATUSES))
            .order_by(Ticket.created_at)
        ):
            if o.id not in already:
                linkage.add_link(db, t, o, "tboh", "suggested", f"Also mentions booking {b.tboh}")
                already.add(o.id)
                suggested.append(o.id)
    refs = ", ".join(b.tboh for b in others)
    tail = f"; suggested links {', '.join(f'#{i}' for i in suggested)}" if suggested else ""
    add_event(db, t, "booking", f"Also mentions booking {refs} (not the main booking of this ticket){tail}",
              data={"tboh": [b.tboh for b in others], "suggested": suggested})
    db.flush()
