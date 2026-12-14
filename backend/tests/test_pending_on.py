from datetime import UTC, datetime, timedelta

from app.db.models import Ticket
from app.tickets import pipeline, sla

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def test_limits_by_who_we_wait_on():
    assert sla.pause_cap("agency", "P3") is None and sla.pause_cap(None, "P1") is None
    assert sla.pause_cap("supplier", "P1") == timedelta(0)
    assert sla.pause_cap("team", "P3") == 4 * H and sla.pause_cap("supplier", "P4") == 8 * H
    assert sla.credited(10 * H, "supplier", "P3") == 4 * H and sla.credited(10 * H, "agency", "P3") == 10 * H


def _pending(priority, pending_on, waited):
    return Ticket(created_at=NOW - 2 * H, priority=priority, status="pending", pending_on=pending_on,
                  sla_paused_at=NOW - waited, sla_paused_seconds=0, region="ME")


def test_a_supplier_wait_pauses_until_its_limit_then_the_clock_runs():
    t = _pending("P3", "supplier", 2 * H)
    pipeline.apply_deadline(t, NOW)
    assert t.sla_paused  # within the 4h limit
    t = _pending("P3", "supplier", 6 * H)
    d = pipeline.apply_deadline(t, NOW)
    assert not t.sla_paused  # past the limit: running again
    plain = sla.compute_due(t.created_at, "P3", None, None, None)
    assert d.due_at == plain.due_at + 4 * H  # only the allowed 4h is credited
    t = _pending("P3", "agency", 6 * H)
    pipeline.apply_deadline(t, NOW)
    assert t.sla_paused  # the agency pauses without a limit
    t = _pending("P1", "supplier", 10 * timedelta(minutes=1))
    pipeline.apply_deadline(t, NOW)
    assert not t.sla_paused  # P1 never pauses for a supplier
