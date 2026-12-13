"""Promise ledger: commitments made to agencies in replies."""

from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_staff
from app.db.models import Promise, Ticket, User
from app.db.session import utcnow
from app.tickets import promises as svc
from app.tickets.timeline import add_event

router = APIRouter(prefix="/api/promises", tags=["promises"])


class ActionIn(BaseModel):
    action: Literal["kept", "withdraw"]


@router.get("")
def ledger(scope: Literal["mine", "all"] = "mine", p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    now = utcnow()
    q = select(Promise, Ticket.title).join(Ticket, Ticket.id == Promise.ticket_id)
    if scope == "mine":
        q = q.where(Promise.owner_id == p.user_id)
    open_rows = db.execute(q.where(Promise.status == "open").order_by(Promise.due_at)).all()
    recent = db.execute(q.where(Promise.status != "open", Promise.closed_at >= now - timedelta(days=7)).order_by(Promise.closed_at.desc()).limit(30)).all()
    since = now - timedelta(days=30)
    by_agent = [
        {"name": name, "kept": kept or 0, "broken": broken or 0,
         "kept_rate": round((kept or 0) / ((kept or 0) + (broken or 0)), 3) if (kept or 0) + (broken or 0) else None}
        for name, kept, broken in db.execute(
            select(User.name, func.count().filter(Promise.status == "kept"), func.count().filter(Promise.status == "broken"))
            .join(User, User.id == Promise.owner_id).where(Promise.closed_at >= since).group_by(User.name).order_by(User.name)
        ).all()
    ]
    return {
        "open": [{**svc.out(pr, now), "title": title} for pr, title in open_rows],
        "recent": [{**svc.out(pr, now), "title": title} for pr, title in recent],
        "by_agent": by_agent,
    }


@router.post("/{promise_id}")
def act(promise_id: int, body: ActionIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    pr = db.get(Promise, promise_id)
    if pr is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Promise not found")
    if pr.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, f"This promise is already {pr.status}")
    now = utcnow()
    pr.status, pr.closed_at = ("kept" if body.action == "kept" else "withdrawn"), now
    t = db.get(Ticket, pr.ticket_id)
    add_event(db, t, "promise", f"Promise “{pr.phrase}” marked {pr.status} by {p.name}", actor_label=p.name, actor_id=p.user_id)
    db.commit()
    return svc.out(pr, now)
