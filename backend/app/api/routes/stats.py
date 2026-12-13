"""Queue counts for the sidebar. Agencies see only their own totals."""

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, get_principal
from app.db.models import ACTIVE_STATUSES, WORKABLE_STATUSES, InboundEmail, Ticket
from app.db.session import utcnow
from app.tickets.sla import AT_RISK_ELAPSED, AT_RISK_REMAINING

router = APIRouter(prefix="/api", tags=["stats"])


@router.get("/stats")
def stats(p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict:
    now = utcnow()

    def count(*conds) -> int:  # noqa: ANN002
        return db.scalar(select(func.count(Ticket.id)).where(*conds)) or 0

    if not p.is_staff:
        return {"all": count(), "open": count(Ticket.status.in_(ACTIVE_STATUSES))}
    return {
        "triage": count(Ticket.assignee_id.is_(None), Ticket.status.in_(WORKABLE_STATUSES)),
        "mine": count(Ticket.assignee_id == p.user_id, Ticket.status.in_(ACTIVE_STATUSES)),
        "open": count(Ticket.status.in_(ACTIVE_STATUSES)),
        "at_risk": count(
            Ticket.status.in_(WORKABLE_STATUSES),
            Ticket.sla_paused.is_(False),
            or_(
                Ticket.sla_due_at < now + AT_RISK_REMAINING,
                (now - Ticket.created_at) >= (Ticket.sla_due_at - Ticket.created_at) * AT_RISK_ELAPSED,
            ),
        ),
        "escalations": count(Ticket.status == "escalated"),
        "inbox": db.scalar(
            select(func.count(InboundEmail.id)).where(InboundEmail.status.in_(("unmatched", "held")))
        ) or 0,
        "all": count(),
    }
