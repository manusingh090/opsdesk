from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_roles
from app.db.models import PilotSettings
from app.db.session import utcnow
from app.reports import breach_cost, cost, pilot

router = APIRouter(prefix="/api/pilot", tags=["pilot"])


class PilotSettingsIn(BaseModel):
    link_target: float = Field(ge=0, le=1)
    owner_minutes_target: float = Field(gt=0, le=1440)
    breach_baseline: float = Field(ge=0, le=1)
    baseline_note: str = Field("", max_length=300)


@router.get("")
def get_pilot(
    days: int = Query(7, ge=1, le=90), _: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return pilot.compute(db, days, utcnow())


@router.get("/cost")
def get_cost(_: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Running cost this month vs Zendesk's list price for the same seats."""
    return cost.compute(db, utcnow())


@router.get("/breach-cost")
def get_breach_cost(_: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict[str, Any]:
    """What missed SLAs, broken promises and repeat contacts cost in the last 30 days, in rupees."""
    return breach_cost.compute(db)


@router.put("/settings")
def set_settings(body: PilotSettingsIn, p: Principal = Depends(require_roles("lead")), db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg = db.get(PilotSettings, 1) or PilotSettings(id=1)
    cfg.link_target = body.link_target
    cfg.owner_minutes_target = body.owner_minutes_target
    cfg.breach_baseline = body.breach_baseline
    cfg.baseline_note = body.baseline_note.strip()
    cfg.updated_by_label, cfg.updated_at = p.name, utcnow()
    db.add(cfg)
    db.commit()
    return pilot.compute(db, 7, utcnow())
