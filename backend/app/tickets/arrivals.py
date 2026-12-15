"""Arrival radar (prevention at scale): every guest arriving soon, ranked by risk, with the
hotel asked to reconfirm before anyone is refused at the desk.

Risk for an arrival in the next 24 hours adds up from signals OpsDesk already has:

    not confirmed yet ................................ 40
    cancelled by the supplier ........................ 60
    open disruption at the hotel or supplier ......... 30
    hotel on the scorecard watch list ................ 25
    supplier on the scorecard watch list ............. 20
    other open problems at this hotel (48h) .......... 15
    a case already open on the booking ............... 10
    check-in within 6 hours .......................... 10

High is 50 or more, medium 25 or more. A booking the hotel has reconfirmed scores 0.

Reconfirmation: the hotel (from the contact directory; its supplier if there is none) gets
a signed no-login link, valid until the day after check-in, to answer "Confirmed" with the
confirmation number, or "There is a problem". A confirmation marks the booking confirmed
and tells the agency on any open case. A problem, or no answer 4 hours before check-in,
opens a proactive case (or alerts the owner of the open one); a hotel always gets at least an
hour to answer. With the "Automatic
reconfirmation" switch on, the radar asks the hotel for every high-risk arrival itself.
"""

import base64
import hashlib
import hmac
import time as _time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import ACTIVE_STATUSES, Agency, Booking, Contact, Incident, ProactiveSignal, Reconfirmation, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import alerts, automations
from app.tickets.timeline import add_event

AUTOMATION_KEY = "auto_reconfirm"
WINDOW = timedelta(hours=24)
NO_ANSWER_BEFORE = timedelta(hours=4)
ANSWER_GRACE = timedelta(hours=1)  # a hotel always gets at least this long to answer
SOON = timedelta(hours=6)
HIGH, MEDIUM = 50, 25
UNCONFIRMED = ("on request", "on_request", "pending")
SKIP_STATUSES = ("cancelled", "rebooked")
PROBLEM_INTENTS = ("supplier_no_show", "booking_confirmation", "inventory_sync")
WEIGHTS = {"unconfirmed": 40, "supplier_cancelled": 60, "disruption": 30, "hotel_watch": 25, "supplier_watch": 20,
           "hotel_problems": 15, "case_open": 10, "soon": 10}

WATCH_CACHE_SECONDS = 90
_watch_cache: dict[str, Any] = {"at": -1e9, "hotels": set(), "suppliers": set()}


@dataclass
class Risk:
    score: int = 0
    reasons: list[str] = field(default_factory=list)

    def add(self, key: str, why: str) -> None:
        self.score += WEIGHTS[key]
        self.reasons.append(why)

    @property
    def level(self) -> str:
        return "high" if self.score >= HIGH else "medium" if self.score >= MEDIUM else "low"


def assess(b: Booking, now: datetime, *, watch_hotels: set[str], watch_suppliers: set[str], disrupted: set[str],
           hotel_problems: int, case_id: int | None, reconfirmed: bool) -> Risk:
    """Pure: the risk of one arrival from the signals around it."""
    r = Risk()
    if reconfirmed:
        r.reasons.append("Reconfirmed by the hotel")
        return r
    status = (b.status or "").lower()
    if status == "supplier_cancelled":
        r.add("supplier_cancelled", "Cancelled by the supplier")
    elif status in UNCONFIRMED:
        r.add("unconfirmed", "Not confirmed yet")
    if b.hotel_name in disrupted or b.supplier_name in disrupted:
        r.add("disruption", "Open disruption at this hotel or supplier")
    if b.hotel_name in watch_hotels:
        r.add("hotel_watch", "Hotel on the scorecard watch list")
    if b.supplier_name in watch_suppliers:
        r.add("supplier_watch", f"{b.supplier_name} on the watch list")
    if hotel_problems:
        r.add("hotel_problems", f"{hotel_problems} other open problem{'s' if hotel_problems != 1 else ''} at this hotel")
    if case_id:
        r.add("case_open", f"Case #{case_id} open")
    if b.check_in - now <= SOON:
        r.add("soon", "Arrives within 6 hours")
    return r


def _watch_lists(db: Session, now: datetime) -> tuple[set[str], set[str]]:
    """Scorecard watch lists, cached for 90 seconds (the scorecard reads 30 days of tickets)."""
    if _time.monotonic() - _watch_cache["at"] > WATCH_CACHE_SECONDS:
        from app.reports import suppliers

        rep = suppliers.compute(db, 30, now)
        _watch_cache.update(
            at=_time.monotonic(),
            hotels={h["name"] for h in rep["hotels"] if h["watch"]},
            suppliers={s["name"] for s in rep["suppliers"] if s["watch"]},
        )
    return _watch_cache["hotels"], _watch_cache["suppliers"]


def radar(db: Session, now: datetime | None = None, hours: int = 24) -> list[dict[str, Any]]:
    now = now or utcnow()
    bookings = db.scalars(
        select(Booking).where(Booking.check_in > now, Booking.check_in <= now + timedelta(hours=hours),
                              ~Booking.status.in_(SKIP_STATUSES)).order_by(Booking.check_in)
    ).all()
    if not bookings:
        return []
    watch_hotels, watch_suppliers = _watch_lists(db, now)
    disrupted = {i.key for i in db.scalars(select(Incident).where(Incident.status == "open"))}
    open_tickets = db.execute(
        select(Ticket.id, Ticket.tboh, Ticket.hotel_name, Ticket.intent, Ticket.created_at)
        .where(Ticket.status.in_(ACTIVE_STATUSES))
    ).all()
    case_by_tboh: dict[str, int] = {}
    problems: dict[str, set[str]] = {}
    for tid, tboh, hotel, intent, created in open_tickets:
        if tboh:
            case_by_tboh.setdefault(tboh, tid)
        if hotel and intent in PROBLEM_INTENTS and created >= now - timedelta(hours=48):
            problems.setdefault(hotel, set()).add(tboh or f"#{tid}")
    agencies = {a.id: a for a in db.scalars(select(Agency))}
    recs = {r.tboh: r for r in db.scalars(select(Reconfirmation).order_by(Reconfirmation.requested_at))}
    out: list[dict[str, Any]] = []
    for b in bookings:
        rec = recs.get(b.tboh)
        others = len(problems.get(b.hotel_name, set()) - {b.tboh})
        risk = assess(b, now, watch_hotels=watch_hotels, watch_suppliers=watch_suppliers, disrupted=disrupted,
                      hotel_problems=others, case_id=case_by_tboh.get(b.tboh), reconfirmed=bool(rec and rec.status == "confirmed"))
        a = agencies.get(b.agency_id)
        out.append({
            "tboh": b.tboh, "agency": a.name if a else None, "agency_tier": a.tier if a else None,
            "hotel_name": b.hotel_name, "city": b.city, "supplier_name": b.supplier_name, "check_in": b.check_in,
            "hotel_tz": b.hotel_tz, "status": b.status, "risk": risk.score, "level": risk.level, "reasons": risk.reasons,
            "case_id": case_by_tboh.get(b.tboh), "reconfirmation": rec_out(rec) if rec else None,
        })
    order = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda x: (order[x["level"]], -x["risk"], x["check_in"]))
    return out


# ---------------- reconfirmation links ----------------


def _sig(payload: str) -> str:
    mac = hmac.new(get_settings().jwt_secret.encode(), f"reconfirm:{payload}".encode(), hashlib.sha256).digest()[:18]
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def make_link(rec: Reconfirmation, check_in: datetime) -> str:
    payload = f"{rec.id}.{int((check_in + timedelta(days=1)).timestamp())}"
    return f"{payload}.{_sig(payload)}"


def read_link(token: str, now: datetime | None = None) -> int | None:
    parts = token.split(".")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    if not hmac.compare_digest(parts[2], _sig(f"{parts[0]}.{parts[1]}")):
        return None
    if int(parts[1]) < (now or utcnow()).timestamp():
        return None
    return int(parts[0])


def rec_out(rec: Reconfirmation) -> dict[str, Any]:
    return {"id": rec.id, "status": rec.status, "recipient": rec.recipient_name, "requested_at": rec.requested_at,
            "requested_by": rec.requested_by_label, "answered_at": rec.answered_at,
            "confirmation_number": rec.confirmation_number, "note": rec.note}


def _recipient(db: Session, b: Booking) -> tuple[str, str]:
    c = db.scalar(select(Contact).where(Contact.kind == "hotel", Contact.hotel_name == b.hotel_name).order_by(Contact.level, Contact.id))
    if c is None:
        c = db.scalar(select(Contact).where(Contact.kind == "supplier", Contact.supplier_name == b.supplier_name).order_by(Contact.level, Contact.id))
    if c is None:
        return f"{b.hotel_name}, Front office", "frontoffice@hotel.example"
    return c.name, c.email


def request(db: Session, b: Booking, actor_label: str, now: datetime | None = None) -> tuple[Reconfirmation, bool]:
    """Ask the hotel to reconfirm (once per booking while a request is open). Returns (request, created)."""
    now = now or utcnow()
    existing = db.scalar(select(Reconfirmation).where(Reconfirmation.tboh == b.tboh, Reconfirmation.status.in_(("requested", "confirmed"))))
    if existing is not None:
        return existing, False
    name, email = _recipient(db, b)
    rec = Reconfirmation(tboh=b.tboh, agency_id=b.agency_id, recipient_name=name, recipient_email=email, status="requested",
                         requested_at=now, requested_by_label=actor_label)
    db.add(rec)
    db.flush()
    t = _open_case(db, b.tboh)
    if t is not None:
        add_event(db, t, "reconfirm", f"Asked {name} to reconfirm the booking before arrival", actor_label=actor_label)
    return rec, True


def answer_deadline(check_in: datetime, requested_at: datetime) -> datetime:
    """When silence counts as "no answer": 4h before check-in, but never sooner than an hour
    after asking, and never later than check-in itself. Pure."""
    return min(check_in, max(check_in - NO_ANSWER_BEFORE, requested_at + ANSWER_GRACE))


def _open_case(db: Session, tboh: str) -> Ticket | None:
    return db.scalar(select(Ticket).where(Ticket.tboh == tboh, Ticket.status.in_(ACTIVE_STATUSES)).order_by(Ticket.created_at.desc()))


def _raise(db: Session, b: Booking, rule: str, title: str, reason: str, message: str) -> Ticket | None:
    """Open a proactive case for the booking (once per rule), or alert the owner of the open one."""
    from app.tickets import proactive  # proactive imports the pipeline; keep this module light

    t = _open_case(db, b.tboh)
    if t is not None:
        add_event(db, t, "reconfirm", reason, actor_label="Arrival radar")
        alerts.alert(db, user_id=t.assignee_id, ticket=t, kind="arrival_risk", text_=reason, actor_label="Arrival radar",
                     dedupe_key=f"arrival:{rule}:{b.tboh}")
        return t
    claimed = db.execute(
        insert(ProactiveSignal).values(tboh=b.tboh, rule=rule, agency_id=b.agency_id, detected_at=utcnow())
        .on_conflict_do_nothing(constraint="proactive_signals_tboh_rule_uq").returning(ProactiveSignal.id)
    ).first()
    if claimed is None:
        return None
    t = proactive._open_case(db, b, proactive.Finding(rule=rule, tboh=b.tboh, intent="booking_confirmation", title=title,
                                                     reason=reason, message=message))
    db.get_one(ProactiveSignal, claimed[0]).ticket_id = t.id
    return t


def answer(db: Session, rec: Reconfirmation, *, confirmed: bool, confirmation_number: str | None, note: str | None) -> None:
    now = utcnow()
    b = db.get(Booking, rec.tboh)
    if rec.status not in ("requested", "no_answer"):
        raise ValueError("This request has already been answered")
    rec.answered_at = now
    if confirmed:
        number = (confirmation_number or "").strip()
        if not number:
            raise ValueError("Give the hotel confirmation number")
        rec.status, rec.confirmation_number, rec.note = "confirmed", number, (note or "").strip() or None
        if b is not None:
            if (b.status or "").lower() in UNCONFIRMED:
                b.status = "confirmed"
            t = _open_case(db, b.tboh)
            if t is not None:
                add_event(db, t, "reconfirm", f"{rec.recipient_name} reconfirmed booking {b.tboh} for arrival (confirmation number {number})",
                          actor_label=rec.recipient_name, public=True)
        return
    text = (note or "").strip()
    if not text:
        raise ValueError("Tell us what the problem is")
    rec.status, rec.note = "problem", text
    if b is not None:
        _raise(db, b, "reconfirm_problem", f"Hotel reports a problem with booking {b.tboh} before arrival",
               f"{rec.recipient_name} reported a problem before arrival: {text[:200]}",
               f"Hello, this is TBO Ops Desk. Before your guest's arrival we asked {b.hotel_name} to reconfirm booking "
               f"{b.tboh}, and they reported a problem. We are on it and will update you here with a solution.")


def sweep(now: datetime | None = None) -> dict[str, int]:
    """Worker: ask hotels about high-risk arrivals (if switched on); chase silence 4h before check-in."""
    now = now or utcnow()
    counts = {"asked": 0, "no_answer": 0}
    with session_for(SYSTEM) as db:
        if automations.is_enabled(db, AUTOMATION_KEY):
            for a in radar(db, now):
                if a["level"] == "high" and a["reconfirmation"] is None and a["status"] != "supplier_cancelled":
                    b = db.get_one(Booking, a["tboh"])
                    _rec, created = request(db, b, "Arrival radar", now)
                    counts["asked"] += created
        db.commit()
        # One reconfirmation per transaction: opening a case routes it (which locks every agent row),
        # so it must not share a transaction with alerts already sent to other owners.
        ids = list(db.scalars(select(Reconfirmation.id).where(Reconfirmation.status == "requested").order_by(Reconfirmation.id)))
        for rid in ids:
            rec = db.scalar(select(Reconfirmation).where(Reconfirmation.id == rid, Reconfirmation.status == "requested")
                            .with_for_update(skip_locked=True))
            if rec is None:
                continue
            booking = db.get(Booking, rec.tboh)
            if booking is None or now < answer_deadline(booking.check_in, rec.requested_at):
                continue
            rec.status = "no_answer"
            counts["no_answer"] += 1
            _raise(db, booking, "reconfirm_no_answer", f"Hotel has not reconfirmed booking {booking.tboh}; guest arrives soon",
                   f"{rec.recipient_name} has not reconfirmed booking {booking.tboh}; check-in is in under 4 hours",
                   f"Hello, this is TBO Ops Desk. Your guest arrives at {booking.hotel_name} soon and the hotel has not yet "
                   f"reconfirmed booking {booking.tboh}. We are calling them now and will update you here.")
            db.commit()
        db.commit()
    return counts
