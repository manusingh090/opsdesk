"""Shift handover (USP #13)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.ai import handover as svc
from app.ai import llm
from app.auth import Principal, get_db, require_staff
from app.db.models import WORKABLE_STATUSES, Comment, Handover, Ticket, User
from app.db.session import utcnow
from app.platform import alerts, automations
from app.tickets import routing
from app.tickets.side_threads import note_transfer
from app.tickets.timeline import add_event

router = APIRouter(prefix="/api/handover", tags=["handover"])


class SummaryIn(BaseModel):
    user_id: int | None = None


class HandoverIn(BaseModel):
    user_id: int | None = None  # whose tickets; default: me (a lead or EM may hand over for someone)
    to_user_id: int | None = None
    reassign: bool = False
    unavailable: bool = False
    summary: str | None = Field(None, max_length=3000)
    note: str | None = Field(None, max_length=2000)


def _subject(db: Session, p: Principal, user_id: int | None) -> User:
    uid = user_id or p.user_id
    if uid != p.user_id and p.role not in ("lead", "em"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a lead or EM can hand over someone else's tickets")
    u = db.get(User, uid)
    if u is None or u.role == "requester":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staff member not found")
    return u


def _ai_on(db: Session) -> bool:
    return llm.available() and automations.is_enabled(db, svc.AUTOMATION_KEY)


@router.get("")
def get_brief(user_id: int | None = Query(None), p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = utcnow()
    u = _subject(db, p, user_id)
    items = svc.facts(db, u, now)
    on_shift = [a for a in routing.agent_snapshots(db) if a.on_shift(now) and a.id != u.id]
    staff = [{"id": x.id, "name": x.name, "role": x.role} for x in db.scalars(select(User).where(User.role.in_(("agent", "em", "lead"))).order_by(User.name))]
    return {
        "user": {"id": u.id, "name": u.name, "available": u.available},
        **svc.brief(items),
        "candidates": [{"id": a.id, "name": a.name, "load": a.load, "capacity": a.capacity} for a in on_shift],
        "staff": staff if p.role in ("lead", "em") else [],
        "ai_available": _ai_on(db),
    }


@router.post("/summary")
def summarise(body: SummaryIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = utcnow()
    u = _subject(db, p, body.user_id)
    items = svc.facts(db, u, now)
    on = _ai_on(db)
    db.rollback()  # no transaction open during the provider call
    if not on:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The AI summary is off: it needs an AI provider and the AI handover summary switch on.")
    text, outcome = svc.ai_summary(items, now)
    if text is None:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"No AI summary this time ({outcome}); the brief below is complete without it.")
    return {"summary": text}


@router.post("", status_code=status.HTTP_201_CREATED)
def hand_over(body: HandoverIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = utcnow()
    u = _subject(db, p, body.user_id)
    to = None
    if body.to_user_id is not None:
        to = db.get(User, body.to_user_id)
        if to is None or to.role not in ("agent", "em", "lead") or to.id == u.id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Hand over to another staff member")
    if body.reassign and to is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose who takes the tickets")
    items = svc.facts(db, u, now)
    h = Handover(
        from_user_id=u.id, to_user_id=to.id if to else None, by_label=p.name, created_at=now,
        brief=jsonable_encoder(svc.brief(items)), summary=(body.summary or "").strip() or None,
        note=(body.note or "").strip() or None, tickets=len(items), reassigned=bool(body.reassign and to),
    )
    db.add(h)
    moved = 0
    first: Ticket | None = None
    for item in items:
        t = db.get_one(Ticket, item.id)
        first = first or t
        line = f"Handover from {u.name}" + (f" to {to.name}" if to else "") + f": {item.next_step}"
        if item.flags:
            line += f" ({', '.join(item.flags)})"
        if h.note:
            line += f"\n\n{h.note}"
        db.add(Comment(agency_id=t.agency_id, ticket_id=t.id, author_id=p.user_id, author_label=p.name,
                       visibility="internal", body=line, created_at=now, mentions=[]))
        add_event(db, t, "handover", f"Shift handover from {u.name}" + (f" to {to.name}" if to else ""), actor_label=p.name, actor_id=p.user_id)
        if body.reassign and to and t.status in WORKABLE_STATUSES:
            previous = t.assignee_id
            t.assignee_id, t.routing_score = to.id, None
            t.routing_reason = f"Handed over by {u.name}"
            add_event(db, t, "assigned", f"Reassigned to {to.name} at {u.name}'s shift handover", actor_label=p.name, actor_id=p.user_id)
            note_transfer(db, t, previous, to.id, actor_label=p.name)
            moved += 1
    if body.unavailable:
        u.available = False
    if to and first is not None:
        alerts.alert(
            db, user_id=to.id, ticket=first, kind="handover",
            text_=f"{u.name} handed over {len(items)} ticket(s) to you" + (f", {moved} now yours" if moved else "") + ". Open Handover to read the brief.",
            actor_id=p.user_id, actor_label=p.name, dedupe_key=f"handover:{now.isoformat()}",
        )
    db.commit()
    return {"id": h.id, "tickets": len(items), "reassigned": moved, "unavailable": u.available is False}


@router.get("/history")
def history(p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    q = select(Handover).order_by(Handover.created_at.desc()).limit(20)
    if p.role not in ("lead", "em"):
        q = q.where(or_(Handover.from_user_id == p.user_id, Handover.to_user_id == p.user_id))
    names = {u.id: u.name for u in db.scalars(select(User).where(User.role != "requester"))}
    return [
        {"id": h.id, "from": names.get(h.from_user_id), "to": names.get(h.to_user_id) if h.to_user_id else None,
         "by": h.by_label, "at": h.created_at, "tickets": h.tickets, "reassigned": h.reassigned,
         "for_me": h.to_user_id == p.user_id, "headline": h.brief.get("headline"), "summary": h.summary, "note": h.note,
         "items": h.brief.get("items", [])}
        for h in db.scalars(q)
    ]
