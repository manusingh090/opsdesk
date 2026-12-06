from datetime import UTC, datetime

import pytest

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


def test_normalize_weights():
    from app.services.routing import normalize_weights

    w = normalize_weights({"region": 2, "skill": 1, "load": 1, "owner": 0})
    assert w == {"region": 0.5, "skill": 0.25, "load": 0.25, "owner": 0.0}
    assert abs(sum(normalize_weights({"region": 1, "skill": 1, "load": 1, "owner": 0}).values()) - 1) < 1e-9
    for bad in ({"region": 0, "skill": 0, "load": 0, "owner": 0}, {"region": -1, "skill": 1, "load": 1, "owner": 1}):
        with pytest.raises(ValueError):
            normalize_weights(bad)


def test_exclusions_say_why():
    d = score_agents(
        "IN", "P1", set(), {},
        [
            agent(1, regions=("IN",), available=False),
            agent(2, regions=("IN",), shift_start_hour=22, shift_end_hour=6),
            agent(3, regions=("IN",), cap=2, load=2),
            agent(4, regions=("EU",)),
        ],
        NOW,
    )
    why = {a.id: reason for a, reason in d.excluded}
    assert why[1] == "Unavailable"
    assert why[2].startswith("Off shift (works 22:00")
    assert why[3] == "At capacity (2/2)"
    assert d.agent_id == 4  # follows the sun out of region


def test_weights_change_the_winner_and_breakdown_adds_up():
    priya = agent(22, regions=("ME", "IN"), skills=("P1",), cap=4, load=2)
    rohan = agent(3, regions=("IN",), skills=("P2",), cap=8, load=1)
    default = score_agents("IN", "P1", set(), {}, [priya, rohan], NOW)
    assert default.agent_id == 22
    load_heavy = score_agents("IN", "P1", set(), {}, [priya, rohan], NOW, {"region": 0.2, "skill": 0.1, "load": 0.7, "owner": 0.0})
    assert load_heavy.agent_id == 3
    for c in default.candidates:
        assert abs(sum(c.contributions.values()) - c.score) < 0.002


def test_owner_of_an_active_ticket_on_the_booking_keeps_it_over_a_better_score():
    owner = agent(7, regions=("EU",), skills=("P3",), cap=8, load=6)  # weak score: wrong region, skill, busy
    fresh = agent(22, cap=8, load=0)
    d = score_agents("ME", "P1", {7}, {7: 1302}, [fresh, owner], NOW, active_owner_rank={7: 0})
    assert d.agent_id == 7
    assert d.candidates[0].agent.id == 22  # the scores alone would have picked someone else
    assert d.reason.startswith("Keeps the booking with its owner")


def test_owner_off_shift_or_full_falls_back_to_scoring():
    full = agent(7, cap=2, load=2)
    away = agent(8, available=False)
    other = agent(22)
    d = score_agents("ME", "P1", {7, 8}, {7: 1, 8: 2}, [full, away, other], NOW, active_owner_rank={7: 0, 8: 0})
    assert d.agent_id == 22
    assert not d.reason.startswith("Keeps")


def test_owner_of_only_closed_linked_tickets_gets_the_bonus_not_the_rule():
    past = agent(7, regions=("EU",), skills=("P3",), load=6)
    fresh = agent(22)
    d = score_agents("ME", "P1", {7}, {7: 1}, [past, fresh], NOW, active_owner_rank={})
    assert d.agent_id == 22


def test_owner_of_the_same_booking_beats_owner_elsewhere_in_the_case():
    same_booking = agent(7, regions=("EU",), load=5)
    other_booking = agent(22)
    d = score_agents("ME", "P1", {7, 22}, {7: 1, 22: 2}, [other_booking, same_booking], NOW, active_owner_rank={22: 1, 7: 0})
    assert d.agent_id == 7
