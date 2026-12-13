"""Similar resolved tickets for the ticket page. Staff only (results can span agencies)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.ai import similar
from app.auth import Principal, get_db, require_staff
from app.db.models import Ticket

router = APIRouter(prefix="/api", tags=["similar"])


@router.get("/tickets/{ticket_id}/similar")
def similar_tickets(ticket_id: int, _: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict:
    if db.get(Ticket, ticket_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return similar.find(db, ticket_id)
