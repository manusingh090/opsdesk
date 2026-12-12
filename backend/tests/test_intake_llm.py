"""Email intake with the LLM (a fake) against the real database.

Runs against the separate test database (see conftest.py): each run adds a few emails
and tickets for Skyline Travels there. Skipped when the database is not reachable.
"""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.ai import llm
from app.db.models import Comment, InboundEmail, Ticket, TimelineEvent
from app.db.session import SYSTEM, session_for, utcnow
from app.mail import intake
from tests.fake_llm import TIMEOUT, FakeLLM
from tests.test_ai_triage import answer

SKYLINE = "ops@skyline.demo"


@pytest.fixture(autouse=True)
def _db():
    try:
        with session_for(SYSTEM) as db:
            db.execute(text("SELECT 1"))
            if db.scalar(text("SELECT count(*) FROM bookings WHERE tboh = '4471882'")) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")


def _send(subject: str, body: str) -> dict:
    return intake.receive(
        intake.EmailIn(message_id=f"<{uuid.uuid4()}@test.skyline.demo>", from_email=SKYLINE, from_name="Farah", subject=subject, body=body)
    )


class LockCheckingLLM(FakeLLM):
    """Fails the test if the email row is still locked by an open transaction while the LLM runs."""

    def chat(self, **kw):  # noqa: ANN003, ANN201
        with session_for(SYSTEM) as db:
            db.execute(text("SET LOCAL lock_timeout = '200ms'"))
            db.execute(text("SELECT id FROM inbound_emails WHERE status = 'held' FOR UPDATE"))
            db.rollback()
        return super().chat(**kw)


def test_llm_reads_the_email_outside_any_transaction():
    fake = LockCheckingLLM([answer(intent="special_request", booking_refs=["4471882"], summary="Wants early check-in.")])
    with llm.use_backend(fake):
        out = _send("Early check-in please", "Guest on booking ref 4471882 lands at 6am, can you ask for early check-in?")
    assert out["status"] in ("ticket_created", "appended")
    with session_for(SYSTEM) as db:
        row = db.get(InboundEmail, out["id"])
        t = db.get(Ticket, out["ticket_id"])
    assert row.triage["source"] == "llm" and [s["key"] for s in row.trace][:3] == ["sender", "read", "booking"]
    assert t.tboh == "4471882" and t.intent == "special_request"


def test_same_issue_email_joins_the_open_ticket():
    a = answer(intent="special_request", booking_refs=["4471882"], summary="Wants a sea view.")
    with llm.use_backend(FakeLLM([a, a])):
        first = _send("Sea view", "For booking ref 4471882 please request a sea view room.")
        second = _send("Sea view again", "Any news on the sea view request for 4471882?")
    assert second["status"] == "appended" and second["ticket_id"] == first["ticket_id"]


def test_timeout_still_creates_the_ticket_with_the_classifier():
    with llm.use_backend(FakeLLM([TIMEOUT])):
        out = _send("Double charge", "Our wallet was charged twice for one booking, please reverse it.")
    with session_for(SYSTEM) as db:
        row = db.get(InboundEmail, out["id"])
    assert out["ticket_id"] is not None
    assert row.triage["source"] == "classifier" and row.triage["fallback"] == "timeout"
    read_step = next(s for s in row.trace if s["key"] == "read")
    assert "timed out" in read_step["detail"]


def test_unknown_sender_is_not_sent_to_the_llm():
    fake = FakeLLM([answer()])
    with llm.use_backend(fake):
        out = intake.receive(
            intake.EmailIn(message_id=f"<{uuid.uuid4()}@nobody.example>", from_email="x@nobody.example", from_name="", subject="hi", body="refund")
        )
    assert out["status"] == "unmatched" and fake.calls == []


def _reading_email(body: str, received_at=None) -> int:
    """A stored email that nobody has decided yet, as if receive() stopped after step 1."""
    with session_for(SYSTEM) as db:
        row = InboundEmail(
            message_id=f"<{uuid.uuid4()}@test.skyline.demo>", from_email=SKYLINE, from_name="Farah",
            subject="Name change", body=body, status="reading", note="Reading the email",
            received_at=received_at or utcnow(),
        )
        db.add(row)
        db.commit()
        return row.id


class SlowLLM(FakeLLM):
    def chat(self, **kw):  # noqa: ANN003, ANN201
        time.sleep(0.3)  # both workers are now reading the same email at once
        return super().chat(**kw)


def test_two_workers_never_decide_one_email_twice():
    body = f"Please correct the guest name on booking ref 4471882. Case {uuid.uuid4()}"
    email_id = _reading_email(body)
    a = answer(intent="amendment_request", booking_refs=["4471882"], summary="Fix the guest name.")
    with llm.use_backend(SlowLLM([a, a])):
        with ThreadPoolExecutor(2) as pool:
            outs = list(pool.map(lambda _: intake._process(email_id), range(2)))
    assert outs[0]["ticket_id"] == outs[1]["ticket_id"] is not None
    with session_for(SYSTEM) as db:
        made = db.scalar(select(func.count()).select_from(Ticket).where(Ticket.description == body))
        appended = db.scalar(select(func.count()).select_from(Comment).where(Comment.body == body))
    assert made + appended == 1  # one ticket or one added comment, never both and never two


def test_abandoned_email_is_finished_later():
    body = f"Guest name is misspelt on booking ref 4471882. Case {uuid.uuid4()}"
    old = utcnow() - intake.READING_STALE - timedelta(seconds=5)
    stale_id, fresh_id = _reading_email(body, received_at=old), _reading_email(body + " (fresh)")
    with llm.use_backend(FakeLLM([answer(intent="amendment_request", booking_refs=["4471882"])])):
        intake.recover_stale()
    with session_for(SYSTEM) as db:
        stale, fresh = db.get(InboundEmail, stale_id), db.get(InboundEmail, fresh_id)
        assert stale.status in ("ticket_created", "appended")
        assert fresh.status == "reading"  # may still be in progress elsewhere: left alone
        fresh.status, fresh.note = "duplicate", "Test email, closed by the test"  # tidy up so later runs do not pick it up
        db.commit()


def test_email_naming_two_bookings_keeps_the_first_and_notes_the_second():
    with session_for(SYSTEM) as db:
        started = db.scalar(select(func.now()))
    with llm.use_backend(FakeLLM([answer(intent="amendment_request", booking_refs=["4471950", "4472301"])])):
        out = _send("Date change", "Please move TBOH 4471950 and TBOH 4472301 to 24 Dec.")
    with session_for(SYSTEM) as db:
        row = db.get(InboundEmail, out["id"])
        step = next(s for s in row.trace if s["key"] == "booking")
        assert step["value"] == "4471950" and step["detail"].endswith("also mentions 4472301")
        t = db.get(Ticket, out["ticket_id"])
        notes = db.scalars(select(TimelineEvent.summary).where(TimelineEvent.ticket_id == t.id, TimelineEvent.kind == "booking", TimelineEvent.at >= started)).all()
        assert any(n.startswith("Also mentions booking 4472301") for n in notes)
