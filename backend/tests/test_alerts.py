"""In-app alerts (platform/alerts.py, api/routes/alerts.py) against the real test database.

Each test makes its own Skyline tickets and only looks at alerts on those tickets, because
the test database keeps rows between runs. Skipped when the database is down.
"""

import json
import uuid
from datetime import timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import OperationalError

from app.auth import Principal
from app.config import get_settings
from app.db.models import Notification, Ticket, User
from app.db.session import SYSTEM, RlsContext, session_for, utcnow
from app.main import app
from app.platform import alerts, live
from app.platform.live import Client
from app.tickets import escalation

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
    return TestClient(app)  # not entered: no lifespan, so background jobs don't run on their own


def _auth(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _user(email: str) -> User:
    with session_for(SYSTEM) as db:
        u = db.scalar(select(User).where(User.email == email))
        assert u is not None
        return u


def _ticket(assignee: str | None = AISHA, due_in: timedelta = timedelta(hours=24), age: timedelta = timedelta(0)) -> int:
    agency = _user(AGENCY)
    now = utcnow()
    with session_for(SYSTEM) as db:
        t = Ticket(
            agency_id=agency.agency_id, requester_id=agency.id, title=f"Alert test {uuid.uuid4().hex[:6]}",
            description="x", region="ME", priority="P3", status="open",
            assignee_id=_user(assignee).id if assignee else None,
            created_at=now - age, sla_due_at=now + due_in, sla_basis="P3 target 24h",
        )
        db.add(t)
        db.commit()
        return t.id


def _alerts(ticket_id: int, email: str | None = None) -> list[Notification]:
    with session_for(SYSTEM) as db:
        q = select(Notification).where(Notification.ticket_id == ticket_id).order_by(Notification.id)
        if email:
            q = q.where(Notification.user_id == _user(email).id)
        return list(db.scalars(q))


# --- who gets alerted ---


def test_manual_assign_alerts_the_new_owner_but_not_yourself(client):
    t = _ticket(assignee=None)
    aisha = _user(AISHA)
    r = client.post(f"/api/tickets/{t}/assign", json={"assignee_id": aisha.id}, headers=_auth(client, LEAD))
    assert r.status_code == 200, r.text
    [a] = _alerts(t)
    assert (a.user_id, a.kind, a.text, a.actor_label) == (aisha.id, "assigned", "Assigned to you by Sara Kapoor (Ops Lead)", "Sara Kapoor (Ops Lead)")

    mine = _ticket(assignee=None)
    client.post(f"/api/tickets/{mine}/assign", json={"assignee_id": aisha.id}, headers=_auth(client, AISHA))
    assert _alerts(mine) == []


def test_agency_reply_alerts_the_owner_with_a_snippet(client):
    t = _ticket()
    body = "Guest is at the desk now.\n\nThe hotel says there is no booking under this name. " + "x" * 200
    r = client.post(f"/api/tickets/{t}/comments", json={"body": body}, headers=_auth(client, AGENCY))
    assert r.status_code == 201, r.text
    [a] = _alerts(t, AISHA)
    assert a.kind == "agency_reply"
    assert a.text.startswith(f"{_user(AGENCY).name} replied: Guest is at the desk now. The hotel says")
    assert len(a.text) < 220 and a.text.endswith("…")

    client.post(f"/api/tickets/{t}/comments", json={"body": "We are on it"}, headers=_auth(client, AISHA))
    client.post(f"/api/tickets/{t}/comments", json={"body": "note", "visibility": "internal"}, headers=_auth(client, PRIYA))
    assert len(_alerts(t)) == 1  # staff replies and notes do not alert (mentions come later)


def test_escalation_alerts_the_em_and_the_previous_owner_when_someone_else_did_it(client):
    own = _ticket()
    r = client.post(f"/api/tickets/{own}/escalate", json={"reason": "Hotel denies booking"}, headers=_auth(client, AISHA))
    assert r.status_code == 200, r.text
    em = _user("em.dubai@opsdesk.demo")
    assert [(a.user_id, a.kind) for a in _alerts(own)] == [(em.id, "escalated")]
    assert _alerts(own)[0].text == "Escalated to you: Hotel denies booking"

    other = _ticket()
    client.post(f"/api/tickets/{other}/escalate", json={"reason": "Guest stranded"}, headers=_auth(client, LEAD))
    [mine] = _alerts(other, AISHA)
    assert mine.kind == "escalated" and mine.text.startswith("Escalated to Layla Haddad")

    r = client.post(f"/api/tickets/{other}/deescalate", json={"note": "Hotel confirmed"}, headers=_auth(client, "em.dubai@opsdesk.demo"))
    assert r.status_code == 200, r.text
    back = _alerts(other, AISHA)[-1]
    assert (back.kind, back.text) == ("assigned", "Returned to you by Layla Haddad (EM, Middle East): Hotel confirmed")


def test_sla_breach_alerts_the_owner_it_was_taken_from(monkeypatch):
    t = _ticket(due_in=timedelta(minutes=-5), age=timedelta(hours=30))
    monkeypatch.setattr(escalation.automations, "is_enabled", lambda _db, _key: True)  # whatever the test DB says
    escalation.sweep_breaches()
    [a] = _alerts(t, AISHA)
    assert a.kind == "sla_breached" and a.text == "SLA breached; escalated to Layla Haddad (EM, Middle East)"


def test_at_risk_is_alerted_once_per_deadline():
    risky = _ticket(due_in=timedelta(minutes=90))
    late_in_window = _ticket(due_in=timedelta(hours=5), age=timedelta(hours=19))  # 79% elapsed
    calm = _ticket(due_in=timedelta(hours=20), age=timedelta(hours=1))
    nobody = _ticket(assignee=None, due_in=timedelta(minutes=30))
    def candidates() -> set[int]:
        with session_for(SYSTEM) as db:
            return {t.id for t in db.scalars(alerts.at_risk_unalerted(utcnow()))}

    assert {risky, late_in_window} <= candidates() and not {calm, nobody} & candidates()
    alerts.sweep_at_risk()
    assert not {risky, late_in_window} & candidates()  # already alerted: the next tick skips them in SQL
    alerts.sweep_at_risk()
    [a] = _alerts(risky)
    assert a.kind == "sla_at_risk" and a.text.startswith(("At risk: due in 1h 29m", "At risk: due in 1h 30m"))
    assert len(_alerts(late_in_window)) == 1
    assert _alerts(calm) == [] and _alerts(nobody) == []

    with session_for(SYSTEM) as db:  # a new deadline (priority changed) is a new alert
        db.execute(update(Ticket).where(Ticket.id == risky).values(sla_due_at=utcnow() + timedelta(minutes=40)))
        db.commit()
    alerts.sweep_at_risk()
    assert len(_alerts(risky)) == 2


def test_rolled_back_change_leaves_no_alert():
    t = _ticket()
    with session_for(SYSTEM) as db:
        tk = db.get(Ticket, t)
        assert alerts.alert(db, user_id=_user(PRIYA).id, ticket=tk, kind="assigned", text_="x")
        db.rollback()
    assert _alerts(t) == []


# --- privacy ---


def test_each_person_reads_only_their_own_alerts():
    t = _ticket()
    aisha, priya, agency = _user(AISHA), _user(PRIYA), _user(AGENCY)
    with session_for(SYSTEM) as db:
        alerts.alert(db, user_id=aisha.id, ticket=db.get(Ticket, t), kind="assigned", text_="for Aisha")
        db.commit()

    def visible(ctx: RlsContext) -> int:
        with session_for(ctx) as db:
            return len(db.scalars(select(Notification).where(Notification.ticket_id == t)).all())

    assert visible(RlsContext("agent", None, aisha.id)) == 1
    assert visible(RlsContext("agent", None, priya.id)) == 0
    assert visible(RlsContext("lead", None, _user(LEAD).id)) == 0  # a lead does not read others' bells
    assert visible(RlsContext("requester", agency.agency_id, agency.id)) == 0
    assert visible(RlsContext("agent")) == 0  # no user in the context: fail closed

    with session_for(RlsContext("agent", None, priya.id)) as db:  # cannot mark someone else's as read either
        n = db.execute(update(Notification).where(Notification.ticket_id == t).values(read_at=utcnow())).rowcount
        db.commit()
    assert n == 0


def test_an_agency_cannot_write_alerts_on_another_agencys_ticket():
    t = _ticket()  # Skyline's
    with session_for(SYSTEM) as db:
        other_agency = db.scalar(text("SELECT id FROM agencies WHERE id <> (SELECT agency_id FROM tickets WHERE id = :t) LIMIT 1"), {"t": t})
    with session_for(RlsContext("requester", other_agency)) as db:
        with pytest.raises(Exception, match="row-level security"):
            db.execute(text(
                "INSERT INTO notifications (user_id, agency_id, ticket_id, kind, text, actor_label) "
                "SELECT :u, agency_id, id, 'assigned', 'x', 'x' FROM tickets WHERE id = :t"
            ), {"u": _user(AISHA).id, "t": t})
            # the ticket itself is invisible to this agency, so write the row by hand
            db.execute(text(
                "INSERT INTO notifications (user_id, agency_id, ticket_id, kind, text, actor_label) "
                "VALUES (:u, (SELECT agency_id FROM users WHERE email = :e), :t, 'assigned', 'x', 'x')"
            ), {"u": _user(AISHA).id, "e": AGENCY, "t": t})


# --- API ---


def test_bell_api_lists_marks_read_and_hides_others(client):
    t = _ticket()
    aisha = _user(AISHA)
    with session_for(SYSTEM) as db:
        tk = db.get(Ticket, t)
        for i in range(2):
            alerts.alert(db, user_id=aisha.id, ticket=tk, kind="assigned", text_=f"api test {i}")
        alerts.alert(db, user_id=_user(PRIYA).id, ticket=tk, kind="assigned", text_="for Priya")
        db.commit()
    h = _auth(client, AISHA)
    body = client.get("/api/alerts?limit=50", headers=h).json()
    mine = [a for a in body["items"] if a["ticket_id"] == t]
    assert [a["text"] for a in mine] == ["api test 1", "api test 0"]  # newest first
    assert all(not a["read"] and a["ticket_title"].startswith("Alert test") for a in mine)
    before = body["unread"]

    assert client.post(f"/api/alerts/{mine[0]['id']}/read", headers=h).status_code == 204
    assert client.get("/api/alerts", headers=h).json()["unread"] == before - 1

    priya_alert = _alerts(t, PRIYA)[0].id
    assert client.post(f"/api/alerts/{priya_alert}/read", headers=h).status_code == 404

    assert client.post("/api/alerts/read-all", headers=h).status_code == 204
    assert client.get("/api/alerts", headers=h).json()["unread"] == 0
    assert _alerts(t, PRIYA)[0].read_at is None  # read-all is only yours

    assert client.get("/api/alerts", headers=_auth(client, AGENCY)).status_code == 403


# --- live ---


def _principal(user_id: int, role: str = "agent", agency_id: int | None = None) -> Principal:
    return Principal(user_id, role, agency_id, "x")


@pytest.mark.parametrize("kind", ["alerts", "reminders"])
def test_personal_events_reach_only_their_owner(kind):
    ev = {"type": kind, "ticket_id": None, "agency_id": None, "user_id": 7}
    assert Client(None, _principal(7)).allowed(ev)
    assert not Client(None, _principal(8)).allowed(ev)
    assert not Client(None, _principal(9, "lead")).allowed(ev)
    assert not Client(None, _principal(7 + 100, "requester", 2)).allowed(ev)


def test_alert_is_announced_at_commit_and_rows_do_not_announce_the_ticket():
    t = _ticket()
    priya = _user(PRIYA)
    try:
        listener = psycopg.connect(live._conninfo(), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("no database")
    with listener:
        listener.execute(f"LISTEN {live.CHANNEL}")
        with session_for(SYSTEM) as db:
            alerts.alert(db, user_id=priya.id, ticket=db.get(Ticket, t), kind="assigned", text_="live")
            n = db.scalar(select(Notification).where(Notification.ticket_id == t))
            n.read_at = utcnow()  # an ORM change to the row must not announce ticket t to everyone
            db.commit()
        got = [json.loads(m.payload) for m in listener.notifies(timeout=1.5)]  # everything, not just the first
    assert got == [[{"type": "alerts", "ticket_id": None, "agency_id": None, "user_id": priya.id}]]
