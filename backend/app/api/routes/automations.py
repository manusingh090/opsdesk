from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_db, require_roles, require_staff
from app.mail import intake
from app.platform import automations

router = APIRouter(prefix="/api/automations", tags=["automations"])


class SwitchIn(BaseModel):
    enabled: bool
    reason: str = Field(min_length=3, max_length=300)


@router.get("")
def list_automations(_: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"automations": automations.listing(db), "history": automations.history(db)}


@router.put("/{key}")
def switch(key: str, body: SwitchIn, p: Principal = Depends(require_roles("lead")), db: Session = Depends(get_db)) -> dict[str, Any]:
    if key not in automations.SPECS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown automation")
    automations.set_enabled(db, key, body.enabled, reason=body.reason.strip(), actor_id=p.user_id, actor_label=p.name)
    db.commit()
    released = 0
    if key == "email_intake" and body.enabled:
        released = intake.process_held()  # emails that arrived while intake was paused
    return {"automations": automations.listing(db), "history": automations.history(db), "released": released}
