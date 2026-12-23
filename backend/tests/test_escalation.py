"""The SLA monitor and tickets an Escalation Manager has returned (tickets/escalation.py).

Runs against the real test database; each test makes its own ticket. Skipped when it is down.
"""

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError

from app.db.models import Ticket, TimelineEvent, User
from app.db.session import SYSTEM, session_for, utcnow
from app.tickets import escalation

AGENCY = "ops@skyline.demo"
AISHA = "agent07@opsdesk.demo"
EM = "em.dubai@opsdesk.demo"


@pytest.fixture(autouse=True)
def _db(monkeypatch):
    try:
        with session_for(SYSTEM) as db:
            if db.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": AISHA}) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")
    monkeypatch.setattr(escalation.automations, "is_enabled", lambda _db, _key: True)  # whatever the test DB says


def _user(email: str) -> User:
    with session_for(SYSTEM) as db:
        return db.scalars(select(User).where(User.email == email)).one()


def _ticket(due_at: datetime) -> int:
    agency = _user(AGENCY)
    with session_for(SYSTEM) as db:
        t = Ticket(
            agency_id=agency.agency_id, requester_id=agency.id, title=f"Escalation test {uuid.uuid4().hex[:6]}",
            description="x", region="ME", priority="P3", status="open", assignee_id=_user(AISHA).id,
            created_at=utcnow() - timedelta(hours=30), sla_due_at=due_at, sla_basis="P3 target 24h",
        )
        db.add(t)
        db.commit()
        return t.id


def _get(ticket_id: int) -> Ticket:
    with session_for(SYSTEM) as db:
        return db.scalars(select(Ticket).where(Ticket.id == ticket_id)).one()


def _escalate_by_hand(ticket_id: int) -> None:
    with session_for(SYSTEM) as db:
        escalation.escalate(db, db.get_one(Ticket, ticket_id), reason="Hotel denies booking", actor_label="Aisha")
        db.commit()


def _return(ticket_id: int) -> None:
    with session_for(SYSTEM) as db:
        escalation.deescalate(db, db.get_one(Ticket, ticket_id), note="Agent to close out", actor_label="Layla", actor_id=_user(EM).id)
        db.commit()


def _escalations(ticket_id: int) -> int:
    with session_for(SYSTEM) as db:
        return db.scalar(
            select(func.count()).select_from(TimelineEvent)
            .where(TimelineEvent.ticket_id == ticket_id, TimelineEvent.kind == "escalated")
        ) or 0


def test_a_ticket_returned_after_its_breach_stays_with_the_agent():
    t = _ticket(due_at=utcnow() - timedelta(minutes=5))
    escalation.sweep_breaches()
    assert _get(t).status == "escalated"

    _return(t)
    escalation.sweep_breaches()
    escalation.sweep_breaches()
    after = _get(t)
    assert (after.status, after.assignee_id) == ("open", _user(AISHA).id)
    assert _escalations(t) == 1


def test_a_deadline_that_passed_while_the_em_had_the_ticket_does_not_send_it_back():
    t = _ticket(due_at=utcnow() + timedelta(hours=1))
    _escalate_by_hand(t)
    with session_for(SYSTEM) as db:  # an hour later: escalated before the deadline, returned after it
        now = utcnow()
        db.execute(update(Ticket).where(Ticket.id == t).values(
            escalated_at=now - timedelta(hours=1), sla_due_at=now - timedelta(minutes=5)))
        db.commit()

    _return(t)
    escalation.sweep_breaches()
    assert _get(t).status == "open"
    assert _escalations(t) == 1


def test_a_deadline_missed_after_the_return_escalates_again():
    t = _ticket(due_at=utcnow() + timedelta(hours=1))
    _escalate_by_hand(t)
    _return(t)
    with session_for(SYSTEM) as db:  # returned two hours ago, with a deadline that has passed since
        now = utcnow()
        db.execute(update(TimelineEvent).where(TimelineEvent.ticket_id == t, TimelineEvent.kind == "deescalated")
                   .values(at=now - timedelta(hours=2)))
        db.execute(update(Ticket).where(Ticket.id == t).values(sla_due_at=now - timedelta(minutes=5)))
        db.commit()

    escalation.sweep_breaches()
    assert _get(t).status == "escalated"
    assert _escalations(t) == 2
