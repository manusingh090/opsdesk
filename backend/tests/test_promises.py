from datetime import UTC, date, datetime, timedelta

import pytest

from app.db.models import Promise
from app.tickets.promises import due_soon, find

# Wednesday 9 Dec 2026, 10:00 UTC = 14:00 in Dubai
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def _one(text, tz="Asia/Dubai", holidays=None):
    (f,) = find(text, NOW, tz, holidays)
    return f


def test_working_days_skip_the_weekend_and_end_the_local_day():
    f = _one("It should reach your wallet in 2 working days.")
    assert f.phrase == "in 2 working days"
    assert f.due_at == datetime(2026, 12, 11, 14, 0, tzinfo=UTC)  # Friday 18:00 Dubai
    f = _one("We will confirm within 3 working days.")
    assert f.due_at == datetime(2026, 12, 14, 14, 0, tzinfo=UTC)  # Thu, Fri, skip the weekend, Monday


def test_holidays_are_not_working_days():
    f = _one("The refund should be processed within 2 business days.", holidays={date(2026, 12, 10)})
    assert f.due_at == datetime(2026, 12, 14, 14, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "due"),
    [
        ("We will update you within 3 hours.", NOW + timedelta(hours=3)),
        ("I'll get back to you within the hour.", NOW + timedelta(hours=1)),
        ("We will share the voucher by end of day.", datetime(2026, 12, 9, 14, 0, tzinfo=UTC)),
        ("We expect the supplier to confirm by tomorrow.", datetime(2026, 12, 10, 14, 0, tzinfo=UTC)),
        ("We will revert by Friday.", datetime(2026, 12, 11, 14, 0, tzinfo=UTC)),
        ("The credit note will be issued by 15 Dec.", datetime(2026, 12, 15, 14, 0, tzinfo=UTC)),
    ],
)
def test_common_commitments(text, due):
    assert _one(text).due_at == due


@pytest.mark.parametrize(
    "text",
    [
        "The guest arrives tomorrow at 09:00.",  # a fact, not a commitment
        "Your booking was made 2 days ago.",
        "Thank you for your patience.",
    ],
)
def test_facts_are_not_promises(text):
    assert find(text, NOW, "Asia/Dubai") == []


def test_due_soon_is_the_last_fifth_or_hour():
    p = Promise(status="open", created_at=NOW, due_at=NOW + timedelta(hours=10))
    assert not due_soon(p, NOW + timedelta(hours=7))
    assert due_soon(p, NOW + timedelta(hours=8, minutes=30))
