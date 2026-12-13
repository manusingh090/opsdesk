from datetime import UTC, date, datetime, timedelta

from app.db.models import Ticket
from app.tickets import calendar
from app.tickets.sla import compute_due, holiday_extension

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)
D = timedelta(days=1)


def test_pending_time_is_added_to_the_target():
    d = compute_due(NOW, "P3", None, None, paused=2 * H)
    assert d.due_at == NOW + 26 * H and d.basis == "P3 target 24h + 2h 00m pending" and not d.travel_bound


def test_a_guest_arrival_does_not_wait_for_a_pause():
    d = compute_due(NOW, "P3", NOW + 10 * H, None, paused=5 * H)
    assert d.due_at == NOW + 8 * H and d.basis == "check-in − 2h" and d.travel_bound


def test_holidays_stretch_p3_and_p4_only():
    xmas = (NOW + 2 * H, NOW + 26 * H, "Christmas Day")
    p3 = compute_due(NOW, "P3", None, None, holidays=[xmas])
    assert p3.due_at == NOW + 48 * H and "Christmas Day" in p3.basis
    assert compute_due(NOW, "P1", None, None, holidays=[xmas]).due_at == NOW + 4 * H  # emergencies run every day
    capped = compute_due(NOW, "P4", NOW + 30 * H, None, holidays=[xmas])
    assert capped.basis == "check-in − 2h"  # and travel anchors never move


def test_holidays_chain():
    a = (NOW + 1 * H, NOW + 25 * H, "A")
    b = (NOW + 30 * H, NOW + 54 * H, "B")  # only reached once A has pushed the deadline out
    extra, names = holiday_extension(NOW, 24 * H, [a, b])
    assert extra == 48 * H and names == ["A", "B"]


def test_a_holiday_is_midnight_to_midnight_in_the_region():
    start, end = calendar.window("ME", date(2026, 12, 25))
    assert start == datetime(2026, 12, 24, 20, 0, tzinfo=UTC) and end - start == D


def test_entering_and_leaving_pending_tracks_the_pause():
    t = Ticket(status="open", sla_paused_seconds=0)
    t.status = "pending"
    assert t.sla_paused_at is not None and t.__dict__.get("_sla_recalc")
    t.sla_paused_at -= timedelta(minutes=90)
    t.status = "open"
    assert t.sla_paused_at is None and 5390 <= t.sla_paused_seconds <= 5410


def test_default_calendar_has_christmas_and_new_year():
    days = {(r, d) for r, d, _n in calendar.defaults(2026)}
    assert ("EU", date(2026, 12, 25)) in days and ("ME", date(2027, 1, 1)) in days
