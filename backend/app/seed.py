"""Synthetic seed data, built around the brief's demo journeys.

All times are relative to "now", so the SLA clocks are live whenever you seed.

    python -m app.seed            # seed if empty
    python -m app.seed --reset    # wipe and reseed

Story data:
  Journey A  Skyline Travels, TBOH 4471882: two earlier refund contacts owned by Agent 07.
             The agency raises a third one live; it auto-links and routes back to Agent 07.
  Journey D  Globetrek ticket, check-in in 3h -> at risk; agent escalates to the EM live.
             Northwind ticket whose LCD-driven deadline already passed -> the SLA monitor
             auto-escalates it on startup. Two items already sit in the EM queue.
"""

import argparse
import logging
import random
from datetime import datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from .auth import hash_password
from .config import get_settings
from .db import admin_session, utcnow
from .models import Agency, Booking, Comment, Contact, InboundEmail, PilotSettings, RoutingConfig, Ticket, User
from .schema import setup_database
from .services import linkage, side_threads, sla
from .services.routing import DEFAULT_WEIGHTS
from .services.history import CONTEXT, generate_history
from .services.intent_data import INTENTS, THEMES, TRAINING_EXAMPLES
from .services.timeline import add_event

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

HOTELS = {
    "ME": [("Palm Crescent Resort", "Dubai", "Asia/Dubai"), ("Corniche Pearl Hotel", "Abu Dhabi", "Asia/Dubai")],
    "IN": [("Marine Lights Hotel", "Mumbai", "Asia/Kolkata"), ("Pink City Palace Inn", "Jaipur", "Asia/Kolkata")],
    "EU": [("Thames Quay Hotel", "London", "Europe/London"), ("Rambla Garden Suites", "Barcelona", "Europe/Madrid")],
    "APAC": [("Marina Bay Lotus", "Singapore", "Asia/Singapore"), ("Old Quarter Lanterns", "Hanoi", "Asia/Ho_Chi_Minh")],
}
SUPPLIERS = ["Desert Rose Hotels", "BlueWave Beds", "Meridian Supply Co", "Atlas Room Exchange"]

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
    for supplier in SUPPLIERS:
        for desk in ("Reservations", "Escalations"):
            c = Contact(kind="supplier", name=f"{supplier}, {desk}", email=f"{desk.lower()}@{_slug(supplier)}.example", supplier_name=supplier)
            out[c.name] = c
    for hotels in HOTELS.values():
        for hotel, _city, _tz in hotels:
            c = Contact(kind="hotel", name=f"{hotel}, Front office", email=f"frontoffice@{_slug(hotel)}.example", hotel_name=hotel)
            out[c.name] = c
    for region, name in REGION_DESKS.items():
        c = Contact(kind="internal", name=name, email=f"ops-{region.lower()}@opsdesk.demo", region=region)
        out[c.name] = c
    db.add_all(out.values())
    return out


def _booking(db: Session, tboh: str, agency: Agency, rng: random.Random, check_in: datetime, lcd: datetime | None) -> Booking:
    hotel, city, tz = rng.choice(HOTELS[agency.region])
    b = Booking(
        tboh=tboh, agency_id=agency.id, hotel_name=hotel, city=city, supplier_name=rng.choice(SUPPLIERS),
        check_in=check_in, lcd=lcd, hotel_tz=tz,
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
    deadline = sla.compute_due(created_at, priority, booking.check_in if booking else None, booking.lcd if booking else None)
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
    add_event(db, t, "intent", f"Intent auto-classified as {INTENTS[intent]} (0.90)", at=created_at)
    add_event(db, t, "sla", f"SLA due {deadline.due_at:%d %b %H:%M} UTC ({deadline.basis})", at=created_at)
    if assignee is not None:
        reason = routing_reason or "seeded assignment"
        add_event(db, t, "routed", f"Routed to {assignee.name}: {reason}", actor_label="OpsDesk router", at=created_at)
    if resolved_at is not None:
        add_event(db, t, "status", f"Status open → {status}", actor_label=assignee.name if assignee else "OpsDesk", public=True, at=resolved_at)
    return t


def _comment(db: Session, t: Ticket, who: str, body: str, at: datetime, internal: bool = False) -> None:
    db.add(
        Comment(agency_id=t.agency_id, ticket_id=t.id, author_label=who, visibility="internal" if internal else "external", body=body, created_at=at)
    )


def seed(db: Session, bulk: int, now: datetime | None = None, history: int = 0) -> None:
    now = now or utcnow()
    rng = random.Random(42)
    password_hash = hash_password(get_settings().demo_password)

    agencies: dict[str, Agency] = {}
    requesters: dict[str, User] = {}
    for name, city, country, region, email, person in AGENCIES:
        a = Agency(name=name, city=city, country=country, region=region)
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
        db.add(staff[key])
    # Journey B (time-based routing): Wei's APAC shift starts 3h after seeding, so he is
    # off shift during the demo and APAC tickets follow the sun to another region.
    staff["a15"].shift_start_hour = (now.hour + 3) % 24
    staff["a15"].shift_end_hour = (now.hour + 11) % 24
    db.add(RoutingConfig(id=1, **DEFAULT_WEIGHTS, updated_by_label="default"))
    db.add(PilotSettings(id=1))
    db.flush()

    sky, glo, nor, lot = agencies["ME"], agencies["IN"], agencies["EU"], agencies["APAC"]

    # ---------------- bulk history (insights + realistic queues) ----------------
    region_agents = {"ME": ["a07", "a22", "a19"], "IN": ["a03", "a22"], "EU": ["a11"], "APAC": ["a15"]}
    intent_weights = {
        "refund_delay": 22, "cancellation_request": 12, "amendment_request": 12, "booking_confirmation": 14,
        "payment_issue": 10, "special_request": 10, "inventory_sync": 14, "supplier_no_show": 6,
    }
    used_tbohs: dict[str, list[Booking]] = {r: [] for r in agencies}
    for i in range(bulk):
        region = rng.choice(list(agencies))
        agency = agencies[region]
        intent = rng.choices(list(intent_weights), weights=list(intent_weights.values()))[0]
        created = now - timedelta(hours=rng.uniform(48, 60 * 24))
        if used_tbohs[region] and rng.random() < 0.2:  # repeat contact on the same booking
            booking = rng.choice(used_tbohs[region])
        else:
            check_in = created + timedelta(days=rng.uniform(1, 30))
            booking = _booking(db, f"3{i:06d}", agency, rng, check_in, check_in - timedelta(days=rng.choice([1, 2, 3, 7])))
            used_tbohs[region].append(booking)
        example = rng.choice(TRAINING_EXAMPLES[intent])
        resolved = created + timedelta(hours=rng.uniform(1, 40))
        _ticket(
            db, agency=agency, requester=requesters[region], title=example, description=f"{example}. {rng.choice(CONTEXT)}",
            intent=intent, priority=rng.choices(["P1", "P2", "P3", "P4"], weights=[1, 3, 5, 2])[0],
            created_at=created, status=rng.choice(["resolved", "closed", "closed"]),
            assignee=staff[rng.choice(region_agents[region])], booking=booking, resolved_at=resolved,
        )
    db.flush()

    # ---------------- Journey A: one refund, three contacts ----------------
    b_a = _booking(db, "4471882", sky, rng, now + 18 * H, now - 6 * D)
    b_a.hotel_name, b_a.city, b_a.hotel_tz, b_a.supplier_name, b_a.status = (
        "Palm Crescent Resort", "Dubai", "Asia/Dubai", "Desert Rose Hotels", "cancelled",
    )
    a07, a22 = staff["a07"], staff["a22"]
    t1 = _ticket(
        db, agency=sky, requester=requesters["ME"], booking=b_a, intent="refund_delay", priority="P2",
        title="Refund request for cancelled booking",
        description="We cancelled TBOH 4471882 within the free cancellation window on the 1st. Please process the refund to our wallet.",
        created_at=now - 4 * D, status="resolved", assignee=a07, resolved_at=now - 4 * D + 3 * H,
        routing_reason="Middle East region · P2 skill · load 0/8", routing_score=0.85,
    )  # resolved too early: the agency comes back twice
    _comment(db, t1, a07.name, "Cancellation confirmed with the supplier and refund initiated. It should reach your wallet in 2 working days.", now - 4 * D + 2 * H)
    _comment(db, t1, a07.name, "Supplier refund batch runs Thursday.", now - 4 * D + 3 * H, internal=True)
    t2 = _ticket(
        db, agency=sky, requester=requesters["ME"], booking=b_a, intent="refund_delay", priority="P3",
        title="Follow-up: refund still not received",
        description="Following up on our refund for TBOH 4471882. You said 2 working days; it has been 4 days and nothing has been credited.",
        created_at=now - 6 * H, status="open", assignee=a07,
        routing_reason="Middle East region · P2 skill · load 1/8 · owns earlier ticket", routing_score=0.96,
    )
    db.flush()
    linkage.add_link(db, t1, t2, "tboh", "auto", "Same TBOH 4471882")
    add_event(db, t2, "linked", f"Auto-linked to #{t1.id}: same TBOH 4471882", at=now - 6 * H)

    # A same-intent ticket on another booking -> shows as a *suggested* link in Journey A.
    b_a2 = _booking(db, "4471950", sky, rng, now + 9 * D, now - 1 * D)
    _ticket(
        db, agency=sky, requester=requesters["ME"], booking=b_a2, intent="refund_delay", priority="P3",
        title="Refund pending for amended booking",
        description="Price difference refund after downgrading the room type has not been credited.",
        created_at=now - 8 * H, status="open", assignee=a22,
        routing_reason="Middle East region · P3 skill · load 1/4", routing_score=0.79,
    )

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

    b_d3 = _booking(db, "4472301", sky, rng, now + 2 * D, now + 1 * D)
    _ticket(
        db, agency=sky, requester=requesters["ME"], booking=b_d3, intent="payment_issue", priority="P1",
        title="Amount debited twice for the same booking",
        description="Our wallet was charged twice for TBOH 4472301. Please reverse the duplicate charge.",
        created_at=now - 3 * H, status="open", assignee=a22,
        routing_reason="Middle East region · P1 skill · load 2/4", routing_score=0.72,
    )  # P1 4h target, 75% elapsed -> at risk

    b_d4 = _booking(db, "7730881", lot, rng, now + 20 * H, now + 6 * H)
    _ticket(
        db, agency=lot, requester=requesters["APAC"], booking=b_d4, intent="special_request", priority="P3",
        title="Early check-in for VIP guest",
        description="VIP guest arriving on the morning flight; please request early check-in and an upgraded room.",
        created_at=now - 1 * H, status="new", assignee=None,
    )
    b_d5 = _booking(db, "5520999", glo, rng, now + 4 * D, now + 2 * D)
    _ticket(
        db, agency=glo, requester=requesters["IN"], booking=b_d5, intent="inventory_sync", priority="P3",
        title="Rate on portal differs from hotel rate",
        description="Portal shows a lower rate than the hotel is charging at check-in.",
        created_at=now - 30 * timedelta(minutes=1), status="new", assignee=None,
    )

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

    # ---------------- Journey C: supplier thread survives a transfer ----------------
    contacts = _contacts(db)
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
    side_threads.send_message(
        db, t_c, thread,
        body="Following up: the guest arrives tomorrow morning. Please share the hotel confirmation number today.",
        actor=a07, at=now - 1 * H,
    )

    # Already in the Escalation Manager queue
    b_e1 = _booking(db, "6610777", nor, rng, now - 1 * D, now - 4 * D)
    e1 = _ticket(
        db, agency=nor, requester=requesters["EU"], booking=b_e1, intent="supplier_no_show", priority="P1",
        title="Guests relocated without notice, agency asking for compensation",
        description="Hotel overbooked and moved our guests to another property 40 minutes away.",
        created_at=now - 10 * H, status="escalated", assignee=staff["em_gl"],
        routing_reason="Europe region · P1 skill · load 1/6", routing_score=0.83,
    )
    e1.escalated_from_id, e1.escalated_at = staff["a11"].id, now - 8 * H
    e1.escalation_reason = "Compensation decision needed; above agent authority"
    add_event(db, e1, "escalated", f"Escalated to {staff['em_gl'].name} (Escalation Manager): {e1.escalation_reason}", actor_label=staff["a11"].name, at=now - 8 * H)
    b_e2 = _booking(db, "4473009", sky, rng, now + 6 * D, now + 3 * D)
    e2 = _ticket(
        db, agency=sky, requester=requesters["ME"], booking=b_e2, intent="payment_issue", priority="P2",
        title="Duplicate charge on agency invoice",
        description="Invoice for November lists the same booking twice.",
        created_at=now - 1 * D, status="escalated", assignee=staff["em_me"],
        routing_reason="Middle East region · P2 skill · load 1/4", routing_score=0.70,
    )
    e2.escalated_from_id, e2.escalated_at = a22.id, now - 20 * H
    e2.escalation_reason = "Finance reversal needs EM approval"
    add_event(db, e2, "escalated", f"Escalated to {staff['em_me'].name} (Escalation Manager): {e2.escalation_reason}", actor_label=a22.name, at=now - 20 * H)

    db.flush()
    # Auto-link bulk repeat contacts on the same TBOH (the case graph for history).
    pairs = db.execute(
        text(
            """
            SELECT a.id, b.id, a.tboh FROM tickets a
            JOIN tickets b ON a.tboh = b.tboh AND a.agency_id = b.agency_id AND a.id < b.id
            WHERE a.tboh LIKE '3%'
            """
        )
    ).all()
    by_id = {t.id: t for t in db.scalars(select(Ticket).where(Ticket.tboh.like("3%")))}
    for a_id, b_id, tboh in pairs:
        linkage.add_link(db, by_id[a_id], by_id[b_id], "tboh", "auto", f"Same TBOH {tboh}")
    db.flush()

    # 50K resolved history for insights and export (COPY, a few seconds).
    if history:
        generate_history(
            db.connection().connection.driver_connection,
            history,
            now,
            [(a.id, a.region) for a in agencies.values()],
            {region: [staff[k].id for k in keys] for region, keys in region_agents.items()},
        )
    db.commit()
    log.info("seeded %d agencies, %d staff, %d bulk + %d history tickets", len(agencies), len(staff), bulk, history)


def seed_if_empty() -> bool:
    with admin_session() as db:
        if db.scalar(select(func.count(Agency.id))):
            return False
        s = get_settings()
        seed(db, s.seed_bulk_tickets, history=s.seed_history_tickets)
        return True


def reset() -> None:
    with admin_session() as db:
        db.execute(
            text(
                "TRUNCATE inbound_emails, automation_changes, automations, idempotency_keys, pilot_settings, routing_config, backlog_items, contacts, side_thread_messages, side_thread_participants, side_threads, comments, "
                "timeline_events, ticket_links, tickets, bookings, users, agencies RESTART IDENTITY CASCADE"
            )
        )
        db.commit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="Seed OpsDesk demo data")
    parser.add_argument("--reset", action="store_true", help="wipe all data first")
    args = parser.parse_args()
    setup_database()
    if args.reset:
        reset()
    print("seeded" if seed_if_empty() else "already seeded (use --reset to reseed)")
