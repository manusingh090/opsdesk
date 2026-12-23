import logging
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.ai import ticket_reading
from app.ai.intent_data import INTENTS, THEMES
from app.api.schemas import (
    AssignIn,
    CommentIn,
    DeescalateIn,
    EscalateIn,
    LinkAction,
    LinkIn,
    MergeIn,
    TicketCreate,
    TicketDetail,
    TicketPage,
    TicketPatch,
)
from app.api.serializers import allowed_transitions, detail, summary
from app.auth import Principal, get_db, get_principal, require_roles, require_staff
from app.db.models import (
    ACTIVE_STATUSES,
    WORKABLE_STATUSES,
    Agency,
    Booking,
    Comment,
    Reminder,
    Ticket,
    TicketLink,
    User,
)
from app.db.session import SYSTEM, session_for, utcnow
from app.mail import outbox
from app.platform import alerts, automations
from app.tickets import chasers, escalation, idempotency, linkage, merge, pipeline, playbooks, promises, routing
from app.tickets.factory import new_ticket
from app.tickets.money import inr_sql
from app.tickets.priority import AGENCY_PRIORITIES
from app.tickets.side_threads import note_transfer
from app.tickets.sla import AT_RISK_ELAPSED, AT_RISK_REMAINING
from app.tickets.timeline import add_event

router = APIRouter(prefix="/api/tickets", tags=["tickets"])
log = logging.getLogger(__name__)

View = Literal["triage", "mine", "open", "at_risk", "escalations", "all"]


def _load(db: Session, ticket_id: int) -> Ticket:
    t = db.scalar(
        select(Ticket)
        .options(selectinload(Ticket.agency), selectinload(Ticket.assignee), selectinload(Ticket.requester))
        .where(Ticket.id == ticket_id)
    )
    if t is None:  # also what another agency's ticket looks like under RLS
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return t


def _mentioned_staff(db: Session, body: CommentIn, visibility: str) -> list[User]:
    """Check the @mentions of a note: internal notes only, real staff only, each named in the text.

    Mentions never go on agency-visible replies, so nothing about who was pulled in can leak.
    """
    ids = sorted(set(body.mentions))
    if not ids:
        return []
    if visibility != "internal":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Mentions are only for internal notes")
    users = db.scalars(select(User).where(User.id.in_(ids), User.role.in_(("agent", "em", "lead")))).all()
    if len(users) != len(ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "You can only mention TBO staff")
    text_ = body.body.strip()
    for u in users:
        if f"@{u.name}" not in text_:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{u.name} is mentioned but not named in the note")
    return sorted(users, key=lambda u: u.id)


def _detail(db: Session, p: Principal, ticket_id: int) -> TicketDetail:
    db.expire_all()
    return detail(db, p, _load(db, ticket_id), utcnow())


PENDING_LABEL = {"agency": "the agency", "supplier": "a supplier", "team": "another TBO team"}

@router.get("", response_model=TicketPage)
def list_tickets(
    view: View = "open",
    region: str | None = Query(None, max_length=8),
    intent: str | None = Query(None, max_length=40),
    priority: str | None = Query(None, max_length=2),
    status_: str | None = Query(None, alias="status", max_length=12),
    tboh: str | None = Query(None, max_length=20),
    q: str | None = Query(None, max_length=100),
    active_only: bool = False,  # drop resolved and closed tickets (any view, including an agency's)
    sort: Literal["urgency", "money"] = "urgency",  # money: biggest booking value first (INR-converted)
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> TicketPage:
    now = utcnow()
    conds: list[ColumnElement[bool]] = []
    if not p.is_staff:
        view = "all"  # RLS already limits agencies to their own tickets
    if view == "triage":
        conds += [Ticket.assignee_id.is_(None), Ticket.status.in_(WORKABLE_STATUSES)]
    elif view == "mine":
        conds += [Ticket.assignee_id == p.user_id, Ticket.status.in_(ACTIVE_STATUSES)]
    elif view == "open":
        conds.append(Ticket.status.in_(ACTIVE_STATUSES))
    elif view == "at_risk":
        conds += [
            Ticket.status.in_(WORKABLE_STATUSES),
            Ticket.sla_paused.is_(False),
            or_(
                Ticket.sla_due_at < now + AT_RISK_REMAINING,
                (now - Ticket.created_at) >= (Ticket.sla_due_at - Ticket.created_at) * AT_RISK_ELAPSED,
            ),
        ]
    elif view == "escalations":
        conds.append(Ticket.status == "escalated")
    if active_only:
        conds.append(Ticket.status.in_(ACTIVE_STATUSES))
    if region:
        conds.append(Ticket.region == region)
    if intent:
        conds.append(Ticket.intent == intent)
    if priority:
        conds.append(Ticket.priority == priority)
    if status_:
        conds.append(Ticket.status == status_)
    if tboh:
        conds.append(Ticket.tboh == tboh)
    if q:
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conds.append(or_(Ticket.title.ilike(f"%{escaped}%"), Ticket.tboh == q.strip()))

    total = db.scalar(select(func.count(Ticket.id)).where(*conds)) or 0
    order: tuple[Any, ...]
    if sort == "money":
        order = (inr_sql(Ticket.booking_amount, Ticket.booking_currency).desc().nulls_last(), Ticket.sla_due_at.asc().nulls_last(), Ticket.id)
    elif view == "all":
        order = (Ticket.created_at.desc(),)
    else:
        order = (Ticket.sla_due_at.asc().nulls_last(), Ticket.id)  # most urgent first, not FIFO
    rows = db.scalars(
        select(Ticket)
        .options(selectinload(Ticket.agency), selectinload(Ticket.assignee))
        .where(*conds)
        .order_by(*order)
        .limit(limit)
        .offset(offset)
    ).all()
    mine: dict[int, datetime] = {}
    if p.is_staff and rows:  # your next pending reminder per ticket, for the reminder icon (one query)
        mine = dict(
            db.execute(
                select(Reminder.ticket_id, func.min(Reminder.due_at))
                .where(
                    Reminder.user_id == p.user_id,
                    Reminder.status == "pending",
                    Reminder.ticket_id.in_([t.id for t in rows]),
                )
                .group_by(Reminder.ticket_id)
            ).all()
        )
    return TicketPage(items=[summary(t, now, p.is_staff, mine.get(t.id)) for t in rows], total=total)


@router.post("", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def create_ticket(
    body: TicketCreate,
    response: Response,
    background: BackgroundTasks,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=100),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> TicketDetail:
    if p.role == "requester":
        agency_id = p.agency_id
        if body.priority not in AGENCY_PRIORITIES:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Agencies can choose P2 to P4. Tickets within 24 hours of check-in or the last "
                "cancellation date become P1 automatically.",
            )
    elif p.is_staff:
        if body.agency_id is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose the agency this ticket is for")
        agency_id = body.agency_id
    else:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role cannot create tickets")

    agency = db.get(Agency, agency_id)
    if agency is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown agency")

    earlier = idempotency.claim(db, p, idempotency_key, "ticket.create", body.model_dump(mode="json"))
    if earlier is not None:  # same request already handled: replay it, don't create a second ticket
        response.status_code = status.HTTP_200_OK
        response.headers[idempotency.REPLAY_HEADER] = "true"
        return _detail(db, p, earlier)

    # 2. Enrich from the booking. RLS hides other agencies' bookings, so a foreign TBOH is "unknown".
    booking = None
    if body.tboh:
        booking = db.get(Booking, body.tboh)
        if booking is None or booking.agency_id != agency_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"TBOH {body.tboh} not found for this agency")

    t = new_ticket(
        db,
        agency=agency,
        booking=booking,
        requester_id=p.user_id if p.role == "requester" else None,
        title=body.title,
        description=body.description,
        priority=body.priority,
        intent=body.intent,
        channel="portal",
        actor_label=p.name,
        actor_id=p.user_id,
        check_in=body.check_in,
        lcd=body.lcd,
    )
    t.setup_since = utcnow()  # saved with the ticket, so a setup that fails below is seen and finished later
    idempotency.bind(db, t.id)
    db.commit()

    try:
        with session_for(SYSTEM) as sysdb:  # link, travel clock and route now; nothing here waits on the LLM
            pipeline.start_unread(sysdb, t.id)
            sysdb.commit()
    except Exception:  # the ticket is saved: return it, and the setup monitor finishes the rest
        log.exception("could not set up ticket %s; the monitor will retry", t.id)
    background.add_task(ticket_reading.read_in_background, t.id)  # runs after the response is sent
    return _detail(db, p, t.id)


@router.get("/{ticket_id}", response_model=TicketDetail)
def get_ticket(ticket_id: int, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> TicketDetail:
    return detail(db, p, _load(db, ticket_id), utcnow())


@router.patch("/{ticket_id}", response_model=TicketDetail)
def update_ticket(
    ticket_id: int, body: TicketPatch, p: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> TicketDetail:
    t = _load(db, ticket_id)
    actor: dict[str, Any] = {"actor_label": p.name, "actor_id": p.user_id}

    if body.intent is not None and body.intent != t.intent:
        previous = t.intent
        add_event(
            db,
            t,
            "intent_corrected",
            f"Intent changed from {INTENTS.get(previous or '', 'none')} to {INTENTS[body.intent]}",
            data={"from": previous, "to": body.intent, "model_confidence": t.intent_confidence},
            **actor,
        )
        t.intent, t.intent_source, t.intent_confidence = body.intent, "agent", None
        t.themes = [THEMES[body.intent]]

    if body.priority is not None and body.priority != t.priority:
        old = t.priority
        t.priority = body.priority
        deadline = pipeline.apply_deadline(t)
        add_event(
            db, t, "priority", f"Priority {old} → {t.priority}; SLA now due {deadline.due_at:%d %b %H:%M} UTC ({deadline.basis})", **actor
        )

    if body.status is not None and body.status != t.status:
        if body.status not in allowed_transitions(p, t):
            raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot move a {t.status} ticket to {body.status}")
        old = t.status
        if body.status == "pending":
            t.pending_on = body.pending_on or "agency"
        t.status = body.status
        t.resolved_at = utcnow() if body.status == "resolved" else (t.resolved_at if body.status == "closed" else None)
        waiting = f" (waiting on {PENDING_LABEL[t.pending_on or "agency"]})" if t.status == "pending" else ""
        add_event(db, t, "status", f"Status {old} → {t.status}{waiting}", public=True, **actor)
        if body.status == "resolved" and (skipped := playbooks.missing_required(db, t)):
            add_event(db, t, "playbook", f"Resolved with {len(skipped)} required playbook step(s) not done: " + "; ".join(skipped), **actor)
    elif body.pending_on is not None and t.status == "pending" and body.pending_on != t.pending_on:
        before = PENDING_LABEL.get(t.pending_on or "agency")
        t.pending_on = body.pending_on
        pipeline.apply_deadline(t)
        add_event(db, t, "status", f"Now waiting on {PENDING_LABEL[body.pending_on]} (was {before})", **actor)

    db.commit()
    return _detail(db, p, t.id)


@router.post("/{ticket_id}/assign", response_model=TicketDetail)
def assign(ticket_id: int, body: AssignIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> TicketDetail:
    t = _load(db, ticket_id)
    if t.status not in WORKABLE_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {t.status} ticket cannot be reassigned here")
    previous_owner = t.assignee_id
    t.routing_score = None
    if body.assignee_id is None:
        t.assignee_id = None
        t.routing_reason = f"Unassigned by {p.name}; back to triage"
        add_event(db, t, "assigned", f"Unassigned by {p.name}; back to triage", actor_label=p.name, actor_id=p.user_id)
    else:
        user = db.get(User, body.assignee_id)
        if user is None or user.role not in ("agent", "em", "lead"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Assignee must be an ops agent")
        t.assignee_id = user.id
        t.note_owner(utcnow())
        if t.status == "new":
            t.status = "open"
        who = "themselves" if user.id == p.user_id else user.name
        t.routing_reason = f"Assigned manually by {p.name}"
        add_event(db, t, "assigned", f"Assigned to {who} by {p.name} (manual)", actor_label=p.name, actor_id=p.user_id)
        alerts.owner_changed(
            db, t, previous_owner, why=f"Assigned to you by {p.name}", actor_id=p.user_id, actor_label=p.name
        )
    note_transfer(db, t, previous_owner, t.assignee_id, actor_label=p.name)
    db.commit()
    return _detail(db, p, t.id)


@router.post("/{ticket_id}/reroute", response_model=TicketDetail)
def reroute(ticket_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> TicketDetail:
    t = _load(db, ticket_id)
    if t.status not in WORKABLE_STATUSES:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A {t.status} ticket cannot be rerouted")
    if not automations.is_enabled(db, "auto_route"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Auto-routing is paused by the ops lead; assign this ticket by hand")
    routing.route_ticket(db, t, linkage.case_ticket_ids(db, t.id), actor_label=f"Router (requested by {p.name})")
    db.commit()
    return _detail(db, p, t.id)


@router.post("/{ticket_id}/escalate", response_model=TicketDetail)
def escalate(ticket_id: int, body: EscalateIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> TicketDetail:
    t = _load(db, ticket_id)
    try:
        escalation.escalate(db, t, reason=body.reason.strip(), actor_label=p.name, actor_id=p.user_id)
    except escalation.EscalationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return _detail(db, p, t.id)


@router.post("/{ticket_id}/deescalate", response_model=TicketDetail)
def deescalate(
    ticket_id: int, body: DeescalateIn, p: Principal = Depends(require_roles("em", "lead")), db: Session = Depends(get_db)
) -> TicketDetail:
    t = _load(db, ticket_id)
    try:
        escalation.deescalate(db, t, note=body.note.strip(), actor_label=p.name, actor_id=p.user_id)
    except escalation.EscalationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return _detail(db, p, t.id)


@router.post("/{ticket_id}/comments", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def add_comment(
    ticket_id: int,
    body: CommentIn,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=100),
    p: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> TicketDetail:
    t = _load(db, ticket_id)
    if idempotency.claim(db, p, idempotency_key, f"comment:{t.id}", body.model_dump(mode="json")) is not None:
        response.status_code = status.HTTP_200_OK
        response.headers[idempotency.REPLAY_HEADER] = "true"
        return _detail(db, p, t.id)
    visibility = body.visibility if p.is_staff else "external"
    mentioned = _mentioned_staff(db, body, visibility)
    sent_translated = p.is_staff and bool(body.original and body.original.strip() and body.language)
    comment = Comment(
        agency_id=t.agency_id,
        ticket_id=t.id,
        author_id=p.user_id,
        author_label=p.name,
        visibility=visibility,
        body=body.body.strip(),
        created_at=utcnow(),
        mentions=[u.id for u in mentioned],
    )
    if sent_translated:  # the agency reads its language; the agent's English stays beside it
        comment.language, comment.translation = body.language, (body.original or "").strip()
        comment.translation_language, comment.translation_status = "en", "sent"
    db.add(comment)
    db.flush()
    idempotency.bind(db, comment.id)
    if not p.is_staff and t.status == "pending":
        t.status = "open"
        add_event(db, t, "status", "Agency replied; status pending → open", actor_label=p.name, actor_id=p.user_id, public=True)
    elif visibility == "external":
        add_event(db, t, "reply", f"{p.name} replied", actor_label=p.name, actor_id=p.user_id, public=True)
        if p.is_staff:  # emailed later by the outbox job, if the agency emailed about this ticket
            outbox.queue_reply(db, t, comment)
            promises.capture(db, t, comment)  # "within 2 working days" becomes a tracked promise
    else:
        add_event(db, t, "note", f"Internal note by {p.name}", actor_label=p.name, actor_id=p.user_id)
    chaser = not p.is_staff and chasers.is_chaser(comment.body)
    if not p.is_staff and not chaser:
        alerts.alert(
            db, user_id=t.assignee_id, ticket=t, kind="agency_reply", text_=f"{p.name} replied: {alerts.snippet(comment.body)}",
            actor_id=p.user_id, actor_label=p.name,
        )
    for u in mentioned:
        alerts.alert(
            db, user_id=u.id, ticket=t, kind="mention", text_=f"{p.name} mentioned you: {alerts.snippet(comment.body)}",
            actor_id=p.user_id, actor_label=p.name,
        )
    db.commit()
    if chaser:  # "any update?": answered at once with the case's real status, and the owner alerted
        chasers.after_agency_message(t.id, comment.id, p.name, p.user_id)
    return _detail(db, p, t.id)


@router.post("/{ticket_id}/links", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def link_ticket(ticket_id: int, body: LinkIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> TicketDetail:
    t = _load(db, ticket_id)
    other = _load(db, body.target_id)
    if other.id == t.id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A ticket cannot link to itself")
    if other.agency_id != t.agency_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Tickets from different agencies cannot be linked")
    if other.id in linkage.existing_partner_ids(db, t.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Already linked or suggested")
    linkage.add_link(db, t, other, "manual", "confirmed", f"Linked manually by {p.name}")
    add_event(db, t, "linked", f"Linked to #{other.id} by {p.name}", actor_label=p.name, actor_id=p.user_id)
    db.commit()
    return _detail(db, p, t.id)


@router.post("/{ticket_id}/merge", response_model=TicketDetail)
def merge_ticket(ticket_id: int, body: MergeIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> TicketDetail:
    """Close this ticket as a duplicate of ``into_id`` (tickets/merge.py). Returns this ticket, now closed."""
    try:
        merge.merge(db, ticket_id, body.into_id, actor_label=p.name, actor_id=p.user_id)
    except merge.MergeError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    db.commit()
    return _detail(db, p, ticket_id)


@router.post("/{ticket_id}/links/{link_id}", response_model=TicketDetail)
def act_on_link(
    ticket_id: int, link_id: int, body: LinkAction, p: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> TicketDetail:
    t = _load(db, ticket_id)
    link = db.get(TicketLink, link_id)
    if link is None or ticket_id not in (link.a_id, link.b_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link not found")
    if link.status != "suggested":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only suggested links can be confirmed or dismissed")
    link.status = "confirmed" if body.action == "confirm" else "dismissed"
    other = link.b_id if link.a_id == ticket_id else link.a_id
    verb = "Confirmed link to" if body.action == "confirm" else "Dismissed suggested link to"
    add_event(db, t, "linked", f"{verb} #{other}", actor_label=p.name, actor_id=p.user_id, data={"link_id": link.id})
    db.commit()
    return _detail(db, p, t.id)
