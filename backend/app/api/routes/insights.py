from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.intent_data import THEMES
from app.auth import Principal, get_db, require_roles
from app.db.models import BacklogItem
from app.db.session import utcnow
from app.reports import insights

router = APIRouter(prefix="/api/insights", tags=["insights"])
require_insights = require_roles("lead", "em")


class BacklogIn(BaseModel):
    theme: str = Field(max_length=60)
    title: str = Field(min_length=3, max_length=200)
    note: str = Field("", max_length=2000)


@router.get("")
def get_insights(
    days: int = Query(7, ge=1, le=90), _: Principal = Depends(require_insights), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return insights.compute(db, days, utcnow())


@router.post("/backlog", status_code=status.HTTP_201_CREATED)
def create_backlog_item(body: BacklogIn, p: Principal = Depends(require_insights), db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.theme not in THEMES.values():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown theme")
    data = insights.compute(db, 7, utcnow())
    theme = next((t for t in data["themes"] if t["theme"] == body.theme), None)
    item = BacklogItem(
        theme=body.theme,
        title=body.title.strip(),
        note=body.note.strip(),
        ticket_count=theme["count"] if theme else 0,
        sample_ticket_ids=[s["id"] for s in theme["samples"]] if theme else [],
        created_by_id=p.user_id,
        created_by_label=p.name,
    )
    db.add(item)
    db.commit()
    return {"id": item.id, "ref": item.ref, "theme": item.theme, "title": item.title, "ticket_count": item.ticket_count}
