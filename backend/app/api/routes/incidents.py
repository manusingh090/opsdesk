from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.serializers import summary
from app.auth import Principal, get_db, require_roles, require_staff
from app.db.models import Incident, Ticket
from app.db.session import utcnow
from app.tickets import incidents as svc

router = APIRouter(prefix="/api/incidents", tags=["disruptions"])
require_manage = require_roles("lead", "em")


class DeclareIn(BaseModel):
    kind: Literal["hotel", "supplier"]
    key: str = Field(min_length=1, max_length=200)
    title: str | None = Field(None, max_length=200)


class UpdateIn(BaseModel):
    body: str = Field(min_length=3, max_length=5000)


class ResolveIn(UpdateIn):
    resolve_tickets: bool = True


def _get(db: Session, incident_id: int) -> Incident:
    inc = db.scalar(select(Incident).options(selectinload(Incident.owner)).where(Incident.id == incident_id))
    if inc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Incident not found")
    return inc


def _detail(db: Session, inc: Incident) -> dict[str, Any]:
    now = utcnow()
    rows = db.scalars(
        select(Ticket).options(selectinload(Ticket.agency), selectinload(Ticket.assignee))
        .where(Ticket.incident_id == inc.id).order_by(Ticket.created_at)
    ).all()
    return {**svc.incident_out(db, inc, with_members=True), "members": [summary(t, now, staff=True).model_dump() for t in rows]}


@router.get("")
def overview(_: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    suggestions = [{**asdict(s), "title": s.title, "tickets": len(s.ticket_ids)} for s in svc.detect(db)]
    rows = db.scalars(select(Incident).options(selectinload(Incident.owner)).order_by(Incident.status, Incident.created_at.desc()).limit(30)).all()
    return {"suggestions": suggestions, "incidents": [svc.incident_out(db, i) for i in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
def declare(body: DeclareIn, p: Principal = Depends(require_manage), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        inc = svc.declare(db, kind=body.kind, key=body.key.strip(), title=(body.title or "").strip() or None, actor_label=p.name, actor_id=p.user_id)
    except svc.IncidentError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return _detail(db, _get(db, inc.id))


@router.get("/{incident_id}")
def get_incident(incident_id: int, _: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _detail(db, _get(db, incident_id))


@router.post("/{incident_id}/updates")
def post_update(incident_id: int, body: UpdateIn, p: Principal = Depends(require_manage), db: Session = Depends(get_db)) -> dict[str, Any]:
    inc = _get(db, incident_id)
    if inc.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, "This incident is resolved")
    svc.post_update(db, inc, body.body.strip(), actor_label=p.name, actor_id=p.user_id)
    db.commit()
    return _detail(db, _get(db, incident_id))


@router.post("/{incident_id}/resolve")
def resolve(incident_id: int, body: ResolveIn, p: Principal = Depends(require_manage), db: Session = Depends(get_db)) -> dict[str, Any]:
    inc = _get(db, incident_id)
    try:
        svc.resolve(db, inc, body.body.strip(), resolve_tickets=body.resolve_tickets, actor_label=p.name, actor_id=p.user_id)
    except svc.IncidentError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return _detail(db, _get(db, incident_id))
