"""Self-service tracker: agencies (and their travellers, by link) check a booking or refund."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, get_principal, require_staff
from app.db.models import Agency, Booking
from app.db.session import SYSTEM, session_for, utcnow
from app.tickets import tracker

router = APIRouter(prefix="/api", tags=["tracker"])


def _booking(db: Session, tboh: str) -> Booking:
    b = db.get(Booking, tboh)  # RLS: an agency only finds its own bookings
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No booking with this TBOH for your agency")
    return b


@router.get("/track")
def watchlist(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Bookings worth watching: refunds in progress or credited in the last 30 days, and unconfirmed or supplier-cancelled stays."""
    now = utcnow()
    q = select(Booking).where(
        or_(
            Booking.refund_status.in_(tracker.IN_PROGRESS),
            Booking.refund_credited_at >= now - tracker.LINK_TTL * 2,
            (Booking.status.in_(("on request", "on_request", "pending", "supplier_cancelled"))) & (Booking.check_in > now),
        )
    ).order_by(Booking.check_in).limit(50)
    names = {a.id: a.name for a in db.scalars(select(Agency))} if p.is_staff else {}
    out = []
    for b in db.scalars(q):
        v = tracker.track(db, b, now)
        v["agency"] = names.get(b.agency_id)
        out.append(v)

    def rank(v: dict[str, Any]) -> tuple[int, Any]:
        r = v["refund"]
        if r is None:
            return (2, v["check_in"])  # unconfirmed or supplier-cancelled stays
        if r["late"]:
            return (0, r["eta"])
        return (1, r["eta"] or now) if r["status"] != "credited" else (3, -(r["steps"][-1]["at"] or now).timestamp())

    return sorted(out, key=rank)


@router.get("/track/stats")
def lookup_stats(days: int = Query(30, ge=1, le=365), _: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    return tracker.stats(db, days)


@router.get("/track/{tboh}")
def track_one(
    tboh: str,
    source: Literal["portal", "new_ticket"] = "portal",
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    b = _booking(db, tboh)
    if not p.is_staff:  # count agency self-service only
        tracker.record(db, b, source)
        db.commit()
    return tracker.track(db, b)


@router.post("/track/{tboh}/link")
def share_link(tboh: str, _: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    b = _booking(db, tboh)
    token, expires = tracker.make_link(b.tboh)
    return {"path": f"/t/{token}", "expires_at": expires}


@router.get("/public/track/{token}")
def public_track(token: str) -> dict[str, Any]:
    """No sign-in: the signed link is the permission, and it shows only the traveller's view."""
    tboh = tracker.read_link(token)
    if tboh is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is invalid or has expired. Ask your travel agency for a new one.")
    with session_for(SYSTEM) as db:
        b = db.get(Booking, tboh)
        if b is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is invalid or has expired. Ask your travel agency for a new one.")
        agency = db.get(Agency, b.agency_id)
        tracker.record(db, b, "link")
        db.commit()
        return tracker.public_view(b, agency.name if agency else None)
