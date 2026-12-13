from datetime import UTC, datetime, timedelta

from app.tickets.money import at_stake, to_usd

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def stake(intent, status="open", check_in=None, lcd=None, amount=4850, currency="AED"):
    return at_stake(amount=amount, currency=currency, intent=intent, status=status, check_in=check_in, lcd=lcd, now=NOW)


def test_what_is_at_stake_depends_on_the_problem():
    assert stake("refund_delay").kind == "refund_owed"
    s = stake("cancellation_request", lcd=NOW + 5 * H)
    assert s.kind == "lcd_penalty" and s.deadline == NOW + 5 * H and s.at_risk
    assert stake("amendment_request", lcd=NOW - H).kind == "penalty_applies"
    assert stake("supplier_no_show", check_in=NOW + 3 * H).kind == "stay_at_risk"
    assert stake("booking_confirmation", check_in=NOW - H).kind == "booking"  # guest already checked in
    assert not stake("special_request").at_risk
    assert stake("refund_delay", status="resolved").kind == "booking"


def test_currency_conversion_and_missing_value():
    assert stake("refund_delay").amount_usd == to_usd(4850, "AED") == round(4850 * 0.2723, 2)
    assert to_usd(100, "XYZ") == 0.0
    assert stake("refund_delay", amount=None) is None
