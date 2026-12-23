"""What happens after a ticket lands: classify, link, travel clock, route.

Runs in the system context because it writes internal records (routing reasons,
link suggestions) that agencies must not see. Every query filters on the ticket's
own agency, so links never cross agencies.
"""

import logging
from datetime import datetime, timedelta

from sqlalchemy import event, select
from sqlalchemy.orm import Session, object_session

from app.ai.intent_data import INTENTS, THEMES
from app.ai.triage import Triage, classifier_only
from app.db.models import WORKABLE_STATUSES, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import automations
from app.tickets import bookings, calendar, linkage, routing, sla
from app.tickets.timeline import add_event

SETUP_GRACE = timedelta(minutes=1)  # how long the request that created a ticket gets to set it up
log = logging.getLogger(__name__)


def paused_so_far(ticket: Ticket, now: datetime | None = None) -> timedelta:
    """Time spent pending: earlier pauses, plus the current one up to ``now`` if ``now`` is given."""
    total = timedelta(seconds=ticket.sla_paused_seconds or 0)
    if now is not None and ticket.sla_paused_at is not None:
        total += sla.credited(max(now - ticket.sla_paused_at, timedelta(0)), ticket.pending_on, ticket.priority)
    return total


def pause_used_up(ticket: Ticket, now: datetime) -> bool:
    """Pending on a supplier or team for longer than its limit: the clock runs again."""
    cap = sla.pause_cap(ticket.pending_on, ticket.priority)
    return cap is not None and ticket.sla_paused_at is not None and now - ticket.sla_paused_at >= cap


def apply_deadline(ticket: Ticket, now: datetime | None = None) -> sla.Deadline:
    """Travel clock with the tier, the region's holidays and the time spent pending.

    While a ticket is pending its stored deadline stays as it was at the pause (it is
    shown as paused and skipped by the at-risk and breach checks); leaving Pending adds
    the pause. A travel anchor (check-in, LCD) is never paused.
    """
    tier = ticket.agency.tier if ticket.agency is not None else None
    db = object_session(ticket)
    holidays: list = []
    if db is not None and ticket.priority in sla.HOLIDAY_PRIORITIES and ticket.created_at is not None:
        with db.no_autoflush:
            holidays = calendar.windows(db, ticket.region, ticket.created_at)
    deadline = sla.compute_due(
        ticket.created_at, ticket.priority, ticket.check_in, ticket.lcd, tier, paused=paused_so_far(ticket), holidays=holidays,
    )
    pending = ticket.status == "pending" and ticket.sla_paused_at is not None
    if pending and pause_used_up(ticket, now or utcnow()):
        # Waited on a supplier or team past the limit: the allowed pause is credited and the clock runs.
        deadline = sla.compute_due(
            ticket.created_at, ticket.priority, ticket.check_in, ticket.lcd, tier,
            paused=paused_so_far(ticket, now or utcnow()), holidays=holidays,
        )
        pending = False
    if pending and not deadline.travel_bound:
        # Paused: would the deadline, pushed by the pause so far, now hit a travel anchor?
        later = sla.compute_due(
            ticket.created_at, ticket.priority, ticket.check_in, ticket.lcd, tier,
            paused=paused_so_far(ticket, now or utcnow()), holidays=holidays,
        )
        if later.travel_bound:
            deadline = later
    ticket.sla_due_at = deadline.due_at
    ticket.sla_basis = deadline.basis
    ticket.sla_paused = pending and not deadline.travel_bound
    return deadline


@event.listens_for(Session, "before_flush")
def _redo_deadlines(session: Session, _ctx: object, _instances: object) -> None:
    """Status moved in or out of Pending (models._pending_pauses_the_clock): redo the deadline."""
    for obj in list(session.dirty):
        if isinstance(obj, Ticket) and obj.__dict__.pop("_sla_recalc", False):
            with session.no_autoflush:
                apply_deadline(obj)


def watch_paused(now: datetime | None = None) -> int:
    """SLA monitor: a paused ticket whose check-in or LCD now decides its deadline starts ticking again."""
    now = now or utcnow()
    changed = 0
    with session_for(SYSTEM) as db:
        rows = db.scalars(
            select(Ticket).where(Ticket.status == "pending", Ticket.sla_paused.is_(True)).with_for_update(skip_locked=True)
        ).all()
        for t in rows:
            before = t.sla_paused
            d = apply_deadline(t, now)
            if before and not t.sla_paused:
                if pause_used_up(t, now):
                    cap = sla.pause_cap(t.pending_on, t.priority)
                    who = "a supplier" if t.pending_on == "supplier" else "another TBO team"
                    add_event(db, t, "sla", f"Clock running again: waiting on {who} pauses a {t.priority} ticket for "
                              f"{(cap or timedelta()).total_seconds() / 3600:g}h at most (due {d.due_at:%d %b %H:%M} UTC)",
                              actor_label="SLA monitor", public=False)
                else:
                    add_event(db, t, "sla", f"No longer paused: {d.basis} decides the deadline (due {d.due_at:%d %b %H:%M} UTC)",
                              actor_label="SLA monitor", public=True)
                changed += 1
        db.commit()
    return changed


def on_ticket_created(db: Session, ticket_id: int, triage: Triage | None = None) -> None:
    """The whole pipeline at once (email intake, which has already read the email).

    ``triage``: how the complaint was read, done by the caller before its transaction
    (the LLM is never called here). Without it the built-in classifier reads the ticket."""
    t = _get(db, ticket_id)
    _classify(db, t, triage or classifier_only(f"{t.title}\n{t.description}", "not_read"), "requester")
    _link(db, t)
    _decide(db, t)


def start_unread(db: Session, ticket_id: int) -> bool:
    """Portal tickets: link by booking, set the travel clock and route now; the reading
    (intent, summary) follows in the background (``apply_reading``). Routing does not use
    the intent, so nothing waits on the slow call.

    Runs once per ticket: under the row lock, it does nothing (False) if ``setup_since`` is
    already cleared. If it fails, everything rolls back and ``recover_unfinished`` retries."""
    t = db.scalar(select(Ticket).where(Ticket.id == ticket_id).with_for_update())
    if t is None:
        raise LookupError(ticket_id)
    if t.setup_since is None:
        return False
    t.setup_since = None
    t.reading_since = utcnow()
    if t.intent is not None and t.intent_source != "agent":  # an agent may have set it before a late setup
        t.intent_source = "manual"  # chosen by the requester; the reading is shown beside it later
        t.themes = [THEMES[t.intent]]
    _link(db, t)
    _decide(db, t)
    return True


def recover_unfinished(now: datetime | None = None) -> list[int]:
    """Set up tickets that were saved but whose setup failed (error, crash, restart). Returns
    the tickets finished; one that fails again stays marked and is retried on the next run."""
    cutoff = (now or utcnow()) - SETUP_GRACE
    with session_for(SYSTEM) as db:
        ids = db.scalars(select(Ticket.id).where(Ticket.setup_since < cutoff).order_by(Ticket.id)).all()
    done = []
    for ticket_id in ids:
        try:
            with session_for(SYSTEM) as db:
                if start_unread(db, ticket_id):
                    db.commit()
                    done.append(ticket_id)
        except Exception:  # one bad ticket must not block the others
            log.exception("could not finish setting up ticket %s; will retry", ticket_id)
    return done


def apply_reading(db: Session, t: Ticket, triage: Triage) -> None:
    """Second half of ``start_unread``. The caller holds the ticket row lock and has
    checked it is still unread.

    If the agency picked no booking but the text names one of theirs, it is attached now
    (travel clock and deadline follow); further bookings mentioned are noted beside it."""
    was_unset = t.intent is None
    chosen_by = "an agent" if t.intent_source == "agent" else "requester"
    _classify(db, t, triage, chosen_by)
    owned = bookings.own_bookings(db, t.agency_id, bookings.tboh_candidates(t.title, t.description) + triage.booking_refs)
    attached = t.tboh is None and bool(owned)
    if attached:
        bookings.attach(db, t, owned[0])
        deadline = apply_deadline(t)
        add_event(db, t, "sla", f"SLA due {deadline.due_at:%d %b %H:%M} UTC ({deadline.basis})")
    if attached or (was_unset and t.intent is not None):  # links for the new booking and the intent
        auto, suggested = linkage.link_on_create(db, t, auto=automations.is_enabled(db, "auto_link"))
        if auto:  # a ticket on the same booking that arrived while this one was being read
            ids = ", ".join(f"#{o.id}" for o in auto)
            add_event(db, t, "linked", f"Auto-linked to {ids}: same TBOH {t.tboh}", data={"ids": [o.id for o in auto]})
        if suggested:
            ids = ", ".join(f"#{o.id}" for o in suggested)
            add_event(db, t, "link_suggested", f"Suggested links {ids}: same agency and intent", data={"ids": [o.id for o in suggested]})
    bookings.note_others(db, t, owned)
    t.reading_since = None


def _get(db: Session, ticket_id: int) -> Ticket:
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise LookupError(ticket_id)
    return t


def _classify(db: Session, t: Ticket, top: Triage, chosen_by: str) -> None:
    t.triage = top.to_json()
    by = "AI" if top.source == "llm" else "classifier"
    data = {
        "source": top.source, "model": top.model, "prompt_version": top.prompt_version, "fallback": top.fallback,
        "model_top": top.intent, "confidence": top.confidence,
        "classifier_top": top.classifier_intent, "classifier_confidence": top.classifier_confidence,
    }
    if t.intent is None and not automations.is_enabled(db, "auto_classify"):
        t.intent_source = "auto_low"  # surfaces in "Needs a theme"
        add_event(
            db, t, "paused",
            f"Intent auto-classification is paused; an agent needs to set the intent (the {by} would have said {top.label})",
            data={"automation": "auto_classify", **data},
        )
    elif t.intent is None:
        t.intent = top.intent
        t.intent_confidence = top.confidence
        t.intent_source = "auto" if top.auto_apply else "auto_low"
        review = "" if t.intent_source == "auto" else " (low confidence, needs review)"
        add_event(db, t, "intent", f"Intent read by the {by} as {top.label} ({top.confidence:.2f}){review}", data=data)
    else:
        if t.intent_source != "agent":
            t.intent_source = "manual"
        t.intent_confidence = top.confidence if top.intent == t.intent else None
        add_event(
            db,
            t,
            "intent",
            f"Intent set by {chosen_by}: {INTENTS[t.intent]} (the {by} read {top.label} {top.confidence:.2f})",
            data=data,
        )
    t.themes = [THEMES[t.intent]] if t.intent else []


def _link(db: Session, t: Ticket) -> None:
    auto_linking = automations.is_enabled(db, "auto_link")
    auto, suggested = linkage.link_on_create(db, t, auto=auto_linking)
    if not auto_linking and t.tboh:
        add_event(db, t, "paused", "Auto-linking is paused; same-booking matches were only suggested", data={"automation": "auto_link"})
    if auto:
        ids = ", ".join(f"#{o.id}" for o in auto)
        add_event(db, t, "linked", f"Auto-linked to {ids}: same TBOH {t.tboh}", data={"ids": [o.id for o in auto]})
    if suggested:
        ids = ", ".join(f"#{o.id}" for o in suggested)
        add_event(db, t, "link_suggested", f"Suggested links {ids}: same agency and intent", data={"ids": [o.id for o in suggested]})
    _join_incident(db, t)
    db.flush()


def _join_incident(db: Session, t: Ticket) -> None:
    from app.tickets import incidents  # local: incidents imports escalation, which imports routing

    incidents.maybe_join(db, t)


def _decide(db: Session, t: Ticket) -> None:
    """Travel clock, then owner."""
    deadline = apply_deadline(t)
    add_event(db, t, "sla", f"SLA due {deadline.due_at:%d %b %H:%M} UTC ({deadline.basis})")
    if t.assignee_id is not None or t.status not in WORKABLE_STATUSES:
        return  # set up late: a person has already taken, escalated or resolved it
    if not automations.is_enabled(db, "auto_route"):
        add_event(db, t, "paused", "Auto-routing is paused; left in Triage for a person to assign", data={"automation": "auto_route"})
        return
    case_ids = linkage.case_ticket_ids(db, t.id)
    routing.route_ticket(db, t, case_ids)
