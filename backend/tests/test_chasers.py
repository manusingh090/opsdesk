from datetime import UTC, datetime, timedelta

from app.tickets import chasers
from app.tickets.chasers import Status

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def test_only_a_bare_request_for_an_update_is_a_chaser():
    for text in ("Any update?", "Hi, any update on this please", "Still waiting for the refund. Please update.",
                 "Following up on this.", "What is the status?", "Kindly revert", "koi update?", "Update please!!"):
        assert chasers.is_chaser(text), text
    for text in ("Please cancel the booking instead", "Any update? Also please change the guest name to Ravi",
                 "This is unacceptable, I want a manager", "Thanks, the refund has arrived", "",
                 "any update " + "x" * 400):
        assert not chasers.is_chaser(text), text


def _status(**kw):
    base = {"ticket_id": 1002, "greeting": "Farah", "status": "open", "owner": "Aisha Khan (Agent 07)", "owner_role": "agent",
                "refund": None, "refund_currency": "INR", "promise": None, "eta": None, "tz": "Asia/Dubai"}
    return Status(**{**base, **kw})


def test_the_answer_says_only_what_opsdesk_knows():
    refund = {"status": "approved", "label": "Supplier approved", "amount": 116400, "eta": NOW - 2 * 24 * H, "late": True, "late_by": "2 days"}
    promise = {"phrase": "within 3 hours", "made_by": "Aisha", "due_at": NOW + 2 * H}
    eta = {"state": "on_track", "text": "Cases like this are usually resolved within about 10 hours."}
    text = chasers.compose(_status(refund=refund, promise=promise, eta=eta), NOW)
    assert text.startswith("Hello Farah,")
    assert "- Aisha Khan (Agent 07) is handling it." in text
    assert "- The refund of ₹1,16,400 is at “supplier approved”; it was expected by 12 Dec, 16:00 Dubai time, so it is 2 days late." in text
    assert "- We said “within 3 hours”; that is due by 14 Dec, 18:00 Dubai time." in text
    assert "usually resolved" not in text  # beside a late refund the usual time reads as an excuse
    assert "Aisha has been told you asked" in text and text.endswith(chasers.LABEL)
    on_time = chasers.compose(_status(promise=promise, eta=eta), NOW)
    assert "- Cases like this are usually resolved within about 10 hours." in on_time


def test_escalated_unassigned_and_passed_promises_are_said_plainly():
    assert "an Escalation Manager" in chasers.compose(_status(status="escalated", owner="Daniel Ortiz (EM, Global)"), NOW)
    assert "will be assigned shortly" in chasers.compose(_status(owner=None), NOW)
    late = chasers.compose(_status(promise={"phrase": "by tomorrow", "made_by": "Aisha", "due_at": NOW - H}), NOW)
    assert "that time has passed" in late
    waiting = chasers.compose(_status(eta={"state": "waiting_on_you", "text": "Waiting for your reply."}), NOW)
    assert "Waiting for your reply" not in waiting  # they just replied
