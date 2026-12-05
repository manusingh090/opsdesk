from datetime import UTC, datetime, timedelta

from app.services.sla import compute_due, status_at

H = timedelta(hours=1)
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def test_priority_target_when_no_travel_dates():
    d = compute_due(NOW, "P3", None, None)
    assert d.due_at == NOW + 24 * H
    assert d.basis == "P3 target 24h"


def test_check_in_beats_generic_target():
    # The deck's example: arrives 6h before check-in; generic 24h would be due 18h after arrival.
    d = compute_due(NOW, "P3", NOW + 6 * H, None)
    assert d.due_at == NOW + 4 * H
    assert d.basis == "check-in − 2h"


def test_past_lcd_is_ignored():
    d = compute_due(NOW, "P2", NOW + 30 * H, NOW - 24 * H)
    assert d.due_at == NOW + 8 * H


def test_future_lcd_counts():
    d = compute_due(NOW, "P3", NOW + 5 * 24 * H, NOW + 5 * H)
    assert d.due_at == NOW + 3 * H
    assert d.basis == "LCD − 2h"


def test_floor_when_check_in_is_imminent():
    d = compute_due(NOW, "P2", NOW + 1 * H, None)
    assert d.due_at == NOW + timedelta(minutes=15)
    assert "15 min floor" in d.basis


def test_states():
    created, due = NOW, NOW + 10 * H
    assert status_at(created, due, NOW + 1 * H, "open").state == "on_track"
    assert status_at(created, due, NOW + 7 * H, "open").state == "at_risk"  # 70% elapsed
    assert status_at(created, NOW + 100 * H, NOW + 99 * H, "open").state == "at_risk"  # < 2h left
    assert status_at(created, due, NOW + 11 * H, "open").state == "breached"
    assert status_at(created, due, NOW + 11 * H, "resolved", NOW + 9 * H).state == "met"
    assert status_at(created, due, NOW + 12 * H, "closed", NOW + 11 * H).state == "missed"
