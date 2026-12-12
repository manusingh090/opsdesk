from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.routes.tickets import _load
from app.auth import Principal, get_db, require_roles, require_staff
from app.db.models import WORKABLE_STATUSES, RoutingConfig, Ticket
from app.db.session import utcnow
from app.tickets import linkage, routing

router = APIRouter(prefix="/api", tags=["routing"])
PREVIEW_LIMIT = 25


class WeightsIn(BaseModel):
    region: float = Field(ge=0, le=1)
    skill: float = Field(ge=0, le=1)
    load: float = Field(ge=0, le=1)
    owner: float = Field(ge=0, le=1)


def _normalized(body: WeightsIn) -> dict[str, float]:
    try:
        return routing.normalize_weights(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


def _config_out(db: Session) -> dict[str, Any]:
    cfg = db.get(RoutingConfig, 1)
    return {
        "weights": routing.load_weights(db),
        "defaults": routing.DEFAULT_WEIGHTS,
        "updated_by": cfg.updated_by_label if cfg else "default",
        "updated_at": cfg.updated_at if cfg else None,
    }


@router.get("/tickets/{ticket_id}/routing")
def explain_ticket(ticket_id: int, _: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Every agent's score for this ticket if it were routed now, plus who is excluded and why."""
    t = _load(db, ticket_id)
    decision = routing.explain(db, t, linkage.case_ticket_ids(db, t.id))
    return {
        "ticket": {"id": t.id, "region": t.region, "priority": t.priority, "status": t.status},
        "current_owner_id": t.assignee_id,
        "current_owner": t.assignee.name if t.assignee else None,
        "stored_reason": t.routing_reason,
        "stored_score": t.routing_score,
        "routable": t.status in WORKABLE_STATUSES,
        "evaluated_at": utcnow(),
        **routing.decision_payload(decision),
    }


@router.get("/routing/config")
def get_config(_: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _config_out(db)


@router.put("/routing/config")
def set_config(body: WeightsIn, p: Principal = Depends(require_roles("lead")), db: Session = Depends(get_db)) -> dict[str, Any]:
    w = _normalized(body)
    cfg = db.get(RoutingConfig, 1) or RoutingConfig(id=1)
    cfg.region, cfg.skill, cfg.load, cfg.owner = w["region"], w["skill"], w["load"], w["owner"]
    cfg.updated_by_label, cfg.updated_at = p.name, utcnow()
    db.add(cfg)
    db.commit()
    return _config_out(db)


@router.post("/routing/preview")
def preview(body: WeightsIn, _: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """What-if: who would the most urgent open tickets go to under these weights? Changes nothing."""
    proposed = _normalized(body)
    current = routing.load_weights(db)
    tickets = db.scalars(
        select(Ticket)
        .options(selectinload(Ticket.assignee), selectinload(Ticket.agency))
        .where(Ticket.status.in_(WORKABLE_STATUSES))
        .order_by(Ticket.sla_due_at.asc().nulls_last(), Ticket.id)
        .limit(PREVIEW_LIMIT)
    ).all()
    rows = []
    for t in tickets:
        case_ids = linkage.case_ticket_ids(db, t.id)
        now_pick = routing.explain(db, t, case_ids, current)
        new_pick = routing.explain(db, t, case_ids, proposed)
        rows.append(
            {
                "id": t.id,
                "title": t.title,
                "agency": t.agency.name,
                "region": t.region,
                "priority": t.priority,
                "owner": t.assignee.name if t.assignee else None,
                "current_pick": now_pick.agent_name,
                "current_score": now_pick.score,
                "proposed_pick": new_pick.agent_name,
                "proposed_score": new_pick.score,
                "proposed_reason": new_pick.reason,
                "changed": now_pick.agent_id != new_pick.agent_id,
            }
        )
    return {"current": current, "proposed": proposed, "tickets": rows, "changed": sum(r["changed"] for r in rows)}
