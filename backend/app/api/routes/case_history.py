"""Case history over linked tickets (AI assist over linked history). Staff only."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.ai import case_history as svc
from app.ai import llm
from app.auth import Principal, get_db, require_staff
from app.db.models import Ticket
from app.db.session import utcnow
from app.platform import automations

router = APIRouter(prefix="/api/tickets", tags=["case-history"])


def _ai_on(db: Session) -> bool:
    return llm.available() and automations.is_enabled(db, svc.AUTOMATION_KEY)


def _ticket(db: Session, ticket_id: int) -> Ticket:
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return t


@router.get("/{ticket_id}/history")
def get_history(ticket_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = utcnow()
    facts = svc.gather(db, _ticket(db, ticket_id), now)
    return {**svc.brief(facts, now), "ai_available": _ai_on(db)}


@router.post("/{ticket_id}/history/summary")
def summarise(ticket_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = utcnow()
    facts = svc.gather(db, _ticket(db, ticket_id), now)
    b = svc.brief(facts, now)
    on = _ai_on(db)
    db.rollback()  # no transaction open during the provider call
    if not on:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The AI summary is off: it needs an AI provider and the AI case history switch on. The brief is complete without it.",
        )
    text, outcome = svc.ai_summary(b, facts)
    if text is None:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"No AI summary this time ({outcome}); the brief is complete without it.")
    return {"summary": text}
