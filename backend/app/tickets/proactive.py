"""Proactive cases (USP #1): OpsDesk opens the case before the agency has to write.

The brief says TBO expects "proactive solutions"; today's tool only reacts. A watcher
reads the bookings (the mock TBO Booking API) every minute and opens a case when:

- unconfirmed_near_checkin: a booking is still "on request" and the guest checks in
  within 24 hours;
- supplier_cancelled: the supplier cancelled a booking whose check-in is still ahead;
- refund_overdue: a refund is a day or more past the date the agency was given.

A case is opened only if the booking has no open ticket already (someone is on it),
and at most once per booking and rule (a unique row in ``proactive_signals``, claimed
with INSERT ... ON CONFLICT, so two API workers never open two cases). It goes through
the normal pipeline (travel clock, linking, routing) and posts a message the agency
sees in the case, so they learn about the problem from TBO first. The "Proactive
cases" kill switch pauses the watcher.

Email to the agency: today's outbox only replies to tickets the agency emailed about,
so the agency sees the message in the portal. Emailing it is a follow-up.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import ACTIVE_STATUSES, Agency, Booking, Comment, ProactiveSignal, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import automations
from app.tickets import pipeline
from app.tickets.factory import new_ticket
from app.tickets.timeline import add_event

log = logging.getLogger(__name__)

AUTOMATION_KEY = "proactive_cases"
UNCONFIRMED_STATUSES = ("on request", "on_request", "pending")
CHECKIN_WINDOW = timedelta(hours=24)
REFUND_GRACE = timedelta(hours=24)
REFUND_IN_PROGRESS = ("requested", "with_supplier", "approved")
DESK = "TBO Ops Desk"


@dataclass(frozen=True)
class Finding:
    rule: str
    tboh: str
    intent: str
    title: str
    reason: str  # one line, shown on the timeline
    message: str  # what the agency reads in the case


def _hours(td: timedelta) -> str:
    h = max(td.total_seconds() / 3600, 0)
    return f"{h:.0f}h" if h >= 1 else f"{h * 60:.0f} minutes"


def findings_for(b: Booking, now: datetime) -> list[Finding]:
    """Pure rule check for one booking (no database)."""
    out: list[Finding] = []
    status = (b.status or "").strip().lower()
    to_checkin = b.check_in - now if b.check_in else None
    if status in UNCONFIRMED_STATUSES and to_checkin is not None and timedelta(0) < to_checkin <= CHECKIN_WINDOW:
        out.append(
            Finding(
                rule="unconfirmed_near_checkin",
                tboh=b.tboh,
                intent="booking_confirmation",
                title=f"Booking {b.tboh} still unconfirmed {_hours(to_checkin)} before check-in",
                reason=f"booking {b.tboh} at {b.hotel_name} is still on request and the guest checks in in {_hours(to_checkin)}",
                message=(
                    f"Hello, this is {DESK}. We noticed that booking {b.tboh} at {b.hotel_name} is still waiting for "
                    f"the hotel's confirmation, and your guest checks in in {_hours(to_checkin)}. We are chasing "
                    f"{b.supplier_name} for the confirmation number now and will update you here. "
                    "You don't need to do anything yet."
                ),
            )
        )
    if status == "supplier_cancelled" and to_checkin is not None and to_checkin > timedelta(0):
        out.append(
            Finding(
                rule="supplier_cancelled",
                tboh=b.tboh,
                intent="supplier_no_show",
                title=f"Supplier cancelled booking {b.tboh}: rebooking needed",
                reason=f"{b.supplier_name} cancelled booking {b.tboh} at {b.hotel_name}; check-in is in {_hours(to_checkin)}",
                message=(
                    f"Hello, this is {DESK}. {b.supplier_name} has cancelled booking {b.tboh} at {b.hotel_name}. "
                    f"Your guest checks in in {_hours(to_checkin)}. We are already looking for an equivalent "
                    "room and will send you options here. You don't need to call us."
                ),
            )
        )
    if b.refund_status in REFUND_IN_PROGRESS and b.refund_eta is not None and now - b.refund_eta >= REFUND_GRACE:
        late = now - b.refund_eta
        out.append(
            Finding(
                rule="refund_overdue",
                tboh=b.tboh,
                intent="refund_delay",
                title=f"Refund for booking {b.tboh} is overdue",
                reason=f"the refund for booking {b.tboh} was expected {late.days or 1} day(s) ago and has not been credited",
                message=(
                    f"Hello, this is {DESK}. The refund for booking {b.tboh} at {b.hotel_name} was due in your wallet "
                    f"by {b.refund_eta:%a %d %b} and has not arrived yet. We are chasing {b.supplier_name} now and "
                    "will update you here. You don't need to raise a ticket."
                ),
            )
        )
    return out


def _open_case(db: Session, b: Booking, f: Finding) -> Ticket:
    agency = db.get_one(Agency, b.agency_id)
    t = new_ticket(
        db,
        agency=agency,
        booking=b,
        requester_id=None,
        title=f.title,
        description=f.message,
        priority="P3",  # the travel clock raises it to P1 when check-in is within 24h
        intent=f.intent,
        channel="proactive",
        actor_label=f"{DESK} (proactive)",
        actor_id=None,
    )
    add_event(
        db, t, "proactive",
        f"OpsDesk opened this case before the agency got in touch: {f.reason}",
        actor_label="Proactive watch", data={"rule": f.rule, "tboh": b.tboh}, public=True,
    )
    db.add(Comment(
        agency_id=t.agency_id, ticket_id=t.id, author_id=None, author_label=DESK,
        visibility="external", body=f.message, created_at=utcnow(),
    ))
    db.flush()
    pipeline.on_ticket_created(db, t.id)
    return t


def sweep(now: datetime | None = None, only_tboh: str | None = None) -> list[dict[str, Any]]:
    """Check bookings and open the proactive cases that are due. Returns what was opened."""
    now = now or utcnow()
    opened: list[dict[str, Any]] = []
    with session_for(SYSTEM) as db:
        if not automations.is_enabled(db, AUTOMATION_KEY):
            return []
        q = select(Booking).where(or_(Booking.check_in > now, Booking.refund_status.in_(REFUND_IN_PROGRESS)))
        if only_tboh:
            q = q.where(Booking.tboh == only_tboh)
        bookings = db.scalars(q.order_by(Booking.check_in)).all()
        busy = {
            (a, tb)
            for a, tb in db.execute(
                select(Ticket.agency_id, Ticket.tboh).where(Ticket.status.in_(ACTIVE_STATUSES), Ticket.tboh.is_not(None))
            ).all()
        }
        for b in bookings:
            if (b.agency_id, b.tboh) in busy:
                continue  # someone is already working this booking
            for f in findings_for(b, now):
                claimed = db.execute(
                    insert(ProactiveSignal)
                    .values(tboh=b.tboh, rule=f.rule, agency_id=b.agency_id, detected_at=now)
                    .on_conflict_do_nothing(constraint="proactive_signals_tboh_rule_uq")
                    .returning(ProactiveSignal.id)
                ).first()
                if claimed is None:
                    continue  # this booking already had a case for this rule
                t = _open_case(db, b, f)
                db.get_one(ProactiveSignal, claimed[0]).ticket_id = t.id
                busy.add((b.agency_id, b.tboh))
                opened.append({"ticket_id": t.id, "tboh": b.tboh, "rule": f.rule, "title": f.title})
                break  # one case per booking per sweep
        db.commit()
    for o in opened:
        log.info("proactive case #%s opened for booking %s (%s)", o["ticket_id"], o["tboh"], o["rule"])
    return opened
