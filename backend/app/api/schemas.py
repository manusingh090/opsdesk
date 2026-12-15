from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from app.ai.intent_data import INTENTS

Priority = Literal["P1", "P2", "P3", "P4"]
Status = Literal["new", "open", "pending", "escalated", "resolved", "closed"]


# ---- auth ----
class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: str
    agency_id: int | None
    agency_name: str | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 (OAuth token type, not a secret)
    user: UserOut


class DemoAccount(BaseModel):
    email: str
    name: str
    role: str
    agency_name: str | None


# ---- tickets ----
class TicketCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=1, max_length=5000)
    tboh: str | None = Field(None, pattern=r"^\d{5,12}$")
    priority: Priority = "P3"
    intent: str | None = None
    # Must carry a time zone: a bare "2026-12-07T14:00" is ambiguous and cannot be
    # compared with the booking's UTC times. Ignored when the ticket has a booking.
    check_in: AwareDatetime | None = None
    lcd: AwareDatetime | None = None
    agency_id: int | None = None  # staff creating on behalf of an agency

    @field_validator("intent")
    @classmethod
    def known_intent(cls, v: str | None) -> str | None:
        if v is not None and v not in INTENTS:
            raise ValueError("Unknown intent")
        return v

    @field_validator("title", "description")
    @classmethod
    def strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Must not be blank")
        return v


class TicketPatch(BaseModel):
    status: Status | None = None
    pending_on: Literal["agency", "supplier", "team"] | None = None  # who a pending ticket waits on
    priority: Priority | None = None
    intent: str | None = None

    @field_validator("intent")
    @classmethod
    def known_intent(cls, v: str | None) -> str | None:
        if v is not None and v not in INTENTS:
            raise ValueError("Unknown intent")
        return v


class AssignIn(BaseModel):
    assignee_id: int | None


class EscalateIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class DeescalateIn(BaseModel):
    note: str = Field(min_length=3, max_length=1000)


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    visibility: Literal["external", "internal"] = "external"
    # A reply the agent wrote in English and sends translated: ``body`` is what the agency
    # reads (in ``language``), ``original`` the agent's English, kept beside it.
    original: str | None = Field(None, max_length=5000)
    language: str | None = Field(None, pattern=r"^[a-z]{2}$")
    # Staff picked with @ in an internal note; each must be named as "@<name>" in the body.
    mentions: list[int] = Field(default_factory=list, max_length=10)


class LinkIn(BaseModel):
    target_id: int


class MergeIn(BaseModel):
    into_id: int


class LinkAction(BaseModel):
    action: Literal["confirm", "dismiss"]


class IntentSuggestIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


class AgentPatch(BaseModel):
    available: bool | None = None
    languages: list[str] | None = Field(None, max_length=12)  # lead only


# ---- side conversations ----
class RecipientIn(BaseModel):
    name: str = Field(max_length=200)
    email: str = Field(min_length=3, max_length=200)
    kind: Literal["supplier", "hotel", "agency", "internal"] = "supplier"


class ThreadCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    recipients: list[RecipientIn] = Field(min_length=1, max_length=10)
    body: str = Field(min_length=1, max_length=5000)


class ThreadMessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    direction: Literal["outbound", "inbound"] = "outbound"
    from_participant_id: int | None = None  # required for inbound (logged supplier reply)


class RecipientsIn(BaseModel):
    recipients: list[RecipientIn] = Field(min_length=1, max_length=10)


class ThreadPatch(BaseModel):
    status: Literal["open", "closed"]


# ---- responses ----
class SlaOut(BaseModel):
    due_at: datetime | None
    basis: str | None
    state: str
    remaining_seconds: int | None
    elapsed_fraction: float | None
    paused_since: datetime | None = None  # pending: the clock stopped here


class TicketSummary(BaseModel):
    id: int
    title: str
    agency_id: int
    agency_name: str
    agency_tier: str | None = None
    tboh: str | None
    region: str
    priority: str
    intent: str | None
    intent_label: str | None
    status: str
    assignee_id: int | None
    assignee_name: str | None
    check_in: datetime | None
    channel: str = "portal"
    created_at: datetime
    updated_at: datetime
    sla: SlaOut
    money: dict | None = None  # what the booking is worth and what this problem puts at stake
    ai_summary: str | None = None  # staff only: the LLM's one-line summary
    my_reminder_at: datetime | None = None  # staff only: your next pending reminder on this ticket
    eta: dict | None = None  # how long cases like this usually take (from resolved history)
    pending_on: str | None = None  # while pending: agency | supplier | team


class TicketPage(BaseModel):
    items: list[TicketSummary]
    total: int


class LinkedTicket(BaseModel):
    id: int
    title: str
    status: str
    intent: str | None
    intent_label: str | None
    tboh: str | None
    created_at: datetime
    assignee_name: str | None


class SuggestedLink(BaseModel):
    link_id: int
    ticket: LinkedTicket
    reason: str


class EventOut(BaseModel):
    id: int
    at: datetime
    kind: str
    summary: str
    actor_label: str
    public: bool


class EmailDeliveryOut(BaseModel):
    """How a staff reply was emailed to the agency (staff only)."""

    status: str  # queued | sending | sent | failed | off
    to_email: str
    sent_to: str | None = None  # the test address in redirect mode
    attempts: int
    last_error: str = ""
    sent_at: datetime | None = None


class CommentOut(BaseModel):
    id: int
    at: datetime
    author_label: str
    visibility: str
    body: str
    mentions: list[int] = []  # internal notes only
    email: EmailDeliveryOut | None = None
    language: str | None = None
    translation: str | None = None  # inbound: English for the agent; outbound: the agent's English
    translation_language: str | None = None
    translation_status: str | None = None
    source: str | None = None  # "auto_status": OpsDesk's automatic answer to a request for an update


class ParticipantOut(BaseModel):
    id: int
    name: str
    email: str
    kind: str
    portal_link_at: datetime | None = None  # a reply link was given out
    portal_seen_at: datetime | None = None  # they opened it


class ThreadMessageOut(BaseModel):
    id: int
    at: datetime
    direction: str
    author_label: str
    from_email: str | None
    recipients: list[dict[str, str]]
    body: str
    via: str | None = None


class ThreadOut(BaseModel):
    id: int
    subject: str
    status: str
    created_at: datetime
    updated_at: datetime
    participants: list[ParticipantOut]
    messages: list[ThreadMessageOut]
    ladder: dict | None = None  # who we are waiting on, and when the supplier ladder climbs next


class TicketDetail(TicketSummary):
    playbook: dict | None = None  # staff only: the steps for this ticket's theme
    promises: list[dict] = []  # staff only: commitments made to the agency in replies
    agency_health: dict | None = None  # staff only: the agency's health when it is not healthy
    survey: dict | None = None  # due once resolved; the agency's answer after
    language: str | None = None
    translation: dict | None = None  # staff only: English title and description
    incident: dict | None = None  # the wider disruption this ticket is part of, if any
    description: str
    hotel_name: str | None
    supplier_name: str | None
    lcd: datetime | None
    hotel_tz: str | None
    intent_confidence: float | None
    intent_source: str | None
    themes: list[str]
    requester_name: str | None
    routing_score: float | None = None
    routing_reason: str | None = None
    escalated_at: datetime | None = None
    escalation_reason: str | None = None
    case: list[LinkedTicket]  # same booking (or linked by hand)
    related: list[LinkedTicket]  # confirmed as the same kind of issue on another booking; not part of the case
    suggested_links: list[SuggestedLink]
    timeline: list[EventOut]
    comments: list[CommentOut]
    allowed_transitions: list[str]
    can_escalate: bool
    can_deescalate: bool
    merged_into: int | None = None  # closed as a duplicate of this ticket
    side_threads: list[ThreadOut] = []
    triage: dict[str, Any] | None = None  # staff only: how the complaint was read (ai.triage.Triage)
    reading: bool = False  # staff only: the background reading has not finished yet


class AgentOut(BaseModel):
    id: int
    name: str
    role: str
    regions: list[str]
    priority_skills: list[str]
    capacity: int
    load: int
    available: bool
    on_shift: bool
    shift: str
    languages: list[str] = ["en"]
