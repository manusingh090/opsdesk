"""Portal tickets read in the background, against the real database (a fake LLM).

Runs against the separate test database (see conftest.py): each run adds a few
Skyline Travels tickets there. Skipped when the database or the demo data is missing.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.ai import llm, ticket_reading
from app.config import get_settings
from app.db.models import Booking, Ticket, TicketLink, TimelineEvent
from app.db.session import SYSTEM, session_for, utcnow
from app.main import app
from tests.fake_llm import FakeLLM
from tests.test_ai_triage import answer

REQUESTER = "ops@skyline.demo"
AGENT = "agent07@opsdesk.demo"


@pytest.fixture(autouse=True)
def _db():
    try:
        with session_for(SYSTEM) as db:
            db.execute(text("SELECT 1"))
            if db.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": REQUESTER}) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)  # not entered: no lifespan, so no monitors run during the tests


def _auth(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _create(client: TestClient, **body) -> dict:  # noqa: ANN003
    payload = {"title": "Guest moved without notice", "description": "The hotel moved our guest to another property.", **body}
    r = client.post("/api/tickets", json=payload, headers=_auth(client, REQUESTER))
    assert r.status_code == 201, r.text
    return r.json()


def _intent_events(ticket_id: int) -> list[str]:
    with session_for(SYSTEM) as db:
        return list(
            db.scalars(select(TimelineEvent.summary).where(TimelineEvent.ticket_id == ticket_id, TimelineEvent.kind == "intent")).all()
        )


class StateCheckingLLM(FakeLLM):
    """While the LLM runs: the ticket is committed, routed and has its clock, and no transaction holds it."""

    def __init__(self, *a, **kw) -> None:  # noqa: ANN002, ANN003
        super().__init__(*a, **kw)
        self.seen: list[dict] = []

    def chat(self, **kw):  # noqa: ANN003, ANN201
        with session_for(SYSTEM) as db:
            db.execute(text("SET LOCAL lock_timeout = '200ms'"))
            t = db.scalar(select(Ticket).where(Ticket.reading_since.is_not(None)).order_by(Ticket.id.desc()).limit(1).with_for_update())
            kinds = set(db.scalars(select(TimelineEvent.kind).where(TimelineEvent.ticket_id == t.id)).all())
            self.seen.append({"id": t.id, "sla": "sla" in kinds, "routed": bool(kinds & {"routed", "routing", "paused"}), "intent": t.intent})
            db.rollback()
        return super().chat(**kw)


def test_ticket_is_routed_first_and_read_in_the_background(client: TestClient):
    fake = StateCheckingLLM([answer(intent="supplier_no_show", summary="Guest was moved to another hotel.")])
    with llm.use_backend(fake):
        out = _create(client)
    assert fake.seen == [{"id": out["id"], "sla": True, "routed": True, "intent": None}]  # one call, after routing
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, out["id"])
    assert t.reading_since is None and t.intent == "supplier_no_show" and t.triage["source"] == "llm"
    assert t.themes and t.intent_source == "auto"


def test_staff_see_the_reading_and_agencies_do_not(client: TestClient):
    with llm.use_backend(FakeLLM([answer(intent="supplier_no_show", summary="Guest was moved to another hotel.")])):
        out = _create(client)
    staff = client.get(f"/api/tickets/{out['id']}", headers=_auth(client, AGENT)).json()
    agency = client.get(f"/api/tickets/{out['id']}", headers=_auth(client, REQUESTER)).json()
    assert staff["triage"]["summary"] == "Guest was moved to another hotel." and staff["reading"] is False
    assert staff["ai_summary"] == "Guest was moved to another hotel."
    assert agency["triage"] is None and agency["ai_summary"] is None and agency["reading"] is False


def test_requester_chosen_intent_is_kept(client: TestClient):
    with llm.use_backend(FakeLLM([answer(intent="supplier_no_show")])):
        out = _create(client, intent="payment_issue")
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, out["id"])
    assert t.intent == "payment_issue" and t.intent_source == "manual" and t.reading_since is None
    assert any(e.startswith("Intent set by requester: ") for e in _intent_events(t.id))


def test_agent_who_sets_the_intent_while_it_is_read_wins(client: TestClient):
    class AgentActsMeanwhile(FakeLLM):
        def chat(self, **kw):  # noqa: ANN003, ANN201
            with session_for(SYSTEM) as db:
                t = db.scalar(select(Ticket).where(Ticket.reading_since.is_not(None)).order_by(Ticket.id.desc()).limit(1))
                t.intent, t.intent_source = "payment_issue", "agent"
                db.commit()
            return super().chat(**kw)

    with llm.use_backend(AgentActsMeanwhile([answer(intent="supplier_no_show")])):
        out = _create(client)
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, out["id"])
    assert t.intent == "payment_issue" and t.intent_source == "agent"
    assert any(e.startswith("Intent set by an agent: ") for e in _intent_events(t.id))


def test_two_workers_never_apply_one_reading_twice(client: TestClient):
    class Never(FakeLLM):  # keeps the endpoint's own background read from finishing the ticket
        def chat(self, **kw):  # noqa: ANN003, ANN201
            raise RuntimeError("not now")

    with llm.use_backend(Never()), pytest.MonkeyPatch.context() as mp:
        mp.setattr(ticket_reading, "read_in_background", lambda _id: None)
        out = _create(client)

    class SlowLLM(FakeLLM):
        def chat(self, **kw):  # noqa: ANN003, ANN201
            time.sleep(0.3)
            return super().chat(**kw)

    with llm.use_backend(SlowLLM([answer(intent="supplier_no_show"), answer(intent="supplier_no_show")])):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(ticket_reading.read_ticket, [out["id"], out["id"]]))
    assert sorted(results) == [False, True]
    assert len(_intent_events(out["id"])) == 1


def test_abandoned_ticket_is_finished_by_the_monitor(client: TestClient):
    with pytest.MonkeyPatch.context() as mp:  # the process "crashes" before the background read
        mp.setattr(ticket_reading, "read_in_background", lambda _id: None)
        stale = _create(client)
        fresh = _create(client)
    with session_for(SYSTEM) as db:
        db.get(Ticket, stale["id"]).reading_since = utcnow() - timedelta(minutes=5)
        db.commit()

    with llm.use_backend(FakeLLM([answer(intent="supplier_no_show")] * 20)):
        ticket_reading.recover_stale()
    with session_for(SYSTEM) as db:
        assert db.get(Ticket, stale["id"]).reading_since is None
        assert db.get(Ticket, stale["id"]).intent == "supplier_no_show"
        assert db.get(Ticket, fresh["id"]).reading_since is not None  # too new to be called abandoned
        left = db.scalar(select(func.count()).select_from(Ticket).where(Ticket.id == fresh["id"], Ticket.intent.is_(None)))
    assert left == 1
    ticket_reading.read_ticket(fresh["id"])  # tidy up: finish it with the classifier


def _events(ticket_id: int, kind: str) -> list[str]:
    with session_for(SYSTEM) as db:
        return list(db.scalars(select(TimelineEvent.summary).where(TimelineEvent.ticket_id == ticket_id, TimelineEvent.kind == kind)))


def test_booking_named_in_the_text_is_attached(client: TestClient):
    with llm.use_backend(FakeLLM([answer(intent="payment_issue", booking_refs=["4472301"])])):
        out = _create(client, title="Hotel says room not paid", description="Corniche Pearl says booking 4472301 is unpaid.")
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, out["id"])
        b = db.get(Booking, "4472301")
        assert t.tboh == "4472301" and t.hotel_name == b.hotel_name and t.check_in == b.check_in and t.lcd == b.lcd
    assert any("4472301" in e and "attached" in e for e in _events(out["id"], "booking"))
    assert len(_events(out["id"], "sla")) == 2  # first without a booking, then with the booking's travel clock


def test_another_agencys_booking_is_never_attached(client: TestClient):
    with llm.use_backend(FakeLLM([answer(intent="supplier_no_show", booking_refs=["5520999"])])):
        out = _create(client, description="Hotel cannot find booking 5520999.")  # a Globetrek booking
    with session_for(SYSTEM) as db:
        assert db.get(Ticket, out["id"]).tboh is None
    assert _events(out["id"], "booking") == []


def test_second_booking_is_noted_and_its_open_ticket_suggested(client: TestClient):
    with llm.use_backend(FakeLLM([answer(intent="special_request", booking_refs=[])] * 2)):
        other = _create(client, title="Invoice copy", description="Invoice copy please.", tboh="4472301", intent="payment_issue")
        out = _create(client, title="Dates", description="Move TBOH 4471950 and TBOH 4472301 to 24 Dec.")
    with session_for(SYSTEM) as db:
        t = db.get(Ticket, out["id"])
        assert t.tboh == "4471950"
        a, b = sorted((t.id, other["id"]))
        link = db.scalar(select(TicketLink).where(TicketLink.a_id == a, TicketLink.b_id == b))
        assert link is not None and link.status == "suggested" and link.reason == "Also mentions booking 4472301"
    assert any("Also mentions booking 4472301" in e for e in _events(out["id"], "booking"))


def test_same_agency_and_intent_is_suggested_as_a_link(client: TestClient):
    with llm.use_backend(FakeLLM([answer(intent="inventory_sync", booking_refs=[])] * 2)):
        first = _create(client, title="Rate mismatch", description="Portal rate is lower than the hotel's.")
        second = _create(client, title="Rate mismatch again", description="Another rate difference at check-in.")
    with session_for(SYSTEM) as db:
        a, b = sorted((first["id"], second["id"]))
        link = db.scalar(select(TicketLink).where(TicketLink.a_id == a, TicketLink.b_id == b))
    assert link is not None and link.status == "suggested" and link.reason.startswith("Same agency and intent")
