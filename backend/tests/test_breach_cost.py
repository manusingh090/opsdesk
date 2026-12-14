from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import OperationalError

from app.reports import breach_cost as bc


def test_unit_costs_are_the_stated_assumptions():
    assert bc._repeat_cost() == 150.0  # 20 minutes at ₹450 an hour
    assert bc.GOODWILL_BY_TIER == {"platinum": 2500.0, "gold": 1500.0, "silver": 750.0}


def test_the_report_adds_up_on_the_database():
    from app.db.session import SYSTEM, session_for

    try:
        with session_for(SYSTEM) as db:
            r = bc.compute(db, datetime.now(UTC))
    except OperationalError:
        pytest.skip("no database")
    assert [x["key"] for x in r["lines"]] == ["sla_missed", "promise_broken", "repeat_contact", "rebooking"]
    assert r["cash_out"] == round(sum(x["amount"] for x in r["lines"]), 2)
    paid = r["lines"][3]["amount"]
    assert r["lost"] == round(r["cash_out"] - paid + max(paid - r["recoverable"], 0), 2)  # rebooking cash comes back
    assert r["lines"][2]["amount"] == r["lines"][2]["count"] * 150.0
    assert sum(a["amount"] for a in r["by_agency"]) == pytest.approx(r["cash_out"] - paid)
    assert r["change"] == round(r["lost"] - r["previous_lost"], 2)
