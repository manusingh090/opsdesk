"""Reply templates: everyone on staff can use them; ops leads and EMs manage them."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS
from app.auth import Principal, get_db, require_roles, require_staff
from app.db.models import ReplyTemplate, Ticket
from app.db.session import utcnow
from app.tickets import learned_replies, templates

router = APIRouter(prefix="/api", tags=["templates"])
Channel = Literal["agency", "supplier"]


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=5000)
    intent: str | None = None
    channel: Channel = "agency"

    @field_validator("name", "body")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v

    @field_validator("intent")
    @classmethod
    def _known_intent(cls, v: str | None) -> str | None:
        if v is not None and v not in INTENTS:
            raise ValueError("unknown intent")
        return v


class TemplatePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    body: str | None = Field(None, min_length=1, max_length=5000)
    intent: str | None = None
    channel: Channel | None = None
    active: bool | None = None

    @field_validator("name", "body")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v

    @field_validator("intent")
    @classmethod
    def _known_intent(cls, v: str | None) -> str | None:
        if v is not None and v not in INTENTS:
            raise ValueError("unknown intent")
        return v


def _out(r: ReplyTemplate) -> dict:
    return {
        "id": r.id, "name": r.name, "body": r.body, "intent": r.intent, "channel": r.channel,
        "active": r.active, "updated_by_label": r.updated_by_label, "updated_at": r.updated_at,
    }


@router.get("/templates")
def list_templates(_: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(ReplyTemplate).order_by(ReplyTemplate.channel, ReplyTemplate.name)).all()
    return {"templates": [_out(r) for r in rows], "fields": templates.FIELDS}


@router.post("/templates", status_code=status.HTTP_201_CREATED)
def create_template(body: TemplateIn, p: Principal = Depends(require_roles("em", "lead")), db: Session = Depends(get_db)) -> dict:
    r = ReplyTemplate(**body.model_dump(), active=True, updated_by_label=p.name, updated_at=utcnow())
    db.add(r)
    db.commit()
    return _out(r)


@router.patch("/templates/{template_id}")
def update_template(
    template_id: int, body: TemplatePatch, p: Principal = Depends(require_roles("em", "lead")), db: Session = Depends(get_db)
) -> dict:
    r = db.get(ReplyTemplate, template_id)
    if r is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Template not found")
    changes = body.model_dump(exclude_unset=True)
    for key in ("name", "body", "channel", "active"):
        if changes.get(key) is None:
            changes.pop(key, None)  # these can't be cleared; intent can (None = for every issue)
    for key, value in changes.items():
        setattr(r, key, value)
    r.updated_by_label, r.updated_at = p.name, utcnow()
    db.commit()
    return _out(r)


class ApproveIn(BaseModel):
    name: str | None = Field(None, max_length=80)


@router.get("/templates/learned")
def learned(p: Principal = Depends(require_roles("em", "lead")), db: Session = Depends(get_db)) -> dict:
    """Replies agents keep typing that agencies rate well, proposed as templates."""
    return {"proposals": learned_replies.proposals(db), "window_days": learned_replies.WINDOW.days}


@router.post("/templates/learned/{fingerprint}/approve", status_code=status.HTTP_201_CREATED)
def approve_learned(fingerprint: str, body: ApproveIn, p: Principal = Depends(require_roles("em", "lead")), db: Session = Depends(get_db)) -> dict:
    try:
        t = learned_replies.approve(db, fingerprint, body.name, p.name)
    except LookupError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    db.commit()
    return {"id": t.id, "name": t.name}


@router.post("/templates/learned/{fingerprint}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_learned(fingerprint: str, p: Principal = Depends(require_roles("em", "lead")), db: Session = Depends(get_db)) -> None:
    learned_replies.dismiss(db, fingerprint[:16], p.name)
    db.commit()


@router.get("/tickets/{ticket_id}/templates")
def ticket_templates(
    ticket_id: int,
    channel: Channel = Query("agency"),
    p: Principal = Depends(require_staff),
    db: Session = Depends(get_db),
) -> dict:
    t = db.get(Ticket, ticket_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    return {"templates": templates.for_ticket(db, t, channel, p.name)}


@router.post("/tickets/{ticket_id}/templates/{template_id}/use", status_code=status.HTTP_204_NO_CONTENT)
def template_used(ticket_id: int, template_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> None:
    """The agent inserted this template into a reply box: count it towards future suggestions."""
    t = db.get(Ticket, ticket_id)
    r = db.get(ReplyTemplate, template_id)
    if t is None or r is None or not r.active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket or template not found")
    templates.record_use(db, t, r.id, p.user_id)
    db.commit()
