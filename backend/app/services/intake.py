"""Email intake (deck slide 3: "Email, portal and partner API in one inbox").

A mail provider posts each inbound email to /api/inbound/email (or an agent uses
the Inbox simulator). For each email:

1. Message-ID dedupe: the same email delivered twice is recorded once and never
   creates a second ticket (INSERT ... ON CONFLICT on a unique Message-ID).
2. Sender -> agency: an exact match on a known agency contact, else the agency's
   email domain. Unknown senders are kept as "unmatched" for an agent to place;
   intake never guesses an agency.
3. Threading: a reply ("[OpsDesk #1234]" in the subject, or In-Reply-To an email
   we already took in) is added to that ticket as an agency reply, but only if the
   ticket belongs to the sender's agency.
4. Same booking, same issue: a fresh email (not a reply) that names one of the
   agency's bookings and is classified with the same intent as a ticket still open
   on that booking is added to that ticket instead of opening another one. A more
   urgent email raises the ticket's priority. Skipped while auto-linking or intent
   auto-classification is paused, or when the model is unsure of the intent.
5. Otherwise a new ticket: the TBOH is pulled from the text and must belong to the
   sender's agency; quoted text and signatures are stripped; urgent wording raises
   the priority. The usual pipeline then classifies, links, sets the travel clock
   and routes (each step respecting its kill switch).

If email intake is paused, emails are stored as "held" and processed on resume.
"""

import re
import secrets
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..db import SYSTEM, session_for, utcnow
from ..models import ACTIVE_STATUSES, Agency, Booking, Comment, InboundEmail, Ticket, User
from . import automations, linkage, pipeline
from . import intent as intent_svc
from .ticket_factory import new_ticket
from .timeline import add_event

TBOH_RE = re.compile(r"\bTBOH\s*[:#-]?\s*(\d{5,12})\b", re.IGNORECASE)
BARE_REF_RE = re.compile(r"(?<![\d.])(\d{7})(?![\d.])")
TICKET_REF_RE = re.compile(r"\[OpsDesk\s*#(\d+)\]", re.IGNORECASE)
PREFIX_RE = re.compile(r"^\s*((re|fw|fwd|aw)\s*:\s*)+", re.IGNORECASE)
URGENT_RE = re.compile(
    r"\b(urgent|asap|immediately|stranded|tonight|at (the )?(hotel|reception|front desk|lobby))\b", re.IGNORECASE
)
QUOTE_HEADER_RE = re.compile(r"^\s*On .{3,200} wrote:\s*$", re.IGNORECASE)
MAX_BODY = 5000
# Mailbox providers anyone can sign up to: a contact on one of these never vouches for the whole domain.
PUBLIC_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
    "yahoo.co.in", "yahoo.co.uk", "ymail.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me",
    "protonmail.com", "zoho.com", "gmx.com", "gmx.net", "mail.com", "yandex.com", "rediffmail.com",
})


@dataclass(frozen=True)
class EmailIn:
    message_id: str
    from_email: str
    from_name: str
    subject: str
    body: str
    in_reply_to: str | None = None


def new_message_id() -> str:
    return f"<{secrets.token_hex(12)}@mail.opsdesk.demo>"


def clean_body(text: str) -> str:
    """Drop quoted history and signatures, keep what the sender actually wrote."""
    kept: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if line.strip() in ("--", "-- ") or QUOTE_HEADER_RE.match(line):
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line.rstrip())
    return "\n".join(kept).strip()[:MAX_BODY]


def clean_subject(subject: str) -> str:
    s = TICKET_REF_RE.sub("", PREFIX_RE.sub("", subject or "")).strip()
    return re.sub(r"\s{2,}", " ", s)


def ticket_ref(subject: str) -> int | None:
    m = TICKET_REF_RE.search(subject or "")
    return int(m.group(1)) if m else None


def tboh_candidates(subject: str, body: str) -> list[str]:
    text = f"{subject}\n{body}"
    explicit = TBOH_RE.findall(text)
    bare = [r for r in BARE_REF_RE.findall(text) if r not in explicit]
    return explicit + bare  # explicit "TBOH 1234567" first, then bare 7-digit numbers


def priority_for(subject: str, body: str) -> str:
    return "P2" if URGENT_RE.search(f"{subject}\n{body}") else "P3"


def _sender(db: Session, email: str) -> tuple[Agency | None, User | None, str]:
    email = email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email, User.role == "requester"))
    if user is not None:
        return db.get(Agency, user.agency_id), user, "known agency contact"
    domain = email.rsplit("@", 1)[-1]
    if domain in PUBLIC_DOMAINS:  # only exact contacts count on public mail domains
        return None, None, "sender not recognised"
    agency_ids = {
        u.agency_id
        for u in db.scalars(
            select(User).where(User.role == "requester", func.split_part(func.lower(User.email), "@", 2) == domain)
        )
    }
    if len(agency_ids) == 1:
        return db.get(Agency, agency_ids.pop()), None, f"agency domain @{domain}"
    return None, None, "sender not recognised"


def _thread_target(db: Session, row: InboundEmail, agency: Agency) -> Ticket | None:
    tid = ticket_ref(row.subject)
    if tid is None and row.in_reply_to:
        earlier = db.scalar(select(InboundEmail).where(InboundEmail.message_id == row.in_reply_to))
        tid = earlier.ticket_id if earlier else None
    if tid is None:
        return None
    t = db.get(Ticket, tid)
    return t if t is not None and t.agency_id == agency.id else None  # never thread across agencies


def _booking_for(db: Session, row: InboundEmail, agency: Agency) -> Booking | None:
    for ref in tboh_candidates(row.subject, row.body):
        b = db.get(Booking, ref)
        if b is not None and b.agency_id == agency.id:  # only the sender's own bookings
            return b
    return None


def _same_issue_target(db: Session, row: InboundEmail, agency: Agency) -> Ticket | None:
    """An open ticket on the same booking with the same intent, if the email clearly matches one."""
    if not (automations.is_enabled(db, "auto_link") and automations.is_enabled(db, "auto_classify")):
        return None
    booking = _booking_for(db, row, agency)
    if booking is None:
        return None
    top = intent_svc.suggest(f"{clean_subject(row.subject)}\n{row.body}")[0]
    if top.confidence < intent_svc.AUTO_APPLY_THRESHOLD:
        return None
    # Two emails on one booking arriving together (webhook and IMAP poller) must not both miss each other.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"intake:{agency.id}:{booking.tboh}"))))
    return db.scalar(
        select(Ticket)
        .where(
            Ticket.agency_id == agency.id,
            Ticket.tboh == booking.tboh,
            Ticket.intent == top.intent,
            Ticket.status.in_(ACTIVE_STATUSES),
        )
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(1)
        .with_for_update()
    )


def _raise_priority(db: Session, row: InboundEmail, t: Ticket, who: str) -> str:
    wanted = priority_for(row.subject, row.body)
    if wanted >= t.priority:  # "P1" < "P2": only ever raise
        return ""
    old, t.priority = t.priority, wanted
    deadline = pipeline.apply_deadline(t)
    add_event(
        db, t, "priority",
        f"Urgent follow-up email; priority {old} → {t.priority}, SLA now due {deadline.due_at:%d %b %H:%M} UTC ({deadline.basis})",
        actor_label=who,
    )
    return f"; priority raised {old} → {t.priority}"


def _append(db: Session, row: InboundEmail, t: Ticket, who: str, requester: User | None) -> str:
    if t.status == "closed":  # a closed case stays closed: open a follow-up linked to it
        follow = _create(db, row, db.get(Agency, t.agency_id), who, requester, title=f"Follow-up: {t.title}")
        linkage.add_link(db, t, follow, "manual", "confirmed", f"Follow-up email on closed #{t.id}")
        return f"#{t.id} is closed; opened follow-up #{follow.id}"
    db.add(
        Comment(
            agency_id=t.agency_id, ticket_id=t.id, author_id=requester.id if requester else None,
            author_label=f"{who} (email)", visibility="external", body=row.body, created_at=utcnow(),
        )
    )
    note = f"added to #{t.id}"
    if t.status in ("pending", "resolved"):
        old, t.status = t.status, "open"
        t.resolved_at = None
        add_event(db, t, "status", f"Agency replied by email; status {old} → open", actor_label=who, public=True)
        note += f" and reopened it ({old} → open)"
    else:
        add_event(db, t, "reply", f"{who} replied by email", actor_label=who, public=True)
    row.ticket_id = t.id
    return note


def _create(db: Session, row: InboundEmail, agency: Agency, who: str, requester: User | None, title: str | None = None) -> Ticket:
    booking = _booking_for(db, row, agency)
    subject = clean_subject(row.subject)
    t = new_ticket(
        db,
        agency=agency,
        booking=booking,
        requester_id=requester.id if requester else None,
        title=title or subject or row.body.split("\n", 1)[0][:120] or "(no subject)",
        description=row.body or "(empty email)",
        priority=priority_for(row.subject, row.body),
        intent=None,
        channel="email",
        actor_label=who,
        actor_id=requester.id if requester else None,
    )
    pipeline.on_ticket_created(db, t.id)
    row.ticket_id = t.id
    return t


def _handle(db: Session, row: InboundEmail) -> None:
    """Decide what to do with a stored email; updates row.status/note/ticket_id."""
    agency, requester, matched_by = _sender(db, row.from_email)
    if agency is None:
        row.status, row.note = "unmatched", "Sender not recognised; choose the agency to create a ticket"
        return
    row.agency_id = agency.id
    who = requester.name if requester else (row.from_name or row.from_email)
    target = _thread_target(db, row, agency)
    if target is not None:
        row.status, row.note = "appended", f"Reply from {matched_by}: " + _append(db, row, target, who, requester)
        return
    same = _same_issue_target(db, row, agency)
    if same is not None:
        note = _append(db, row, same, who, requester) + _raise_priority(db, row, same, who)
        row.status = "appended"
        row.note = f"Same booking and issue as open #{same.id} ({matched_by}): {note}"
        return
    t = _create(db, row, agency, who, requester)
    row.status = "ticket_created"
    row.note = f"New ticket #{t.id} for {agency.name} ({matched_by})" + (f", TBOH {t.tboh}" if t.tboh else ", no TBOH found")


def _out(row: InboundEmail, duplicate: bool = False) -> dict[str, Any]:
    return {
        "id": row.id, "message_id": row.message_id, "status": row.status, "note": row.note,
        "ticket_id": row.ticket_id, "agency_id": row.agency_id, "duplicate": duplicate,
    }


def receive(email: EmailIn) -> dict[str, Any]:
    with session_for(SYSTEM) as db:
        inserted = db.execute(
            insert(InboundEmail)
            .values(
                message_id=email.message_id.strip(),
                in_reply_to=(email.in_reply_to or "").strip() or None,
                from_email=email.from_email.strip().lower(),
                from_name=email.from_name.strip(),
                subject=email.subject.strip()[:300],
                body=clean_body(email.body),
                received_at=utcnow(),
                status="held",
            )
            .on_conflict_do_nothing(index_elements=["message_id"])
            .returning(InboundEmail.id)
        ).first()
        if inserted is None:  # same Message-ID delivered again: report the original, do nothing
            row = db.scalar(select(InboundEmail).where(InboundEmail.message_id == email.message_id.strip()))
            db.commit()
            return _out(row, duplicate=True)
        row = db.get(InboundEmail, inserted[0])
        if not automations.is_enabled(db, "email_intake"):
            row.note = "Email intake is paused; held until it is switched back on"
        else:
            _handle(db, row)
        db.commit()
        return _out(row)


def process_held() -> int:
    with session_for(SYSTEM) as db:
        rows = db.scalars(select(InboundEmail).where(InboundEmail.status == "held").order_by(InboundEmail.received_at, InboundEmail.id)).all()
        for row in rows:
            _handle(db, row)
        db.commit()
        return len(rows)


def convert(email_id: int, agency_id: int, actor_label: str) -> dict[str, Any]:
    """An agent places an unmatched email with an agency; it becomes a ticket there."""
    with session_for(SYSTEM) as db:
        row = db.get(InboundEmail, email_id)
        if row is None:
            raise LookupError("Email not found")
        if row.status != "unmatched":
            raise ValueError(f"Only unmatched emails can be converted (this one is {row.status})")
        agency = db.get(Agency, agency_id)
        if agency is None:
            raise LookupError("Agency not found")
        row.agency_id = agency.id
        t = _create(db, row, agency, row.from_name or row.from_email, None)
        row.status = "converted"
        row.note = f"Placed with {agency.name} by {actor_label}; ticket #{t.id}"
        db.commit()
        return _out(row)
