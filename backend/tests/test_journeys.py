"""End-to-end checks of demo journeys A and D and agency isolation, over HTTP.

Needs a running, freshly seeded API:
    OPSDESK_TEST_API=http://localhost:8000 pytest tests/test_journeys.py
"""

import csv
import io
import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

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


def read_ticket(staff: httpx.Client, ticket_id: int, timeout: float = 20.0) -> dict:
    """A portal ticket is read (intent, summary) in the background after it is created: wait for it."""
    deadline = time.monotonic() + timeout
    while True:
        d = staff.get(f"/api/tickets/{ticket_id}").json()
        if not d["reading"] or time.monotonic() > deadline:
            assert not d["reading"], f"ticket {ticket_id} still unread after {timeout}s"
            return d
        time.sleep(0.2)


# Seeded Skyline bookings with no demo ticket, so tests never touch the demo cases.
QUIET_CANDIDATES = ["4471950", "4472301", "4473009"]


def _quiet_bookings(n: int = 1) -> list[str]:
    """Skyline bookings with no active ticket. Tests resolve what they open, so the same
    bookings are picked again on the next run."""
    lead = client("lead@opsdesk.demo")
    found: list[str] = []
    for tboh in QUIET_CANDIDATES:
        active = lead.get("/api/tickets", params={"view": "all", "tboh": tboh, "active_only": "true", "limit": 1}).json()
        if active["total"] == 0:
            found.append(tboh)
            if len(found) == n:
                return found
    raise AssertionError("no quiet Skyline booking left; reseed the API's database")


def _resolve(*ids: int) -> None:
    lead = client("lead@opsdesk.demo")
    for tid in ids:
        r = lead.patch(f"/api/tickets/{tid}", json={"status": "resolved"})
        assert r.status_code == 200, r.text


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
            "priority": "P2",  # agencies pick P2 to P4
            # Sent dates are ignored: the booking's check-in (in 18h) decides the deadline.
            "check_in": "2020-01-01T00:00:00+00:00",
        },
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["priority"] == "P1"  # raised by the travel clock: check-in within 24h
    assert any(e["summary"].startswith("Priority raised from P2 to P1: check-in") for e in t["timeline"])
    assert t["check_in"] > "2025"  # the booking's date, not the one the agency sent
    assert t["hotel_name"] == "Palm Crescent Resort"  # enriched from the booking
    assert len(t["case"]) == 2  # both earlier contacts on the same TBOH
    assert t["routing_reason"] is None  # internal: hidden from the agency
    assert all(e["public"] for e in t["timeline"])

    agent = client("agent07@opsdesk.demo")
    d = read_ticket(agent, t["id"])  # the intent is read after the agency gets its answer
    assert d["intent"] == "refund_delay"
    assert d["assignee_name"].startswith("Aisha Khan")
    assert "owns #" in d["routing_reason"] and "Middle East region" in d["routing_reason"]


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


def test_journey_c_side_conversation_survives_transfer():
    agent = client("agent07@opsdesk.demo")
    seeded = agent.get("/api/tickets", params={"view": "mine", "tboh": "4472610"}).json()["items"][0]
    d = agent.get(f"/api/tickets/{seeded['id']}").json()
    thread = d["side_threads"][0]
    recipients = sorted(p["email"] for p in thread["participants"])
    assert recipients == ["frontoffice@cornichepearlhotel.example", "reservations@bluewavebeds.example"]
    # Seeded history: Omar -> Aisha transfer is on the timeline, recipients unchanged.
    assert any(e["kind"] == "side_transfer" for e in d["timeline"])
    assert all(
        sorted(x["email"] for x in m["recipients"]) == recipients
        for m in thread["messages"] if m["direction"] == "outbound"
    )

    # Suggestions include the booking's supplier and hotel.
    sugg = agent.get("/api/contacts", params={"ticket_id": seeded["id"]}).json()
    assert {"Booking supplier", "Booking hotel", "Regional TBO desk", "Agency contact"} <= {s["why"] for s in sugg}

    # Live: transfer to Priya, then Priya sends. Delivery goes to the same thread recipients.
    priya_id = next(a["id"] for a in agent.get("/api/agents").json() if a["name"].startswith("Priya"))
    r = agent.post(f"/api/tickets/{seeded['id']}/assign", json={"assignee_id": priya_id})
    assert r.status_code == 200, r.text
    assert r.json()["timeline"][-1]["kind"] == "side_transfer"

    priya = client("agent22@opsdesk.demo")
    r = priya.post(f"/api/tickets/{seeded['id']}/threads/{thread['id']}/messages", json={"body": "Any update on the HCN?"})
    assert r.status_code == 201, r.text
    last = r.json()["side_threads"][0]["messages"][-1]
    assert last["author_label"].startswith("Priya")
    assert sorted(x["email"] for x in last["recipients"]) == recipients


def test_side_conversation_lifecycle_and_validation():
    agent = client("agent03@opsdesk.demo")
    t = agent.get("/api/tickets", params={"view": "open", "limit": 1}).json()["items"][0]
    bad = agent.post(f"/api/tickets/{t['id']}/threads", json={"subject": "Hi there", "recipients": [{"name": "x", "email": "nope", "kind": "supplier"}], "body": "x"})
    assert bad.status_code == 422

    r = agent.post(
        f"/api/tickets/{t['id']}/threads",
        json={
            "subject": "Rate check",
            "recipients": [{"name": "Supplier desk", "email": "Desk@Supplier.example", "kind": "supplier"}],
            "body": "Please confirm the contracted rate.",
        },
    )
    assert r.status_code == 201, r.text
    th = r.json()["side_threads"][-1]
    assert th["participants"][0]["email"] == "desk@supplier.example"

    # Explicit edit: add the hotel, remove nobody.
    r = agent.put(
        f"/api/tickets/{t['id']}/threads/{th['id']}/recipients",
        json={"recipients": [
            {"name": "Supplier desk", "email": "desk@supplier.example", "kind": "supplier"},
            {"name": "Hotel FO", "email": "fo@hotel.example", "kind": "hotel"},
        ]},
    )
    assert r.status_code == 200 and len(r.json()["side_threads"][-1]["participants"]) == 2
    assert r.json()["timeline"][-1]["kind"] == "side_recipients"

    # Log a supplier reply, close, and sending is refused until reopened.
    pid = r.json()["side_threads"][-1]["participants"][0]["id"]
    r = agent.post(f"/api/tickets/{t['id']}/threads/{th['id']}/messages", json={"body": "Rate is correct.", "direction": "inbound", "from_participant_id": pid})
    assert r.status_code == 201 and r.json()["side_threads"][-1]["messages"][-1]["direction"] == "inbound"
    assert agent.patch(f"/api/tickets/{t['id']}/threads/{th['id']}", json={"status": "closed"}).status_code == 200
    assert agent.post(f"/api/tickets/{t['id']}/threads/{th['id']}/messages", json={"body": "x"}).status_code == 409


def test_side_conversations_hidden_from_agency():
    agent = client("agent07@opsdesk.demo")
    seeded = agent.get("/api/tickets", params={"view": "open", "tboh": "4472610"}).json()["items"][0]
    sky = client("ops@skyline.demo")
    assert sky.get(f"/api/tickets/{seeded['id']}").json()["side_threads"] == []
    assert sky.post(f"/api/tickets/{seeded['id']}/threads", json={"subject": "abc", "recipients": [{"name": "a", "email": "a@b.example"}], "body": "x"}).status_code == 403
    assert sky.get("/api/contacts", params={"ticket_id": seeded["id"]}).status_code == 403


def test_journey_e_insights():
    lead = client("lead@opsdesk.demo")
    data = lead.get("/api/insights", params={"days": 7}).json()
    themes = data["themes"]
    # Only the demo tickets are seeded (no bulk history), so check shape, not volume.
    assert data["kpis"]["tickets"] > 0 and themes
    assert [t["count"] for t in themes] == sorted((t["count"] for t in themes), reverse=True)
    top = themes[0]
    assert len(top["trend"]) == 8 and top["trend"][-1] == top["count"]
    assert top["samples"]

    r = lead.post("/api/insights/backlog", json={"theme": top["theme"], "title": "Look into the top theme this week"})
    assert r.status_code == 201 and r.json()["ref"].startswith("OPS-")
    again = lead.get("/api/insights").json()
    assert next(t for t in again["themes"] if t["theme"] == top["theme"])["backlog"][0]["ref"] == r.json()["ref"]

    assert client("agent07@opsdesk.demo").get("/api/insights").status_code == 403
    assert client("ops@skyline.demo").get("/api/insights").status_code == 403


def _download(c: httpx.Client, body: dict) -> tuple[dict, str]:
    link = c.post("/api/exports", json=body)
    assert link.status_code == 200, link.text
    meta = link.json()
    r = httpx.get(f"{API}{meta['url']}", timeout=120)  # no Authorization header: the signed link is enough
    assert r.status_code == 200, r.text
    return meta, r.text


def test_journey_e_uncapped_export():
    lead = client("lead@opsdesk.demo")
    meta, body = _download(lead, {"format": "csv"})
    lines = body.lstrip("\ufeff").splitlines()
    assert lines[0].startswith("id,created_at")
    assert len(lines) - 1 == meta["rows"] > 0  # every row the lead can see

    meta, body = _download(lead, {"format": "ndjson", "intent": "refund_delay"})
    rows = [json.loads(x) for x in body.splitlines()]
    assert len(rows) == meta["rows"] > 0 and {r["intent"] for r in rows} == {"refund_delay"}

    # Incremental sync: only rows updated after a cursor.
    meta, _ = _download(lead, {"format": "ndjson", "updated_since": "2999-01-01T00:00:00Z"})
    assert meta["rows"] == 0


def test_export_respects_roles_and_isolation():
    meta, body = _download(client("ops@skyline.demo"), {"format": "ndjson"})
    agencies = {json.loads(x)["agency"] for x in body.splitlines()}
    assert agencies == {"Skyline Travels"} and meta["rows"] > 0

    assert client("agent07@opsdesk.demo").post("/api/exports", json={}).status_code == 403
    token = client("lead@opsdesk.demo").post("/api/exports", json={}).json()["url"].split("token=")[1]
    # The export link token cannot be used as a session, and a tampered link is refused.
    assert httpx.get(f"{API}/api/tickets", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert httpx.get(f"{API}/api/exports/download", params={"token": token[:-3] + "abc"}).status_code == 401


def test_agency_cannot_pick_p1():
    agency = client("ops@skyline.demo")
    r = agency.post(
        "/api/tickets",
        json={"title": "Everything is urgent", "description": "Please treat as P1.", "priority": "P1"},
    )
    assert r.status_code == 422
    assert "P2 to P4" in r.text


def test_travel_dates_must_have_a_time_zone():
    agency = client("ops@skyline.demo")
    r = agency.post(
        "/api/tickets",
        json={"title": "No booking yet", "description": "Guest arrives soon.", "check_in": "2030-01-01T10:00:00"},
    )
    assert r.status_code == 422


def test_journey_b_routing_by_region_priority_and_availability():
    lead = client("lead@opsdesk.demo")
    agent = client("agent03@opsdesk.demo")
    triage = agent.get("/api/tickets", params={"view": "triage"}).json()["items"]
    t = next(i for i in triage if i["tboh"] == "5520660")
    assert t["assignee_id"] is None and t["priority"] == "P1"

    # Breakdown before routing: Wei (APAC) is off shift and Omar unavailable, with reasons.
    ex = agent.get(f"/api/tickets/{t['id']}/routing").json()
    why = {e["name"].split(" (")[0]: e["why"] for e in ex["excluded"]}
    assert why["Omar Farouk"] == "Unavailable" and why["Wei Lim"].startswith("Off shift")
    top = ex["candidates"][0]
    assert top["name"].startswith("Priya") and top["terms"]["region"] == 1 and top["terms"]["skill"] == 1
    assert abs(sum(top["contributions"].values()) - top["score"]) < 0.002

    r = agent.post(f"/api/tickets/{t['id']}/reroute")
    d = r.json()
    assert d["assignee_name"].startswith("Priya")
    assert "India region · P1 skill" in d["routing_reason"]

    priya_id = d["assignee_id"]
    try:
        assert lead.patch(f"/api/agents/{priya_id}", json={"available": False}).status_code == 200
        d = agent.post(f"/api/tickets/{t['id']}/reroute").json()
        assert d["assignee_name"].startswith("Rohan")
        assert "India region · no P1 skill" in d["routing_reason"]
        ex = agent.get(f"/api/tickets/{t['id']}/routing").json()
        assert any(e["agent_id"] == priya_id and e["why"] == "Unavailable" for e in ex["excluded"])
    finally:
        lead.patch(f"/api/agents/{priya_id}", json={"available": True})


def test_routing_weights_preview_and_save():
    lead = client("lead@opsdesk.demo")
    original = lead.get("/api/routing/config").json()["weights"]
    try:
        heavy = {"region": 0.1, "skill": 0.1, "load": 0.8, "owner": 0.0}
        p = lead.post("/api/routing/preview", json=heavy).json()
        assert p["current"] == original and abs(sum(p["proposed"].values()) - 1) < 1e-9
        assert p["tickets"] and p["changed"] == sum(r["changed"] for r in p["tickets"])
        assert lead.get("/api/routing/config").json()["weights"] == original  # preview saves nothing

        saved = lead.put("/api/routing/config", json={"region": 2 / 10, "skill": 2 / 10, "load": 2 / 10, "owner": 2 / 10}).json()
        assert saved["weights"] == {"region": 0.25, "skill": 0.25, "load": 0.25, "owner": 0.25}
        assert saved["updated_by"].startswith("Sara")
        assert lead.put("/api/routing/config", json={"region": 0, "skill": 0, "load": 0, "owner": 0}).status_code == 422
        assert client("agent07@opsdesk.demo").put("/api/routing/config", json=heavy).status_code == 403
        assert client("ops@skyline.demo").get("/api/routing/config").status_code == 403
    finally:
        lead.put("/api/routing/config", json=original)


# ---------------------------------------------------------------- idempotency


def test_ticket_create_is_idempotent():
    sky = client("ops@skyline.demo")
    (tboh,) = _quiet_bookings()
    body = {"title": "Retry-safe ticket", "description": "Created twice with one key", "tboh": tboh, "priority": "P3"}
    key = f"test-{uuid.uuid4()}"
    first = sky.post("/api/tickets", json=body, headers={"Idempotency-Key": key})
    again = sky.post("/api/tickets", json=body, headers={"Idempotency-Key": key})
    assert first.status_code == 201 and again.status_code == 200
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert first.json()["id"] == again.json()["id"]
    assert sky.post("/api/tickets", json={**body, "title": "Something else"}, headers={"Idempotency-Key": key}).status_code == 422

    # Concurrent double-submit: both wait on the same key, one ticket results.
    key2 = f"test-{uuid.uuid4()}"
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: sky.post("/api/tickets", json=body, headers={"Idempotency-Key": key2}), range(4)))
    assert {r.status_code for r in results} <= {200, 201}
    assert len({r.json()["id"] for r in results}) == 1
    _resolve(first.json()["id"], results[0].json()["id"])


def test_comment_is_idempotent():
    agent = client("agent07@opsdesk.demo")
    t = agent.get("/api/tickets", params={"view": "mine"}).json()["items"][0]
    key = f"test-{uuid.uuid4()}"
    for _ in range(3):
        r = agent.post(f"/api/tickets/{t['id']}/comments", json={"body": f"Only once please ({key})", "visibility": "internal"}, headers={"Idempotency-Key": key})
        assert r.status_code in (200, 201)
    assert sum(c["body"] == f"Only once please ({key})" for c in r.json()["comments"]) == 1  # unique text: reruns stay valid


# ---------------------------------------------------------------- live updates


def _ws(email: str):
    from websockets.sync.client import connect

    token = client(email).headers["Authorization"].split(" ", 1)[1]
    ws = connect(API.replace("http", "ws", 1) + "/api/ws", open_timeout=10)
    ws.send(json.dumps({"token": token}))
    assert json.loads(ws.recv(timeout=10))["type"] == "hello"
    return ws


def _events(ws, seconds: float) -> list[dict]:
    from websockets.exceptions import ConnectionClosed

    out, end = [], time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        try:
            out.append(json.loads(ws.recv(timeout=left)))
        except (TimeoutError, ConnectionClosed):
            break
    return out


def test_live_updates_reach_staff_and_only_the_right_agency():
    staff = _ws("agent07@opsdesk.demo")
    skyline = _ws("ops@skyline.demo")
    globetrek = _ws("desk@globetrek.demo")
    try:
        agent = client("agent07@opsdesk.demo")
        sky_ticket = client("ops@skyline.demo").get("/api/tickets", params={"limit": 1}).json()["items"][0]
        agent.post(f"/api/tickets/{sky_ticket['id']}/comments", json={"body": "live check", "visibility": "external"})
        staff_events = _events(staff, 3)
        assert any(e.get("ticket_id") == sky_ticket["id"] for e in staff_events)
        assert any(e.get("ticket_id") == sky_ticket["id"] for e in _events(skyline, 2))
        assert not any(e.get("ticket_id") == sky_ticket["id"] for e in _events(globetrek, 2))
    finally:
        for ws in (staff, skyline, globetrek):
            ws.close()


def test_live_socket_rejects_bad_tokens():
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect

    ws = connect(API.replace("http", "ws", 1) + "/api/ws", open_timeout=10)
    ws.send(json.dumps({"token": "not-a-token"}))
    try:
        ws.recv(timeout=5)
        raise AssertionError("expected the socket to close")
    except ConnectionClosed as exc:
        assert exc.rcvd is not None and exc.rcvd.code == 4401


# ---------------------------------------------------------------- pilot gate


def test_pilot_gate():
    lead = client("lead@opsdesk.demo")
    d = lead.get("/api/pilot").json()
    gates = {g["key"]: g for g in d["gates"]}
    assert set(gates) == {"auto_link", "time_to_owner", "sla_breach"}
    assert gates["auto_link"]["detail"]["repeat_contacts"] > 0  # Journey A repeat contacts
    assert 0 < gates["time_to_owner"]["value"] < 5 and gates["time_to_owner"]["status"] == "pass"
    assert len(gates["sla_breach"]["trend"]) == 8
    assert d["verdict"] in ("go", "hold") and d["passing"] == sum(g["status"] == "pass" for g in d["gates"])

    original = d["settings"]
    try:
        strict = lead.put("/api/pilot/settings", json={"link_target": 0.6, "owner_minutes_target": 0.01, "breach_baseline": 0.01, "baseline_note": "test"}).json()
        g = {x["key"]: x for x in strict["gates"]}
        assert g["time_to_owner"]["status"] == "fail" and g["sla_breach"]["status"] == "fail" and strict["verdict"] == "hold"
        assert client("agent07@opsdesk.demo").get("/api/pilot").status_code == 403
        assert client("agent07@opsdesk.demo").put("/api/pilot/settings", json=original).status_code == 403
    finally:
        lead.put("/api/pilot/settings", json={k: original[k] for k in ("link_target", "owner_minutes_target", "breach_baseline", "baseline_note")})


# ---------------------------------------------------------------- kill switch


def _switch(lead, key: str, enabled: bool, reason: str = "e2e test"):
    r = lead.put(f"/api/automations/{key}", json={"enabled": enabled, "reason": reason})
    assert r.status_code == 200, r.text
    return r.json()


def test_kill_switch_pauses_routing_linking_and_classification():
    lead = client("lead@opsdesk.demo")
    sky = client("ops@skyline.demo")
    (tboh,) = _quiet_bookings()  # has one closed ticket, so a same-booking match exists
    try:
        _switch(lead, "auto_route", False, "Routing weights under review")
        _switch(lead, "auto_link", False, "Bad booking import")
        _switch(lead, "auto_classify", False, "Model check")
        t = sky.post("/api/tickets", json={"title": "Refund still missing", "description": "Refund for the cancelled stay", "tboh": tboh, "priority": "P2"}).json()
        agent = client("agent07@opsdesk.demo")
        d = read_ticket(agent, t["id"])
        assert d["assignee_id"] is None and d["status"] == "new"  # waits in triage
        assert d["case"] == [] and any(s["reason"].startswith(f"Same TBOH {tboh}") for s in d["suggested_links"])
        assert d["intent"] is None and d["intent_source"] == "auto_low"
        paused = [e["summary"] for e in d["timeline"] if e["kind"] == "paused"]
        assert len(paused) == 3
        assert agent.post(f"/api/tickets/{t['id']}/reroute").status_code == 409

        listing = lead.get("/api/automations").json()
        state = {a["key"]: a for a in listing["automations"]}
        assert not state["auto_route"]["enabled"] and state["auto_route"]["updated_by"].startswith("Sara")
        assert listing["history"][0]["reason"] == "Model check"
    finally:
        for key in ("auto_route", "auto_link", "auto_classify"):
            _switch(lead, key, True, "Back on after test")
    assert client("agent07@opsdesk.demo").post(f"/api/tickets/{t['id']}/reroute").json()["assignee_id"] is not None
    _resolve(t["id"])


def test_kill_switch_permissions():
    assert client("agent07@opsdesk.demo").put("/api/automations/auto_route", json={"enabled": False, "reason": "nope"}).status_code == 403
    assert client("agent07@opsdesk.demo").get("/api/automations").status_code == 200  # staff can see the state
    assert client("ops@skyline.demo").get("/api/automations").status_code == 403
    assert client("lead@opsdesk.demo").put("/api/automations/self_destruct", json={"enabled": False, "reason": "x y z"}).status_code == 404


# ---------------------------------------------------------------- email intake


def _inbound_secret() -> str:
    if os.environ.get("OPSDESK_INBOUND_SECRET"):
        return os.environ["OPSDESK_INBOUND_SECRET"]
    env = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
    with open(env, encoding="utf-8") as f:
        for line in f:
            if line.startswith("OPSDESK_INBOUND_SECRET="):
                return line.split("=", 1)[1].strip()
    raise AssertionError("OPSDESK_INBOUND_SECRET not configured")


def test_email_creates_ticket_dedupes_and_threads_replies():
    agent = client("agent03@opsdesk.demo")
    (tboh,) = _quiet_bookings()
    mid = f"<{uuid.uuid4()}@mail.skyline.demo>"
    email = {
        "message_id": mid, "from_email": "ops@skyline.demo", "from_name": "Farah",
        "subject": f"Late checkout for TBOH {tboh}",
        "body": "Hello,\nPlease arrange a late checkout till 4 pm for our guest.\n-- \nFarah",
    }
    first = httpx.post(f"{API}/api/inbound/email", json=email, headers={"X-Inbound-Secret": _inbound_secret()}).json()
    assert first["status"] == "ticket_created" and first["ticket_id"]
    t = agent.get(f"/api/tickets/{first['ticket_id']}").json()
    assert t["channel"] == "email" and t["tboh"] == tboh and t["requester_name"].startswith("Farah")
    assert t["description"] == "Hello,\nPlease arrange a late checkout till 4 pm for our guest."  # signature stripped
    assert t["intent"] == "special_request"

    # The provider retries the same email: recorded once, no second ticket.
    again = agent.post("/api/inbox/simulate", json=email).json()
    assert again["duplicate"] and again["ticket_id"] == first["ticket_id"]

    # A reply (In-Reply-To) lands on the same ticket as an agency reply.
    reply = agent.post("/api/inbox/simulate", json={**email, "message_id": None, "in_reply_to": mid, "subject": "Re: Refund pending", "body": "Any update?\n> The refund is still pending."}).json()
    assert reply["status"] == "appended" and reply["ticket_id"] == first["ticket_id"]
    t = agent.get(f"/api/tickets/{first['ticket_id']}").json()
    assert any(c["body"] == "Any update?" and c["visibility"] == "external" for c in t["comments"])

    # Another agency can't append to Skyline's ticket by quoting its number.
    sneaky = agent.post("/api/inbox/simulate", json={"from_email": "desk@globetrek.demo", "subject": f"[OpsDesk #{first['ticket_id']}] hello", "body": "hi"}).json()
    assert sneaky["status"] == "ticket_created" and sneaky["ticket_id"] != first["ticket_id"]

    # Resolve what this test opened, so a rerun starts clean and the queues stay free of test tickets.
    _resolve(first["ticket_id"], sneaky["ticket_id"])


def test_fresh_email_on_same_booking_and_issue_joins_the_open_ticket():
    agent = client("agent03@opsdesk.demo")
    lead = client("lead@opsdesk.demo")
    (tboh,) = _quiet_bookings()

    def booking_tickets() -> list[dict]:
        return lead.get("/api/tickets", params={"view": "all", "tboh": tboh, "limit": 500}).json()["items"]

    def send(subject: str, body: str) -> dict:
        return agent.post("/api/inbox/simulate", json={"from_email": "ops@skyline.demo", "from_name": "Farah", "subject": subject, "body": body}).json()

    first = send(f"Refund for TBOH {tboh} still pending", "The refund has still not been credited.")
    target = first["ticket_id"]
    before = len(booking_tickets())

    # A new email (not a reply) about the same booking and the same issue: no new ticket.
    urgent = send(f"URGENT refund for TBOH {tboh}", "Customer escalating, refund still not received.")
    assert urgent["status"] == "appended" and urgent["ticket_id"] == target, urgent
    assert len(booking_tickets()) == before
    t = agent.get(f"/api/tickets/{target}").json()
    assert t["intent"] == "refund_delay" and t["status"] in ("new", "open", "pending", "escalated")
    assert any(c["body"].startswith("Customer escalating") and c["visibility"] == "external" for c in t["comments"])
    assert t["priority"] in ("P1", "P2")  # urgent wording raised it from P3 (or the travel clock already had)

    # Same booking, different issue: still its own ticket.
    other = send(f"Change guest name on TBOH {tboh}", "Please correct the spelling of the lead guest name.")
    assert other["status"] == "ticket_created" and other["ticket_id"] != target
    _resolve(other["ticket_id"])

    # While auto-linking is paused, emails are not merged.
    try:
        _switch(lead, "auto_link", False)
        paused = send(f"Refund for TBOH {tboh}", "Still waiting on the refund.")
        assert paused["status"] == "ticket_created" and paused["ticket_id"] != target
    finally:
        _switch(lead, "auto_link", True)
    _resolve(paused["ticket_id"], target)


def test_email_unknown_sender_paused_intake_and_webhook_auth():
    lead = client("lead@opsdesk.demo")
    agent = client("agent03@opsdesk.demo")
    unknown = agent.post("/api/inbox/simulate", json={"from_email": "info@nobody.example", "subject": "Help", "body": "Booking issue"}).json()
    assert unknown["status"] == "unmatched" and unknown["ticket_id"] is None
    globetrek = next(a["id"] for a in agent.get("/api/agencies").json() if a["name"].startswith("Globetrek"))
    placed = agent.post(f"/api/inbox/{unknown['id']}/convert", json={"agency_id": globetrek}).json()
    assert placed["status"] == "converted" and placed["ticket_id"]

    try:
        _switch(lead, "email_intake", False, "Mailbox migration")
        held = agent.post("/api/inbox/simulate", json={"from_email": "desk@globetrek.demo", "subject": "Rate mismatch", "body": "Rate differs from the hotel"}).json()
        assert held["status"] == "held" and held["ticket_id"] is None
    finally:
        out = _switch(lead, "email_intake", True, "Migration done")
    assert out["released"] >= 1
    rows = {e["id"]: e for e in agent.get("/api/inbox").json()["emails"]}
    assert rows[held["id"]]["status"] == "ticket_created"

    assert httpx.post(f"{API}/api/inbound/email", json={"from_email": "a@b.example", "body": "x"}, headers={"X-Inbound-Secret": "wrong"}).status_code == 401
    assert client("ops@skyline.demo").post("/api/inbox/simulate", json={"from_email": "a@b.example", "body": "x"}).status_code == 403


def test_active_only_keeps_history_out_of_the_list():
    for who, view in (("lead@opsdesk.demo", "all"), ("ops@skyline.demo", "all")):
        c = client(who)
        everything = c.get("/api/tickets", params={"view": view, "limit": 500}).json()
        active = c.get("/api/tickets", params={"view": view, "active_only": "true", "limit": 500}).json()
        assert active["total"] < everything["total"]
        assert active["items"] and all(t["status"] in ("new", "open", "pending", "escalated") for t in active["items"])


def test_related_links_never_chain_two_bookings_into_one_case():
    sky, agent = client("ops@skyline.demo"), client("agent07@opsdesk.demo")
    first_booking, second_booking = _quiet_bookings(2)

    def raise_ticket(tboh: str, title: str) -> dict:
        r = sky.post("/api/tickets", json={"title": title, "description": f"{title} for TBOH {tboh}.", "tboh": tboh, "priority": "P3", "intent": "special_request"})
        assert r.status_code == 201, r.text
        return r.json()

    a = raise_ticket(first_booking, "Late checkout please")
    a_again = raise_ticket(first_booking, "Also need an extra bed")  # same booking: same case
    b = raise_ticket(second_booking, "Early check-in please")
    try:
        d = agent.get(f"/api/tickets/{b['id']}").json()
        link = next(s for s in d["suggested_links"] if s["ticket"]["id"] in (a["id"], a_again["id"]))
        d = agent.post(f"/api/tickets/{b['id']}/links/{link['link_id']}", json={"action": "confirm"}).json()

        # The confirmed ticket shows as related, and its booking's other ticket is not pulled in.
        assert [r["id"] for r in d["related"]] == [link["ticket"]["id"]]
        assert all(c["tboh"] == second_booking for c in d["case"])
        a_side = agent.get(f"/api/tickets/{a['id']}").json()
        assert a_again["id"] in [c["id"] for c in a_side["case"]]
        assert b["id"] not in [c["id"] for c in a_side["case"]]
    finally:
        _resolve(a["id"], a_again["id"], b["id"])


def test_csv_export_neutralises_formula_titles():
    sky = client("ops@skyline.demo")
    title = '=HYPERLINK("http://evil.example","refund")'
    t = sky.post("/api/tickets", json={"title": title, "description": "formula injection check", "priority": "P3"}).json()
    lead = client("lead@opsdesk.demo")
    _, body = _download(lead, {"format": "csv"})
    row = next(r for r in csv.reader(io.StringIO(body.lstrip("\ufeff"))) if r and r[0] == str(t["id"]))
    assert row[-1] == "'" + title  # plain text in a spreadsheet, not a live formula
    _, nd = _download(lead, {"format": "ndjson"})
    assert next(json.loads(x) for x in nd.splitlines() if json.loads(x)["id"] == t["id"])["title"] == title


def test_cost_meter_compares_against_zendesk_seats():
    lead = client("lead@opsdesk.demo")
    c = lead.get("/api/pilot/cost").json()
    staff = list(lead.get("/api/agents").json())  # agents and EMs
    assert c["seats"] >= len(staff)  # plus the lead
    assert c["zendesk_monthly"] == round(c["seats"] * c["assumptions"]["zendesk_seat_inr"], 2)
    assert c["opsdesk_monthly"] == round(c["infra_monthly"] + c["llm_projected_month"], 2)
    assert c["saving_monthly"] == round(c["zendesk_monthly"] - c["opsdesk_monthly"], 2)
    assert client("agent07@opsdesk.demo").get("/api/pilot/cost").status_code == 403


def test_money_at_stake_on_tickets_queues_and_insights():
    agent = client("agent03@opsdesk.demo")
    t = next(i for i in agent.get("/api/tickets", params={"view": "open"}).json()["items"] if i["tboh"] == "5520417")
    m = t["money"]
    assert m["amount"] == 184000 and m["currency"] == "INR" and m["kind"] == "stay_at_risk" and m["at_risk"]
    assert m["amount_inr"] == 184000

    by_money = agent.get("/api/tickets", params={"view": "open", "sort": "money"}).json()["items"]
    inr = [i["money"]["amount_inr"] for i in by_money if i["money"]]
    assert inr == sorted(inr, reverse=True) and inr

    lead = client("lead@opsdesk.demo")
    ins = lead.get("/api/insights", params={"days": 7}).json()
    assert ins["kpis"]["open_value_inr"] > 0
    assert any(th.get("open_value_inr", 0) > 0 for th in ins["themes"])

    globetrek = client("desk@globetrek.demo")  # the agency sees its own booking's value too
    mine = next(i for i in globetrek.get("/api/tickets").json()["items"] if i["tboh"] == "5520417")
    assert mine["money"]["amount"] == 184000


def test_proactive_case_for_a_booking_nobody_has_written_about():
    lead = client("lead@opsdesk.demo")
    lead.post("/api/proactive/run")  # the watch also runs every minute; this makes it now
    t = next(i for i in lead.get("/api/tickets", params={"view": "all", "tboh": "7731204"}).json()["items"])
    assert t["channel"] == "proactive" and t["priority"] == "P1"  # check-in within 24h
    d = lead.get(f"/api/tickets/{t['id']}").json()
    assert any(e["kind"] == "proactive" for e in d["timeline"])
    lotus = client("team@lotus.demo")  # the agency hears it from TBO first
    seen = lotus.get(f"/api/tickets/{t['id']}").json()
    assert any(c["author_label"] == "TBO Ops Desk" and c["visibility"] == "external" for c in seen["comments"])
    rerun = lead.post("/api/proactive/run").json()["opened"]
    assert all(o["tboh"] != "7731204" for o in rerun)  # never a second case for the same booking and rule


def test_booking_feed_supplier_cancellation_opens_one_case():
    lead = client("lead@opsdesk.demo")
    try:
        r = lead.post("/api/booking-feed/5520999", json={"status": "supplier_cancelled"}).json()
        assert [o["rule"] for o in r["opened"]] == ["supplier_cancelled"]
        again = lead.post("/api/booking-feed/5520999", json={"status": "supplier_cancelled"}).json()
        assert again["opened"] == []  # one case per booking and rule
        feed = {b["tboh"]: b for b in lead.get("/api/booking-feed").json()}
        assert feed["5520999"]["proactive"][0]["ticket_id"] == r["opened"][0]["ticket_id"]
    finally:
        lead.post("/api/booking-feed/5520999", json={"status": "confirmed"})
    assert client("desk@globetrek.demo").post("/api/booking-feed/5520999", json={"status": "confirmed"}).status_code == 403


def test_proactive_watch_respects_its_kill_switch():
    lead = client("lead@opsdesk.demo")
    try:
        _switch(lead, "proactive_cases", False, "Booking feed migration")
        paused = lead.post("/api/booking-feed/7730881", json={"status": "on request"}).json()
        assert paused["opened"] == []
    finally:
        _switch(lead, "proactive_cases", True, "Back on after test")
    resumed = lead.post("/api/booking-feed/7730881", json={"status": "on request"}).json()
    assert [o["rule"] for o in resumed["opened"]] == ["unconfirmed_near_checkin"]
    lead.post("/api/booking-feed/7730881", json={"status": "confirmed"})


def test_supplier_scorecard():
    agent = client("agent07@opsdesk.demo")
    sc = agent.get("/api/suppliers", params={"days": 30}).json()
    names = {s["name"]: s for s in sc["suppliers"]}
    blue = names["BlueWave Beds"]  # Journey C: the supplier answered the side conversation in 45 minutes
    assert blue["median_reply_hours"] is not None and blue["replies_measured"] >= 1
    assert 0 <= blue["score"] <= 100 and len(blue["factors"]) == 4
    assert round(100 - sum(f["points_lost"] for f in blue["factors"])) == blue["score"] or blue["score"] == 0
    assert any(h["name"] == "Corniche Pearl Hotel" for h in sc["hotels"])
    assert client("ops@skyline.demo").get("/api/suppliers").status_code == 403


def test_zz_disruption_mode_incident_lifecycle():
    """Runs last in this file: resolving the incident resolves Journey B's ticket."""
    lead = client("lead@opsdesk.demo")
    ov = lead.get("/api/incidents").json()
    sug = next(s for s in ov["suggestions"] if s["kind"] == "hotel" and s["key"] == "Marine Lights Hotel")
    assert sug["tickets"] >= 3 and sug["agencies"] >= 3
    assert client("ops@skyline.demo").post("/api/incidents", json={"kind": "hotel", "key": "Marine Lights Hotel"}).status_code == 403

    inc = lead.post("/api/incidents", json={"kind": "hotel", "key": "Marine Lights Hotel"}).json()
    assert inc["status"] == "open" and inc["owner"] and len(inc["members"]) >= 3 and inc["agencies"] >= 3
    assert lead.post("/api/incidents", json={"kind": "hotel", "key": "Marine Lights Hotel"}).status_code == 409
    assert all(s["key"] != "Marine Lights Hotel" for s in lead.get("/api/incidents").json()["suggestions"])

    sky = client("ops@skyline.demo")
    mine = next(m for m in inc["members"] if m["agency_name"] == "Skyline Travels")
    seen = sky.get(f"/api/tickets/{mine['id']}").json()
    assert seen["incident"]["title"] == inc["title"] and seen["incident"]["owner"] is None  # agencies don't see who
    assert any(e["kind"] == "incident_public" for e in seen["timeline"])

    upd = lead.post(f"/api/incidents/{inc['id']}/updates", json={"body": "We have moved every affected guest to the Sea Breeze, 5 minutes away, at TBO's cost."}).json()
    assert upd["updates"][-1]["tickets"] == len(inc["members"])
    assert any("Sea Breeze" in c["body"] for c in sky.get(f"/api/tickets/{mine['id']}").json()["comments"])

    joined = sky.post("/api/tickets", json={"title": "Another guest refused at Marine Lights", "description": "Same hotel, same problem.", "tboh": "4473555", "priority": "P2"}).json()
    assert lead.get(f"/api/tickets/{joined['id']}").json()["incident"]["id"] == inc["id"]  # joined on arrival

    done = lead.post(f"/api/incidents/{inc['id']}/resolve", json={"body": "All guests rehoused; the hotel has confirmed tonight's arrivals.", "resolve_tickets": True}).json()
    assert done["status"] == "resolved" and done["open_tickets"] == 0


def test_tracker_self_service_and_traveller_link():
    sky = client("ops@skyline.demo")
    on_track = sky.get("/api/track/4471777", params={"source": "new_ticket"}).json()
    assert on_track["refund"]["status"] == "with_supplier" and on_track["advice"]["needs_ticket"] is False
    late = sky.get("/api/track/4471882").json()
    assert late["refund"]["late"] and late["open_cases"] and "already open" in late["advice"]["text"]
    assert {b["tboh"] for b in sky.get("/api/track").json()} >= {"4471777", "4471905", "4471882"}
    assert client("desk@globetrek.demo").get("/api/track/4471777").status_code == 404  # RLS

    link = sky.post("/api/track/4471777/link").json()
    pub = httpx.get(f"{API}/api{link['path'].replace('/t/', '/public/track/')}").json()  # no sign-in
    assert pub["tboh"] == "4471777" and "amount" not in pub["refund"] and "open_cases" not in pub
    assert httpx.get(f"{API}/api/public/track/4471777.9999999999.forged").status_code == 404

    stats = client("lead@opsdesk.demo").get("/api/track/stats").json()
    assert stats["lookups"] >= 2 and stats["avoided"] >= 1 and stats["traveller_views"] >= 1
    assert sky.get("/api/track/stats").status_code == 403


def test_refund_move_updates_open_tickets_on_the_booking():
    lead, sky = client("lead@opsdesk.demo"), client("ops@skyline.demo")
    t = sky.post("/api/tickets", json={"title": "Refund timing for 4471905", "description": "When will the refund for 4471905 arrive?", "tboh": "4471905", "priority": "P3"}).json()
    try:
        r = lead.post("/api/booking-feed/4471905/refund", json={"stage": "approved", "eta_days": 2}).json()
        assert r["tickets_told"] == 1
        seen = sky.get(f"/api/tickets/{t['id']}").json()
        assert any("Refund update for booking 4471905" in c["body"] for c in seen["comments"])
    finally:
        lead.post("/api/booking-feed/4471905/refund", json={"stage": "credited"})
        lead.patch(f"/api/tickets/{t['id']}", json={"status": "resolved"})


def test_multilingual_desk_translations_are_for_staff_only():
    lead, nor = client("lead@opsdesk.demo"), client("help@northwind.demo")
    t = next(i for i in lead.get("/api/tickets", params={"view": "all", "tboh": "6610808"}).json()["items"])
    d = lead.get(f"/api/tickets/{t['id']}").json()
    assert d["language"] == "es" and d["translation"]["title"].startswith("The hotel is charging us")
    assert any(c["translation_status"] == "sent" and c["translation"] for c in d["comments"])  # Clara's English kept
    seen = nor.get(f"/api/tickets/{t['id']}").json()
    assert seen["translation"] is None and all(c["translation"] is None for c in seen["comments"])

    # Without an AI provider the desk says translation is off instead of failing silently.
    r = lead.post("/api/translate", json={"text": "We have it in writing.", "target": "es"})
    assert r.status_code in (200, 503)
    assert nor.post("/api/translate", json={"text": "x", "target": "es"}).status_code == 403

    # A reply the agent previewed in Spanish: the agency reads Spanish, the English stays beside it.
    sent = lead.post(f"/api/tickets/{t['id']}/comments", json={
        "body": "Os lo enviamos por escrito ahora mismo.", "original": "We are sending it in writing right now.", "language": "es",
    }).json()
    mine = sent["comments"][-1]
    assert mine["language"] == "es" and mine["translation"] == "We are sending it in writing right now."
    assert nor.get(f"/api/tickets/{t['id']}").json()["comments"][-1]["body"] == "Os lo enviamos por escrito ahora mismo."


def test_a_hindi_ticket_goes_to_a_hindi_speaker():
    glo = client("desk@globetrek.demo")
    t = glo.post("/api/tickets", json={
        "title": "होटल ने हमारी बुकिंग की पुष्टि नहीं की",
        "description": "मेहमान परसों पहुँच रहे हैं और होटल के पास हमारी बुकिंग नहीं है। कृपया जल्दी पुष्टि करें।",
        "priority": "P3",
    }).json()
    d = read_ticket(client("lead@opsdesk.demo"), t["id"])
    assert d["language"] == "hi"
    assert "speaks Hindi" in (d["routing_reason"] or "")
    assert d["assignee_name"].startswith(("Rohan", "Aisha"))  # the agents who speak Hindi


def test_lead_sets_team_languages():
    lead = client("lead@opsdesk.demo")
    clara = next(a for a in lead.get("/api/agents").json() if a["name"].startswith("Clara"))
    assert "fr" in clara["languages"]
    try:
        r = lead.patch(f"/api/agents/{clara['id']}", json={"languages": ["en", "de", "fr", "es"]}).json()
        assert r["languages"] == ["en", "de", "fr", "es"] and r["available"] == clara["available"]
        assert lead.patch(f"/api/agents/{clara['id']}", json={"languages": ["xx"]}).status_code == 422
        assert client("agent11@opsdesk.demo").patch(f"/api/agents/{clara['id']}", json={"languages": ["en"]}).status_code == 403
    finally:
        lead.patch(f"/api/agents/{clara['id']}", json={"languages": clara["languages"]})


def test_account_tiers_shape_the_sla():
    lead = client("lead@opsdesk.demo")
    ov = lead.get("/api/accounts").json()
    by_name = {a["name"]: a for a in ov["accounts"]}
    assert by_name["Globetrek Holidays"]["tier"] == "platinum" and by_name["Globetrek Holidays"]["targets"]["P2"] == 4.0
    assert [t["key"] for t in ov["tiers"]] == ["platinum", "gold", "silver"]
    assert client("desk@globetrek.demo").get("/api/accounts").status_code == 403
    assert client("desk@globetrek.demo").get("/api/accounts/mine").json()["tier_label"] == "Platinum"

    nor_id = by_name["Northwind Journeys"]["id"]
    assert client("agent11@opsdesk.demo").patch(f"/api/accounts/{nor_id}", json={"tier": "platinum"}).status_code == 403
    try:
        r = lead.patch(f"/api/accounts/{nor_id}", json={"tier": "platinum"}).json()
        assert r["tier"] == "platinum"
        t = client("help@northwind.demo").post("/api/tickets", json={"title": "Room type change", "description": "Please change the room type to a twin for our guests next month.", "priority": "P3"}).json()
        d = lead.get(f"/api/tickets/{t['id']}").json()
        assert d["agency_tier"] == "platinum" and d["sla"]["basis"].startswith("Platinum P3 target 12h")
    finally:
        lead.patch(f"/api/accounts/{nor_id}", json={"tier": "silver"})


def _wait_for(fn, timeout: float = 25.0):
    deadline = time.monotonic() + timeout
    while True:
        out = fn()
        if out or time.monotonic() > deadline:
            return out
        time.sleep(0.5)


def test_partner_api_key_acts_as_the_agency_only():
    lot = client("team@lotus.demo")
    created = lot.post("/api/partner/keys", json={"name": "Lotus booking engine"}).json()
    key = created["key"]
    assert key.startswith("odk_") and "key" not in lot.get("/api/partner/keys").json()[0]  # shown once
    api = httpx.Client(base_url=API, timeout=20, headers={"Authorization": f"Bearer {key}"})
    try:
        t = api.post("/api/tickets", json={"title": "Raised by our booking engine", "description": "Automatic ticket from the Lotus booking engine for a rate mismatch.", "priority": "P3"})
        assert t.status_code == 201 and t.json()["agency_name"] == "Lotus Trails"
        names = {i["agency_name"] for i in api.get("/api/tickets").json()["items"]}
        assert names == {"Lotus Trails"}  # row-level security, as in the portal
        assert api.post("/api/partner/keys", json={"name": "sneaky"}).status_code == 403  # keys can't make keys
        assert client("lead@opsdesk.demo").post("/api/partner/keys", json={"name": "x"}).status_code == 403  # agencies only
    finally:
        lot.delete(f"/api/partner/keys/{created['id']}")
    assert api.get("/api/tickets").status_code == 401  # revoked


def test_webhooks_are_signed_and_delivered():
    lot = client("team@lotus.demo")
    assert lot.post("/api/partner/webhooks", json={"url": "http://insecure.example/hook"}).status_code == 422
    hook = lot.post("/api/partner/webhooks", json={"url": "test-receiver", "events": ["ticket.created"]}).json()
    assert hook["secret"].startswith("whsec_")
    try:
        t = lot.post("/api/tickets", json={"title": "Webhook check", "description": "Please confirm the late check-out for our guest.", "priority": "P3"}).json()
        got = _wait_for(lambda: [r for r in lot.get("/api/partner/receipts").json() if r["body"].get("ticket", {}).get("id") == t["id"]])
        assert got and got[0]["event"] == "ticket.created" and got[0]["signature_ok"]
        lot.post(f"/api/partner/webhooks/{hook['id']}/test")
        assert _wait_for(lambda: [r for r in lot.get("/api/partner/receipts").json() if r["event"] == "ping"])
        hooks = lot.get("/api/partner/webhooks").json()["webhooks"]
        assert any(d["status"] == "sent" and d["code"] == 200 for h in hooks for d in h["deliveries"])
        others = client("ops@skyline.demo").get("/api/partner/receipts").json()
        assert all(r["body"].get("ticket", {}).get("id") != t["id"] for r in others)  # RLS
    finally:
        lot.delete(f"/api/partner/webhooks/{hook['id']}")


def test_supplier_portal_magic_link_confirms_the_booking():
    lead, sky = client("lead@opsdesk.demo"), client("ops@skyline.demo")
    t = next(i for i in lead.get("/api/tickets", params={"view": "all", "tboh": "4472610"}).json()["items"])
    d = lead.get(f"/api/tickets/{t['id']}").json()
    th = d["side_threads"][0]
    supplier = next(p for p in th["participants"] if p["kind"] == "supplier")
    base = f"/api/tickets/{t['id']}/threads/{th['id']}/participants/{supplier['id']}/link"
    assert sky.post(base).status_code == 403  # staff only
    path = lead.post(base).json()["path"]
    url = f"{API}/api/public/supplier/{path.removeprefix('/s/')}"
    try:
        seen = httpx.get(url).json()  # no sign-in
        assert seen["you"]["name"] == supplier["name"] and seen["booking"]["tboh"] == "4472610"
        assert "Skyline" not in str(seen)  # the supplier never learns the agency
        assert httpx.post(url, json={"action": "confirmed", "body": ""}).status_code == 422  # number required
        done = httpx.post(url, json={"action": "confirmed", "confirmation_number": "HCN-88231"}).json()
        assert done["messages"][-1]["mine"] and "HCN-88231" in done["messages"][-1]["body"]

        staff = lead.get(f"/api/tickets/{t['id']}").json()
        msg = staff["side_threads"][0]["messages"][-1]
        assert msg["via"] == "portal" and msg["direction"] == "inbound"
        assert staff["side_threads"][0]["participants"][0]["portal_seen_at"]
        agency = sky.get(f"/api/tickets/{t['id']}").json()
        assert any(e["kind"] == "booking_confirmed" for e in agency["timeline"])  # the agency hears it
        assert not any(e["kind"] == "side_reply" for e in agency["timeline"])  # but not the supplier thread
        feed = {b["tboh"]: b for b in lead.get("/api/booking-feed").json()}
        assert feed["4472610"]["status"] == "confirmed"

        lead.post(f"{base}/revoke")
        assert httpx.get(url).status_code == 404  # withdrawn
    finally:
        lead.post("/api/booking-feed/4472610", json={"status": "on request"})


def test_satisfaction_survey_reopens_when_not_solved():
    lead, lot = client("lead@opsdesk.demo"), client("team@lotus.demo")
    t = lot.post("/api/tickets", json={"title": "Breakfast missing from voucher", "description": "The voucher for our guest does not show breakfast, but the booking includes it.", "priority": "P3"}).json()
    read_ticket(lead, t["id"])
    assert lot.post(f"/api/tickets/{t['id']}/survey", json={"csat": 5, "effort": 5}).status_code == 409  # not resolved yet
    lead.patch(f"/api/tickets/{t['id']}", json={"status": "resolved"})
    assert lot.get(f"/api/tickets/{t['id']}").json()["survey"] == {"state": "due"}
    assert lead.post(f"/api/tickets/{t['id']}/survey", json={"csat": 5, "effort": 5}).status_code == 403  # agencies rate, not staff

    r = lot.post(f"/api/tickets/{t['id']}/survey", json={"csat": 2, "effort": 1, "solved": False, "comment": "The voucher still has no breakfast."}).json()
    assert r["status"] == "open" and r["survey"]["state"] == "answered"  # not solved: reopened
    d = lead.get(f"/api/tickets/{t['id']}").json()
    assert d["survey"]["csat"] == 2 and any(e["kind"] == "survey" for e in d["timeline"])

    rep = lead.get("/api/satisfaction").json()
    assert rep["total"]["answered"] >= 1 and any(x["ticket_id"] == t["id"] for x in rep["low"])
    assert client("agent03@opsdesk.demo").get("/api/satisfaction").status_code == 403
    assert httpx.get(f"{API}/api/public/survey/{t['id']}.9999999999.forged").status_code == 404


def test_journey_a_low_score_is_on_the_resolved_ticket():
    lead = client("lead@opsdesk.demo")
    items = lead.get("/api/tickets", params={"view": "all", "tboh": "4471882"}).json()["items"]
    first = min(items, key=lambda i: i["id"])
    s = lead.get(f"/api/tickets/{first['id']}").json()["survey"]
    assert s["state"] == "answered" and s["csat"] == 2 and "day 4" in s["comment"]


def test_pending_pauses_the_sla_and_the_pause_is_added_back():
    lead, lot = client("lead@opsdesk.demo"), client("team@lotus.demo")
    seeded = next(i for i in lead.get("/api/tickets", params={"view": "all", "tboh": "7731900"}).json()["items"])
    assert seeded["sla"]["state"] == "paused"
    assert all(i["id"] != seeded["id"] for i in lead.get("/api/tickets", params={"view": "at_risk"}).json()["items"])

    t = lot.post("/api/tickets", json={"title": "Extra bed for a child", "description": "Please add an extra bed for a 6 year old to our booking.", "priority": "P3"}).json()
    read_ticket(lead, t["id"])
    before = lead.get(f"/api/tickets/{t['id']}").json()["sla"]["due_at"]
    p = lead.patch(f"/api/tickets/{t['id']}", json={"status": "pending"}).json()
    assert p["sla"]["state"] == "paused" and p["sla"]["paused_since"]
    time.sleep(2)
    lot.post(f"/api/tickets/{t['id']}/comments", json={"body": "The child is 6; one extra bed please."})
    after = lead.get(f"/api/tickets/{t['id']}").json()
    assert after["status"] == "open" and after["sla"]["state"] != "paused" and after["sla"]["due_at"] > before


def test_sla_calendar_holidays_move_p3_deadlines():
    lead = client("lead@opsdesk.demo")
    cal = lead.get("/api/calendar").json()
    apac = next(r for r in cal["regions"] if r["code"] == "APAC")
    assert any(h["name"] == "Christmas Day" for h in apac["holidays"])
    # The next working day: tomorrow, unless it is already a holiday (as Christmas is on 24 December).
    taken = {h["day"] for h in apac["holidays"]}
    working = (datetime.now(UTC) + timedelta(days=1)).date()
    while working.isoformat() in taken:
        working += timedelta(days=1)
    day, before = working.isoformat(), apac["preview"]["P3"]["added_hours"]
    assert client("team@lotus.demo").post("/api/calendar", json={"region": "APAC", "day": day, "name": "x"}).status_code == 403
    added = lead.post("/api/calendar", json={"region": "APAC", "day": day, "name": "Test holiday"})
    assert added.status_code == 201
    try:
        assert lead.post("/api/calendar", json={"region": "APAC", "day": day, "name": "again"}).status_code == 409
        apac = next(r for r in lead.get("/api/calendar").json()["regions"] if r["code"] == "APAC")
        assert apac["preview"]["P3"]["added_hours"] > before and "Test holiday" in apac["preview"]["P3"]["basis"]
    finally:
        lead.delete(f"/api/calendar/{added.json()['id']}")


def test_shift_handover_brief_and_note():
    lead, rohan = client("lead@opsdesk.demo"), client("agent03@opsdesk.demo")
    mine = rohan.get("/api/handover").json()
    assert mine["user"]["name"].startswith("Rohan") and mine["items"] and mine["headline"].endswith(".")
    assert {i["group"] for i in mine["items"]} <= {"act", "waiting", "watch"}
    clara_id = next(a["id"] for a in lead.get("/api/agents").json() if a["name"].startswith("Clara"))
    assert rohan.get("/api/handover", params={"user_id": clara_id}).status_code == 403  # only leads/EMs for others
    assert rohan.post("/api/handover/summary", json={}).status_code in (200, 503)
    assert rohan.post("/api/handover", json={"reassign": True}).status_code == 422  # reassign to whom?

    priya_id = next(a["id"] for a in lead.get("/api/agents").json() if a["name"].startswith("Priya"))
    r = rohan.post("/api/handover", json={"to_user_id": priya_id, "note": "Supplier desk closes at 22:00."}).json()
    assert r["tickets"] == len(mine["items"]) and r["reassigned"] == 0
    first = mine["items"][0]["id"]
    d = lead.get(f"/api/tickets/{first}").json()
    note = [c for c in d["comments"] if c["visibility"] == "internal"][-1]
    assert note["body"].startswith("Handover from Rohan") and "22:00" in note["body"]
    assert d["assignee_name"].startswith("Rohan")  # not reassigned
    priya = client("agent22@opsdesk.demo")
    assert any(h["for_me"] for h in priya.get("/api/handover/history").json())
    assert any(n["kind"] == "handover" for n in priya.get("/api/alerts").json()["items"])


def test_journey_a_skipped_the_reminder_step():
    lead, sky = client("lead@opsdesk.demo"), client("ops@skyline.demo")
    first = min(lead.get("/api/tickets", params={"view": "all", "tboh": "4471882"}).json()["items"], key=lambda i: i["id"])
    pb = lead.get(f"/api/tickets/{first['id']}").json()["playbook"]
    assert pb["name"] == "Refund delay" and pb["done"] == 3
    assert any("reminder" in m.lower() for m in pb["missing_required"])
    assert sky.get(f"/api/tickets/{first['id']}").json()["playbook"] is None  # staff only


def test_playbook_steps_act_in_one_click():
    lead, sky = client("lead@opsdesk.demo"), client("ops@skyline.demo")
    t = sky.post("/api/tickets", json={"title": "Refund not received", "description": "We cancelled in time last week and the refund has not arrived.", "priority": "P3", "intent": "refund_delay", "tboh": "4471950"}).json()
    read_ticket(lead, t["id"])
    steps = {s["position"]: s for s in lead.get(f"/api/tickets/{t['id']}").json()["playbook"]["steps"]}
    base = f"/api/tickets/{t['id']}/playbook"
    tpl = lead.post(f"{base}/{steps[3]['id']}", json={"run": True}).json()
    assert tpl["result"]["type"] == "template" and "4471950" in tpl["result"]["text"]
    rem = lead.post(f"{base}/{steps[4]['id']}", json={"run": True}).json()
    assert rem["result"]["type"] == "reminder"
    pend = lead.post(f"{base}/{steps[5]['id']}", json={"run": True}).json()
    assert pend["status"] == "pending" and pend["playbook"]["done"] == 3
    assert lead.post(f"{base}/{steps[3]['id']}", json={"done": False}).json()["playbook"]["done"] == 2  # untick
    assert sky.post(f"{base}/{steps[1]['id']}", json={}).status_code == 403

    lead.patch(f"/api/tickets/{t['id']}", json={"status": "resolved"})
    tl = lead.get(f"/api/tickets/{t['id']}").json()["timeline"]
    assert any(e["kind"] == "playbook" and e["summary"].startswith("Resolved with") for e in tl)
    ov = lead.get("/api/playbooks").json()
    refund = next(p for p in ov["playbooks"] if p["intent"] == "refund_delay")
    assert "skipped" in refund["metrics"]


def test_lead_edits_a_playbook():
    lead = client("lead@opsdesk.demo")
    pb = next(p for p in lead.get("/api/playbooks").json()["playbooks"] if p["intent"] == "payment_issue")
    steps = [{"id": s["id"], "text": s["text"], "required": s["required"], "action": s["action"]} for s in pb["steps"]]
    assert client("agent03@opsdesk.demo").put(f"/api/playbooks/{pb['id']}", json={"name": pb["name"], "steps": steps}).status_code == 403
    bad = [*steps, {"text": "Email finance", "required": False, "action": {"type": "email"}}]
    assert lead.put(f"/api/playbooks/{pb['id']}", json={"name": pb["name"], "steps": bad}).status_code == 422
    try:
        added = [*steps, {"text": "Log the correction reference on the ticket", "required": False, "action": None}]
        r = lead.put(f"/api/playbooks/{pb['id']}", json={"name": pb["name"], "steps": added}).json()
        assert len(r["steps"]) == len(steps) + 1 and r["updated_by"].startswith("Sara")
    finally:
        lead.put(f"/api/playbooks/{pb['id']}", json={"name": pb["name"], "steps": steps})


def test_promise_ledger_tracks_what_we_told_the_agency():
    lead, sky = client("lead@opsdesk.demo"), client("ops@skyline.demo")
    first = min(lead.get("/api/tickets", params={"view": "all", "tboh": "4471882"}).json()["items"], key=lambda i: i["id"])
    broken = lead.get(f"/api/tickets/{first['id']}").json()["promises"]
    assert broken and broken[0]["phrase"] == "within 48 hours" and broken[0]["status"] == "broken"
    assert sky.get(f"/api/tickets/{first['id']}").json()["promises"] == []  # staff only
    assert sky.get("/api/promises").status_code == 403

    t = sky.post("/api/tickets", json={"title": "Voucher missing breakfast", "description": "The voucher does not show breakfast.", "priority": "P3"}).json()
    read_ticket(lead, t["id"])
    d = lead.post(f"/api/tickets/{t['id']}/comments", json={"body": "Thanks. We will confirm with the hotel and update you within 3 hours."}).json()
    (pr,) = d["promises"]
    assert pr["phrase"] == "within 3 hours" and pr["status"] == "open"
    assert any(x["id"] == pr["id"] for x in lead.get("/api/promises", params={"scope": "all"}).json()["open"])
    assert lead.post(f"/api/promises/{pr['id']}", json={"action": "kept"}).json()["status"] == "kept"
    assert lead.post(f"/api/promises/{pr['id']}", json={"action": "withdraw"}).status_code == 409
    lead.post(f"/api/tickets/{t['id']}/comments", json={"body": "Noted, thank you."})  # no time commitment, no promise
    assert len(lead.get(f"/api/tickets/{t['id']}").json()["promises"]) == 1


def test_case_history_reads_every_linked_ticket():
    agent, sky = client("agent07@opsdesk.demo"), client("ops@skyline.demo")
    tickets = sorted(agent.get("/api/tickets", params={"view": "all", "tboh": "4471882"}).json()["items"], key=lambda i: i["id"])
    first, latest = tickets[0], tickets[-1]
    h = agent.get(f"/api/tickets/{latest['id']}/history").json()
    assert h["tboh"] == "4471882" and h["linked"] >= 1 and h["contacts"] >= 2
    assert "about booking 4471882" in h["headline"]
    assert any("“within 48 hours”" in p and "not kept" in p for p in h["points"])  # Journey A's broken promise
    assert any(p.startswith(f"#{first['id']} ") and "rated 2/5" in p for p in h["points"])  # the earlier ticket's rating
    assert "do not repeat it" in h["advice"]
    assert sky.get(f"/api/tickets/{latest['id']}/history").status_code == 403  # staff only
    s = agent.post(f"/api/tickets/{latest['id']}/history/summary")
    assert s.status_code in (200, 502, 503)  # 503 when no AI provider is set up
    if s.status_code == 503:
        assert h["ai_available"] is False


def test_any_update_is_answered_at_once_with_the_real_status():
    sky, lead = client("ops@skyline.demo"), client("lead@opsdesk.demo")
    t = sky.post("/api/tickets", json={"title": "Voucher shows the wrong dates", "description": "The voucher says 12 to 14 Dec; we booked 14 to 16 Dec.", "priority": "P3"}).json()
    owner = read_ticket(lead, t["id"])["assignee_name"]
    d = sky.post(f"/api/tickets/{t['id']}/comments", json={"body": "Any update on this please?"}).json()
    auto = [c for c in d["comments"] if c.get("source") == "auto_status"]
    assert len(auto) == 1 and auto[0]["author_label"] == "TBO Ops Desk (automatic update)"
    assert f"case #{t['id']} stands right now" in auto[0]["body"] and "You don't need to send another message." in auto[0]["body"]
    if owner:
        assert f"{owner} is handling it." in auto[0]["body"]
    assert any(e["kind"] == "auto_reply" for e in d["timeline"])
    # a second chaser within 4 hours waits for a person; a real request is never answered automatically
    d = sky.post(f"/api/tickets/{t['id']}/comments", json={"body": "Still waiting, any update?"}).json()
    d = sky.post(f"/api/tickets/{t['id']}/comments", json={"body": "Any update? Also please change the dates on the voucher."}).json()
    assert sum(1 for c in d["comments"] if c.get("source") == "auto_status") == 1
    # it is not our update: the case history still counts the agency chasing
    h = lead.get(f"/api/tickets/{t['id']}/history").json()
    assert any("answered 1 request for an update automatically" in p for p in h["points"])


def test_agency_health_ranks_every_agency_for_leads():
    lead, agent = client("lead@opsdesk.demo"), client("agent07@opsdesk.demo")
    rows = lead.get("/api/accounts/health").json()["agencies"]
    names = {r["name"] for r in rows}
    assert {"Skyline Travels", "Globetrek Holidays", "Northwind Journeys", "Lotus Trails"} <= names
    assert [r["score"] for r in rows] == sorted(r["score"] for r in rows)  # least healthy first
    sky = next(r for r in rows if r["name"] == "Skyline Travels")
    assert any("promise" in x["why"] for x in sky["reasons"])  # Journey A's broken "48 hours"
    assert agent.get("/api/accounts/health").status_code == 403
    assert client("ops@skyline.demo").get("/api/accounts/health").status_code == 403
    h = lead.get("/api/tickets/1002").json().get("agency_health")
    assert h is None or (h["level"] in ("watch", "at_risk") and h["reasons"])
    assert client("ops@skyline.demo").get("/api/tickets/1002").json().get("agency_health") is None  # staff only


def test_cost_of_misses_is_for_leads_and_ems():
    lead = client("lead@opsdesk.demo")
    r = lead.get("/api/pilot/breach-cost").json()
    assert r["days"] == 30 and r["lines"][1]["count"] >= 1  # Journey A's broken promise
    assert client("agent07@opsdesk.demo").get("/api/pilot/breach-cost").status_code == 403


def test_learned_replies_are_for_leads_and_ems():
    lead = client("lead@opsdesk.demo")
    r = lead.get("/api/templates/learned").json()
    assert r["window_days"] == 90 and isinstance(r["proposals"], list)
    assert lead.post("/api/templates/learned/0000000000000000/approve", json={}).status_code == 404
    assert client("agent07@opsdesk.demo").get("/api/templates/learned").status_code == 403


def test_staffing_forecast_is_for_leads_and_ems():
    r = client("lead@opsdesk.demo").get("/api/agents/staffing").json()
    assert r["regions"] and all(len(x["slots"]) == 24 for x in r["regions"])
    assert all(w["text"].endswith(" time") for w in r["shortfalls"])
    assert client("agent07@opsdesk.demo").get("/api/agents/staffing").status_code == 403


def test_pending_on_a_supplier_pauses_with_a_limit_and_their_answer_reopens():
    sky, lead = client("ops@skyline.demo"), client("lead@opsdesk.demo")
    t = sky.post("/api/tickets", json={"title": "Pool access for the guest", "description": "Please confirm pool access.", "priority": "P3"}).json()
    read_ticket(lead, t["id"])
    d = lead.patch(f"/api/tickets/{t['id']}", json={"status": "pending", "pending_on": "supplier"}).json()
    assert d["status"] == "pending" and d["pending_on"] == "supplier" and d["sla"]["state"] == "paused"
    assert any("waiting on a supplier" in e["summary"] for e in d["timeline"])
    d = lead.patch(f"/api/tickets/{t['id']}", json={"pending_on": "team"}).json()
    assert d["pending_on"] == "team" and any("Now waiting on another TBO team" in e["summary"] for e in d["timeline"])
    d = lead.patch(f"/api/tickets/{t['id']}", json={"pending_on": "supplier"}).json()
    th = lead.post(f"/api/tickets/{t['id']}/threads", json={
        "subject": "Pool access", "body": "Please confirm pool access for the guest.",
        "recipients": [{"name": "Desk", "email": "desk@pool-test.example", "kind": "supplier"}]}).json()["side_threads"][0]
    pid = th["participants"][0]["id"]
    d = lead.post(f"/api/tickets/{t['id']}/threads/{th['id']}/messages", json={"body": "Pool access confirmed.", "direction": "inbound", "from_participant_id": pid}).json()
    assert d["status"] == "open" and d["pending_on"] is None  # the supplier answered


def test_archive_months_follow_row_level_security():
    lead, sky = client("lead@opsdesk.demo"), client("ops@skyline.demo")
    r = lead.get("/api/exports/archive").json()
    assert r["after_days"] >= 30 and isinstance(r["months"], list)
    assert sky.get("/api/exports/archive").status_code == 200
    assert all(m["agency"] == "Skyline Travels" for m in sky.get("/api/exports/archive").json()["months"])
    assert sky.get("/api/exports/archive/1/1999-01").status_code == 404
    assert lead.get("/api/exports/archive/1/not-a-month").status_code == 422
    assert client("agent07@opsdesk.demo").get("/api/exports/archive").status_code == 403


def test_a_group_booking_is_one_case_and_reconfirms_in_one_click():
    lead, lotus = client("lead@opsdesk.demo"), client("team@lotus.demo")
    first = lead.get("/api/tickets", params={"view": "all", "tboh": "7720107"}).json()["items"][0]
    g = lead.get(f"/api/tickets/{first['id']}/group").json()
    assert g["group_ref"] == "GRP-7720" and g["counts"]["rooms"] == 8 and g["counts"]["confirmed"] == 6
    assert g["can_reconfirm"] == 2 and next(r for r in g["rooms"] if r["this"])["tboh"] == "7720107"
    assert lead.post(f"/api/tickets/{first['id']}/group/reconfirm").json()["asked"] == 2
    assert lead.post(f"/api/tickets/{first['id']}/group/reconfirm").json()["asked"] == 0  # already asked
    # Another room's ticket joins the same case.
    t = lotus.post("/api/tickets", json={"title": "Room 7720103 needs a cot", "description": "Please add a baby cot.",
                                         "tboh": "7720103", "priority": "P3"}).json()
    d = read_ticket(lead, t["id"])
    assert first["id"] in [c["id"] for c in d["case"]]
    assert lotus.get(f"/api/tickets/{first['id']}/group").status_code == 403  # staff only
    tick = lead.get("/api/tickets", params={"view": "all", "tboh": "4471882"}).json()["items"][0]
    assert lead.get(f"/api/tickets/{tick['id']}/group").json() is None  # not a group booking


def test_arrival_radar_and_hotel_reconfirmation():
    lead, sky = client("lead@opsdesk.demo"), client("ops@skyline.demo")
    assert sky.get("/api/arrivals").status_code == 403
    radar = {a["tboh"]: a for a in lead.get("/api/arrivals").json()["arrivals"]}
    assert radar["4472610"]["level"] == "high" and "Not confirmed yet" in radar["4472610"]["reasons"]  # Journey C
    assert radar["4471300"]["level"] == "low"

    r = lead.post("/api/arrivals/4472610/reconfirm").json()
    url = f"{API}/api/public/reconfirm/{r['path'].removeprefix('/c/')}"
    seen = httpx.get(url).json()  # the hotel, no sign-in
    assert seen["booking"]["tboh"] == "4472610" and "Skyline" not in str(seen)
    assert httpx.post(url, json={"confirmed": True}).status_code == 422  # number needed
    done = httpx.post(url, json={"confirmed": True, "confirmation_number": "CP-55120"}).json()
    assert done["status"] == "confirmed"
    after = {a["tboh"]: a for a in lead.get("/api/arrivals").json()["arrivals"]}
    assert after["4472610"]["risk"] == 0 and after["4472610"]["reconfirmation"]["confirmation_number"] == "CP-55120"
    t = next(i for i in sky.get("/api/tickets").json()["items"] if i["tboh"] == "4472610")
    assert any(e["kind"] == "reconfirm" for e in sky.get(f"/api/tickets/{t['id']}").json()["timeline"])  # the agency hears it
    assert httpx.post(url, json={"confirmed": True, "confirmation_number": "again"}).status_code == 422

    # A problem reported by the hotel opens a proactive case for a booking nobody wrote about.
    p = lead.post("/api/arrivals/6610300/reconfirm").json()
    purl = f"{API}/api/public/reconfirm/{p['path'].removeprefix('/c/')}"
    httpx.post(purl, json={"confirmed": False, "note": "We are overbooked tonight; we can offer our sister hotel."})
    case = next(i for i in lead.get("/api/tickets", params={"view": "all", "tboh": "6610300"}).json()["items"])
    assert case["channel"] == "proactive"
    lead.post("/api/booking-feed/4472610", json={"status": "on request"})  # leave Journey C as seeded


def test_plan_b_rebooks_the_guest_nearby():
    lead, glo = client("lead@opsdesk.demo"), client("desk@globetrek.demo")
    t = glo.post("/api/tickets", json={"title": "Guest refused at Marine Lights tonight", "description": "The hotel says it is overbooked and refuses check-in.", "tboh": "5520300", "priority": "P2", "intent": "supplier_no_show"}).json()
    read_ticket(lead, t["id"])
    assert glo.get(f"/api/tickets/{t['id']}/planb").status_code == 403
    pb = lead.get(f"/api/tickets/{t['id']}/planb").json()
    assert pb["liability"] == "supplier" and pb["options"][0]["hotel_name"] == "Sea Breeze Residency"
    assert all(o["stars"] >= 4 for o in pb["options"])  # never a downgrade while equivalent rooms exist
    rooms = pb["options"][0]["rooms_left"]

    held = lead.post(f"/api/tickets/{t['id']}/planb/hold", json={"inventory_id": pb["options"][0]["inventory_id"]}).json()
    (r,) = held["rebookings"]
    assert r["status"] == "held" and held["options"][0]["rooms_left"] == rooms - 1
    assert lead.post(f"/api/tickets/{t['id']}/planb/hold", json={"inventory_id": pb["options"][1]["inventory_id"]}).status_code == 409

    done = lead.post(f"/api/rebookings/{r['id']}/confirm").json()
    new = done["rebookings"][0]["new_tboh"]
    assert done["rebookings"][0]["status"] == "confirmed" and new.startswith("8") and done["booking"]["status"] == "rebooked"
    seen = glo.get(f"/api/tickets/{t['id']}").json()
    assert any("Sea Breeze Residency" in c["body"] and new in c["body"] for c in seen["comments"])  # the agency is told

    # Release puts the room back.
    t2 = glo.post("/api/tickets", json={"title": "Upgrade request", "description": "Can we move the guest to a better room?", "tboh": "5520417", "priority": "P3"}).json()
    read_ticket(lead, t2["id"])
    opts = lead.get(f"/api/tickets/{t2['id']}/planb").json()["options"]
    before = opts[0]["rooms_left"]
    h = lead.post(f"/api/tickets/{t2['id']}/planb/hold", json={"inventory_id": opts[0]["inventory_id"]}).json()
    after = lead.post(f"/api/rebookings/{h['rebookings'][0]['id']}/release").json()
    assert after["rebookings"][0]["status"] == "released"
    assert next(o for o in after["options"] if o["inventory_id"] == opts[0]["inventory_id"])["rooms_left"] == before
