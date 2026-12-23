"""Synthetic seed data, built around the brief's demo journeys.

All times are relative to "now", so the SLA clocks are live whenever you seed.
Kept minimal on purpose: the agencies, staff, 30 bookings and 11 demo tickets
covering each journey, so everything else on screen is what you create yourself.

    python -m app.db.seed            # seed if empty
    python -m app.db.seed --reset    # wipe and reseed

The tickets:
  Journey A  Skyline Travels, TBOH 4471882: a resolved refund and its follow-up, both
             owned by Agent 07. A third contact on that booking auto-links and routes back.
  Journey B  Globetrek, TBOH 5520660: guest refused at check-in, P1, waiting in Triage.
  Journey C  Skyline, TBOH 4472610: booking on request, a supplier and hotel thread that
             stays with the ticket after it is transferred from Omar to Aisha.
  Journey D  Globetrek, TBOH 5520417 (arrived by email): check-in in 3h, at risk.
             Northwind, TBOH 6610233: its LCD-driven deadline has passed, so the SLA
             monitor auto-escalates it on startup (that fills the Escalation Manager queue).
Bookings with no ticket (4471950, 4472301, 4473009, 5520999, 6610777, 7730881) are there
for raising your own tickets and emails. One email from an unknown sender waits in the Inbox.
Disruption: Marine Lights Hotel has three open tickets from three agencies tonight (Globetrek's
Journey B ticket plus Skyline 4473555 and Northwind 6610555), so Disruptions suggests an incident.
Tracker: Skyline's refund on 4471777 is with the supplier and on track (no ticket needed),
4471905 was credited, and 4471882's refund (Journey A) is two days late.
Multilingual: Northwind 6610808 is in Spanish, worked by Clara (no Spanish) through translations.
SLA pause: Lotus 7731900 is pending on the agency's answer, so its P3 clock is paused.
Group booking: Lotus's wedding block GRP-7720, 8 rooms tomorrow, two still on request.
Arrival radar: 4471300, 5520300, 6610300 and 7731300 arrive within 24h, confirmed and low risk.
Proactive: Lotus Trails booking 7731204 is still on request 14h before check-in and nobody has
written, so the proactive watch opens a case for it on its first run (within a minute of seeding).

Optional: --history N (or OPSDESK_SEED_HISTORY_TICKETS=N) also loads N resolved tickets over
the last 180 days, so Insights has trends to find, the export runs past a 3K-row cap and the
pilot gate has data. The demo tickets are unchanged either way.
"""

import argparse
import logging
import random
import time
from datetime import datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS, THEMES
from app.auth import hash_password
from app.config import get_settings
from app.db.history import PLAYBOOK_STEPS_SQL, REPLIES_SQL, SURVEYS_SQL, generate_history
from app.db.models import (
    Agency,
    Booking,
    Comment,
    Contact,
    Holiday,
    InboundEmail,
    InventoryHotel,
    PilotSettings,
    Playbook,
    PlaybookStep,
    RoutingConfig,
    Survey,
    Ticket,
    TicketPlaybookStep,
    User,
)
from app.db.session import admin_session, utcnow
from app.db.setup import setup_database
from app.tickets import calendar, linkage, playbooks, promises, side_threads, sla, templates, tiers
from app.tickets.money import REGION_CURRENCY
from app.tickets.routing import DEFAULT_WEIGHTS
from app.tickets.timeline import add_event

log = logging.getLogger(__name__)

H = timedelta(hours=1)
D = timedelta(days=1)

AGENCIES = [
    # name, city, country, region, requester email, requester name
    ("Skyline Travels", "Dubai", "AE", "ME", "ops@skyline.demo", "Farah (Skyline Travels)"),
    ("Globetrek Holidays", "Mumbai", "IN", "IN", "desk@globetrek.demo", "Arjun (Globetrek Holidays)"),
    ("Northwind Journeys", "London", "GB", "EU", "help@northwind.demo", "Emma (Northwind Journeys)"),
    ("Lotus Trails", "Singapore", "SG", "APAC", "team@lotus.demo", "Mei (Lotus Trails)"),
]

# Account tiers (USP #8): Globetrek is the biggest account, Skyline the next.
AGENCY_TIERS = {"Globetrek Holidays": "platinum", "Skyline Travels": "gold"}

STAFF = [
    # key, email, name, role, regions, priority skills, capacity, shift start, shift end, available
    ("a07", "agent07@opsdesk.demo", "Aisha Khan (Agent 07)", "agent", ["ME"], ["P1", "P2", "P3", "P4"], 8, 0, 24, True),
    ("a22", "agent22@opsdesk.demo", "Priya Nair (Agent 22)", "agent", ["ME", "IN"], ["P1", "P2", "P3", "P4"], 4, 0, 24, True),
    ("a19", "agent19@opsdesk.demo", "Omar Farouk (Agent 19)", "agent", ["ME"], ["P2", "P3", "P4"], 6, 0, 24, False),
    ("a03", "agent03@opsdesk.demo", "Rohan Mehta (Agent 03)", "agent", ["IN"], ["P2", "P3", "P4"], 8, 0, 24, True),
    ("a11", "agent11@opsdesk.demo", "Clara Jensen (Agent 11)", "agent", ["EU"], ["P1", "P2", "P3"], 6, 0, 24, True),
    ("a15", "agent15@opsdesk.demo", "Wei Lim (Agent 15)", "agent", ["APAC"], ["P1", "P2", "P3", "P4"], 8, 0, 24, True),
    ("em_me", "em.dubai@opsdesk.demo", "Layla Haddad (EM, Middle East)", "em", ["ME"], [], 20, 0, 24, True),
    ("em_gl", "em.global@opsdesk.demo", "Daniel Ortiz (EM, Global)", "em", ["IN", "EU", "APAC", "AM"], [], 20, 0, 24, True),
    ("lead", "lead@opsdesk.demo", "Sara Kapoor (Ops Lead)", "lead", [], [], 0, 0, 24, True),
]

# Languages each staff member works in (routing prefers a speaker for non-English tickets).
STAFF_LANGUAGES = {
    "a07": ["en", "ar", "hi"], "a22": ["en", "ml", "ta"], "a19": ["en", "ar"], "a03": ["en", "hi", "mr"],
    "a11": ["en", "de", "fr"], "a15": ["en", "zh", "th"], "em_me": ["en", "ar", "fr"], "em_gl": ["en", "es", "pt"],
    "lead": ["en", "hi"],
}

HOTELS = {
    "ME": [("Palm Crescent Resort", "Dubai", "Asia/Dubai"), ("Corniche Pearl Hotel", "Abu Dhabi", "Asia/Dubai")],
    "IN": [("Marine Lights Hotel", "Mumbai", "Asia/Kolkata"), ("Pink City Palace Inn", "Jaipur", "Asia/Kolkata")],
    "EU": [("Thames Quay Hotel", "London", "Europe/London"), ("Rambla Garden Suites", "Barcelona", "Europe/Madrid")],
    "APAC": [("Marina Bay Lotus", "Singapore", "Asia/Singapore"), ("Old Quarter Lanterns", "Hanoi", "Asia/Ho_Chi_Minh")],
}
SUPPLIERS = ["Desert Rose Hotels", "BlueWave Beds", "Meridian Supply Co", "Atlas Room Exchange"]

# Plan B availability (mock of TBO's inventory API): the booked hotels plus nearby
# alternatives per city. name, stars, lat, lon, supplier, nightly rate, currency, rooms left.
INVENTORY: dict[str, list[tuple[str, int, float, float, str, float, str, int]]] = {
    "Dubai": [("Palm Crescent Resort", 5, 25.112, 55.139, "Desert Rose Hotels", 1450, "AED", 4),
              ("Marina Sands Hotel", 5, 25.080, 55.140, "Atlas Room Exchange", 1380, "AED", 3),
              ("Creekside Grand", 4, 25.258, 55.300, "BlueWave Beds", 690, "AED", 5),
              ("Jumeirah Palms Suites", 5, 25.130, 55.180, "Desert Rose Hotels", 1600, "AED", 2)],
    "Abu Dhabi": [("Corniche Pearl Hotel", 4, 24.476, 54.336, "BlueWave Beds", 720, "AED", 3),
                  ("Saadiyat Shore Hotel", 5, 24.546, 54.437, "Atlas Room Exchange", 1100, "AED", 2),
                  ("Al Bateen Residences", 4, 24.452, 54.338, "Desert Rose Hotels", 650, "AED", 4),
                  ("Yas Gate Hotel", 4, 24.488, 54.607, "BlueWave Beds", 580, "AED", 6)],
    "Mumbai": [("Marine Lights Hotel", 4, 18.943, 72.823, "Meridian Supply Co", 9800, "INR", 0),
               ("Sea Breeze Residency", 4, 18.940, 72.826, "Atlas Room Exchange", 9200, "INR", 4),
               ("Colaba Harbour Inn", 3, 18.910, 72.817, "BlueWave Beds", 6100, "INR", 5),
               ("Bandra Bay Suites", 5, 19.060, 72.830, "Desert Rose Hotels", 16500, "INR", 3),
               ("Gateway Grand", 5, 18.922, 72.834, "Atlas Room Exchange", 14200, "INR", 2)],
    "Jaipur": [("Pink City Palace Inn", 4, 26.924, 75.824, "Meridian Supply Co", 7600, "INR", 3),
               ("Amber View Haveli", 4, 26.940, 75.840, "BlueWave Beds", 7900, "INR", 3),
               ("Hawa Mahal Residency", 3, 26.923, 75.827, "Atlas Room Exchange", 5200, "INR", 5),
               ("Rambagh Gardens Hotel", 5, 26.898, 75.808, "Desert Rose Hotels", 15800, "INR", 2)],
    "London": [("Thames Quay Hotel", 4, 51.505, -0.090, "Meridian Supply Co", 210, "GBP", 3),
               ("Southbank Lantern Hotel", 4, 51.503, -0.111, "Atlas Room Exchange", 225, "GBP", 3),
               ("Tower Bridge Lodge", 3, 51.504, -0.075, "BlueWave Beds", 150, "GBP", 6),
               ("Covent Row Hotel", 5, 51.512, -0.122, "Desert Rose Hotels", 340, "GBP", 2)],
    "Barcelona": [("Rambla Garden Suites", 4, 41.380, 2.173, "BlueWave Beds", 190, "EUR", 3),
                  ("Gothic Quarter Hotel", 4, 41.383, 2.177, "Atlas Room Exchange", 205, "EUR", 4),
                  ("Eixample Light Hotel", 3, 41.392, 2.164, "Meridian Supply Co", 130, "EUR", 5),
                  ("Barceloneta Sea Hotel", 5, 41.378, 2.192, "Desert Rose Hotels", 320, "EUR", 2)],
    "Singapore": [("Marina Bay Lotus", 5, 1.283, 103.859, "Atlas Room Exchange", 420, "SGD", 3),
                  ("Raffles Quay Hotel", 5, 1.281, 103.852, "BlueWave Beds", 450, "SGD", 3),
                  ("Chinatown Lantern Hotel", 4, 1.282, 103.844, "Desert Rose Hotels", 260, "SGD", 5),
                  ("Bugis Garden Hotel", 4, 1.300, 103.855, "Meridian Supply Co", 240, "SGD", 4)],
    "Hanoi": [("Old Quarter Lanterns", 4, 21.034, 105.850, "BlueWave Beds", 95, "USD", 3),
              ("Hoan Kiem Lake Hotel", 4, 21.028, 105.852, "Atlas Room Exchange", 105, "USD", 4),
              ("French Quarter Residence", 5, 21.024, 105.856, "Desert Rose Hotels", 180, "USD", 2),
              ("Long Bien Inn", 3, 21.040, 105.849, "Meridian Supply Co", 60, "USD", 5)],
}

REGION_DESKS = {
    "ME": "TBO ops desk, Middle East",
    "IN": "TBO ops desk, India",
    "EU": "TBO ops desk, Europe",
    "APAC": "TBO ops desk, Asia Pacific",
}


def _slug(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def _contacts(db: Session) -> dict[str, Contact]:
    """Mock directory. All addresses use reserved .example / .demo domains."""
    out: dict[str, Contact] = {}
    # Each organisation has an escalation ladder: the first desk, a duty desk, then a manager.
    for supplier in SUPPLIERS:
        for level, desk in enumerate(("Reservations", "Escalations", "Account manager"), start=1):
            mailbox = desk.lower().replace(" ", "")
            c = Contact(kind="supplier", name=f"{supplier}, {desk}", email=f"{mailbox}@{_slug(supplier)}.example",
                        supplier_name=supplier, level=level)
            out[c.name] = c
    for hotels in HOTELS.values():
        for hotel, _city, _tz in hotels:
            for level, desk in enumerate(("Front office", "Duty manager", "General manager"), start=1):
                mailbox = desk.lower().replace(" ", "")
                c = Contact(kind="hotel", name=f"{hotel}, {desk}", email=f"{mailbox}@{_slug(hotel)}.example",
                            hotel_name=hotel, level=level)
                out[c.name] = c
    for region, name in REGION_DESKS.items():
        c = Contact(kind="internal", name=name, email=f"ops-{region.lower()}@opsdesk.demo", region=region)
        out[c.name] = c
    db.add_all(out.values())
    return out


# Booking values (money at stake). The demo bookings get fixed, realistic amounts; any other
# booking's value comes from its number, so adding it never shifts the seed's other random picks.
# Every agency is billed in rupees (see app.tickets.money).
STORY_AMOUNTS: dict[str, float] = {
    "4471882": 116400,   # Journey A: Skyline refund
    "4472610": 175200,   # Journey C: on request
    "5520417": 184000,   # Journey D: hotel can't find booking
    "5520660": 96500,    # Journey B: refused at check-in
    "6610233": 250400,   # Journey D: name change before LCD
}
AMOUNT_RANGE = {"ME": (36000, 288000), "IN": (25000, 300000), "EU": (35000, 470000), "APAC": (27000, 340000), "AM": (26000, 350000)}


def _booking_value(tboh: str, region: str) -> tuple[float, str]:
    if tboh in STORY_AMOUNTS:
        return STORY_AMOUNTS[tboh], REGION_CURRENCY.get(region, "INR")
    lo, hi = AMOUNT_RANGE.get(region, (300, 4000))
    return round(random.Random(int(tboh)).uniform(lo, hi), -2), REGION_CURRENCY.get(region, "INR")


def _booking(db: Session, tboh: str, agency: Agency, rng: random.Random, check_in: datetime, lcd: datetime | None) -> Booking:
    hotel, city, tz = rng.choice(HOTELS[agency.region])
    amount, currency = _booking_value(tboh, agency.region)
    b = Booking(
        tboh=tboh, agency_id=agency.id, hotel_name=hotel, city=city, supplier_name=rng.choice(SUPPLIERS),
        check_in=check_in, lcd=lcd, hotel_tz=tz, amount=amount, currency=currency,
        nights=1 + int(tboh) % 4,  # from the number, so no random pick shifts
    )
    db.add(b)
    return b


def _ticket(
    db: Session,
    *,
    agency: Agency,
    requester: User,
    title: str,
    description: str,
    intent: str,
    priority: str,
    created_at: datetime,
    status: str,
    assignee: User | None,
    booking: Booking | None = None,
    routing_reason: str | None = None,
    routing_score: float | None = None,
    resolved_at: datetime | None = None,
) -> Ticket:
    deadline = sla.compute_due(
        created_at, priority, booking.check_in if booking else None, booking.lcd if booking else None, agency.tier,
    )
    t = Ticket(
        agency_id=agency.id,
        requester_id=requester.id,
        title=title,
        description=description,
        tboh=booking.tboh if booking else None,
        hotel_name=booking.hotel_name if booking else None,
        supplier_name=booking.supplier_name if booking else None,
        check_in=booking.check_in if booking else None,
        lcd=booking.lcd if booking else None,
        hotel_tz=booking.hotel_tz if booking else None,
        booking_amount=booking.amount if booking else None,
        booking_currency=booking.currency if booking else None,
        region=agency.region,
        priority=priority,
        intent=intent,
        intent_confidence=0.9,
        intent_source="auto",
        themes=[THEMES[intent]],
        status=status,
        assignee_id=assignee.id if assignee else None,
        routing_reason=routing_reason,
        routing_score=routing_score,
        sla_due_at=deadline.due_at,
        sla_basis=deadline.basis,
        created_at=created_at,
        updated_at=resolved_at or created_at,
        resolved_at=resolved_at,
        first_assigned_at=created_at + timedelta(seconds=20) if assignee else None,
    )
    db.add(t)
    db.flush()
    add_event(db, t, "created", f"Ticket created by {requester.name}", actor_label=requester.name, public=True, at=created_at)
    add_event(db, t, "intent", f"Intent read by the classifier as {INTENTS[intent]} (0.90)", at=created_at)
    add_event(db, t, "sla", f"SLA due {deadline.due_at:%d %b %H:%M} UTC ({deadline.basis})", at=created_at)
    if assignee is not None:
        reason = routing_reason or "seeded assignment"
        add_event(db, t, "routed", f"Routed to {assignee.name}: {reason}", actor_label="OpsDesk router", at=created_at)
    if resolved_at is not None:
        add_event(db, t, "status", f"Status open → {status}", actor_label=assignee.name if assignee else "OpsDesk", public=True, at=resolved_at)
    return t


def _comment(db: Session, t: Ticket, who: str, body: str, at: datetime, internal: bool = False, author: User | None = None) -> Comment:
    c = Comment(agency_id=t.agency_id, ticket_id=t.id, author_id=author.id if author else None, author_label=who,
                visibility="internal" if internal else "external", body=body, created_at=at)
    db.add(c)
    return c


def seed(db: Session, now: datetime | None = None, history: int = 0) -> None:
    now = now or utcnow()
    rng = random.Random(42)
    password_hash = hash_password(get_settings().demo_password)

    agencies: dict[str, Agency] = {}
    requesters: dict[str, User] = {}
    for name, city, country, region, email, person in AGENCIES:
        a = Agency(name=name, city=city, country=country, region=region, tier=AGENCY_TIERS.get(name, "silver"))
        db.add(a)
        db.flush()
        agencies[region] = a
        requesters[region] = User(email=email, name=person, role="requester", agency_id=a.id, password_hash=password_hash)
        db.add(requesters[region])

    staff: dict[str, User] = {}
    for key, email, name, role, regions, skills, cap, start, end, available in STAFF:
        staff[key] = User(
            email=email, name=name, role=role, regions=regions, priority_skills=skills, capacity=cap,
            shift_start_hour=start, shift_end_hour=end, available=available, password_hash=password_hash,
        )
        staff[key].languages = STAFF_LANGUAGES.get(key, ["en"])
        db.add(staff[key])
    # Journey B (time-based routing): Wei's APAC shift starts 3h after seeding, so he is
    # off shift during the demo and APAC tickets follow the sun to another region.
    staff["a15"].shift_start_hour = (now.hour + 3) % 24
    staff["a15"].shift_end_hour = (now.hour + 11) % 24
    db.add(RoutingConfig(id=1, **DEFAULT_WEIGHTS, updated_by_label="default"))
    db.add(PilotSettings(id=1))
    db.flush()

    sky, glo, nor, lot = agencies["ME"], agencies["IN"], agencies["EU"], agencies["APAC"]

    # ---------------- Journey A: one refund, three contacts ----------------
    b_a = _booking(db, "4471882", sky, rng, now + 18 * H, now - 6 * D)
    b_a.hotel_name, b_a.city, b_a.hotel_tz, b_a.supplier_name, b_a.status = (
        "Palm Crescent Resort", "Dubai", "Asia/Dubai", "Desert Rose Hotels", "cancelled",
    )
    a07 = staff["a07"]
    t1 = _ticket(
        db, agency=sky, requester=requesters["ME"], booking=b_a, intent="refund_delay", priority="P2",
        title="Refund request for cancelled booking",
        description="We cancelled TBOH 4471882 within the free cancellation window on the 1st. Please process the refund to our wallet.",
        created_at=now - 4 * D, status="resolved", assignee=a07, resolved_at=now - 4 * D + 3 * H,
        routing_reason="Middle East region · P2 skill · load 0/8", routing_score=0.85,
    )  # resolved too early: the agency comes back twice
    promised = _comment(db, t1, a07.name, "Cancellation confirmed with the supplier and refund initiated. It should reach your wallet within 48 hours.", now - 4 * D + 2 * H, author=a07)
    db.flush()
    # The promise ledger reads that reply: "48 hours" passed with no update, so it broke.
    for pr in promises.capture(db, t1, promised, now=now - 4 * D + 2 * H):
        if pr.due_at <= now:
            pr.status, pr.closed_at = "broken", pr.due_at
    _comment(db, t1, a07.name, "Supplier refund batch runs Thursday.", now - 4 * D + 3 * H, internal=True)
    t2 = _ticket(
        db, agency=sky, requester=requesters["ME"], booking=b_a, intent="refund_delay", priority="P3",
        title="Follow-up: refund still not received",
        description="Following up on our refund for TBOH 4471882. You said 48 hours; it has been 4 days and nothing has been credited.",
        created_at=now - 6 * H, status="open", assignee=a07,
        routing_reason="Middle East region · P2 skill · load 1/8 · owns earlier ticket", routing_score=0.96,
    )
    db.flush()
    linkage.add_link(db, t1, t2, "tboh", "auto", "Same TBOH 4471882")
    # Journey A followed the refund playbook only part way: the reminder for the date the
    # agency was given ("48 hours") was never set, so nobody chased it in time.
    playbooks.ensure_starters(db)
    refund_steps = db.scalars(
        select(PlaybookStep).join(Playbook).where(Playbook.intent == "refund_delay").order_by(PlaybookStep.position)
    ).all()
    for s in refund_steps[:3]:
        db.add(TicketPlaybookStep(ticket_id=t1.id, step_id=s.id, agency_id=sky.id, done_at=now - 4 * D + 2 * H, done_by_label=a07.name))
    # Skyline rated the early resolution: the low score is why Journey A's follow-up exists.
    db.add(Survey(
        ticket_id=t1.id, agency_id=sky.id, assignee_id=a07.id, csat=2, effort=2, solved=True, via="portal",
        comment="We were told 48 hours. It is day 4, nothing has arrived, and we have had to chase twice.",
        created_at=now - 4 * D + 3 * H, answered_at=now - 1 * D,
    ))
    add_event(db, t2, "linked", f"Auto-linked to #{t1.id}: same TBOH 4471882", at=now - 6 * H)
    # The tracker shows why the agency came back: approved, but two days past the date given.
    b_a.refund_status, b_a.refund_amount, b_a.refund_eta = "approved", b_a.amount, now - 2 * D
    b_a.refund_requested_at, b_a.refund_with_supplier_at, b_a.refund_approved_at = now - 5 * D, now - 4 * D, now - 4 * D + 2 * H

    # Self-service tracker: one refund on track and one credited, with no ticket. Typing
    # 4471777 into New ticket tells Skyline it doesn't need to raise one.
    for tboh, stage, eta in (("4471777", "with_supplier", now + 2 * D), ("4471905", "credited", now - 3 * D)):
        b_r = _booking(db, tboh, sky, random.Random(int(tboh)), now + 20 * D, now + 5 * D)  # own rng: no shift
        b_r.status, b_r.refund_status, b_r.refund_amount, b_r.refund_eta = "cancelled", stage, b_r.amount, eta
        b_r.refund_requested_at, b_r.refund_with_supplier_at = now - 3 * D - 6 * D * (stage == "credited"), now - 1 * D - 6 * D * (stage == "credited")
        if stage == "credited":
            b_r.refund_approved_at, b_r.refund_credited_at = now - 5 * D, now - 3 * D

    # Bookings with no ticket yet: for raising your own tickets and emails against.
    _booking(db, "4471950", sky, rng, now + 9 * D, now - 1 * D)

    contacts = _contacts(db)  # the mock supplier and hotel directory (Journeys C and D use it)

    # ---------------- Journey D: travel clock + escalation ----------------
    b_d1 = _booking(db, "5520417", glo, rng, now + 3 * H, now - 2 * D)
    t_d1 = _ticket(
        db, agency=glo, requester=requesters["IN"], booking=b_d1, intent="supplier_no_show", priority="P2",
        title="Hotel cannot find booking, guest arriving tonight",
        description="Guest lands in 3 hours. The hotel front desk says they have no reservation under the guest name. Voucher attached.",
        created_at=now - 3 * H, status="open", assignee=staff["a03"],
        routing_reason="India region · P2 skill · load 0/8", routing_score=0.85,
    )
    _comment(db, t_d1, staff["a03"].name, "Called the supplier; waiting for them to reconfirm with the hotel.", now - 2 * H, internal=True)
    # Rohan wrote to the supplier 90 minutes ago and has heard nothing: with the guest arriving in 3 hours, the
    # supplier ladder moves it to the supplier's escalations desk within a couple of minutes of seeding.
    db.flush()
    res_d = contacts[f"{t_d1.supplier_name}, Reservations"]
    side_threads.start_thread(
        db, t_d1,
        subject="URGENT: hotel has no record of TBOH 5520417, guest arrives tonight",
        recipients=[side_threads.Recipient(res_d.name, res_d.email, "supplier")],
        body="The hotel front desk has no reservation for TBOH 5520417 and the guest lands in about 4 hours. "
             "Please reconfirm with the hotel and send us the hotel confirmation number.",
        actor=staff["a03"], at=now - 90 * timedelta(minutes=1),
    )
    # This one came in by email: the inbox keeps the original message.
    t_d1.channel = "email"
    db.flush()
    db.add(InboundEmail(
        message_id="<seed-5520417@mail.globetrek.demo>", from_email="desk@globetrek.demo", from_name="Arjun",
        subject="URGENT: hotel cannot find booking TBOH 5520417", body=t_d1.description, received_at=now - 3 * H,
        status="ticket_created", note=f"New ticket #{t_d1.id} for Globetrek Holidays (known agency contact), TBOH 5520417",
        agency_id=glo.id, ticket_id=t_d1.id,
    ))
    # An email from a sender no agency is registered with: waits for an agent to place it.
    db.add(InboundEmail(
        message_id="<seed-unknown@mail.example>", from_email="reservations@sunpath-tours.example", from_name="Sunpath Tours",
        subject="Booking 4471882 not confirmed", body="Hi team, can you confirm our booking 4471882? Thanks, Ravi",
        received_at=now - 40 * timedelta(minutes=1), status="unmatched",
        note="Sender not recognised; choose the agency to create a ticket",
    ))

    b_d2 = _booking(db, "6610233", nor, rng, now + 5 * D, now + 90 * timedelta(minutes=1))
    _ticket(
        db, agency=nor, requester=requesters["EU"], booking=b_d2, intent="amendment_request", priority="P3",
        title="Change guest name before the last cancellation date",
        description="Lead guest name needs correcting before the LCD so the booking stays refundable.",
        created_at=now - 20 * H, status="open", assignee=staff["a11"],
        routing_reason="Europe region · P3 skill · load 0/6", routing_score=0.85,
    )  # LCD − 2h has already passed -> breached -> auto-escalated by the SLA monitor on startup

    _booking(db, "4472301", sky, rng, now + 2 * D, now + 1 * D)
    _booking(db, "7730881", lot, rng, now + 20 * H, now + 6 * H)
    _booking(db, "5520999", glo, rng, now + 4 * D, now + 2 * D)

    # ---------------- Journey B: urgent ticket waiting in triage ----------------
    # Auto-route picks Priya (India region + P1 skill) over Rohan (India, no P1 skill).
    # Mark Priya unavailable and re-route: it goes to Rohan, and the reason says why.
    b_b = _booking(db, "5520660", glo, rng, now + 5 * H, now - 1 * D)
    b_b.hotel_name, b_b.city, b_b.hotel_tz, b_b.supplier_name = (
        "Marine Lights Hotel", "Mumbai", "Asia/Kolkata", "Meridian Supply Co",
    )
    _ticket(
        db, agency=glo, requester=requesters["IN"], booking=b_b, intent="supplier_no_show", priority="P1",
        title="Guest refused check-in: hotel says it is overbooked",
        description="Family of four at the Marine Lights front desk. The hotel says it is overbooked and is refusing check-in. Need a solution now.",
        created_at=now - 10 * timedelta(minutes=1), status="new", assignee=None,
    )

    # Disruption mode: two more agencies report the same hotel tonight, so OpsDesk suggests
    # one incident for all three (Marine Lights Hotel, via Meridian Supply Co).
    for tboh, agency, region, title, description, minutes_ago in (
        ("4473555", sky, "ME", "Hotel overbooked: guests being sent to another property",
         "Marine Lights Hotel says it is overbooked tonight and wants to move our guests 40 minutes away.", 120),
        ("6610555", nor, "EU", "No record of our reservation at Marine Lights tonight",
         "Guest arriving this evening; the hotel has no record of the booking and says it is full.", 60),
    ):
        b_x = _booking(db, tboh, agency, rng, now + 6 * H, now - 1 * D)
        b_x.hotel_name, b_x.city, b_x.hotel_tz, b_x.supplier_name = (
            "Marine Lights Hotel", "Mumbai", "Asia/Kolkata", "Meridian Supply Co",
        )
        _ticket(
            db, agency=agency, requester=requesters[region], booking=b_x, intent="supplier_no_show", priority="P1",
            title=title, description=description,
            created_at=now - minutes_ago * timedelta(minutes=1), status="new", assignee=None,
        )

    # Multilingual desk: Northwind's Barcelona branch writes in Spanish. Nobody in the EU
    # region speaks it, so Clara works it through the translations (stored as if the
    # desk had translated them on arrival; live translation needs an AI provider).
    b_es = _booking(db, "6610808", nor, random.Random(6610808), now - 1 * D, now - 4 * D)  # own rng: no shift
    b_es.hotel_name, b_es.city, b_es.hotel_tz = "Rambla Garden Suites", "Barcelona", "Europe/Madrid"
    t_es = _ticket(
        db, agency=nor, requester=requesters["EU"], booking=b_es, intent="payment_issue", priority="P2",
        title="El hotel nos cobra un suplemento que no estaba en la reserva",
        description=(
            "Hola, nuestros clientes llegaron ayer al Rambla Garden Suites (TBOH 6610808) y el hotel les exige "
            "45 euros por noche de tasa de resort que no aparecía en el bono. ¿Podéis confirmar con el proveedor "
            "si está incluida?"
        ),
        created_at=now - 5 * H, status="open", assignee=staff["a11"],
        routing_reason="No Spanish speaker on shift; machine translation helps · Europe region · P2 skill · load 0/6",
        routing_score=0.85,
    )
    t_es.translation = {
        "status": "done", "language": "en", "at": (now - 5 * H).isoformat(),
        "title": "The hotel is charging us a supplement that was not in the booking",
        "description": (
            "Hello, our clients arrived yesterday at Rambla Garden Suites (TBOH 6610808) and the hotel is asking "
            "them for 45 euros per night in resort fees that did not appear on the voucher. Can you confirm with "
            "the supplier whether it is included?"
        ),
    }
    for who, body, english, lang, at in (
        (staff["a11"].name,
         "Hemos confirmado con el proveedor que la tasa de resort está incluida en vuestra tarifa. Hemos pedido al hotel que no cobre nada a vuestros clientes.",
         "We have confirmed with the supplier that the resort fee is included in your rate. We have asked the hotel not to charge your clients anything.",
         "sent", now - 3 * H),
        (requesters["EU"].name,
         "Gracias. El hotel sigue insistiendo en cobrar. ¿Nos lo podéis enviar por escrito? Los clientes se van mañana por la mañana.",
         "Thank you. The hotel still insists on charging. Can you send it to us in writing? The clients leave tomorrow morning.",
         "done", now - 40 * timedelta(minutes=1)),
    ):
        db.add(Comment(
            agency_id=t_es.agency_id, ticket_id=t_es.id, author_label=who, visibility="external", body=body, created_at=at,
            language="es", translation=english, translation_language="en", translation_status=lang,
        ))

    # ---------------- Journey C: supplier thread survives a transfer ----------------
    b_c = _booking(db, "4472610", sky, rng, now + 20 * H, now + 8 * H)
    b_c.hotel_name, b_c.city, b_c.hotel_tz, b_c.supplier_name, b_c.status = (
        "Corniche Pearl Hotel", "Abu Dhabi", "Asia/Dubai", "BlueWave Beds", "on request",
    )
    omar, lead = staff["a19"], staff["lead"]
    t_c = _ticket(
        db, agency=sky, requester=requesters["ME"], booking=b_c, intent="booking_confirmation", priority="P2",
        title="Booking still on request, guest arrives tomorrow",
        description="TBOH 4472610 has been on request since yesterday. The guest arrives tomorrow morning and we have no hotel confirmation number.",
        created_at=now - 5 * H, status="open", assignee=omar,
        routing_reason="Middle East region · P2 skill · load 0/6", routing_score=0.85,
    )
    supplier_res = contacts["BlueWave Beds, Reservations"]
    hotel_fo = contacts["Corniche Pearl Hotel, Front office"]
    thread = side_threads.start_thread(
        db, t_c,
        subject="Reconfirm TBOH 4472610 for tomorrow's arrival",
        recipients=[
            side_threads.Recipient(supplier_res.name, supplier_res.email, "supplier"),
            side_threads.Recipient(hotel_fo.name, hotel_fo.email, "hotel"),
        ],
        body="Hello, please confirm the reservation below and share the hotel confirmation number. The guest arrives tomorrow 09:00.",
        actor=omar, at=now - 4 * H - 30 * timedelta(minutes=1),
    )
    db.flush()
    side_threads.log_reply(
        db, t_c, thread, participant_id=thread.participants[0].id,
        body="The booking is in our system. We are waiting for the hotel to load it and will revert with the HCN.",
        actor=omar, at=now - 3 * H - 45 * timedelta(minutes=1),
    )
    # Omar goes off shift; the lead hands the ticket to Aisha. The thread keeps its recipients.
    t_c.assignee_id = a07.id
    t_c.routing_reason, t_c.routing_score = f"Assigned manually by {lead.name}: Omar off shift", None
    add_event(db, t_c, "assigned", f"Assigned to {a07.name} by {lead.name} (manual): Omar off shift", actor_label=lead.name, at=now - 3 * H)
    db.flush()
    side_threads.note_transfer(db, t_c, omar.id, a07.id, actor_label=lead.name, at=now - 3 * H)
    # A promise to Skyline that comes due during the demo (the ledger alerts Aisha before it lapses).
    c_c = _comment(db, t_c, a07.name, "We are chasing the supplier now and will share the hotel confirmation number within 3 hours.",
                   now - 150 * timedelta(minutes=1), author=a07)
    db.flush()
    promises.capture(db, t_c, c_c, now=now - 150 * timedelta(minutes=1))
    side_threads.send_message(
        db, t_c, thread,
        body="Following up: the guest arrives tomorrow morning. Please share the hotel confirmation number today.",
        actor=a07, at=now - 1 * H,
    )

    # More bookings with no ticket yet (the escalation queue fills when the SLA monitor
    # auto-escalates the name-change ticket above, or when you escalate one yourself).
    # Proactive cases: still on request 14h before check-in and nobody has written yet, so the
    # proactive watch opens a case for Lotus Trails on its first run after seeding.
    b_p = _booking(db, "7731204", lot, rng, now + 14 * H, now - 2 * D)
    b_p.hotel_name, b_p.city, b_p.hotel_tz, b_p.supplier_name, b_p.status = (
        "Marina Bay Lotus", "Singapore", "Asia/Singapore", "Atlas Room Exchange", "on request",
    )
    _booking(db, "6610777", nor, rng, now - 1 * D, now - 4 * D)

    # Arrival radar: ordinary confirmed arrivals in the next 24 hours (low risk), next to the
    # risky ones above (unconfirmed, at Marine Lights, with open cases). Own rng: no shift.
    for tboh, agency, hours in (("4471300", sky, 9), ("5520300", glo, 11), ("6610300", nor, 16), ("7731300", lot, 20)):
        _booking(db, tboh, agency, random.Random(int(tboh)), now + hours * H, now - 1 * D)

    # Plan B availability: the booked hotels and nearby alternatives per city.
    for city, hotels in INVENTORY.items():
        for name, stars, lat, lon, supplier, rate, cur, rooms in hotels:
            db.add(InventoryHotel(city=city, name=name, stars=stars, lat=lat, lon=lon, supplier_name=supplier,
                                  nightly_rate=rate, currency=cur, rooms_left=rooms))

    # SLA calendar: each region's public holidays (P3/P4 targets skip them).
    for region, day, name in calendar.defaults(now.year):
        db.add(Holiday(region=region, day=day, name=name))

    # SLA pause: Lotus was asked for the guest's arrival time 2h ago and hasn't answered,
    # so this P3's clock is paused (it resumes, with the 2h added, when Lotus replies).
    b_w = _booking(db, "7731900", lot, random.Random(7731900), now + 12 * D, now + 9 * D)  # own rng: no shift
    t_w = _ticket(
        db, agency=lot, requester=requesters["APAC"], booking=b_w, intent="special_request", priority="P3",
        title="Late check-in and airport pickup for a family of five",
        description="Our guests land at 23:40 and need an airport pickup and a late check-in. Can the hotel arrange both?",
        created_at=now - 5 * H, status="pending", assignee=staff["a15"],
        routing_reason="Asia-Pacific region · P3 skill · load 0/8", routing_score=0.85,
    )
    _comment(db, t_w, staff["a15"].name, "Happy to arrange both. Please confirm the flight number and how many bags so we can book the right car.", now - 2 * H)
    t_w.sla_paused_at, t_w.sla_paused, t_w.pending_on = now - 2 * H, True, "agency"
    add_event(db, t_w, "status", "Status open → pending (waiting for the agency): SLA paused", actor_label=staff["a15"].name, public=True, at=now - 2 * H)
    _booking(db, "4473009", sky, rng, now + 6 * D, now + 3 * D)

    # A wedding block for Lotus: 8 rooms at Marina Bay Lotus arriving in 26 hours, two still on request.
    # Its own random source and created last, so no other demo ticket or number moves.
    grp_rng, group = random.Random(7720), []
    for n in range(1, 9):
        b = _booking(db, f"77201{n:02d}", lot, grp_rng, now + 26 * H, now - 1 * D)
        b.hotel_name, b.city, b.hotel_tz, b.supplier_name = "Marina Bay Lotus", "Singapore", "Asia/Singapore", "Atlas Room Exchange"
        b.status, b.group_ref = ("on request" if n >= 7 else "confirmed"), "GRP-7720"
        group.append(b)
    db.flush()
    _ticket(
        db, agency=lot, requester=requesters["APAC"], booking=group[6], intent="booking_confirmation", priority="P2",
        title="Wedding group GRP-7720: 2 of 8 rooms still on request",
        description="Our wedding group GRP-7720 arrives tomorrow. Rooms 7720107 and 7720108 are still on request; "
                    "the other six are confirmed. Please get the last two confirmed before the guests travel.",
        created_at=now - 2 * H, status="open", assignee=staff["a15"],
        routing_reason="Asia-Pacific region · P2 skill · load 1/8", routing_score=0.84,
    )

    if history:
        # Optional resolved history for Insights, export and the pilot gate (COPY, a few seconds).
        agent_ids = {r: [u.id for u in staff.values() if u.role == "agent" and r in u.regions] for r in {a.region for a in agencies.values()}}
        all_agents = [u.id for u in staff.values() if u.role == "agent"]
        generate_history(
            db.connection().connection.driver_connection,
            history,
            now,
            [(a.id, a.region) for a in agencies.values()],
            {r: ids or all_agents for r, ids in agent_ids.items()},
            hotels_by_region={r: [h for h, _c, _tz in hs] for r, hs in HOTELS.items()},
            suppliers=list(SUPPLIERS),
            tier_factor={a.id: tiers.factor(a.tier) for a in agencies.values()},
        )
        for stmt in SURVEYS_SQL.strip().split(";\n"):
            db.execute(text(stmt))
        db.execute(text(PLAYBOOK_STEPS_SQL))
        db.execute(text(REPLIES_SQL))
    db.commit()
    log.info(
        "seeded %d agencies, %d staff, the demo tickets and %d history tickets", len(agencies), len(staff), history
    )


def seed_if_empty(history: int | None = None) -> bool:
    with admin_session() as db:
        if templates.ensure_starters(db):  # also on databases seeded before templates existed
            db.commit()
        if playbooks.ensure_starters(db):  # likewise for playbooks
            db.commit()
        if db.scalar(select(func.count(Agency.id))):
            return False
        seed(db, history=get_settings().seed_history_tickets if history is None else history)
        return True


def reset(attempts: int = 5) -> None:
    """Wipe all data. Background jobs (SLA monitor, promise ledger...) may hold row locks for a
    moment, and TRUNCATE across many tables can then deadlock with them: retry a few times."""
    for attempt in range(1, attempts + 1):
        try:
            with admin_session() as db:
                db.execute(text("SET LOCAL lock_timeout = '10s'"))
                db.execute(
                    text(
                        "TRUNCATE learned_reply_dismissals, reply_templates, playbooks, llm_calls, rebookings, inventory_hotels, reconfirmations, promises, handovers, holidays, surveys, webhook_receipts, webhook_deliveries, webhook_subscriptions, api_keys, tracker_lookups, incident_updates, incidents, proactive_signals, inbound_emails, automation_changes, automations, idempotency_keys, pilot_settings, routing_config, backlog_items, contacts, side_thread_messages, side_thread_participants, side_threads, comments, "
                        "timeline_events, ticket_links, tickets, bookings, users, agencies RESTART IDENTITY CASCADE"
                    )
                )
                db.commit()
            return
        except DBAPIError:
            if attempt == attempts:
                raise
            log.warning("reset hit a lock held by a background job; retrying (%d of %d)", attempt, attempts)
            time.sleep(attempt)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="Seed OpsDesk demo data")
    parser.add_argument("--reset", action="store_true", help="wipe all data first")
    parser.add_argument(
        "--history", type=int, default=None, metavar="N",
        help="also load N resolved history tickets for Insights/export (default: OPSDESK_SEED_HISTORY_TICKETS, 0)",
    )
    args = parser.parse_args()
    setup_database()
    if args.reset:
        reset()
    print("seeded" if seed_if_empty(args.history) else "already seeded (use --reset to reseed)")
