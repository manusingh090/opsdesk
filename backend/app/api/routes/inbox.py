import hmac
import re
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS
from app.auth import Principal, get_db, require_staff
from app.config import get_settings
from app.db.models import Agency, InboundEmail
from app.mail import intake
from app.platform import automations

router = APIRouter(prefix="/api", tags=["email intake"])
_EMAIL = re.compile(r"^[^@\s<>]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class EmailBody(BaseModel):
    message_id: str | None = Field(None, max_length=300)
    in_reply_to: str | None = Field(None, max_length=300)
    from_email: str = Field(max_length=200)
    from_name: str = Field("", max_length=200)
    subject: str = Field("", max_length=300)
    body: str = Field(min_length=1, max_length=20000)

    @field_validator("from_email")
    @classmethod
    def valid_email(cls, v: str) -> str:
        v = v.strip()
        if not _EMAIL.match(v):
            raise ValueError("Not a valid email address")
        return v

    def to_email(self) -> intake.EmailIn:
        return intake.EmailIn(
            message_id=(self.message_id or "").strip() or intake.new_message_id(),
            from_email=self.from_email,
            from_name=self.from_name,
            subject=self.subject,
            body=self.body,
            in_reply_to=self.in_reply_to,
        )


class ConvertIn(BaseModel):
    agency_id: int


class JoinIn(BaseModel):
    ticket_id: int


def _reading(triage: dict[str, Any] | None, trace: list[dict[str, str]]) -> dict[str, Any] | None:
    """The parts of the stored reading the Inbox shows; None when the email was not read.

    ``booking`` is intake's own booking step (what it matched), not just the numbers the
    reader pulled out: the keyword reader extracts none, yet intake still finds the booking.
    """
    if not triage:
        return None
    intent = triage.get("intent")
    step = next((s for s in trace if s.get("key") == "booking"), None)
    return {
        "source": triage.get("source"), "intent": intent, "intent_label": INTENTS.get(intent) if intent else None,
        "confidence": triage.get("confidence"), "urgent": bool(triage.get("urgent")),
        "booking_refs": triage.get("booking_refs") or [],
        "booking": step.get("value") if step and step.get("state") == "ok" else None,
    }


@router.post("/inbound/email")
def inbound_webhook(body: EmailBody, x_inbound_secret: str | None = Header(None, max_length=200)) -> dict[str, Any]:
    """Called by the mail provider for every email to the support mailbox (shared-secret auth)."""
    secret = get_settings().inbound_secret
    if not secret:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Email webhook is not configured")
    if not x_inbound_secret or not hmac.compare_digest(x_inbound_secret, secret):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad webhook secret")
    return intake.receive(body.to_email())


@router.post("/inbox/simulate")
def simulate(body: EmailBody, _: Principal = Depends(require_staff)) -> dict[str, Any]:
    if not get_settings().demo_mode:  # a test tool: real mail arrives by IMAP or the provider webhook
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The test email sender is only available in demo mode")
    """Demo: send an email into the support mailbox without a mail provider."""
    return intake.receive(body.to_email())


@router.get("/inbox")
def inbox(
    limit: int = Query(50, ge=1, le=200), _: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> dict[str, Any]:
    rows = db.scalars(select(InboundEmail).order_by(InboundEmail.received_at.desc(), InboundEmail.id.desc()).limit(limit)).all()
    agencies = {a.id: a.name for a in db.scalars(select(Agency))}
    counts = dict(db.execute(select(InboundEmail.status, func.count()).group_by(InboundEmail.status)).all())
    return {
        "intake_enabled": automations.is_enabled(db, "email_intake"),
        "counts": counts,
        "emails": [
            {
                "id": r.id, "message_id": r.message_id, "in_reply_to": r.in_reply_to, "from_email": r.from_email,
                "from_name": r.from_name, "subject": r.subject, "body": r.body, "received_at": r.received_at,
                "status": r.status, "note": r.note, "ticket_id": r.ticket_id,
                "agency": agencies.get(r.agency_id) if r.agency_id else None,
                "trace": r.trace or [], "summary": (r.triage or {}).get("summary"),
                "reading": _reading(r.triage, r.trace or []),
                "can_split": intake._merged_by_issue(r) and r.ticket_id is not None,
                "can_join": r.status in ("ticket_created", "converted") and r.ticket_id is not None,
            }
            for r in rows
        ],
    }


@router.post("/inbox/{email_id}/convert")
def convert(email_id: int, body: ConvertIn, p: Principal = Depends(require_staff)) -> dict[str, Any]:
    try:
        return intake.convert(email_id, body.agency_id, p.name)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/inbox/{email_id}/split")
def split(email_id: int, p: Principal = Depends(require_staff)) -> dict[str, Any]:
    """Intake merged this email into the wrong open ticket: give it its own."""
    try:
        return intake.split(email_id, p.name, p.user_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/inbox/{email_id}/join")
def join(email_id: int, body: JoinIn, p: Principal = Depends(require_staff)) -> dict[str, Any]:
    """This email's new ticket belongs with an existing one: link them as one case."""
    try:
        return intake.join(email_id, body.ticket_id, p.name, p.user_id)
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
