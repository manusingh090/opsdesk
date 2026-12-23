"""First-class escalation to Escalation Managers (Problem 4), plus the SLA breach sweep
(run every few seconds by workers.py)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import WORKABLE_STATUSES, Ticket, TimelineEvent, User
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import alerts, automations
from app.tickets import routing
from app.tickets.side_threads import note_transfer
from app.tickets.timeline import add_event


class EscalationError(ValueError):
    pass


def pick_escalation_manager(db: Session, region: str) -> User:
    # Same race as routing: count escalated tickets per EM only after locking, so two
    # escalations at once do not both pick the least-loaded EM on stale counts.
    routing.lock_staff(db)
    ems = db.scalars(select(User).where(User.role == "em").order_by(User.id)).all()
    if not ems:
        raise EscalationError("No Escalation Manager is configured")
    loads = dict(
        db.execute(
            select(Ticket.assignee_id, func.count())
            .where(Ticket.status == "escalated", Ticket.assignee_id.is_not(None))
            .group_by(Ticket.assignee_id)
        ).all()
    )
    pool = [e for e in ems if e.available and region in e.regions] or [e for e in ems if e.available] or list(ems)
    return min(pool, key=lambda e: (loads.get(e.id, 0), e.id))


def escalate(
    db: Session,
    ticket: Ticket,
    *,
    reason: str,
    actor_label: str,
    actor_id: int | None = None,
    auto: bool = False,
) -> User:
    if ticket.status not in WORKABLE_STATUSES:
        raise EscalationError(f"A {ticket.status} ticket cannot be escalated")
    em = pick_escalation_manager(db, ticket.region)
    ticket.escalated_from_id = ticket.assignee_id
    ticket.assignee_id = em.id
    ticket.note_owner(utcnow())
    ticket.status = "escalated"
    ticket.escalated_at = utcnow()
    ticket.escalation_reason = reason
    verb = "Auto-escalated" if auto else "Escalated"
    add_event(
        db,
        ticket,
        "escalated",
        f"{verb} to {em.name} (Escalation Manager): {reason}",
        actor_label=actor_label,
        actor_id=actor_id,
        data={"em_id": em.id, "from_assignee_id": ticket.escalated_from_id, "auto": auto},
    )
    add_event(
        db,
        ticket,
        "escalated_public",
        "Your ticket has been escalated to an Escalation Manager",
        actor_label="OpsDesk",
        public=True,
    )
    note_transfer(db, ticket, ticket.escalated_from_id, em.id, actor_label=actor_label)
    alerts.alert(
        db, user_id=em.id, ticket=ticket, kind="escalated", text_=f"{verb} to you: {reason}",
        actor_id=actor_id, actor_label=actor_label,
    )
    if ticket.escalated_from_id != em.id:
        alerts.alert(
            db, user_id=ticket.escalated_from_id, ticket=ticket, kind="sla_breached" if auto else "escalated",
            text_=(f"SLA breached; escalated to {em.name}" if auto else f"Escalated to {em.name} by {actor_label}: {reason}"),
            actor_id=actor_id, actor_label=actor_label,
        )
    return em


def deescalate(db: Session, ticket: Ticket, *, note: str, actor_label: str, actor_id: int) -> None:
    if ticket.status != "escalated":
        raise EscalationError("Only escalated tickets can be returned to the agent queue")
    back_to = ticket.escalated_from_id
    em_id = ticket.assignee_id
    ticket.status = "open"
    ticket.assignee_id = back_to
    add_event(
        db,
        ticket,
        "deescalated",
        f"Returned to agent queue by {actor_label}: {note}",
        actor_label=actor_label,
        actor_id=actor_id,
        data={"assignee_id": back_to},
    )
    note_transfer(db, ticket, em_id, back_to, actor_label=actor_label)
    alerts.owner_changed(
        db, ticket, em_id, why=f"Returned to you by {actor_label}: {note}", actor_id=actor_id, actor_label=actor_label
    )


def sweep_breaches() -> int:
    """Auto-escalate every workable ticket whose travel-clock deadline has passed.

    Once per deadline: a ticket an Escalation Manager returned after its deadline stays with
    the agent (still flagged as breached). A later deadline, missed after the return, counts again.
    """
    now = utcnow()
    returned_since_due = (
        select(TimelineEvent.id)
        .where(TimelineEvent.ticket_id == Ticket.id, TimelineEvent.kind == "deescalated", TimelineEvent.at >= Ticket.sla_due_at)
        .exists()
    )
    with session_for(SYSTEM) as db:
        if not automations.is_enabled(db, "sla_escalation"):
            return 0  # paused: breaches stay flagged in the queues, nobody is escalated automatically
        breached = db.scalars(
            select(Ticket)
            .where(
                Ticket.status.in_(WORKABLE_STATUSES), Ticket.sla_paused.is_(False), Ticket.sla_due_at < now, ~returned_since_due
            )
            .order_by(Ticket.sla_due_at)
            .with_for_update(skip_locked=True)
        ).all()
        for t in breached:
            due = t.sla_due_at.strftime("%d %b %H:%M UTC") if t.sla_due_at else "?"
            escalate(db, t, reason=f"SLA breached (due {due}, {t.sla_basis})", actor_label="SLA monitor", auto=True)
        db.commit()
        return len(breached)

