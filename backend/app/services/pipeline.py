"""What happens after a ticket lands: classify -> link -> travel clock -> route.

Runs in the system context because it writes internal records (routing reasons,
link suggestions) that agencies must not see. Every query filters on the ticket's
own agency, so links never cross agencies.
"""

from sqlalchemy.orm import Session

from ..models import Ticket
from . import intent as intent_svc
from . import automations, linkage, routing, sla
from .intent_data import INTENTS, THEMES
from .timeline import add_event


def apply_deadline(ticket: Ticket) -> sla.Deadline:
    deadline = sla.compute_due(ticket.created_at, ticket.priority, ticket.check_in, ticket.lcd)
    ticket.sla_due_at = deadline.due_at
    ticket.sla_basis = deadline.basis
    return deadline


def on_ticket_created(db: Session, ticket_id: int) -> None:
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise LookupError(ticket_id)

    # 3. Classify
    top = intent_svc.suggest(f"{t.title}\n{t.description}")[0]
    if t.intent is None and not automations.is_enabled(db, "auto_classify"):
        t.intent_source = "auto_low"  # surfaces in "Needs a theme"
        add_event(
            db, t, "paused",
            f"Intent auto-classification is paused; an agent needs to set the intent (model would have said {top.label})",
            data={"automation": "auto_classify", "model_top": top.intent, "confidence": top.confidence},
        )
    elif t.intent is None:
        t.intent = top.intent
        t.intent_confidence = top.confidence
        t.intent_source = "auto" if top.confidence >= intent_svc.AUTO_APPLY_THRESHOLD else "auto_low"
        review = "" if t.intent_source == "auto" else " (low confidence, needs review)"
        add_event(
            db,
            t,
            "intent",
            f"Intent auto-classified as {top.label} ({top.confidence:.2f}){review}",
            data={"model": intent_svc.MODEL_VERSION, "confidence": top.confidence},
        )
    else:
        t.intent_source = "manual"
        t.intent_confidence = top.confidence if top.intent == t.intent else None
        add_event(
            db,
            t,
            "intent",
            f"Intent set by requester: {INTENTS[t.intent]} (model suggested {top.label} {top.confidence:.2f})",
            data={"model": intent_svc.MODEL_VERSION, "model_top": top.intent, "confidence": top.confidence},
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
