"""What happens after a ticket lands: classify, link, travel clock, route.

Runs in the system context because it writes internal records (routing reasons,
link suggestions) that agencies must not see. Every query filters on the ticket's
own agency, so links never cross agencies.
"""

from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS, THEMES
from app.ai.triage import Triage, classifier_only
from app.db.models import Ticket
from app.db.session import utcnow
from app.platform import automations
from app.tickets import bookings, linkage, routing, sla
from app.tickets.timeline import add_event


def apply_deadline(ticket: Ticket) -> sla.Deadline:
    tier = ticket.agency.tier if ticket.agency is not None else None
    deadline = sla.compute_due(ticket.created_at, ticket.priority, ticket.check_in, ticket.lcd, tier)
    ticket.sla_due_at = deadline.due_at
    ticket.sla_basis = deadline.basis
    return deadline


def on_ticket_created(db: Session, ticket_id: int, triage: Triage | None = None) -> None:
    """The whole pipeline at once (email intake, which has already read the email).

    ``triage``: how the complaint was read, done by the caller before its transaction
    (the LLM is never called here). Without it the built-in classifier reads the ticket."""
    t = _get(db, ticket_id)
    _classify(db, t, triage or classifier_only(f"{t.title}\n{t.description}", "not_read"), "requester")
    _link(db, t)
    _decide(db, t)


def start_unread(db: Session, ticket_id: int) -> None:
    """Portal tickets: link by booking, set the travel clock and route now; the reading
    (intent, summary) follows in the background (``apply_reading``). Routing does not use
    the intent, so nothing waits on the slow call."""
    t = _get(db, ticket_id)
    t.reading_since = utcnow()
    if t.intent is not None:
        t.intent_source = "manual"  # chosen by the requester; the reading is shown beside it later
        t.themes = [THEMES[t.intent]]
    _link(db, t)
    _decide(db, t)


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
    if not automations.is_enabled(db, "auto_route"):
        add_event(db, t, "paused", "Auto-routing is paused; left in Triage for a person to assign", data={"automation": "auto_route"})
        return
    case_ids = linkage.case_ticket_ids(db, t.id)
    routing.route_ticket(db, t, case_ids)
