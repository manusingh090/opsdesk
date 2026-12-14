from datetime import UTC, datetime, timedelta

from app.reports.insights import emerging_themes

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
D = timedelta(days=1)
VISA = ["Need a visa support letter from the hotel", "Visa letter from the hotel for the guest please",
        "Embassy wants a hotel visa letter with the booking dates"]
ROOMING = ["Please send the rooming list to the hotel", "Rooming list for our group not received by the hotel"]
CONTEXT = "Please treat as priority, the agency has a corporate client."
ORDINARY = ["Refund not received for cancelled booking", "Hotel cannot find booking", "Booking still on request"]


def _unplaced():
    rows, i = [], 0
    for k in range(12):
        rows.append((i, f"{VISA[k % 3]}. {CONTEXT}", NOW - (k % 5) * D))
        i += 1
    for k in range(10):
        rows.append((i, f"{ROOMING[k % 2]}. {CONTEXT}", NOW - (9 + k) * D))
        i += 1
    return rows


def _all(unplaced):
    return [t for _i, t, _c in unplaced] + [f"{ORDINARY[k % 3]}. {CONTEXT}" for k in range(300)]


def test_topics_outside_the_taxonomy_are_found_named_and_kept_apart():
    found = {e["label"]: e for e in emerging_themes(_unplaced(), _all(_unplaced()), NOW)}
    assert set(found) == {"Visa letter", "Rooming list"}
    assert found["Visa letter"]["tickets"] == 12 and found["Visa letter"]["rising"]
    assert found["Rooming list"]["tickets"] == 10 and not found["Rooming list"]["rising"]
    assert all("visa" in s["title"].lower() for s in found["Visa letter"]["samples"])


def test_too_few_or_everyday_phrases_are_not_themes():
    assert emerging_themes(_unplaced()[:5], _all(_unplaced()), NOW) == []
    plain = [(i, f"{ORDINARY[i % 3]}. {CONTEXT}", NOW) for i in range(30)]
    assert emerging_themes(plain, _all(plain), NOW) == []  # as common everywhere as among the unplaced
