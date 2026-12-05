from datetime import UTC, datetime

from app.services.routing import AgentSnapshot, score_agents

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def agent(id, regions=("ME",), skills=("P1", "P2"), cap=8, load=0, **kw):  # noqa: A002
    return AgentSnapshot(id, f"Agent {id}", tuple(regions), tuple(skills), cap, load, **kw)


def test_journey_a_owner_of_linked_case_wins():
    a07 = agent(7, load=2)
    a22 = agent(22, regions=("ME", "IN"), cap=4, load=2)
    d = score_agents("ME", "P1", {7}, {7: 1021}, [a22, a07], NOW)
    assert d.agent_id == 7
    assert d.score == 0.938  # 0.35 + 0.25 + 0.25*(6/8) + 0.15
    assert d.reason == "Middle East region · P1 skill · load 2/8 · owns #1021"


def test_unavailable_and_full_agents_are_skipped():
    d = score_agents(
        "ME", "P1", set(), {},
        [agent(1, available=False), agent(2, cap=2, load=2), agent(3, regions=("EU",))],
        NOW,
    )
    assert d.agent_id == 3
    assert "out-of-region fallback" in d.reason


def test_shift_window_respected_including_overnight():
    day = agent(1, shift_start_hour=6, shift_end_hour=14)
    night = agent(2, shift_start_hour=22, shift_end_hour=6)
    assert day.on_shift(NOW) and not night.on_shift(NOW)
    assert night.on_shift(NOW.replace(hour=23)) and night.on_shift(NOW.replace(hour=3))


def test_nobody_eligible_leaves_ticket_in_triage():
    d = score_agents("ME", "P1", set(), {}, [agent(1, available=False)], NOW)
    assert d.agent_id is None
    assert d.reason.startswith("Left in triage")
