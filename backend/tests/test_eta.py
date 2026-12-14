from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from app.tickets import eta
from app.tickets.eta import Stat

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
H = 3600.0


def _t(status="open", intent="refund_delay", priority="P2", region="ME", age_h=2.0):
    return SimpleNamespace(status=status, intent=intent, priority=priority, region=region, created_at=NOW - timedelta(hours=age_h))


STATS = {
    ("refund_delay", "P2", "ME"): Stat(6 * H, 10 * H, 40),
    ("refund_delay", "P2", None): Stat(8 * H, 14 * H, 120),
    ("refund_delay", None, None): Stat(9 * H, 20 * H, 300),
    ("special_request", "P3", "EU"): Stat(1 * H, 2 * H, 5),  # too few on its own
    ("special_request", None, None): Stat(20 * H, 30 * H, 80),
    (None, None, None): Stat(12 * H, 30 * H, 5000),
}


def test_the_most_specific_group_with_enough_history_wins():
    st, basis = eta.pick(STATS, "refund_delay", "P2", "ME")
    assert st.median_s == 6 * H and basis == "Refund delay · P2 · Middle East"
    st, basis = eta.pick(STATS, "refund_delay", "P2", "IN")  # no India group: falls back to intent + priority
    assert st.median_s == 8 * H and basis == "Refund delay · P2"
    st, basis = eta.pick(STATS, "special_request", "P3", "EU")  # 5 tickets is too few
    assert basis == "Special request" and st.n == 80
    st, basis = eta.pick(STATS, "payment_issue", "P4", "AM")
    assert basis == "all cases"
    assert eta.pick({}, "refund_delay", "P2", "ME") is None


def test_states_follow_the_ticket():
    on = eta.estimate(_t(age_h=2), NOW, STATS)
    assert on["state"] == "on_track" and on["usual"] == "about 6 hours"
    assert on["expected_at"] == NOW - timedelta(hours=2) + timedelta(hours=6)
    assert on["text"] == "Cases like this are usually resolved within about 6 hours."
    late = eta.estimate(_t(age_h=11), NOW, STATS)  # past the 80th percentile (10h)
    assert late["state"] == "longer_than_usual" and "longer than usual" in late["text"]
    waiting = eta.estimate(_t(status="pending", age_h=11), NOW, STATS)
    assert waiting["state"] == "waiting_on_you" and waiting["text"].startswith("Waiting for your reply")
    assert eta.estimate(_t(status="resolved"), NOW, STATS) is None


def test_durations_read_like_a_person_wrote_them():
    assert eta.human(20 * 60) == "about 20 minutes"
    assert eta.human(1 * H) == "about 1 hour"
    assert eta.human(30 * H) == "about 30 hours"
    assert eta.human(50 * H) == "about 2 days"


def test_statistics_load_from_the_database():
    from app.db.session import SYSTEM, session_for

    try:
        with session_for(SYSTEM) as db:
            s = eta.load(db, datetime.now(UTC))
    except OperationalError:
        pytest.skip("no database")
    assert all(isinstance(k, tuple) and len(k) == 3 for k in s)
    assert all(v.n > 0 and v.p80_s >= v.median_s for v in s.values())
    if s:
        assert (None, None, None) in s  # the whole-desk fallback is always there
