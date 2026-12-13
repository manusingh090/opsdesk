"""Morning briefing: the move suggestion (no database), then the API and cards on the test database."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db.models import Agency, Ticket
from app.db.session import SYSTEM, session_for
from app.reports.briefing import REPEAT_MIN, suggest_moves

AGENT = "agent07@opsdesk.demo"
AGENCY = "ops@skyline.demo"


# --- which tickets to move (pure) ---


def _t(i: int, p: str, status: str = "open", due: float | None = 100.0) -> dict:
    return {"id": i, "priority": p, "status": status, "due": due}


def test_moves_take_the_least_urgent_and_never_p1_or_escalated():
    tickets = [_t(1, "P1"), _t(2, "P3", due=50), _t(3, "P3", due=500), _t(4, "P2"), _t(5, "P4"), _t(6, "P3", "escalated")]
    assert [t["id"] for t in suggest_moves(tickets, over_by=2, room=5)] == [5, 3, 2]


def test_moves_are_limited_by_room_and_by_how_far_over():
    tickets = [_t(i, "P3") for i in range(10)]
    assert len(suggest_moves(tickets, over_by=0, room=5)) == 1  # at capacity: free one slot
    assert len(suggest_moves(tickets, over_by=5, room=2)) == 2  # the other agent has room for two
    assert len(suggest_moves(tickets, over_by=9, room=9)) == 3  # never more than three at once


# --- API, on the test database ---


@pytest.fixture(autouse=True)
def _db(request):
    if request.function.__name__.startswith("test_moves"):
        return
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


def _lead(client: TestClient) -> dict[str, str]:
    with session_for(SYSTEM) as db:
        email = db.scalar(text("SELECT email FROM users WHERE role = 'lead' ORDER BY id LIMIT 1"))
    return _auth(client, email)


def test_only_leads_and_ems_get_the_briefing(client):
    assert client.get("/api/briefing", headers=_auth(client, AGENT)).status_code == 403
    assert client.get("/api/briefing", headers=_auth(client, AGENCY)).status_code == 403
    r = client.get("/api/briefing", headers=_lead(client))
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["numbers"]) >= {"created", "resolved", "met_sla_rate", "first_reply_median_seconds", "past_sla_now"}
    assert all(c["level"] in ("urgent", "today", "week") for c in body["cards"])
    levels = [("urgent", "today", "week").index(c["level"]) for c in body["cards"]]
    assert levels == sorted(levels)  # most pressing first


def test_a_hotel_with_repeat_tickets_gets_a_card(client):
    hotel = f"Briefing Test Hotel {uuid.uuid4().hex[:6]}"
    with session_for(SYSTEM) as db:
        agency_id = db.scalar(select(Agency.id).order_by(Agency.id).limit(1))
        # Only the top three hotels get a card: beat the busiest one already in the test database.
        busiest = db.scalar(text(
            "SELECT coalesce(max(n), 0) FROM (SELECT count(*) AS n FROM tickets WHERE hotel_name IS NOT NULL "
            "AND created_at >= now() - interval '7 days' GROUP BY hotel_name) x"
        ))
        n = max(REPEAT_MIN, busiest + 1)
        for i in range(n):
            db.add(Ticket(agency_id=agency_id, title=f"Overbooked {i}", description="x", region="EU", hotel_name=hotel, intent="supplier_no_show"))
        db.commit()
    try:
        cards = client.get("/api/briefing", headers=_lead(client)).json()["cards"]
    finally:  # test database only: remove this test's tickets so later runs don't need ever more
        with session_for(SYSTEM) as db:
            db.execute(text("DELETE FROM tickets WHERE hotel_name = :h"), {"h": hotel})
            db.commit()
    card = next((c for c in cards if c["id"] == f"hotel:{hotel}"), None)
    assert card is not None and f"{n} tickets" in card["title"]
    assert 0 < len(card["tickets"]) <= 5 and card["moves"] == []
