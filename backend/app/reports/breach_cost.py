"""Cost of a breach: what missed SLAs, broken promises and repeat contacts cost TBO, in rupees.

Over the last 30 days, against the 30 before:

- every SLA missed earns the agency a goodwill credit by tier (Platinum ₹2,500, Gold ₹1,500,
  Silver ₹750);
- every broken promise, a ₹1,000 goodwill credit;
- every repeat contact (a ticket about something already raised on the same booking) costs
  20 minutes of agent time at ₹450 an hour;
- every Plan B rebooking where the supplier was at fault: TBO pays the difference up front
  and claims it back, so it shows as cash out, recoverable.

Instant answers to "any update?" are credited with the agent time they saved (the same 20
minutes). The figures are assumptions to replace with TBO's own goodwill policy and costs;
the page lists them.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.db.models import ACTIVE_STATUSES, Agency, Comment, Promise, Rebooking, Ticket, TicketLink
from app.db.session import utcnow
from app.tickets.money import fmt, to_inr

WINDOW = timedelta(days=30)
GOODWILL_BY_TIER = {"platinum": 2500.0, "gold": 1500.0, "silver": 750.0}
PROMISE_GOODWILL = 1000.0
AGENT_HOURLY = 450.0
REPEAT_MINUTES = 20


def _repeat_cost() -> float:
    return AGENT_HOURLY * REPEAT_MINUTES / 60


def _window(db: Session, start: datetime, end: datetime, now: datetime) -> dict[str, Any]:
    tiers = {a.id: (a.tier or "silver", a.name) for a in db.scalars(select(Agency))}
    missed_expr = or_(
        and_(Ticket.resolved_at.is_not(None), Ticket.resolved_at > Ticket.sla_due_at),
        and_(Ticket.status.in_(ACTIVE_STATUSES), Ticket.sla_due_at < now),
    )
    misses = dict(db.execute(
        select(Ticket.agency_id, func.count())
        .where(Ticket.sla_due_at >= start, Ticket.sla_due_at < end, missed_expr).group_by(Ticket.agency_id)
    ).all())
    broken = dict(db.execute(
        select(Promise.agency_id, func.count())
        .where(Promise.status == "broken", Promise.closed_at >= start, Promise.closed_at < end).group_by(Promise.agency_id)
    ).all())
    earlier = aliased(Ticket)
    linked_earlier = exists().where(
        TicketLink.status.in_(("auto", "confirmed")), TicketLink.kind.in_(("tboh", "manual")),
        or_(and_(TicketLink.a_id == Ticket.id, TicketLink.b_id == earlier.id),
            and_(TicketLink.b_id == Ticket.id, TicketLink.a_id == earlier.id)),
        earlier.created_at < Ticket.created_at,
    )
    # A filtered count, not a WHERE: as a WHERE, Postgres turns the EXISTS into a slow semi-join.
    repeats = {aid: n for aid, n in db.execute(
        select(Ticket.agency_id, func.count().filter(linked_earlier))
        .where(Ticket.created_at >= start, Ticket.created_at < end).group_by(Ticket.agency_id)
    ).all() if n}
    auto_answers = db.scalar(
        select(func.count()).select_from(Comment).where(Comment.source == "auto_status", Comment.created_at >= start, Comment.created_at < end)
    ) or 0
    paid = recoverable = 0.0
    rebooked = 0
    for r in db.scalars(select(Rebooking).where(Rebooking.status == "confirmed", Rebooking.created_at >= start, Rebooking.created_at < end)):
        rebooked += 1
        if r.liability == "supplier" and r.difference > 0:
            paid += to_inr(r.difference, r.currency)
            recoverable += to_inr(r.claim_amount or r.difference, r.currency)

    by_agency: dict[int, float] = {}
    goodwill = 0.0
    for aid, n in misses.items():
        cost = n * GOODWILL_BY_TIER.get(tiers.get(aid, ("silver", ""))[0], GOODWILL_BY_TIER["silver"])
        goodwill += cost
        by_agency[aid] = by_agency.get(aid, 0.0) + cost
    for aid, n in broken.items():
        by_agency[aid] = by_agency.get(aid, 0.0) + n * PROMISE_GOODWILL
    for aid, n in repeats.items():
        by_agency[aid] = by_agency.get(aid, 0.0) + n * _repeat_cost()

    n_miss, n_broken, n_repeat = sum(misses.values()), sum(broken.values()), sum(repeats.values())
    lines = [
        {"key": "sla_missed", "label": "SLA missed: goodwill credit", "count": n_miss, "amount": round(goodwill, 2),
         "note": "by tier: Platinum ₹2,500, Gold ₹1,500, Silver ₹750 each"},
        {"key": "promise_broken", "label": "Promises broken: goodwill credit", "count": n_broken,
         "amount": round(n_broken * PROMISE_GOODWILL, 2), "note": f"{fmt(PROMISE_GOODWILL)} each"},
        {"key": "repeat_contact", "label": "Repeat contacts: agent time", "count": n_repeat,
         "amount": round(n_repeat * _repeat_cost(), 2), "note": f"{REPEAT_MINUTES} minutes each at {fmt(AGENT_HOURLY)} an hour"},
        {"key": "rebooking", "label": "Plan B rebookings: paid up front", "count": rebooked, "amount": round(paid, 2),
         "note": f"{fmt(recoverable)} to claim back from suppliers at fault"},
    ]
    saved = round(auto_answers * _repeat_cost(), 2)
    lost = round(sum(x["amount"] for x in lines) - paid + max(paid - recoverable, 0.0), 2)  # rebooking cash comes back
    return {
        "lines": lines,
        "lost": lost,
        "cash_out": round(sum(x["amount"] for x in lines), 2),
        "recoverable": round(recoverable, 2),
        "saved": {"auto_answers": auto_answers, "amount": saved},
        "by_agency": sorted(
            ({"id": aid, "name": tiers.get(aid, ("", f"Agency {aid}"))[1], "amount": round(v, 2)} for aid, v in by_agency.items() if v),
            key=lambda x: -x["amount"],
        ),
    }


def compute(db: Session, now: datetime | None = None) -> dict[str, Any]:
    """The last 30 days and the 30 before. ``db`` must see every agency (staff or system)."""
    now = now or utcnow()
    current = _window(db, now - WINDOW, now, now)
    previous = _window(db, now - 2 * WINDOW, now - WINDOW, now)
    return {
        "days": WINDOW.days,
        **current,
        "previous_lost": previous["lost"],
        "change": round(current["lost"] - previous["lost"], 2),
        "assumptions": [
            "SLA missed: a goodwill credit to the agency of ₹2,500 (Platinum), ₹1,500 (Gold) or ₹750 (Silver)",
            f"Promise broken: a goodwill credit of {fmt(PROMISE_GOODWILL)}",
            f"Repeat contact: {REPEAT_MINUTES} minutes of agent time at {fmt(AGENT_HOURLY)} an hour, loaded cost",
            "Plan B: when the supplier was at fault TBO pays the difference now and claims it back",
            "Illustrative figures: replace them with TBO's goodwill policy and staff costs",
        ],
    }
