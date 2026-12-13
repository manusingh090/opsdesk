"""Reference data every screen needs: labels and thresholds, intent suggestions while
typing, booking lookup and the agency list."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import intent as intent_svc
from app.ai import translate as translation
from app.ai.intent_data import INTENTS
from app.ai.language import LANGUAGES
from app.api.schemas import IntentSuggestIn
from app.auth import Principal, get_db, get_principal, require_staff
from app.config import get_settings
from app.db.models import PRIORITIES, REGIONS, STATUSES, Agency, Booking
from app.tickets.priority import AGENCY_PRIORITIES
from app.tickets.sla import AT_RISK_ELAPSED, AT_RISK_REMAINING

router = APIRouter(prefix="/api", tags=["reference"])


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
        "languages": [{"code": k, "label": v} for k, v in LANGUAGES.items()],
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


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    target: str = Field(pattern=r"^[a-z]{2}$")


@router.get("/translate/status")
def translate_status(_: Principal = Depends(require_staff)) -> dict:
    return {"enabled": translation.enabled()}


@router.post("/translate")
def translate_text(body: TranslateIn, _: Principal = Depends(require_staff)) -> dict:
    """Preview a reply in the agency's language. No database transaction is open here."""
    if body.target not in LANGUAGES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown language")
    try:
        out = translation.translate([body.text], body.target, "en", purpose="translate_draft")
    except translation.TranslationOff as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Machine translation is off: it needs an AI provider and the Machine translation switch on.",
        ) from exc
    if not out:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The translation failed; try again or write the reply yourself.")
    return {"translation": out[0], "target": body.target}
