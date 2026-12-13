"""Resolution playbooks (USP #14)."""

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from app.api.serializers import allowed_transitions
from app.auth import Principal, get_db, require_roles, require_staff
from app.db.models import Playbook, PlaybookStep, Ticket
from app.db.session import utcnow
from app.platform import reminders
from app.tickets import playbooks as svc
from app.tickets import templates
from app.tickets.timeline import add_event

router = APIRouter(prefix="/api", tags=["playbooks"])

_METRICS = text("""
WITH req AS (SELECT playbook_id, count(*) AS n FROM playbook_steps WHERE required GROUP BY playbook_id),
done AS (
    SELECT tps.ticket_id, count(*) AS n FROM ticket_playbook_steps tps
    JOIN playbook_steps s ON s.id = tps.step_id WHERE s.required GROUP BY tps.ticket_id
)
SELECT p.id, COALESCE(done.n, 0) >= req.n AS followed, count(*) AS tickets,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM t.resolved_at - t.created_at) / 3600) AS median_hours,
       avg((t.resolved_at <= t.sla_due_at)::int) AS sla_met,
       count(s.id) AS rated, avg((s.csat >= 4)::int) AS csat, avg((s.solved IS FALSE)::int) AS not_solved
FROM tickets t
JOIN playbooks p ON p.intent = t.intent
JOIN req ON req.playbook_id = p.id
LEFT JOIN done ON done.ticket_id = t.id
LEFT JOIN surveys s ON s.ticket_id = t.id AND s.answered_at IS NOT NULL
WHERE t.status IN ('resolved', 'closed') AND t.resolved_at >= :since AND t.sla_due_at IS NOT NULL
GROUP BY p.id, followed
""")


class StepIn(BaseModel):
    id: int | None = None
    text: str = Field(min_length=3, max_length=300)
    required: bool = True
    action: dict | None = None


class PlaybookIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    active: bool = True
    steps: list[StepIn] = Field(min_length=1, max_length=12)


class StepDoneIn(BaseModel):
    done: bool = True
    run: bool = False  # also run the step's action (template, reminder, status)


def _r(v: Any, nd: int = 3) -> float | None:  # noqa: ANN401
    return None if v is None else round(float(v), nd)


def _metrics(db: Session, days: int) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    # Under row-level security the planner guesses one row per table and picks nested loops
    # (minutes at 50,000 tickets). Hash joins answer in well under a second; this setting
    # lasts only until the end of this request's transaction.
    db.execute(text("SET LOCAL enable_nestloop = off"))
    for pid, followed, n, med, met, rated, csat, unsolved in db.execute(_METRICS, {"since": utcnow() - timedelta(days=days)}):
        out.setdefault(pid, {})["followed" if followed else "skipped"] = {
            "tickets": n, "median_hours": _r(med, 1), "sla_met": _r(met), "rated": rated, "csat": _r(csat), "not_solved": _r(unsolved),
        }
    return out


def _out(p: Playbook, m: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": p.id, "intent": p.intent, "name": p.name, "active": p.active, "updated_by": p.updated_by_label, "updated_at": p.updated_at,
        "steps": [{"id": s.id, "position": s.position, "text": s.text, "required": s.required, "action": s.action} for s in p.steps],
        "metrics": m or {},
    }


@router.get("/playbooks")
def list_playbooks(days: int = Query(90, ge=7, le=365), _: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.scalars(select(Playbook).options(selectinload(Playbook.steps)).order_by(Playbook.name)).all()
    m = _metrics(db, days)
    return {"days": days, "playbooks": [_out(p, m.get(p.id)) for p in rows]}


@router.put("/playbooks/{playbook_id}")
def save_playbook(playbook_id: int, body: PlaybookIn, p: Principal = Depends(require_roles("lead")), db: Session = Depends(get_db)) -> dict[str, Any]:
    pb = db.scalar(select(Playbook).options(selectinload(Playbook.steps)).where(Playbook.id == playbook_id))
    if pb is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Playbook not found")
    try:
        svc.validate_steps([s.model_dump() for s in body.steps])
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    existing = {s.id: s for s in pb.steps}
    keep: list[PlaybookStep] = []
    for pos, s in enumerate(body.steps, 1):
        step = existing.get(s.id) if s.id else None
        if step is None:
            step = PlaybookStep(playbook_id=pb.id)
        step.position, step.text, step.required, step.action = pos, s.text.strip(), s.required, s.action
        keep.append(step)
    pb.steps = keep  # steps left out are deleted (delete-orphan), with their ticks
    pb.name, pb.active, pb.updated_by_label, pb.updated_at = body.name.strip(), body.active, p.name, utcnow()
    db.commit()
    db.refresh(pb)
    return _out(pb)


@router.post("/tickets/{ticket_id}/playbook/{step_id}")
def step_done(ticket_id: int, step_id: int, body: StepDoneIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db)) -> dict[str, Any]:
    t = db.get(Ticket, ticket_id)
    step = db.get(PlaybookStep, step_id)
    pb = svc.for_intent(db, t.intent) if t else None
    if t is None or step is None or pb is None or step.playbook_id != pb.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Step not found on this ticket's playbook")
    result: dict[str, Any] | None = None
    a = step.action or {}
    if body.run and body.done and a:
        now = utcnow()
        if a["type"] == "template":
            channel = a.get("channel", "agency")
            found = next((x for x in templates.for_ticket(db, t, channel, p.name) if x["name"] == a["name"]), None)
            if found is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"No active template named “{a['name']}”")
            templates.record_use(db, t, found["id"], p.user_id)
            result = {"type": "template", "channel": channel, "text": found["text"], "missing": found["missing"]}
        elif a["type"] == "reminder":
            try:
                r = reminders.create(db, t, p.user_id, svc.reminder_due(a, now), a.get("note", step.text)[:300])
            except reminders.ReminderError as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
            result = {"type": "reminder", "due_at": r.due_at}
        elif a["type"] == "status":
            target = a["status"]
            if t.status != target:
                if target not in allowed_transitions(p, t):
                    raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot move a {t.status} ticket to {target}")
                old = t.status
                t.status = target
                add_event(db, t, "status", f"Status {old} → {target} (playbook step)", actor_label=p.name, actor_id=p.user_id, public=True)
            result = {"type": "status", "status": target}
    svc.mark(db, t, step, body.done, p.name)
    add_event(db, t, "playbook", f"Playbook “{pb.name}”: {'done' if body.done else 'undone'}: {step.text}", actor_label=p.name, actor_id=p.user_id)
    db.commit()
    return {"playbook": svc.state(db, t), "result": result, "status": t.status}
