import time

import pytest
from fastapi.testclient import TestClient

from app import workers
from app.api.routes import status as status_route
from app.config import get_settings
from app.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)  # not entered: no lifespan, so background jobs don't run on their own


def _auth(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_health_is_public_and_checks_the_database(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_status_is_for_leads_and_ems_only(client):
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers=_auth(client, "agent07@opsdesk.demo")).status_code == 403
    assert client.get("/api/status", headers=_auth(client, "ops@skyline.demo")).status_code == 403
    r = client.get("/api/status", headers=_auth(client, "lead@opsdesk.demo"))
    assert r.status_code == 200
    body = r.json()
    assert set(body) >= {"overall", "problems", "database_ms", "jobs", "backlog", "ai"}
    assert set(body["backlog"]) == {"emails_to_send", "emails_failed", "webhooks_queued", "webhooks_failed", "inbound_emails_waiting",
                                    "tickets_unfinished"}


def test_jobs_are_late_failing_or_ok(monkeypatch):
    now = time.time()
    beats = {
        "Fresh": workers.Heartbeat(every_seconds=60, runs=3, last_run=now - 30, last_ok=now - 30),
        "Stalled": workers.Heartbeat(every_seconds=60, runs=3, last_run=now - 600, last_ok=now - 600),
        "Broken": workers.Heartbeat(every_seconds=60, runs=3, failures=1, last_run=now - 10, last_ok=now - 200, last_error="ValueError: x"),
        "Not started": workers.Heartbeat(every_seconds=60),
    }
    monkeypatch.setattr(status_route, "HEARTBEATS", beats)
    states = {j["name"]: j["state"] for j in status_route.job_rows(now)}
    assert states == {"Fresh": "ok", "Stalled": "late", "Broken": "failing", "Not started": "late"}
