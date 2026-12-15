from datetime import UTC, datetime, timedelta

from app.db.models import Booking
from app.tickets.arrivals import assess

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def _b(**kw) -> Booking:
    base = {"tboh": "1", "hotel_name": "Marine Lights Hotel", "supplier_name": "Meridian Supply Co", "check_in": NOW + 10 * H, "status": "confirmed"}
    base.update(kw)
    return Booking(**base)


def _risk(b, **kw):
    args = {"watch_hotels": set(), "watch_suppliers": set(), "disrupted": set(), "hotel_problems": 0, "case_id": None, "reconfirmed": False}
    args.update(kw)
    return assess(b, NOW, **args)


def test_a_quiet_confirmed_arrival_is_low():
    r = _risk(_b())
    assert r.score == 0 and r.level == "low"


def test_signals_add_up():
    r = _risk(_b(status="on request"), watch_suppliers={"Meridian Supply Co"})
    assert r.score == 60 and r.level == "high" and r.reasons == ["Not confirmed yet", "Meridian Supply Co on the watch list"]
    r = _risk(_b(check_in=NOW + 3 * H), hotel_problems=2, case_id=1003)
    assert r.score == 35 and r.level == "medium"
    assert "2 other open problems at this hotel" in r.reasons and "Arrives within 6 hours" in r.reasons


def test_a_disruption_and_a_watched_hotel_make_it_high():
    r = _risk(_b(), disrupted={"Marine Lights Hotel"}, watch_hotels={"Marine Lights Hotel"})
    assert r.score == 55 and r.level == "high"


def test_a_hotel_reconfirmation_clears_the_risk():
    r = _risk(_b(status="on request"), reconfirmed=True, disrupted={"Marine Lights Hotel"})
    assert r.score == 0 and r.reasons == ["Reconfirmed by the hotel"]


def test_a_hotel_always_gets_time_to_answer():
    from app.tickets.arrivals import answer_deadline

    assert answer_deadline(NOW + 20 * H, NOW) == NOW + 16 * H  # the usual 4h before check-in
    assert answer_deadline(NOW + 3 * H, NOW) == NOW + 1 * H  # asked late: still an hour
    assert answer_deadline(NOW + 30 * timedelta(minutes=1), NOW) == NOW + 30 * timedelta(minutes=1)  # never after check-in
