from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_staff
from app.db.session import utcnow
from app.reports import suppliers

router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])


@router.get("")
def scorecard(
    days: int = Query(30, ge=1, le=365), _: Principal = Depends(require_staff), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Supplier and hotel reliability over the last ``days`` (internal to TBO; agencies can't see it)."""
    return suppliers.compute(db, days, utcnow())
