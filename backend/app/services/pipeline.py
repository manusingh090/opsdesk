"""What happens after a ticket lands: classify -> link -> travel clock -> route.

Runs in the system context because it writes internal records (routing reasons,
link suggestions) that agencies must not see. Every query filters on the ticket's
own agency, so links never cross agencies.
"""

from sqlalchemy.orm import Session

from ..models import Ticket
from . import automations, linkage, routing, sla
from .intent_data import INTENTS, THEMES
from .llm_triage import Triage, classifier_only
from .timeline import add_event


def apply_deadline(ticket: Ticket) -> sla.Deadline:
    deadline = sla.compute_due(ticket.created_at, ticket.priority, ticket.check_in, ticket.lcd)
    ticket.sla_due_at = deadline.due_at
    ticket.sla_basis = deadline.basis
    return deadline


def on_ticket_created(db: Session, ticket_id: int, triage: Triage | None = None) -> None:
    """``triage``: how the complaint was read, done by the caller before its transaction
    (the LLM is never called here). Without it the built-in classifier reads the ticket."""
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise LookupError(ticket_id)

    # 3. Classify
    top = triage or classifier_only(f"{t.title}\n{t.description}", "not_read")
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
        t.intent_source = "manual"
        t.intent_confidence = top.confidence if top.intent == t.intent else None
        add_event(
            db,
            t,
            "intent",
            f"Intent set by requester: {INTENTS[t.intent]} (the {by} read {top.label} {top.confidence:.2f})",
            data=data,
        )
    t.themes = [THEMES[t.intent]] if t.intent else []

    # 3b. Link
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
    db.flush()

    # 4. Decide: travel clock, then owner
    deadline = apply_deadline(t)
    add_event(db, t, "sla", f"SLA due {deadline.due_at:%d %b %H:%M} UTC ({deadline.basis})")
    if not automations.is_enabled(db, "auto_route"):
        add_event(db, t, "paused", "Auto-routing is paused; left in Triage for a person to assign", data={"automation": "auto_route"})
        return
    case_ids = linkage.case_ticket_ids(db, t.id)
    routing.route_ticket(db, t, case_ids)
