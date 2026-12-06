from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..auth import Principal, get_db, get_principal, require_staff
from ..config import get_settings
from ..db import utcnow
from ..models import (
    ACTIVE_STATUSES,
    PRIORITIES,
    REGIONS,
    STATUSES,
    WORKABLE_STATUSES,
    Agency,
    Booking,
    InboundEmail,
    Ticket,
    User,
)
from ..schemas import AgentOut, AgentPatch, IntentSuggestIn
from ..services import intent as intent_svc
from ..services import routing
from ..services.intent_data import INTENTS
from ..services.sla import AT_RISK_ELAPSED, AT_RISK_REMAINING
from ..services.triage import AGENCY_PRIORITIES

router = APIRouter(prefix="/api", tags=["core"])


@router.get("/meta")
def meta() -> dict:
    return {
        "intents": [{"key": k, "label": v} for k, v in INTENTS.items()],
        "priorities": list(PRIORITIES),
        # What an agency may pick; P1 is set by the travel clock or an agent.
        "agency_priorities": list(AGENCY_PRIORITIES),
        "statuses": list(STATUSES),
        "regions": [{"code": k, "label": v} for k, v in REGIONS.items()],
        "sla": {
            "at_risk_elapsed": AT_RISK_ELAPSED,
            "at_risk_remaining_seconds": int(AT_RISK_REMAINING.total_seconds()),
        },
        "intent_auto_threshold": intent_svc.AUTO_APPLY_THRESHOLD,
        # Demo-only tools (the test email sender) show only when this is on.
        "demo_mode": get_settings().demo_mode,
    }


@router.post("/intents/suggest")
def suggest_intent(body: IntentSuggestIn, _: Principal = Depends(get_principal)) -> list[dict]:
    return [s.__dict__ for s in intent_svc.suggest(body.text)]


@router.get("/bookings/{tboh}")
def get_booking(tboh: str, _: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict:
    b = db.get(Booking, tboh)  # RLS: agencies only see their own bookings
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")
    return {
        "tboh": b.tboh,
        "agency_id": b.agency_id,
        "hotel_name": b.hotel_name,
        "city": b.city,
        "supplier_name": b.supplier_name,
        "check_in": b.check_in,
        "lcd": b.lcd,
        "hotel_tz": b.hotel_tz,
        "status": b.status,
    }


@router.get("/agencies")
def agencies(_: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(Agency).order_by(Agency.name)).all()
    return [{"id": a.id, "name": a.name, "city": a.city, "region": a.region} for a in rows]


def _agent_out(u: User, load: int, now) -> AgentOut:  # noqa: ANN001
    snap = routing.AgentSnapshot(
        u.id, u.name, tuple(u.regions), tuple(u.priority_skills), u.capacity, load,
        u.shift_start_hour, u.shift_end_hour, u.available,
    )
    return AgentOut(
        id=u.id, name=u.name, role=u.role, regions=list(u.regions), priority_skills=list(u.priority_skills),
        capacity=u.capacity, load=load, available=u.available, on_shift=snap.on_shift(now),
        shift=f"{u.shift_start_hour:02d}:00–{u.shift_end_hour:02d}:00 UTC",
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


@router.patch("/agents/{user_id}", response_model=AgentOut)
def set_availability(
    user_id: int, body: AgentPatch, p: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> AgentOut:
    if p.role != "lead" and p.user_id != user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a lead can change someone else's availability")
    u = db.get(User, user_id)
    if u is None or u.role not in ("agent", "em"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    u.available = body.available
    db.commit()
    load = db.scalar(
        select(func.count()).where(Ticket.assignee_id == u.id, Ticket.status.in_(ACTIVE_STATUSES))
    ) or 0
    return _agent_out(u, load, utcnow())


@router.get("/stats")
def stats(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict:
    now = utcnow()

    def count(*conds) -> int:  # noqa: ANN002
        return db.scalar(select(func.count(Ticket.id)).where(*conds)) or 0

    if not p.is_staff:
        return {"all": count(), "open": count(Ticket.status.in_(ACTIVE_STATUSES))}
    return {
        "triage": count(Ticket.assignee_id.is_(None), Ticket.status.in_(WORKABLE_STATUSES)),
        "mine": count(Ticket.assignee_id == p.user_id, Ticket.status.in_(ACTIVE_STATUSES)),
        "open": count(Ticket.status.in_(ACTIVE_STATUSES)),
        "at_risk": count(
            Ticket.status.in_(WORKABLE_STATUSES),
            or_(
                Ticket.sla_due_at < now + AT_RISK_REMAINING,
                (now - Ticket.created_at) >= (Ticket.sla_due_at - Ticket.created_at) * AT_RISK_ELAPSED,
            ),
        ),
        "escalations": count(Ticket.status == "escalated"),
        "inbox": db.scalar(
            select(func.count(InboundEmail.id)).where(InboundEmail.status.in_(("unmatched", "held")))
        ) or 0,
        "all": count(),
    }
