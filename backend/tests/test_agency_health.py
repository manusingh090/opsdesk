from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import OperationalError

from app.reports import agency_health as h
from app.reports.agency_health import Facts


def test_a_quiet_account_is_healthy():
    s = h.score(Facts(tickets=40, repeats=0, resolved_with_sla=30, missed=0, answered=10, low=0))
    assert s == {"score": 100, "level": "healthy", "reasons": [], "trend": None}


def test_each_signal_costs_points_largest_first_and_capped():
    f = Facts(tickets=100, repeats=25, resolved_with_sla=50, missed=7, answered=20, low=2, broken=1,
              late_refunds=1, late_refund_inr=116400, escalations=1)
    s = h.score(f)
    assert [r["points"] for r in s["reasons"]] == [15, 10, 6, 6, 6, 3]
    assert s["reasons"][0]["why"] == "25% of tickets were repeat contacts (25 of 100)"
    assert any(r["why"] == "1 refund late (₹1,16,400 owed)" for r in s["reasons"])
    assert s["score"] == 54 and s["level"] == "at_risk"
    worst = h.score(Facts(tickets=10, repeats=10, resolved_with_sla=10, missed=10, answered=10, low=10, broken=9,
                          late_refunds=9, late_refund_inr=10_000_000, escalations=9))
    assert [r["points"] for r in worst["reasons"]] == [25, 25, 20, 15, 15, 9] and worst["score"] == 0


def test_small_numbers_do_not_count_as_shares():
    s = h.score(Facts(tickets=3, repeats=3, resolved_with_sla=2, missed=2, answered=2, low=2))
    assert s["score"] == 100  # too few tickets and answers to judge a rate


def test_trend_compares_like_with_like():
    before = Facts(tickets=50, repeats=5, resolved_with_sla=40, missed=2)
    now = Facts(tickets=50, repeats=15, resolved_with_sla=40, missed=8, late_refunds=3)  # refunds are not compared
    t = h.score(now, before)["trend"]
    assert t["direction"] == "falling" and t["change"] == t["now"] - t["before"] < -8
    assert h.score(before, before)["trend"]["direction"] == "steady"


def test_every_agency_is_scored_from_the_database():
    from app.db.session import SYSTEM, session_for

    try:
        with session_for(SYSTEM) as db:
            rows = h.compute(db, datetime.now(UTC))
    except OperationalError:
        pytest.skip("no database")
    assert rows and rows == sorted(rows, key=lambda r: (r["score"], r["name"]))
    assert all(0 <= r["score"] <= 100 and r["level"] in ("healthy", "watch", "at_risk") for r in rows)
