from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.orm.base import NEVER_SET, NO_VALUE

from app.ai.language import detect as detect_language

TS = DateTime(timezone=True)

ROLES = ("requester", "agent", "em", "lead")
PRIORITIES = ("P1", "P2", "P3", "P4")
STATUSES = ("new", "open", "pending", "escalated", "resolved", "closed")
ACTIVE_STATUSES = ("new", "open", "pending", "escalated")
WORKABLE_STATUSES = ("new", "open", "pending")  # SLA clock running, not yet escalated
REGIONS = {
    "ME": "Middle East",
    "IN": "India",
    "EU": "Europe",
    "APAC": "Asia Pacific",
    "AM": "Americas",
}


class Base(DeclarativeBase):
    pass


class Agency(Base):
    __tablename__ = "agencies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100))
    country: Mapped[str] = mapped_column(String(2))
    region: Mapped[str] = mapped_column(String(8))
    tier: Mapped[str] = mapped_column(String(10), default="silver", server_default="silver")  # platinum | gold | silver


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role in ('requester','agent','em','lead')", name="users_role_ck"),
        CheckConstraint("role <> 'requester' or agency_id is not null", name="users_requester_agency_ck"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("agencies.id"))
    password_hash: Mapped[str] = mapped_column(String(300))
    # Staff routing attributes (ignored for requesters)
    regions: Mapped[list[str]] = mapped_column(ARRAY(String(8)), default=list, server_default="{}")
    priority_skills: Mapped[list[str]] = mapped_column(ARRAY(String(4)), default=list, server_default="{}")
    capacity: Mapped[int] = mapped_column(Integer, default=8)
    shift_start_hour: Mapped[int] = mapped_column(Integer, default=0)  # UTC
    shift_end_hour: Mapped[int] = mapped_column(Integer, default=24)  # UTC, 24 = end of day
    available: Mapped[bool] = mapped_column(default=True)
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(8)), default=lambda: ["en"], server_default="{en}")

    agency: Mapped[Agency | None] = relationship()


class Booking(Base):
    """Mock of the TBO Booking API, keyed by TBOH."""

    __tablename__ = "bookings"

    tboh: Mapped[str] = mapped_column(String(20), primary_key=True)
    group_ref: Mapped[str | None] = mapped_column(String(20), index=True)  # rooms booked as one group (wedding, MICE)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    hotel_name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100))
    supplier_name: Mapped[str] = mapped_column(String(200))
    check_in: Mapped[datetime] = mapped_column(TS)
    lcd: Mapped[datetime | None] = mapped_column(TS)
    hotel_tz: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="confirmed")
    amount: Mapped[float | None] = mapped_column(Float)  # booking value (money at stake)
    currency: Mapped[str | None] = mapped_column(String(3))
    nights: Mapped[int | None] = mapped_column(Integer)
    # Refund after a cancellation, as the booking system reports it (self-service tracker).
    refund_status: Mapped[str | None] = mapped_column(String(20))  # requested | with_supplier | approved | credited
    refund_amount: Mapped[float | None] = mapped_column(Float)
    refund_eta: Mapped[datetime | None] = mapped_column(TS)
    refund_requested_at: Mapped[datetime | None] = mapped_column(TS)
    refund_with_supplier_at: Mapped[datetime | None] = mapped_column(TS)
    refund_approved_at: Mapped[datetime | None] = mapped_column(TS)
    refund_credited_at: Mapped[datetime | None] = mapped_column(TS)


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint("priority in ('P1','P2','P3','P4')", name="tickets_priority_ck"),
        CheckConstraint(
            "status in ('new','open','pending','escalated','resolved','closed')", name="tickets_status_ck"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, Identity(start=1001), primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    requester_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)

    # Travel context (enriched from the booking when a TBOH is given)
    tboh: Mapped[str | None] = mapped_column(String(20), index=True)
    hotel_name: Mapped[str | None] = mapped_column(String(200))
    supplier_name: Mapped[str | None] = mapped_column(String(200))
    check_in: Mapped[datetime | None] = mapped_column(TS)
    lcd: Mapped[datetime | None] = mapped_column(TS)
    hotel_tz: Mapped[str | None] = mapped_column(String(64))
    booking_amount: Mapped[float | None] = mapped_column(Float)  # copied from the booking at creation
    booking_currency: Mapped[str | None] = mapped_column(String(3))
    language: Mapped[str | None] = mapped_column(String(8))  # detected at intake (ISO 639-1)
    translation: Mapped[dict | None] = mapped_column(JSONB)  # English title/description when not in English
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"), index=True)
    region: Mapped[str] = mapped_column(String(8))

    priority: Mapped[str] = mapped_column(String(2), default="P3")
    intent: Mapped[str | None] = mapped_column(String(40), index=True)
    intent_confidence: Mapped[float | None] = mapped_column(Float)
    intent_source: Mapped[str | None] = mapped_column(String(12))  # manual | auto | auto_low | agent
    themes: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list, server_default="{}")

    status: Mapped[str] = mapped_column(String(12), default="new", index=True)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    routing_score: Mapped[float | None] = mapped_column(Float)
    routing_reason: Mapped[str | None] = mapped_column(Text)

    sla_due_at: Mapped[datetime | None] = mapped_column(TS, index=True)
    sla_basis: Mapped[str | None] = mapped_column(String(120))
    # Pending pauses the priority clock (never the travel anchors).
    sla_paused_at: Mapped[datetime | None] = mapped_column(TS)  # set while pending
    sla_paused_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # earlier pauses
    sla_paused: Mapped[bool] = mapped_column(default=False, server_default="false")  # clock stopped right now
    pending_on: Mapped[str | None] = mapped_column(String(10))  # while pending: agency | supplier | team
    escalated_at: Mapped[datetime | None] = mapped_column(TS)
    escalation_reason: Mapped[str | None] = mapped_column(Text)
    escalated_from_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), onupdate=func.now(), index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(TS)
    first_assigned_at: Mapped[datetime | None] = mapped_column(TS)  # for "time to owner"
    channel: Mapped[str] = mapped_column(String(10), default="portal", server_default="portal")  # portal | email | api
    # How the complaint was read (ai.triage.Triage as JSON): source, intent, summary, booking numbers... Staff only.
    triage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Set with a portal ticket and cleared once it is linked, has its deadline and is routed; the monitor finishes stale ones.
    setup_since: Mapped[datetime | None] = mapped_column(TS)
    # Set while a portal ticket waits for its background reading; the monitor finishes stale ones.
    reading_since: Mapped[datetime | None] = mapped_column(TS)

    agency: Mapped[Agency] = relationship()
    requester: Mapped[User | None] = relationship(foreign_keys=[requester_id])
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id])

    def note_owner(self, at: datetime) -> None:
        """Record the first time anyone owned this ticket (pilot KPI: time to owner)."""
        if self.assignee_id is not None and self.first_assigned_at is None:
            self.first_assigned_at = at


class TicketLink(Base):
    """Undirected edge in the case graph. Stored once per pair with a_id < b_id."""

    __tablename__ = "ticket_links"
    __table_args__ = (
        UniqueConstraint("a_id", "b_id", name="ticket_links_pair_uq"),
        CheckConstraint("a_id < b_id", name="ticket_links_order_ck"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    a_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    b_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # tboh | group | intent | manual
    status: Mapped[str] = mapped_column(String(12))  # auto | suggested | confirmed | dismissed
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class TimelineEvent(Base):
    __tablename__ = "timeline_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    actor_label: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(30))
    summary: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    public: Mapped[bool] = mapped_column(default=False)  # visible to the agency (requester)?


class Comment(Base):
    __tablename__ = "comments"
    __table_args__ = (CheckConstraint("visibility in ('external','internal')", name="comments_visibility_ck"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    author_label: Mapped[str] = mapped_column(String(200))
    visibility: Mapped[str] = mapped_column(String(10))
    body: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(8))
    # Inbound: the English for the agent. Outbound: the agent's English, the body is the agency's language.
    translation: Mapped[str | None] = mapped_column(Text)
    translation_language: Mapped[str | None] = mapped_column(String(8))
    translation_status: Mapped[str | None] = mapped_column(String(8))  # done | failed | sent
    # Written by OpsDesk rather than a person: "auto_status" answers an agency's request for an update.
    source: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    # Staff @mentioned in an internal note (user ids); always empty on agency-visible replies.
    mentions: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list, server_default="{}")


# --- Side conversations (Journey C, Problem 3) ---


class SideThread(Base):
    """A conversation with suppliers, hotels or other parties, attached to a ticket.

    Recipients belong to the thread, not to the ticket's owner or group, so a
    transfer or escalation never changes who receives the next message.
    """

    __tablename__ = "side_threads"
    __table_args__ = (CheckConstraint("status in ('open','closed')", name="side_threads_status_ck"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="open", server_default="open")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())

    participants: Mapped[list["SideThreadParticipant"]] = relationship(
        order_by="SideThreadParticipant.id", cascade="all, delete-orphan"
    )
    messages: Mapped[list["SideThreadMessage"]] = relationship(
        order_by="(SideThreadMessage.at, SideThreadMessage.id)", cascade="all, delete-orphan"
    )


class SideThreadParticipant(Base):
    __tablename__ = "side_thread_participants"
    __table_args__ = (UniqueConstraint("thread_id", "email", name="side_thread_participants_email_uq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("side_threads.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # supplier | hotel | agency | internal
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200))
    # Supplier portal (magic link): bumping the version withdraws every link given out so far.
    portal_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    portal_link_at: Mapped[datetime | None] = mapped_column(TS)
    portal_seen_at: Mapped[datetime | None] = mapped_column(TS)


class SideThreadMessage(Base):
    __tablename__ = "side_thread_messages"
    __table_args__ = (CheckConstraint("direction in ('outbound','inbound')", name="side_thread_messages_dir_ck"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("side_threads.id", ondelete="CASCADE"), index=True)
    direction: Mapped[str] = mapped_column(String(10), default="outbound", server_default="outbound")
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    author_label: Mapped[str] = mapped_column(String(200))
    from_email: Mapped[str | None] = mapped_column(String(200))
    # Snapshot of who an outbound message was delivered to (mock outbox).
    recipients: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list, server_default="[]")
    body: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    via: Mapped[str | None] = mapped_column(String(10))  # "portal" when the recipient answered by magic link


class Contact(Base):
    """Directory of supplier, hotel and TBO desk contacts (mock)."""

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))  # supplier | hotel | internal
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    supplier_name: Mapped[str | None] = mapped_column(String(200), index=True)
    hotel_name: Mapped[str | None] = mapped_column(String(200), index=True)
    region: Mapped[str | None] = mapped_column(String(8))
    # Escalation ladder: 1 = first desk (reservations, front office), 2 = duty desk, 3 = account or general manager.
    level: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class BacklogItem(Base):
    """A product-backlog item raised from an insight theme (mock product tracker, ref OPS-<id>)."""

    __tablename__ = "backlog_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    theme: Mapped[str] = mapped_column(String(60), index=True)
    title: Mapped[str] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(Text, default="")
    ticket_count: Mapped[int] = mapped_column(Integer, default=0)
    sample_ticket_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list, server_default="{}")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by_label: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())

    @property
    def ref(self) -> str:
        return f"OPS-{self.id}"


class RoutingConfig(Base):
    """Routing weights an ops lead can tune (single row, id = 1). Normalised to sum to 1."""

    __tablename__ = "routing_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    region: Mapped[float] = mapped_column(Float)
    skill: Mapped[float] = mapped_column(Float)
    load: Mapped[float] = mapped_column(Float)
    owner: Mapped[float] = mapped_column(Float)
    updated_by_label: Mapped[str] = mapped_column(String(200), default="default")
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class IdempotencyKey(Base):
    """A client-chosen key per write, so a retried or double-submitted request never acts twice."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("user_id", "key", name="idempotency_keys_user_key_uq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("agencies.id"))
    key: Mapped[str] = mapped_column(String(100))
    scope: Mapped[str] = mapped_column(String(60))
    request_hash: Mapped[str] = mapped_column(String(64))
    ref_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)


class PilotSettings(Base):
    """Targets and baseline for the pilot go/no-go gate (single row, id = 1)."""

    __tablename__ = "pilot_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    link_target: Mapped[float] = mapped_column(Float, default=0.6)
    owner_minutes_target: Mapped[float] = mapped_column(Float, default=5.0)
    breach_baseline: Mapped[float] = mapped_column(Float, default=0.21)
    baseline_note: Mapped[str] = mapped_column(String(300), default="Illustrative. Replace with the week-1 Zendesk measurement.")
    updated_by_label: Mapped[str] = mapped_column(String(200), default="default")
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Automation(Base):
    """Kill switch: one row per automation that acts on tickets without a human."""

    __tablename__ = "automations"

    key: Mapped[str] = mapped_column(String(30), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    reason: Mapped[str] = mapped_column(String(300), default="")
    updated_by_label: Mapped[str] = mapped_column(String(200), default="default")
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class AutomationChange(Base):
    """Audit trail of every kill-switch change."""

    __tablename__ = "automation_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(30), index=True)
    enabled: Mapped[bool]
    reason: Mapped[str] = mapped_column(String(300), default="")
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    actor_label: Mapped[str] = mapped_column(String(200))
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)


class InboundEmail(Base):
    """Every email that reached the support mailbox, and what intake did with it."""

    __tablename__ = "inbound_emails"
    __table_args__ = (
        CheckConstraint(
            "status in ('ticket_created','appended','duplicate','unmatched','held','reading','converted')",
            name="inbound_emails_status_ck",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[str] = mapped_column(String(300), unique=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(300))
    from_email: Mapped[str] = mapped_column(String(200))
    from_name: Mapped[str] = mapped_column(String(200), default="")
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(String(300), default="")
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("agencies.id"))
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id", ondelete="SET NULL"))
    triage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # how it was read (see Ticket.triage)
    # The steps intake took, for the Inbox flow: [{key, state, label, value, detail}]
    trace: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list, server_default="[]")


class OutboundEmail(Base):
    """An email the desk sends: a staff reply emailed to the agency (outbox, sent by workers.py).

    Written in the same transaction as the reply, so a reply is never lost or queued twice;
    the outbox job sends it later with no transaction open.
    """

    __tablename__ = "outbound_emails"
    __table_args__ = (
        CheckConstraint(
            "status in ('queued','sending','sent','failed','off')", name="outbound_emails_status_ck"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    comment_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="CASCADE"), unique=True)
    to_email: Mapped[str] = mapped_column(String(200))
    to_name: Mapped[str] = mapped_column(String(200), default="")
    sent_to: Mapped[str | None] = mapped_column(String(200))  # differs from to_email in redirect mode
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    message_id: Mapped[str] = mapped_column(String(300), unique=True)
    in_reply_to: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    claimed_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(TS)


class ArchivedTicket(Base):
    """Index of a closed ticket moved to the archive (platform/archive.py): the full record is in its month's file."""

    __tablename__ = "archived_tickets"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)  # the ticket's own number
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    tboh: Mapped[str | None] = mapped_column(String(20), index=True)
    intent: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime | None] = mapped_column(TS)
    resolved_at: Mapped[datetime | None] = mapped_column(TS)
    month: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM of resolution: names the file
    archived_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class LearnedReplyDismissal(Base):
    """A learned-reply shape the lead dismissed or approved: it is not proposed again."""

    __tablename__ = "learned_reply_dismissals"

    fingerprint: Mapped[str] = mapped_column(String(16), primary_key=True)
    by_label: Mapped[str] = mapped_column(String(200))
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class ReplyTemplate(Base):
    """A saved reply staff insert and edit before sending; {fields} are filled from the ticket."""

    __tablename__ = "reply_templates"
    __table_args__ = (CheckConstraint("channel in ('agency','supplier')", name="reply_templates_channel_ck"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    body: Mapped[str] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(String(40))  # suggested first on tickets with this intent
    channel: Mapped[str] = mapped_column(String(10), default="agency")  # agency reply | supplier side thread
    active: Mapped[bool] = mapped_column(default=True)
    updated_by_label: Mapped[str] = mapped_column(String(200), default="OpsDesk")
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class LlmCall(Base):
    """One call to the LLM provider: what it was for, what it cost, and whether its answer was used."""

    __tablename__ = "llm_calls"
    __table_args__ = (
        CheckConstraint(
            "outcome in ('ok','invalid','error','timeout','budget')", name="llm_calls_outcome_ck"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # triage | draft | embed
    model: Mapped[str] = mapped_column(String(120))
    prompt_version: Mapped[str] = mapped_column(String(20), default="")
    outcome: Mapped[str] = mapped_column(String(10))
    error: Mapped[str] = mapped_column(String(300), default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)


ALERT_KINDS = (
    "assigned", "agency_reply", "sla_at_risk", "sla_breached", "escalated", "mention", "reminder", "supplier_reply", "low_csat",
    "handover", "promise_due", "promise_broken", "arrival_risk", "supplier_silent",
)


class Notification(Base):
    """An in-app alert for one staff member (the bell). Only its owner can read it (RLS on app.user_id).

    Written in the same transaction as what caused it, so a rolled-back change never alerts.
    ``dedupe_key`` stops time-based alerts (SLA at risk) from repeating on every sweep.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(
            "kind in ('assigned','agency_reply','sla_at_risk','sla_breached','escalated','mention','reminder','supplier_reply','low_csat','handover','promise_due','promise_broken','arrival_risk','supplier_silent')",
            name="notifications_kind_ck",
        ),
        UniqueConstraint("user_id", "dedupe_key", name="notifications_user_dedupe_uq"),
        # Inserts must never read the new row back: the read policy only shows you your own alerts,
        # and alerts are usually written while someone else is signed in.
        {"implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"))
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(String(300))
    actor_label: Mapped[str] = mapped_column(String(200), default="OpsDesk")
    dedupe_key: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(TS)


class Reminder(Base):
    """A staff member's "remind me" on a ticket. Personal: only its owner sees it (RLS on app.user_id).

    It never hides the ticket or pauses its SLA. When due, the reminder job turns it into an
    alert and a timeline entry, in one transaction (platform/reminders.py).
    """

    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint("status in ('pending','fired','cancelled')", name="reminders_status_ck"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"))
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    due_at: Mapped[datetime] = mapped_column(TS)
    note: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(10), default="pending")
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    fired_at: Mapped[datetime | None] = mapped_column(TS)


class TemplateUse(Base):
    """One time a staff member inserted a template into a reply box. Ranks suggestions by habit.

    Picking is the signal, not sending: the reply may be edited heavily or abandoned. Staff only.
    """

    __tablename__ = "template_uses"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("reply_templates.id", ondelete="CASCADE"), index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"))
    intent: Mapped[str | None] = mapped_column(String(40), index=True)  # the ticket's intent when it was used
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)


class ProactiveSignal(Base):
    """A booking problem OpsDesk spotted itself, and the case it opened (one per booking and rule)."""

    __tablename__ = "proactive_signals"
    __table_args__ = (UniqueConstraint("tboh", "rule", name="proactive_signals_tboh_rule_uq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tboh: Mapped[str] = mapped_column(String(20))
    rule: Mapped[str] = mapped_column(String(40))
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("tickets.id", ondelete="SET NULL"))
    detected_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class Incident(Base):
    """A disruption that hits several agencies at once (one hotel or supplier), owned by one Escalation Manager."""

    __tablename__ = "incidents"
    __table_args__ = (CheckConstraint("status in ('open','resolved')", name="incidents_status_ck"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10))  # hotel | supplier
    key: Mapped[str] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(10), default="open")
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    region: Mapped[str | None] = mapped_column(String(8))
    created_by_label: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(TS)
    resolution: Mapped[str | None] = mapped_column(Text)

    owner: Mapped["User | None"] = relationship(foreign_keys=[owner_id])


class IncidentUpdate(Base):
    """One message sent to every agency affected by an incident."""

    __tablename__ = "incident_updates"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    body: Mapped[str] = mapped_column(Text)
    actor_label: Mapped[str] = mapped_column(String(200))
    tickets: Mapped[int] = mapped_column(Integer, default=0)
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class TrackerLookup(Base):
    """An agency (or its traveller, through a shared link) checked a booking's status itself."""

    __tablename__ = "tracker_lookups"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    tboh: Mapped[str] = mapped_column(String(20), index=True)
    source: Mapped[str] = mapped_column(String(12))  # portal | new_ticket | link
    at: Mapped[datetime] = mapped_column(TS, server_default=func.now())



class ApiKey(Base):
    """A partner API key: acts as the agency, stored only as a hash."""

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))  # who created it; the key acts with their role
    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(20))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(TS)
    revoked_at: Mapped[datetime | None] = mapped_column(TS)


class WebhookSubscription(Base):
    __tablename__ = "webhook_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    secret: Mapped[str] = mapped_column(String(100))
    events: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=lambda: ["*"])
    active: Mapped[bool] = mapped_column(default=True)
    created_by_label: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"
    __table_args__ = (CheckConstraint("status in ('queued','sent','failed')", name="webhook_deliveries_status_ck"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    subscription_id: Mapped[int] = mapped_column(ForeignKey("webhook_subscriptions.id", ondelete="CASCADE"), index=True)
    event: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(TS, server_default=func.now(), index=True)
    last_status_code: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    delivered_at: Mapped[datetime | None] = mapped_column(TS)


class WebhookReceipt(Base):
    """Demo only: what the built-in test receiver got, and whether the signature checked out."""

    __tablename__ = "webhook_receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    subscription_id: Mapped[int] = mapped_column(Integer)
    event: Mapped[str] = mapped_column(String(40))
    body: Mapped[dict] = mapped_column(JSONB)
    signature_ok: Mapped[bool] = mapped_column()
    received_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())



class Survey(Base):
    """Satisfaction (1-5), effort (1-5) and "is it solved?" for one resolved ticket."""

    __tablename__ = "surveys"
    __table_args__ = (
        UniqueConstraint("ticket_id", name="surveys_ticket_uq"),
        CheckConstraint("csat between 1 and 5 and effort between 1 and 5", name="surveys_scores_ck"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"))
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)  # who resolved it
    csat: Mapped[int | None] = mapped_column(Integer)
    effort: Mapped[int | None] = mapped_column(Integer)
    solved: Mapped[bool | None] = mapped_column()
    comment: Mapped[str | None] = mapped_column(Text)
    via: Mapped[str | None] = mapped_column(String(10))  # portal | link
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    asked_at: Mapped[datetime | None] = mapped_column(TS)  # emailed a link
    answered_at: Mapped[datetime | None] = mapped_column(TS, index=True)



class Holiday(Base):
    """A public holiday for one region: P3 and P4 targets skip it."""

    __tablename__ = "holidays"
    __table_args__ = (UniqueConstraint("region", "day", name="holidays_region_day_uq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    region: Mapped[str] = mapped_column(String(8), index=True)
    day: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(100))



class Handover(Base):
    """One shift handover: who handed what to whom, and the brief as it was then. Staff only."""

    __tablename__ = "handovers"

    id: Mapped[int] = mapped_column(primary_key=True)
    from_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    by_label: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    brief: Mapped[dict] = mapped_column(JSONB)
    summary: Mapped[str | None] = mapped_column(Text)  # the AI or edited summary, if any
    note: Mapped[str | None] = mapped_column(Text)
    tickets: Mapped[int] = mapped_column(Integer, default=0)
    reassigned: Mapped[bool] = mapped_column(default=False)



class Playbook(Base):
    """The steps that resolve one kind of problem (one intent). Staff only."""

    __tablename__ = "playbooks"
    __table_args__ = (UniqueConstraint("intent", name="playbooks_intent_uq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    intent: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(default=True)
    updated_by_label: Mapped[str] = mapped_column(String(200), default="OpsDesk")
    updated_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())

    steps: Mapped[list["PlaybookStep"]] = relationship(order_by="PlaybookStep.position", cascade="all, delete-orphan")


class PlaybookStep(Base):
    __tablename__ = "playbook_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    playbook_id: Mapped[int] = mapped_column(ForeignKey("playbooks.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(String(300))
    required: Mapped[bool] = mapped_column(default=True)
    action: Mapped[dict | None] = mapped_column(JSONB)  # {"type": "template"|"reminder"|"status", ...}


class TicketPlaybookStep(Base):
    """A playbook step done on one ticket."""

    __tablename__ = "ticket_playbook_steps"
    __table_args__ = (UniqueConstraint("ticket_id", "step_id", name="ticket_playbook_steps_uq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    step_id: Mapped[int] = mapped_column(ForeignKey("playbook_steps.id", ondelete="CASCADE"), index=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"))
    done_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    done_by_label: Mapped[str] = mapped_column(String(200))



class Promise(Base):
    """A time commitment made to an agency in a reply ("within 2 working days")."""

    __tablename__ = "promises"
    __table_args__ = (CheckConstraint("status in ('open','kept','broken','withdrawn')", name="promises_status_ck"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    comment_id: Mapped[int | None] = mapped_column(ForeignKey("comments.id", ondelete="SET NULL"))
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)  # who is alerted
    made_by_label: Mapped[str] = mapped_column(String(200))
    phrase: Mapped[str] = mapped_column(String(120))
    sentence: Mapped[str] = mapped_column(String(300))
    due_at: Mapped[datetime] = mapped_column(TS, index=True)
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    warned_at: Mapped[datetime | None] = mapped_column(TS)
    closed_at: Mapped[datetime | None] = mapped_column(TS)



class Reconfirmation(Base):
    """A hotel asked to reconfirm a booking before the guest arrives (arrival radar). Staff only."""

    __tablename__ = "reconfirmations"
    __table_args__ = (
        CheckConstraint("status in ('requested','confirmed','problem','no_answer')", name="reconfirmations_status_ck"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tboh: Mapped[str] = mapped_column(String(20), index=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    recipient_name: Mapped[str] = mapped_column(String(200))
    recipient_email: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="requested")
    requested_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())
    requested_by_label: Mapped[str] = mapped_column(String(200))
    answered_at: Mapped[datetime | None] = mapped_column(TS)
    confirmation_number: Mapped[str | None] = mapped_column(String(60))
    note: Mapped[str | None] = mapped_column(Text)



class InventoryHotel(Base):
    """Mock of TBO's availability: hotels per city with stars, position, rate and rooms left."""

    __tablename__ = "inventory_hotels"
    __table_args__ = (UniqueConstraint("city", "name", name="inventory_hotels_city_name_uq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    city: Mapped[str] = mapped_column(String(100), index=True)
    name: Mapped[str] = mapped_column(String(200))
    stars: Mapped[int] = mapped_column(Integer)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    supplier_name: Mapped[str] = mapped_column(String(200))
    nightly_rate: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3))
    rooms_left: Mapped[int] = mapped_column(Integer, default=0)


class Rebooking(Base):
    """A Plan B room: held, confirmed (a new booking) or released. Staff only."""

    __tablename__ = "rebookings"
    __table_args__ = (CheckConstraint("status in ('held','confirmed','released')", name="rebookings_status_ck"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    original_tboh: Mapped[str] = mapped_column(String(20))
    inventory_hotel_id: Mapped[int] = mapped_column(ForeignKey("inventory_hotels.id"))
    hotel_name: Mapped[str] = mapped_column(String(200))
    stars: Mapped[int] = mapped_column(Integer)
    distance_km: Mapped[float] = mapped_column(Float)
    nights: Mapped[int] = mapped_column(Integer)
    total_in_booking: Mapped[float] = mapped_column(Float)
    difference: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3))
    liability: Mapped[str] = mapped_column(String(10))  # supplier | agency
    status: Mapped[str] = mapped_column(String(10), default="held", index=True)
    hold_expires_at: Mapped[datetime] = mapped_column(TS)
    held_by_label: Mapped[str] = mapped_column(String(200))
    new_tboh: Mapped[str | None] = mapped_column(String(20))
    claim_amount: Mapped[float | None] = mapped_column(Float)  # what TBO claims back from the supplier
    created_at: Mapped[datetime] = mapped_column(TS, server_default=func.now())


@event.listens_for(Ticket, "before_insert")
def _ticket_language(_mapper: Any, _conn: Any, t: Ticket) -> None:
    if t.language is None:
        t.language = detect_language(f"{t.title}\n{t.description}")


@event.listens_for(Comment, "before_insert")
def _comment_language(_mapper: Any, _conn: Any, c: Comment) -> None:
    if c.language is None:
        c.language = detect_language(c.body)


@event.listens_for(Ticket.status, "set")
def _pending_pauses_the_clock(t: Ticket, value: str, old: Any, _initiator: Any) -> None:
    """Entering or leaving Pending starts or ends a pause; the deadline is redone before the flush."""
    if old in (None, NO_VALUE, NEVER_SET) or old == value:
        return
    now = utcnow_for_events()
    if value == "pending":
        t.sla_paused_at = now
    elif old == "pending" and t.sla_paused_at is not None:
        from app.tickets.sla import credited  # a supplier or team wait counts only up to its limit

        t.sla_paused_seconds = (t.sla_paused_seconds or 0) + int(credited(now - t.sla_paused_at, t.pending_on, t.priority).total_seconds())
        t.sla_paused_at = None
        t.pending_on = None
    else:
        return
    t.__dict__["_sla_recalc"] = True


def utcnow_for_events() -> datetime:
    return datetime.now(UTC)
