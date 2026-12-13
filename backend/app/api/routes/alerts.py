"""The bell: your own in-app alerts. Row-level security limits every query to the caller's rows;
the explicit user filter below is a second check, not the only one."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_staff
from app.db.models import Notification, Ticket
from app.db.session import utcnow
from app.platform import alerts

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class AlertOut(BaseModel):
    id: int
    kind: str
    text: str
    ticket_id: int
    ticket_title: str
    actor_label: str
    created_at: datetime
    read: bool


class AlertList(BaseModel):
    unread: int
    items: list[AlertOut]


@router.get("", response_model=AlertList)
def list_alerts(
    limit: int = Query(20, ge=1, le=50), p: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> AlertList:
    mine = Notification.user_id == p.user_id
    unread = db.scalar(select(func.count()).select_from(Notification).where(mine, Notification.read_at.is_(None))) or 0
    rows = db.execute(
        select(Notification, Ticket.title)
        .join(Ticket, Ticket.id == Notification.ticket_id)
        .where(mine)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    ).all()
    items = [
        AlertOut(
            id=n.id, kind=n.kind, text=n.text, ticket_id=n.ticket_id, ticket_title=title,
            actor_label=n.actor_label, created_at=n.created_at, read=n.read_at is not None,
        )
        for n, title in rows
    ]
    return AlertList(unread=unread, items=items)


@router.post("/{alert_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_read(alert_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> Response:
    n = db.scalar(select(Notification).where(Notification.id == alert_id, Notification.user_id == p.user_id))
    if n is None:  # also what someone else's alert looks like
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert not found")
    if n.read_at is None:
        n.read_at = utcnow()
        alerts.announce(db, p.user_id)  # your other tabs update their count
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
def mark_all_read(p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> Response:
    db.execute(
        update(Notification)
        .where(Notification.user_id == p.user_id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    alerts.announce(db, p.user_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
