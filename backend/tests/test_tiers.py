from datetime import UTC, datetime, timedelta

from app.reports.accounts import met_rate
from app.tickets import tiers
from app.tickets.sla import compute_due

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def test_tier_scales_the_priority_target():
    assert compute_due(NOW, "P2", None, None).due_at == NOW + 8 * H
    gold = compute_due(NOW, "P2", None, None, "gold")
    assert gold.due_at == NOW + 6 * H and gold.basis == "Gold P2 target 6h"
    assert compute_due(NOW, "P2", None, None, "platinum").due_at == NOW + 4 * H
    assert compute_due(NOW, "P2", None, None, "silver").basis == "P2 target 8h"  # standard wording


def test_the_travel_clock_still_caps_every_tier():
    d = compute_due(NOW, "P3", NOW + 3 * H, None, "silver")
    assert d.due_at == NOW + 1 * H and d.basis == "check-in − 2h"


def test_targets_table_and_unknown_tier():
    assert tiers.targets("platinum") == {"P1": 2.0, "P2": 4.0, "P3": 12.0, "P4": 36.0}
    assert tiers.factor("bronze") == 1.0 and tiers.label(None) == "Silver"


def test_met_rate():
    assert met_rate(9, 1) == 0.9 and met_rate(0, 0) is None
