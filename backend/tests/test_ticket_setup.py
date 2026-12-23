"""A portal ticket whose setup (links, deadline, owner) failed is finished later (tickets/pipeline.py).

Runs against the separate test database (see conftest.py). Skipped when it is down.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError

from app import workers
from app.api.routes.status import backlog
from app.config import get_settings
from app.db.models import Ticket, TimelineEvent, User
from app.db.session import SYSTEM, session_for, utcnow
from app.main import app
from app.tickets import pipeline, routing

REQUESTER = "ops@skyline.demo"
AISHA = "agent07@opsdesk.demo"
LEAD = "lead@opsdesk.demo"


@pytest.fixture(autouse=True)
def _db(monkeypatch):
    try:
        with session_for(SYSTEM) as db:
            if db.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": REQUESTER}) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")
    monkeypatch.setattr(pipeline.automations, "is_enabled", lambda _db, _key: True)  # whatever the test DB says


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)  # not entered: no lifespan, so no monitors run during the tests


def _auth(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _broken_create(client: TestClient, monkeypatch, key: str | None = None) -> dict:
    """Create a ticket while routing is broken, after the ticket itself has been saved."""
    def boom(*_a, **_kw):
        raise RuntimeError("database hiccup while routing")

    headers = _auth(client, REQUESTER) | ({"Idempotency-Key": key} if key else {})
    with monkeypatch.context() as m:
        m.setattr(routing, "route_ticket", boom)
        r = client.post("/api/tickets", json={"title": "Refund still missing", "description": "Where is our refund?"}, headers=headers)
    assert r.status_code == 201, r.text  # the ticket is saved, so the agency gets it, not an error page
    return r.json()


def _get(ticket_id: int) -> Ticket:
    with session_for(SYSTEM) as db:
        return db.scalars(select(Ticket).where(Ticket.id == ticket_id)).one()


def _age(ticket_id: int) -> None:
    """As if it was created five minutes ago: past the grace period the request itself gets."""
    with session_for(SYSTEM) as db:
        db.execute(update(Ticket).where(Ticket.id == ticket_id).values(setup_since=utcnow() - timedelta(minutes=5)))
        db.commit()


def _events(ticket_id: int, kind: str) -> int:
    with session_for(SYSTEM) as db:
        return db.scalar(
            select(func.count()).select_from(TimelineEvent).where(TimelineEvent.ticket_id == ticket_id, TimelineEvent.kind == kind)
        ) or 0


def test_a_ticket_whose_setup_failed_is_finished_and_read_by_the_monitor(client, monkeypatch):
    t = _broken_create(client, monkeypatch)["id"]
    stuck = _get(t)
    assert (stuck.sla_due_at, stuck.assignee_id) == (None, None) and stuck.setup_since is not None

    workers.ticket_setup_job()
    assert _get(t).sla_due_at is None  # too young: the request may still be working on it

    _age(t)
    assert backlog()["tickets_unfinished"] >= 1  # leads see it on the status panel
    workers.ticket_setup_job()
    done = _get(t)
    assert done.setup_since is None and done.sla_due_at is not None and done.routing_reason
    assert done.triage is not None and done.reading_since is None  # read as well
    assert (_events(t, "sla"), _events(t, "routed") + _events(t, "routing")) == (1, 1)


def test_a_retry_with_the_same_key_gets_the_same_ticket_which_still_gets_finished(client, monkeypatch):
    key = uuid.uuid4().hex
    t = _broken_create(client, monkeypatch, key)["id"]
    r = client.post("/api/tickets", json={"title": "Refund still missing", "description": "Where is our refund?"},
                    headers=_auth(client, REQUESTER) | {"Idempotency-Key": key})
    assert (r.status_code, r.json()["id"]) == (200, t)
    _age(t)
    workers.ticket_setup_job()
    assert _get(t).sla_due_at is not None


def test_what_staff_did_meanwhile_is_kept(client, monkeypatch):
    t = _broken_create(client, monkeypatch)["id"]
    with session_for(SYSTEM) as db:
        aisha = db.scalars(select(User).where(User.email == AISHA)).one()
    lead = _auth(client, LEAD)
    assert client.post(f"/api/tickets/{t}/assign", json={"assignee_id": aisha.id}, headers=lead).status_code == 200
    # A priority change sets a deadline, so a missing deadline alone would no longer show the ticket is unfinished.
    assert client.patch(f"/api/tickets/{t}", json={"priority": "P2", "intent": "refund_delay"}, headers=lead).status_code == 200

    _age(t)
    workers.ticket_setup_job()
    done = _get(t)
    assert done.setup_since is None and done.triage is not None
    assert (done.assignee_id, done.priority, done.intent, done.intent_source) == (aisha.id, "P2", "refund_delay", "agent")
    assert _events(t, "routed") == 0


def test_a_ticket_resolved_meanwhile_is_not_reopened(client, monkeypatch):
    t = _broken_create(client, monkeypatch)["id"]
    with session_for(SYSTEM) as db:
        db.execute(update(Ticket).where(Ticket.id == t).values(status="resolved", resolved_at=utcnow()))
        db.commit()
    _age(t)
    workers.ticket_setup_job()
    done = _get(t)
    assert (done.status, done.assignee_id, done.setup_since) == ("resolved", None, None)


def test_two_workers_set_a_ticket_up_once(client, monkeypatch):
    t = _broken_create(client, monkeypatch)["id"]
    _age(t)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: pipeline.recover_unfinished(), range(4)))
    assert _get(t).setup_since is None
    assert (_events(t, "sla"), _events(t, "routed") + _events(t, "routing")) == (1, 1)


def test_one_ticket_that_keeps_failing_does_not_block_the_others(client, monkeypatch):
    bad, good = (_broken_create(client, monkeypatch)["id"] for _ in range(2))
    _age(bad)
    _age(good)
    real = routing.route_ticket

    def fails_for_bad(db, ticket, case_ids, **kw):
        if ticket.id == bad:
            raise RuntimeError("still broken")
        return real(db, ticket, case_ids, **kw)

    with monkeypatch.context() as m:
        m.setattr(routing, "route_ticket", fails_for_bad)
        assert good in pipeline.recover_unfinished()
    assert _get(bad).setup_since is not None and _get(good).setup_since is None
    assert bad in pipeline.recover_unfinished()  # and it is retried


def test_a_normal_ticket_is_not_left_marked(client):
    r = client.post("/api/tickets", json={"title": "Invoice copy", "description": "Please send the invoice."}, headers=_auth(client, REQUESTER))
    assert r.status_code == 201, r.text
    t = _get(r.json()["id"])
    assert t.setup_since is None and t.sla_due_at is not None
