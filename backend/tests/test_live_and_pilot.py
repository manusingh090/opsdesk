import json

from app.db.models import Comment, Ticket, User
from app.platform.live import chunks, collect_events
from app.reports.pilot import gate_status
from app.tickets.idempotency import KEY_PATTERN, request_hash


def test_collect_events_maps_rows_to_ticket_ids():
    t = Ticket(id=5, agency_id=2)
    c = Comment(ticket_id=5, agency_id=2)
    agent = User(role="agent")
    requester = User(role="requester")
    events = collect_events([t, c, agent, requester, Ticket(agency_id=1)])  # unsaved ticket (no id) ignored
    assert {"type": "ticket", "ticket_id": 5, "agency_id": 2} in events
    assert {"type": "agents", "ticket_id": None, "agency_id": None} in events
    assert len(events) == 2  # ticket + comment on the same ticket dedupe to one event


def test_notify_payloads_stay_small():
    events = [{"type": "ticket", "ticket_id": i, "agency_id": 1} for i in range(500)]
    payloads = chunks(events)
    assert all(len(p.encode()) < 8000 for p in payloads)
    assert sum(len(json.loads(p)) for p in payloads) == 500


def test_idempotency_hash_and_key_format():
    assert request_hash({"a": 1, "b": 2}) == request_hash({"b": 2, "a": 1})
    assert request_hash({"a": 1}) != request_hash({"a": 2})
    assert KEY_PATTERN.match("3f1c9a2e-7b4d-4c1e-9a55-0d2f4b8e6c11")
    assert not KEY_PATTERN.match("short") and not KEY_PATTERN.match("has space in it")


def test_gate_status():
    assert gate_status(0.7, 0.6, True) == "pass"
    assert gate_status(0.5, 0.6, True) == "fail"
    assert gate_status(3.0, 5.0, False) == "pass"
    assert gate_status(None, 5.0, False) == "no_data"
