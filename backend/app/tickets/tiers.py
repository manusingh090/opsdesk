"""Agency tiers (USP #8): account-aware SLAs.

TBO's agencies are not equal: a platinum account books many times what a small one
does, and expects to hear back sooner. Each agency has a tier; the tier scales the
priority targets of the travel clock (the check-in and LCD caps still apply, so a
silver agency's guest arriving in three hours is still handled in time):

    target = priority target × tier factor      (P2: 8h silver, 6h gold, 4h platinum)

Because queues sort by the SLA, a platinum ticket naturally rises sooner. The lead
moves an agency between tiers on the Accounts page; open tickets get the new deadline
straight away, and each move is written on their timelines.
"""

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class Tier:
    key: str
    label: str
    factor: float
    promise: str


TIERS: dict[str, Tier] = {
    t.key: t
    for t in (
        Tier("platinum", "Platinum", 0.5, "Answers in half the standard time"),
        Tier("gold", "Gold", 0.75, "Answers in three quarters of the standard time"),
        Tier("silver", "Silver", 1.0, "Standard targets"),
    )
}
DEFAULT_TIER = "silver"


def factor(tier: str | None) -> float:
    return TIERS[tier].factor if tier in TIERS else 1.0


def label(tier: str | None) -> str:
    return TIERS[tier].label if tier in TIERS else TIERS[DEFAULT_TIER].label


def targets(tier: str | None) -> dict[str, float]:
    """Hours per priority for this tier."""
    from app.tickets.sla import PRIORITY_TARGET  # sla imports this module

    return {p: round(t.total_seconds() / 3600 * factor(tier), 2) for p, t in PRIORITY_TARGET.items()}


def scaled(base: timedelta, tier: str | None) -> timedelta:
    return base * factor(tier)
