from app.db.models import Booking, InventoryHotel, Ticket
from app.tickets.planb import convert, km, liability, rank


def _h(name, stars, lat, lon, rate, rooms=3, cur="INR"):
    return InventoryHotel(name=name, city="Mumbai", stars=stars, lat=lat, lon=lon, supplier_name="X", nightly_rate=rate, currency=cur, rooms_left=rooms)


ORIGIN = _h("Marine Lights Hotel", 4, 18.943, 72.823, 9800, rooms=0)


def test_distance_and_currency():
    assert km(18.943, 72.823, 18.940, 72.826) == 0.5
    assert convert(100, "GBP", "INR") == 11700 and convert(1000, "INR", "INR") == 1000
    assert convert(240, "AED", "USD") == round(240 * 24 / 88, 2)


def test_nearest_equivalent_room_first_and_no_downgrade():
    sea = _h("Sea Breeze Residency", 4, 18.940, 72.826, 9200)
    colaba = _h("Colaba Harbour Inn", 3, 18.910, 72.817, 6100)  # cheaper, but a star lower
    bandra = _h("Bandra Bay Suites", 5, 19.060, 72.830, 16500)
    full = _h("Gateway Grand", 5, 18.922, 72.834, 14200, rooms=0)
    ranked = rank(ORIGIN, [bandra, colaba, full, sea], nights=2, paid=19600, paid_currency="INR")
    assert [o.hotel.name for o in ranked] == ["Sea Breeze Residency", "Bandra Bay Suites"]
    assert ranked[0].difference == -1200 and not ranked[0].lower_stars


def test_one_star_lower_only_when_nothing_else_is_free():
    colaba = _h("Colaba Harbour Inn", 3, 18.910, 72.817, 6100)
    (o,) = rank(ORIGIN, [colaba], nights=1, paid=9800, paid_currency="INR")
    assert o.lower_stars and o.difference == -3700


def test_difference_is_in_the_agency_currency():
    (o,) = rank(ORIGIN, [_h("Gateway Grand", 5, 18.922, 72.834, 14200)], nights=1, paid=100, paid_currency="USD")
    assert o.total_in_booking == round(14200 / 88, 2) and o.difference == round(14200 / 88 - 100, 2)


def test_supplier_pays_when_it_is_at_fault():
    b = Booking(status="confirmed")
    assert liability(Ticket(intent="supplier_no_show", incident_id=None), b) == "supplier"
    assert liability(Ticket(intent="special_request", incident_id=7), b) == "supplier"  # a declared disruption
    assert liability(Ticket(intent="amendment_request", incident_id=None), Booking(status="supplier_cancelled")) == "supplier"
    assert liability(Ticket(intent="amendment_request", incident_id=None), b) == "agency"
