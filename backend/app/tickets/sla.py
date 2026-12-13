"""Travel clock (Problem 4): SLA deadlines driven by check-in / LCD, not only priority.

    due = min(created + target[priority] × tier factor, check-in - buffer, LCD - buffer)

The tier factor comes from the agency's account tier (tickets/tiers.py): 1 for silver,
0.75 for gold, 0.5 for platinum.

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


@dataclass(frozen=True)
class Deadline:
    due_at: datetime
    basis: str


@dataclass(frozen=True)
class SlaStatus:
    due_at: datetime
    state: str  # on_track | at_risk | breached | met | missed
    remaining_seconds: int
    elapsed_fraction: float


def _hours(td: timedelta) -> str:
    h = td.total_seconds() / 3600
    return f"{h:g}h"


def compute_due(
    created_at: datetime, priority: str, check_in: datetime | None, lcd: datetime | None, tier: str | None = None
) -> Deadline:
    target = tiers.scaled(PRIORITY_TARGET[priority], tier)
    named = f"{tiers.label(tier)} " if tier and tiers.factor(tier) != 1.0 else ""
    candidates: list[tuple[datetime, str]] = [(created_at + target, f"{named}{priority} target {_hours(target)}")]
    for label, anchor in (("check-in", check_in), ("LCD", lcd)):
        if anchor is not None and anchor > created_at:
            candidates.append((anchor - TRAVEL_BUFFER, f"{label} − {_hours(TRAVEL_BUFFER)}"))
    # On a tie the travel anchor is the better reason to give (it is why the time matters).
    due_at, basis = min(reversed(candidates), key=lambda c: c[0])
    floor = created_at + MIN_WINDOW
    if due_at < floor:
        return Deadline(floor, f"{basis} (15 min floor)")
    return Deadline(due_at, basis)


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
