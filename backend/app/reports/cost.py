"""Running cost vs Zendesk (deck slide 10, feature 26), from real numbers where we have them.

OpsDesk's monthly cost = infrastructure + LLM tokens.
- LLM spend is real: the sum of ``llm_calls.cost_usd`` this calendar month (UTC),
  projected to a full month at the same daily rate. With the LLM switched off it is $0.
- Infrastructure is an estimate set in OPSDESK_COST_INFRA_MONTHLY_USD (default $150:
  a managed Postgres plus two small containers). Change it to your real bill.

Zendesk's monthly cost = staff seats x OPSDESK_COST_ZENDESK_SEAT_USD (default $215:
Suite Professional $115 + Copilot $50 + Workforce Engagement $50 per agent per month,
list price, billed annually, as on the deck). Seats = agents, Escalation Managers and
leads in OpsDesk. Agencies are not seats in either tool.

Prices are configured in USD, as the vendors quote them, and every figure is reported in
INR at the desk's demo rate (app.tickets.money). Illustrative list-price arithmetic, not
TBO's contract.
"""

import calendar
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import LlmCall, Ticket, User
from app.tickets.money import FX_TO_INR, fmt

STAFF_ROLES = ("agent", "em", "lead")


@dataclass(frozen=True)
class CostNumbers:
    seats: int
    zendesk_monthly: float
    infra_monthly: float
    llm_month_to_date: float
    llm_projected_month: float
    opsdesk_monthly: float
    saving_monthly: float
    saving_share: float | None
    opsdesk_per_seat: float | None
    tickets_month_to_date: int
    cost_per_ticket: float | None
    month_elapsed: float


def month_bounds(now: datetime) -> tuple[datetime, float]:
    """Start of the UTC month and how much of it has passed (0..1)."""
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    days = calendar.monthrange(now.year, now.month)[1]
    elapsed = (now - start).total_seconds() / (days * 86400)
    return start, min(max(elapsed, 0.0), 1.0)


def compute_numbers(
    *, seats: int, seat_price: float, infra_monthly: float, llm_mtd: float, tickets_mtd: int, elapsed: float
) -> CostNumbers:
    # Project LLM spend at the month's daily rate so far; very early in a month, don't extrapolate wildly.
    llm_projected = llm_mtd / elapsed if elapsed >= 1 / 31 else llm_mtd
    zendesk = seats * seat_price
    opsdesk = infra_monthly + llm_projected
    spent_so_far = infra_monthly * elapsed + llm_mtd
    return CostNumbers(
        seats=seats,
        zendesk_monthly=round(zendesk, 2),
        infra_monthly=round(infra_monthly, 2),
        llm_month_to_date=round(llm_mtd, 4),
        llm_projected_month=round(llm_projected, 2),
        opsdesk_monthly=round(opsdesk, 2),
        saving_monthly=round(zendesk - opsdesk, 2),
        saving_share=round((zendesk - opsdesk) / zendesk, 3) if zendesk else None,
        opsdesk_per_seat=round(opsdesk / seats, 2) if seats else None,
        tickets_month_to_date=tickets_mtd,
        cost_per_ticket=round(spent_so_far / tickets_mtd, 4) if tickets_mtd else None,
        month_elapsed=round(elapsed, 3),
    )


def compute(db: Session, now: datetime) -> dict[str, Any]:
    s = get_settings()
    usd_inr = FX_TO_INR["USD"]
    start, elapsed = month_bounds(now)
    seats = db.scalar(select(func.count(User.id)).where(User.role.in_(STAFF_ROLES))) or 0
    llm_mtd = float(db.scalar(select(func.coalesce(func.sum(LlmCall.cost_usd), 0.0)).where(LlmCall.at >= start)) or 0.0)
    calls = dict(
        db.execute(select(LlmCall.purpose, func.count()).where(LlmCall.at >= start).group_by(LlmCall.purpose)).all()
    )
    tickets_mtd = db.scalar(select(func.count(Ticket.id)).where(Ticket.created_at >= start)) or 0
    n = compute_numbers(
        seats=seats,
        seat_price=s.cost_zendesk_seat_usd * usd_inr,
        infra_monthly=s.cost_infra_monthly_usd * usd_inr,
        llm_mtd=llm_mtd * usd_inr,
        tickets_mtd=tickets_mtd,
        elapsed=elapsed,
    )
    return {
        **asdict(n),
        "month": start.strftime("%B %Y"),
        "llm_enabled": s.llm_enabled,
        "llm_model": s.llm_model if s.llm_enabled else None,
        "llm_calls_month_to_date": sum(calls.values()),
        "llm_calls_by_purpose": calls,
        "currency": "INR",
        "assumptions": {
            "zendesk_seat_inr": round(s.cost_zendesk_seat_usd * usd_inr, 2),
            "zendesk_seat_note": (
                f"Suite Professional $115 + Copilot $50 + Workforce Engagement $50 = ${s.cost_zendesk_seat_usd:,.0f}, "
                "list price, annual"
            ),
            "infra_monthly_inr": round(s.cost_infra_monthly_usd * usd_inr, 2),
            "infra_note": (
                f"Estimate of ${s.cost_infra_monthly_usd:,.0f} (OPSDESK_COST_INFRA_MONTHLY_USD); set it to the real hosting bill"
            ),
            "usd_inr": usd_inr,
            "rate_note": f"US dollar prices converted at {fmt(usd_inr)} per USD (demo rate)",
        },
    }
