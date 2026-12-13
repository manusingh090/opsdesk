from fastapi.testclient import TestClient

from app.api.routes.exports import csv_safe
from app.config import Settings, get_settings


def test_csv_cells_that_would_run_as_formulas_are_neutralised():
    for cell in ['=HYPERLINK("http://evil.example","click")', "+1+1", "-2+3", "@SUM(A1)", "\t=1", "\r=1"]:
        assert csv_safe(cell) == "'" + cell
    for cell in ["Refund delay", "4471882", "2026-12-13T10:00:00+00:00", "", 1309, None]:
        assert csv_safe(cell) == cell


def test_demo_mode_is_off_unless_switched_on():
    assert Settings.model_fields["demo_mode"].default is False


def test_demo_helpers_hidden_when_demo_mode_is_off(monkeypatch):
    from app.main import app

    monkeypatch.setattr(get_settings(), "demo_mode", False)
    client = TestClient(app)  # no lifespan: nothing touches the database here
    assert client.get("/api/auth/demo-accounts").status_code == 404
    assert client.get("/api/meta").json()["demo_mode"] is False
