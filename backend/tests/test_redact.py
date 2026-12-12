import pytest

from app.ai.redact import mask_pii
from app.ai.triage import _user_message


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("write to ravi.k+ops@sky-travel.co.in today", "write to [email] today"),
        ("call +91 98765 43210", "call [phone]"),
        ("call +44 (20) 7946-0958", "call [phone]"),
        ("call +919876543210", "call [phone]"),
        ("mobile 9876543210", "mobile [phone]"),
        ("call 98765 43210 now", "call [phone] now"),
        ("office (020) 7946 0958", "office [phone]"),
        ("ring 020-7946-0958", "ring [phone]"),
        ("ring 555.123.4567", "ring [phone]"),
        ("Passport No: J8369854", "Passport No: [passport]"),
        ("passport number 123456789 for the guest", "passport number [passport] for the guest"),
        ("guest passport K1234567, TBOH 1234567", "guest passport [passport], TBOH 1234567"),
        ("pp#AB1234567 attached", "pp#[passport] attached"),
        ("ID copy A1234567 attached", "ID copy [passport] attached"),
        ("P<INDRAO<<ANITA<<<<<<<<<<<<<<<<<<<<<<<<<<<", "[passport]"),
    ],
)
def test_contact_details_are_masked(text: str, masked: str) -> None:
    assert mask_pii(text) == masked


@pytest.mark.parametrize(
    "text",
    [
        "TBOH 1234567 is wrong",
        "bookings 1234567 1234568 and 7654321",
        "TBOH: 123456789012 (long ref)",
        "check-in 12-03-2026, out 2026-03-15 14:30",
        "on 12.03.2026 at 10 30",
        "room 1204, 2 adults, INR 12 500 000",
        "rate 4500.00 per night",
        "passport expired last month",
        "flight EK512 lands at 10:30",
        "invoice INV2026001 and PNR ABC123",
        "booking 4471882, room 1204",
    ],
)
def test_booking_numbers_dates_and_amounts_survive(text: str) -> None:
    assert mask_pii(text) == text


def test_mixed_email_keeps_what_the_model_needs() -> None:
    body = "Guest Anita Rao, TBOH 1234567, Hotel Grand, 12-03-2026. Reach me on +91 98765 43210 or anita@agency.com"
    out = mask_pii(body)
    assert out == "Guest Anita Rao, TBOH 1234567, Hotel Grand, 12-03-2026. Reach me on [phone] or [email]"


def test_passport_masked_but_booking_and_name_kept() -> None:
    body = "Lead guest Anita Rao, passport J8369854, TBOH 4471882, check-in 12-03-2026"
    assert mask_pii(body) == "Lead guest Anita Rao, passport [passport], TBOH 4471882, check-in 12-03-2026"


def test_prompt_sent_to_the_llm_is_masked() -> None:
    msg = _user_message("From ops@agency.com", "TBOH 1234567, call 9876543210")
    assert "ops@agency.com" not in msg and "9876543210" not in msg
    assert "1234567" in msg
