"""Merging a duplicate ticket into the main one (tickets/merge.py, POST /api/tickets/{id}/merge)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db.models import Agency, Comment, SideThread, Ticket, TicketLink, TimelineEvent
from app.db.session import SYSTEM, session_for

AGENT = "agent07@opsdesk.demo"
AGENCY = "ops@skyline.demo"


@pytest.fixture(autouse=True)
def _db():
    try:
        with session_for(SYSTEM) as db:
            if db.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": AGENCY}) != 1:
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


def _tickets(n: int = 2, *, other_agency: bool = False, priority: str = "P3") -> list[int]:
    """Open tickets on one agency (the last on another agency when asked), with one agency message on the first."""
    with session_for(SYSTEM) as db:
        agencies = db.scalars(select(Agency).order_by(Agency.id).limit(2)).all()
        ids = []
        for i in range(n):
            agency = agencies[1] if other_agency and i == n - 1 else agencies[0]
            t = Ticket(agency_id=agency.id, title=f"Merge test {i}", description=f"Request {i}", region="EU", status="open", priority=priority if i == 0 else "P3")
            db.add(t)
            db.flush()
            ids.append(t.id)
        db.add(Comment(agency_id=agencies[0].id, ticket_id=ids[0], author_label="Farah", visibility="external", body="Any update on the refund?"))
        db.commit()
    return ids


def test_merge_closes_the_duplicate_and_copies_its_messages(client):
    dup, main = _tickets()
    r = client.post(f"/api/tickets/{dup}/merge", json={"into_id": main}, headers=_auth(client, AGENT))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "closed" and r.json()["merged_into"] == main
    with session_for(SYSTEM) as db:
        note = db.scalars(select(Comment).where(Comment.ticket_id == main)).one()
        assert note.visibility == "internal"
        assert f"Merged from #{dup}" in note.body and "Request 0" in note.body and "Any update on the refund?" in note.body
        assert db.scalar(select(Comment.id).where(Comment.ticket_id == dup)) is not None  # nothing deleted
        link = db.scalars(select(TicketLink).where(TicketLink.a_id == min(dup, main), TicketLink.b_id == max(dup, main))).one()
        assert link.status == "confirmed"
        public = db.scalars(select(TimelineEvent).where(TimelineEvent.ticket_id == dup, TimelineEvent.kind == "merged")).one()
        assert public.public and f"#{main}" in public.summary


def test_the_agency_sees_where_its_ticket_went(client):
    with session_for(SYSTEM) as db:
        agency_id = db.scalar(text("SELECT agency_id FROM users WHERE email = :e"), {"e": AGENCY})
        ids = []
        for i in range(2):
            t = Ticket(agency_id=agency_id, title=f"Agency merge {i}", description="x", region="EU", status="open")
            db.add(t)
            db.flush()
            ids.append(t.id)
        db.commit()
    dup, main = ids
    assert client.post(f"/api/tickets/{dup}/merge", json={"into_id": main}, headers=_auth(client, AGENT)).status_code == 200
    r = client.get(f"/api/tickets/{dup}", headers=_auth(client, AGENCY))
    assert r.status_code == 200, r.text
    assert r.json()["merged_into"] == main
    assert any(f"Merged into #{main}" in e["summary"] for e in r.json()["timeline"])
    assert not any(c["visibility"] == "internal" for c in client.get(f"/api/tickets/{main}", headers=_auth(client, AGENCY)).json()["comments"])


def test_merge_twice_or_into_a_closed_ticket_is_refused(client):
    dup, main = _tickets()
    h = _auth(client, AGENT)
    assert client.post(f"/api/tickets/{dup}/merge", json={"into_id": main}, headers=h).status_code == 200
    assert client.post(f"/api/tickets/{dup}/merge", json={"into_id": main}, headers=h).status_code == 409
    assert client.post(f"/api/tickets/{main}/merge", json={"into_id": dup}, headers=h).status_code == 409


def test_merge_refuses_itself_other_agencies_and_missing_tickets(client):
    a, b = _tickets(other_agency=True)
    h = _auth(client, AGENT)
    assert client.post(f"/api/tickets/{a}/merge", json={"into_id": a}, headers=h).status_code == 409
    r = client.post(f"/api/tickets/{a}/merge", json={"into_id": b}, headers=h)
    assert r.status_code == 409 and "different agencies" in r.json()["detail"]
    assert client.post(f"/api/tickets/{a}/merge", json={"into_id": 99_999_999}, headers=h).status_code == 404


def test_merge_waits_for_open_side_conversations(client):
    dup, main = _tickets()
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, dup)
        db.add(SideThread(agency_id=t.agency_id, ticket_id=dup, subject="Rate check", status="open"))
        db.commit()
    r = client.post(f"/api/tickets/{dup}/merge", json={"into_id": main}, headers=_auth(client, AGENT))
    assert r.status_code == 409 and "side conversation" in r.json()["detail"]


def test_a_more_urgent_duplicate_is_flagged_on_the_main_ticket(client):
    dup, main = _tickets(priority="P1")
    assert client.post(f"/api/tickets/{dup}/merge", json={"into_id": main}, headers=_auth(client, AGENT)).status_code == 200
    with session_for(SYSTEM) as db:
        notes = db.scalars(select(TimelineEvent.summary).where(TimelineEvent.ticket_id == main, TimelineEvent.kind == "note")).all()
    assert any("P1" in n for n in notes)


def test_agencies_cannot_merge(client):
    dup, main = _tickets()
    assert client.post(f"/api/tickets/{dup}/merge", json={"into_id": main}, headers=_auth(client, AGENCY)).status_code == 403
