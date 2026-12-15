from datetime import UTC, datetime, timedelta

from app.db.models import Booking
from app.tickets import tracker
from app.tickets.proactive import findings_for

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
D = timedelta(days=1)


def _b(**kw) -> Booking:
    base = {"tboh": "4471777", "agency_id": 1, "hotel_name": "Palm", "city": "Dubai", "supplier_name": "Desert Rose", "hotel_tz": "Asia/Dubai",
                "check_in": NOW + 20 * D, "lcd": None, "status": "cancelled", "amount": 4850.0, "currency": "AED"}
    base.update(kw)
    return Booking(**base)


def test_refund_stages_and_lateness():
    b = _b(refund_status="with_supplier", refund_eta=NOW + 2 * D, refund_requested_at=NOW - 3 * D, refund_with_supplier_at=NOW - D)
    v = tracker.refund_view(b, NOW)
    assert [s["done"] for s in v["steps"]] == [True, True, False, False] and v["steps"][1]["current"]
    assert not v["late"]
    late = tracker.refund_view(b, NOW + 3 * D)
    assert late["late"] and late["late_by"] == "1 day"
    assert tracker.refund_view(_b(), NOW) is None


def test_advice_says_when_no_ticket_is_needed():
    on_track = _b(refund_status="approved", refund_eta=NOW + D)
    assert tracker.advice(on_track, tracker.refund_view(on_track, NOW), [], NOW)["needs_ticket"] is False
    late = _b(refund_status="approved", refund_eta=NOW - D)
    assert tracker.advice(late, tracker.refund_view(late, NOW), [], NOW)["needs_ticket"] is True
    case = tracker.advice(late, tracker.refund_view(late, NOW), [{"id": 1002}], NOW)
    assert case["needs_ticket"] is False and "#1002" in case["text"]  # someone is already on it


def test_public_view_hides_amount_and_supplier():
    b = _b(refund_status="approved", refund_eta=NOW + D, refund_amount=4850.0)
    v = tracker.public_view(b, "Skyline Travels", NOW)
    assert "amount" not in v["refund"] and "supplier_name" not in v and v["shared_by"] == "Skyline Travels"
    assert v["refund"]["steps"][-1]["label"] == "Refunded to your travel agency"


def test_share_links_are_signed_and_expire():
    token, expires = tracker.make_link("4471777", NOW)
    assert tracker.read_link(token, NOW) == "4471777"
    assert tracker.read_link(token, expires + timedelta(seconds=1)) is None
    _tboh, exp, sig = token.split(".")
    assert tracker.read_link(f"4471882.{exp}.{sig}", NOW) is None  # another booking, same signature
    assert tracker.read_link("garbage", NOW) is None


def test_deflection_counts_lookups_not_followed_by_a_ticket():
    lookups = [(1, "A", NOW), (1, "B", NOW), (2, "A", NOW)]
    tickets = [(1, "A", NOW + timedelta(hours=2)), (2, "A", NOW + 3 * D)]  # agency 2's came too late to count
    assert tracker.deflection(lookups, tickets) == {"lookups": 3, "avoided": 2, "became_tickets": 1}


def test_refund_overdue_opens_a_proactive_case_after_a_day():
    b = _b(refund_status="approved", refund_eta=NOW - timedelta(hours=12))
    assert findings_for(b, NOW) == []
    (f,) = findings_for(b, NOW + D)
    assert f.rule == "refund_overdue" and f.intent == "refund_delay"
    assert findings_for(_b(refund_status="credited", refund_eta=NOW - 5 * D), NOW) == []
