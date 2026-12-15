"""Who decides a new ticket's priority and travel dates.

Two rules, both applied when a ticket is created, whatever the channel:

1. Travel dates come from the booking when there is one. An agency cannot move the
   deadline earlier by typing its own check-in or last cancellation date (LCD).
   Without a booking, the dates the agency gives are all we have, so they are used
   and the ticket notes that they were not checked against a booking.

2. Agencies choose P2 to P4. P1 is set by the system when the guest checks in, or
   the free cancellation window ends, within the next 24 hours; agents can set any
   priority later (re-triage). This stops every agency ticket being "P1".
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

AGENCY_PRIORITIES = ("P2", "P3", "P4")
URGENT_TRAVEL_WINDOW = timedelta(hours=24)


class HasTravelDates(Protocol):
    @property
    def check_in(self) -> datetime | None: ...
    @property
    def lcd(self) -> datetime | None: ...


@dataclass(frozen=True)
class TravelDates:
    check_in: datetime | None
    lcd: datetime | None
    # True when the dates came from the agency without a booking to check them against.
    agency_supplied: bool
    # True when the agency sent dates that differ from the booking's, and we ignored them.
    agency_overridden: bool


def resolve_travel_dates(
    booking: HasTravelDates | None, check_in: datetime | None, lcd: datetime | None
) -> TravelDates:
    if booking is not None:
        differs = (check_in is not None and check_in != booking.check_in) or (
            lcd is not None and lcd != booking.lcd
        )
        return TravelDates(booking.check_in, booking.lcd, agency_supplied=False, agency_overridden=differs)
    supplied = check_in is not None or lcd is not None
    return TravelDates(check_in, lcd, agency_supplied=supplied, agency_overridden=False)


def travel_priority(
    priority: str, created_at: datetime, check_in: datetime | None, lcd: datetime | None
) -> tuple[str, str | None]:
    """Raise to P1 when check-in or LCD is in the future and within 24 hours.

    Returns the priority to use and, if it was raised, the reason in plain words.
    Never lowers a priority.
    """
    if priority == "P1":
        return priority, None
    for label, anchor in (("check-in", check_in), ("last cancellation date", lcd)):
        if anchor is not None and created_at < anchor <= created_at + URGENT_TRAVEL_WINDOW:
            hours = (anchor - created_at).total_seconds() / 3600
            return "P1", f"{label} is in {hours:.0f}h (within 24h)"
    return priority, None
