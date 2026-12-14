"""Agents and Escalation Managers: who is on shift, their load, and availability."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.language import LANGUAGES
from app.api.schemas import AgentOut, AgentPatch
from app.auth import Principal, get_db, require_roles, require_staff
from app.db.models import ACTIVE_STATUSES, Ticket, User
from app.db.session import utcnow
from app.reports import staffing
from app.tickets import routing

router = APIRouter(prefix="/api", tags=["agents"])


def _agent_out(u: User, load: int, now: datetime) -> AgentOut:
    snap = routing.AgentSnapshot(
        u.id, u.name, tuple(u.regions), tuple(u.priority_skills), u.capacity, load,
        u.shift_start_hour, u.shift_end_hour, u.available, tuple(u.languages or ("en",)),
    )
    return AgentOut(
        id=u.id, name=u.name, role=u.role, regions=list(u.regions), priority_skills=list(u.priority_skills),
        capacity=u.capacity, load=load, available=u.available, on_shift=snap.on_shift(now),
        shift=f"{u.shift_start_hour:02d}:00–{u.shift_end_hour:02d}:00 UTC",
        languages=list(u.languages or ["en"]),
    )


@router.get("/agents", response_model=list[AgentOut])
def agents(_: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> list[AgentOut]:
    loads = dict(
        db.execute(
            select(Ticket.assignee_id, func.count())
            .where(Ticket.assignee_id.is_not(None), Ticket.status.in_(ACTIVE_STATUSES))
            .group_by(Ticket.assignee_id)
        ).all()
    )
    now = utcnow()
    users = db.scalars(select(User).where(User.role.in_(("agent", "em"))).order_by(User.role, User.id)).all()
    return [_agent_out(u, loads.get(u.id, 0), now) for u in users]


class StaffOut(BaseModel):
    id: int
    name: str
    role: str


@router.get("/agents/staffing")
def staffing_forecast(_: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict:
    """Tickets expected per region per hour for the next 24 hours, against who is on shift."""
    return staffing.compute(db)


@router.get("/staff", response_model=list[StaffOut])
def staff(_: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> list[StaffOut]:
    """Every staff member (agents, EMs, leads), for the @mention picker."""
    users = db.scalars(select(User).where(User.role.in_(("agent", "em", "lead"))).order_by(User.name)).all()
    return [StaffOut(id=u.id, name=u.name, role=u.role) for u in users]


@router.patch("/agents/{user_id}", response_model=AgentOut)
def set_availability(
    user_id: int, body: AgentPatch, p: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> AgentOut:
    if p.role != "lead" and p.user_id != user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a lead can change someone else's availability")
    u = db.get(User, user_id)
    if u is None or u.role not in ("agent", "em"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    if body.languages is not None:
        if p.role != "lead":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a lead can change languages")
        unknown = [c for c in body.languages if c not in LANGUAGES]
        if unknown:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unknown language: {', '.join(unknown)}")
        u.languages = list(dict.fromkeys(body.languages)) or ["en"]
    if body.available is not None:
        u.available = body.available
    db.commit()
    load = db.scalar(
        select(func.count()).where(Ticket.assignee_id == u.id, Ticket.status.in_(ACTIVE_STATUSES))
    ) or 0
    return _agent_out(u, load, utcnow())
