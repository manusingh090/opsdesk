"""SLA calendar (USP #12): regional public holidays that P3 and P4 targets skip."""

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth import Principal, get_db, require_roles, require_staff
from app.db.models import REGIONS, WORKABLE_STATUSES, Holiday, Ticket
from app.db.session import utcnow
from app.tickets import calendar, pipeline, sla
from app.tickets.timeline import add_event

router = APIRouter(prefix="/api/calendar", tags=["sla calendar"])


class HolidayIn(BaseModel):
    region: str = Field(pattern=r"^[A-Z]{2,4}$")
    day: date
    name: str = Field(min_length=1, max_length=100)


def _preview(db: Session, region: str) -> dict[str, Any]:
    """What a P3 and a P4 ticket raised now would be given, with this calendar."""
    now = utcnow()
    hol = calendar.windows(db, region, now)
    out = {}
    for p in sla.HOLIDAY_PRIORITIES:
        plain = sla.compute_due(now, p, None, None)
        d = sla.compute_due(now, p, None, None, holidays=hol)
        out[p] = {"due_at": d.due_at, "basis": d.basis, "added_hours": round((d.due_at - plain.due_at).total_seconds() / 3600, 1)}
    return out


@router.get("")
def overview(_: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    today = utcnow().date()
    rows = db.scalars(
        select(Holiday).where(Holiday.day >= today - timedelta(days=7), Holiday.day <= today + timedelta(days=400)).order_by(Holiday.day)
    ).all()
    regions = []
    for code, label in REGIONS.items():
        regions.append({
            "code": code, "label": label, "tz": calendar.REGION_TZ.get(code, "UTC"),
            "holidays": [{"id": h.id, "day": h.day, "name": h.name, "past": h.day < today} for h in rows if h.region == code],
            "preview": _preview(db, code),
        })
    return {"priorities": list(sla.HOLIDAY_PRIORITIES), "regions": regions}


def _recalculate(db: Session, region: str, why: str, actor: Principal) -> int:
    """Open P3/P4 tickets of the region get their new deadline now."""
    moved = 0
    tickets = db.scalars(
        select(Ticket).options(selectinload(Ticket.agency))
        .where(Ticket.region == region, Ticket.priority.in_(sla.HOLIDAY_PRIORITIES), Ticket.status.in_(WORKABLE_STATUSES))
    ).all()
    for t in tickets:
        before = t.sla_due_at
        d = pipeline.apply_deadline(t)
        if d.due_at != before:
            add_event(db, t, "sla", f"{why}: SLA now due {d.due_at:%d %b %H:%M} UTC ({d.basis})",
                      actor_label=actor.name, actor_id=actor.user_id, public=True)
            moved += 1
    return moved


@router.post("", status_code=status.HTTP_201_CREATED)
def add_holiday(body: HolidayIn, p: Principal = Depends(require_roles("lead")), db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.region not in REGIONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown region")
    h = Holiday(region=body.region, day=body.day, name=body.name.strip())
    db.add(h)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "That day is already a holiday for this region") from exc
    moved = _recalculate(db, body.region, f"Holiday added ({h.name}, {h.day:%d %b})", p)
    db.commit()
    return {"id": h.id, "tickets_updated": moved}


@router.delete("/{holiday_id}")
def remove_holiday(holiday_id: int, p: Principal = Depends(require_roles("lead")), db: Session = Depends(get_db)) -> dict[str, Any]:
    h = db.get(Holiday, holiday_id)
    if h is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Holiday not found")
    region, label = h.region, f"Holiday removed ({h.name}, {h.day:%d %b})"
    db.delete(h)
    db.flush()
    moved = _recalculate(db, region, label, p)
    db.commit()
    return {"tickets_updated": moved}
