"""Reminders: "remind me about this ticket at <time>", for the person who set it.

A reminder never hides the ticket or pauses its SLA. The reminder job (workers.py) claims
due reminders with FOR UPDATE SKIP LOCKED, so two API processes never fire one twice,
and turns each into an alert plus an internal timeline entry in the same transaction.
"""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Reminder, Ticket, User
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import alerts
from app.tickets.timeline import add_event

MIN_LEAD = timedelta(minutes=1)
MAX_AHEAD = timedelta(days=60)
MAX_PENDING_PER_TICKET = 10
BATCH = 100


class ReminderError(ValueError):
    pass


def create(db: Session, ticket: Ticket, user_id: int, due_at, note: str) -> Reminder:  # noqa: ANN001
    now = utcnow()
    if due_at < now + MIN_LEAD:
        raise ReminderError("Pick a time at least a minute from now")
    if due_at > now + MAX_AHEAD:
        raise ReminderError("Reminders can be set up to 60 days ahead")
    pending = db.scalars(
        select(Reminder.id).where(
            Reminder.user_id == user_id, Reminder.ticket_id == ticket.id, Reminder.status == "pending"
        )
    ).all()
    if len(pending) >= MAX_PENDING_PER_TICKET:
        raise ReminderError(f"You already have {MAX_PENDING_PER_TICKET} reminders on this ticket")
    r = Reminder(
        user_id=user_id, agency_id=ticket.agency_id, ticket_id=ticket.id,
        due_at=due_at, note=note.strip(), status="pending", created_at=now,
    )
    db.add(r)
    db.flush()
    alerts.announce(db, user_id, "reminders")  # your other tabs and queues show the reminder icon
    return r


def fire_due() -> int:
    """Turn every due reminder into an alert and a timeline entry. Returns how many fired."""
    now = utcnow()
    with session_for(SYSTEM) as db:
        due = db.scalars(
            select(Reminder)
            .where(Reminder.status == "pending", Reminder.due_at <= now)
            .order_by(Reminder.due_at, Reminder.id)
            .limit(BATCH)
            .with_for_update(skip_locked=True)
        ).all()
        for r in due:
            ticket = db.get(Ticket, r.ticket_id)
            who = db.get(User, r.user_id)
            if ticket is None or who is None:  # deleted since: nothing to remind about
                r.status, r.fired_at = "cancelled", now
                continue
            note = r.note or "Follow up on this ticket"
            alerts.alert(
                db, user_id=r.user_id, ticket=ticket, kind="reminder", text_=note,
                actor_label="Reminder", dedupe_key=f"reminder:{r.id}",
            )
            add_event(
                db, ticket, "reminder", f"Reminder for {who.name}: {note}",
                actor_label="Reminder", data={"reminder_id": r.id, "user_id": r.user_id},
            )
            r.status, r.fired_at = "fired", now
            alerts.announce(db, r.user_id, "reminders")
        db.commit()
        return len(due)
