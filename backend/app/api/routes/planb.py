"""Plan B rebooking."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_roles, require_staff
from app.db.models import ACTIVE_STATUSES, Incident, Rebooking, Ticket
from app.tickets import planb as svc

router = APIRouter(prefix="/api", tags=["plan b"])


class HoldIn(BaseModel):
    inventory_id: int


def _ticket(db: Session, ticket_id: int) -> Ticket:
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return t


def _run(fn, *args):  # noqa: ANN001, ANN002, ANN202
    try:
        return fn(*args)
    except svc.PlanBError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get("/tickets/{ticket_id}/planb")
def options(ticket_id: int, _: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _run(svc.options, db, _ticket(db, ticket_id))


@router.post("/tickets/{ticket_id}/planb/hold")
def hold(ticket_id: int, body: HoldIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    t = _ticket(db, ticket_id)
    _run(svc.hold, db, t, body.inventory_id, p.name)
    db.commit()
    return svc.options(db, t)


def _rebooking(db: Session, rebooking_id: int) -> Rebooking:
    r = db.get(Rebooking, rebooking_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rebooking not found")
    return r


@router.post("/rebookings/{rebooking_id}/confirm")
def confirm(rebooking_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _rebooking(db, rebooking_id)
    _run(svc.confirm, db, r, p.name, p.user_id)
    db.commit()
    return svc.options(db, _ticket(db, r.ticket_id))


@router.post("/rebookings/{rebooking_id}/release")
def release(rebooking_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    r = _rebooking(db, rebooking_id)
    _run(svc.release, db, r, p.name)
    db.commit()
    return svc.options(db, _ticket(db, r.ticket_id))


def _members(db: Session, incident_id: int) -> list[Ticket]:
    if db.get(Incident, incident_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Incident not found")
    return list(db.scalars(select(Ticket).where(Ticket.incident_id == incident_id, Ticket.status.in_(ACTIVE_STATUSES)).order_by(Ticket.id)))


@router.post("/incidents/{incident_id}/rehouse")
def rehouse(incident_id: int, p: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict[str, Any]:
    held = svc.rehouse(db, _members(db, incident_id), p.name)
    db.commit()
    return {"held": held}


@router.post("/incidents/{incident_id}/confirm-rooms")
def confirm_rooms(incident_id: int, p: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict[str, Any]:
    done = []
    for t in _members(db, incident_id):
        r = db.scalar(select(Rebooking).where(Rebooking.ticket_id == t.id, Rebooking.status == "held"))
        if r is not None:
            nb = svc.confirm(db, r, p.name, p.user_id)
            done.append({"ticket_id": t.id, "new_tboh": nb.tboh, "hotel_name": nb.hotel_name})
    db.commit()
    return {"confirmed": done}
