"""Pilot go/no-go gate (deck slide 5), measured from live data.

1. Repeat contacts linked into one case (target >= 60%)
   A repeat contact is a ticket on a booking (agency + TBOH) that already had an
   earlier ticket. It counts as linked if an automatic or agent-confirmed link joins
   it to an earlier ticket. Tickets that arrive without a TBOH can't be matched
   exactly; they are reported separately with how many suggestions agents confirmed.
2. Time to owner (target: median under 5 minutes)
   created_at -> first_assigned_at. Tickets still unowned count as waiting.
3. SLA breach rate (target: below the measured baseline)
   Share of tickets resolved after, or still open past, their travel-clock deadline.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.models import PilotSettings

PERIODS = 8

_LINK_SQL = """
WITH t AS (
    SELECT t.id, t.created_at,
        EXISTS (
            SELECT 1 FROM tickets p
            WHERE p.agency_id = t.agency_id AND p.tboh = t.tboh AND p.id <> t.id
              AND (p.created_at, p.id) < (t.created_at, t.id)
        ) AS is_repeat,
        EXISTS (
            SELECT 1 FROM ticket_links l
            JOIN tickets o ON o.id = CASE WHEN l.a_id = t.id THEN l.b_id ELSE l.a_id END
            WHERE (l.a_id = t.id OR l.b_id = t.id) AND l.status IN ('auto', 'confirmed')
              AND (o.created_at, o.id) < (t.created_at, t.id)
        ) AS linked
    FROM tickets t
    WHERE t.tboh IS NOT NULL AND t.created_at > :trend_start AND t.created_at <= :now
)
SELECT floor(extract(epoch FROM (:now - created_at)) / :period_s)::int AS pa,
       count(*) FILTER (WHERE is_repeat) AS repeats,
       count(*) FILTER (WHERE is_repeat AND linked) AS linked
FROM t GROUP BY 1
"""

_NO_TBOH_SQL = """
SELECT count(*) AS no_tboh,
       count(*) FILTER (WHERE EXISTS (
           SELECT 1 FROM ticket_links l
           WHERE (l.a_id = t.id OR l.b_id = t.id) AND l.kind = 'intent' AND l.status = 'confirmed'
       )) AS confirmed,
       (SELECT count(*) FROM tickets WHERE created_at >= :start AND created_at <= :now) AS total
FROM tickets t
WHERE t.tboh IS NULL AND t.created_at >= :start AND t.created_at <= :now
"""

_OWNER_SQL = """
SELECT floor(extract(epoch FROM (:now - created_at)) / :period_s)::int AS pa,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM first_assigned_at - created_at))
           FILTER (WHERE first_assigned_at IS NOT NULL) AS median_s,
       percentile_cont(0.9) WITHIN GROUP (ORDER BY extract(epoch FROM first_assigned_at - created_at))
           FILTER (WHERE first_assigned_at IS NOT NULL) AS p90_s,
       count(*) FILTER (WHERE first_assigned_at IS NOT NULL AND first_assigned_at - created_at <= :target) AS within,
       count(*) FILTER (WHERE first_assigned_at IS NOT NULL) AS owned,
       count(*) FILTER (WHERE first_assigned_at IS NULL AND status IN ('new', 'open', 'pending')) AS waiting
FROM tickets
WHERE created_at > :trend_start AND created_at <= :now
GROUP BY 1
"""

_BREACH_SQL = """
SELECT floor(extract(epoch FROM (:now - created_at)) / :period_s)::int AS pa,
       count(*) FILTER (WHERE sla_due_at IS NOT NULL AND coalesce(resolved_at, :now) > sla_due_at) AS breached,
       count(*) FILTER (WHERE sla_due_at IS NOT NULL) AS measured,
       count(*) FILTER (WHERE status = 'escalated' OR escalated_at IS NOT NULL) AS escalated
FROM tickets
WHERE created_at > :trend_start AND created_at <= :now
GROUP BY 1
"""


def settings(db: Session) -> PilotSettings:
    return db.get(PilotSettings, 1) or PilotSettings(
        id=1, link_target=0.6, owner_minutes_target=5.0, breach_baseline=0.21,
        baseline_note="Illustrative. Replace with the week-1 Zendesk measurement.", updated_by_label="default",
    )


def _by_period(rows, key: str) -> dict[int, Any]:  # noqa: ANN001
    return {r["pa"]: r[key] for r in rows if r["pa"] is not None and 0 <= r["pa"] < PERIODS}


def _series(values: dict[int, Any]) -> list[Any]:
    return [values.get(PERIODS - 1 - i) for i in range(PERIODS)]  # oldest -> newest


def _ratio(a: int | None, b: int | None) -> float | None:
    return round(a / b, 3) if a is not None and b else None


def gate_status(value: float | None, target: float, higher_is_better: bool) -> str:
    if value is None:
        return "no_data"
    ok = value >= target if higher_is_better else value <= target
    return "pass" if ok else "fail"


def compute(db: Session, days: int, now: datetime) -> dict[str, Any]:
    cfg = settings(db)
    period = timedelta(days=days)
    p = {
        "now": now,
        "start": now - period,
        "trend_start": now - PERIODS * period,
        "period_s": period.total_seconds(),
        "target": timedelta(minutes=cfg.owner_minutes_target),
    }

    link_rows = db.execute(text(_LINK_SQL), p).mappings().all()
    repeats, linked = _by_period(link_rows, "repeats"), _by_period(link_rows, "linked")
    link_trend = [_ratio(linked.get(k), repeats.get(k)) for k in range(PERIODS)][::-1]
    no_tboh = db.execute(text(_NO_TBOH_SQL), p).mappings().one()

    owner_rows = db.execute(text(_OWNER_SQL), p).mappings().all()
    med = _by_period(owner_rows, "median_s")
    p90 = _by_period(owner_rows, "p90_s")
    within, owned, waiting = (_by_period(owner_rows, k) for k in ("within", "owned", "waiting"))
    owner_minutes = round(med[0] / 60, 2) if med.get(0) is not None else None

    breach_rows = db.execute(text(_BREACH_SQL), p).mappings().all()
    breached, measured = _by_period(breach_rows, "breached"), _by_period(breach_rows, "measured")
    breach_rate = _ratio(breached.get(0), measured.get(0))

    link_rate = _ratio(linked.get(0), repeats.get(0))
    gates = [
        {
            "key": "auto_link",
            "label": "Repeat contacts linked into one case",
            "value": link_rate,
            "unit": "ratio",
            "target": cfg.link_target,
            "target_label": f"≥ {round(cfg.link_target * 100)}%",
            "status": gate_status(link_rate, cfg.link_target, True),
            "trend": link_trend,
            "detail": {
                "repeat_contacts": repeats.get(0, 0),
                "linked": linked.get(0, 0),
                "without_tboh": no_tboh["no_tboh"],
                "without_tboh_share": _ratio(no_tboh["no_tboh"], no_tboh["total"]),
                "suggestions_confirmed": no_tboh["confirmed"],
            },
        },
        {
            "key": "time_to_owner",
            "label": "Median time to owner",
            "value": owner_minutes,
            "unit": "minutes",
            "target": cfg.owner_minutes_target,
            "target_label": f"< {cfg.owner_minutes_target:g} min",
            "status": gate_status(owner_minutes, cfg.owner_minutes_target, False),
            "trend": [round(v / 60, 2) if v is not None else None for v in _series(med)],
            "detail": {
                "p90_minutes": round(p90[0] / 60, 1) if p90.get(0) is not None else None,
                "owned_within_target": _ratio(within.get(0), owned.get(0)),
                "waiting_unowned": waiting.get(0, 0),
                "owned": owned.get(0, 0),
            },
        },
        {
            "key": "sla_breach",
            "label": "SLA breach rate",
            "value": breach_rate,
            "unit": "ratio",
            "target": cfg.breach_baseline,
            "target_label": f"below baseline {round(cfg.breach_baseline * 100)}%",
            "status": gate_status(breach_rate, cfg.breach_baseline, False),
            "trend": [_ratio(breached.get(k), measured.get(k)) for k in range(PERIODS)][::-1],
            "detail": {"breached": breached.get(0, 0), "measured": measured.get(0, 0)},
        },
    ]
    passing = sum(g["status"] == "pass" for g in gates)
    return {
        "period": {"days": days, "start": p["start"], "end": now},
        "gates": gates,
        "passing": passing,
        "verdict": "go" if passing == len(gates) else "hold",
        "settings": {
            "link_target": cfg.link_target,
            "owner_minutes_target": cfg.owner_minutes_target,
            "breach_baseline": cfg.breach_baseline,
            "baseline_note": cfg.baseline_note,
            "updated_by": cfg.updated_by_label,
            "updated_at": cfg.updated_at,
        },
    }
