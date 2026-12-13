"""@mentions in internal notes (api/routes/tickets.py) against the real test database.

Each test makes its own Skyline ticket and only looks at alerts on it. Skipped when the
database is down.
"""

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db.models import Comment, Notification, Ticket, User
from app.db.session import SYSTEM, session_for, utcnow
from app.main import app

AGENCY = "ops@skyline.demo"
AISHA = "agent07@opsdesk.demo"
PRIYA = "agent22@opsdesk.demo"
LEAD = "lead@opsdesk.demo"


@pytest.fixture(autouse=True)
def _db():
    try:
        with session_for(SYSTEM) as db:
            if db.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": AISHA}) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


_tokens: dict[str, dict[str, str]] = {}


def _auth(client: TestClient, email: str) -> dict[str, str]:
    if email not in _tokens:
        r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
        assert r.status_code == 200, r.text
        _tokens[email] = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return _tokens[email]


def _user(email: str) -> User:
    with session_for(SYSTEM) as db:
        u = db.scalar(select(User).where(User.email == email))
        assert u is not None
        return u


def _ticket() -> int:
    agency = _user(AGENCY)
    now = utcnow()
    with session_for(SYSTEM) as db:
        t = Ticket(
            agency_id=agency.agency_id, requester_id=agency.id, title=f"Mention test {uuid.uuid4().hex[:6]}",
            description="x", region="ME", priority="P3", status="open", assignee_id=_user(AISHA).id,
            created_at=now, sla_due_at=now + timedelta(hours=24), sla_basis="P3 target 24h",
        )
        db.add(t)
        db.commit()
        return t.id


def _note(client: TestClient, t: int, body: str, mentions: list[int], who: str = AISHA, visibility: str = "internal"):  # noqa: ANN202
    return client.post(
        f"/api/tickets/{t}/comments", json={"body": body, "visibility": visibility, "mentions": mentions}, headers=_auth(client, who)
    )


def _alerts(t: int) -> list[Notification]:
    with session_for(SYSTEM) as db:
        return list(db.scalars(select(Notification).where(Notification.ticket_id == t).order_by(Notification.user_id)))


def test_mentioned_staff_are_alerted_and_stored(client):
    t = _ticket()
    priya, lead, aisha = _user(PRIYA), _user(LEAD), _user(AISHA)
    body = f"@{priya.name} can you call the hotel? @{lead.name} FYI. @{aisha.name} (me)"
    r = _note(client, t, body, [lead.id, priya.id, priya.id, aisha.id])
    assert r.status_code == 201, r.text
    note = next(c for c in r.json()["comments"] if c["visibility"] == "internal")
    assert note["mentions"] == sorted({priya.id, lead.id, aisha.id})
    got = [(a.user_id, a.kind) for a in _alerts(t)]
    assert got == sorted([(priya.id, "mention"), (lead.id, "mention")])  # never yourself, once each
    assert _alerts(t)[0].text.startswith("Aisha Khan (Agent 07) mentioned you: @")

    _note(client, t, f"@{priya.name} one more thing", [priya.id])  # every note alerts again
    assert [a.user_id for a in _alerts(t)].count(priya.id) == 2


@pytest.mark.parametrize(
    "case, why",
    [
        ("agency_reply", "only for internal notes"),
        ("not_named", "not named in the note"),
        ("not_staff", "only mention TBO staff"),
        ("unknown", "only mention TBO staff"),
    ],
)
def test_bad_mentions_are_refused_and_nothing_is_saved(client, case, why):
    t = _ticket()
    priya, agency = _user(PRIYA), _user(AGENCY)
    body, ids, vis = f"@{priya.name} please check", [priya.id], "internal"
    if case == "agency_reply":
        vis = "external"
    elif case == "not_named":
        body = "please check"
    elif case == "not_staff":
        body, ids = f"@{agency.name} hi", [agency.id]
    elif case == "unknown":
        ids = [999_999_999]
    r = _note(client, t, body, ids, visibility=vis)
    assert r.status_code == 422 and why in r.text, r.text
    with session_for(SYSTEM) as db:
        assert db.scalars(select(Comment).where(Comment.ticket_id == t)).all() == []
    assert _alerts(t) == []


def test_agencies_cannot_mention_and_never_see_mentions(client):
    t = _ticket()
    priya = _user(PRIYA)
    r = _note(client, t, f"@{priya.name} hello", [priya.id], who=AGENCY, visibility="external")
    assert r.status_code == 422  # an agency's reply is external, where mentions are refused
    _note(client, t, f"@{priya.name} internal", [priya.id])
    seen = client.get(f"/api/tickets/{t}", headers=_auth(client, AGENCY)).json()["comments"]
    assert all(c["mentions"] == [] and c["visibility"] == "external" for c in seen)


def test_staff_list_is_staff_only(client):
    names = {s["role"] for s in client.get("/api/staff", headers=_auth(client, AISHA)).json()}
    assert names == {"agent", "em", "lead"}
    assert client.get("/api/staff", headers=_auth(client, AGENCY)).status_code == 403
