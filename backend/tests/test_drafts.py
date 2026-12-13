"""Reply drafts: the number guard (no database), then the API with a fake LLM on the test database."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.ai import drafts, llm
from app.config import get_settings
from app.db.models import Ticket
from app.db.session import SYSTEM, session_for
from tests.fake_llm import TIMEOUT, FakeLLM

AGENT = "agent07@opsdesk.demo"
AGENCY = "ops@skyline.demo"


# --- the number guard (pure) ---


def test_numbers_not_on_the_ticket_become_check():
    out, changed = drafts.check_numbers("Booking 4471882 refunded 125000 on ref 99887766.", "TBOH 4471882")
    assert out == "Booking 4471882 refunded [check] on ref [check]." and changed
    same, changed = drafts.check_numbers("Booking 4471882, 3 nights.", "4471882")
    assert same == "Booking 4471882, 3 nights." and not changed


# --- API, on the test database ---


@pytest.fixture(autouse=True)
def _db(request):
    if request.function.__name__.startswith("test_numbers"):
        return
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


def _ticket() -> Ticket:
    with session_for(SYSTEM) as db:
        t = db.scalar(
            select(Ticket).where(Ticket.tboh.is_not(None), Ticket.intent.is_not(None), Ticket.status.in_(("open", "escalated", "new")))
            .order_by(Ticket.id).limit(1)
        )
        assert t is not None
        return t


class CheckingLLM(FakeLLM):
    """Records whether any other connection held an open transaction while the model ran."""

    open_transactions = -1

    def chat(self, **kw):  # noqa: ANN003, ANN201
        with session_for(SYSTEM) as db:
            self.open_transactions = db.scalar(
                text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                     "AND state LIKE 'idle in transaction%' AND pid <> pg_backend_pid()")
            )
            db.rollback()
        return super().chat(**kw)


def test_ai_draft_uses_the_ticket_and_guards_numbers(client):
    t = _ticket()
    fake = CheckingLLM([{"reply": f"Hello, booking {t.tboh} is being chased. Refund ref 55512345 is pending. [refund amount] will follow.", "missing": ["refund amount"]}])
    with llm.use_backend(fake):
        r = client.post(f"/api/tickets/{t.id}/draft", headers=_auth(client, AGENT))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["source"] == "ai"
    assert t.tboh in d["text"] and "55512345" not in d["text"] and "[check]" in d["text"]
    assert "refund amount" in d["missing"] and "check" in d["missing"]
    sent = fake.calls[0]["messages"][1]["content"]
    assert "<facts>" in sent and "<thread>" in sent and t.tboh in sent
    assert "@" not in sent.split("<thread>")[0]  # no raw email addresses in the facts
    assert fake.open_transactions == 0  # the request's transaction was closed before the model ran


def test_falls_back_to_the_template_when_the_ai_fails(client):
    t = _ticket()
    with llm.use_backend(FakeLLM([TIMEOUT])):
        d = client.post(f"/api/tickets/{t.id}/draft", headers=_auth(client, AGENT)).json()
    assert d["source"] in ("template", "none")
    assert "took too long" in d["note"]
    if d["source"] == "template":
        assert d["text"]


def test_off_when_the_ai_is_not_configured(client, monkeypatch):
    monkeypatch.setattr(llm, "_backend", lambda: None)
    t = _ticket()
    d = client.post(f"/api/tickets/{t.id}/draft", headers=_auth(client, AGENT)).json()
    assert d["source"] in ("template", "none") and "not set up" in d["note"]


def test_agencies_cannot_draft(client):
    t = _ticket()
    assert client.post(f"/api/tickets/{t.id}/draft", headers=_auth(client, AGENCY)).status_code == 403
    assert client.post("/api/tickets/999999999/draft", headers=_auth(client, AGENT)).status_code == 404
