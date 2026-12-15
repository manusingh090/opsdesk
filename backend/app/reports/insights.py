"""Insight loop (Problem 5): themes from conversations, trends, and a path to the backlog.

* Every ticket carries a theme (from its intent, re-tagged when an agent corrects it).
* Per theme: volume vs the previous period, an 8-period trend, repeat-contact rate,
  SLA-missed rate, median time to resolve, agencies affected and sample tickets.
* "Top phrases" are mined from the ticket text with class-based TF-IDF: one document
  per theme, so a phrase scores high when it is frequent in that theme and rare in
  the others. No LLM, no per-seat AI add-on, and the method is explainable.
* Low-confidence classifications are surfaced as "needs a theme" (candidate new themes).
"""

import math
import re
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS, THEMES, TRAINING_EXAMPLES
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
        ngram_range=(2, 3), stop_words="english", sublinear_tf=True, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]+\b"  # noqa: S106 (a regex, not a password)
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


# Emerging themes: phrases that keep coming up in tickets the classifier could not place,
# and that the intent taxonomy does not use. Explainable on purpose: each is a phrase and
# the tickets that contain it.
EMERGING_MIN_TICKETS = 8
EMERGING_MIN_LIFT = 3.0
EMERGING_EVERYDAY = 0.08  # a word in 8%+ of all tickets does not name a theme
EMERGING_NAME_LIFT = 2.0  # a word may name a theme at a lower bar than a phrase needs to form one
EMERGING_MERGE = 0.3  # phrases sharing 30% of their tickets are one theme
_WORD = r"(?u)\b[a-zA-Z][a-zA-Z]+\b"


def _taxonomy_phrases() -> set[str]:
    vec = CountVectorizer(ngram_range=(2, 2), stop_words="english", token_pattern=_WORD, binary=True)
    vec.fit([x for xs in TRAINING_EXAMPLES.values() for x in xs])
    return set(vec.get_feature_names_out())


_BREAK = "zzbreak"


def _sentences(text: str) -> str:
    return re.sub(r"[.!?;:]+\s+|\n+", f" {_BREAK} ", text)


def emerging_themes(unplaced: list[tuple[int, str, datetime]], all_texts: list[str], now: datetime, k: int = 5) -> list[dict[str, Any]]:
    """Pure: ``unplaced`` are (id, text, created_at) of low-confidence tickets; ``all_texts`` every ticket in the window.

    Phrases (word pairs) common among unplaced tickets, rare elsewhere and unused by the intent
    taxonomy are grouped when they share tickets; each group is named by its two most
    distinctive words, in the case the tickets use."""
    if len(unplaced) < EMERGING_MIN_TICKETS:
        return []
    # Word pairs never span sentences: "…to the hotel. Please treat as priority" is not a "hotel treat".
    texts = [_sentences(t) for _i, t, _c in unplaced]
    all_texts = [_sentences(t) for t in all_texts]

    def counts(ngram: tuple[int, int], min_df: int) -> tuple[Any, Any]:
        v = CountVectorizer(ngram_range=ngram, stop_words="english", token_pattern=_WORD, binary=True, min_df=min_df)
        try:
            return v.fit_transform(texts), v
        except ValueError:  # nothing reaches min_df
            return None, None

    m, vec = counts((2, 2), EMERGING_MIN_TICKETS)
    if m is None:
        return []
    terms = vec.get_feature_names_out()
    known = _taxonomy_phrases()
    bg = CountVectorizer(vocabulary=terms, ngram_range=(2, 2), stop_words="english", token_pattern=_WORD, binary=True)
    bg_df = bg.transform(all_texts).sum(axis=0).A1 if all_texts else None
    df = m.sum(axis=0).A1

    def lift(n: float, n_bg: float) -> float:
        return (n / len(unplaced)) / ((n_bg / len(all_texts)) if all_texts and n_bg else 1e-9)

    groups: list[set[int]] = []
    valid: list[int] = []
    for j in df.argsort()[::-1]:
        if df[j] < EMERGING_MIN_TICKETS or str(terms[j]) in known or _BREAK in str(terms[j]) \
                or lift(df[j], bg_df[j] if bg_df is not None else 0) < EMERGING_MIN_LIFT:
            continue
        valid.append(j)
        rows = set(m[:, j].nonzero()[0].tolist())
        home = next((g for g in groups if len(rows & g) >= EMERGING_MERGE * min(len(rows), len(g))), None)
        if home is not None:
            home |= rows
        else:
            groups.append(rows)

    uni, uvec = counts((1, 1), 1)
    words = uvec.get_feature_names_out()
    ubg = CountVectorizer(vocabulary=words, stop_words="english", token_pattern=_WORD, binary=True)
    ubg_df = ubg.transform(all_texts).sum(axis=0).A1 if all_texts else None
    def top_words(rows: set[int]) -> list[str]:
        """The group's two most distinctive words (common in it, rare elsewhere)."""
        n = uni[sorted(rows)].sum(axis=0).A1
        scored = []
        for w in n.nonzero()[0]:
            lf = lift(n[w], ubg_df[w] if ubg_df is not None else 0)
            if lf >= EMERGING_NAME_LIFT:
                scored.append((n[w] * math.log(lf), w))
        return [str(words[w]) for _sc, w in sorted(scored, reverse=True)[:2]]

    def related(a: list[str], b: list[str]) -> bool:  # "gst" and "gstin" count as the same word
        return any(x.startswith(y) or y.startswith(x) for x in a for y in b if min(len(x), len(y)) >= 3)

    # Groups that share a distinctive word ("visa", "GST", "airport") are one theme, even when
    # their tickets share no word pair.
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                if related(top_words(groups[i]), top_words(groups[j])):
                    groups[i] |= groups.pop(j)
                    merged = True
                    break
            if merged:
                break

    out = []
    for rows in sorted(groups, key=len, reverse=True)[:k]:
        top = top_words(rows)
        tickets = sorted((unplaced[r] for r in rows), key=lambda x: x[2], reverse=True)
        # Name: the group's most common word pair without an everyday word ("hotel" is in most tickets).
        share = {str(words[w]): (ubg_df[w] / len(all_texts)) if ubg_df is not None and all_texts else 0.0 for w in range(len(words))}
        within = m[sorted(rows)][:, valid].sum(axis=0).A1
        for c in within.argsort()[::-1]:
            pair = str(terms[valid[int(c)]]).split()
            if within[c] > 0 and all(share.get(w, 0.0) < EMERGING_EVERYDAY for w in pair):
                top = pair
                break
        cased: dict[str, str] = {}
        where: dict[str, list[int]] = {w: [] for w in top}
        for _i, t, _c in tickets:
            low = t.lower()
            for w in re.findall(_WORD, t):
                cased.setdefault(w.lower(), w if w.isupper() else w.lower())
            for w in top:
                if w in low:
                    where[w].append(low.find(w))
        top.sort(key=lambda w: sum(where[w]) / len(where[w]) if where[w] else 999)  # in the order the tickets use them
        label = " ".join(cased.get(w, w) for w in top)
        last7 = sum(1 for _i, _t, c in tickets if c >= now - timedelta(days=7))
        prev7 = sum(1 for _i, _t, c in tickets if now - timedelta(days=14) <= c < now - timedelta(days=7))
        out.append({
            "label": label[:1].upper() + label[1:], "words": top, "tickets": len(tickets), "last_7": last7, "prev_7": prev7,
            "rising": last7 >= 5 and last7 >= 2 * prev7,
            "samples": [{"id": i, "title": t.split(". ")[0][:120]} for i, t, _c in tickets[:3]],
        })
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
        "emerging": emerging_themes(
            [(r.id, f"{r.title}. {r.description}", r.created_at) for r in db.execute(
                select(Ticket.id, Ticket.title, Ticket.description, Ticket.created_at)
                .where(Ticket.created_at >= start, Ticket.created_at <= now, Ticket.intent_source == "auto_low")
            )],
            [f"{t}. {d}" for t, d in db.execute(
                select(Ticket.title, Ticket.description).where(Ticket.created_at >= start, Ticket.created_at <= now)
            )],
            now,
        ),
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
