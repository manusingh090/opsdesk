"""Supplier escalation ladder (Problem 3): when a supplier or hotel goes quiet, move up their contacts.

Each supplier and hotel has a ladder in the contact directory: level 1 is the first desk
(reservations, front office), level 2 the duty desk, level 3 the account or general
manager. On an open side conversation, after our last message to an organisation, OpsDesk
waits for any reply from it:

- P1 1 hour, P2 2 hours, P3 4 hours, P4 8 hours;
- never more than 1 hour when check-in is less than 12 hours away.

With no reply by then, it adds that organisation's next contact to the thread, writes to
everyone on it with the request repeated, logs it on the timeline and alerts the owner. The
next step waits again from that message. At the top of the ladder it alerts the owner once:
a person has to call.

Adding a recipient is an explicit, logged change to the thread (recipients are never
changed by transfers). Kill switch: "Supplier escalation ladder".
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import ACTIVE_STATUSES, Contact, SideThread, SideThreadMessage, SideThreadParticipant, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import alerts, automations
from app.tickets.side_threads import _send
from app.tickets.timeline import add_event

AUTOMATION_KEY = "supplier_ladder"
LABEL = "OpsDesk (supplier ladder)"
WAIT = {"P1": timedelta(hours=1), "P2": timedelta(hours=2), "P3": timedelta(hours=4), "P4": timedelta(hours=8)}
NEAR_CHECK_IN = timedelta(hours=12)
NEAR_WAIT = timedelta(hours=1)
TOP = 3


def wait_for(priority: str | None, check_in: datetime | None, now: datetime) -> timedelta:
    w = WAIT.get(priority or "", WAIT["P3"])
    if check_in is not None and timedelta(0) < check_in - now < NEAR_CHECK_IN:
        w = min(w, NEAR_WAIT)
    return w


def _ago(td: timedelta) -> str:
    m = int(td.total_seconds() // 60)
    return f"{m} minutes" if m < 120 else f"{m // 60} hours"


@dataclass
class Org:
    key: str  # supplier or hotel name
    kind: str
    level: int  # highest level already on the thread
    emails: set[str]


def _orgs(db: Session, th: SideThread) -> list[Org]:
    """The suppliers and hotels on the thread, by organisation, with the highest ladder level present."""
    emails = {p.email.lower() for p in th.participants if p.kind in ("supplier", "hotel")}
    if not emails:
        return []
    out: dict[str, Org] = {}
    for c in db.scalars(select(Contact).where(Contact.email.in_(emails))):
        key = c.supplier_name if c.kind == "supplier" else c.hotel_name
        if not key:
            continue
        o = out.setdefault(key, Org(key, c.kind, 0, set()))
        o.level = max(o.level, c.level)
        o.emails.add(c.email.lower())
    return list(out.values())


def due(th: SideThread, org: Org, wait: timedelta, now: datetime) -> tuple[datetime, bool] | None:
    """(our last message, whether it is time to climb) for an organisation that has not answered it; None if it has."""
    outbound = [m.at for m in th.messages if m.direction == "outbound"]
    if not outbound:
        return None
    last_out = max(outbound)
    answered = any(m.direction == "inbound" and m.at > last_out and (m.from_email or "").lower() in org.emails for m in th.messages)
    if answered:
        return None
    return last_out, now - last_out >= wait


def _first_request(th: SideThread) -> str:
    first = next((m for m in th.messages if m.direction == "outbound" and m.author_label != LABEL), None)
    return (first.body if first else th.subject)[:600]


def climb(db: Session, t: Ticket, th: SideThread, org: Org, last_out: datetime, now: datetime) -> str | None:
    """Add the next contact and write to everyone, or alert once at the top. Returns what happened."""
    on_thread = {p.email.lower() for p in th.participants}
    nxt = next((
        c for c in db.scalars(
            select(Contact).where(
                Contact.kind == org.kind,
                (Contact.supplier_name if org.kind == "supplier" else Contact.hotel_name) == org.key,
                Contact.level > org.level,
            ).order_by(Contact.level, Contact.id)
        ) if c.email.lower() not in on_thread
    ), None)
    silent = _ago(now - last_out)
    if nxt is None or org.level >= TOP:
        alerts.alert(
            db, user_id=t.assignee_id, ticket=t, kind="supplier_silent",
            text_=f"No one at {org.key} has answered in {silent}, even at the top of their ladder. Call them.",
            actor_label="Supplier ladder", dedupe_key=f"ladder-top:{th.id}:{org.key}:{last_out.isoformat()}",
        )
        return f"{org.key}: top of the ladder, owner alerted"
    th.participants.append(SideThreadParticipant(
        agency_id=th.agency_id, thread_id=th.id, kind=org.kind, name=nxt.name, email=nxt.email,
    ))
    db.flush()
    body = (
        f"Hello {nxt.name.split(', ')[-1]},\n\n"
        f"We wrote to {org.key} about this {silent} ago and have had no answer. "
        f"The guest's booking depends on it, so we are bringing you in.\n\n"
        f"Our request:\n{_first_request(th)}\n\n"
        f"Please reply on this thread. Thank you.\n\n{LABEL} for TBO Ops Desk"
    )
    msg: SideThreadMessage = _send(db, th, body=body, author=None, author_label=LABEL, at=now)
    msg.via = "ladder"
    add_event(
        db, t, "side_ladder",
        f"Supplier ladder: no reply from {org.key} in {silent}; added {nxt.name} (level {nxt.level}) to “{th.subject}”",
        actor_label="Supplier ladder", data={"thread_id": th.id, "contact": nxt.email, "level": nxt.level},
    )
    alerts.alert(
        db, user_id=t.assignee_id, ticket=t, kind="supplier_silent",
        text_=f"{org.key} has not answered in {silent}; OpsDesk brought in {nxt.name}.",
        actor_label="Supplier ladder", dedupe_key=f"ladder:{th.id}:{nxt.email}",
    )
    return f"{org.key}: added {nxt.name}"


def next_step(db: Session, t: Ticket, th: SideThread, now: datetime) -> dict | None:
    """For the thread view: who we are waiting on and when the ladder climbs next."""
    if th.status != "open" or t.status not in ACTIVE_STATUSES:
        return None
    wait = wait_for(t.priority, t.check_in, now)
    for org in _orgs(db, th):
        d = due(th, org, wait, now)
        if d is None:
            continue
        last_out, _ = d
        return {"waiting_on": org.key, "since": last_out, "climbs_at": last_out + wait, "level": org.level,
                "top": org.level >= TOP}
    return None


def sweep(now: datetime | None = None) -> list[str]:
    """Climb every ladder that is due. Returns what happened."""
    now = now or utcnow()
    done: list[str] = []
    with session_for(SYSTEM) as db:
        if not automations.is_enabled(db, AUTOMATION_KEY):
            return done
        threads = db.scalars(
            select(SideThread)
            .options(selectinload(SideThread.participants), selectinload(SideThread.messages))
            .join(Ticket, Ticket.id == SideThread.ticket_id)
            .where(SideThread.status == "open", Ticket.status.in_(ACTIVE_STATUSES))
        ).all()
        for th in threads:
            t = db.get_one(Ticket, th.ticket_id)
            wait = wait_for(t.priority, t.check_in, now)
            for org in _orgs(db, th):
                d = due(th, org, wait, now)
                if d is None or not d[1]:
                    continue
                what = climb(db, t, th, org, d[0], now)
                if what:
                    done.append(what)
                break  # one step per thread per sweep: the new message restarts the wait for everyone
            # Commit per thread: an alert locks its owner's user row (foreign key), and routing locks
            # every agent row in id order; holding several owners' rows in one long transaction can deadlock.
            db.commit()
        db.commit()
    return done
