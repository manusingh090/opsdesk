from app.reports.suppliers import score


def test_score_loses_points_per_factor():
    s, factors = score(tickets=100, no_show=20, breached=30, median_reply_hours=12, cancellations=5)
    assert s == 0 and [f.points_lost for f in factors] == [40, 30, 20, 10]
    s, factors = score(tickets=100, no_show=5, breached=6, median_reply_hours=None, cancellations=0)
    lost = {f.key: f.points_lost for f in factors}
    assert lost == {"no_show": 10.0, "breach": 6.0, "reply": 0.0, "cancel": 0.0} and s == 84


def test_score_with_no_tickets_does_not_divide_by_zero():
    s, _ = score(tickets=0, no_show=0, breached=0, median_reply_hours=0.75, cancellations=1)
    assert 0 <= s <= 100
