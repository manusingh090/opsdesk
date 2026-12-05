"""One way to create a ticket, whatever the channel (portal, email, API)."""

from datetime import datetime

from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Agency, Booking, Ticket
from .timeline import add_event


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
    """Insert the ticket and its 'created' event (flushed, not committed). Run the pipeline after."""
    now = utcnow()
    t = Ticket(
        agency_id=agency.id,
        requester_id=requester_id,
        title=title[:200],
        description=description,
        tboh=booking.tboh if booking else None,
        hotel_name=booking.hotel_name if booking else None,
        supplier_name=booking.supplier_name if booking else None,
        check_in=check_in or (booking.check_in if booking else None),
        lcd=lcd or (booking.lcd if booking else None),
        hotel_tz=booking.hotel_tz if booking else None,
        region=agency.region,
        priority=priority,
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
    return t
