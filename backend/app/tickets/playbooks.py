"""Resolution playbooks (USP #14): the steps that solve each kind of problem, on the ticket.

Each theme (refund delay, supplier no-show, ...) has a short checklist that shows on the
ticket for staff. Steps marked *required* are the ones that, skipped, bring the agency
back (Journey A: nobody set a reminder for the refund date). Some steps act in one click:

- template: fills the named reply template for this ticket (to paste in the reply box);
- reminder: sets a reminder for the agent N hours from now;
- status: moves the ticket (e.g. to Pending while the supplier answers, which pauses the SLA).

Resolving with required steps open is allowed (people know best) but is written on the
timeline, and the Playbooks page compares tickets that followed the playbook with those
that did not: time to resolve, SLA met, CSAT and "not solved". Leads edit the playbooks.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Playbook, PlaybookStep, Ticket, TicketPlaybookStep
from app.db.session import utcnow

ACTION_TYPES = ("template", "reminder", "status")

STARTERS: dict[str, tuple[str, list[tuple[str, bool, dict | None]]]] = {
    "refund_delay": ("Refund delay", [
        ("Check the cancellation was inside the free-cancellation window (LCD)", True, None),
        ("Confirm with the supplier that they have the cancellation and the refund; start a side conversation if not", True, None),
        ("Tell the agency where the refund is and when to expect it", True, {"type": "template", "name": "Refund status update"}),
        ("Set a reminder for the date you gave the agency", True, {"type": "reminder", "hours": 48, "note": "Check the refund arrived"}),
        ("Move to Pending while the supplier processes it", False, {"type": "status", "status": "pending"}),
    ]),
    "supplier_no_show": ("Guest refused or no reservation", [
        ("Call the hotel and the supplier now: the guest may be at the desk", True, None),
        ("Ask the supplier to reconfirm with the hotel confirmation number", True, {"type": "template", "name": "Reconfirm the booking", "channel": "supplier"}),
        ("If not confirmed within the hour, find an equivalent room nearby", True, {"type": "reminder", "hours": 1, "note": "Not reconfirmed yet? Rebook"}),
        ("Tell the agency what is happening and what the guest should do", True, {"type": "template", "name": "Booking confirmed with the hotel"}),
    ]),
    "booking_confirmation": ("Booking not confirmed", [
        ("Check the booking status with the supplier", True, None),
        ("Send the hotel confirmation number to the agency", True, None),
        ("Still on request a day before check-in? Escalate or rebook", False, {"type": "reminder", "hours": 4, "note": "Still unconfirmed?"}),
    ]),
    "cancellation_request": ("Cancellation", [
        ("Check it is before the last cancellation date (charges apply after)", True, None),
        ("Cancel with the supplier and get their cancellation reference", True, None),
        ("Confirm the cancellation to the agency", True, {"type": "template", "name": "Cancellation before the deadline"}),
    ]),
    "amendment_request": ("Amendment", [
        ("Check the rate allows the change and it is before the LCD", True, None),
        ("Request the amendment from the supplier", True, None),
        ("Confirm the amended booking to the agency", True, None),
    ]),
    "payment_issue": ("Payment or invoice", [
        ("Find the payment or invoice in question", True, None),
        ("Compare it with the booking's rate and any extras", True, None),
        ("Explain the outcome, or raise a correction with finance", True, None),
    ]),
    "special_request": ("Special request", [
        ("Ask the hotel: requests are never guaranteed", True, None),
        ("Tell the agency it depends on availability", True, {"type": "template", "name": "Early check-in requested"}),
        ("Set a reminder to confirm the day before arrival", False, {"type": "reminder", "hours": 24, "note": "Confirm the request with the hotel"}),
    ]),
    "inventory_sync": ("Rate or inventory mismatch", [
        ("Compare the rate and availability we show with the supplier's", True, None),
        ("Report the mismatch to the supplier", True, None),
        ("Tell the agency the rate they can book now", True, None),
    ]),
}


def ensure_starters(db: Session) -> int:
    """Create the starter playbooks once (a lead's edits are never overwritten)."""
    if db.scalar(select(Playbook.id).limit(1)) is not None:
        return 0
    for intent, (name, steps) in STARTERS.items():
        p = Playbook(intent=intent, name=name, active=True, updated_by_label="OpsDesk", updated_at=utcnow())
        p.steps = [PlaybookStep(position=i, text=text, required=req, action=action) for i, (text, req, action) in enumerate(steps, 1)]
        db.add(p)
    db.flush()
    return len(STARTERS)


def for_intent(db: Session, intent: str | None) -> Playbook | None:
    if not intent:
        return None
    return db.scalar(select(Playbook).options(selectinload(Playbook.steps)).where(Playbook.intent == intent, Playbook.active.is_(True)))


def state(db: Session, t: Ticket) -> dict[str, Any] | None:
    pb = for_intent(db, t.intent)
    if pb is None:
        return None
    done = {d.step_id: d for d in db.scalars(select(TicketPlaybookStep).where(TicketPlaybookStep.ticket_id == t.id))}
    steps = [
        {"id": s.id, "position": s.position, "text": s.text, "required": s.required, "action": s.action,
         "done_at": done[s.id].done_at if s.id in done else None, "done_by": done[s.id].done_by_label if s.id in done else None}
        for s in pb.steps
    ]
    return {
        "id": pb.id, "name": pb.name, "steps": steps,
        "done": sum(1 for s in steps if s["done_at"]), "total": len(steps),
        "missing_required": [s["text"] for s in steps if s["required"] and not s["done_at"]],
    }


def mark(db: Session, t: Ticket, step: PlaybookStep, done: bool, actor: str, now: datetime | None = None) -> None:
    row = db.scalar(select(TicketPlaybookStep).where(TicketPlaybookStep.ticket_id == t.id, TicketPlaybookStep.step_id == step.id))
    if done and row is None:
        db.add(TicketPlaybookStep(ticket_id=t.id, step_id=step.id, agency_id=t.agency_id, done_at=now or utcnow(), done_by_label=actor))
    elif not done and row is not None:
        db.delete(row)


def missing_required(db: Session, t: Ticket) -> list[str]:
    s = state(db, t)
    return s["missing_required"] if s else []


def reminder_due(action: dict, now: datetime) -> datetime:
    return now + timedelta(hours=float(action.get("hours", 24)))


def validate_steps(steps: list[dict]) -> None:
    if not steps:
        raise ValueError("A playbook needs at least one step")
    for s in steps:
        a = s.get("action")
        if a is None:
            continue
        if a.get("type") not in ACTION_TYPES:
            raise ValueError(f"Unknown step action: {a.get('type')!r}")
        if a["type"] == "reminder" and not (0 < float(a.get("hours", 0)) <= 24 * 60):
            raise ValueError("A reminder step needs hours between 0 and 1440")
        if a["type"] == "status" and a.get("status") not in ("pending", "open"):
            raise ValueError("A status step can move a ticket to pending or open")
        if a["type"] == "template" and not a.get("name"):
            raise ValueError("A template step needs the template's name")
