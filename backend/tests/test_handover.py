from datetime import UTC, datetime, timedelta

from app.ai import handover, llm
from app.db.models import Ticket
from tests.fake_llm import FakeLLM

NOW = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
H = timedelta(hours=1)


def _t(**kw) -> Ticket:
    base = {"id": 1, "status": "open", "priority": "P3", "escalation_reason": None, "sla_paused_at": None, "check_in": None}
    base.update(kw)
    return Ticket(**base)


def test_next_step_reads_who_is_waiting_on_whom():
    t = _t()
    assert handover.next_step(t, NOW, NOW - 2 * H, NOW - 5 * H, []) == ("Agency replied 2h ago and needs an answer", "act")
    assert handover.next_step(t, NOW, None, None, [])[1] == "act"  # nothing sent yet
    assert handover.next_step(t, NOW, None, NOW - H, [("BlueWave Beds", "outbound", NOW - 3 * H)]) == ("Waiting for BlueWave Beds since 3h ago", "waiting")
    assert handover.next_step(t, NOW, None, NOW - H, [("BlueWave Beds", "inbound", NOW - 30 * timedelta(minutes=1))])[1] == "act"
    pending = _t(status="pending", sla_paused_at=NOW - 2 * H)
    assert handover.next_step(pending, NOW, None, NOW - 2 * H, []) == ("Waiting for the agency since 2h ago (SLA paused)", "waiting")
    assert handover.next_step(_t(status="escalated", escalation_reason="SLA breached"), NOW, NOW, None, [])[1] == "watch"


def test_flags_mark_what_is_urgent():
    t = _t(priority="P1", check_in=NOW + 5 * H)
    assert handover.flags_for(t, "at_risk", NOW, NOW + 2 * H) == ["SLA at risk", "check-in in 5h", "P1", "reminder at 20:00 UTC"]
    assert handover.flags_for(_t(), "on_track", NOW, NOW + 20 * H) == []


def _item(i: int, group: str = "act", flags=None) -> handover.Item:
    return handover.Item(id=i, title=f"T{i}", agency="Skyline", priority="P2", status="open", tboh=None, sla_state="on_track",
                         sla_due_at=NOW + H, check_in=None, next_step="Reply", group=group, flags=flags or [])


def test_headline_counts():
    items = [_item(1, flags=["SLA at risk"]), _item(2, "waiting"), _item(3, "watch")]
    assert handover.headline(items) == "3 open tickets, 1 to act on first, 1 waiting on others, 1 with the SLA at risk or breached."
    assert handover.headline([]) == "No open tickets to hand over."


def test_ai_summary_rejects_tickets_that_are_not_in_the_handover():
    items = [_item(1001), _item(1002)]
    good = FakeLLM([{"summary": "- #1001 reply first", "ticket_ids": [1001]}])
    with llm.use_backend(good):
        assert handover.ai_summary(items, NOW) == ("- #1001 reply first", "ok")
    bad = FakeLLM([{"summary": "- #9999 invented", "ticket_ids": [9999]}])
    with llm.use_backend(bad):
        assert handover.ai_summary(items, NOW)[0] is None
