"""Outbound email: staff replies on email tickets are emailed to the agency.

1. Queue. When staff post an external reply on a ticket the agency has emailed about,
   ``queue_reply`` adds an ``outbound_emails`` row in the same transaction as the reply.
   So a reply that commits always has its email, and a rolled-back one never sends.
   It goes to the address that last emailed in on that ticket. The subject carries
   "[OpsDesk #id]" and In-Reply-To points at their last email, so their answer threads
   back onto the ticket (see intake._thread_target).
2. Send. ``send_due`` (run by workers.py every few seconds) claims due rows in a short
   transaction, sends them over SMTP with no transaction open, then records the result
   in a second short transaction. A failure is retried with growing waits; after
   MAX_ATTEMPTS the email is marked failed. Sends and failures go on the ticket's
   internal timeline.

Send modes (OPSDESK_MAIL_SEND_MODE): off (nothing is sent, the row says so), redirect
(every email goes to OPSDESK_MAIL_REDIRECT_TO, never the real recipient) and live.

Delivery is at least once: if the process dies after the SMTP server accepted an email
but before the result is saved, the row is claimed again after SENDING_STALE and sent
a second time. Rare, and preferred to losing a reply.
"""

import logging
import re
import secrets
import smtplib
import ssl
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import Comment, InboundEmail, OutboundEmail, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.tickets.timeline import add_event

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
RETRY_WAITS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1))
# A row still "sending" after this was abandoned by a crash. Longer than a whole batch can take
# (BATCH sends, each bounded by SMTP_TIMEOUT), so a slow batch is never sent twice.
SENDING_STALE = timedelta(minutes=15)
BATCH = 20
SMTP_TIMEOUT = 20

# Statuses of inbound emails that ended up on a ticket (the agency emailed about it).
_ON_TICKET = ("ticket_created", "appended", "converted")

Send = Callable[[EmailMessage, str], None]  # (message, actual recipient)
Connect = Callable[[Settings], AbstractContextManager[Send]]


def _one_line(text: str, limit: int) -> str:
    return " ".join((text or "").split())[:limit]


def _message_id(settings: Settings) -> str:
    domain = settings.mail_from.rpartition("@")[2] or "opsdesk.local"
    return f"<{secrets.token_hex(12)}@{domain}>"


def subject_for(t: Ticket) -> str:
    return f"Re: [OpsDesk #{t.id}] {_one_line(t.title, 200)}"


def body_for(t: Ticket, reply: str) -> str:
    return (
        f"{reply.strip()}\n\n"
        "-- \n"
        f"TBO Ops Desk, ticket #{t.id}\n"
        "Reply to this email to add to the ticket. Keep [OpsDesk #"
        f"{t.id}] in the subject.\n"
    )


def recipient_for(db: Session, t: Ticket) -> InboundEmail | None:
    """The agency's last email on this ticket, or None when the agency never emailed about it."""
    return db.scalar(
        select(InboundEmail)
        .where(
            InboundEmail.ticket_id == t.id,
            InboundEmail.agency_id == t.agency_id,
            InboundEmail.status.in_(_ON_TICKET),
        )
        .order_by(InboundEmail.received_at.desc(), InboundEmail.id.desc())
        .limit(1)
    )


def queue_reply(db: Session, t: Ticket, comment: Comment, settings: Settings | None = None) -> OutboundEmail | None:
    """Queue an email for an external staff reply. None when the ticket has no email to answer."""
    s = settings or get_settings()
    if comment.visibility != "external":
        return None
    last = recipient_for(db, t)
    if last is None:
        return None
    own = {a.lower() for a in (s.mail_from, s.imap_user, *s.support_addresses) if a}
    if last.from_email.lower() in own:
        return None  # never email ourselves
    off = s.mail_send_mode == "off"
    row = OutboundEmail(
        agency_id=t.agency_id,
        ticket_id=t.id,
        comment_id=comment.id,
        to_email=last.from_email,
        to_name=_one_line(last.from_name, 200),
        subject=subject_for(t),
        body=body_for(t, comment.body),
        message_id=_message_id(s),
        in_reply_to=last.message_id,
        status="off" if off else "queued",
        last_error="email sending is off" if off else "",
        created_at=utcnow(),
        next_attempt_at=utcnow(),
    )
    db.add(row)
    return row


def compose(row: OutboundEmail, settings: Settings) -> tuple[EmailMessage, str]:
    """The email to send and who actually receives it (the redirect address in redirect mode)."""
    to = settings.mail_redirect_to.strip() if settings.mail_send_mode == "redirect" else row.to_email
    body = row.body
    if to != row.to_email:
        body = f"[Test redirect: this email was addressed to {row.to_email}]\n\n{body}"
    msg = EmailMessage()
    msg["From"] = formataddr((_one_line(settings.smtp_from_name, 100), settings.mail_from))
    msg["To"] = formataddr((row.to_name, to)) if to == row.to_email else to
    msg["Subject"] = _one_line(row.subject, 300)
    msg["Message-ID"] = row.message_id
    if row.in_reply_to:
        msg["In-Reply-To"] = row.in_reply_to
        msg["References"] = row.in_reply_to
    if to != row.to_email:
        msg["X-OpsDesk-Original-To"] = row.to_email
    msg.set_content(body)
    return msg, to


@contextmanager
def smtp_connect(settings: Settings) -> Iterator[Send]:
    """One authenticated SMTP connection for a batch. TLS always: SSL, or STARTTLS."""
    context = ssl.create_default_context()
    client: smtplib.SMTP
    if settings.smtp_ssl:
        client = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT, context=context)
    else:
        client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT)
        client.starttls(context=context)
    try:
        client.login(settings.smtp_user, settings.smtp_password)

        def send(msg: EmailMessage, to: str) -> None:
            client.send_message(msg, from_addr=settings.mail_from, to_addrs=[to])

        yield send
    finally:
        try:
            client.quit()
        except smtplib.SMTPException:
            pass


def _error_text(exc: Exception) -> str:
    text = re.sub(r"\s+", " ", f"{type(exc).__name__}: {exc}")
    return text[:300]


def _claim(s: Settings, now: datetime) -> list[int]:
    """Claim due rows (status sending) in one short transaction. Returns their ids."""
    with session_for(SYSTEM) as db:
        db.execute(
            update(OutboundEmail)
            .where(OutboundEmail.status == "sending", OutboundEmail.claimed_at < now - SENDING_STALE)
            .values(status="queued")
        )
        # ORM updates below (not bulk UPDATEs), so the flush hook sends live updates to open tickets.
        if s.mail_send_mode == "off":  # switched off while emails waited: say so, never send later
            for r in db.scalars(select(OutboundEmail).where(OutboundEmail.status == "queued").with_for_update(skip_locked=True)):
                r.status, r.last_error = "off", "email sending is off"
            db.commit()
            return []
        problem = s.mail_send_problem
        if problem:  # keep them queued, but show why nothing goes out
            for r in db.scalars(
                select(OutboundEmail)
                .where(OutboundEmail.status == "queued", OutboundEmail.last_error != problem)
                .with_for_update(skip_locked=True)
            ):
                r.last_error = problem
            db.commit()
            return []
        rows = db.scalars(
            select(OutboundEmail)
            .where(OutboundEmail.status == "queued", OutboundEmail.next_attempt_at <= now)
            .order_by(OutboundEmail.id)
            .limit(BATCH)
            .with_for_update(skip_locked=True)
        ).all()
        for r in rows:
            r.status, r.claimed_at, r.attempts = "sending", now, r.attempts + 1
        db.commit()
        return [r.id for r in rows]


def _record(row_id: int, now: datetime, sent_to: str | None, error: str | None) -> None:
    with session_for(SYSTEM) as db:
        row = db.get(OutboundEmail, row_id, with_for_update=True)
        if row is None or row.status != "sending":
            return
        t = db.get(Ticket, row.ticket_id)
        if error is None:
            row.status, row.sent_at, row.sent_to, row.last_error = "sent", now, sent_to, ""
            if t is not None:
                where = row.to_email if sent_to == row.to_email else f"{sent_to} (test redirect for {row.to_email})"
                add_event(db, t, "email", f"Reply emailed to {where}", data={"outbound_id": row.id})
        elif row.attempts >= MAX_ATTEMPTS:
            row.status, row.last_error = "failed", error
            if t is not None:
                add_event(
                    db, t, "email", f"Email to {row.to_email} failed after {row.attempts} tries: {error}",
                    data={"outbound_id": row.id},
                )
        else:
            row.status, row.last_error = "queued", error
            row.next_attempt_at = now + RETRY_WAITS[min(row.attempts, len(RETRY_WAITS)) - 1]
        db.commit()


def send_due(settings: Settings | None = None, connect: Connect | None = None, now: datetime | None = None) -> int:
    """Send every due email. Returns how many were sent."""
    s = settings or get_settings()
    now = now or utcnow()
    ids = _claim(s, now)
    if not ids:
        return 0
    with session_for(SYSTEM) as db:
        rows = db.scalars(select(OutboundEmail).where(OutboundEmail.id.in_(ids)).order_by(OutboundEmail.id)).all()
        db.commit()  # read only; no transaction stays open during SMTP (rows stay loaded)
    sent = 0
    try:
        with (connect or smtp_connect)(s) as send:
            for row in rows:
                try:
                    msg, to = compose(row, s)
                    send(msg, to)
                except (smtplib.SMTPException, OSError, ValueError) as exc:
                    log.warning("email %s to %s failed: %s", row.id, row.to_email, exc)
                    _record(row.id, now, None, _error_text(exc))
                else:
                    _record(row.id, now, to, None)
                    sent += 1
    except (smtplib.SMTPException, OSError) as exc:  # could not connect or log in: every claimed row failed this try
        log.warning("SMTP connection failed: %s", exc)
        for row in rows:
            _record(row.id, now, None, _error_text(exc))  # rows already recorded are no longer "sending"
    return sent
