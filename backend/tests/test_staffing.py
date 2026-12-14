from datetime import UTC, datetime, timedelta

from app.reports import staffing as st
from app.tickets.routing import AgentSnapshot

START = datetime(2026, 12, 15, 0, 0, tzinfo=UTC)  # 04:00 in Dubai


def _agent(name, regions, start, end, available=True):
    return AgentSnapshot(id=hash(name) % 1000, name=name, regions=tuple(regions), priority_skills=("P1",), capacity=8, load=0,
                         shift_start_hour=start, shift_end_hour=end, available=available, languages=("en",))


def test_the_curve_spreads_a_day_and_risky_arrivals_add_load():
    assert abs(sum(st.CURVE) - 1) < 1e-9
    [row] = st.forecast({"ME": 96.0}, {}, set(), [], START)
    assert abs(row["expected_24h"] - 96.0) < 0.5
    busy = max(row["slots"], key=lambda s: s["expected"])
    assert 9 <= busy["local_hour"] <= 18  # Dubai business hours
    [with_arrivals] = st.forecast({"ME": 96.0}, {"ME": [START + timedelta(hours=8)] * 6}, set(), [], START)
    assert with_arrivals["expected_24h"] == row["expected_24h"] + 3.0  # six risky arrivals add three tickets
    [disrupted] = st.forecast({"ME": 96.0}, {}, {"ME"}, [], START)
    assert disrupted["slots"][0]["expected"] > row["slots"][0]["expected"]


def test_shortfalls_name_the_window_in_local_time():
    day_shift = _agent("Aisha", ["ME"], 4, 12)  # 08:00-16:00 Dubai
    [row] = st.forecast({"ME": 96.0}, {}, set(), [day_shift], START)
    assert row["shortfalls"], "evenings are uncovered"
    text = row["shortfalls"][0]["text"]
    assert text.startswith("Middle East is short") and "Dubai time" in text
    covered = [_agent(f"A{i}", ["ME"], 0, 24) for i in range(4)]
    [ok] = st.forecast({"ME": 96.0}, {}, set(), covered, START)
    assert ok["shortfalls"] == []


def test_two_region_agents_count_half_and_small_gaps_are_absorbed():
    priya = _agent("Priya", ["ME", "IN"], 0, 24)
    rows = {r["region"]: r for r in st.forecast({"ME": 10.0, "IN": 10.0}, {}, set(), [priya], START)}
    assert rows["ME"]["slots"][0]["on_shift"] == 0.5
    assert st.short_by(1.2, 1.0) == 0 and st.short_by(1.3, 1.0) == 1 and st.short_by(2.6, 0.5) == 2
    assert st.short_by(0.3, 0) == 1  # any real gap is at least one agent
