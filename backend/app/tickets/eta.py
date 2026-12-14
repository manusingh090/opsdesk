"""How long a case like this usually takes (resolution time shown to the agency).

From the last 90 days of resolved tickets: the median and the 80th percentile of the time
from creation to resolution, for the most specific group with enough history:
intent + priority + region, then intent + priority, then intent, then the whole desk.
A group needs at least 20 resolved tickets.

The agency sees "Cases like this are usually resolved within about 6 hours" and the time
that means for its ticket. Past the 80th percentile it says the case is taking longer than
usual; while the ticket waits on the agency it says so instead. It is history, not a
promise: the SLA is the commitment, and the text never claims more than the past shows.

The statistics are read across every agency (a system session; only the numbers leave it)
and cached for 10 minutes.
"""

import logging
import time as _time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS
from app.db.session import SYSTEM, session_for

log = logging.getLogger(__name__)

WINDOW = timedelta(days=90)
MIN_SAMPLE = 20
CACHE_SECONDS = 600
CLOSED = ("resolved", "closed")
REGION_LABEL = {"ME": "Middle East", "IN": "India", "EU": "Europe", "APAC": "Asia Pacific", "AM": "Americas"}

Key = tuple[str | None, str | None, str | None]  # intent, priority, region; None = any


@dataclass(frozen=True)
class Stat:
    median_s: float
    p80_s: float
    n: int


_cache: dict[str, Any] = {"at": -1e9, "stats": {}}

SQL = text(
    """
    SELECT intent, priority, region, GROUPING(intent, priority, region) AS g,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM resolved_at - created_at)) AS median_s,
           percentile_cont(0.8) WITHIN GROUP (ORDER BY extract(epoch FROM resolved_at - created_at)) AS p80_s,
           count(*) AS n
    FROM tickets
    WHERE resolved_at IS NOT NULL AND resolved_at >= :since AND resolved_at > created_at
    GROUP BY GROUPING SETS ((intent, priority, region), (intent, priority), (intent), ())
    """
)


def load(db: Session, now: datetime) -> dict[Key, Stat]:
    """Resolution-time statistics by group. ``db`` must see every agency's tickets."""
    out: dict[Key, Stat] = {}
    for intent, priority, region, g, med, p80, n in db.execute(SQL, {"since": now - WINDOW}):
        # GROUPING bits: 4 = intent rolled up, 2 = priority, 1 = region. A real NULL intent stays a group of its own.
        key = (None if g & 4 else intent or "", None if g & 2 else priority, None if g & 1 else region)
        out[key] = Stat(float(med), float(p80), int(n))
    return out


def stats(now: datetime) -> dict[Key, Stat]:
    if _time.monotonic() - _cache["at"] > CACHE_SECONDS:
        with session_for(SYSTEM) as db:
            _cache["stats"] = load(db, now)
        _cache["at"] = _time.monotonic()
    return _cache["stats"]


def clear_cache() -> None:
    _cache["at"] = -1e9


def pick(s: dict[Key, Stat], intent: str | None, priority: str | None, region: str | None) -> tuple[Stat, str] | None:
    """The most specific group with enough history, and a label for it."""
    i = intent or ""
    label = INTENTS.get(intent or "", "cases")
    for key, basis in (
        ((i, priority, region), f"{label} · {priority} · {REGION_LABEL.get(region or '', region or '')}"),
        ((i, priority, None), f"{label} · {priority}"),
        ((i, None, None), label),
        ((None, None, None), "all cases"),
    ):
        st = s.get(key)
        if st is not None and st.n >= MIN_SAMPLE:
            return st, basis
    return None


def human(seconds: float) -> str:
    h = seconds / 3600
    if h < 1:
        return f"about {max(round(seconds / 60 / 5) * 5, 5)} minutes"
    if h < 36:
        n = round(h)
        return f"about {n} hour{'s' if n != 1 else ''}"
    d = round(h / 24)
    return f"about {d} day{'s' if d != 1 else ''}"


def estimate(t: Any, now: datetime, s: dict[Key, Stat]) -> dict[str, Any] | None:  # noqa: ANN401
    """Pure: the estimate for one ticket, or None when it is closed or there is too little history."""
    if t.status in CLOSED or t.created_at is None:
        return None
    found = pick(s, t.intent, t.priority, t.region)
    if found is None:
        return None
    st, basis = found
    expected = t.created_at + timedelta(seconds=st.median_s)
    if t.status == "pending":
        state = "waiting_on_you"
    elif now > t.created_at + timedelta(seconds=st.p80_s):
        state = "longer_than_usual"
    else:
        state = "on_track"
    usual = human(st.median_s)
    text_ = {
        "on_track": f"Cases like this are usually resolved within {usual}.",
        "longer_than_usual": f"This is taking longer than usual: cases like this are usually resolved within {usual}.",
        "waiting_on_you": f"Waiting for your reply. Once you answer, cases like this are usually resolved within {usual}.",
    }[state]
    return {
        "state": state,
        "text": text_,
        "usual": usual,
        "median_seconds": round(st.median_s),
        "p80_seconds": round(st.p80_s),
        "expected_at": expected,
        "sample": st.n,
        "basis": basis,
    }


def for_ticket(t: Any, now: datetime) -> dict[str, Any] | None:  # noqa: ANN401
    """The estimate, or None. Never fails the request: without statistics there is simply no estimate."""
    if t.status in CLOSED:
        return None
    try:
        s = stats(now)
    except SQLAlchemyError:
        log.warning("resolution-time statistics unavailable", exc_info=True)
        return None
    return estimate(t, now, s)
