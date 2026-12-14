from datetime import UTC, datetime

from app.reports.cost import compute_numbers, month_bounds


def test_month_bounds():
    start, elapsed = month_bounds(datetime(2026, 12, 16, 0, 0, tzinfo=UTC))
    assert start == datetime(2026, 12, 1, tzinfo=UTC)
    assert abs(elapsed - 15 / 31) < 1e-9


def test_saving_against_zendesk_seats():
    n = compute_numbers(seats=9, seat_price=215, infra_monthly=150, llm_mtd=1.5, tickets_mtd=300, elapsed=0.5)
    assert n.zendesk_monthly == 1935  # 9 x $215
    assert n.llm_projected_month == 3.0  # same daily rate for the whole month
    assert n.opsdesk_monthly == 153.0
    assert n.saving_monthly == 1782.0 and n.saving_share == round(1782 / 1935, 3)
    assert n.cost_per_ticket == round((75 + 1.5) / 300, 4)  # half the infra so far + tokens


def test_no_wild_projection_on_day_one_and_no_division_by_zero():
    n = compute_numbers(seats=0, seat_price=215, infra_monthly=150, llm_mtd=0.4, tickets_mtd=0, elapsed=0.001)
    assert n.llm_projected_month == 0.4
    assert n.saving_share is None and n.cost_per_ticket is None and n.opsdesk_per_seat is None
