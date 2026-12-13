from datetime import UTC, datetime, timedelta

from app.db.models import Booking
from app.tickets.proactive import findings_for

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def booking(status: str, check_in: datetime) -> Booking:
    return Booking(
        tboh="7731204", agency_id=4, hotel_name="Marina Bay Lotus", city="Singapore", supplier_name="Atlas Room Exchange",
        check_in=check_in, lcd=None, hotel_tz="Asia/Singapore", status=status,
    )


def test_unconfirmed_within_24h_of_check_in():
    (f,) = findings_for(booking("on request", NOW + 14 * H), NOW)
    assert f.rule == "unconfirmed_near_checkin" and f.intent == "booking_confirmation"
    assert "14h" in f.title and "Atlas Room Exchange" in f.message
    assert findings_for(booking("on request", NOW + 30 * H), NOW) == []  # not yet urgent
    assert findings_for(booking("on request", NOW - H), NOW) == []  # guest already arrived
    assert findings_for(booking("confirmed", NOW + 5 * H), NOW) == []


def test_supplier_cancellation_before_check_in():
    (f,) = findings_for(booking("supplier_cancelled", NOW + 4 * 24 * H), NOW)
    assert f.rule == "supplier_cancelled" and "rebooking" in f.title
    assert findings_for(booking("supplier_cancelled", NOW - H), NOW) == []
