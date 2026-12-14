"""Supplier and hotel scorecard (USP #5): leverage for supplier management, from data OpsDesk already has.

For each supplier and each hotel, over the chosen period (tickets created in it):
- volume and the share that were "hotel can't find booking" or "booking not confirmed";
- SLA breaches and escalations on those tickets;
- supplier cancellations the proactive watch caught;
- how fast they answer side conversations (first reply after our first message), and how
  many of our messages are still waiting for an answer;
- money at stake on their open tickets.

Reliability score, out of 100, losing points per factor so the number explains itself:
- up to 40 for the "hotel can't find booking" rate (all 40 at 20% or more);
- up to 30 for the SLA breach rate (all 30 at 30% or more);
- up to 20 for slow replies (all 20 at a 12-hour median; nothing lost when no replies are recorded);
- up to 10 for supplier cancellations (all 10 at 5% of tickets or more).
"Watch" marks a score under 70 with at least 20 tickets; fewer tickets are "low volume".
Each rate is also shown against the desk-wide rate, so "2.5x the desk" is visible at a glance.
"""

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    ACTIVE_STATUSES,
    Booking,
    Contact,
    ProactiveSignal,
    SideThread,
    SideThreadMessage,
    SideThreadParticipant,
    Ticket,
)
from app.tickets.money import inr_sql

MIN_VOLUME = 20
WATCH_BELOW = 70
WAITING_AFTER = timedelta(hours=4)


@dataclass(frozen=True)
class Factor:
    key: str
    label: str
    value: float | None
    points_lost: float
    max_points: int


def score(*, tickets: int, no_show: int, breached: int, median_reply_hours: float | None, cancellations: int) -> tuple[int, list[Factor]]:
    n = max(tickets, 1)
    no_show_rate, breach_rate, cancel_rate = no_show / n, breached / n, cancellations / n
    factors = [
        Factor("no_show", "Hotel can't find booking", round(no_show_rate, 3), round(40 * min(no_show_rate / 0.20, 1), 1), 40),
        Factor("breach", "SLA breached", round(breach_rate, 3), round(30 * min(breach_rate / 0.30, 1), 1), 30),
        Factor(
            "reply", "Median reply time (hours)", median_reply_hours,
            round(20 * min(median_reply_hours / 12, 1), 1) if median_reply_hours is not None else 0.0, 20,
        ),
        Factor("cancel", "Supplier cancellations", round(cancel_rate, 3), round(10 * min(cancel_rate / 0.05, 1), 1), 10),
    ]
    return max(0, round(100 - sum(f.points_lost for f in factors))), factors


def _ratio(part: float, whole: float) -> float | None:
    return round(part / whole, 3) if whole else None


def _reply_times(db: Session, since: datetime, now: datetime) -> tuple[dict[str, list[float]], dict[str, list[float]], dict[str, int], dict[str, int]]:
    """First-reply times (hours) and waiting counts per supplier and per hotel, from side conversations."""
    contacts = {c.email.lower(): c for c in db.scalars(select(Contact))}
    by_supplier: dict[str, list[float]] = defaultdict(list)
    by_hotel: dict[str, list[float]] = defaultdict(list)
    wait_supplier: dict[str, int] = defaultdict(int)
    wait_hotel: dict[str, int] = defaultdict(int)
    threads = db.scalars(select(SideThread).where(SideThread.created_at >= since)).all()
    if not threads:
        return by_supplier, by_hotel, wait_supplier, wait_hotel
    ids = [t.id for t in threads]
    parts: dict[int, list[SideThreadParticipant]] = defaultdict(list)
    for p in db.scalars(select(SideThreadParticipant).where(SideThreadParticipant.thread_id.in_(ids))):
        parts[p.thread_id].append(p)
    msgs: dict[int, list[SideThreadMessage]] = defaultdict(list)
    for m in db.scalars(select(SideThreadMessage).where(SideThreadMessage.thread_id.in_(ids)).order_by(SideThreadMessage.at)):
        msgs[m.thread_id].append(m)
    for t in threads:
        first_out = next((m.at for m in msgs[t.id] if m.direction == "outbound"), None)
        if first_out is None:
            continue
        for p in parts[t.id]:
            c = contacts.get(p.email.lower())
            if c is None:
                continue
            reply = next(
                (m.at for m in msgs[t.id] if m.direction == "inbound" and (m.from_email or "").lower() == p.email.lower() and m.at >= first_out),
                None,
            )
            for key, times, waiting in ((c.supplier_name, by_supplier, wait_supplier), (c.hotel_name, by_hotel, wait_hotel)):
                if not key:
                    continue
                if reply is not None:
                    times[key].append((reply - first_out).total_seconds() / 3600)
                elif t.status == "open" and now - first_out > WAITING_AFTER:
                    waiting[key] += 1
    return by_supplier, by_hotel, wait_supplier, wait_hotel


def _rows(db: Session, column, since: datetime, now: datetime) -> list[dict[str, Any]]:  # noqa: ANN001
    inr = inr_sql(Ticket.booking_amount, Ticket.booking_currency)
    q = (
        select(
            column.label("name"),
            func.count(Ticket.id),
            func.count(Ticket.id).filter(Ticket.intent == "supplier_no_show"),
            func.count(Ticket.id).filter(Ticket.intent == "booking_confirmation"),
            func.count(Ticket.id).filter(Ticket.sla_due_at.is_not(None), func.coalesce(Ticket.resolved_at, now) > Ticket.sla_due_at),
            func.count(Ticket.id).filter(Ticket.escalated_at.is_not(None)),
            func.coalesce(func.sum(inr).filter(Ticket.status.in_(ACTIVE_STATUSES)), 0.0),
        )
        .where(column.is_not(None), Ticket.created_at >= since)
        .group_by(column)
    )
    return [
        {"name": r[0], "tickets": r[1], "no_show": r[2], "unconfirmed": r[3], "breached": r[4], "escalated": r[5], "open_value_inr": round(float(r[6]), 2)}
        for r in db.execute(q).all()
    ]


def compute(db: Session, days: int, now: datetime) -> dict[str, Any]:
    since = now - timedelta(days=days)
    sup_rows = _rows(db, Ticket.supplier_name, since, now)
    hotel_rows = _rows(db, Ticket.hotel_name, since, now)
    replies_s, replies_h, waiting_s, waiting_h = _reply_times(db, since, now)
    cancels: dict[str, int] = dict(
        db.execute(
            select(Booking.supplier_name, func.count(ProactiveSignal.id))
            .join(Booking, Booking.tboh == ProactiveSignal.tboh)
            .where(ProactiveSignal.rule == "supplier_cancelled", ProactiveSignal.detected_at >= since)
            .group_by(Booking.supplier_name)
        ).all()
    )

    total = sum(r["tickets"] for r in sup_rows) or sum(r["tickets"] for r in hotel_rows)
    desk = {
        "tickets": total,
        "no_show_rate": _ratio(sum(r["no_show"] for r in sup_rows), sum(r["tickets"] for r in sup_rows)),
        "unconfirmed_rate": _ratio(sum(r["unconfirmed"] for r in sup_rows), sum(r["tickets"] for r in sup_rows)),
        "breach_rate": _ratio(sum(r["breached"] for r in sup_rows), sum(r["tickets"] for r in sup_rows)),
    }

    def finish(rows: list[dict[str, Any]], replies: dict[str, list[float]], waiting: dict[str, int], with_cancels: bool) -> list[dict[str, Any]]:
        out = []
        for r in rows:
            times = replies.get(r["name"], [])
            med = round(median(times), 1) if times else None
            c = cancels.get(r["name"], 0) if with_cancels else 0
            s, factors = score(tickets=r["tickets"], no_show=r["no_show"], breached=r["breached"], median_reply_hours=med, cancellations=c)
            no_show_rate = _ratio(r["no_show"], r["tickets"])
            out.append(
                {
                    **r,
                    "score": s,
                    "factors": [asdict(f) for f in factors],
                    "no_show_rate": no_show_rate,
                    "unconfirmed_rate": _ratio(r["unconfirmed"], r["tickets"]),
                    "breach_rate": _ratio(r["breached"], r["tickets"]),
                    "escalation_rate": _ratio(r["escalated"], r["tickets"]),
                    "no_show_vs_desk": round(no_show_rate / desk["no_show_rate"], 2) if no_show_rate is not None and desk["no_show_rate"] else None,
                    "median_reply_hours": med,
                    "replies_measured": len(times),
                    "replies_waiting": waiting.get(r["name"], 0),
                    "cancellations": c,
                    "low_volume": r["tickets"] < MIN_VOLUME,
                    "watch": s < WATCH_BELOW and r["tickets"] >= MIN_VOLUME,
                }
            )
        out.sort(key=lambda x: (x["low_volume"], x["score"], -x["tickets"]))
        return out

    return {
        "period": {"days": days, "start": since, "end": now},
        "desk": desk,
        "suppliers": finish(sup_rows, replies_s, waiting_s, True),
        "hotels": finish(hotel_rows, replies_h, waiting_h, False),
        "formula": {
            "no_show": "up to 40 points for the hotel-can't-find rate (all at 20%+)",
            "breach": "up to 30 for the SLA breach rate (all at 30%+)",
            "reply": "up to 20 for slow side-conversation replies (all at a 12h median)",
            "cancel": "up to 10 for supplier cancellations (all at 5%+ of tickets)",
            "watch": f"score under {WATCH_BELOW} with at least {MIN_VOLUME} tickets",
        },
    }
