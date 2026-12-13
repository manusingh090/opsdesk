from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_roles, require_staff
from app.config import get_settings
from app.db.models import ACTIVE_STATUSES, Agency, Booking, ProactiveSignal, Ticket
from app.db.session import utcnow
from app.tickets import proactive, tracker

router = APIRouter(prefix="/api", tags=["proactive"])


class FeedEvent(BaseModel):
    status: Literal["confirmed", "on request", "supplier_cancelled"]


class RefundEvent(BaseModel):
    stage: Literal["requested", "with_supplier", "approved", "credited"]
    eta_days: float | None = Field(None, ge=-30, le=60)  # expected credit date, days from now


def _demo_only() -> None:
    if not get_settings().demo_mode:  # a stand-in for the TBO booking system's event feed
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The booking feed simulator is only available in demo mode")


@router.post("/proactive/run")
def run_now(_: Principal = Depends(require_roles("lead", "em"))) -> dict[str, Any]:
    """Run the proactive watch now instead of waiting for its next minute."""
    return {"opened": proactive.sweep()}


@router.get("/booking-feed")
def booking_feed(_: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    _demo_only()
    agencies = {a.id: a.name for a in db.scalars(select(Agency))}
    open_ticket = {
        tb: tid
        for tid, tb in db.execute(
            select(Ticket.id, Ticket.tboh).where(Ticket.status.in_(ACTIVE_STATUSES), Ticket.tboh.is_not(None)).order_by(Ticket.id)
        ).all()
    }
    signals: dict[str, list[dict[str, Any]]] = {}
    for s in db.scalars(select(ProactiveSignal).order_by(ProactiveSignal.detected_at)):
        signals.setdefault(s.tboh, []).append({"rule": s.rule, "ticket_id": s.ticket_id, "detected_at": s.detected_at})
    rows = db.scalars(select(Booking).where(~Booking.tboh.like("9%")).order_by(Booking.check_in)).all()
    return [
        {
            "tboh": b.tboh, "agency": agencies.get(b.agency_id), "hotel_name": b.hotel_name, "supplier_name": b.supplier_name,
            "check_in": b.check_in, "lcd": b.lcd, "status": b.status, "amount": b.amount, "currency": b.currency,
            "open_ticket_id": open_ticket.get(b.tboh), "proactive": signals.get(b.tboh, []),
            "refund_status": b.refund_status, "refund_eta": b.refund_eta,
        }
        for b in rows
    ]


@router.post("/booking-feed/{tboh}")
def feed_event(
    tboh: str, body: FeedEvent, _: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Simulate the booking system reporting a status change, then run the watch for that booking."""
    _demo_only()
    b = db.get(Booking, tboh)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")
    b.status = body.status
    db.commit()
    return {"tboh": tboh, "status": body.status, "opened": proactive.sweep(only_tboh=tboh)}


@router.post("/booking-feed/{tboh}/refund")
def refund_event(
    tboh: str, body: RefundEvent, _: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Simulate the booking system moving a refund on; open tickets on the booking are told."""
    _demo_only()
    b = db.get(Booking, tboh)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Booking not found")
    if b.status not in ("cancelled", "supplier_cancelled"):
        b.status = "cancelled"
    eta = utcnow() + timedelta(days=body.eta_days) if body.eta_days is not None else None
    told = tracker.advance(db, b, body.stage, eta=eta)
    db.commit()
    return {"tboh": tboh, "stage": body.stage, "tickets_told": told, "opened": proactive.sweep(only_tboh=tboh)}
