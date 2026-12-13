"""Morning briefing for ops leads and EMs: the last 24 hours in numbers, and what needs a decision.

Every card is backed by data OpsDesk has, and every action on it is something OpsDesk can
really do (assign tickets, open them). Cards:

- repeat hotel: a hotel with REPEAT_MIN or more tickets created in the last 7 days;
- load: an on-shift agent at or over capacity while another on-shift agent is at half or
  less, with up to three of the busy agent's least urgent tickets suggested to move;
- old refunds: open refund tickets older than 7 days;
- past SLA: workable tickets already past their deadline.

Not here on purpose: shift cover ("nobody on shift 2 to 3 pm"). OpsDesk only knows each
agent's daily shift hours, not rotas, leave or swaps, so such a card would be a guess.
It needs agent scheduling first.

Agencies to watch: agencies with at least WATCH_MIN tickets in the last 7 days and at
least WATCH_RISE times as many as the 7 days before.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS
from app.db.models import ACTIVE_STATUSES, WORKABLE_STATUSES, Ticket, User
from app.tickets import routing

DAY = timedelta(days=1)
WEEK = timedelta(days=7)
REPEAT_MIN = 3
WATCH_MIN = 3
WATCH_RISE = 1.5
MOVE_MAX = 3
LIST_MAX = 5
PRIORITY_ORDER = {"P4": 0, "P3": 1, "P2": 2, "P1": 3}


def _brief(t: Ticket) -> dict[str, Any]:
    return {
        "id": t.id, "title": t.title, "status": t.status, "priority": t.priority,
        "agency": t.agency.name if t.agency else None, "assignee": t.assignee.name if t.assignee else None,
    }


def numbers(db: Session, now: datetime) -> dict[str, Any]:
    since, week_ago = now - DAY, now - WEEK
    resolved = db.execute(
        select(Ticket.resolved_at, Ticket.sla_due_at).where(Ticket.resolved_at >= since, Ticket.resolved_at < now)
    ).all()
    resolved_last_week = db.scalar(
        select(func.count()).where(Ticket.resolved_at >= week_ago - DAY, Ticket.resolved_at < week_ago)
    ) or 0
    with_sla = [r for r in resolved if r.sla_due_at is not None]
    met = sum(1 for r in with_sla if r.resolved_at <= r.sla_due_at)
    first_reply = db.scalar(
        text(
            """
            SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM f.first_at - t.created_at))
            FROM tickets t
            JOIN LATERAL (
                SELECT min(c.created_at) AS first_at FROM comments c JOIN users u ON u.id = c.author_id
                WHERE c.ticket_id = t.id AND c.visibility = 'external' AND u.role IN ('agent', 'em', 'lead')
            ) f ON f.first_at IS NOT NULL
            WHERE t.created_at >= :since AND t.created_at < :now
            """
        ),
        {"since": since, "now": now},
    )
    created = db.scalar(select(func.count()).where(Ticket.created_at >= since, Ticket.created_at < now)) or 0
    past_sla = db.scalar(
        select(func.count()).where(Ticket.status.in_(WORKABLE_STATUSES), Ticket.sla_paused.is_(False), Ticket.sla_due_at < now)
    ) or 0
    return {
        "created": created,
        "resolved": len(resolved),
        "resolved_same_day_last_week": resolved_last_week,
        "met_sla_rate": round(met / len(with_sla), 3) if with_sla else None,
        "first_reply_median_seconds": round(first_reply) if first_reply is not None else None,
        "past_sla_now": past_sla,
    }


def _repeat_hotels(db: Session, now: datetime) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Ticket.hotel_name, func.count())
        .where(Ticket.hotel_name.is_not(None), Ticket.created_at >= now - WEEK)
        .group_by(Ticket.hotel_name)
        .having(func.count() >= REPEAT_MIN)
        .order_by(func.count().desc())
        .limit(3)
    ).all()
    cards = []
    for hotel, n in rows:
        ts = db.scalars(
            select(Ticket).where(Ticket.hotel_name == hotel, Ticket.created_at >= now - WEEK).order_by(Ticket.created_at.desc())
        ).all()
        issues: dict[str, int] = {}
        for t in ts:
            label = INTENTS.get(t.intent or "", "unclassified")
            issues[label] = issues.get(label, 0) + 1
        agencies = sorted({t.agency.name for t in ts if t.agency})
        hot = any(t.priority == "P1" and t.status in ACTIVE_STATUSES for t in ts)
        cards.append({
            "id": f"hotel:{hotel}", "level": "urgent" if hot else "week",
            "title": f"{hotel} had {n} tickets in the last 7 days",
            "evidence": "Issues: " + ", ".join(f"{k} ({v})" for k, v in sorted(issues.items(), key=lambda kv: -kv[1]))
            + ". Agencies: " + ", ".join(agencies) + ".",
            "tickets": [_brief(t) for t in ts[:LIST_MAX]],
            "moves": [],
        })
    return cards


def suggest_moves(tickets: list[dict[str, Any]], over_by: int, room: int) -> list[dict[str, Any]]:
    """The busy agent's least urgent workable tickets to hand over: lowest priority, latest deadline first."""
    n = max(0, min(MOVE_MAX, room, over_by + 1))
    movable = [t for t in tickets if t["status"] in WORKABLE_STATUSES and t["priority"] != "P1"]
    movable.sort(key=lambda t: (PRIORITY_ORDER.get(t["priority"], 1), -(t["due"] or 0)))
    return movable[:n]


def _load_cards(db: Session, now: datetime) -> list[dict[str, Any]]:
    loads = dict(
        db.execute(
            select(Ticket.assignee_id, func.count())
            .where(Ticket.assignee_id.is_not(None), Ticket.status.in_(ACTIVE_STATUSES))
            .group_by(Ticket.assignee_id)
        ).all()
    )
    agents = []
    for u in db.scalars(select(User).where(User.role == "agent")):
        snap = routing.AgentSnapshot(
            u.id, u.name, tuple(u.regions), tuple(u.priority_skills), u.capacity, loads.get(u.id, 0),
            u.shift_start_hour, u.shift_end_hour, u.available,
        )
        if snap.on_shift(now) and u.capacity > 0:
            agents.append((u, loads.get(u.id, 0)))
    busy = sorted([a for a in agents if a[1] >= a[0].capacity], key=lambda a: a[1] / a[0].capacity, reverse=True)
    free = sorted([a for a in agents if a[1] / a[0].capacity <= 0.5], key=lambda a: a[1] / a[0].capacity)
    if not busy or not free:
        return []
    (hu, hl), (fu, fl) = busy[0], free[0]
    owned = db.scalars(
        select(Ticket).where(Ticket.assignee_id == hu.id, Ticket.status.in_(ACTIVE_STATUSES))
    ).all()
    rows = [{**_brief(t), "due": t.sla_due_at.timestamp() if t.sla_due_at else None} for t in owned]
    moves = suggest_moves(rows, hl - hu.capacity, fu.capacity - fl)
    for m in moves:
        m.pop("due", None)
    return [{
        "id": f"load:{hu.id}:{fu.id}", "level": "today",
        "title": f"{hu.name} is at {hl} of {hu.capacity} while {fu.name} has {fl} of {fu.capacity}",
        "evidence": (
            f"Both are on shift. Moving {len(moves)} of {hu.name}'s least urgent tickets would leave them at "
            f"{hl - len(moves)} of {hu.capacity}." if moves else
            f"Both are on shift, but none of {hu.name}'s tickets can be moved here (P1 or escalated)."
        ),
        "tickets": [{k: v for k, v in r.items() if k != "due"} for r in rows[:LIST_MAX]],
        "moves": moves,
        "move_to": {"id": fu.id, "name": fu.name},
    }]


def _old_refunds(db: Session, now: datetime) -> list[dict[str, Any]]:
    ts = db.scalars(
        select(Ticket)
        .where(Ticket.intent == "refund_delay", Ticket.status.in_(ACTIVE_STATUSES), Ticket.created_at < now - WEEK)
        .order_by(Ticket.created_at)
    ).all()
    if not ts:
        return []
    oldest = (now - ts[0].created_at).days
    return [{
        "id": "refunds", "level": "week", "title": f"{len(ts)} refund ticket{'s' if len(ts) != 1 else ''} open for over 7 days",
        "evidence": f"The oldest, #{ts[0].id}, is {oldest} days old.",
        "tickets": [_brief(t) for t in ts[:LIST_MAX]], "moves": [],
    }]


def _past_sla(db: Session, now: datetime) -> list[dict[str, Any]]:
    ts = db.scalars(
        select(Ticket).where(Ticket.status.in_(WORKABLE_STATUSES), Ticket.sla_paused.is_(False), Ticket.sla_due_at < now)
        .order_by(Ticket.sla_due_at)
    ).all()
    if not ts:
        return []
    unowned = sum(1 for t in ts if t.assignee_id is None)
    return [{
        "id": "past_sla", "level": "urgent", "title": f"{len(ts)} ticket{'s are' if len(ts) != 1 else ' is'} past SLA and not escalated",
        "evidence": f"{unowned} of them {'have' if unowned != 1 else 'has'} no owner." if unowned else "All have an owner.",
        "tickets": [_brief(t) for t in ts[:LIST_MAX]], "moves": [],
    }]


def agencies_to_watch(db: Session, now: datetime) -> list[dict[str, Any]]:
    rows = db.execute(
        text(
            """
            SELECT a.id, a.name,
                   count(*) FILTER (WHERE t.created_at >= :w1) AS this_week,
                   count(*) FILTER (WHERE t.created_at < :w1) AS last_week,
                   mode() WITHIN GROUP (ORDER BY t.intent) FILTER (WHERE t.created_at >= :w1) AS top_intent
            FROM tickets t JOIN agencies a ON a.id = t.agency_id
            WHERE t.created_at >= :w2 AND t.created_at < :now
            GROUP BY a.id, a.name
            """
        ),
        {"w1": now - WEEK, "w2": now - 2 * WEEK, "now": now},
    ).all()
    out = [
        {"id": r.id, "name": r.name, "this_week": r.this_week, "last_week": r.last_week,
         "top_issue": INTENTS.get(r.top_intent) if r.top_intent else None}
        for r in rows
        if r.this_week >= WATCH_MIN and r.this_week >= WATCH_RISE * max(r.last_week, 1)
    ]
    return sorted(out, key=lambda r: -r["this_week"])[:5]


def compute(db: Session, now: datetime) -> dict[str, Any]:
    order = {"urgent": 0, "today": 1, "week": 2}
    cards = _past_sla(db, now) + _repeat_hotels(db, now) + _load_cards(db, now) + _old_refunds(db, now)
    cards.sort(key=lambda c: order[c["level"]])
    return {"at": now, "numbers": numbers(db, now), "cards": cards, "agencies": agencies_to_watch(db, now)}
