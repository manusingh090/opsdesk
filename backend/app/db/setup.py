"""Schema setup: tables, the least-privilege app role, grants and row-level security.

Runs as the owner on every API start; every statement is idempotent.
"""

import logging

from sqlalchemy import make_url, text

from app.config import get_settings
from app.db.models import Base
from app.db.session import admin_engine

log = logging.getLogger(__name__)

_FUNCTIONS = [
    """
    CREATE OR REPLACE FUNCTION app_is_staff() RETURNS boolean LANGUAGE sql STABLE AS $$
      SELECT coalesce(current_setting('app.role', true), '') IN ('agent', 'em', 'lead', 'system')
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_agency() RETURNS integer LANGUAGE sql STABLE AS $$
      SELECT nullif(current_setting('app.agency_id', true), '')::integer
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_user() RETURNS integer LANGUAGE sql STABLE AS $$
      SELECT nullif(current_setting('app.user_id', true), '')::integer
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_is_system() RETURNS boolean LANGUAGE sql STABLE AS $$
      SELECT coalesce(current_setting('app.role', true), '') = 'system'
    $$
    """,
]

# table -> USING expression. With no WITH CHECK clause, Postgres applies USING to writes too,
# so a requester can neither read nor write another agency's rows.
_POLICIES: dict[str, str] = {
    "agencies": "app_is_staff() OR id = app_agency()",
    "users": "app_is_staff() OR agency_id = app_agency() OR agency_id IS NULL",
    "bookings": "app_is_staff() OR agency_id = app_agency()",
    "tracker_lookups": "app_is_staff() OR agency_id = app_agency()",
    "api_keys": "app_is_staff() OR agency_id = app_agency()",
    "surveys": "app_is_staff() OR agency_id = app_agency()",
    "handovers": "app_is_staff()",
    "promises": "app_is_staff()",
    "reconfirmations": "app_is_staff()",
    "rebookings": "app_is_staff()",
    "playbooks": "app_is_staff()",
    "playbook_steps": "app_is_staff()",
    "ticket_playbook_steps": "app_is_staff()",
    "webhook_subscriptions": "app_is_staff() OR agency_id = app_agency()",
    "webhook_deliveries": "app_is_staff() OR agency_id = app_agency()",
    "webhook_receipts": "app_is_staff() OR agency_id = app_agency()",
    "tickets": "app_is_staff() OR agency_id = app_agency()",
    "ticket_links": "app_is_staff() OR agency_id = app_agency()",
    # Agencies only see public timeline events and external replies, never internal notes.
    "timeline_events": "app_is_staff() OR (agency_id = app_agency() AND public)",
    "comments": "app_is_staff() OR (agency_id = app_agency() AND visibility = 'external')",
    # Supplier side conversations are internal to TBO ops.
    "side_threads": "app_is_staff()",
    "side_thread_participants": "app_is_staff()",
    "side_thread_messages": "app_is_staff()",
    "contacts": "app_is_staff()",
    "backlog_items": "app_is_staff()",
    "routing_config": "app_is_staff()",
    "pilot_settings": "app_is_staff()",
    "idempotency_keys": "app_is_staff() OR agency_id = app_agency()",
    "automations": "app_is_staff()",
    "automation_changes": "app_is_staff()",
    "inbound_emails": "app_is_staff()",
    "llm_calls": "app_is_staff()",
    "proactive_signals": "app_is_staff()",
    # An agency may read an incident only through its own tickets in it (to show its title).
    "incidents": "app_is_staff() OR EXISTS (SELECT 1 FROM tickets t WHERE t.incident_id = incidents.id AND t.agency_id = app_agency())",
    "incident_updates": "app_is_staff()",
    # Recipients and delivery errors are internal; agencies see the reply itself in the portal.
    "outbound_emails": "app_is_staff()",
    "reply_templates": "app_is_staff()",
    "learned_reply_dismissals": "app_is_staff()",
    "archived_tickets": "app_is_staff() OR agency_id = app_agency()",
    "template_uses": "app_is_staff()",
}

# Alerts and reminders belong to one person, so they get two policies instead of one USING expression:
# - read, change, delete: only your own (or background jobs running as system);
# - insert: anyone allowed to act on the ticket, because what causes an alert is often
#   someone else's action (a lead assigning you a ticket, an agency replying). Inserts must
#   not use RETURNING, which Postgres checks against the read policy (see platform/alerts.py).
_PERSONAL_POLICIES: dict[str, tuple[str, str]] = {
    "notifications": ("user_id = app_user() OR app_is_system()", "app_is_staff() OR agency_id = app_agency()"),
    # A reminder is set by its owner for themselves; only the reminder job (system) acts for others.
    "reminders": ("user_id = app_user() OR app_is_system()", "app_is_system() OR (app_is_staff() AND user_id = app_user())"),
}

# Additive, idempotent changes for databases created before a column existed.
# (create_all only creates missing tables, never missing columns.)
_MIGRATIONS = [
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS nights integer",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS sla_paused_at timestamptz",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS sla_paused_seconds integer NOT NULL DEFAULT 0",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS sla_paused boolean NOT NULL DEFAULT false",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS pending_on varchar(10)",
    "ALTER TABLE side_thread_participants ADD COLUMN IF NOT EXISTS portal_version integer NOT NULL DEFAULT 0",
    "ALTER TABLE side_thread_participants ADD COLUMN IF NOT EXISTS portal_link_at timestamptz",
    "ALTER TABLE side_thread_participants ADD COLUMN IF NOT EXISTS portal_seen_at timestamptz",
    "ALTER TABLE side_thread_messages ADD COLUMN IF NOT EXISTS via varchar(10)",
    "ALTER TABLE contacts ADD COLUMN IF NOT EXISTS level integer NOT NULL DEFAULT 1",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS group_ref varchar(20)",
    "CREATE INDEX IF NOT EXISTS ix_bookings_group_ref ON bookings (group_ref)",
    "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS notifications_kind_ck",
    "ALTER TABLE notifications ADD CONSTRAINT notifications_kind_ck CHECK (kind in ('assigned','agency_reply','sla_at_risk','sla_breached','escalated','mention','reminder','supplier_reply','low_csat','handover','promise_due','promise_broken','arrival_risk','supplier_silent'))",
    "ALTER TABLE agencies ADD COLUMN IF NOT EXISTS tier varchar(10) NOT NULL DEFAULT 'silver'",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS languages varchar(8)[] NOT NULL DEFAULT '{en}'",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS language varchar(8)",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS translation jsonb",
    "ALTER TABLE comments ADD COLUMN IF NOT EXISTS language varchar(8)",
    "ALTER TABLE comments ADD COLUMN IF NOT EXISTS translation text",
    "ALTER TABLE comments ADD COLUMN IF NOT EXISTS translation_language varchar(8)",
    "ALTER TABLE comments ADD COLUMN IF NOT EXISTS translation_status varchar(8)",
    "ALTER TABLE comments ADD COLUMN IF NOT EXISTS source varchar(20)",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS refund_status varchar(20)",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS refund_amount double precision",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS refund_eta timestamptz",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS refund_requested_at timestamptz",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS refund_with_supplier_at timestamptz",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS refund_approved_at timestamptz",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS refund_credited_at timestamptz",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS incident_id integer REFERENCES incidents(id) ON DELETE SET NULL",
    "CREATE INDEX IF NOT EXISTS ix_tickets_incident_id ON tickets (incident_id)",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS amount double precision",
    "ALTER TABLE bookings ADD COLUMN IF NOT EXISTS currency varchar(3)",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS booking_amount double precision",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS booking_currency varchar(3)",
    "ALTER TABLE side_threads ADD COLUMN IF NOT EXISTS status varchar(10) NOT NULL DEFAULT 'open'",
    "ALTER TABLE side_threads ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now()",
    "ALTER TABLE side_thread_messages ADD COLUMN IF NOT EXISTS direction varchar(10) NOT NULL DEFAULT 'outbound'",
    "ALTER TABLE side_thread_messages ADD COLUMN IF NOT EXISTS author_id integer REFERENCES users(id)",
    "ALTER TABLE side_thread_messages ADD COLUMN IF NOT EXISTS from_email varchar(200)",
    "ALTER TABLE side_thread_messages ADD COLUMN IF NOT EXISTS recipients jsonb NOT NULL DEFAULT '[]'",
    "CREATE UNIQUE INDEX IF NOT EXISTS side_thread_participants_email_uq ON side_thread_participants (thread_id, email)",
    "CREATE INDEX IF NOT EXISTS ix_tickets_created_at ON tickets (created_at)",
    "CREATE INDEX IF NOT EXISTS ix_tickets_updated_at ON tickets (updated_at)",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS first_assigned_at timestamptz",
    "CREATE INDEX IF NOT EXISTS ix_tickets_agency_tboh ON tickets (agency_id, tboh)",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS channel varchar(10) NOT NULL DEFAULT 'portal'",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS triage jsonb",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS reading_since timestamptz",
    "CREATE INDEX IF NOT EXISTS tickets_reading_since_idx ON tickets (reading_since) WHERE reading_since IS NOT NULL",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS setup_since timestamptz",
    "CREATE INDEX IF NOT EXISTS tickets_setup_since_idx ON tickets (setup_since) WHERE setup_since IS NOT NULL",
    # Tickets left without a deadline before setup_since existed: the monitor finishes them too.
    "UPDATE tickets SET setup_since = created_at WHERE sla_due_at IS NULL AND setup_since IS NULL AND status IN ('new','open','pending')",
    "ALTER TABLE inbound_emails ADD COLUMN IF NOT EXISTS triage jsonb",
    "ALTER TABLE inbound_emails ADD COLUMN IF NOT EXISTS trace jsonb NOT NULL DEFAULT '[]'",
    # 'reading': stored and committed, being read before it is decided (see intake._process)
    "ALTER TABLE inbound_emails DROP CONSTRAINT IF EXISTS inbound_emails_status_ck",
    "ALTER TABLE inbound_emails ADD CONSTRAINT inbound_emails_status_ck CHECK (status in "
    "('ticket_created','appended','duplicate','unmatched','held','reading','converted'))",
    "CREATE INDEX IF NOT EXISTS outbound_emails_due_idx ON outbound_emails (next_attempt_at) WHERE status = 'queued'",
    "CREATE INDEX IF NOT EXISTS notifications_user_created_idx ON notifications (user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS notifications_created_idx ON notifications (created_at)",
    "ALTER TABLE comments ADD COLUMN IF NOT EXISTS mentions integer[] NOT NULL DEFAULT '{}'",
    # Similar tickets (ai/similar.py): not mapped in the ORM; read and written with plain SQL.
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS embedding vector(1536)",
    "ALTER TABLE tickets ADD COLUMN IF NOT EXISTS embed_tried_at timestamptz",
    "CREATE INDEX IF NOT EXISTS tickets_embedding_idx ON tickets USING hnsw (embedding vector_cosine_ops)",
    "CREATE INDEX IF NOT EXISTS reminders_due_idx ON reminders (due_at) WHERE status = 'pending'",
    "CREATE INDEX IF NOT EXISTS reminders_user_pending_idx ON reminders (user_id, ticket_id) WHERE status = 'pending'",
    "CREATE INDEX IF NOT EXISTS notifications_unread_idx ON notifications (user_id) WHERE read_at IS NULL",
]


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def setup_database() -> None:
    s = get_settings()
    app_user = s.db_app_user  # validated against ^[a-z_][a-z0-9_]*$ in Settings
    engine = admin_engine()

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))  # tickets.embedding (similar tickets)
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": app_user}).scalar()
        verb = "ALTER" if exists else "CREATE"
        conn.execute(
            text(
                f'{verb} ROLE "{app_user}" WITH LOGIN NOSUPERUSER NOBYPASSRLS '
                f"PASSWORD {_quote_literal(s.db_app_password)}"
            )
        )

    Base.metadata.create_all(engine)

    with engine.begin() as conn:
        for stmt in _MIGRATIONS:
            conn.execute(text(stmt))
        for fn in _FUNCTIONS:
            conn.execute(text(fn))
        db_name = make_url(str(engine.url)).database
        conn.execute(text(f'GRANT CONNECT ON DATABASE "{db_name}" TO "{app_user}"'))
        conn.execute(text(f'GRANT USAGE ON SCHEMA public TO "{app_user}"'))
        conn.execute(text(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{app_user}"'))
        conn.execute(text(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{app_user}"'))
        for table, using in _POLICIES.items():
            conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            conn.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
            conn.execute(text(f"DROP POLICY IF EXISTS agency_isolation ON {table}"))
            conn.execute(text(f"CREATE POLICY agency_isolation ON {table} USING ({using})"))
        for table, (own, insert) in _PERSONAL_POLICIES.items():
            conn.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            conn.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
            conn.execute(text(f"DROP POLICY IF EXISTS own_rows ON {table}"))
            conn.execute(text(f"DROP POLICY IF EXISTS insert_for_ticket ON {table}"))
            conn.execute(text(f"CREATE POLICY own_rows ON {table} USING ({own})"))
            conn.execute(text(f"CREATE POLICY insert_for_ticket ON {table} FOR INSERT WITH CHECK ({insert})"))
    log.info("schema ready; RLS enforced on %d tables", len(_POLICIES) + len(_PERSONAL_POLICIES))
