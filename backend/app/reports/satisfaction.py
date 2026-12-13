"""Satisfaction report (USP #11): CSAT, effort and "not solved", by agent and theme."""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS
from app.db.models import Survey, Ticket, User
from app.db.session import utcnow


def csat_share(happy: int, answered: int) -> float | None:
    """CSAT the usual way: the share of 4s and 5s."""
    return round(happy / answered, 3) if answered else None


def _cols():  # noqa: ANN202
    return (
        func.count(Survey.id),
        func.sum(cast(Survey.csat >= 4, Integer)),
        func.avg(Survey.csat),
        func.avg(Survey.effort),
        func.sum(cast(Survey.solved.is_(False), Integer)),
    )


def _row(answered: int, happy: int | None, avg_csat: float | None, avg_effort: float | None, unsolved: int | None) -> dict[str, Any]:
    return {
        "answered": answered,
        "csat": csat_share(happy or 0, answered),
        "avg_csat": round(float(avg_csat), 2) if avg_csat is not None else None,
        "avg_effort": round(float(avg_effort), 2) if avg_effort is not None else None,
        "not_solved": round((unsolved or 0) / answered, 3) if answered else None,
    }


def compute(db: Session, days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    since = now - timedelta(days=days)
    answered = Survey.answered_at >= since
    resolved = db.scalar(select(func.count(Ticket.id)).where(Ticket.resolved_at >= since)) or 0
    total = _row(*db.execute(select(*_cols()).where(answered)).one())
    total["response_rate"] = round(total["answered"] / resolved, 3) if resolved else None
    total["resolved"] = resolved

    agents = [
        {"id": uid, "name": name, **_row(*rest)}
        for uid, name, *rest in db.execute(
            select(User.id, User.name, *_cols()).join(User, User.id == Survey.assignee_id).where(answered)
            .group_by(User.id, User.name).order_by(func.avg(Survey.csat).desc())
        ).all()
    ]
    themes = [
        {"intent": intent, "label": INTENTS.get(intent or "", "No theme"), **_row(*rest)}
        for intent, *rest in db.execute(
            select(Ticket.intent, *_cols()).join(Ticket, Ticket.id == Survey.ticket_id).where(answered)
            .group_by(Ticket.intent).order_by(func.avg(Survey.effort))
        ).all()
    ]
    weeks = [
        {"week": wk, **_row(*rest)}
        for wk, *rest in db.execute(
            select(func.date_trunc("week", Survey.answered_at).label("wk"), *_cols()).where(answered)
            .group_by("wk").order_by("wk")
        ).all()
    ]
    low = db.execute(
        select(Survey, Ticket.title, Ticket.status, User.name)
        .join(Ticket, Ticket.id == Survey.ticket_id).outerjoin(User, User.id == Survey.assignee_id)
        .where(answered, (Survey.csat <= 2) | Survey.solved.is_(False))
        .order_by(Survey.answered_at.desc()).limit(15)
    ).all()
    return {
        "days": days,
        "total": total,
        "agents": agents,
        "themes": themes,
        "weeks": weeks,
        "low": [
            {"ticket_id": s.ticket_id, "title": title, "status": st, "agent": agent, "csat": s.csat, "effort": s.effort,
             "solved": s.solved, "comment": s.comment, "at": s.answered_at,
             "flag": "not solved" if s.solved is False else f"{s.csat}/5"}
            for s, title, st, agent in low
        ],
    }
