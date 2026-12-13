from datetime import UTC, datetime, timedelta

from app.tickets.incidents import suggestions_from

NOW = datetime(2026, 12, 13, 20, 0, tzinfo=UTC)
M = timedelta(minutes=1)


def test_hotel_needs_three_tickets_from_two_agencies():
    rows = [("Marine Lights Hotel", 1, 10, NOW - 60 * M), ("Marine Lights Hotel", 2, 11, NOW - 30 * M), ("Marine Lights Hotel", 3, 12, NOW)]
    (s,) = suggestions_from("hotel", rows)
    assert s.ticket_ids == [1, 2, 3] and s.agencies == 3 and s.first_at == NOW - 60 * M
    assert "3 tickets from 3 agencies" in s.title
    assert suggestions_from("hotel", rows[:2]) == []  # only two tickets
    same_agency = [(k, t, 10, at) for k, t, _a, at in rows]
    assert suggestions_from("hotel", same_agency) == []  # one agency's problem, not a disruption


def test_supplier_needs_four_tickets():
    rows = [("Meridian Supply Co", i, 10 + i % 2, NOW) for i in range(3)]
    assert suggestions_from("supplier", rows) == []
    rows.append(("Meridian Supply Co", 9, 13, NOW))
    assert len(suggestions_from("supplier", rows)) == 1
