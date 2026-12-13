"""Supplier portal (USP #10): magic links for side-conversation recipients."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_staff
from app.db.models import SideThread, SideThreadParticipant, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.tickets import supplier_portal as portal
from app.tickets.timeline import add_event

router = APIRouter(prefix="/api", tags=["supplier portal"])


class AnswerIn(BaseModel):
    action: Literal["reply", "confirmed", "cannot_honour", "more_time"]
    body: str = Field("", max_length=5000)
    confirmation_number: str | None = Field(None, max_length=60)
    until: str | None = Field(None, max_length=60)


def _participant(db: Session, ticket_id: int, thread_id: int, participant_id: int) -> tuple[Ticket, SideThread, SideThreadParticipant]:
    t = db.get(Ticket, ticket_id)
    th = db.get(SideThread, thread_id)
    p = db.get(SideThreadParticipant, participant_id)
    if t is None or th is None or th.ticket_id != t.id or p is None or p.thread_id != th.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recipient not found on this conversation")
    if p.kind not in portal.PORTAL_KINDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Reply links are for suppliers and hotels")
    return t, th, p


@router.post("/tickets/{ticket_id}/threads/{thread_id}/participants/{participant_id}/link")
def make_link(
    ticket_id: int, thread_id: int, participant_id: int, me: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> dict[str, Any]:
    t, th, p = _participant(db, ticket_id, thread_id, participant_id)
    token, expires = portal.make_link(p)
    p.portal_link_at = utcnow()
    add_event(db, t, "side_link", f"Reply link for {p.name} on “{th.subject}” (valid 7 days)", actor_label=me.name, actor_id=me.user_id)
    db.commit()
    return {"path": f"/s/{token}", "expires_at": expires}


@router.post("/tickets/{ticket_id}/threads/{thread_id}/participants/{participant_id}/link/revoke")
def revoke_links(
    ticket_id: int, thread_id: int, participant_id: int, me: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> dict[str, Any]:
    t, th, p = _participant(db, ticket_id, thread_id, participant_id)
    p.portal_version += 1
    p.portal_link_at = None
    add_event(db, t, "side_link", f"Reply links for {p.name} on “{th.subject}” withdrawn", actor_label=me.name, actor_id=me.user_id)
    db.commit()
    return {"withdrawn": True}


@router.get("/public/supplier/{token}")
def supplier_view(token: str) -> dict[str, Any]:
    """No sign-in: the signed link is the permission, for this one conversation only."""
    with session_for(SYSTEM) as db:
        try:
            p, th, t = portal.resolve(db, token)
        except portal.PortalError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        p.portal_seen_at = utcnow()
        out = portal.view(p, th, t)
        db.commit()
        return out


@router.post("/public/supplier/{token}")
def supplier_answer(token: str, body: AnswerIn) -> dict[str, Any]:
    with session_for(SYSTEM) as db:
        try:
            p, th, t = portal.resolve(db, token)
            portal.answer(db, p, th, t, action=body.action, body=body.body, confirmation_number=body.confirmation_number, until=body.until)
        except portal.PortalError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
        db.commit()
        db.expire(th, ["messages"])
        return portal.view(p, th, t)
