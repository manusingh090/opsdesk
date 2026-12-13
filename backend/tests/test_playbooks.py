from datetime import UTC, datetime, timedelta

import pytest

from app.ai.intent_data import INTENTS
from app.tickets import playbooks
from app.tickets.templates import STARTERS as TEMPLATE_STARTERS


def test_every_theme_has_a_valid_starter_playbook():
    assert set(playbooks.STARTERS) == set(INTENTS)
    template_names = {t[0] for t in TEMPLATE_STARTERS}
    for _name, steps in playbooks.STARTERS.values():
        playbooks.validate_steps([{"text": t, "required": r, "action": a} for t, r, a in steps])
        for _t, _r, a in steps:
            if a and a["type"] == "template":
                assert a["name"] in template_names  # one click must find its template


@pytest.mark.parametrize(
    "action",
    [{"type": "email"}, {"type": "reminder", "hours": 0}, {"type": "status", "status": "resolved"}, {"type": "template"}],
)
def test_bad_actions_are_rejected(action):
    with pytest.raises(ValueError):
        playbooks.validate_steps([{"text": "x", "required": True, "action": action}])


def test_empty_playbook_is_rejected_and_reminders_add_hours():
    with pytest.raises(ValueError):
        playbooks.validate_steps([])
    now = datetime(2026, 12, 13, tzinfo=UTC)
    assert playbooks.reminder_due({"hours": 48}, now) == now + timedelta(hours=48)
