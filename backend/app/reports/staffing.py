"""Staffing forecast (Problem 2): tickets expected per region per hour tomorrow, against who is on shift.

Expected tickets for each region and each of the next 24 hours:

- the region's average tickets a day over the last 28 days, spread over a business-day curve
  in the region's own time (quiet at night, busiest late morning and early evening);
- plus the risky arrivals ahead: each high-risk arrival in the next 24 hours adds half a
  ticket in the 6 hours before its check-in;
- plus 30% for the next 6 hours in a region with an open disruption.

Agents needed = expected tickets ÷ 4 tickets an agent-hour. On shift = agents
whose shift covers that hour and who are available, an agent covering two regions counted
half in each. Where needed exceeds on shift by a quarter of an agent or more (rounded to
whole agents, at least one), consecutive hours are merged into one shortfall:
"Middle East is short 2 agents from 18:00 to 22:00 Dubai time".

The curve and the rate are assumptions to replace with TBO's own arrival pattern and
handling times.
"""

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Agency, Incident, Ticket
from app.db.session import utcnow
from app.tickets import routing
from app.tickets.calendar import REGION_TZ

REGION_LABEL = {"ME": "Middle East", "IN": "India", "EU": "Europe", "APAC": "Asia Pacific", "AM": "Americas"}
TZ_LABEL = {"Asia/Dubai": "Dubai", "Asia/Kolkata": "India", "Europe/London": "London", "Asia/Singapore": "Singapore",
            "America/New_York": "New York"}
HISTORY = timedelta(days=28)
TICKETS_PER_AGENT_HOUR = 4.0
SLACK = 0.25  # a gap under a quarter of an agent is absorbed, not flagged
ARRIVAL_SHARE, ARRIVAL_WINDOW = 0.5, 6
DISRUPTION_BOOST, DISRUPTION_HOURS = 1.3, 6
# Share of a day's tickets in each local hour (sums to 1): quiet at night, peaks late morning and early evening.
CURVE = [0.6, 0.4, 0.3, 0.3, 0.4, 0.8, 1.6, 3.0, 5.0, 6.6, 7.2, 7.0, 6.2, 6.0, 6.4, 6.6, 6.6, 6.8, 7.0, 6.4, 5.2, 3.8, 2.4, 1.4]
CURVE = [c / sum(CURVE) for c in CURVE]


def _local(ts: datetime, tz: str) -> datetime:
    return ts.astimezone(ZoneInfo(tz))


def forecast(
    daily: dict[str, float],
    risky_arrivals: dict[str, list[datetime]],
    disrupted: set[str],
    agents: list[Any],
    start: datetime,
) -> list[dict[str, Any]]:
    """Pure: one row per region with 24 hourly slots from ``start`` (an exact hour, UTC)."""
    out = []
    for region in sorted(daily, key=lambda r: -daily[r]):
        tz = REGION_TZ.get(region, "UTC")
        slots, total = [], 0.0
        for i in range(24):
            at = start + timedelta(hours=i)
            expected = daily[region] * CURVE[_local(at, tz).hour]
            for check_in in risky_arrivals.get(region, []):
                if at < check_in <= at + timedelta(hours=ARRIVAL_WINDOW):
                    expected += ARRIVAL_SHARE / ARRIVAL_WINDOW
            if region in disrupted and i < DISRUPTION_HOURS:
                expected *= DISRUPTION_BOOST
            on = [a for a in agents if region in a.regions and a.available and a.in_shift(at)]
            have = sum(1 / max(len(a.regions), 1) for a in on)
            total += expected
            need = expected / TICKETS_PER_AGENT_HOUR
            slots.append({
                "at": at, "local_hour": _local(at, tz).hour, "expected": round(expected, 1), "needed": round(need, 1),
                "on_shift": round(have, 1), "names": [a.name for a in on], "short": short_by(need, have),
            })
        out.append({
            "region": region, "label": REGION_LABEL.get(region, region), "tz": tz, "tz_label": TZ_LABEL.get(tz, tz),
            "daily": round(daily[region], 1), "expected_24h": round(total, 1),
            "slots": slots, "shortfalls": shortfalls(slots, tz, REGION_LABEL.get(region, region)),
        })
    return out


def short_by(need: float, have: float) -> int:
    """Whole agents missing: none under a quarter of an agent, else the gap rounded, at least one."""
    gap = need - have
    return 0 if gap < SLACK else max(1, round(gap))


def shortfalls(slots: list[dict[str, Any]], tz: str, label: str) -> list[dict[str, Any]]:
    """Short hours merged into windows (bridging one-hour dips), with a sentence for each."""
    out: list[dict[str, Any]] = []
    for s in slots:
        if s["short"] <= 0:
            continue
        if out and s["at"] - out[-1]["end"] <= timedelta(hours=1):  # a one-hour dip does not split a window
            out[-1]["end"] = s["at"] + timedelta(hours=1)
            out[-1]["short"] = max(out[-1]["short"], s["short"])
        else:
            out.append({"start": s["at"], "end": s["at"] + timedelta(hours=1), "short": s["short"]})
    place = TZ_LABEL.get(tz, tz)
    for w in out:
        a, b = _local(w["start"], tz), _local(w["end"], tz)
        w["text"] = f"{label} is short {w['short']} agent{'s' if w['short'] != 1 else ''} from {a:%H:%M} to {b:%H:%M} {place} time"
    return out


def compute(db: Session, now: datetime | None = None) -> dict[str, Any]:
    """``db`` must see every agency (staff or system)."""
    now = now or utcnow()
    start = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    counts = dict(db.execute(
        select(Ticket.region, func.count()).where(Ticket.created_at >= now - HISTORY, Ticket.region.is_not(None)).group_by(Ticket.region)
    ).all())
    daily = {r: n / HISTORY.days for r, n in counts.items() if r}
    from app.tickets import arrivals  # the radar's risk scoring

    risky: dict[str, list[datetime]] = {}
    region_of = {name: region for name, region in db.execute(select(Agency.name, Agency.region)).all()}
    for a in arrivals.radar(db, now, hours=24):
        region = region_of.get(a.get("agency") or "")
        if a.get("level") == "high" and region:
            risky.setdefault(region, []).append(a["check_in"])
    disrupted = set(db.scalars(select(Incident.region).where(Incident.status == "open", Incident.region.is_not(None))))
    rows = forecast(daily, risky, disrupted, routing.agent_snapshots(db), start)
    return {
        "from": start,
        "regions": rows,
        "shortfalls": [w for r in rows for w in r["shortfalls"]],
        "assumptions": [
            "Each region's tickets a day are its average over the last 28 days",
            "They arrive along a business-day curve in local time: quiet at night, busiest late morning and early evening",
            f"Each high-risk arrival adds {ARRIVAL_SHARE} of a ticket in the {ARRIVAL_WINDOW} hours before check-in",
            f"An open disruption adds {round((DISRUPTION_BOOST - 1) * 100)}% for {DISRUPTION_HOURS} hours",
            f"An agent handles {TICKETS_PER_AGENT_HOUR} tickets an hour; one covering two regions counts half in each",
        ],
    }
