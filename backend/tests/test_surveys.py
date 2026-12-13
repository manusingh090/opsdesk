from datetime import UTC, datetime, timedelta

import pytest

from app.db.models import Survey, Ticket
from app.reports.satisfaction import csat_share
from app.tickets import surveys

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def test_survey_links_are_signed_and_expire():
    token = surveys.make_link(1042, NOW)
    assert surveys.read_link(token, NOW) == 1042
    assert surveys.read_link(token, NOW + surveys.LINK_TTL + timedelta(seconds=1)) is None
    _tid, exp, sig = token.split(".")
    assert surveys.read_link(f"1043.{exp}.{sig}", NOW) is None
    assert surveys.read_link("x.y.z", NOW) is None


def test_state_is_due_once_resolved_then_answered():
    open_t, done_t = Ticket(status="open"), Ticket(status="resolved")
    assert surveys.state(open_t, None) is None
    assert surveys.state(done_t, None) == {"state": "due"}
    s = Survey(csat=4, effort=5, solved=True, comment=None, answered_at=NOW)
    assert surveys.state(done_t, s)["state"] == "answered"
    assert surveys.state(open_t, s)["csat"] == 4  # stays visible after a reopen


def test_scores_must_be_one_to_five():
    with pytest.raises(surveys.SurveyError):
        surveys.validate(0, 3)
    with pytest.raises(surveys.SurveyError):
        surveys.validate(3, 6)
    surveys.validate(1, 5)


def test_csat_is_the_share_of_fours_and_fives():
    assert csat_share(8, 10) == 0.8 and csat_share(0, 0) is None
