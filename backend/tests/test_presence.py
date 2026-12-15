"""Who else is on a ticket: message checks and the per-ticket list (no database), the
WebSocket route end to end, and the NOTIFY fan-out on the test database."""

import json

import anyio
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.routes import live as live_route
from app.auth import Principal, issue_token
from app.db.models import User
from app.main import app
from app.platform import live
from app.platform.live import TYPE_TTL, VIEW_TTL, Client, Hub, presence_message

AISHA = Principal(7, "agent", None, "Aisha Khan")
SARA = Principal(9, "lead", None, "Sara Kapoor")
FARAH = Principal(14, "requester", 2, "Farah")


def drain(c: Client) -> list[dict]:
    out = []
    while not c.queue.empty():
        out.append(c.queue.get_nowait())
    return out


def on(hub: Hub, c: Client, msg: dict, now: float) -> None:
    """What the route does: check the message, then every process hears it (here, one)."""
    for m in presence_message(c, msg):
        hub.presence_update(m, now)


# --- checking what a browser sends (pure) ---


def test_only_staff_can_announce_and_identity_comes_from_the_session():
    assert presence_message(Client(None, FARAH), {"state": "viewing", "ticket_id": 5}) == []
    c = Client(None, AISHA)
    [m] = presence_message(c, {"state": "viewing", "ticket_id": 5, "user_id": 1, "name": "Someone else"})
    assert (m["user_id"], m["name"], m["conn"], m["ticket_id"]) == (7, "Aisha Khan", c.id, 5)


@pytest.mark.parametrize(
    "msg",
    [
        {"state": "viewing", "ticket_id": "5"},
        {"state": "viewing", "ticket_id": True},
        {"state": "viewing", "ticket_id": 0},
        {"state": "viewing", "ticket_id": 2**40},
        {"state": "shouting", "ticket_id": 5},
        {"state": "typing", "ticket_id": 5},
        {"state": "typing", "ticket_id": 5, "box": "everyone"},
        ["not", "a", "dict"],
    ],
)
def test_bad_messages_are_ignored(msg):
    assert presence_message(Client(None, AISHA), msg) == []


def test_moving_to_another_ticket_leaves_the_first():
    c = Client(None, AISHA)
    presence_message(c, {"state": "viewing", "ticket_id": 5})
    msgs = presence_message(c, {"state": "viewing", "ticket_id": 6})
    assert [(m["ticket_id"], m["state"]) for m in msgs] == [(5, "left"), (6, "viewing")]
    assert presence_message(c, {"state": "left", "ticket_id": 5}) == []  # not on 5 any more
    assert presence_message(c, {"state": "left", "ticket_id": 6})[0]["state"] == "left"
    assert c.ticket_id is None


def test_rate_limit_drops_bursts():
    c = Client(None, AISHA)
    assert all(c.take_presence_slot(100.0) for _ in range(live.RATE_MAX))
    assert not c.take_presence_slot(100.0)
    assert c.take_presence_slot(100.0 + live.RATE_WINDOW + 0.1)  # the window moved on


# --- the per-ticket list (pure) ---


def test_viewers_see_each_other_and_typing():
    hub = Hub()
    a, b = Client(None, AISHA), Client(None, SARA)
    hub.add(a)
    hub.add(b)
    on(hub, a, {"state": "viewing", "ticket_id": 5}, 0)
    assert drain(a)[-1]["people"] == [{"user_id": 7, "name": "Aisha Khan", "typing": None}]
    on(hub, b, {"state": "viewing", "ticket_id": 5}, 1)
    assert [p["name"] for p in drain(a)[-1]["people"]] == ["Aisha Khan", "Sara Kapoor"]
    drain(b)
    on(hub, b, {"state": "typing", "ticket_id": 5, "box": "internal"}, 2)
    sara = next(p for p in drain(a)[-1]["people"] if p["user_id"] == 9)
    assert sara["typing"] == "internal"


def test_unchanged_heartbeats_are_not_resent_but_a_new_tab_gets_the_list():
    hub = Hub()
    a, a2 = Client(None, AISHA), Client(None, AISHA)
    hub.add(a)
    hub.add(a2)
    on(hub, a, {"state": "viewing", "ticket_id": 5}, 0)
    drain(a)
    on(hub, a, {"state": "viewing", "ticket_id": 5}, 20)
    assert drain(a) == []  # heartbeat, nothing changed
    on(hub, a2, {"state": "viewing", "ticket_id": 5}, 21)  # same person, second tab
    assert drain(a) == []
    assert drain(a2)[-1]["people"] == [{"user_id": 7, "name": "Aisha Khan", "typing": None}]


def test_only_staff_on_that_ticket_receive_it():
    hub = Hub()
    a, b, agency = Client(None, AISHA), Client(None, SARA), Client(None, FARAH)
    for c in (a, b, agency):
        hub.add(c)
    agency.ticket_id = 5  # even if it somehow claimed the ticket
    on(hub, b, {"state": "viewing", "ticket_id": 6}, 0)
    on(hub, a, {"state": "viewing", "ticket_id": 5}, 0)
    assert drain(agency) == []
    assert all(ev["ticket_id"] == 6 for ev in drain(b))


def test_typing_and_viewing_expire():
    hub = Hub()
    a, b = Client(None, AISHA), Client(None, SARA)
    hub.add(a)
    hub.add(b)
    on(hub, a, {"state": "viewing", "ticket_id": 5}, 0)
    on(hub, b, {"state": "typing", "ticket_id": 5, "box": "agency"}, 0)
    drain(a)
    hub.sweep(TYPE_TTL + 0.1)
    assert all(p["typing"] is None for p in drain(a)[-1]["people"])
    on(hub, a, {"state": "viewing", "ticket_id": 5}, VIEW_TTL - 1)  # Aisha keeps her heartbeat, Sara stops
    hub.sweep(VIEW_TTL + 0.1)
    assert [p["name"] for p in drain(a)[-1]["people"]] == ["Aisha Khan"]


def test_malformed_fan_out_messages_are_ignored():
    hub = Hub()
    hub.presence_update({"conn": "x", "ticket_id": 5, "state": "viewing"})  # no user
    hub.presence_update({"conn": "x", "ticket_id": "five", "state": "viewing", "user_id": 1, "name": "A"})
    assert hub.presence == {}


def test_closing_the_socket_drops_it_at_once():
    hub = Hub()
    a, b = Client(None, AISHA), Client(None, SARA)
    hub.add(a)
    hub.add(b)
    on(hub, a, {"state": "viewing", "ticket_id": 5}, 0)
    on(hub, b, {"state": "viewing", "ticket_id": 5}, 0)
    drain(a)
    hub.remove(b)
    assert [p["name"] for p in drain(a)[-1]["people"]] == ["Aisha Khan"]
    hub.remove(a)
    assert hub.presence == {} and hub.last_sent == {}


# --- the WebSocket route ---


def _token(p: Principal) -> str:
    return issue_token(User(id=p.user_id, role=p.role, agency_id=p.agency_id, name=p.name))


def test_websocket_route_end_to_end(monkeypatch):
    async def same_process(messages):  # stands in for NOTIFY coming back to this process
        for m in messages:
            live.hub.presence_update(m)

    monkeypatch.setattr(live_route, "_broadcast", same_process)
    client = TestClient(app)
    with anyio.from_thread.start_blocking_portal() as portal:
        client.portal = portal  # both sockets on one event loop, as in the server
        with client.websocket_connect("/api/ws") as a, client.websocket_connect("/api/ws") as b:
            for ws, p in ((a, AISHA), (b, SARA)):
                ws.send_json({"token": _token(p)})
                assert ws.receive_json()["type"] == "hello"
            a.send_text(json.dumps({"type": "presence", "state": "viewing", "ticket_id": 5}))
            assert [p["name"] for p in a.receive_json()["people"]] == ["Aisha Khan"]
            b.send_text("ping")
            b.send_text(json.dumps({"type": "presence", "state": "typing", "ticket_id": 5, "box": "agency"}))
            ev = a.receive_json()
            assert ev["type"] == "presence" and {p["name"]: p["typing"] for p in ev["people"]} == {"Aisha Khan": None, "Sara Kapoor": "agency"}
            assert b.receive_json()["people"] == ev["people"]
            b.close()
            assert [p["name"] for p in a.receive_json()["people"]] == ["Aisha Khan"]
    assert 5 not in live.hub.presence


def test_agency_sockets_cannot_announce():
    c = Client(None, FARAH)
    assert live_route._on_message(c, json.dumps({"type": "presence", "state": "viewing", "ticket_id": 5})) == []
    staff = Client(None, AISHA)
    assert live_route._on_message(staff, "x" * 600) == []
    assert live_route._on_message(staff, json.dumps({"type": "presence", "state": "viewing", "ticket_id": 5}))


# --- fan-out to every process (test database) ---


def test_notify_reaches_every_listener():
    try:
        listener = psycopg.connect(live._conninfo(), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("no database")
    with listener:
        listener.execute(f"LISTEN {live.PRESENCE_CHANNEL}")
        msg = {"conn": "abc", "user_id": 7, "name": "Aisha Khan", "ticket_id": 5, "state": "viewing", "box": None}
        live.notify_presence([msg])
        got = [json.loads(n.payload) for n in listener.notifies(timeout=2, stop_after=1)]
    assert got == [msg]
