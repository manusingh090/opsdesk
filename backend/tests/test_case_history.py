from datetime import UTC, datetime, timedelta

from app.ai import case_history as ch
from app.ai.case_history import CaseTicket, Facts, Message

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)
D = timedelta(days=1)


def _facts(messages, promises=(), refund=None, tickets=None, escalations=0):
    tickets = tickets or [
        CaseTicket(1001, "Refund request", "resolved", "Refund delay", NOW - 5 * D, "Aisha", rating=2, rating_comment="We had to chase twice."),
        CaseTicket(1002, "Refund still not received", "open", "Refund delay", NOW - D, "Aisha", current=True),
    ]
    return Facts(1002, "4471882", tickets, list(messages), list(promises), refund, escalations)


def _m(ticket, at, side, body="text"):
    return Message(ticket, at, side, "Farah" if side == "agency" else "Aisha", body)


def test_repeat_contacts_across_linked_tickets_and_chasing_since_our_update():
    b = ch.brief(_facts([
        _m(1001, NOW - 5 * D, "agency"),
        _m(1001, NOW - 4 * D, "tbo", "It should reach your wallet within 48 hours."),
        _m(1001, NOW - 2 * D, "agency"),
        _m(1002, NOW - D, "agency"),
    ]), NOW)
    assert b["headline"] == "3 contacts from the agency about booking 4471882 over 5 days, across 2 tickets"
    assert b["contacts"] == 3 and b["chased_since_update"] == 2 and b["linked"] == 1
    assert "The agency has written 2 times since our last update (4d ago)." in b["points"]
    assert "acknowledge that they have had to chase" in b["advice"]
    # the earlier ticket, with its poor rating, quoted once and punctuated once
    assert "#1001 Refund request (resolved, 9 Dec): rated 2/5, “We had to chase twice.”" in b["points"]
    assert "answer the complaint" in b["advice"]


def test_promises_and_refund_shape_the_next_reply():
    promises = [
        {"ticket_id": 1001, "phrase": "within 48 hours", "made_by": "Aisha", "made_at": NOW - 4 * D, "due_at": NOW - 2 * D, "status": "broken"},
        {"ticket_id": 1002, "phrase": "by tomorrow", "made_by": "Aisha", "made_at": NOW - H, "due_at": NOW + 3 * H, "status": "open"},
    ]
    refund = {"status": "approved", "label": "Supplier approved", "eta": NOW - 2 * D, "late": True, "late_by": "2 days"}
    b = ch.brief(_facts([_m(1002, NOW - D, "agency")], promises, refund), NOW)
    assert "Aisha promised “within 48 hours” on 10 Dec; it was not kept." in b["points"]
    assert "Open promise by Aisha: “by tomorrow”, due in 3h." in b["points"]
    assert "Refund: supplier approved, expected 12 Dec, 2 days late." in b["points"]
    assert "do not repeat it" in b["advice"] and "a new date" in b["advice"]


def test_first_contact_with_no_reply_and_nothing_linked():
    t = [CaseTicket(1002, "Hotel cannot find booking", "new", None, NOW - H, None, current=True)]
    b = ch.brief(_facts([_m(1002, NOW - H, "agency")], tickets=t), NOW)
    assert b["headline"] == "1 contact from the agency about booking 4471882 over 1h"
    assert b["points"] == ["Nobody at TBO has replied to the agency on this case yet."]
    assert b["linked"] == 0 and b["advice"] is None


def test_text_for_the_ai_keeps_ticket_numbers_and_skips_the_current_thread_when_asked():
    f = _facts([_m(1001, NOW - 5 * D, "agency", "First ask"), _m(1002, NOW - D, "agency", "Second ask")])
    assert "#1001" in ch.earlier_messages(f) and "#1002" in ch.earlier_messages(f)
    assert "Second ask" not in ch.earlier_messages(f, other_tickets_only=True)
    text = ch.as_text(ch.brief(f, NOW))
    assert text.startswith("2 contacts from the agency") and "\n- " in text


def test_ai_summary_must_stay_on_the_case(monkeypatch):
    f = _facts([_m(1001, NOW - 5 * D, "agency"), _m(1002, NOW - D, "agency")])
    b = ch.brief(f, NOW)
    seen = {}

    def fake_chat_json(*, parse, user, **_kw):
        seen["user"] = user
        ok = parse({"summary": "- #1001 asked twice about refund 9999999", "ticket_ids": [1001]})
        try:
            parse({"summary": "- see #4242", "ticket_ids": [4242]})
        except ValueError:
            seen["rejected"] = True
        return type("Out", (), {"value": ok, "status": "ok"})()

    monkeypatch.setattr(ch.llm, "chat_json", fake_chat_json)
    text, status = ch.ai_summary(b, f)
    assert status == "ok" and seen["rejected"]
    assert "9999999" not in text and "[check]" in text  # a number that is not on the case is not trusted
    assert "<brief>" in seen["user"] and "<messages>" in seen["user"]


def test_the_draft_prompt_carries_the_history_block():
    from app.ai import drafts

    c = drafts.Context(facts="Ticket: #1002", thread="Original request: refund", template=None, example=None,
                       history="2 contacts from the agency.\n- We promised x", known="", fallback=None)
    msg = drafts._user_message(c)
    assert "<history>" in msg and "2 contacts from the agency" in msg
    no_history = drafts._user_message(drafts.Context("f", "t", None, None, None, "", None))
    assert "<history>" not in no_history
