"""Travel clock (Problem 4): SLA deadlines driven by check-in / LCD, not only priority.

    due = min(created + target[priority] × tier factor, check-in - buffer, LCD - buffer)

The tier factor comes from the agency's account tier (tickets/tiers.py): 1 for silver,
0.75 for gold, 0.5 for platinum.

Two things stretch the priority target, never the travel anchors (a guest's arrival
waits for nobody):

* Pending: while a ticket waits on the agency, its priority clock is paused; the time
  spent pending is added to the target. If check-in or the LCD is what makes it due,
  it is not paused at all.
* Holidays: P3 and P4 targets skip the public holidays of the agency's region
  (tickets/calendar.py). P1 and P2 are travel emergencies and run every day.

Only travel anchors still in the future at creation count. The deadline never
falls less than MIN_WINDOW after creation, so a ticket arriving an hour before
check-in is due in 15 minutes rather than already breached.

At risk: 70% of the window elapsed, or under 2 hours left.
Breached: past due. The SLA monitor then auto-escalates it to an Escalation Manager.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.tickets import tiers

PRIORITY_TARGET = {
    "P1": timedelta(hours=4),
    "P2": timedelta(hours=8),
    "P3": timedelta(hours=24),
    "P4": timedelta(hours=72),
}
TRAVEL_BUFFER = timedelta(hours=2)
MIN_WINDOW = timedelta(minutes=15)
AT_RISK_ELAPSED = 0.7
AT_RISK_REMAINING = timedelta(hours=2)


HOLIDAY_PRIORITIES = ("P3", "P4")


@dataclass(frozen=True)
class Deadline:
    due_at: datetime
    basis: str
    travel_bound: bool = False  # check-in or the LCD decides it: pausing and holidays do not move it


@dataclass(frozen=True)
class SlaStatus:
    due_at: datetime
    state: str  # on_track | at_risk | breached | met | missed
    remaining_seconds: int
    elapsed_fraction: float


def _hours(td: timedelta) -> str:
    h = td.total_seconds() / 3600
    return f"{h:g}h"


def _hours_short(td: timedelta) -> str:
    m = int(td.total_seconds() // 60)
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def _overlap(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> timedelta:
    return max(timedelta(0), min(a1, b1) - max(a0, b0))


def holiday_extension(start: datetime, work: timedelta, holidays: list[tuple[datetime, datetime, str]]) -> tuple[timedelta, list[str]]:
    """Extra time so that ``work`` hours of non-holiday time fit after ``start``. Pure."""
    extra, used = timedelta(0), []
    for _ in range(12):  # each pass may reach further holidays
        end = start + work + extra
        total, names = timedelta(0), []
        for h0, h1, name in holidays:
            o = _overlap(start, end, h0, h1)
            if o > timedelta(0):
                total += o
                names.append(name)
        if total == extra:
            break
        extra, used = total, names
    return extra, used


# Waiting on a supplier or another TBO team pauses the clock, but only up to a limit per
# priority (none for P1); waiting on the agency pauses it fully. Travel anchors never pause.
PENDING_ON = ("agency", "supplier", "team")
PAUSE_CAP: dict[str, timedelta] = {"P1": timedelta(0), "P2": timedelta(hours=1), "P3": timedelta(hours=4), "P4": timedelta(hours=8)}


def pause_cap(pending_on: str | None, priority: str | None) -> timedelta | None:
    """How long this wait may pause the clock: None = without limit (waiting on the agency)."""
    if pending_on in (None, "agency"):
        return None
    return PAUSE_CAP.get(priority or "", PAUSE_CAP["P3"])


def credited(elapsed: timedelta, pending_on: str | None, priority: str | None) -> timedelta:
    cap = pause_cap(pending_on, priority)
    return elapsed if cap is None else min(elapsed, cap)


def compute_due(
    created_at: datetime,
    priority: str,
    check_in: datetime | None,
    lcd: datetime | None,
    tier: str | None = None,
    *,
    paused: timedelta = timedelta(0),
    holidays: list[tuple[datetime, datetime, str]] | None = None,
) -> Deadline:
    target = tiers.scaled(PRIORITY_TARGET[priority], tier)
    named = f"{tiers.label(tier)} " if tier and tiers.factor(tier) != 1.0 else ""
    label = f"{named}{priority} target {_hours(target)}"
    extra = timedelta(0)
    if holidays and priority in HOLIDAY_PRIORITIES:
        extra, names = holiday_extension(created_at, target, holidays)
        if names:
            label += f" + {', '.join(dict.fromkeys(names))}"
    if paused >= timedelta(minutes=1):
        label += f" + {_hours_short(paused)} pending"
    candidates: list[tuple[datetime, str]] = [(created_at + target + extra + paused, label[:120])]
    for label, anchor in (("check-in", check_in), ("LCD", lcd)):
        if anchor is not None and anchor > created_at:
            candidates.append((anchor - TRAVEL_BUFFER, f"{label} − {_hours(TRAVEL_BUFFER)}"))
    # On a tie the travel anchor is the better reason to give (it is why the time matters).
    due_at, basis = min(reversed(candidates), key=lambda c: c[0])
    travel = basis.startswith(("check-in", "LCD"))
    floor = created_at + MIN_WINDOW
    if due_at < floor:
        return Deadline(floor, f"{basis} (15 min floor)", travel)
    return Deadline(due_at, basis, travel)


def status_at(
    created_at: datetime,
    due_at: datetime,
    now: datetime,
    ticket_status: str,
    resolved_at: datetime | None = None,
) -> SlaStatus:
    window = (due_at - created_at).total_seconds()
    if ticket_status in ("resolved", "closed"):
        end = resolved_at or now
        elapsed = (end - created_at).total_seconds() / window if window > 0 else 1.0
        return SlaStatus(due_at, "met" if end <= due_at else "missed", 0, round(elapsed, 3))

    remaining = (due_at - now).total_seconds()
    elapsed = (now - created_at).total_seconds() / window if window > 0 else 1.0
    if remaining <= 0:
        state = "breached"
    elif remaining < AT_RISK_REMAINING.total_seconds() or elapsed >= AT_RISK_ELAPSED:
        state = "at_risk"
    else:
        state = "on_track"
    return SlaStatus(due_at, state, int(remaining), round(max(elapsed, 0.0), 3))
