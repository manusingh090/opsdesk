"""Agency health and churn warning: which agencies are unhappy enough to take their business elsewhere.

One score per agency out of 100, from signals OpsDesk already has over the last 30 days.
Each factor loses points, capped, so one bad week cannot zero an account:

- repeat contacts: share of new tickets that came back about something already raised
  (linked to an earlier ticket on the same booking): up to 25 points;
- SLA missed: share of resolved tickets past their deadline: up to 25;
- low ratings: share of answered surveys scoring 1 or 2: up to 20;
- broken promises: 6 points each, up to 15;
- refunds late in the booking system right now: 4 points each plus 1 per ₹50,000, up to 15;
- open escalations right now: 3 each, up to 9.

80 and above is healthy, 60 to 79 is "watch", below 60 is "at risk". The trend compares the
first four factors with the 30 days before, so a falling account shows even before it is
at risk. Shares need a minimum number of tickets or answers before they count.
"""

import time as _time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_STATUSES, Agency, Booking, Promise, Survey, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.tickets.money import fmt, to_inr

WINDOW = timedelta(days=30)
HEALTHY, WATCH = 80, 60
MIN_TICKETS, MIN_ANSWERS = 5, 3
CACHE_SECONDS = 120  # short: a reseed in another process should show within two minutes
LATE_REFUND_STATUSES = ("requested", "with_supplier", "approved")

_cache: dict[str, Any] = {"at": -1e9, "by_agency": {}}


@dataclass
class Facts:
    tickets: int = 0
    repeats: int = 0
    resolved_with_sla: int = 0
    missed: int = 0
    answered: int = 0
    low: int = 0
    broken: int = 0
    late_refunds: int = 0
    late_refund_inr: float = 0.0
    escalations: int = 0


def _pct(n: int, d: int) -> str:
    return f"{round(100 * n / d)}%"


def _comparable(f: Facts) -> list[tuple[int, str]]:
    """The factors that can be compared with an earlier window: (points lost, why)."""
    out = []
    if f.tickets >= MIN_TICKETS and f.repeats:
        out.append((min(25, round(f.repeats / f.tickets * 60)),
                    f"{_pct(f.repeats, f.tickets)} of tickets were repeat contacts ({f.repeats} of {f.tickets})"))
    if f.resolved_with_sla >= MIN_TICKETS and f.missed:
        out.append((min(25, round(f.missed / f.resolved_with_sla * 70)),
                    f"{_pct(f.missed, f.resolved_with_sla)} of resolved tickets missed the SLA"))
    if f.answered >= MIN_ANSWERS and f.low:
        out.append((min(20, round(f.low / f.answered * 60)),
                    f"{f.low} of {f.answered} ratings were 1 or 2 out of 5"))
    if f.broken:
        out.append((min(15, 6 * f.broken), f"{f.broken} promise{'s' if f.broken != 1 else ''} to them broken"))
    return out


def score(f: Facts, previous: Facts | None = None) -> dict[str, Any]:
    """Pure: the score, its level, the reasons (largest first) and the trend."""
    lost = _comparable(f)
    if f.late_refunds:
        lost.append((min(15, 4 * f.late_refunds + int(f.late_refund_inr // 50_000)),
                     f"{f.late_refunds} refund{'s' if f.late_refunds != 1 else ''} late ({fmt(f.late_refund_inr)} owed)"))
    if f.escalations:
        lost.append((min(9, 3 * f.escalations), f"{f.escalations} ticket{'s' if f.escalations != 1 else ''} escalated now"))
    lost = [x for x in lost if x[0] > 0]
    lost.sort(key=lambda x: -x[0])
    total = max(0, 100 - sum(p for p, _ in lost))
    level = "healthy" if total >= HEALTHY else "watch" if total >= WATCH else "at_risk"
    trend = None
    if previous is not None:
        now_part = 100 - sum(p for p, _ in _comparable(f))
        before = 100 - sum(p for p, _ in _comparable(previous))
        trend = {"before": before, "now": now_part, "change": now_part - before,
                 "direction": "falling" if now_part <= before - 8 else "rising" if now_part >= before + 8 else "steady"}
    return {
        "score": total,
        "level": level,
        "reasons": [{"points": p, "why": w} for p, w in lost],
        "trend": trend,
    }


REPEATS_SQL = text("""
WITH lk AS (
    SELECT a_id AS t_id, b_id AS o_id FROM ticket_links
    WHERE status IN ('auto', 'confirmed') AND kind IN ('tboh', 'group', 'manual')
    UNION ALL
    SELECT b_id, a_id FROM ticket_links
    WHERE status IN ('auto', 'confirmed') AND kind IN ('tboh', 'group', 'manual')
)
SELECT t.agency_id, count(DISTINCT t.id)
FROM tickets t
JOIN lk ON lk.t_id = t.id
JOIN tickets e ON e.id = lk.o_id
WHERE t.created_at >= :start AND t.created_at < :end AND e.created_at < t.created_at
GROUP BY t.agency_id
""")


def repeat_counts(db: Session, start: datetime, end: datetime) -> dict[int, int]:
    """New tickets in [start, end) linked to an earlier ticket on the same booking or group, per agency.

    Plain joins on purpose: written as EXISTS (in a WHERE or a FILTER), Postgres can pick a plan
    that runs for minutes once the link table grows."""
    return {aid: n for aid, n in db.execute(REPEATS_SQL, {"start": start, "end": end}).all()}


def _facts(db: Session, start: datetime, end: datetime, now: datetime, current: bool) -> dict[int, Facts]:
    out: dict[int, Facts] = {}

    def f(aid: int) -> Facts:
        return out.setdefault(aid, Facts())

    repeats = repeat_counts(db, start, end)
    for aid, n in db.execute(
        select(Ticket.agency_id, func.count()).where(Ticket.created_at >= start, Ticket.created_at < end).group_by(Ticket.agency_id)
    ):
        f(aid).tickets, f(aid).repeats = n, repeats.get(aid, 0)
    for aid, done, missed in db.execute(
        select(Ticket.agency_id, func.count(), func.count().filter(Ticket.resolved_at > Ticket.sla_due_at))
        .where(Ticket.resolved_at >= start, Ticket.resolved_at < end, Ticket.sla_due_at.is_not(None))
        .group_by(Ticket.agency_id)
    ):
        f(aid).resolved_with_sla, f(aid).missed = done, missed
    for aid, answered, low in db.execute(
        select(Survey.agency_id, func.count(), func.count().filter(Survey.csat <= 2))
        .where(Survey.answered_at >= start, Survey.answered_at < end, Survey.csat.is_not(None))
        .group_by(Survey.agency_id)
    ):
        f(aid).answered, f(aid).low = answered, low
    for aid, broken in db.execute(
        select(Promise.agency_id, func.count())
        .where(Promise.status == "broken", Promise.closed_at >= start, Promise.closed_at < end).group_by(Promise.agency_id)
    ):
        f(aid).broken = broken
    if current:
        for b in db.scalars(
            select(Booking).where(Booking.refund_status.in_(LATE_REFUND_STATUSES), Booking.refund_eta < now)
        ):
            f(b.agency_id).late_refunds += 1
            f(b.agency_id).late_refund_inr += to_inr(b.refund_amount or 0.0, b.currency or "INR")
        for aid, n in db.execute(
            select(Ticket.agency_id, func.count()).where(Ticket.status == "escalated").group_by(Ticket.agency_id)
        ):
            f(aid).escalations = n
    return out


def compute(db: Session, now: datetime | None = None) -> list[dict[str, Any]]:
    """Every agency, least healthy first. ``db`` must see every agency (staff or system)."""
    now = now or utcnow()
    current = _facts(db, now - WINDOW, now, now, True)
    previous = _facts(db, now - 2 * WINDOW, now - WINDOW, now, False)
    out = []
    for a in db.scalars(select(Agency).order_by(Agency.name)):
        f = current.get(a.id, Facts())
        s = score(f, previous.get(a.id, Facts()))
        out.append({
            "id": a.id, "name": a.name, "city": a.city, "region": a.region, "tier": a.tier,
            **s,
            "tickets": f.tickets,
            "open": None,
        })
    open_counts = dict(db.execute(
        select(Ticket.agency_id, func.count()).where(Ticket.status.in_(ACTIVE_STATUSES)).group_by(Ticket.agency_id)
    ).all())
    for row in out:
        row["open"] = open_counts.get(row["id"], 0)
    out.sort(key=lambda r: (r["score"], r["name"]))
    return out


def for_agency(agency_id: int, now: datetime | None = None) -> dict[str, Any] | None:
    """One agency's health for the ticket header, cached for 2 minutes (system session)."""
    if _time.monotonic() - _cache["at"] > CACHE_SECONDS:
        with session_for(SYSTEM) as db:
            _cache["by_agency"] = {r["id"]: r for r in compute(db, now)}
        _cache["at"] = _time.monotonic()
    return _cache["by_agency"].get(agency_id)


def clear_cache() -> None:
    _cache["at"] = -1e9
