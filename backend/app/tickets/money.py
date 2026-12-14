"""Money at stake on a case (USP #3): what the booking is worth and what this problem puts at risk.

Bookings carry a value and currency (mock of the TBO Booking API); a ticket copies them
when it is created. What is *at stake* depends on the problem and the travel dates:

- Refund delay: the refund owed to the agency (money TBO is holding).
- Cancellation or amendment before the LCD: the amount that becomes non-refundable at
  the last cancellation date, with that deadline.
- Cancellation or amendment after the LCD: the cancellation penalty now applies.
- Hotel can't find booking, or booking not confirmed, before check-in: the guest's stay.
- Anything else, or a resolved ticket: just the booking value, not flagged as at risk.

The desk works in Indian rupees: TBO bills its agencies in INR, and every total, sort
and comparison is in INR. Bookings and partner hotels in another currency (AED, GBP,
SGD, USD, EUR) are converted with fixed demo rates; a real deployment would take daily
reference rates. INR amounts are written the Indian way (₹1,16,400).
"""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import case

BASE_CURRENCY = "INR"
# Rupees per unit of each currency (demo rates).
FX_TO_INR: dict[str, float] = {
    "INR": 1.0,
    "USD": 88.0,
    "AED": 24.0,
    "GBP": 117.0,
    "EUR": 102.0,
    "SGD": 68.0,
}
# The currency each region's agencies are billed in. All INR; a region could bill in its own currency.
REGION_CURRENCY = {"ME": "INR", "IN": "INR", "EU": "INR", "APAC": "INR", "AM": "INR"}
CLOSED = ("resolved", "closed")


@dataclass(frozen=True)
class AtStake:
    amount: float
    currency: str
    amount_inr: float
    kind: str  # refund_owed | lcd_penalty | penalty_applies | stay_at_risk | booking
    label: str
    at_risk: bool
    deadline: datetime | None = None


def to_inr(amount: float, currency: str) -> float:
    return round(amount * FX_TO_INR.get(currency.upper(), 0.0), 2)


def convert(amount: float, frm: str, to: str) -> float:
    """Between any two known currencies, through INR. Unknown currencies are treated as INR."""
    return round(amount * FX_TO_INR.get(frm.upper(), 1.0) / FX_TO_INR.get(to.upper(), 1.0), 2)


def inr_sql(amount_col, currency_col):  # noqa: ANN001, ANN201
    """SQL expression: amount converted to INR with the same rates (for ordering and sums)."""
    return amount_col * case(*((currency_col == c, r) for c, r in FX_TO_INR.items()), else_=0.0)


def _indian_groups(whole: int) -> str:
    """1234567 -> 12,34,567: the last three digits, then pairs."""
    s = str(whole)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *pairs, tail])


def fmt(amount: float, currency: str | None = None) -> str:
    """Money for messages: ₹1,16,400 in rupees, otherwise "AED 4,850"."""
    cur = (currency or BASE_CURRENCY).upper()
    if cur == "INR":
        sign = "-" if amount < 0 else ""
        return f"{sign}₹{_indian_groups(round(abs(amount)))}"
    return f"{cur} {amount:,.0f}"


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
        return AtStake(round(amount, 2), currency, to_inr(amount, currency), kind, label, at_risk, deadline)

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
