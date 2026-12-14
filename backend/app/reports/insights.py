"""Insight loop (Problem 5): themes from conversations, trends, and a path to the backlog.

* Every ticket carries a theme (from its intent, re-tagged when an agent corrects it).
* Per theme: volume vs the previous period, an 8-period trend, repeat-contact rate,
  SLA-missed rate, median time to resolve, agencies affected and sample tickets.
* "Top phrases" are mined from the ticket text with class-based TF-IDF: one document
  per theme, so a phrase scores high when it is frequent in that theme and rare in
  the others. No LLM, no per-seat AI add-on, and the method is explainable.
* Low-confidence classifications are surfaced as "needs a theme" (candidate new themes).
"""

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS, THEMES
from app.db.models import ACTIVE_STATUSES, BacklogItem, Ticket
from app.tickets.money import inr_sql

THEME_TO_INTENT = {v: k for k, v in THEMES.items()}
RISING_MIN_COUNT = 20
RISING_MIN_CHANGE = 0.25
TREND_PERIODS = 8
PHRASE_SAMPLE = 20000

_THEME_SQL = """
WITH repeat_keys AS (
    SELECT agency_id, tboh FROM tickets WHERE tboh IS NOT NULL GROUP BY agency_id, tboh HAVING count(*) > 1
)
SELECT th AS theme,
    count(*) FILTER (WHERE t.created_at >= :start) AS cur,
    count(*) FILTER (WHERE t.created_at < :start) AS prev,
    count(*) FILTER (WHERE t.created_at >= :start AND r.tboh IS NOT NULL) AS repeat,
    count(*) FILTER (WHERE t.created_at >= :start AND t.sla_due_at IS NOT NULL
                       AND coalesce(t.resolved_at, :now) > t.sla_due_at) AS missed,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM t.resolved_at - t.created_at))
        FILTER (WHERE t.created_at >= :start AND t.resolved_at IS NOT NULL) AS median_resolve_s,
    count(DISTINCT t.agency_id) FILTER (WHERE t.created_at >= :start) AS agencies
FROM tickets t
CROSS JOIN LATERAL unnest(t.themes) AS th
LEFT JOIN repeat_keys r ON r.agency_id = t.agency_id AND r.tboh = t.tboh
WHERE t.created_at >= :prev_start AND t.created_at <= :now
GROUP BY th
"""

_KPI_SQL = """
WITH repeat_keys AS (
    SELECT agency_id, tboh FROM tickets WHERE tboh IS NOT NULL GROUP BY agency_id, tboh HAVING count(*) > 1
)
SELECT
    count(*) FILTER (WHERE t.created_at >= :start) AS cur,
    count(*) FILTER (WHERE t.created_at < :start) AS prev,
    count(*) FILTER (WHERE t.created_at >= :start AND r.tboh IS NOT NULL) AS repeat,
    count(*) FILTER (WHERE t.created_at >= :start AND t.sla_due_at IS NOT NULL
                       AND coalesce(t.resolved_at, :now) > t.sla_due_at) AS missed,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM t.resolved_at - t.created_at))
        FILTER (WHERE t.created_at >= :start AND t.resolved_at IS NOT NULL) AS median_resolve_s
FROM tickets t
LEFT JOIN repeat_keys r ON r.agency_id = t.agency_id AND r.tboh = t.tboh
WHERE t.created_at >= :prev_start AND t.created_at <= :now
"""

_TREND_SQL = """
SELECT th AS theme, floor(extract(epoch FROM (:now - t.created_at)) / :period_s)::int AS periods_ago, count(*) AS n
FROM tickets t CROSS JOIN LATERAL unnest(t.themes) AS th
WHERE t.created_at > :trend_start AND t.created_at <= :now
GROUP BY 1, 2
"""

_SAMPLES_SQL = """
SELECT theme, id, title, status, created_at, agency FROM (
    SELECT th AS theme, t.id, t.title, t.status, t.created_at, a.name AS agency,
           row_number() OVER (PARTITION BY th ORDER BY t.created_at DESC) AS rn
    FROM tickets t CROSS JOIN LATERAL unnest(t.themes) AS th
    JOIN agencies a ON a.id = t.agency_id
    WHERE t.created_at >= :start AND t.created_at <= :now
) s WHERE rn <= 3
"""

_TEXT_SQL = """
SELECT th AS theme, t.title || ' ' || t.description AS body
FROM tickets t CROSS JOIN LATERAL unnest(t.themes) AS th
WHERE t.created_at >= :start AND t.created_at <= :now
ORDER BY t.created_at DESC
LIMIT :limit
"""

_REVIEW_SQL = """
SELECT t.id, t.title, t.intent, t.intent_confidence, t.created_at, a.name AS agency, count(*) OVER () AS total
FROM tickets t JOIN agencies a ON a.id = t.agency_id
WHERE t.created_at >= :start AND t.created_at <= :now AND t.intent_source = 'auto_low'
ORDER BY t.created_at DESC
LIMIT 5
"""


def mine_phrases(texts_by_theme: dict[str, list[str]], k: int = 4) -> dict[str, list[str]]:
    """Class-based TF-IDF: phrases that characterise each theme compared with the others."""
    themes = [t for t, xs in texts_by_theme.items() if xs]
    out: dict[str, list[str]] = {t: [] for t in texts_by_theme}
    if len(themes) < 2:
        return out
    vec = TfidfVectorizer(
        ngram_range=(2, 3), stop_words="english", sublinear_tf=True, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]+\b"
    )
    matrix = vec.fit_transform([" ".join(texts_by_theme[t]) for t in themes])
    terms = vec.get_feature_names_out()
    for row, theme in enumerate(themes):
        scores = matrix.getrow(row).toarray().ravel()
        picked: list[str] = []
        for i in scores.argsort()[::-1]:
            if scores[i] <= 0 or len(picked) >= k:
                break
            term = str(terms[i])
            if any(term in p or p in term for p in picked):  # skip overlapping n-grams
                continue
            picked.append(term)
        out[theme] = picked
    return out


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def _change(cur: int, prev: int) -> float | None:
    return round((cur - prev) / prev, 3) if prev else None


def _hours(seconds: float | None) -> float | None:
    return round(seconds / 3600, 1) if seconds is not None else None


def compute(db: Session, days: int, now: datetime) -> dict[str, Any]:
    period = timedelta(days=days)
    start, prev_start = now - period, now - 2 * period
    params = {"start": start, "prev_start": prev_start, "now": now}

    kpi = db.execute(text(_KPI_SQL), params).mappings().one()
    rows = db.execute(text(_THEME_SQL), params).mappings().all()

    trend: dict[str, list[int]] = defaultdict(lambda: [0] * TREND_PERIODS)
    for r in db.execute(
        text(_TREND_SQL),
        {"now": now, "period_s": period.total_seconds(), "trend_start": now - TREND_PERIODS * period},
    ).mappings():
        if 0 <= r["periods_ago"] < TREND_PERIODS:
            trend[r["theme"]][TREND_PERIODS - 1 - r["periods_ago"]] = r["n"]  # oldest -> newest

    samples: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in db.execute(text(_SAMPLES_SQL), params).mappings():
        samples[r["theme"]].append(
            {"id": r["id"], "title": r["title"], "status": r["status"], "created_at": r["created_at"], "agency": r["agency"]}
        )

    texts: dict[str, list[str]] = defaultdict(list)
    for r in db.execute(text(_TEXT_SQL), {**params, "limit": PHRASE_SAMPLE}).mappings():
        texts[r["theme"]].append(r["body"])
    phrases = mine_phrases(dict(texts))

    backlog: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for b in db.scalars(select(BacklogItem).order_by(BacklogItem.created_at.desc())):
        backlog[b.theme].append({"id": b.id, "ref": b.ref, "title": b.title, "created_at": b.created_at, "created_by": b.created_by_label})

    total = kpi["cur"] or 0
    themes = []
    for r in rows:
        cur, prev = r["cur"] or 0, r["prev"] or 0
        if cur == 0 and prev == 0:
            continue
        change = _change(cur, prev)
        intent = THEME_TO_INTENT.get(r["theme"])
        themes.append(
            {
                "theme": r["theme"],
                "intent": intent,
                "label": INTENTS.get(intent, r["theme"]) if intent else r["theme"],
                "count": cur,
                "prev": prev,
                "change": change,
                "rising": cur >= RISING_MIN_COUNT and change is not None and change >= RISING_MIN_CHANGE,
                "share": _rate(cur, total),
                "repeat_rate": _rate(r["repeat"] or 0, cur),
                "sla_missed_rate": _rate(r["missed"] or 0, cur),
                "median_resolve_hours": _hours(r["median_resolve_s"]),
                "agencies": r["agencies"] or 0,
                "trend": trend[r["theme"]],
                "phrases": phrases.get(r["theme"], []),
                "samples": samples.get(r["theme"], []),
                "backlog": backlog.get(r["theme"], []),
            }
        )
    themes.sort(key=lambda t: (-t["count"], t["theme"]))

    # Money at stake in open tickets, per theme and in total (INR-converted with the demo rates).
    inr = inr_sql(Ticket.booking_amount, Ticket.booking_currency)
    theme_col = func.unnest(Ticket.themes).label("theme")
    open_value = dict(
        db.execute(
            select(theme_col, func.sum(inr))
            .where(Ticket.status.in_(ACTIVE_STATUSES), Ticket.booking_amount.is_not(None))
            .group_by("theme")
        ).all()
    )
    open_value_total = db.scalar(
        select(func.coalesce(func.sum(inr), 0.0)).where(Ticket.status.in_(ACTIVE_STATUSES), Ticket.booking_amount.is_not(None))
    )
    for th in themes:
        th["open_value_inr"] = round(float(open_value.get(th["theme"]) or 0.0), 2)

    review = db.execute(text(_REVIEW_SQL), params).mappings().all()
    return {
        "period": {"days": days, "start": start, "end": now},
        "kpis": {
            "tickets": total,
            "tickets_prev": kpi["prev"] or 0,
            "change": _change(total, kpi["prev"] or 0),
            "repeat_rate": _rate(kpi["repeat"] or 0, total),
            "sla_missed_rate": _rate(kpi["missed"] or 0, total),
            "median_resolve_hours": _hours(kpi["median_resolve_s"]),
            "open_value_inr": round(float(open_value_total or 0.0), 2),
        },
        "themes": themes,
        "needs_review": {
            "count": review[0]["total"] if review else 0,
            "samples": [
                {
                    "id": r["id"], "title": r["title"], "agency": r["agency"], "created_at": r["created_at"],
                    "intent_label": INTENTS.get(r["intent"], r["intent"]), "confidence": r["intent_confidence"],
                }
                for r in review
            ],
        },
    }
