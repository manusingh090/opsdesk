"""Plan B rebooking: when a guest is refused or a booking falls through, find a room nearby.

A ticketing tool can only track the problem; Plan B solves the stay. For a ticket on a
booking it offers the three best equivalent rooms from availability (a mock of TBO's
inventory API): same city, same or better stars (one star lower only if nothing else is
free), ranked by distance and by the price difference in the agency's currency.

Who pays: if the supplier is at fault (guest refused, unconfirmed, cancelled by the
supplier, or a declared disruption), TBO pays the difference now and claims it back
from the supplier; otherwise the difference is agreed with the agency.

Hold a room (2 hours, it comes off availability), then Confirm: a new booking is made
for the same dates, the old one is marked rebooked, the agency gets the details in the
case, and a supplier claim is recorded. Release puts the room back. In a disruption,
"Find rooms for everyone" holds the best free room for every affected booking at once.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_STATUSES, Booking, Comment, InventoryHotel, Rebooking, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.mail import outbox
from app.tickets.money import FX_TO_USD
from app.tickets.timeline import add_event

HOLD = timedelta(hours=2)
SUPPLIER_FAULT_INTENTS = ("supplier_no_show", "booking_confirmation", "inventory_sync")
DEFAULT_NIGHTS = 2
OPTIONS = 3


class PlanBError(ValueError):
    pass


def km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)), 1)


def convert(amount: float, frm: str, to: str) -> float:
    return round(amount * FX_TO_USD.get(frm, 1.0) / FX_TO_USD.get(to, 1.0), 2)


def liability(t: Ticket, b: Booking) -> str:
    if (b.status or "").lower() == "supplier_cancelled" or t.intent in SUPPLIER_FAULT_INTENTS or t.incident_id is not None:
        return "supplier"
    return "agency"


@dataclass
class Option:
    hotel: InventoryHotel
    distance_km: float
    nights: int
    total: float  # in the hotel's currency
    total_in_booking: float  # in the agency's currency
    difference: float  # vs what the agency paid, in the agency's currency
    lower_stars: bool

    def as_dict(self, currency: str, who: str) -> dict[str, Any]:
        h = self.hotel
        if self.difference <= 0:
            pays = "No extra cost"
        elif who == "supplier":
            pays = f"TBO pays {currency} {self.difference:,.0f} now and claims it from the supplier"
        else:
            pays = f"{currency} {self.difference:,.0f} more, to agree with the agency"
        return {
            "inventory_id": h.id, "hotel_name": h.name, "stars": h.stars, "supplier_name": h.supplier_name,
            "distance_km": self.distance_km, "nights": self.nights, "rate": h.nightly_rate, "rate_currency": h.currency,
            "total": self.total, "total_in_booking": self.total_in_booking, "difference": self.difference,
            "currency": currency, "rooms_left": h.rooms_left, "lower_stars": self.lower_stars, "liability": who, "who_pays": pays,
        }


def rank(origin: InventoryHotel | None, candidates: list[InventoryHotel], *, nights: int, paid: float | None,
         paid_currency: str) -> list[Option]:
    """Pure: the best equivalent rooms, nearest and cheapest first."""
    stars = origin.stars if origin else 4
    lat, lon = (origin.lat, origin.lon) if origin else (candidates[0].lat, candidates[0].lon) if candidates else (0, 0)
    pool = [c for c in candidates if c.rooms_left > 0 and c.stars >= stars]
    lower = False
    if not pool:
        pool = [c for c in candidates if c.rooms_left > 0 and c.stars >= stars - 1]
        lower = True
    out = []
    for c in pool:
        total = round(c.nightly_rate * nights, 2)
        in_booking = convert(total, c.currency, paid_currency)
        diff = round(in_booking - paid, 2) if paid is not None else in_booking
        out.append(Option(c, km(lat, lon, c.lat, c.lon), nights, total, in_booking, diff, lower and c.stars < stars))
    # A kilometre is worth about USD 25 of price difference to a guest standing at reception.
    out.sort(key=lambda o: (o.distance_km * 25 + max(o.difference, 0) * FX_TO_USD.get(paid_currency, 1.0), o.distance_km))
    return out[:OPTIONS]


def _context(db: Session, t: Ticket) -> tuple[Booking, InventoryHotel | None, list[InventoryHotel]]:
    if not t.tboh:
        raise PlanBError("Plan B needs a booking on the ticket")
    b = db.get(Booking, t.tboh)
    if b is None:
        raise PlanBError("Booking not found")
    origin = db.scalar(select(InventoryHotel).where(InventoryHotel.city == b.city, InventoryHotel.name == b.hotel_name))
    others = list(db.scalars(select(InventoryHotel).where(InventoryHotel.city == b.city, InventoryHotel.name != b.hotel_name)))
    return b, origin, others


def options(db: Session, t: Ticket) -> dict[str, Any]:
    b, origin, others = _context(db, t)
    currency = b.currency or "USD"
    who = liability(t, b)
    nights = b.nights or DEFAULT_NIGHTS
    ranked = rank(origin, others, nights=nights, paid=b.amount, paid_currency=currency)
    return {
        "booking": {"tboh": b.tboh, "hotel_name": b.hotel_name, "city": b.city, "stars": origin.stars if origin else None,
                    "nights": nights, "paid": b.amount, "currency": currency, "check_in": b.check_in, "status": b.status},
        "liability": who,
        "options": [o.as_dict(currency, who) for o in ranked],
        "rebookings": [rebooking_out(r) for r in db.scalars(select(Rebooking).where(Rebooking.ticket_id == t.id).order_by(Rebooking.created_at))],
    }


def rebooking_out(r: Rebooking) -> dict[str, Any]:
    return {
        "id": r.id, "status": r.status, "hotel_name": r.hotel_name, "stars": r.stars, "distance_km": r.distance_km,
        "nights": r.nights, "total_in_booking": r.total_in_booking, "difference": r.difference, "currency": r.currency,
        "liability": r.liability, "hold_expires_at": r.hold_expires_at, "new_tboh": r.new_tboh, "held_by": r.held_by_label,
        "claim": r.claim_amount,
    }


def hold(db: Session, t: Ticket, inventory_id: int, actor: str) -> Rebooking:
    if t.status not in ACTIVE_STATUSES:
        raise PlanBError("Plan B is for open tickets")
    b, origin, others = _context(db, t)
    if db.scalar(select(Rebooking).where(Rebooking.ticket_id == t.id, Rebooking.status.in_(("held", "confirmed")))):
        raise PlanBError("This ticket already has a room held or rebooked")
    h = db.scalar(select(InventoryHotel).where(InventoryHotel.id == inventory_id).with_for_update())
    if h is None or h.city != b.city or h.name == b.hotel_name:
        raise PlanBError("That hotel is not an option for this booking")
    if h.rooms_left <= 0:
        raise PlanBError(f"{h.name} has no rooms left")
    currency = b.currency or "USD"
    (opt,) = rank(origin, [h], nights=b.nights or DEFAULT_NIGHTS, paid=b.amount, paid_currency=currency) or [None]
    if opt is None:
        raise PlanBError("That hotel is not equivalent to the booking")
    h.rooms_left -= 1
    now = utcnow()
    r = Rebooking(
        ticket_id=t.id, agency_id=t.agency_id, original_tboh=b.tboh, inventory_hotel_id=h.id, hotel_name=h.name, stars=h.stars,
        distance_km=opt.distance_km, nights=opt.nights, total_in_booking=opt.total_in_booking, difference=opt.difference,
        currency=currency, liability=liability(t, b), status="held", hold_expires_at=now + HOLD, held_by_label=actor, created_at=now,
    )
    db.add(r)
    db.flush()
    add_event(db, t, "planb", f"Plan B: held a room at {h.name} ({h.stars}★, {opt.distance_km} km) until {r.hold_expires_at:%H:%M} UTC", actor_label=actor)
    return r


def release(db: Session, r: Rebooking, actor: str, why: str = "released") -> None:
    if r.status != "held":
        raise PlanBError(f"This room is already {r.status}")
    h = db.get(InventoryHotel, r.inventory_hotel_id)
    if h is not None:
        h.rooms_left += 1
    r.status = "released"
    t = db.get(Ticket, r.ticket_id)
    add_event(db, t, "planb", f"Plan B: room at {r.hotel_name} {why}", actor_label=actor)


def confirm(db: Session, r: Rebooking, actor: str, actor_id: int | None) -> Booking:
    if r.status != "held":
        raise PlanBError(f"This room is already {r.status}")
    t = db.get(Ticket, r.ticket_id)
    old = db.get(Booking, r.original_tboh)
    h = db.get(InventoryHotel, r.inventory_hotel_id)
    new_tboh = f"8{r.id:06d}"
    nb = Booking(
        tboh=new_tboh, agency_id=old.agency_id, hotel_name=h.name, city=h.city, supplier_name=h.supplier_name,
        check_in=old.check_in, lcd=old.lcd, hotel_tz=old.hotel_tz, status="confirmed", amount=r.total_in_booking, currency=r.currency,
        nights=r.nights,
    )
    db.add(nb)
    old.status = "rebooked"
    r.status, r.new_tboh = "confirmed", new_tboh
    if r.liability == "supplier" and r.difference > 0:
        r.claim_amount = r.difference
    cost = ("at no extra cost to you" if r.difference <= 0 or r.liability == "supplier"
            else f"with a difference of {r.currency} {r.difference:,.0f} we will confirm with you")
    body = (
        f"We have moved your guest to {h.name} ({h.stars}★, {r.distance_km} km away) for the same dates, {cost}. "
        f"New booking reference: {new_tboh}. The guest can go straight there; the hotel has the booking."
    )
    c = Comment(agency_id=t.agency_id, ticket_id=t.id, author_id=actor_id, author_label=actor, visibility="external", body=body, created_at=utcnow())
    db.add(c)
    db.flush()
    outbox.queue_reply(db, t, c)
    add_event(db, t, "planb", f"Rebooked to {h.name} as {new_tboh}; booking {old.tboh} marked rebooked", actor_label=actor, actor_id=actor_id, public=True)
    if r.claim_amount:
        add_event(db, t, "planb", f"Supplier claim recorded: {r.currency} {r.claim_amount:,.0f} from {old.supplier_name} (supplier at fault)",
                  actor_label=actor, actor_id=actor_id)
    return nb


def rehouse(db: Session, tickets: list[Ticket], actor: str) -> list[dict[str, Any]]:
    """Hold the best free room for each ticket that has none yet (a disruption)."""
    out = []
    for t in tickets:
        try:
            ranked = options(db, t)
        except PlanBError:
            continue
        if any(x["status"] in ("held", "confirmed") for x in ranked["rebookings"]) or not ranked["options"]:
            continue
        r = hold(db, t, ranked["options"][0]["inventory_id"], actor)
        out.append({"ticket_id": t.id, **rebooking_out(r)})
    return out


def expire(now: datetime | None = None) -> int:
    """Worker: rooms held past their time go back to availability."""
    now = now or utcnow()
    n = 0
    with session_for(SYSTEM) as db:
        for r in db.scalars(select(Rebooking).where(Rebooking.status == "held", Rebooking.hold_expires_at < now).with_for_update(skip_locked=True)):
            release(db, r, "Plan B", "released: the 2-hour hold ran out")
            n += 1
        db.commit()
    return n
