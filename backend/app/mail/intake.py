"""Email intake (deck slide 3: "Email, portal and partner API in one inbox").

A mail provider posts each inbound email to /api/inbound/email (or an agent uses
the Inbox simulator). For each email:

1. Message-ID dedupe: the same email delivered twice is recorded once and never
   creates a second ticket (INSERT ... ON CONFLICT on a unique Message-ID).
2. Sender -> agency: an exact match on a known agency contact, else the agency's
   email domain. Unknown senders are kept as "unmatched" for an agent to place;
   intake never guesses an agency.
3. Threading: a reply ("[OpsDesk #1234]" in the subject, or In-Reply-To an email
   we already took in or sent, see mail/outbox.py) is added to that ticket as an agency reply, but only if the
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

Reading the email (intent, booking numbers, urgency, a summary) is done by the LLM
when it is configured and switched on, else by the built-in classifier (ai/triage.py).
That call is slow, so it never runs inside a transaction: the email is stored and
committed first ("reading"), read with no transaction open, then decided in a second
short transaction that re-checks the row under a lock, so it is never decided twice.
An email left "reading" by a crash is picked up again after READING_STALE
(workers.py). Unknown senders and replies
to a ticket are decided at once, without the LLM. Each step is written to the
email's ``trace`` so the Inbox can show how it was handled.

If email intake is paused, emails are stored as "held" and processed on resume.
"""

import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS
from app.ai.triage import URGENT_RE, Triage, classifier_only
from app.ai.triage import read as read_email
from app.db.models import ACTIVE_STATUSES, Agency, Booking, Comment, InboundEmail, OutboundEmail, Ticket, TicketLink, User
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import alerts, automations
from app.tickets import bookings, chasers, linkage, pipeline
from app.tickets.bookings import tboh_candidates
from app.tickets.factory import new_ticket
from app.tickets.timeline import add_event

TICKET_REF_RE = re.compile(r"\[OpsDesk\s*#(\d+)\]", re.IGNORECASE)
PREFIX_RE = re.compile(r"^\s*((re|fw|fwd|aw)\s*:\s*)+", re.IGNORECASE)
QUOTE_HEADER_RE = re.compile(r"^\s*On .{3,200} wrote:\s*$", re.IGNORECASE)
MAX_BODY = 5000
WAITING = ("held", "reading")  # stored, not yet decided
# Longer than the LLM timeout plus the decision: an email still "reading" after this was abandoned.
READING_STALE = timedelta(minutes=2)
log = logging.getLogger(__name__)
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


def priority_for(subject: str, body: str, tri: Triage | None = None) -> str:
    if tri is not None:
        return "P2" if tri.urgent else "P3"
    return "P2" if URGENT_RE.search(f"{subject}\n{body}") else "P3"


def _step(key: str, state: str, label: str, value: str, detail: str = "") -> dict[str, str]:
    """One box in the Inbox flow. state: ok | warn | stop | skip."""
    return {"key": key, "state": state, "label": label, "value": value, "detail": detail}


def _read_step(tri: Triage) -> dict[str, str]:
    who = "AI" if tri.source == "llm" else "Classifier"
    detail = f"{who}, {round(tri.confidence * 100)}% sure"
    if tri.source != "llm" and tri.fallback not in (None, "off", "not_read"):
        detail += f" (AI {FALLBACK_TEXT.get(tri.fallback, tri.fallback)})"
    return _step("read", "ok" if tri.auto_apply else "warn", "Read", tri.label, detail)


FALLBACK_TEXT = {
    "switched_off": "switched off", "timeout": "timed out", "invalid": "gave an unusable answer",
    "error": "failed", "budget": "over today's budget", "limit": "over today's call limit",
}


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
        if tid is None:  # a reply to an email the desk sent
            tid = db.scalar(select(OutboundEmail.ticket_id).where(OutboundEmail.message_id == row.in_reply_to))
    if tid is None:
        return None
    t = db.get(Ticket, tid)
    return t if t is not None and t.agency_id == agency.id else None  # never thread across agencies


def _bookings_for(db: Session, row: InboundEmail, agency: Agency, tri: Triage | None = None) -> list[Booking]:
    """The sender's own bookings named in the email; the first is the ticket's main booking."""
    refs = tboh_candidates(row.subject, row.body) + (tri.booking_refs if tri else [])
    return bookings.own_bookings(db, agency.id, refs)


def _booking_step(owned: list[Booking], none_found: str) -> dict[str, str]:
    if not owned:
        return _step("booking", "warn", "Booking", "None found", none_found)
    also = f"; also mentions {', '.join(b.tboh for b in owned[1:])}" if len(owned) > 1 else ""
    return _step("booking", "ok", "Booking", owned[0].tboh, f"{owned[0].hotel_name}{also}")


def _same_issue_target(db: Session, agency: Agency, tri: Triage, booking: Booking | None) -> tuple[Ticket | None, str]:
    """An open ticket on the same booking with the same intent, if the email clearly matches one."""
    if not (automations.is_enabled(db, "auto_link") and automations.is_enabled(db, "auto_classify")):
        return None, "Matching is paused"
    if booking is None:
        return None, "Needs a booking number"
    if not tri.auto_apply:
        return None, "Not sure enough of the issue"
    # Two emails on one booking arriving together (webhook and IMAP poller) must not both miss each other.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"intake:{agency.id}:{booking.tboh}"))))
    t = db.scalar(
        select(Ticket)
        .where(
            Ticket.agency_id == agency.id,
            Ticket.tboh == booking.tboh,
            Ticket.intent == tri.intent,
            Ticket.status.in_(ACTIVE_STATUSES),
        )
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(1)
        .with_for_update()
    )
    return t, "" if t else f"No open {tri.label.lower()} ticket on {booking.tboh}"


def _raise_priority(db: Session, row: InboundEmail, t: Ticket, who: str, tri: Triage) -> str:
    wanted = priority_for(row.subject, row.body, tri)
    if wanted >= t.priority:  # "P1" < "P2": only ever raise
        return ""
    old, t.priority = t.priority, wanted
    deadline = pipeline.apply_deadline(t)
    why = f" ({tri.urgency_reason})" if tri.urgency_reason else ""
    add_event(
        db, t, "priority",
        f"Urgent follow-up email{why}; priority {old} → {t.priority}, SLA now due {deadline.due_at:%d %b %H:%M} UTC ({deadline.basis})",
        actor_label=who,
    )
    return f"; priority raised {old} → {t.priority}"


def _append(db: Session, row: InboundEmail, t: Ticket, who: str, requester: User | None) -> str:
    if t.status == "closed":  # a closed case stays closed: open a follow-up linked to it
        agency = db.get_one(Agency, t.agency_id)
        tri = Triage.from_json(row.triage) or classifier_only(f"{row.subject}\n{row.body}", "not_read")
        follow = _create(db, row, agency, who, requester, tri, _bookings_for(db, row, agency, tri), title=f"Follow-up: {t.title}")
        linkage.add_link(db, t, follow, "manual", "confirmed", f"Follow-up email on closed #{t.id}")
        return f"#{t.id} is closed; opened follow-up #{follow.id}"
    message = Comment(
        agency_id=t.agency_id, ticket_id=t.id, author_id=requester.id if requester else None,
        author_label=f"{who} (email)", visibility="external", body=row.body, created_at=utcnow(),
    )
    db.add(message)
    note = f"added to #{t.id}"
    if t.status in ("pending", "resolved"):
        old, t.status = t.status, "open"
        t.resolved_at = None
        add_event(db, t, "status", f"Agency replied by email; status {old} → open", actor_label=who, public=True)
        note += f" and reopened it ({old} → open)"
    else:
        add_event(db, t, "reply", f"{who} replied by email", actor_label=who, public=True)
    if chasers.is_chaser(row.body):  # "any update?": answered at once by email with the case's real status
        db.flush()
        answer = chasers.handle(db, t, message, utcnow())
        chasers.alert_owner(db, t, who, row.body, answer)
        if answer is not None:
            note += "; answered the request for an update automatically"
    else:
        alerts.alert(
            db, user_id=t.assignee_id, ticket=t, kind="agency_reply",
            text_=f"{who} replied by email: {alerts.snippet(row.body)}", actor_label=who,
        )
    row.ticket_id = t.id
    return note


def _create(
    db: Session, row: InboundEmail, agency: Agency, who: str, requester: User | None, tri: Triage,
    owned: list[Booking], title: str | None = None,
) -> Ticket:
    subject = clean_subject(row.subject)
    t = new_ticket(
        db,
        agency=agency,
        booking=owned[0] if owned else None,
        requester_id=requester.id if requester else None,
        title=title or subject or row.body.split("\n", 1)[0][:120] or "(no subject)",
        description=row.body or "(empty email)",
        priority=priority_for(row.subject, row.body, tri),
        intent=None,
        channel="email",
        actor_label=who,
        actor_id=requester.id if requester else None,
    )
    pipeline.on_ticket_created(db, t.id, tri)
    bookings.note_others(db, t, owned[1:])
    row.ticket_id = t.id
    return t


def _needs_reading(db: Session, row: InboundEmail) -> bool:
    """Only a fresh email from a known agency is read; unknown senders and replies are decided at once."""
    agency, _, _ = _sender(db, row.from_email)
    return agency is not None and _thread_target(db, row, agency) is None


def _handle(db: Session, row: InboundEmail, tri: Triage | None) -> None:
    """Decide what to do with a stored email; updates row.status/note/ticket_id/trace."""
    trace: list[dict[str, str]] = []
    agency, requester, matched_by = _sender(db, row.from_email)
    if agency is None:
        trace.append(_step("sender", "stop", "Sender", "Not recognised", "An agent chooses the agency"))
        row.status, row.note, row.trace = "unmatched", "Sender not recognised; choose the agency to create a ticket", trace
        return
    trace.append(_step("sender", "ok", "Sender", agency.name, matched_by))
    row.agency_id = agency.id
    who = requester.name if requester else (row.from_name or row.from_email)
    target = _thread_target(db, row, agency)
    if target is not None:
        trace.append(_step("thread", "ok", "Reply", f"On ticket #{target.id}", "Reply to our email"))
        note = _append(db, row, target, who, requester)
        trace.append(_step("result", "ok", "Result", f"Added to #{row.ticket_id}" if "follow-up" not in note else f"Follow-up #{row.ticket_id}", note))
        row.status, row.note, row.trace = "appended", f"Reply from {matched_by}: " + note, trace
        return

    tri = tri or classifier_only(f"{row.subject}\n{row.body}", "not_read")
    row.triage = tri.to_json()
    trace.append(_read_step(tri))
    owned = _bookings_for(db, row, agency, tri)
    trace.append(_booking_step(owned, "No number of theirs in the email"))
    same, why = _same_issue_target(db, agency, tri, owned[0] if owned else None)
    if same is not None:
        trace.append(_step("match", "ok", "Same issue", f"Open #{same.id}", "Same booking and issue"))
        note = _append(db, row, same, who, requester) + _raise_priority(db, row, same, who, tri)
        bookings.note_others(db, same, owned[1:])
        trace.append(_step("result", "ok", "Result", f"Added to #{row.ticket_id}", note))
        row.status, row.trace = "appended", trace
        row.note = f"Same booking and issue as open #{same.id} ({matched_by}): {note}"
        return
    trace.append(_step("match", "skip", "Same issue", "No match", why))
    t = _create(db, row, agency, who, requester, tri, owned)
    trace.append(_step("result", "ok", "Result", f"New ticket #{t.id}", f"{t.priority}, {INTENTS.get(t.intent or '', 'intent to set')}"))
    row.status, row.trace = "ticket_created", trace
    row.note = f"New ticket #{t.id} for {agency.name} ({matched_by})" + (f", TBOH {t.tboh}" if t.tboh else ", no TBOH found")


def _out(row: InboundEmail, duplicate: bool = False) -> dict[str, Any]:
    return {
        "id": row.id, "message_id": row.message_id, "status": row.status, "note": row.note,
        "ticket_id": row.ticket_id, "agency_id": row.agency_id, "duplicate": duplicate,
    }


def receive(email: EmailIn) -> dict[str, Any]:
    # 1. Store it (dedupe on Message-ID) and commit, so a slow read never holds a transaction.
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
            row = db.scalars(select(InboundEmail).where(InboundEmail.message_id == email.message_id.strip())).one()
            db.commit()
            return _out(row, duplicate=True)
        row = db.get_one(InboundEmail, inserted[0])
        if not automations.is_enabled(db, "email_intake"):
            row.note = "Email intake is paused; held until it is switched back on"
            db.commit()
            return _out(row)
        row.status, row.note = "reading", "Reading the email"
        db.commit()
        email_id = row.id
    return _process(email_id)


def _process(email_id: int) -> dict[str, Any]:
    """Read a held or reading email (no transaction open), then decide it under a row lock."""
    with session_for(SYSTEM) as db:
        row = db.get(InboundEmail, email_id)
        if row is None:
            raise LookupError("Email not found")
        if row.status not in WAITING:
            return _out(row)
        reading = _needs_reading(db, row)
        subject, body = row.subject, row.body
        db.rollback()  # read-only: end the transaction before the slow call
    tri = read_email(clean_subject(subject), body) if reading else None

    with session_for(SYSTEM) as db:
        row = db.scalars(select(InboundEmail).where(InboundEmail.id == email_id).with_for_update()).one()
        if row.status not in WAITING:  # another worker (resume, recovery) decided it meanwhile
            db.commit()
            return _out(row)
        if not automations.is_enabled(db, "email_intake"):
            row.status, row.note = "held", "Email intake is paused; held until it is switched back on"
        else:
            _handle(db, row, tri)
        db.commit()
        return _out(row)


def process_held() -> int:
    """Decide every email held while intake was paused (called when it is switched back on)."""
    with session_for(SYSTEM) as db:
        if not automations.is_enabled(db, "email_intake"):
            return 0
        ids = db.scalars(select(InboundEmail.id).where(InboundEmail.status == "held").order_by(InboundEmail.received_at, InboundEmail.id)).all()
    for email_id in ids:
        _process(email_id)
    return len(ids)


def recover_stale(now: datetime | None = None) -> int:
    """Finish emails left "reading" by a crash or an error mid-way (older than READING_STALE)."""
    cutoff = (now or utcnow()) - READING_STALE
    with session_for(SYSTEM) as db:
        ids = db.scalars(
            select(InboundEmail.id).where(InboundEmail.status == "reading", InboundEmail.received_at < cutoff).order_by(InboundEmail.id)
        ).all()
    for email_id in ids:
        try:
            _process(email_id)
        except Exception:  # one bad email must not block the others
            log.exception("could not finish email %s", email_id)
    return len(ids)


def convert(email_id: int, agency_id: int, actor_label: str) -> dict[str, Any]:
    """An agent places an unmatched email with an agency; it becomes a ticket there."""
    with session_for(SYSTEM) as db:
        row = db.get(InboundEmail, email_id)
        if row is None:
            raise LookupError("Email not found")
        if row.status != "unmatched":
            raise ValueError(f"Only unmatched emails can be converted (this one is {row.status})")
        if db.get(Agency, agency_id) is None:
            raise LookupError("Agency not found")
        subject, body = row.subject, row.body
        db.rollback()
    tri = read_email(clean_subject(subject), body)  # outside any transaction

    with session_for(SYSTEM) as db:
        row = db.scalars(select(InboundEmail).where(InboundEmail.id == email_id).with_for_update()).one()
        if row.status != "unmatched":
            raise ValueError(f"Only unmatched emails can be converted (this one is {row.status})")
        agency = db.get_one(Agency, agency_id)
        row.agency_id = agency.id
        row.triage = tri.to_json()
        owned = _bookings_for(db, row, agency, tri)
        t = _create(db, row, agency, row.from_name or row.from_email, None, tri, owned)
        row.status = "converted"
        row.note = f"Placed with {agency.name} by {actor_label}; ticket #{t.id}"
        row.trace = [
            _step("sender", "warn", "Sender", agency.name, f"Placed by {actor_label}"),
            _read_step(tri),
            _booking_step(owned, f"No {agency.name} booking in the email"),
            _step("result", "ok", "Result", f"New ticket #{t.id}", f"{t.priority}, {INTENTS.get(t.intent or '', 'intent to set')}"),
        ]
        db.commit()
        return _out(row)


# --- Corrections after the fact (Inbox). Intake never waits for a person; staff fix its call later. ---


def _merged_by_issue(row: InboundEmail) -> bool:
    """True when intake joined this email to an open ticket because of same booking and issue."""
    return row.status == "appended" and any(s.get("key") == "match" and s.get("state") == "ok" for s in row.trace or [])


def split(email_id: int, actor_label: str, actor_id: int | None) -> dict[str, Any]:
    """An email was merged into an open ticket it does not belong to: give it its own ticket.

    The email's message stays on the first ticket (the agency has seen it there); both
    tickets get an internal timeline entry saying where it went. Uses the stored reading,
    so the AI is not called again.
    """
    with session_for(SYSTEM) as db:
        row = db.scalar(select(InboundEmail).where(InboundEmail.id == email_id).with_for_update())
        if row is None:
            raise LookupError("Email not found")
        if not _merged_by_issue(row) or row.ticket_id is None or row.agency_id is None:
            raise ValueError("Only an email that intake added to an open ticket as the same issue can be split off")
        old = db.get(Ticket, row.ticket_id)
        agency = db.get_one(Agency, row.agency_id)
        _, requester, _ = _sender(db, row.from_email)
        who = requester.name if requester else (row.from_name or row.from_email)
        tri = Triage.from_json(row.triage) or classifier_only(f"{row.subject}\n{row.body}", "not_read")
        t = _create(db, row, agency, who, requester, tri, _bookings_for(db, row, agency, tri))
        if old is not None:
            add_event(db, old, "note", f"{actor_label} moved the email \"{clean_subject(row.subject)[:80]}\" to its own ticket #{t.id}",
                      actor_label=actor_label, actor_id=actor_id)
        add_event(db, t, "note", f"Split off by {actor_label}: intake had added this email to #{row.ticket_id if old is None else old.id}",
                  actor_label=actor_label, actor_id=actor_id)
        row.status = "converted"
        row.note = f"Split off #{old.id if old else '?'} by {actor_label}; ticket #{t.id}"
        row.trace = [*(row.trace or []), _step("fix", "warn", "Corrected", f"New ticket #{t.id}", f"Split off by {actor_label}")]
        db.commit()
        return _out(row)


def join(email_id: int, target_id: int, actor_label: str, actor_id: int | None) -> dict[str, Any]:
    """An email opened a new ticket that belongs with an existing one: link them as one case.

    Nothing is deleted or moved; the new ticket stays, confirmed-linked to the target, so
    both show up together under Linked case.
    """
    with session_for(SYSTEM) as db:
        row = db.scalar(select(InboundEmail).where(InboundEmail.id == email_id).with_for_update())
        if row is None:
            raise LookupError("Email not found")
        if row.status not in ("ticket_created", "converted") or row.ticket_id is None:
            raise ValueError("Only an email that opened its own ticket can be joined to another")
        mine = db.get(Ticket, row.ticket_id)
        target = db.get(Ticket, target_id)
        if target is None or mine is None:
            raise LookupError("Ticket not found")
        if target.id == mine.id:
            raise ValueError("That is the email's own ticket")
        if target.agency_id != mine.agency_id:
            raise ValueError("That ticket belongs to another agency")
        existing = db.scalar(
            select(TicketLink).where(TicketLink.a_id == min(mine.id, target.id), TicketLink.b_id == max(mine.id, target.id))
        )
        reason = f"Joined from the Inbox by {actor_label}"
        if existing is None:
            linkage.add_link(db, target, mine, "manual", "confirmed", reason)
        else:
            existing.status, existing.reason = "confirmed", reason
        for a, b in ((mine, target), (target, mine)):
            add_event(db, a, "note", f"{actor_label} joined #{b.id} to this case from the Inbox", actor_label=actor_label, actor_id=actor_id)
        row.note = f"{row.note}; joined to #{target.id} by {actor_label}"[:300]
        row.trace = [*(row.trace or []), _step("fix", "warn", "Corrected", f"Joined to #{target.id}", f"By {actor_label}")]
        db.commit()
        return _out(row)
