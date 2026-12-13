"""Background reading of portal tickets.

A portal ticket is created, linked by booking, given its travel clock and routed at once
(``pipeline.start_unread``), with ``reading_since`` set. The reading (LLM or classifier)
then runs after the response is sent, with no transaction open, and is applied in a short
second transaction that locks the ticket and checks it is still unread, so a ticket is
never read into twice. The commit sends the usual live update, so open pages refresh.
A ticket still unread after READING_STALE (crash, restart) is finished by the monitor.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import select

from app.ai import translate
from app.ai.triage import read as read_complaint
from app.db.models import Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.tickets import pipeline

READING_STALE = timedelta(minutes=2)
log = logging.getLogger(__name__)


def read_ticket(ticket_id: int) -> bool:
    """Read one unread ticket and apply the reading. Returns False if there was nothing to do."""
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, ticket_id)
        if t is None or t.reading_since is None:
            return False
        title, description, language = t.title, t.description, t.language
        db.rollback()  # end the transaction before the slow call
    if language and language != "en":  # the classifier reads English: translate first when we can
        english = translate.translate_ticket(ticket_id)
        if english and english.get("status") == "done":
            title, description = english["title"], english["description"]
    triage = read_complaint(title, description)

    with session_for(SYSTEM) as db:
        t = db.scalar(select(Ticket).where(Ticket.id == ticket_id).with_for_update())
        if t is None or t.reading_since is None:  # the monitor or another worker finished it meanwhile
            return False
        pipeline.apply_reading(db, t, triage)
        db.commit()
    return True


def read_in_background(ticket_id: int) -> None:
    """Entry point for FastAPI BackgroundTasks: never raises (the monitor retries later)."""
    try:
        read_ticket(ticket_id)
    except Exception:
        log.exception("could not read ticket %s; the monitor will retry", ticket_id)


def recover_stale(now: datetime | None = None) -> int:
    cutoff = (now or utcnow()) - READING_STALE
    with session_for(SYSTEM) as db:
        ids = db.scalars(
            select(Ticket.id).where(Ticket.reading_since.is_not(None), Ticket.reading_since < cutoff).order_by(Ticket.id)
        ).all()
    done = 0
    for ticket_id in ids:
        try:
            done += read_ticket(ticket_id)
        except Exception:  # one bad ticket must not block the others
            log.exception("could not finish reading ticket %s", ticket_id)
    return done
