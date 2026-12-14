"""Reminders (platform/reminders.py, api/routes/reminders.py) against the real test database.

Each test makes its own Skyline ticket and only looks at reminders and alerts on it, because
the test database keeps rows between runs. Skipped when the database is down.
"""

import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db.models import Notification, Reminder, Ticket, TimelineEvent, User
from app.db.session import SYSTEM, RlsContext, session_for, utcnow
from app.main import app
from app.platform import reminders
from app.platform.live import collect_events

AGENCY = "ops@skyline.demo"
AISHA = "agent07@opsdesk.demo"
PRIYA = "agent22@opsdesk.demo"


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
    return TestClient(app)  # not entered: no lifespan, so the reminder job doesn't run on its own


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
            agency_id=agency.agency_id, requester_id=agency.id, title=f"Reminder test {uuid.uuid4().hex[:6]}",
            description="x", region="ME", priority="P3", status="open", assignee_id=_user(AISHA).id,
            created_at=now, sla_due_at=now + timedelta(hours=24), sla_basis="P3 target 24h",
        )
        db.add(t)
        db.commit()
        return t.id


def _iso(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).isoformat()


def _add(client: TestClient, t: int, delta: timedelta = timedelta(hours=2), note: str = "Call the hotel", who: str = AISHA, **kw):  # noqa: ANN003
    return client.post(f"/api/tickets/{t}/reminders", json={"due_at": _iso(delta), "note": note}, headers=_auth(client, who), **kw)


def _rows(t: int) -> list[Reminder]:
    with session_for(SYSTEM) as db:
        return list(db.scalars(select(Reminder).where(Reminder.ticket_id == t).order_by(Reminder.id)))


def _make_due(t: int) -> None:
    with session_for(SYSTEM) as db:
        db.execute(update(Reminder).where(Reminder.ticket_id == t).values(due_at=utcnow() - timedelta(seconds=5)))
        db.commit()


def _fire_until_done(t: int, tries: int = 30):
    """Fire due reminders until this ticket's has gone. The test database keeps rows between runs and
    fire_due takes a batch, oldest first, skipping rows a worker holds: one call may not reach ours."""
    for _ in range(tries):
        reminders.fire_due()
        [r] = _rows(t)
        if r.status != "pending":
            return r
        time.sleep(0.1)
    return r


# --- setting and listing ---


def test_set_list_and_see_it_on_your_queue_only(client):
    t = _ticket()
    r = _add(client, t)
    assert r.status_code == 201, r.text
    [mine] = r.json()
    assert mine["note"] == "Call the hotel" and mine["ticket_id"] == t
    assert client.get(f"/api/tickets/{t}/reminders", headers=_auth(client, AISHA)).json() == [mine]

    def queue_reminder(who: str):  # noqa: ANN202
        with session_for(SYSTEM) as db:
            title = db.get(Ticket, t).title
        items = client.get("/api/tickets", params={"view": "open", "q": title}, headers=_auth(client, who)).json()["items"]
        return next(i for i in items if i["id"] == t)["my_reminder_at"]

    assert queue_reminder(AISHA) is not None
    assert queue_reminder(PRIYA) is None  # Priya has none here, and never sees Aisha's
    assert client.get(f"/api/tickets/{t}/reminders", headers=_auth(client, PRIYA)).json() == []


@pytest.mark.parametrize(
    "body, why",
    [
        ({"due_at": _iso(timedelta(seconds=10)), "note": ""}, "at least a minute"),
        ({"due_at": _iso(timedelta(days=61)), "note": ""}, "60 days"),
        ({"due_at": "2030-01-01T09:00:00", "note": ""}, "timezone"),  # no zone: ambiguous, refused
        ({"due_at": _iso(timedelta(hours=1)), "note": "x" * 301}, "300"),
    ],
)
def test_bad_reminders_are_refused(client, body, why):
    t = _ticket()
    r = client.post(f"/api/tickets/{t}/reminders", json=body, headers=_auth(client, AISHA))
    assert r.status_code == 422 and why in r.text, r.text
    assert _rows(t) == []


def test_only_staff_and_only_on_real_tickets(client):
    t = _ticket()
    assert _add(client, t, who=AGENCY).status_code == 403
    assert _add(client, 999_999_999).status_code == 404


def test_at_most_ten_pending_per_person_and_ticket(client):
    t = _ticket()
    for i in range(10):
        assert _add(client, t, timedelta(hours=1 + i)).status_code == 201
    r = _add(client, t, timedelta(hours=20))
    assert r.status_code == 422 and "10 reminders" in r.text
    assert _add(client, t, timedelta(hours=20), who=PRIYA).status_code == 201  # the cap is per person


def test_double_click_sets_one_reminder(client):
    t = _ticket()
    key = {"Idempotency-Key": f"rem-{uuid.uuid4().hex}"}
    body = {"due_at": _iso(timedelta(hours=3)), "note": "once"}
    h = {**_auth(client, AISHA), **key}
    first = client.post(f"/api/tickets/{t}/reminders", json=body, headers=h)
    again = client.post(f"/api/tickets/{t}/reminders", json=body, headers=h)
    assert (first.status_code, again.status_code) == (201, 200)
    assert len(_rows(t)) == 1


# --- privacy ---


def test_nobody_else_can_read_cancel_or_set_your_reminders(client):
    t = _ticket()
    [mine] = _add(client, t).json()
    assert client.delete(f"/api/reminders/{mine['id']}", headers=_auth(client, PRIYA)).status_code == 404
    assert _rows(t)[0].status == "pending"

    aisha, priya = _user(AISHA), _user(PRIYA)
    with session_for(RlsContext("agent", None, priya.id)) as db:
        assert db.scalars(select(Reminder).where(Reminder.ticket_id == t)).all() == []
    with session_for(RlsContext("lead", None, _user("lead@opsdesk.demo").id)) as db:
        assert db.scalars(select(Reminder).where(Reminder.ticket_id == t)).all() == []
    with session_for(RlsContext("agent", None, priya.id)) as db:  # cannot set one for someone else
        with pytest.raises(Exception, match="row-level security"):
            db.execute(  # plain INSERT, no RETURNING: only the insert rule can refuse it
                text("INSERT INTO reminders (user_id, agency_id, ticket_id, due_at, note, status) "
                     "VALUES (:u, :a, :t, now() + interval '1 hour', '', 'pending')"),
                {"u": aisha.id, "a": _user(AGENCY).agency_id, "t": t},
            )


# --- firing ---


def test_due_reminder_becomes_an_alert_and_an_internal_timeline_entry_once(client):
    t = _ticket()
    _add(client, t, note="Chase the refund")
    _make_due(t)
    r = _fire_until_done(t)
    assert r.status == "fired" and r.fired_at is not None
    with session_for(SYSTEM) as db:
        [a] = db.scalars(select(Notification).where(Notification.ticket_id == t)).all()
        [ev] = db.scalars(select(TimelineEvent).where(TimelineEvent.ticket_id == t, TimelineEvent.kind == "reminder")).all()
    assert (a.user_id, a.kind, a.text) == (_user(AISHA).id, "reminder", "Chase the refund")
    assert ev.summary == "Reminder for Aisha Khan (Agent 07): Chase the refund" and ev.public is False

    reminders.fire_due()  # fired ones never fire again
    with session_for(SYSTEM) as db:
        assert db.scalar(text("SELECT count(*) FROM timeline_events WHERE ticket_id = :t AND kind = 'reminder'"), {"t": t}) == 1
    assert client.delete(f"/api/reminders/{r.id}", headers=_auth(client, AISHA)).status_code == 404
    assert client.get(f"/api/tickets/{t}/reminders", headers=_auth(client, AISHA)).json() == []


def test_cancelled_reminder_never_fires(client):
    t = _ticket()
    [mine] = _add(client, t).json()
    assert client.delete(f"/api/reminders/{mine['id']}", headers=_auth(client, AISHA)).status_code == 204
    _make_due(t)
    reminders.fire_due()
    assert _rows(t)[0].status == "cancelled"
    with session_for(SYSTEM) as db:
        assert db.scalars(select(Notification).where(Notification.ticket_id == t)).all() == []


def test_a_reminder_locked_by_another_worker_is_skipped_not_fired_twice(client):
    t = _ticket()
    _add(client, t)
    _make_due(t)
    with session_for(SYSTEM) as other:  # another API process is firing it right now
        other.execute(select(Reminder).where(Reminder.ticket_id == t).with_for_update()).all()
        reminders.fire_due()
        assert _rows(t)[0].status == "pending"
        other.rollback()
    reminders.fire_due()
    assert _rows(t)[0].status == "fired"


def test_reminder_rows_do_not_announce_the_ticket_to_everyone():
    assert collect_events([Reminder(ticket_id=1, agency_id=1, user_id=1)]) == []
