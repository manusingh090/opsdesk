import socket

from sqlalchemy import select

from app.db.models import Agency, WebhookDelivery, WebhookSubscription
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import login_guard, webhooks


def test_wrong_passwords_for_one_account_get_a_wait():
    login_guard.reset()
    for i in range(login_guard.PER_ACCOUNT):
        assert login_guard.retry_after("203.0.113.9", "lead@x", now=100.0 + i) == 0
        login_guard.failed("203.0.113.9", "lead@x", now=100.0 + i)
    wait = login_guard.retry_after("203.0.113.9", "lead@x", now=120.0)
    assert 0 < wait <= login_guard.WINDOW_SECONDS
    assert login_guard.retry_after("198.51.100.7", "lead@x", now=120.0) == 0  # the real user elsewhere is not locked out
    assert login_guard.retry_after("203.0.113.9", "agent@x", now=120.0) == 0  # nor other accounts, yet
    assert login_guard.retry_after("203.0.113.9", "lead@x", now=100.0 + login_guard.WINDOW_SECONDS + 1) == 0  # window passed


def test_spraying_many_accounts_from_one_address_is_limited():
    login_guard.reset()
    for i in range(login_guard.PER_ADDRESS):
        login_guard.failed("203.0.113.9", f"user{i}@x", now=100.0)
    assert login_guard.retry_after("203.0.113.9", "someone-new@x", now=101.0) > 0


def test_a_correct_password_clears_that_accounts_failures():
    login_guard.reset()
    for _ in range(login_guard.PER_ACCOUNT - 1):
        login_guard.failed("203.0.113.9", "lead@x", now=100.0)
    login_guard.succeeded("203.0.113.9", "lead@x")
    login_guard.failed("203.0.113.9", "lead@x", now=101.0)
    assert login_guard.retry_after("203.0.113.9", "lead@x", now=102.0) == 0


def test_client_address_trusts_only_the_hop_nginx_added():
    class Req:
        def __init__(self, xff):
            self.headers = {"x-forwarded-for": xff} if xff else {}
            self.client = type("C", (), {"host": "172.18.0.4"})()

    assert login_guard.client_address(Req("6.6.6.6, 203.0.113.9")) == "203.0.113.9"  # first hop is client-supplied
    assert login_guard.client_address(Req(None)) == "172.18.0.4"


def test_webhook_address_is_checked_again_when_sending(monkeypatch):
    """A name that resolved publicly when registered may point inside later (DNS rebinding)."""
    with session_for(SYSTEM) as db:
        agency = db.scalars(select(Agency).limit(1)).first()
        if agency is None:
            agency = Agency(name="Rebind Test Travel", city="Paris", country="FR", region="EU")
            db.add(agency)
            db.flush()
        s = WebhookSubscription(agency_id=agency.id, url="https://rebind.example/hook", secret="whsec_t", created_by_label="test")
        db.add(s)
        db.flush()
        d = WebhookDelivery(agency_id=agency.id, subscription_id=s.id, event="ticket.updated", payload={"x": 1}, next_attempt_at=utcnow())
        db.add(d)
        db.commit()
        d_id = d.id

    posted = []
    monkeypatch.setattr(webhooks, "_post", lambda *a: posted.append(a) or (200, ""))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 443))])
    monkeypatch.setattr(webhooks, "_claim", lambda now, limit=50: [d_id])
    monkeypatch.setattr(webhooks.get_settings(), "demo_mode", False)
    webhooks.deliver_due()
    assert posted == []
    with session_for(SYSTEM) as db:
        d = db.get_one(WebhookDelivery, d_id)
        assert d.status == "queued" and d.attempts == 1 and "private or internal" in (d.last_error or "")
        db.delete(db.get_one(WebhookSubscription, d.subscription_id))
        db.commit()
