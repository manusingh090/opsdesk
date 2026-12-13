"""Satisfaction and effort (USP #11): did we solve it, and how hard was it to get there?

When a ticket is resolved the agency is asked three things, in one click each:

- satisfaction (CSAT), 1 to 5;
- effort (CES): how easy was it to get this sorted, 1 (very hard) to 5 (very easy);
- is it actually solved? "No" reopens the ticket at once, so a ticket closed too early
  (Journey A's refund) comes straight back instead of as a new contact.

Portal users see the question on the resolved ticket. Agencies that wrote in by email
get a signed link (no sign-in) in the resolution follow-up, sent through the normal
outbox by a worker. A score of 2 or less alerts the ticket's owner. The Satisfaction
page shows CSAT (share of 4 and 5), average effort, response rate and "not solved"
rate, by agent and by theme, with the low scores and their comments.
"""

import base64
import hashlib
import hmac
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Comment, Survey, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.mail import outbox
from app.platform import alerts
from app.tickets.timeline import add_event

DONE = ("resolved", "closed")
LOW = 2
LINK_TTL = timedelta(days=14)
ASK_WINDOW = timedelta(days=2)  # the worker asks about tickets resolved in the last two days
DESK = "TBO Ops Desk"


class SurveyError(ValueError):
    pass


# ---------------- links ----------------


def _sig(payload: str) -> str:
    mac = hmac.new(get_settings().jwt_secret.encode(), f"survey:{payload}".encode(), hashlib.sha256).digest()[:18]
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make_link(ticket_id: int, now: datetime | None = None) -> str:
    exp = int(((now or utcnow()) + LINK_TTL).timestamp())
    payload = f"{ticket_id}.{exp}"
    return f"{payload}.{_sig(payload)}"


def read_link(token: str, now: datetime | None = None) -> int | None:
    parts = token.split(".")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    if not hmac.compare_digest(parts[2], _sig(f"{parts[0]}.{parts[1]}")):
        return None
    if int(parts[1]) < (now or utcnow()).timestamp():
        return None
    return int(parts[0])


# ---------------- state ----------------


def state(t: Ticket, s: Survey | None) -> dict[str, Any] | None:
    """What the ticket page shows: None while the ticket is open and nothing was answered."""
    if s is not None and s.answered_at is not None:
        return {"state": "answered", "csat": s.csat, "effort": s.effort, "solved": s.solved, "comment": s.comment,
                "answered_at": s.answered_at}
    if t.status in DONE:
        return {"state": "due"}
    return None


def validate(csat: int, effort: int) -> None:
    if not (1 <= csat <= 5 and 1 <= effort <= 5):
        raise SurveyError("Scores go from 1 to 5")


def answer(db: Session, t: Ticket, *, csat: int, effort: int, solved: bool, comment: str | None, via: str, actor_label: str) -> Survey:
    """Record the agency's answer. "Not solved" reopens the ticket; a low score alerts its owner."""
    validate(csat, effort)
    if t.status not in DONE:
        raise SurveyError("You can rate a ticket once it is resolved")
    s = db.scalar(select(Survey).where(Survey.ticket_id == t.id))
    if s is None:
        s = Survey(ticket_id=t.id, agency_id=t.agency_id, created_at=utcnow())
        db.add(s)
    elif s.answered_at is not None and t.resolved_at is not None and s.answered_at > t.resolved_at:
        raise SurveyError("Thanks, this ticket is already rated")
    now = utcnow()
    s.csat, s.effort, s.solved, s.comment, s.via, s.answered_at = csat, effort, solved, (comment or "").strip() or None, via, now
    s.assignee_id = t.assignee_id
    note = f"Agency rated {csat}/5, effort {effort}/5" + ("" if solved else ", and says it is not solved")
    add_event(db, t, "survey", note, actor_label=actor_label, public=True, data={"csat": csat, "effort": effort, "solved": solved})
    if not solved:
        old = t.status
        t.status, t.resolved_at = "open", None
        add_event(db, t, "status", f"Status {old} → open: the agency says it is not solved", actor_label=actor_label, public=True)
    if csat <= LOW or not solved:
        alerts.alert(
            db, user_id=t.assignee_id, ticket=t, kind="low_csat",
            text_=f"{'Not solved' if not solved else f'Rated {csat}/5'}" + (f": {alerts.snippet(s.comment)}" if s.comment else ""),
            actor_label=actor_label, dedupe_key=f"low_csat:{t.id}:{now.isoformat()}",
        )
    return s


# ---------------- asking by email ----------------


def ask_body(ticket_id: int) -> str:
    base = get_settings().public_base_url.rstrip("/")
    return (
        "This request is now resolved. Two quick questions, one click each, no sign-in: "
        f"how did we do, and is it really solved?\n{base}/r/{make_link(ticket_id)}"
    )


def sweep(now: datetime | None = None) -> int:
    """Ask agencies that wrote in by email about tickets resolved recently (once per ticket)."""
    now = now or utcnow()
    asked = 0
    with session_for(SYSTEM) as db:
        rows = db.scalars(
            select(Ticket).where(Ticket.status.in_(DONE), Ticket.resolved_at >= now - ASK_WINDOW, Ticket.channel == "email",
                                 ~select(Survey.id).where(Survey.ticket_id == Ticket.id).exists())
            .limit(50)
        ).all()
        for t in rows:
            db.add(Survey(ticket_id=t.id, agency_id=t.agency_id, assignee_id=t.assignee_id, created_at=now, asked_at=now))
            c = Comment(agency_id=t.agency_id, ticket_id=t.id, author_id=None, author_label=DESK, visibility="external",
                        body=ask_body(t.id), created_at=now)
            db.add(c)
            db.flush()
            outbox.queue_reply(db, t, c)
            asked += 1
        db.commit()
    return asked
