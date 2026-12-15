from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Ticket, TimelineEvent
from app.db.session import utcnow
from app.platform import webhooks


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
    if public:  # the agency can see it, so its systems may hear about it
        webhooks.enqueue(db, ticket, kind, summary, actor_label, event.at)
    return event
