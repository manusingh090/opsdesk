import pytest

from app.platform import partner, webhooks


def test_signatures_verify_and_reject_tampering():
    body = b'{"event":"ticket.created"}'
    header = webhooks.sign("whsec_x", body, 1_800_000_000)
    assert webhooks.verify("whsec_x", body, header, now=1_800_000_010)
    assert not webhooks.verify("whsec_x", body + b" ", header, now=1_800_000_010)  # body changed
    assert not webhooks.verify("whsec_other", body, header, now=1_800_000_010)  # wrong secret
    assert not webhooks.verify("whsec_x", body, header, now=1_800_000_000 + 3600)  # replayed an hour later
    assert not webhooks.verify("whsec_x", body, "garbage")


@pytest.mark.parametrize("url", ["http://partner.example/hook", "ftp://x", "https://127.0.0.1/hook", "https://10.0.0.5/hook", "https://localhost/x"])
def test_urls_must_be_public_https(url):
    with pytest.raises(webhooks.WebhookUrlError):
        webhooks.check_url(url, demo=False)


def test_events_map_from_timeline_kinds():
    assert webhooks.event_for("created") == "ticket.created"
    assert webhooks.event_for("status") == "ticket.status_changed"
    assert webhooks.event_for("reply") == "ticket.replied"
    assert webhooks.event_for("refund") == "ticket.updated"


def test_keys_are_prefixed_and_only_the_hash_is_kept():
    full, prefix, digest = partner.new_key()
    assert full.startswith(prefix + "_") and partner.is_api_key(full) and digest != full and len(digest) == 64
    assert not partner.is_api_key("eyJhbGciOi...")  # a session token


def test_rate_limit_is_a_sliding_minute():
    key = -1  # never a real key id
    assert all(partner.allow(key, now=100.0 + i * 0.01, limit=3) for i in range(3))
    assert not partner.allow(key, now=100.5, limit=3)
    assert partner.allow(key, now=161.0, limit=3)  # the window moved on
