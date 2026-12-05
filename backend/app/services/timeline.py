from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import Ticket, TimelineEvent


def add_event(
    db: Session,
    ticket: Ticket,
    kind: str,
    summary: str,
    *,
    actor_label: str = "OpsDesk",
    actor_id: int | None = None,
    data: dict[str, Any] | None = None,
    public: bool = False,
    at: datetime | None = None,
) -> TimelineEvent:
    event = TimelineEvent(
        agency_id=ticket.agency_id,
        ticket_id=ticket.id,
        kind=kind,
        summary=summary,
        actor_label=actor_label,
        actor_id=actor_id,
        data=data or {},
        public=public,
        at=at or utcnow(),
    )
    db.add(event)
    return event
