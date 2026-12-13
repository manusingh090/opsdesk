"""Similar tickets: embedding job, matching by meaning, the rules fallback and access, on the test database."""

import random
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.ai import llm, similar
from app.ai.llm import EMBED_DIM, LlmError
from app.config import get_settings
from app.db.models import Agency, Ticket
from app.db.session import SYSTEM, session_for
from tests.fake_llm import FakeLLM

AGENT = "agent07@opsdesk.demo"
AGENCY = "ops@skyline.demo"


@pytest.fixture(autouse=True)
def _db():
    try:
        with session_for(SYSTEM) as db:
            if db.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": AGENCY}) != 1:
                pytest.skip("needs the seeded demo data")
    except OperationalError as exc:
        pytest.skip(f"database not reachable: {exc}")


@pytest.fixture(scope="module")
def client() -> TestClient:
    from app.main import app

    return TestClient(app)


def _auth(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": get_settings().demo_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _ticket(status: str = "resolved", **kw) -> int:  # noqa: ANN003
    with session_for(SYSTEM) as db:
        agency_id = db.scalar(select(Agency.id).order_by(Agency.id).limit(1))
        t = Ticket(
            agency_id=agency_id, title=kw.pop("title", f"Similar test {uuid.uuid4().hex[:8]}"),
            description=kw.pop("description", "test"), region="EU", status=status, **kw,
        )
        db.add(t)
        db.commit()
        return t.id


def _direction() -> list[float]:
    """A random unit-ish vector on two dimensions, so tickets from earlier runs rarely collide."""
    v = [0.0] * EMBED_DIM
    for i in random.sample(range(EMBED_DIM), 2):
        v[i] = 1.0
    return v


def _set_vector(ticket_id: int, v: list[float]) -> None:
    with session_for(SYSTEM) as db:
        db.execute(text("UPDATE tickets SET embedding = CAST(:v AS vector) WHERE id = :id"), {"v": similar._vector_literal(v), "id": ticket_id})
        db.commit()


def _vector(ticket_id: int):  # noqa: ANN202
    with session_for(SYSTEM) as db:
        return db.execute(text("SELECT embedding IS NOT NULL AS has, embed_tried_at FROM tickets WHERE id = :id"), {"id": ticket_id}).one()


def test_ticket_text_masks_personal_details():
    out = similar.ticket_text("Refund", "Call me on +44 7700 900123 or a@b.com", {"summary": "Refund missing"})
    assert "Refund missing" in out and "7700" not in out and "a@b.com" not in out


def test_closest_resolved_tickets_by_meaning_with_a_floor(client):
    base = _direction()
    near = [x * 0.9 for x in base]
    near[next(i for i in range(EMBED_DIM) if base[i] == 0)] = 0.3  # close, not identical
    me, close, far, still_open = _ticket("open"), _ticket(), _ticket(), _ticket("open")
    _set_vector(me, base)
    _set_vector(close, near)
    _set_vector(far, _direction())
    _set_vector(still_open, base)
    r = client.get(f"/api/tickets/{me}/similar", headers=_auth(client, AGENT))
    assert r.status_code == 200, r.text
    body = r.json()
    ids = [x["id"] for x in body["items"]]
    assert body["method"] == "meaning"
    assert close in ids and far not in ids and still_open not in ids and me not in ids
    assert all(x["score"] >= similar.MIN_SCORE for x in body["items"])


def test_rules_fallback_when_there_is_no_embedding(client):
    hotel = f"Hotel {uuid.uuid4().hex[:6]}"
    me = _ticket("open", intent="refund_delay", hotel_name=hotel)
    same = _ticket(intent="refund_delay", hotel_name=hotel)
    other_intent = _ticket(intent="payment_issue", hotel_name=hotel)
    body = client.get(f"/api/tickets/{me}/similar", headers=_auth(client, AGENT)).json()
    ids = [x["id"] for x in body["items"]]
    assert body["method"] == "rules" and same in ids and other_intent not in ids


def test_last_staff_reply_is_included_and_agency_replies_are_not(client):
    hotel = f"Hotel {uuid.uuid4().hex[:6]}"
    me = _ticket("open", intent="refund_delay", hotel_name=hotel)
    done = _ticket(intent="refund_delay", hotel_name=hotel)
    with session_for(SYSTEM) as db:
        staff = db.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": AGENT})
        agency_user = db.scalar(text("SELECT id FROM users WHERE email = :e"), {"e": AGENCY})
        aid = db.scalar(text("SELECT agency_id FROM tickets WHERE id = :id"), {"id": done})
        for author, body in ((staff, "We chased the supplier and the refund is on its way."), (agency_user, "Thanks!")):
            db.execute(
                text("INSERT INTO comments (agency_id, ticket_id, author_id, author_label, visibility, body, created_at) "
                     "VALUES (:a, :t, :u, 'x', 'external', :b, now())"),
                {"a": aid, "t": done, "u": author, "b": body},
            )
        db.commit()
    item = next(x for x in client.get(f"/api/tickets/{me}/similar", headers=_auth(client, AGENT)).json()["items"] if x["id"] == done)
    assert item["last_reply"]["body"].startswith("We chased")


def test_agencies_cannot_ask(client):
    me = _ticket("open")
    assert client.get(f"/api/tickets/{me}/similar", headers=_auth(client, AGENCY)).status_code == 403
    assert client.get("/api/tickets/999999999/similar", headers=_auth(client, AGENT)).status_code == 404


def test_embedding_job_stores_vectors_and_backs_off_after_a_failure():
    ok = _ticket("open", title=f"Embed me {uuid.uuid4().hex[:8]}")
    with llm.use_backend(FakeLLM()):
        assert similar.embed_pending(limit=200) >= 1
    assert _vector(ok).has

    class Broken(FakeLLM):
        def embed(self, *, model, texts):  # noqa: ANN001, ANN201
            raise LlmError("provider down")

    bad = _ticket("open", title=f"Embed fails {uuid.uuid4().hex[:8]}")
    with llm.use_backend(Broken()):
        assert similar.embed_pending(limit=200) == 0
    first = _vector(bad)
    assert not first.has and first.embed_tried_at is not None
    with llm.use_backend(FakeLLM()):
        similar.embed_pending(limit=200)
    assert not _vector(bad).has  # not retried until RETRY_AFTER has passed


def test_embedding_job_does_nothing_without_an_llm(monkeypatch):
    monkeypatch.setattr(llm, "_backend", lambda: None)  # never reach the real provider from a test
    t = _ticket("open")
    assert similar.embed_pending() == 0
    assert _vector(t).embed_tried_at is None
