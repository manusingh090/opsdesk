"""Morning briefing for ops leads and EMs (reports/briefing.py)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_roles
from app.db.session import utcnow
from app.reports import briefing as report

router = APIRouter(prefix="/api", tags=["briefing"])


@router.get("/briefing")
def briefing(_: Principal = Depends(require_roles("lead", "em")), db: Session = Depends(get_db)) -> dict:
    return report.compute(db, utcnow())
