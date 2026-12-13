"""AI reply drafts for the agency reply box. Staff only; nothing is sent."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.ai import drafts
from app.auth import Principal, get_db, require_staff
from app.db.models import Ticket

router = APIRouter(prefix="/api", tags=["drafts"])


@router.post("/tickets/{ticket_id}/draft")
def draft_reply(ticket_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict:
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    context = drafts.gather(db, t, p.name)
    db.rollback()  # read only: end the transaction before the AI call, which can take seconds
    return asdict(drafts.write(context))
