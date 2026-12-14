"""Instant answers to "any update?" (Problem 1: fewer repeat explanations).

Most agency follow-ups carry no new information: they ask where things stand. When an
agency message is only that, OpsDesk answers at once with the case's real status, built
from data it already holds and nothing else:

- who owns the case (or that an Escalation Manager has it);
- where the refund is in the booking system, and whether it is late;
- our open promise on the ticket and when it is due, in the agency's time;
- how long cases like this usually take (eta.py).

The owner is still alerted, and the answer is marked as automatic (``Comment.source``), so
it never counts as our update: case history still shows the agency chasing, the handover
still says a reply is owed, and a promise is not kept by it.

A message is a chaser when it is short, asks for an update, and asks for nothing else: a
new request (cancel, change, add), a complaint, or a request for a manager goes to a
person. At most one automatic answer per ticket every 4 hours, none within 15 minutes of
a staff reply, and only while the "Instant answers" automation is on.
"""

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Booking, Comment, Promise, Ticket, User
from app.db.session import SYSTEM, session_for, utcnow
from app.mail import outbox
from app.platform import alerts, automations
from app.tickets import eta, tracker
from app.tickets.calendar import REGION_TZ
from app.tickets.money import fmt
from app.tickets.timeline import add_event

log = logging.getLogger(__name__)

AUTOMATION_KEY = "auto_answer_chasers"
SOURCE = "auto_status"
LABEL = "TBO Ops Desk (automatic update)"
MAX_CHARS = 300
COOLDOWN = timedelta(hours=4)
STAFF_QUIET = timedelta(minutes=15)
ACTIVE = ("new", "open", "pending", "escalated")
TZ_LABEL = {"Asia/Dubai": "Dubai", "Asia/Kolkata": "India", "Europe/London": "London", "Asia/Singapore": "Singapore",
            "America/New_York": "New York"}

CHASE = re.compile(
    r"\b(any (update|news|progress|response|feedback)s?|(an |for an? )?update (please|pls|plz|asap)|"
    r"please (update|advise|revert|respond|reply)|kindly (update|advise|revert|respond|reply)|"
    r"what('?s| is) the (status|update|progress)|status\s*\?|still (waiting|pending|no|not)|"
    r"follow(ing)?[- ]?up|chasing|reminder|when (will|can) (we|i)|how long|no (response|reply|update)|"
    r"koi update|kya update|kab tak)",
    re.I,
)
NEW_ASK = re.compile(
    r"\b(cancel|amend|change|modify|upgrade|downgrade|add|instead|also need|another|additional|attached|"
    r"new booking|name to|compensat|complain|unacceptable|escalate|manager|supervisor|refund to|invoice)",
    re.I,
)


def is_chaser(text: str) -> bool:
    """Short, asks for an update, and asks for nothing else."""
    t = " ".join(text.split())
    return 0 < len(t) <= MAX_CHARS and bool(CHASE.search(t)) and not NEW_ASK.search(t)


@dataclass
class Status:
    """Everything the answer may say. Pure data, so the wording can be tested without a database."""

    ticket_id: int
    greeting: str | None
    status: str
    owner: str | None
    owner_role: str | None
    refund: dict[str, Any] | None
    refund_currency: str | None
    promise: dict[str, Any] | None  # phrase, made_by, due_at
    eta: dict[str, Any] | None
    tz: str


def _when(ts: datetime, tz: str) -> str:
    local = ts.astimezone(ZoneInfo(tz))
    return f"{local:%d %b}".lstrip("0") + f", {local:%H:%M} {TZ_LABEL.get(tz, tz)} time"


def _first(name: str | None) -> str | None:
    if not name:
        return None
    return name.split(" (")[0].split()[0]


def compose(s: Status, now: datetime) -> str:
    lines = [f"Hello {s.greeting}," if s.greeting else "Hello,", "", f"Here is where case #{s.ticket_id} stands right now:"]
    owner_first = _first(s.owner)
    if s.status == "escalated" and s.owner:
        lines.append(f"- It is with {s.owner}, an Escalation Manager, who owns it now.")
    elif s.owner:
        lines.append(f"- {s.owner} is handling it.")
    else:
        lines.append("- It is in our queue and will be assigned shortly.")
    r = s.refund
    if r:
        amount = f" of {fmt(r['amount'], s.refund_currency)}" if r.get("amount") else ""
        if r["status"] == "credited":
            lines.append(f"- The refund{amount} has been credited to your wallet.")
        else:
            line = f"- The refund{amount} is at “{r['label'].lower()}”"
            if r.get("eta"):
                line += f"; it was expected by {_when(r['eta'], s.tz)}, so it is {r['late_by']} late" if r.get("late") else f", expected by {_when(r['eta'], s.tz)}"
            lines.append(line + ".")
    p = s.promise
    if p:
        if p["due_at"] > now:
            lines.append(f"- We said “{p['phrase']}”; that is due by {_when(p['due_at'], s.tz)}.")
        else:
            lines.append(f"- We said “{p['phrase']}”, due by {_when(p['due_at'], s.tz)}; that time has passed.")
    e = s.eta
    behind = bool(r and r.get("late")) or bool(p and p["due_at"] <= now)
    if e and e["state"] != "waiting_on_you" and not behind:  # a usual time beside a late refund reads as an excuse
        lines.append(f"- {e['text']}")
    lines += [
        "",
        (f"{owner_first} has been told you asked and will update you here." if owner_first else "The desk has been told you asked.")
        + " You don't need to send another message.",
        "",
        LABEL,
    ]
    return "\n".join(lines)


def gather(db: Session, t: Ticket, now: datetime) -> Status:
    owner = db.get(User, t.assignee_id) if t.assignee_id else None
    requester = db.get(User, t.requester_id) if t.requester_id else None
    booking = db.get(Booking, t.tboh) if t.tboh else None
    promise = db.scalars(
        select(Promise).where(Promise.ticket_id == t.id, Promise.status == "open").order_by(Promise.due_at)
    ).first()
    return Status(
        ticket_id=t.id,
        greeting=_first(requester.name) if requester else None,
        status=t.status,
        owner=owner.name if owner else None,
        owner_role=owner.role if owner else None,
        refund=tracker.refund_view(booking, now) if booking else None,
        refund_currency=booking.currency if booking else None,
        promise={"phrase": promise.phrase, "made_by": promise.made_by_label, "due_at": promise.due_at} if promise else None,
        eta=eta.for_ticket(t, now),
        tz=REGION_TZ.get(t.region or "", "UTC"),
    )


def _recently_answered(db: Session, t: Ticket, now: datetime) -> bool:
    auto = db.scalar(
        select(Comment.id).where(Comment.ticket_id == t.id, Comment.source == SOURCE, Comment.created_at > now - COOLDOWN).limit(1)
    )
    if auto is not None:
        return True
    staff = db.scalar(
        select(Comment.id).join(User, User.id == Comment.author_id).where(
            Comment.ticket_id == t.id, Comment.visibility == "external", User.role != "requester",
            Comment.created_at > now - STAFF_QUIET,
        ).limit(1)
    )
    return staff is not None


def handle(db: Session, t: Ticket, message: Comment, now: datetime) -> Comment | None:
    """Answer the agency's message at once if it only asks for an update. Returns the answer, or None."""
    if message.visibility != "external" or t.status not in ACTIVE or not is_chaser(message.body):
        return None
    if not automations.is_enabled(db, AUTOMATION_KEY) or _recently_answered(db, t, now):
        return None
    answer = Comment(
        agency_id=t.agency_id, ticket_id=t.id, author_id=None, author_label=LABEL, visibility="external",
        body=compose(gather(db, t, now), now), source=SOURCE, created_at=max(now, message.created_at) + timedelta(seconds=1),
    )
    db.add(answer)
    db.flush()
    add_event(db, t, "auto_reply", "OpsDesk answered the agency's request for an update automatically",
              actor_label="OpsDesk", public=True)
    outbox.queue_reply(db, t, answer)  # emailed if the agency wrote in by email
    return answer


def alert_owner(db: Session, t: Ticket, who: str, body: str, answered: Comment | None, actor_id: int | None = None) -> None:
    """One alert for the owner: the request for an update, and whether OpsDesk already answered it."""
    text_ = (
        f"{who} asked for an update; OpsDesk answered automatically. Send them a real update: {alerts.snippet(body)}"
        if answered else f"{who} asked for an update: {alerts.snippet(body)}"
    )
    alerts.alert(db, user_id=t.assignee_id, ticket=t, kind="agency_reply", text_=text_, actor_id=actor_id, actor_label=who)


def after_agency_message(ticket_id: int, comment_id: int, who: str, actor_id: int | None) -> bool:
    """Run after a portal message is saved: answer it if it is a chaser, and alert the owner.

    Uses a system session: the agency's own session cannot read the kill switch or promises,
    or queue email. Never raises; the agency's message is already saved. True if answered.
    """
    try:
        with session_for(SYSTEM) as db:
            t, c = db.get(Ticket, ticket_id), db.get(Comment, comment_id)
            if t is None or c is None:
                return False
            answer = handle(db, t, c, utcnow())
            alert_owner(db, t, who, c.body, answer, actor_id)
            db.commit()
            return answer is not None
    except Exception:  # noqa: BLE001
        log.exception("could not answer the request for an update on #%s", ticket_id)
        return False
