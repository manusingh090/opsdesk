"""Group bookings: every room of the ticket's group, and one action to reconfirm them all. Staff only."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_staff
from app.db.models import Ticket
from app.db.session import utcnow
from app.tickets import groups
from app.tickets.timeline import add_event

router = APIRouter(prefix="/api/tickets", tags=["groups"])


def _ticket(db: Session, ticket_id: int) -> Ticket:
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return t


@router.get("/{ticket_id}/group")
def get_group(ticket_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any] | None:
    return groups.view(db, _ticket(db, ticket_id), utcnow())


@router.post("/{ticket_id}/group/reconfirm")
def reconfirm_group(ticket_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    t = _ticket(db, ticket_id)
    now = utcnow()
    if groups.view(db, t, now) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This ticket's booking is not part of a group")
    asked = groups.reconfirm_all(db, t, p.name, now)
    if asked:
        add_event(db, t, "reconfirm", f"Asked the hotel to reconfirm {asked} room(s) of the group", actor_label=p.name, actor_id=p.user_id)
    db.commit()
    return {"asked": asked, "group": groups.view(db, t, now)}
