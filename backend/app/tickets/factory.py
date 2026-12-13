"""One way to create a ticket, whatever the channel (portal, email, API)."""

from datetime import datetime

from sqlalchemy.orm import Session

from app.db.models import Agency, Booking, Ticket
from app.db.session import utcnow
from app.tickets.priority import resolve_travel_dates, travel_priority
from app.tickets.timeline import add_event


def new_ticket(
    db: Session,
    *,
    agency: Agency,
    booking: Booking | None,
    requester_id: int | None,
    title: str,
    description: str,
    priority: str,
    intent: str | None,
    channel: str,
    actor_label: str,
    actor_id: int | None,
    check_in: datetime | None = None,
    lcd: datetime | None = None,
) -> Ticket:
    """Insert the ticket and its 'created' event (flushed, not committed). Run the pipeline after.

    This runs in the caller's session, which for an agency is RLS-scoped: every event
    written here must be public, or Postgres refuses the insert.
    """
    now = utcnow()
    dates = resolve_travel_dates(booking, check_in, lcd)
    final_priority, raised_because = travel_priority(priority, now, dates.check_in, dates.lcd)
    t = Ticket(
        agency_id=agency.id,
        requester_id=requester_id,
        title=title[:200],
        description=description,
        tboh=booking.tboh if booking else None,
        hotel_name=booking.hotel_name if booking else None,
        supplier_name=booking.supplier_name if booking else None,
        check_in=dates.check_in,
        lcd=dates.lcd,
        hotel_tz=booking.hotel_tz if booking else None,
        booking_amount=booking.amount if booking else None,
        booking_currency=booking.currency if booking else None,
        region=agency.region,
        priority=final_priority,
        intent=intent,
        status="new",
        channel=channel,
        created_at=now,
        updated_at=now,
    )
    db.add(t)
    db.flush()
    via = {"portal": "", "email": " by email", "api": " via the API"}.get(channel, "")
    add_event(db, t, "created", f"Ticket created{via} by {actor_label}", actor_label=actor_label, actor_id=actor_id, public=True, at=now)
    if dates.agency_overridden:
        add_event(
            db, t, "travel_dates",
            f"Check-in / LCD sent with the ticket differ from booking {t.tboh}; the booking's dates are used",
            data={"sent": {"check_in": _iso(check_in), "lcd": _iso(lcd)}}, public=True, at=now,
        )
    elif dates.agency_supplied:
        add_event(
            db, t, "travel_dates", "Check-in / LCD were given with the ticket; no booking to check them against",
            public=True, at=now,
        )
    if raised_because:
        add_event(
            db, t, "priority", f"Priority raised from {priority} to P1: {raised_because}",
            data={"from": priority, "to": "P1", "rule": "travel_within_24h"}, public=True, at=now,
        )
    return t


def _iso(ts: datetime | None) -> str | None:
    return ts.isoformat() if ts else None
