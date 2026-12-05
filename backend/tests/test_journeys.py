"""End-to-end checks of demo journeys A and D and agency isolation, over HTTP.

Needs a running, freshly seeded API:
    OPSDESK_TEST_API=http://localhost:8000 pytest tests/test_journeys.py
"""

import os
import time

import httpx
import pytest

API = os.environ.get("OPSDESK_TEST_API")
PASSWORD = os.environ.get("OPSDESK_DEMO_PASSWORD", "opsdesk-demo")
pytestmark = pytest.mark.skipif(not API, reason="set OPSDESK_TEST_API to run against a live API")


def client(email: str) -> httpx.Client:
    c = httpx.Client(base_url=API, timeout=20)
    r = c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return c


def test_wrong_password_rejected():
    r = httpx.post(f"{API}/api/auth/login", json={"email": "ops@skyline.demo", "password": "nope"})
    assert r.status_code == 401
    assert httpx.get(f"{API}/api/tickets").status_code == 401


def test_journey_a_context_and_linkage():
    agency = client("ops@skyline.demo")
    r = agency.post(
        "/api/tickets",
        json={
            "title": "Refund not received for cancelled stay",
            "description": "Third time asking: refund for TBOH 4471882 still not credited. Guest was due to check in tomorrow.",
            "tboh": "4471882",
            "priority": "P1",
        },
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["intent"] == "refund_delay"
    assert t["hotel_name"] == "Palm Crescent Resort"  # enriched from the booking
    assert len(t["case"]) == 2  # both earlier contacts on the same TBOH
    assert t["routing_reason"] is None  # internal: hidden from the agency
    assert all(e["public"] for e in t["timeline"])

    agent = client("agent07@opsdesk.demo")
    d = agent.get(f"/api/tickets/{t['id']}").json()
    assert d["assignee_name"].startswith("Aisha Khan")
    assert "owns #" in d["routing_reason"] and "Middle East region" in d["routing_reason"]
    assert any(s["reason"].startswith("Same agency and intent") for s in d["suggested_links"])


def test_journey_d_at_risk_then_escalate():
    agent = client("agent03@opsdesk.demo")
    at_risk = agent.get("/api/tickets", params={"view": "at_risk"}).json()["items"]
    target = next(i for i in at_risk if i["tboh"] == "5520417")
    assert target["sla"]["state"] == "at_risk"
    assert target["sla"]["basis"] == "check-in − 2h"

    r = agent.post(f"/api/tickets/{target['id']}/escalate", json={"reason": "Guest arriving in 3h, supplier not responding"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "escalated"

    em = client("em.global@opsdesk.demo")
    queue = em.get("/api/tickets", params={"view": "escalations"}).json()["items"]
    assert target["id"] in [i["id"] for i in queue]
    # The LCD-driven ticket is seeded already breached; the SLA monitor (30s sweep) auto-escalates it.
    deadline = time.monotonic() + 45
    while not any(i["tboh"] == "6610233" for i in queue) and time.monotonic() < deadline:
        time.sleep(3)
        queue = em.get("/api/tickets", params={"view": "escalations"}).json()["items"]
    auto = next(i for i in queue if i["tboh"] == "6610233")
    detail = em.get(f"/api/tickets/{auto['id']}").json()
    assert any(e["kind"] == "escalated" and e["summary"].startswith("Auto-escalated") for e in detail["timeline"])

    r = em.post(f"/api/tickets/{target['id']}/deescalate", json={"note": "Supplier reconfirmed; agent to close out"})
    assert r.status_code == 200 and r.json()["status"] == "open"


def test_agency_isolation():
    sky = client("ops@skyline.demo")
    mine = sky.get("/api/tickets", params={"limit": 500}).json()["items"]
    assert mine and {i["agency_name"] for i in mine} == {"Skyline Travels"}

    other = client("desk@globetrek.demo").get("/api/tickets", params={"limit": 1}).json()["items"][0]
    assert sky.get(f"/api/tickets/{other['id']}").status_code == 404
    assert sky.get("/api/bookings/5520417").status_code == 404  # Globetrek's booking
    r = sky.post("/api/tickets", json={"title": "Probe", "description": "x", "tboh": "5520417"})
    assert r.status_code == 422
    assert sky.post(f"/api/tickets/{other['id']}/escalate", json={"reason": "nope"}).status_code == 403


def test_internal_notes_hidden_from_agency():
    agent = client("agent07@opsdesk.demo")
    t = agent.get("/api/tickets", params={"view": "mine"}).json()["items"][0]
    agent.post(f"/api/tickets/{t['id']}/comments", json={"body": "Internal: supplier is slow", "visibility": "internal"})
    seen = client("ops@skyline.demo").get(f"/api/tickets/{t['id']}").json()
    assert all(c["visibility"] == "external" for c in seen["comments"])
