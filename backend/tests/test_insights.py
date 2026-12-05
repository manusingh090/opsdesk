import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.services.history import _pg_text_array, trend_multiplier
from app.services.insights import mine_phrases


def test_phrases_characterise_each_theme():
    out = mine_phrases(
        {
            "refund delay": ["refund not received for cancelled booking", "refund still not received in wallet"] * 5,
            "inventory sync": ["rate shown on portal differs from hotel rate", "room shown available but sold out"] * 5,
        }
    )
    assert "refund received" in " ".join(out["refund delay"]) or any("refund" in p for p in out["refund delay"])
    assert all("refund" not in p for p in out["inventory sync"])
    assert out["inventory sync"]


def test_phrases_need_two_themes():
    assert mine_phrases({"only": ["a b c"]}) == {"only": []}


def test_history_trend_and_array_literal():
    assert trend_multiplier("inventory_sync", 0) > 2 and trend_multiplier("inventory_sync", 3) == 1
    assert _pg_text_array(["hotel can't find booking", 'a"b']) == '{"hotel can\'t find booking","a\\"b"}'


def test_export_link_token_is_not_a_session(monkeypatch):
    monkeypatch.setenv("OPSDESK_DB_ADMIN_PASSWORD", "x")
    monkeypatch.setenv("OPSDESK_DB_APP_PASSWORD", "x")
    monkeypatch.setenv("OPSDESK_JWT_SECRET", "unit-test-secret-0123456789-abcdefghij")
    monkeypatch.setenv("OPSDESK_DEMO_PASSWORD", "unit-test")
    from app import auth, config

    config.get_settings.cache_clear()
    try:
        p = auth.Principal(1, "lead", None, "Lead")
        token = auth.issue_export_token(p, {"format": "csv"})
        with pytest.raises(HTTPException) as exc:
            auth.get_principal(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))
        assert exc.value.status_code == 401
        principal, filters = auth.decode_export_token(token)
        assert principal.role == "lead" and filters == {"format": "csv"}
        with pytest.raises(HTTPException):
            auth.decode_export_token(token[:-2] + "xx")
    finally:
        config.get_settings.cache_clear()
