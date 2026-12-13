"""Satisfaction surveys (USP #11): the agency rates a resolved ticket; leads see the report."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, get_principal, require_roles
from app.db.models import Survey, Ticket
from app.db.session import SYSTEM, session_for
from app.reports import satisfaction
from app.tickets import surveys

router = APIRouter(prefix="/api", tags=["satisfaction"])


class AnswerIn(BaseModel):
    csat: int = Field(ge=1, le=5)
    effort: int = Field(ge=1, le=5)
    solved: bool = True
    comment: str | None = Field(None, max_length=2000)


@router.post("/tickets/{ticket_id}/survey")
def answer_in_portal(ticket_id: int, body: AnswerIn, p: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    if p.role != "requester":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the agency rates its ticket")
    t = db.get(Ticket, ticket_id)  # RLS: its own tickets only
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found")
    try:
        s = surveys.answer(db, t, csat=body.csat, effort=body.effort, solved=body.solved, comment=body.comment, via="portal", actor_label=p.name)
    except surveys.SurveyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    db.commit()
    return {"survey": surveys.state(t, s), "status": t.status}


def _ticket_for(db: Session, token: str) -> Ticket:
    tid = surveys.read_link(token)
    t = db.get(Ticket, tid) if tid else None
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is invalid or has expired.")
    return t


@router.get("/public/survey/{token}")
def link_view(token: str) -> dict[str, Any]:
    with session_for(SYSTEM) as db:
        t = _ticket_for(db, token)
        s = db.scalar(select(Survey).where(Survey.ticket_id == t.id))
        return {"ticket_id": t.id, "title": t.title, "tboh": t.tboh, "status": t.status, "survey": surveys.state(t, s)}


@router.post("/public/survey/{token}")
def link_answer(token: str, body: AnswerIn) -> dict[str, Any]:
    with session_for(SYSTEM) as db:
        t = _ticket_for(db, token)
        try:
            s = surveys.answer(db, t, csat=body.csat, effort=body.effort, solved=body.solved, comment=body.comment, via="link",
                               actor_label=f"{t.agency.name} (survey link)")
        except surveys.SurveyError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        db.commit()
        return {"ticket_id": t.id, "title": t.title, "tboh": t.tboh, "status": t.status, "survey": surveys.state(t, s)}


@router.get("/satisfaction")
def report(days: int = Query(30, ge=7, le=365), _: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict[str, Any]:
    return satisfaction.compute(db, days)
