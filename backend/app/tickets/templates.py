"""Reply templates: saved replies staff insert into a reply box, then edit before sending.

A template's body may use {fields}, filled from the ticket on the server, so only data
the agent can already see is used. A known field with no value on this ticket is left
as "[field]" so the agent notices and fills it in; an unknown {word} is left as typed.
Templates for the ticket's intent are listed first as "suggested" (a plain match; no AI), and
within each group by how often staff picked them for tickets with this intent in the last 90
days (template_uses). The first one is the "top" suggestion when it matches the intent or has
been picked for it before.
Nothing is ever sent automatically: the filled text goes into the reply box.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Agency, ReplyTemplate, TemplateUse, Ticket
from app.db.session import utcnow

USE_WINDOW = timedelta(days=90)

FIELD_RE = re.compile(r"\{([a-z_]+)\}")
FIELDS: dict[str, str] = {
    "agency": "Agency name",
    "ticket": "Ticket number",
    "tboh": "Booking number (TBOH)",
    "hotel": "Hotel",
    "supplier": "Supplier",
    "check_in": "Check-in date (hotel time)",
    "lcd": "Last cancellation deadline (hotel time)",
    "agent": "Your name",
    "requester": "Agency contact's name",
}

# (name, intent, channel, body). Added when the table is empty (see ensure_starters).
STARTERS: list[tuple[str, str | None, str, str]] = [
    (
        "Refund status update", "refund_delay", "agency",
        "Hello {requester},\n\nThank you for your patience on booking {tboh}. We have chased the refund with "
        "{supplier} and will update you as soon as they confirm the amount and date.\n\nRegards,\n{agent}",
    ),
    (
        "Booking confirmed with the hotel", "supplier_no_show", "agency",
        "Hello {requester},\n\n{hotel} has now confirmed booking {tboh} for check-in on {check_in}. "
        "The guest can check in as planned.\n\nRegards,\n{agent}",
    ),
    (
        "Early check-in requested", "special_request", "agency",
        "Hello {requester},\n\nWe have asked {hotel} for early check-in on {check_in} for booking {tboh}. "
        "It depends on availability on the day; we will confirm once the hotel replies.\n\nRegards,\n{agent}",
    ),
    (
        "Cancellation before the deadline", "cancellation_request", "agency",
        "Hello {requester},\n\nWe have received your cancellation for booking {tboh}. It is within the free "
        "cancellation deadline ({lcd}), so no charge applies. We will confirm once {supplier} has processed it."
        "\n\nRegards,\n{agent}",
    ),
    (
        "Waiting on the supplier", None, "agency",
        "Hello {requester},\n\nWe are waiting for {supplier} to reply about booking {tboh} and will update you "
        "on ticket {ticket} as soon as we hear back.\n\nRegards,\n{agent}",
    ),
    (
        "Reconfirm the booking", "supplier_no_show", "supplier",
        "Hello,\n\nPlease reconfirm booking {tboh} at {hotel}, check-in {check_in}. The guest is arriving and "
        "the hotel reports no reservation. Please reply with the hotel confirmation number.\n\nThank you,\n"
        "{agent}, TBO Ops Desk",
    ),
]


@dataclass(frozen=True)
class Rendered:
    text: str
    missing: list[str]  # known fields this ticket has no value for, left as [field]


def _when(value: datetime | None, tz: str | None, with_time: bool) -> str | None:
    if value is None:
        return None
    zone_label = "UTC"
    try:
        if tz:
            value, zone_label = value.astimezone(ZoneInfo(tz)), "hotel time"
    except (ZoneInfoNotFoundError, ValueError):
        pass
    day = f"{value.day} {value:%b %Y}"
    return f"{day}, {value:%H:%M} {zone_label}" if with_time else day


def _person(label: str) -> str:
    """A display label without its trailing note: "Aisha Khan (Agent 07)" -> "Aisha Khan"."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", label) or label


def values_for(db: Session, t: Ticket, agent_name: str) -> dict[str, str | None]:
    agency = db.get(Agency, t.agency_id)
    return {
        "agency": agency.name if agency else None,
        "ticket": f"#{t.id}",
        "tboh": t.tboh,
        "hotel": t.hotel_name,
        "supplier": t.supplier_name,
        "check_in": _when(t.check_in, t.hotel_tz, with_time=False),
        "lcd": _when(t.lcd, t.hotel_tz, with_time=True),
        "agent": _person(agent_name),
        "requester": _person(t.requester.name) if t.requester else None,
    }


def render(body: str, values: dict[str, str | None]) -> Rendered:
    missing: list[str] = []

    def fill(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in FIELDS:
            return m.group(0)  # not ours: leave as typed
        value = values.get(key)
        if value:
            return value
        if key not in missing:
            missing.append(key)
        return f"[{key}]"

    return Rendered(FIELD_RE.sub(fill, body), missing)


def for_ticket(db: Session, t: Ticket, channel: str, agent_name: str) -> list[dict]:
    """Active templates for one reply box, filled for this ticket; suggested ones first."""
    rows = db.scalars(
        select(ReplyTemplate).where(ReplyTemplate.active.is_(True), ReplyTemplate.channel == channel)
    ).all()
    values = values_for(db, t, agent_name)
    uses = use_counts(db, t.intent)
    out: list[dict[str, Any]] = []
    for r in rows:
        filled = render(r.body, values)
        out.append({
            "id": r.id, "name": r.name, "intent": r.intent,
            "suggested": bool(r.intent and r.intent == t.intent),
            "text": filled.text, "missing": filled.missing,
            "uses": uses.get(r.id, 0), "top": False,
        })
    out.sort(key=lambda x: (not x["suggested"], -x["uses"], x["name"].lower()))
    if out and (out[0]["suggested"] or out[0]["uses"]):
        out[0]["top"] = True
    return out


def use_counts(db: Session, intent: str | None) -> dict[int, int]:
    """template id -> times picked for tickets with this intent (None: tickets with no intent) lately."""
    match = TemplateUse.intent.is_(None) if intent is None else TemplateUse.intent == intent
    rows = db.execute(
        select(TemplateUse.template_id, func.count())
        .where(match, TemplateUse.at >= utcnow() - USE_WINDOW)
        .group_by(TemplateUse.template_id)
    ).all()
    return dict(rows)


def record_use(db: Session, t: Ticket, template_id: int, user_id: int | None) -> None:
    db.add(TemplateUse(template_id=template_id, ticket_id=t.id, intent=t.intent, user_id=user_id))


def ensure_starters(db: Session) -> int:
    """Add the starter templates when there are none at all. Returns how many were added."""
    if db.scalar(select(func.count(ReplyTemplate.id))):
        return 0
    for name, intent, channel, body in STARTERS:
        db.add(ReplyTemplate(name=name, intent=intent, channel=channel, body=body, updated_by_label="OpsDesk"))
    return len(STARTERS)
