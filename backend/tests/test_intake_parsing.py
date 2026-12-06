from app.services.intake import clean_body, clean_subject, priority_for, tboh_candidates, ticket_ref


def test_clean_body_drops_quotes_and_signature():
    body = "Still no refund.\n\nOn Mon, 1 Dec 2026 at 10:00, OpsDesk wrote:\n> Refund initiated\n> thanks"
    assert clean_body(body) == "Still no refund."
    assert clean_body("Hello\n> quoted\nmore\n-- \nFarah\nSkyline") == "Hello\nmore"


def test_subject_cleanup_and_ticket_reference():
    assert clean_subject("RE: Fwd: [OpsDesk #1309] Booking on request") == "Booking on request"
    assert ticket_ref("Re: [OpsDesk #1309] Booking on request") == 1309
    assert ticket_ref("Booking on request") is None


def test_tboh_extraction_prefers_explicit_reference():
    assert tboh_candidates("Refund for TBOH: 4471882", "also see 5520417") == ["4471882", "5520417"]
    assert tboh_candidates("Booking 4471950", "call +971 50 1234567.5") == ["4471950"]
    assert tboh_candidates("no refs", "amount 12.50") == []


def test_urgent_wording_raises_priority():
    assert priority_for("URGENT: guest at reception", "") == "P2"
    assert priority_for("Invoice copy", "please send when you can") == "P3"


def test_public_mail_domains_never_match_by_domain():
    from app.services.intake import PUBLIC_DOMAINS

    assert {"gmail.com", "outlook.com", "yahoo.com"} <= PUBLIC_DOMAINS
    assert "skyline.demo" not in PUBLIC_DOMAINS
