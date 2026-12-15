"""Accounts (USP #8): each agency's tier, its promised targets, and whether we keep them."""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_STATUSES, Agency, Ticket
from app.db.session import utcnow
from app.tickets import sla, tiers
from app.tickets.money import inr_sql


def met_rate(met: int, missed: int) -> float | None:
    done = met + missed
    return round(met / done, 3) if done else None


def compute(db: Session, days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    since = now - timedelta(days=days)
    done = Ticket.status.in_(("resolved", "closed"))
    rows = db.execute(
        select(
            Ticket.agency_id,
            func.count().filter(Ticket.created_at >= since),
            func.count().filter(Ticket.created_at >= since, done, Ticket.resolved_at <= Ticket.sla_due_at),
            func.count().filter(Ticket.created_at >= since, done, Ticket.resolved_at > Ticket.sla_due_at),
            func.count().filter(Ticket.status.in_(ACTIVE_STATUSES)),
            func.coalesce(func.sum(case(
                (and_(Ticket.status.in_(ACTIVE_STATUSES), Ticket.booking_amount.is_not(None)),
                 inr_sql(Ticket.booking_amount, Ticket.booking_currency)),
                else_=0.0,
            )), 0.0),
        ).group_by(Ticket.agency_id)
    ).all()
    stats = {r[0]: r[1:] for r in rows}
    open_rows = db.execute(
        select(Ticket.agency_id, Ticket.created_at, Ticket.sla_due_at, Ticket.status)
        .where(Ticket.status.in_(("new", "open", "pending")), Ticket.sla_due_at.is_not(None), Ticket.sla_paused.is_(False))
    ).all()
    risk: dict[int, list[int]] = {}
    for aid, created, due, status in open_rows:
        if due is None:  # excluded by the query; narrows the type
            continue
        state = sla.status_at(created, due, now, status).state
        r = risk.setdefault(aid, [0, 0])
        r[0] += state == "at_risk"
        r[1] += state == "breached"

    accounts = []
    by_tier: dict[str, list[int]] = {k: [0, 0, 0] for k in tiers.TIERS}  # agencies, met, missed
    for a in db.scalars(select(Agency).order_by(Agency.name)):
        tickets, met, missed, open_, value = stats.get(a.id, (0, 0, 0, 0, 0.0))
        tier = a.tier if a.tier in tiers.TIERS else tiers.DEFAULT_TIER
        by_tier[tier][0] += 1
        by_tier[tier][1] += met
        by_tier[tier][2] += missed
        at_risk, breached = risk.get(a.id, [0, 0])
        accounts.append({
            "id": a.id, "name": a.name, "city": a.city, "region": a.region, "tier": tier, "tier_label": tiers.label(tier),
            "targets": tiers.targets(tier), "tickets": tickets, "sla_met": met, "sla_missed": missed,
            "sla_met_rate": met_rate(met, missed), "open": open_, "at_risk": at_risk, "breached": breached,
            "open_value_inr": round(float(value), 2),
        })
    order = list(tiers.TIERS)
    accounts.sort(key=lambda x: (order.index(x["tier"]), x["name"]))
    return {
        "days": days,
        "tiers": [
            {"key": t.key, "label": t.label, "factor": t.factor, "promise": t.promise, "targets": tiers.targets(t.key),
             "agencies": by_tier[t.key][0], "sla_met_rate": met_rate(by_tier[t.key][1], by_tier[t.key][2])}
            for t in tiers.TIERS.values()
        ],
        "accounts": accounts,
    }
