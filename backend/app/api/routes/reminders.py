"""Your own reminders on a ticket. Row-level security limits every query to the caller's rows;
the explicit user filters are a second check, not the only one."""

from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_staff
from app.db.models import Reminder, Ticket
from app.platform import alerts, reminders
from app.tickets import idempotency

router = APIRouter(tags=["reminders"])


class ReminderIn(BaseModel):
    due_at: AwareDatetime  # the browser turns "tomorrow 9:00" into an exact instant
    note: str = Field("", max_length=300)


class ReminderOut(BaseModel):
    id: int
    ticket_id: int
    due_at: datetime
    note: str
    created_at: datetime


def _out(r: Reminder) -> ReminderOut:
    return ReminderOut(id=r.id, ticket_id=r.ticket_id, due_at=r.due_at, note=r.note, created_at=r.created_at)


def _pending(db: Session, p: Principal, ticket_id: int) -> list[ReminderOut]:
    rows = db.scalars(
        select(Reminder)
        .where(Reminder.ticket_id == ticket_id, Reminder.user_id == p.user_id, Reminder.status == "pending")
        .order_by(Reminder.due_at, Reminder.id)
    )
    return [_out(r) for r in rows]


@router.get("/api/tickets/{ticket_id}/reminders", response_model=list[ReminderOut])
def list_mine(ticket_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> list[ReminderOut]:
    return _pending(db, p, ticket_id)


@router.post("/api/tickets/{ticket_id}/reminders", response_model=list[ReminderOut], status_code=status.HTTP_201_CREATED)
def add(
    ticket_id: int,
    body: ReminderIn,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=100),
    p: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
) -> list[ReminderOut]:
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    if idempotency.claim(db, p, idempotency_key, f"reminder:{t.id}", body.model_dump(mode="json")) is not None:
        response.status_code = status.HTTP_200_OK
        response.headers[idempotency.REPLAY_HEADER] = "true"
        return _pending(db, p, t.id)
    try:
        r = reminders.create(db, t, p.user_id, body.due_at, body.note)
    except reminders.ReminderError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    idempotency.bind(db, r.id)
    db.commit()
    return _pending(db, p, t.id)


@router.delete("/api/reminders/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel(reminder_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> Response:
    r = db.scalar(
        select(Reminder)
        .where(Reminder.id == reminder_id, Reminder.user_id == p.user_id, Reminder.status == "pending")
        .with_for_update()
    )
    if r is None:  # also someone else's, or one that already fired
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found or already fired")
    r.status = "cancelled"
    alerts.announce(db, p.user_id, "reminders")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
