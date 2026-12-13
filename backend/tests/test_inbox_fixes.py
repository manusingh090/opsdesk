"""Inbox corrections after the fact: split an email off a ticket, join its ticket to another.

Runs on the test database with a fake LLM, so intake never reaches the real provider.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.ai import llm
from app.config import get_settings
from app.db.models import InboundEmail, Ticket, TicketLink, TimelineEvent
from app.db.session import SYSTEM, session_for
from app.mail import intake
from tests.fake_llm import FakeLLM
from tests.test_ai_triage import answer

SKYLINE = "ops@skyline.demo"
AGENT = "agent07@opsdesk.demo"


@pytest.fixture(autouse=True)
def _db():
    try:
        with session_for(SYSTEM) as db:
            if db.scalar(text("SELECT count(*) FROM bookings WHERE tboh = '4471882'")) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")


@pytest.fixture(scope="module")
def client() -> TestClient:
    from app.main import app

    return TestClient(app)


def _auth(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _send(subject: str, body: str, a) -> dict:  # noqa: ANN001
    with llm.use_backend(FakeLLM([a])):
        return intake.receive(
            intake.EmailIn(message_id=f"<{uuid.uuid4()}@test.skyline.demo>", from_email=SKYLINE, from_name="Farah", subject=subject, body=body)
        )


def _merged_pair() -> tuple[dict, dict]:
    with session_for(SYSTEM) as db:  # test database only: earlier runs leave open tickets this email would join
        db.execute(text(
            "UPDATE tickets SET status = 'resolved', resolved_at = now() WHERE tboh = '4471882' "
            "AND intent = 'special_request' AND status IN ('new','open','pending','escalated')"
        ))
        db.commit()
    tag = uuid.uuid4().hex[:6]
    a = answer(intent="special_request", booking_refs=["4471882"], summary=f"Wants a quiet room {tag}.")
    first = _send(f"Quiet room {tag}", f"For booking ref 4471882 please request a quiet room ({tag}).", a)
    second = _send(f"Quiet room again {tag}", f"Any news on the quiet room for 4471882? ({tag})", a)
    assert first["status"] == "ticket_created"
    assert second["status"] == "appended" and second["ticket_id"] == first["ticket_id"]
    return first, second


def test_split_gives_the_email_its_own_ticket(client):
    first, second = _merged_pair()
    r = client.post(f"/api/inbox/{second['id']}/split", headers=_auth(client, AGENT))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "converted" and out["ticket_id"] not in (None, first["ticket_id"])
    with session_for(SYSTEM) as db:
        notes = db.scalars(select(TimelineEvent.summary).where(TimelineEvent.ticket_id.in_([first["ticket_id"], out["ticket_id"]]), TimelineEvent.kind == "note")).all()
        row = db.get(InboundEmail, second["id"])
    assert any(f"#{out['ticket_id']}" in n for n in notes) and any("Split off" in n for n in notes)
    assert row.trace[-1]["key"] == "fix"
    # A second split of the same email is refused.
    assert client.post(f"/api/inbox/{second['id']}/split", headers=_auth(client, AGENT)).status_code == 409


def test_only_issue_merges_can_be_split(client):
    first, _ = _merged_pair()
    assert client.post(f"/api/inbox/{first['id']}/split", headers=_auth(client, AGENT)).status_code == 409


def test_join_links_the_new_ticket_to_the_chosen_one(client):
    first, second = _merged_pair()
    split = client.post(f"/api/inbox/{second['id']}/split", headers=_auth(client, AGENT)).json()
    r = client.post(f"/api/inbox/{second['id']}/join", json={"ticket_id": first["ticket_id"]}, headers=_auth(client, AGENT))
    assert r.status_code == 200, r.text
    lo, hi = sorted((first["ticket_id"], split["ticket_id"]))
    with session_for(SYSTEM) as db:
        link = db.scalar(select(TicketLink).where(TicketLink.a_id == lo, TicketLink.b_id == hi))
    assert link is not None and link.status == "confirmed"


def test_join_refuses_its_own_ticket_and_other_agencies(client):
    first, _ = _merged_pair()
    agent = _auth(client, AGENT)
    assert client.post(f"/api/inbox/{first['id']}/join", json={"ticket_id": first["ticket_id"]}, headers=agent).status_code == 409
    with session_for(SYSTEM) as db:
        mine = db.get(Ticket, first["ticket_id"])
        other = db.scalar(select(Ticket.id).where(Ticket.agency_id != mine.agency_id).limit(1))
    assert client.post(f"/api/inbox/{first['id']}/join", json={"ticket_id": other}, headers=agent).status_code == 409
    assert client.post(f"/api/inbox/{first['id']}/join", json={"ticket_id": 999999999}, headers=agent).status_code == 404


def test_agencies_cannot_correct(client):
    first, second = _merged_pair()
    agency = _auth(client, SKYLINE)
    assert client.post(f"/api/inbox/{second['id']}/split", headers=agency).status_code == 403
    assert client.post(f"/api/inbox/{first['id']}/join", json={"ticket_id": 1}, headers=agency).status_code == 403


def test_inbox_lists_the_reading_and_what_can_be_fixed(client):
    first, second = _merged_pair()
    emails = {e["id"]: e for e in client.get("/api/inbox?limit=200", headers=_auth(client, AGENT)).json()["emails"]}
    assert emails[second["id"]]["can_split"] is True and emails[second["id"]]["can_join"] is False
    assert emails[first["id"]]["can_join"] is True and emails[first["id"]]["can_split"] is False
    reading = emails[first["id"]]["reading"]
    assert reading["intent"] == "special_request" and "4471882" in reading["booking_refs"]
    assert "4471882" in (reading["booking"] or "")
