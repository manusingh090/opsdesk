"""Group bookings as one case (Problem 1): a wedding or conference block is many rooms, one problem.

Bookings that share a `group_ref` are one group. Tickets about any of its rooms link into one
case (linkage.py), and the ticket page shows every room with its status and whether the
hotel has been asked to reconfirm it. One action asks the hotel to reconfirm every room
that is not yet confirmed or already asked, through the arrival radar's no-login link.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_STATUSES, Booking, Reconfirmation, Ticket
from app.tickets import arrivals, tracker

CONFIRMED = ("confirmed",)


def _bookings(db: Session, t: Ticket) -> tuple[str | None, list[Booking]]:
    if not t.tboh:
        return None, []
    ref = db.scalar(select(Booking.group_ref).where(Booking.tboh == t.tboh))
    if not ref:
        return None, []
    return ref, list(db.scalars(select(Booking).where(Booking.group_ref == ref, Booking.agency_id == t.agency_id).order_by(Booking.tboh)))


def view(db: Session, t: Ticket, now: datetime) -> dict[str, Any] | None:
    ref, rooms = _bookings(db, t)
    if not ref:
        return None
    tbohs = [b.tboh for b in rooms]
    recs: dict[str, Reconfirmation] = {}
    for rec in db.scalars(select(Reconfirmation).where(Reconfirmation.tboh.in_(tbohs)).order_by(Reconfirmation.requested_at)):
        recs[rec.tboh] = rec  # the latest per booking
    open_tickets = dict(db.execute(
        select(Ticket.tboh, Ticket.id).where(Ticket.tboh.in_(tbohs), Ticket.status.in_(ACTIVE_STATUSES))
    ).all())
    out = []
    for b in rooms:
        r = recs.get(b.tboh)
        out.append({
            "tboh": b.tboh, "status": b.status, "status_label": tracker.BOOKING_LABEL.get((b.status or "").lower(), b.status),
            "confirmed": (b.status or "").lower() in CONFIRMED, "check_in": b.check_in, "nights": b.nights,
            "reconfirmation": r.status if r else None, "ticket_id": open_tickets.get(b.tboh), "this": b.tboh == t.tboh,
        })
    first = rooms[0]
    return {
        "group_ref": ref, "hotel_name": first.hotel_name, "city": first.city, "hotel_tz": first.hotel_tz,
        "check_in": min(b.check_in for b in rooms if b.check_in) if any(b.check_in for b in rooms) else None,
        "rooms": out,
        "counts": {"rooms": len(out), "confirmed": sum(1 for x in out if x["confirmed"]),
                   "asked": sum(1 for x in out if x["reconfirmation"] == "requested")},
        "can_reconfirm": sum(1 for x in out if not x["confirmed"] and x["reconfirmation"] != "requested"),
    }


def reconfirm_all(db: Session, t: Ticket, by_label: str, now: datetime) -> int:
    """Ask the hotel to reconfirm every unconfirmed room not already asked. Returns how many were asked."""
    _ref, rooms = _bookings(db, t)
    asked = 0
    for b in rooms:
        if (b.status or "").lower() in CONFIRMED:
            continue
        _rec, created = arrivals.request(db, b, by_label, now)
        asked += created
    return asked
