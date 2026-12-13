"""Outbound email (mail/outbox.py) against the real test database, with a fake SMTP server.

Nothing here talks to a real mail server. Each run adds a few Skyline Travels email
tickets to the test database (see conftest.py). Skipped when the database is down.
"""

import smtplib
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.ai import llm
from app.config import Settings, get_settings
from app.db.models import InboundEmail, OutboundEmail, Ticket, TimelineEvent
from app.db.session import SYSTEM, RlsContext, session_for, utcnow
from app.mail import intake, outbox
from app.main import app
from tests.fake_llm import TIMEOUT, FakeLLM

AGENCY_EMAIL = "ops@skyline.demo"
AGENT = "agent07@opsdesk.demo"


@pytest.fixture(autouse=True)
def _db():
    try:
        with session_for(SYSTEM) as db:
            db.execute(text("SELECT 1"))
            if db.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": AGENCY_EMAIL}) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)  # not entered: no lifespan, so the outbox job doesn't run on its own


def settings(**kw) -> Settings:  # noqa: ANN003
    base = {
        "mail_send_mode": "live", "smtp_host": "smtp.test", "smtp_user": "desk@opsdesk.test",
        "smtp_password": "x", "smtp_from": "", "mail_redirect_to": "",
    }
    return get_settings().model_copy(update={**base, **kw})


class FakeSmtp:
    """Stands in for smtp_connect: records what would be sent, or fails."""

    def __init__(self, fail: Exception | None = None, connect_fail: Exception | None = None, delay: float = 0) -> None:
        self.sent: list[tuple[EmailMessage, str]] = []
        self.fail, self.connect_fail, self.delay = fail, connect_fail, delay
        self.lock = threading.Lock()

    def __call__(self, _s: Settings):  # noqa: ANN204
        @contextmanager
        def cm() -> Iterator:
            if self.connect_fail:
                raise self.connect_fail

            def send(msg: EmailMessage, to: str) -> None:
                time.sleep(self.delay)
                if self.fail:
                    raise self.fail
                with self.lock:
                    self.sent.append((msg, to))

            yield send

        return cm()

    def ids(self) -> list[str]:
        return [m["Message-ID"] for m, _ in self.sent]


def _auth(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _email_ticket() -> tuple[int, str]:
    """A fresh email ticket from Skyline. Returns (ticket id, the inbound Message-ID)."""
    mid = f"<{uuid.uuid4()}@test.skyline.demo>"
    with llm.use_backend(FakeLLM([TIMEOUT])):  # the classifier reads it; no real LLM call
        out = intake.receive(intake.EmailIn(
            message_id=mid, from_email=AGENCY_EMAIL, from_name="Farah",
            subject=f"Question {uuid.uuid4().hex[:6]}", body="Can you confirm the hotel has our rooming list?",
        ))
    assert out["ticket_id"] is not None, out
    return out["ticket_id"], mid


def _reply(client: TestClient, ticket_id: int, who: str = AGENT, visibility: str = "external") -> dict:
    r = client.post(f"/api/tickets/{ticket_id}/comments", json={"body": "We have asked the hotel and will confirm.", "visibility": visibility},
                    headers=_auth(client, who))
    assert r.status_code == 201, r.text
    return r.json()


def _rows(ticket_id: int) -> list[OutboundEmail]:
    with session_for(SYSTEM) as db:
        return list(db.scalars(select(OutboundEmail).where(OutboundEmail.ticket_id == ticket_id).order_by(OutboundEmail.id)).all())


def _queued_row(**over) -> OutboundEmail:  # noqa: ANN003
    """An email ticket with one queued reply, made through the API path."""
    tid, _ = _email_ticket()
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, tid)
        from app.db.models import Comment

        c = Comment(agency_id=t.agency_id, ticket_id=t.id, author_label="Test agent", visibility="external", body="Reply", created_at=utcnow())
        db.add(c)
        db.flush()
        row = outbox.queue_reply(db, t, c, settings())
        for k, v in over.items():
            setattr(row, k, v)
        db.commit()
        return row


# --- queueing ---


def test_staff_reply_on_an_email_ticket_is_queued_with_threading(client, monkeypatch):
    monkeypatch.setattr(outbox, "get_settings", lambda: settings())
    tid, inbound_mid = _email_ticket()
    out = _reply(client, tid)
    [row] = _rows(tid)
    assert row.status == "queued" and row.to_email == AGENCY_EMAIL and row.in_reply_to == inbound_mid
    assert row.subject.startswith(f"Re: [OpsDesk #{tid}]")
    assert out["comments"][-1]["email"]["status"] == "queued"  # staff see the delivery line


def test_only_staff_external_replies_on_emailed_tickets_are_queued(client, monkeypatch):
    monkeypatch.setattr(outbox, "get_settings", lambda: settings())
    tid, _ = _email_ticket()
    _reply(client, tid, visibility="internal")
    agency_view = _reply(client, tid, who=AGENCY_EMAIL)
    assert _rows(tid) == []
    assert all(c.get("email") is None for c in agency_view["comments"])

    portal = client.post("/api/tickets", json={"title": "Portal question", "description": "Is breakfast included in our booking?"},
                         headers=_auth(client, AGENCY_EMAIL))
    assert portal.status_code == 201
    _reply(client, portal.json()["id"])
    assert _rows(portal.json()["id"]) == []  # the agency never emailed about it


def test_queue_reply_itself_refuses_internal_notes_and_our_own_address():
    tid, _ = _email_ticket()
    from app.db.models import Comment

    with session_for(SYSTEM) as db:
        t = db.get(Ticket, tid)
        note = Comment(agency_id=t.agency_id, ticket_id=t.id, author_label="A", visibility="internal", body="x", created_at=utcnow())
        reply = Comment(agency_id=t.agency_id, ticket_id=t.id, author_label="A", visibility="external", body="x", created_at=utcnow())
        db.add_all([note, reply])
        db.flush()
        assert outbox.queue_reply(db, t, note, settings()) is None
        assert outbox.queue_reply(db, t, reply, settings(smtp_from=AGENCY_EMAIL)) is None  # never email ourselves
        db.rollback()


def test_with_sending_off_the_reply_is_marked_not_emailed(client, monkeypatch):
    monkeypatch.setattr(outbox, "get_settings", lambda: settings(mail_send_mode="off"))
    tid, _ = _email_ticket()
    out = _reply(client, tid)
    [row] = _rows(tid)
    assert row.status == "off" and out["comments"][-1]["email"]["last_error"] == "email sending is off"


def test_agencies_cannot_read_the_outbox():
    row = _queued_row()
    with session_for(RlsContext("requester", row.agency_id)) as db:
        assert db.scalar(select(OutboundEmail).where(OutboundEmail.id == row.id)) is None


# --- composing ---


def test_compose_sets_threading_headers_and_footer():
    row = _queued_row()
    msg, to = outbox.compose(row, settings())
    assert to == AGENCY_EMAIL and msg["In-Reply-To"] == row.in_reply_to == msg["References"]
    assert msg["Message-ID"] == row.message_id and "[OpsDesk #" in msg["Subject"]
    assert f"ticket #{row.ticket_id}" in msg.get_content()


def test_redirect_mode_never_uses_the_real_recipient():
    row = _queued_row()
    msg, to = outbox.compose(row, settings(mail_send_mode="redirect", mail_redirect_to="test-inbox@opsdesk.test"))
    assert to == "test-inbox@opsdesk.test" and AGENCY_EMAIL not in msg["To"]
    assert msg["X-OpsDesk-Original-To"] == AGENCY_EMAIL and "Test redirect" in msg.get_content()


def test_a_title_with_line_breaks_cannot_inject_headers():
    tid, _ = _email_ticket()
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, tid)
        t.title = "Hello\r\nBcc: victim@example.com"
        assert "\n" not in outbox.subject_for(t) and "\r" not in outbox.subject_for(t)
        db.rollback()


# --- sending ---


def test_send_marks_sent_and_notes_the_timeline():
    row = _queued_row()
    fake = FakeSmtp()
    outbox.send_due(settings(), connect=fake)
    assert row.message_id in fake.ids()
    with session_for(SYSTEM) as db:
        r = db.get(OutboundEmail, row.id)
        events = db.scalars(select(TimelineEvent.summary).where(TimelineEvent.ticket_id == row.ticket_id, TimelineEvent.kind == "email")).all()
    assert r.status == "sent" and r.sent_to == AGENCY_EMAIL and r.attempts == 1
    assert events == [f"Reply emailed to {AGENCY_EMAIL}"]


def test_redirect_send_records_the_test_address():
    row = _queued_row()
    fake = FakeSmtp()
    outbox.send_due(settings(mail_send_mode="redirect", mail_redirect_to="test-inbox@opsdesk.test"), connect=fake)
    assert ("test-inbox@opsdesk.test") in [to for m, to in fake.sent if m["Message-ID"] == row.message_id]
    with session_for(SYSTEM) as db:
        assert db.get(OutboundEmail, row.id).sent_to == "test-inbox@opsdesk.test"


def test_a_failure_is_retried_later_then_given_up():
    row = _queued_row()
    now = utcnow()
    bad = FakeSmtp(fail=smtplib.SMTPRecipientsRefused({AGENCY_EMAIL: (550, b"mailbox unavailable")}))
    outbox.send_due(settings(), connect=bad, now=now)
    with session_for(SYSTEM) as db:
        r = db.get(OutboundEmail, row.id)
    assert r.status == "queued" and r.attempts == 1 and "SMTPRecipientsRefused" in r.last_error
    assert r.next_attempt_at > now  # waits before the next try

    outbox.send_due(settings(), connect=bad, now=now + timedelta(seconds=30))
    with session_for(SYSTEM) as db:
        assert db.get(OutboundEmail, row.id).attempts == 1  # not due yet

    t = now
    for _ in range(outbox.MAX_ATTEMPTS):
        t += timedelta(hours=2)
        outbox.send_due(settings(), connect=bad, now=t)
    with session_for(SYSTEM) as db:
        r = db.get(OutboundEmail, row.id)
        events = db.scalars(select(TimelineEvent.summary).where(TimelineEvent.ticket_id == row.ticket_id, TimelineEvent.kind == "email")).all()
    assert r.status == "failed" and r.attempts == outbox.MAX_ATTEMPTS
    assert len(events) == 1 and "failed after 5 tries" in events[0]


def test_a_connection_failure_counts_as_a_failed_try():
    row = _queued_row()
    outbox.send_due(settings(), connect=FakeSmtp(connect_fail=smtplib.SMTPAuthenticationError(535, b"bad credentials")))
    with session_for(SYSTEM) as db:
        r = db.get(OutboundEmail, row.id)
    assert r.status == "queued" and r.attempts == 1 and "SMTPAuthenticationError" in r.last_error


def test_without_smtp_settings_emails_wait_and_say_why():
    row = _queued_row()
    fake = FakeSmtp()
    outbox.send_due(settings(smtp_host=""), connect=fake)
    assert fake.sent == []
    with session_for(SYSTEM) as db:
        r = db.get(OutboundEmail, row.id)
    assert r.status == "queued" and r.attempts == 0 and r.last_error == "SMTP is not set up"


def test_switching_sending_off_marks_waiting_emails_not_sent():
    row = _queued_row()
    outbox.send_due(settings(mail_send_mode="off"), connect=FakeSmtp())
    with session_for(SYSTEM) as db:
        assert db.get(OutboundEmail, row.id).status == "off"


def test_two_workers_never_send_the_same_email_twice():
    rows = [_queued_row() for _ in range(3)]
    fake = FakeSmtp(delay=0.05)
    workers = [threading.Thread(target=outbox.send_due, args=(settings(), fake)) for _ in range(2)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    sent = fake.ids()
    for r in rows:
        assert sent.count(r.message_id) == 1


def test_a_stale_sending_row_is_picked_up_again():
    row = _queued_row(status="sending", claimed_at=utcnow() - outbox.SENDING_STALE - timedelta(minutes=1), attempts=1)
    fake = FakeSmtp()
    outbox.send_due(settings(), connect=fake)
    assert row.message_id in fake.ids()


# --- the agency's answer threads back ---


def test_an_answer_to_our_email_joins_the_ticket():
    row = _queued_row()
    outbox.send_due(settings(), connect=FakeSmtp())
    with llm.use_backend(FakeLLM([TIMEOUT])):
        out = intake.receive(intake.EmailIn(
            message_id=f"<{uuid.uuid4()}@test.skyline.demo>", from_email=AGENCY_EMAIL, from_name="Farah",
            subject="Thanks", body="Great, thank you.", in_reply_to=row.message_id,
        ))
    assert out["status"] == "appended" and out["ticket_id"] == row.ticket_id
    with session_for(SYSTEM) as db:
        assert db.get(InboundEmail, out["id"]).ticket_id == row.ticket_id
