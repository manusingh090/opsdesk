"""Reply templates: filling fields (no database), then the API and access rules on the test database."""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db.models import ReplyTemplate, Ticket
from app.db.session import SYSTEM, RlsContext, session_for
from app.tickets import templates
from app.tickets.templates import render

AGENT = "agent07@opsdesk.demo"
LEAD_ROLE_EMAIL_SQL = "SELECT email FROM users WHERE role = :r ORDER BY id LIMIT 1"
AGENCY = "ops@skyline.demo"


# --- filling fields (pure) ---


def test_known_fields_are_filled_and_missing_ones_marked():
    out = render("Hi {requester}, booking {tboh} at {hotel}. {agent}", {"requester": "Farah", "tboh": "4471882", "hotel": None, "agent": "Aisha"})
    assert out.text == "Hi Farah, booking 4471882 at [hotel]. Aisha"
    assert out.missing == ["hotel"]


def test_unknown_fields_are_left_as_typed_and_values_are_not_refilled():
    out = render("{greeting} {hotel}", {"hotel": "{agent} Palace", "agent": "X"})
    assert out.text == "{greeting} {agent} Palace"  # one pass: a value is never treated as a template
    assert out.missing == []


def test_dates_use_the_hotel_time_zone():
    when = datetime(2026, 12, 14, 20, 30, tzinfo=UTC)
    assert templates._when(when, "Asia/Dubai", with_time=True) == "15 Dec 2026, 00:30 hotel time"
    assert templates._when(when, "Not/AZone", with_time=False) == "14 Dec 2026"
    assert templates._when(None, "Asia/Dubai", with_time=False) is None


# --- API and access, on the test database ---


@pytest.fixture(autouse=True)
def _db(request):
    if request.function.__name__.startswith(("test_known", "test_unknown", "test_dates")):  # no database needed
        return
    try:
        with session_for(SYSTEM) as db:
            db.execute(text("SELECT 1"))
            if db.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": AGENCY}) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app_())


def app_():
    from app.main import app

    return app


def _auth(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _email_for(role: str) -> str:
    with session_for(SYSTEM) as db:
        return db.scalar(text(LEAD_ROLE_EMAIL_SQL), {"r": role})


def _ticket_with_booking() -> Ticket:
    with session_for(SYSTEM) as db:
        t = db.scalar(select(Ticket).where(Ticket.tboh.is_not(None), Ticket.hotel_name.is_not(None)).order_by(Ticket.id).limit(1))
        assert t is not None
        return t


def _new(client: TestClient, **body) -> dict:  # noqa: ANN003
    payload = {"name": f"Test {uuid.uuid4().hex[:6]}", "body": "Booking {tboh} at {hotel}, {agent}", **body}
    r = client.post("/api/templates", json=payload, headers=_auth(client, _email_for("lead")))
    assert r.status_code == 201, r.text
    return r.json()


def test_starters_exist_once():
    with session_for(SYSTEM) as db:
        assert db.scalar(select(ReplyTemplate).limit(1)) is not None
        assert templates.ensure_starters(db) == 0  # never added twice
        db.rollback()


def test_ticket_templates_are_filled_for_the_agent(client):
    t = _ticket_with_booking()
    made = _new(client)
    r = client.get(f"/api/tickets/{t.id}/templates", headers=_auth(client, AGENT))
    assert r.status_code == 200, r.text
    mine = next(x for x in r.json()["templates"] if x["id"] == made["id"])
    assert mine["text"] == f"Booking {t.tboh} at {t.hotel_name}, Aisha Khan"
    assert mine["missing"] == []


def test_suggested_templates_come_first_and_channels_are_separate(client):
    t = _ticket_with_booking()
    other = "refund_delay" if t.intent != "refund_delay" else "payment_issue"
    match = _new(client, intent=t.intent) if t.intent else None
    _new(client, intent=other)
    supplier = _new(client, channel="supplier")
    items = client.get(f"/api/tickets/{t.id}/templates", headers=_auth(client, AGENT)).json()["templates"]
    flags = [x["suggested"] for x in items]
    assert flags == sorted(flags, reverse=True)  # every suggested one before the rest
    if match:
        assert next(x for x in items if x["id"] == match["id"])["suggested"] is True
    assert supplier["id"] not in [x["id"] for x in items]
    sup = client.get(f"/api/tickets/{t.id}/templates?channel=supplier", headers=_auth(client, AGENT)).json()["templates"]
    assert supplier["id"] in [x["id"] for x in sup]


def test_retired_templates_are_not_offered(client):
    t = _ticket_with_booking()
    made = _new(client)
    r = client.patch(f"/api/templates/{made['id']}", json={"active": False}, headers=_auth(client, _email_for("em")))
    assert r.status_code == 200 and r.json()["active"] is False
    items = client.get(f"/api/tickets/{t.id}/templates", headers=_auth(client, AGENT)).json()["templates"]
    assert made["id"] not in [x["id"] for x in items]


def test_only_leads_and_ems_can_change_templates(client):
    made = _new(client)
    agent = _auth(client, AGENT)
    assert client.post("/api/templates", json={"name": "x", "body": "y"}, headers=agent).status_code == 403
    assert client.patch(f"/api/templates/{made['id']}", json={"name": "z"}, headers=agent).status_code == 403


def test_agencies_cannot_see_templates(client):
    t = _ticket_with_booking()
    agency = _auth(client, AGENCY)
    assert client.get("/api/templates", headers=agency).status_code == 403
    assert client.get(f"/api/tickets/{t.id}/templates", headers=agency).status_code == 403
    with session_for(RlsContext("requester", t.agency_id)) as db:
        assert db.scalar(select(ReplyTemplate).limit(1)) is None  # row-level security too


def test_bad_input_is_refused(client):
    lead = _auth(client, _email_for("lead"))
    assert client.post("/api/templates", json={"name": "x", "body": "y", "intent": "not_an_intent"}, headers=lead).status_code == 422
    assert client.post("/api/templates", json={"name": "   ", "body": "y"}, headers=lead).status_code == 422
    made = _new(client, intent="refund_delay")
    r = client.patch(f"/api/templates/{made['id']}", json={"intent": None, "name": None}, headers=lead)
    assert r.status_code == 200 and r.json()["intent"] is None and r.json()["name"] == made["name"]


def test_picked_templates_rank_first_and_the_top_one_is_flagged(client):
    t = _ticket_with_booking()
    agent = _auth(client, AGENT)
    a = _new(client, intent=t.intent)
    b = _new(client, intent=t.intent)
    for _ in range(3):  # b picked more often than any other template for this intent in this run
        assert client.post(f"/api/tickets/{t.id}/templates/{b['id']}/use", headers=agent).status_code == 204
    items = client.get(f"/api/tickets/{t.id}/templates", headers=agent).json()["templates"]
    ids = [x["id"] for x in items]
    assert ids.index(b["id"]) < ids.index(a["id"])
    mine = next(x for x in items if x["id"] == b["id"])
    assert mine["uses"] >= 3
    assert [x["top"] for x in items].count(True) == 1 and items[0]["top"] is True
    flags = [x["suggested"] for x in items]
    assert flags == sorted(flags, reverse=True)  # use never lifts a template above an intent match


def test_using_a_template_needs_staff_and_an_active_template(client):
    t = _ticket_with_booking()
    made = _new(client)
    assert client.post(f"/api/tickets/{t.id}/templates/{made['id']}/use", headers=_auth(client, AGENCY)).status_code == 403
    client.patch(f"/api/templates/{made['id']}", json={"active": False}, headers=_auth(client, _email_for("lead")))
    assert client.post(f"/api/tickets/{t.id}/templates/{made['id']}/use", headers=_auth(client, AGENT)).status_code == 404
