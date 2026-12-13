"""Money at stake on a case (USP #3): what the booking is worth and what this problem puts at risk.

Bookings carry a value and currency (mock of the TBO Booking API); a ticket copies them
when it is created. What is *at stake* depends on the problem and the travel dates:

- Refund delay: the refund owed to the agency (money TBO is holding).
- Cancellation or amendment before the LCD: the amount that becomes non-refundable at
  the last cancellation date, with that deadline.
- Cancellation or amendment after the LCD: the cancellation penalty now applies.
- Hotel can't find booking, or booking not confirmed, before check-in: the guest's stay.
- Anything else, or a resolved ticket: just the booking value, not flagged as at risk.

Amounts are also converted to USD with fixed demo rates, so cases in different
currencies can be ranked together. A real deployment would take daily rates.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import case

FX_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "AED": 0.2723,
    "INR": 0.0119,
    "GBP": 1.27,
    "EUR": 1.08,
    "SGD": 0.74,
}
REGION_CURRENCY = {"ME": "AED", "IN": "INR", "EU": "GBP", "APAC": "SGD", "AM": "USD"}
CLOSED = ("resolved", "closed")


@dataclass(frozen=True)
class AtStake:
    amount: float
    currency: str
    amount_usd: float
    kind: str  # refund_owed | lcd_penalty | penalty_applies | stay_at_risk | booking
    label: str
    at_risk: bool
    deadline: datetime | None = None


def to_usd(amount: float, currency: str) -> float:
    return round(amount * FX_TO_USD.get(currency.upper(), 0.0), 2)


def usd_sql(amount_col, currency_col):  # noqa: ANN001, ANN201
    """SQL expression: amount converted to USD with the same rates (for ordering and sums)."""
    return amount_col * case(*((currency_col == c, r) for c, r in FX_TO_USD.items()), else_=0.0)


def at_stake(
    *,
    amount: float | None,
    currency: str | None,
    intent: str | None,
    status: str,
    check_in: datetime | None,
    lcd: datetime | None,
    now: datetime,
) -> AtStake | None:
    if amount is None or not currency:
        return None

    def out(kind: str, label: str, at_risk: bool, deadline: datetime | None = None) -> AtStake:
        return AtStake(round(amount, 2), currency, to_usd(amount, currency), kind, label, at_risk, deadline)

    if status in CLOSED:
        return out("booking", "Booking value", False)
    if intent == "refund_delay":
        return out("refund_owed", "Refund owed to the agency", True)
    if intent in ("cancellation_request", "amendment_request"):
        if lcd is not None and lcd > now:
            return out("lcd_penalty", "Becomes non-refundable at the last cancellation date", True, lcd)
        if lcd is not None:
            return out("penalty_applies", "Past the last cancellation date: the cancellation penalty applies", True)
    if intent in ("supplier_no_show", "booking_confirmation") and check_in is not None and check_in > now:
        return out("stay_at_risk", "Guest's stay at risk before check-in", True, check_in)
    return out("booking", "Booking value", False)


def at_stake_dict(t: Any, now: datetime) -> dict[str, Any] | None:  # noqa: ANN401
    s = at_stake(
        amount=t.booking_amount, currency=t.booking_currency, intent=t.intent, status=t.status,
        check_in=t.check_in, lcd=t.lcd, now=now,
    )
    return asdict(s) if s else None
