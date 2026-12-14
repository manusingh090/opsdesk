"""Turn ORM rows into API responses, hiding internal fields from agencies."""

import logging
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.db.models import Incident, Promise, Survey
from app.tickets import eta, playbooks, promises, surveys
from app.tickets.money import at_stake_dict
from app.reports import agency_health
from app.ai.intent_data import INTENTS
from app.api.schemas import (
    CommentOut,
    EmailDeliveryOut,
    EventOut,
    LinkedTicket,
    SlaOut,
    ParticipantOut,
    SuggestedLink,
    ThreadMessageOut,
    ThreadOut,
    TicketDetail,
    TicketSummary,
)
from app.auth import Principal
from app.db.models import ACTIVE_STATUSES, Comment, OutboundEmail, Ticket, TicketLink, TimelineEvent
from app.tickets import linkage, side_threads, sla, supplier_ladder

# Status changes available from the status buttons. Escalation has its own action.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "new": ("open", "pending", "resolved"),
    "open": ("pending", "resolved"),
    "pending": ("open", "resolved"),
    "escalated": ("resolved",),
    "resolved": ("closed", "open"),
    "closed": (),
}


log = logging.getLogger(__name__)

def allowed_transitions(p: Principal, t: Ticket) -> list[str]:
    if not p.is_staff:
        return []
    if t.status == "escalated" and p.role not in ("em", "lead"):
        return []
    return list(TRANSITIONS[t.status])


def sla_out(t: Ticket, now: datetime) -> SlaOut:
    if t.sla_due_at is None:
        return SlaOut(due_at=None, basis=None, state="none", remaining_seconds=None, elapsed_fraction=None)
    if t.sla_paused and t.sla_paused_at is not None:  # waiting on the agency: frozen where it stopped
        return SlaOut(
            due_at=t.sla_due_at, basis=t.sla_basis, state="paused",
            remaining_seconds=int((t.sla_due_at - t.sla_paused_at).total_seconds()), elapsed_fraction=None,
            paused_since=t.sla_paused_at,
        )
    st = sla.status_at(t.created_at, t.sla_due_at, now, t.status, t.resolved_at)
    return SlaOut(
        due_at=t.sla_due_at,
        basis=t.sla_basis,
        state=st.state,
        remaining_seconds=st.remaining_seconds,
        elapsed_fraction=st.elapsed_fraction,
    )


def summary(t: Ticket, now: datetime, staff: bool = False, my_reminder_at: datetime | None = None) -> TicketSummary:
    return TicketSummary(
        id=t.id,
        title=t.title,
        agency_id=t.agency_id,
        agency_name=t.agency.name,
        agency_tier=t.agency.tier,
        tboh=t.tboh,
        region=t.region,
        priority=t.priority,
        intent=t.intent,
        intent_label=INTENTS.get(t.intent) if t.intent else None,
        status=t.status,
        assignee_id=t.assignee_id,
        assignee_name=t.assignee.name if t.assignee else None,
        check_in=t.check_in,
        channel=t.channel,
        created_at=t.created_at,
        updated_at=t.updated_at,
        sla=sla_out(t, now),
        money=at_stake_dict(t, now),
        ai_summary=(t.triage or {}).get("summary") if staff else None,
        my_reminder_at=my_reminder_at if staff else None,
        eta=eta.for_ticket(t, now),
        pending_on=t.pending_on if t.status == "pending" else None,
    )


def _health(agency_id: int, now: datetime) -> dict | None:
    """The agency's health for the ticket header: only when it is not healthy. Never fails the request."""
    try:
        h = agency_health.for_agency(agency_id, now)
    except SQLAlchemyError:
        log.warning("agency health unavailable", exc_info=True)
        return None
    if not h or h["level"] == "healthy":
        return None
    return {"score": h["score"], "level": h["level"], "reasons": [r["why"] for r in h["reasons"][:3]],
            "trend": (h["trend"] or {}).get("direction")}


def _linked(t: Ticket) -> LinkedTicket:
    return LinkedTicket(
        id=t.id,
        title=t.title,
        status=t.status,
        intent=t.intent,
        intent_label=INTENTS.get(t.intent) if t.intent else None,
        tboh=t.tboh,
        created_at=t.created_at,
        assignee_name=t.assignee.name if t.assignee else None,
    )


def thread_out(th) -> ThreadOut:  # noqa: ANN001
    return ThreadOut(
        id=th.id,
        subject=th.subject,
        status=th.status,
        created_at=th.created_at,
        updated_at=th.updated_at,
        participants=[
            ParticipantOut(id=p.id, name=p.name, email=p.email, kind=p.kind, portal_link_at=p.portal_link_at, portal_seen_at=p.portal_seen_at)
            for p in th.participants
        ],
        messages=[
            ThreadMessageOut(
                id=m.id, at=m.at, direction=m.direction, author_label=m.author_label,
                from_email=m.from_email, recipients=list(m.recipients or []), body=m.body, via=m.via,
            )
            for m in th.messages
        ],
    )


def detail(db: Session, p: Principal, t: Ticket, now: datetime) -> TicketDetail:
    case_ids = linkage.case_ticket_ids(db, t.id) - {t.id}
    related_ids = linkage.related_ticket_ids(db, t.id) - case_ids - {t.id}

    def load(ids: set[int]) -> list[Ticket]:
        if not ids:
            return []
        return db.scalars(
            select(Ticket).options(selectinload(Ticket.assignee)).where(Ticket.id.in_(ids)).order_by(Ticket.created_at)
        ).all()

    case, related = load(case_ids), load(related_ids)

    suggestions: list[SuggestedLink] = []
    if p.is_staff:
        links = db.scalars(
            select(TicketLink).where(
                TicketLink.status == "suggested", or_(TicketLink.a_id == t.id, TicketLink.b_id == t.id)
            )
        ).all()
        other_ids = {lk.b_id if lk.a_id == t.id else lk.a_id for lk in links}
        others = {
            o.id: o
            for o in db.scalars(
                select(Ticket).options(selectinload(Ticket.assignee)).where(Ticket.id.in_(other_ids))
            )
        }
        # Same-booking suggestions (auto-linking paused) always show. Same-intent ones pile up as
        # later tickets suggest themselves back to this one, so show only open ones, newest first.
        same_intent = 0
        for lk in sorted(links, key=lambda lk: lk.id, reverse=True):
            other = others.get(lk.b_id if lk.a_id == t.id else lk.a_id)
            if other is None:
                continue
            if lk.kind == "intent":
                if other.status not in ACTIVE_STATUSES or same_intent >= linkage.MAX_SUGGESTIONS:
                    continue
                same_intent += 1
            suggestions.append(SuggestedLink(link_id=lk.id, ticket=_linked(other), reason=lk.reason))

    # RLS already hides internal notes and non-public events from agencies.
    events = db.scalars(
        select(TimelineEvent).where(TimelineEvent.ticket_id == t.id).order_by(TimelineEvent.at, TimelineEvent.id)
    ).all()
    comments = db.scalars(select(Comment).where(Comment.ticket_id == t.id).order_by(Comment.created_at, Comment.id)).all()

    base = summary(t, now, p.is_staff).model_dump()
    out = TicketDetail(
        **base,
        description=t.description,
        language=t.language,
        translation=t.translation if p.is_staff else None,
        hotel_name=t.hotel_name,
        supplier_name=t.supplier_name,
        lcd=t.lcd,
        hotel_tz=t.hotel_tz,
        intent_confidence=t.intent_confidence,
        intent_source=t.intent_source,
        themes=list(t.themes or []),
        requester_name=t.requester.name if t.requester else None,
        case=[_linked(c) for c in case],
        related=[_linked(r) for r in related],
        suggested_links=suggestions,
        timeline=[
            EventOut(id=e.id, at=e.at, kind=e.kind, summary=e.summary, actor_label=e.actor_label, public=e.public)
            for e in events
        ],
        comments=[
            CommentOut(
                id=c.id, at=c.created_at, author_label=c.author_label, visibility=c.visibility, body=c.body,
                mentions=list(c.mentions or []) if c.visibility == "internal" else [],
                language=c.language,
                translation=c.translation if p.is_staff else None,
                translation_language=c.translation_language if p.is_staff else None,
                translation_status=c.translation_status if p.is_staff else None,
                source=c.source,
            )
            for c in comments
        ],
        allowed_transitions=allowed_transitions(p, t),
        can_escalate=p.is_staff and t.status in ("new", "open", "pending"),
        can_deescalate=p.role in ("em", "lead") and t.status == "escalated",
        # Set when this ticket was closed as a duplicate (tickets/merge.py); the event is public.
        merged_into=next(
            (e.data.get("into") for e in reversed(events) if e.kind == "merged" and t.status == "closed" and e.data.get("into")), None
        ),
    )
    if p.is_staff:
        _add_deliveries(db, out.comments)
        out.side_threads = [
            thread_out(th).model_copy(update={"ladder": supplier_ladder.next_step(db, t, th, now)})
            for th in side_threads.threads_for(db, t.id)
        ]
        out.routing_score = t.routing_score
        out.routing_reason = t.routing_reason
        out.escalated_at = t.escalated_at
        out.escalation_reason = t.escalation_reason
        out.triage = t.triage
        out.reading = t.reading_since is not None
    out.survey = surveys.state(t, db.scalar(select(Survey).where(Survey.ticket_id == t.id)))
    if p.is_staff:
        out.playbook = playbooks.state(db, t)
        out.promises = [promises.out(x, now) for x in db.scalars(select(Promise).where(Promise.ticket_id == t.id).order_by(Promise.due_at))]
        out.agency_health = _health(t.agency_id, now)
    if t.incident_id is not None:
        inc = db.get(Incident, t.incident_id)  # RLS lets an agency read it only through its own ticket
        if inc is not None:
            out.incident = {"id": inc.id, "title": inc.title, "status": inc.status, "owner": inc.owner.name if p.is_staff and inc.owner else None}
    return out


def _add_deliveries(db: Session, comments: list[CommentOut]) -> None:
    ids = [c.id for c in comments if c.visibility == "external"]
    if not ids:
        return
    rows = db.scalars(select(OutboundEmail).where(OutboundEmail.comment_id.in_(ids))).all()
    by_comment = {r.comment_id: r for r in rows}
    for c in comments:
        r = by_comment.get(c.id)
        if r is not None:
            c.email = EmailDeliveryOut(
                status=r.status, to_email=r.to_email, sent_to=r.sent_to, attempts=r.attempts,
                last_error=r.last_error, sent_at=r.sent_at,
            )
