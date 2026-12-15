"""Arrival radar and hotel reconfirmation."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_staff
from app.db.models import Booking, Reconfirmation
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import automations
from app.tickets import arrivals as svc

router = APIRouter(prefix="/api", tags=["arrival radar"])


class AnswerIn(BaseModel):
    confirmed: bool
    confirmation_number: str | None = Field(None, max_length=60)
    note: str | None = Field(None, max_length=2000)


@router.get("/arrivals")
def radar(hours: int = Query(24, ge=1, le=72), _: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = svc.radar(db, utcnow(), hours)
    recs = [r["reconfirmation"] for r in rows if r["reconfirmation"]]
    return {
        "hours": hours,
        "auto": automations.is_enabled(db, svc.AUTOMATION_KEY),
        "kpis": {
            "arrivals": len(rows),
            "high": sum(r["level"] == "high" for r in rows),
            "medium": sum(r["level"] == "medium" for r in rows),
            "asked": sum(r["status"] == "requested" for r in recs),
            "reconfirmed": sum(r["status"] == "confirmed" for r in recs),
            "problems": sum(r["status"] in ("problem", "no_answer") for r in recs),
        },
        "arrivals": rows,
    }


def _link_out(db: Session, rec: Reconfirmation) -> dict[str, Any]:
    b = db.get(Booking, rec.tboh)
    return {"reconfirmation": svc.rec_out(rec), "path": f"/c/{svc.make_link(rec, b.check_in)}" if b else None}


@router.post("/arrivals/{tboh}/reconfirm")
def reconfirm(tboh: str, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    b = db.get(Booking, tboh)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")
    rec, _created = svc.request(db, b, p.name)
    db.commit()
    return _link_out(db, rec)


@router.post("/arrivals/reconfirm-high")
def reconfirm_high(p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    asked = 0
    for a in svc.radar(db, utcnow()):
        if a["level"] == "high" and a["reconfirmation"] is None and a["status"] != "supplier_cancelled":
            _rec, created = svc.request(db, db.get_one(Booking, a["tboh"]), p.name)
            asked += created
    db.commit()
    return {"asked": asked}


def _view(db: Session, rec: Reconfirmation) -> dict[str, Any]:
    b = db.get(Booking, rec.tboh)
    return {
        "recipient": rec.recipient_name, "status": rec.status, "confirmation_number": rec.confirmation_number,
        "booking": {"tboh": rec.tboh, "hotel_name": b.hotel_name if b else None, "check_in": b.check_in if b else None,
                    "hotel_tz": b.hotel_tz if b else None, "supplier_name": b.supplier_name if b else None},
    }


def _rec_for(db: Session, token: str) -> Reconfirmation:
    rid = svc.read_link(token)
    rec = db.get(Reconfirmation, rid) if rid else None
    if rec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is invalid or has expired.")
    return rec


@router.get("/public/reconfirm/{token}")
def public_view(token: str) -> dict[str, Any]:
    """No sign-in: the hotel sees only the booking reference, hotel and arrival date."""
    with session_for(SYSTEM) as db:
        return _view(db, _rec_for(db, token))


@router.post("/public/reconfirm/{token}")
def public_answer(token: str, body: AnswerIn) -> dict[str, Any]:
    with session_for(SYSTEM) as db:
        rec = _rec_for(db, token)
        try:
            svc.answer(db, rec, confirmed=body.confirmed, confirmation_number=body.confirmation_number, note=body.note)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
        db.commit()
        return _view(db, rec)
