"""Accounts: agency tiers and the SLA each one is promised (USP #8)."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import Principal, get_db, get_principal, require_roles, require_staff
from app.db.models import Agency, Ticket
from app.reports import accounts as report
from app.reports import agency_health
from app.tickets import pipeline, tiers
from app.tickets.timeline import add_event

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


@router.get("/health")
def health(_: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Every agency's health over the last 30 days, least healthy first (churn warning)."""
    return {"days": agency_health.WINDOW.days, "agencies": agency_health.compute(db)}


class TierIn(BaseModel):
    tier: Literal["platinum", "gold", "silver"]


@router.get("")
def overview(days: int = Query(30, ge=7, le=365), _: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    return report.compute(db, days)


@router.get("/mine")
def mine(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """An agency's own tier and targets (shown when it raises a ticket)."""
    if p.agency_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff have no account tier")
    a = db.get(Agency, p.agency_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agency not found")
    return {"tier": a.tier, "tier_label": tiers.label(a.tier), "targets": tiers.targets(a.tier)}


@router.patch("/{agency_id}")
def set_tier(
    agency_id: int, body: TierIn, p: Principal = Depends(require_roles("lead")), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Move an agency to another tier. Its open tickets (not yet escalated) get the new deadline now."""
    a = db.get(Agency, agency_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agency not found")
    old = a.tier
    a.tier = body.tier
    moved = 0
    if old != body.tier:
        open_tickets = db.scalars(
            select(Ticket).options(selectinload(Ticket.agency))
            .where(Ticket.agency_id == a.id, Ticket.status.in_(("new", "open", "pending")))
        ).all()
        for t in open_tickets:
            before = t.sla_due_at
            d = pipeline.apply_deadline(t)
            if d.due_at != before:
                add_event(
                    db, t, "sla",
                    f"Account moved {tiers.label(old)} → {tiers.label(body.tier)}: SLA due {d.due_at:%d %b %H:%M} UTC ({d.basis})",
                    actor_label=p.name, actor_id=p.user_id, public=True,
                )
                moved += 1
    db.commit()
    return {"id": a.id, "tier": a.tier, "tier_label": tiers.label(a.tier), "tickets_updated": moved}
