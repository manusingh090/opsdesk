from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.tickets.priority import resolve_travel_dates, travel_priority

H = timedelta(hours=1)
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
BOOKING = SimpleNamespace(check_in=NOW + 48 * H, lcd=NOW + 24 * H)


def test_booking_dates_win_over_agency_dates():
    d = resolve_travel_dates(BOOKING, NOW + 3 * H, NOW + 1 * H)
    assert (d.check_in, d.lcd) == (BOOKING.check_in, BOOKING.lcd)
    assert d.agency_overridden and not d.agency_supplied


def test_booking_dates_used_when_agency_sends_none():
    d = resolve_travel_dates(BOOKING, None, None)
    assert (d.check_in, d.lcd) == (BOOKING.check_in, BOOKING.lcd)
    assert not d.agency_overridden and not d.agency_supplied


def test_same_dates_as_booking_are_not_an_override():
    d = resolve_travel_dates(BOOKING, BOOKING.check_in, None)
    assert not d.agency_overridden


def test_agency_dates_used_without_booking_and_flagged():
    d = resolve_travel_dates(None, NOW + 5 * H, None)
    assert d.check_in == NOW + 5 * H and d.lcd is None
    assert d.agency_supplied


def test_no_dates_at_all():
    d = resolve_travel_dates(None, None, None)
    assert d == resolve_travel_dates(None, None, None)
    assert not d.agency_supplied


def test_check_in_within_24h_raises_to_p1():
    p, why = travel_priority("P3", NOW, NOW + 18 * H, None)
    assert p == "P1"
    assert why == "check-in is in 18h (within 24h)"


def test_lcd_within_24h_raises_to_p1():
    p, why = travel_priority("P2", NOW, NOW + 72 * H, NOW + 6 * H)
    assert p == "P1" and why is not None and why.startswith("last cancellation date")


def test_exactly_24h_counts_but_just_over_does_not():
    assert travel_priority("P3", NOW, NOW + 24 * H, None)[0] == "P1"
    assert travel_priority("P3", NOW, NOW + 24 * H + timedelta(minutes=1), None) == ("P3", None)


def test_past_dates_do_not_raise():
    # The guest already checked in: the travel clock no longer applies.
    assert travel_priority("P3", NOW, NOW - 2 * H, NOW - 30 * H) == ("P3", None)


def test_never_lowers_p1():
    assert travel_priority("P1", NOW, None, None) == ("P1", None)
