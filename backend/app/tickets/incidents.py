"""Disruption mode (USP #2): one incident for many agencies hit by the same problem.

When a hotel overbooks, a supplier's system goes down or a city has a strike, tickets
arrive from several agencies about the same place within hours. Handled one by one,
every agent chases the same hotel and every agency waits for its own answer.

- Detect: open tickets from the last 48 hours with a supplier-side problem (hotel can't
  find booking, not confirmed, rate or inventory mismatch) are grouped by hotel (3+
  tickets from 2+ agencies) and by supplier (4+ tickets from 2+ agencies). Each group
  is a *suggestion*; nothing is declared automatically.
- Declare (lead or Escalation Manager): an Escalation Manager owns the incident; every
  matching ticket joins it, each agency is told TBO is handling a wider disruption, and
  later tickets about the same hotel or supplier join on arrival.
- Update: one message goes to every affected agency at once (and is emailed to those
  who wrote in by email, through the normal outbox).
- Resolve: a closing message to everyone, optionally resolving every member ticket.

Agents keep their tickets; the incident adds one owner and one voice on top.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_STATUSES, WORKABLE_STATUSES, Comment, Incident, IncidentUpdate, Ticket
from app.db.session import utcnow
from app.mail import outbox
from app.tickets.escalation import pick_escalation_manager
from app.tickets.timeline import add_event

PROBLEM_INTENTS = ("supplier_no_show", "booking_confirmation", "inventory_sync")
WINDOW = timedelta(hours=48)
MIN_TICKETS = {"hotel": 3, "supplier": 4}
MIN_AGENCIES = 2
KIND_COLUMN = {"hotel": Ticket.hotel_name, "supplier": Ticket.supplier_name}
KIND_LABEL = {"hotel": "hotel", "supplier": "supplier"}


class IncidentError(ValueError):
    pass


@dataclass(frozen=True)
class Suggestion:
    kind: str
    key: str
    ticket_ids: list[int]
    agencies: int
    first_at: datetime
    last_at: datetime

    @property
    def title(self) -> str:
        what = "Problems at" if self.kind == "hotel" else "Problems with supplier"
        return f"{what} {self.key}: {len(self.ticket_ids)} tickets from {self.agencies} agencies"


def _candidates(db: Session, kind: str, now: datetime) -> Any:  # noqa: ANN401
    col = KIND_COLUMN[kind]
    return select(Ticket).where(
        col.is_not(None),
        Ticket.incident_id.is_(None),
        Ticket.status.in_(ACTIVE_STATUSES),
        Ticket.created_at >= now - WINDOW,
        Ticket.intent.in_(PROBLEM_INTENTS),
    )


def suggestions_from(kind: str, rows: list[tuple[str, int, int, datetime]]) -> list[Suggestion]:
    """Pure grouping rule over (key, ticket_id, agency_id, created_at) rows."""
    groups: dict[str, list[tuple[int, int, datetime]]] = {}
    for key, tid, aid, at in rows:
        groups.setdefault(key, []).append((tid, aid, at))
    out = []
    for key, items in groups.items():
        agencies = len({a for _t, a, _at in items})
        if len(items) >= MIN_TICKETS[kind] and agencies >= MIN_AGENCIES:
            out.append(
                Suggestion(kind, key, sorted(t for t, _a, _at in items), agencies,
                           min(at for _t, _a, at in items), max(at for _t, _a, at in items))
            )
    return sorted(out, key=lambda s: (-len(s.ticket_ids), s.key))


def detect(db: Session, now: datetime | None = None) -> list[Suggestion]:
    now = now or utcnow()
    open_keys = {(i.kind, i.key) for i in db.scalars(select(Incident).where(Incident.status == "open"))}
    out: list[Suggestion] = []
    for kind in ("hotel", "supplier"):
        col = KIND_COLUMN[kind]
        rows = [(getattr(t, col.key), t.id, t.agency_id, t.created_at) for t in db.scalars(_candidates(db, kind, now))]
        out += [s for s in suggestions_from(kind, rows) if (s.kind, s.key) not in open_keys]
    # A supplier group that only repeats a hotel group adds nothing: keep the hotel one.
    hotel_sets = [set(s.ticket_ids) for s in out if s.kind == "hotel"]
    return [s for s in out if s.kind == "hotel" or not any(set(s.ticket_ids) <= h for h in hotel_sets)]


def _join(db: Session, inc: Incident, t: Ticket, actor_label: str) -> None:
    t.incident_id = inc.id
    add_event(
        db, t, "incident",
        f"Part of incident #{inc.id}: {inc.title}. {inc.owner.name if inc.owner else 'An Escalation Manager'} owns the incident",
        actor_label=actor_label, data={"incident_id": inc.id},
    )
    add_event(
        db, t, "incident_public",
        f"TBO is handling a wider disruption affecting several bookings ({inc.title}). Updates will be posted here.",
        actor_label="TBO Ops Desk", public=True,
    )


def declare(db: Session, *, kind: str, key: str, title: str | None, actor_label: str, actor_id: int | None) -> Incident:
    if kind not in KIND_COLUMN:
        raise IncidentError("Unknown incident kind")
    if db.scalar(select(Incident).where(Incident.status == "open", Incident.kind == kind, Incident.key == key)):
        raise IncidentError(f"An incident for this {KIND_LABEL[kind]} is already open")
    members = list(db.scalars(_candidates(db, kind, utcnow()).where(KIND_COLUMN[kind] == key).order_by(Ticket.created_at)))
    if not members:
        raise IncidentError("No open tickets match this incident")
    region = Counter(t.region for t in members).most_common(1)[0][0]
    owner = pick_escalation_manager(db, region)
    inc = Incident(
        title=title or f"Disruption at {key}" if kind == "hotel" else title or f"Disruption with supplier {key}",
        kind=kind, key=key, status="open", owner_id=owner.id, region=region,
        created_by_label=actor_label, created_at=utcnow(),
    )
    inc.owner = owner
    db.add(inc)
    db.flush()
    for t in members:
        _join(db, inc, t, actor_label)
    return inc


def maybe_join(db: Session, t: Ticket) -> Incident | None:
    """A new ticket about a hotel or supplier with an open incident joins it on arrival."""
    for kind, value in (("hotel", t.hotel_name), ("supplier", t.supplier_name)):
        if not value:
            continue
        inc = db.scalar(select(Incident).where(Incident.status == "open", Incident.kind == kind, Incident.key == value))
        if inc is not None:
            _join(db, inc, t, "Disruption mode")
            return inc
    return None


def members(db: Session, inc: Incident) -> list[Ticket]:
    return list(db.scalars(select(Ticket).where(Ticket.incident_id == inc.id).order_by(Ticket.created_at)))


def post_update(db: Session, inc: Incident, body: str, *, actor_label: str, actor_id: int | None) -> int:
    """One message to every affected agency (open member tickets). Returns how many tickets got it."""
    label = f"TBO Ops Desk (incident #{inc.id})"
    sent = 0
    for t in members(db, inc):
        if t.status not in ACTIVE_STATUSES:
            continue
        c = Comment(agency_id=t.agency_id, ticket_id=t.id, author_id=actor_id, author_label=label,
                    visibility="external", body=body, created_at=utcnow())
        db.add(c)
        db.flush()
        outbox.queue_reply(db, t, c)  # emailed to agencies who wrote in by email
        add_event(db, t, "incident_update", f"Disruption update from {actor_label}", actor_label=actor_label, actor_id=actor_id, public=True)
        sent += 1
    db.add(IncidentUpdate(incident_id=inc.id, body=body, actor_label=actor_label, tickets=sent, at=utcnow()))
    return sent


def resolve(db: Session, inc: Incident, body: str, *, resolve_tickets: bool, actor_label: str, actor_id: int | None) -> int:
    if inc.status != "open":
        raise IncidentError("This incident is already resolved")
    post_update(db, inc, body, actor_label=actor_label, actor_id=actor_id)
    now = utcnow()
    inc.status, inc.resolved_at, inc.resolution = "resolved", now, body
    closed = 0
    if resolve_tickets:
        for t in members(db, inc):
            if t.status in (*WORKABLE_STATUSES, "escalated"):
                old, t.status, t.resolved_at = t.status, "resolved", now
                add_event(db, t, "status", f"Status {old} → resolved with incident #{inc.id}", actor_label=actor_label, actor_id=actor_id, public=True)
                closed += 1
    return closed


def incident_out(db: Session, inc: Incident, with_members: bool = False) -> dict[str, Any]:
    count = db.scalar(select(func.count(Ticket.id)).where(Ticket.incident_id == inc.id)) or 0
    open_count = db.scalar(select(func.count(Ticket.id)).where(Ticket.incident_id == inc.id, Ticket.status.in_(ACTIVE_STATUSES))) or 0
    agencies = db.scalar(select(func.count(func.distinct(Ticket.agency_id))).where(Ticket.incident_id == inc.id)) or 0
    out: dict[str, Any] = {
        "id": inc.id, "title": inc.title, "kind": inc.kind, "key": inc.key, "status": inc.status,
        "owner_id": inc.owner_id, "owner": inc.owner.name if inc.owner else None, "region": inc.region,
        "created_at": inc.created_at, "created_by": inc.created_by_label, "resolved_at": inc.resolved_at,
        "tickets": count, "open_tickets": open_count, "agencies": agencies,
    }
    if with_members:
        out["updates"] = [
            {"at": u.at, "body": u.body, "actor": u.actor_label, "tickets": u.tickets}
            for u in db.scalars(select(IncidentUpdate).where(IncidentUpdate.incident_id == inc.id).order_by(IncidentUpdate.at))
        ]
    return out
