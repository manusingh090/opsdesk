"""In-app alerts (the bell): who needs to know about a change on a ticket.

``alert()`` is called inside the transaction that makes the change, so an alert exists
only if the change commits. It also queues a live event for that one user; Postgres
delivers it at commit, like every other live event (see platform/live.py).

Rules kept in one place:
- nobody is alerted about their own action;
- the insert never uses RETURNING, because the read policy on ``notifications`` only
  lets each person see their own rows, and an alert is usually written while someone
  else is signed in (a lead assigning you a ticket, an agency replying);
- time-based alerts pass a ``dedupe_key`` so a sweep that runs every few seconds
  creates each one once.
"""

import json
from datetime import datetime, timedelta

from sqlalchemy import Select, delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import ALERT_KINDS, WORKABLE_STATUSES, Notification, Ticket
from app.db.session import SYSTEM, rowcount, session_for, utcnow
from app.tickets.sla import AT_RISK_ELAPSED, AT_RISK_REMAINING

RETENTION = timedelta(days=30)
TEXT_MAX = 300


def snippet(body: str, n: int = 140) -> str:
    """One line of a message for an alert: whitespace collapsed, cut at ``n`` characters."""
    flat = " ".join(body.split())
    return flat if len(flat) <= n else flat[: n - 1] + "…"


def alert(
    db: Session,
    *,
    user_id: int | None,
    ticket: Ticket,
    kind: str,
    text_: str,
    actor_id: int | None = None,
    actor_label: str = "OpsDesk",
    dedupe_key: str | None = None,
) -> bool:
    """Alert one person about ``ticket``. Returns False when skipped (no one, or their own action, or a repeat)."""
    if kind not in ALERT_KINDS:
        raise ValueError(f"unknown alert kind {kind!r}")
    if user_id is None or user_id == actor_id:
        return False
    stmt = (
        insert(Notification)  # no RETURNING: see implicit_returning on the model
        .values(
            user_id=user_id,
            agency_id=ticket.agency_id,
            ticket_id=ticket.id,
            kind=kind,
            text=text_[:TEXT_MAX],
            actor_label=actor_label[:200],
            dedupe_key=dedupe_key,
            created_at=utcnow(),
        )
        .on_conflict_do_nothing()
    )
    if rowcount(db.execute(stmt)) == 0:
        return False
    announce(db, user_id)
    return True


def announce(db: Session, user_id: int, what: str = "alerts") -> None:
    """Queue a live event for one user's open tabs (delivered at commit): their bell ("alerts")
    or their reminders ("reminders") changed. The hub sends it to that user only."""
    from app.platform.live import CHANNEL, PERSONAL_EVENTS  # late import: live imports auth, which imports the DB layer

    if what not in PERSONAL_EVENTS:
        raise ValueError(f"not a personal event: {what!r}")
    payload = json.dumps([{"type": what, "ticket_id": None, "agency_id": None, "user_id": user_id}])
    db.execute(text("SELECT pg_notify(:c, :p)"), {"c": CHANNEL, "p": payload})


def owner_changed(
    db: Session, ticket: Ticket, previous: int | None, *, why: str, actor_id: int | None, actor_label: str
) -> bool:
    """Alert the new owner when a ticket changes hands (routing, manual assign, return from an EM)."""
    if ticket.assignee_id is None or ticket.assignee_id == previous:
        return False
    return alert(
        db, user_id=ticket.assignee_id, ticket=ticket, kind="assigned",
        text_=why, actor_id=actor_id, actor_label=actor_label,
    )


def at_risk_key(t: Ticket) -> str:
    """Once per ticket and deadline; must match the NOT EXISTS in sweep_at_risk."""
    if t.sla_due_at is None:
        raise ValueError("at-risk alerts need an SLA deadline")
    return f"sla_at_risk:{t.id}:{int(t.sla_due_at.timestamp())}"


def at_risk_unalerted(now: datetime) -> Select[Ticket]:
    """Workable, owned tickets that are at risk now (same rule as sla.status_at) and not yet alerted for this deadline."""
    return select(Ticket).where(
        Ticket.status.in_(WORKABLE_STATUSES),
        Ticket.assignee_id.is_not(None),
        Ticket.sla_paused.is_(False),  # waiting on the agency: the clock is stopped
        Ticket.sla_due_at > now,
        text(
            "(tickets.sla_due_at < :soon OR "
            "tickets.created_at + (tickets.sla_due_at - tickets.created_at) * :frac <= :now)"
        ).bindparams(soon=now + AT_RISK_REMAINING, frac=AT_RISK_ELAPSED, now=now),
        # skip the ones already alerted, so each tick only touches new cases
        text(
            "NOT EXISTS (SELECT 1 FROM notifications n WHERE n.user_id = tickets.assignee_id "
            "AND n.dedupe_key = 'sla_at_risk:' || tickets.id || ':' || "
            "floor(extract(epoch FROM tickets.sla_due_at))::bigint)"
        ),
    )


def sweep_at_risk() -> int:
    """Alert owners of tickets that just became at risk. Once per ticket, owner and deadline."""
    now = utcnow()
    with session_for(SYSTEM) as db:
        rows = db.scalars(at_risk_unalerted(now)).all()
        made = 0
        for t in rows:
            if t.sla_due_at is None:  # the query only returns tickets with a deadline
                continue
            left = int((t.sla_due_at - now).total_seconds() // 60)
            when = f"{left // 60}h {left % 60:02d}m" if left >= 60 else f"{left} min"
            made += alert(
                db, user_id=t.assignee_id, ticket=t, kind="sla_at_risk",
                text_=f"At risk: due in {when} ({t.sla_basis})",
                actor_label="SLA monitor",
                dedupe_key=at_risk_key(t),
            )
        db.commit()
        return made


def purge_old() -> int:
    """Alerts older than RETENTION are deleted, read or not; the ticket timeline keeps the history."""
    with session_for(SYSTEM) as db:
        n = rowcount(db.execute(delete(Notification).where(Notification.created_at < utcnow() - RETENTION)))
        db.commit()
        return n
