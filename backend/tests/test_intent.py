import pytest

from app.services.intent import AUTO_APPLY_THRESHOLD, suggest


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Refund not received for cancelled stay, check-in is tomorrow", "refund_delay"),
        ("guest standing at hotel lobby, front desk says no reservation", "supplier_no_show"),
        ("we were charged two times for one booking", "payment_issue"),
        ("pls change the lead guest name, spelling is wrong", "amendment_request"),
        ("can you request early checkin and a sea view room", "special_request"),
    ],
)
def test_unseen_phrasings(text, expected):
    top = suggest(text)[0]
    assert top.intent == expected


def test_journey_a_text_is_confident():
    top = suggest("Refund not received for cancelled stay\nWe cancelled within LCD, refund still not credited")[0]
    assert top.intent == "refund_delay"
    assert top.confidence >= AUTO_APPLY_THRESHOLD
