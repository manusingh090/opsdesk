from app.tickets import learned_replies as lr

HOTELS = ["Corniche Pearl Hotel", "Palm Crescent Resort"]
GOOD = "Hello, I have checked booking {b} with the supplier: the refund is approved and will reach your wallet by {d}."
VAGUE = "Hello, we are checking the refund for {b} and will update you soon."


def test_specifics_become_placeholders():
    assert lr.shape(GOOD.format(b="4471882", d="16 Dec"), HOTELS) == (
        "I have checked booking {tboh} with the supplier: the refund is approved and will reach your wallet by [date].")
    assert lr.shape("Hi Farah, Corniche Pearl Hotel has confirmed ₹1,16,400.", HOTELS) == "{hotel} has confirmed [amount]."


def _rows(n_good=20, good_csat=5, n_vague=40, vague_csat=3):
    rows = []
    for i in range(n_good):
        rows.append((i, "refund_delay", GOOD.format(b=f"44{i:05d}", d=f"{i % 28 + 1} Dec"), good_csat if i % 2 else None))
    for i in range(n_vague):
        rows.append((1000 + i, "refund_delay", VAGUE.format(b=f"55{i:05d}"), vague_csat))
    return rows


def test_a_well_rated_reply_typed_by_hand_is_proposed():
    [p] = lr.suggest(_rows(), HOTELS, templates=[], dismissed=set())
    assert p["intent"] == "refund_delay" and p["uses"] == 20 and p["rated"] == 10 and p["avg_csat"] == 5.0
    assert p["theme_avg_csat"] < 4 and "{tboh}" in p["text"] and len(p["sample_ticket_ids"]) == 5
    body = lr.template_body(p["text"])
    assert body.startswith("Hello {requester},") and body.endswith("{agent}")


def test_nothing_is_proposed_when_rare_mediocre_covered_or_dismissed():
    assert lr.suggest(_rows(n_good=10), HOTELS, [], set()) == []  # used too rarely
    assert lr.suggest(_rows(good_csat=3), HOTELS, [], set()) == []  # not rated well
    text = lr.shape(GOOD.format(b="4471882", d="16 Dec"), HOTELS)
    covered = [("refund_delay", "Hello {requester}, " + text)]
    assert lr.suggest(_rows(), HOTELS, covered, set()) == []  # a template already says it
    fp = lr.fingerprint("refund_delay", text)
    assert lr.suggest(_rows(), HOTELS, [], {fp}) == []  # dismissed before
