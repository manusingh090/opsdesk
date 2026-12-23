"""System status for leads and EMs: is everything running, and is anything piling up?

The public /api/health (in main.py) only says whether the API and database answer; this page has
the detail, so it is staff-only.
"""

import time
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, text

from app.ai import llm
from app.auth import Principal, require_roles
from app.db.models import InboundEmail, OutboundEmail, Ticket, WebhookDelivery
from app.db.session import SYSTEM, session_for, utcnow
from app.workers import HEARTBEATS

router = APIRouter(prefix="/api", tags=["status"])

STALE_FACTOR = 3  # a job is late when it has not finished for three of its intervals (plus a minute)
UNFINISHED_AFTER = timedelta(minutes=3)  # by then the setup monitor has tried the ticket again


def job_rows(now: float) -> list[dict[str, Any]]:
    rows = []
    for name, b in sorted(HEARTBEATS.items()):
        since = now - b.last_run if b.last_run else None
        late = since is None or since > b.every_seconds * STALE_FACTOR + 60
        state = "late" if late else ("failing" if b.last_error and (b.last_ok or 0) < (b.last_run or 0) else "ok")
        rows.append({
            "name": name, "every_seconds": b.every_seconds, "state": state, "runs": b.runs, "failures": b.failures,
            "last_run_seconds_ago": round(since) if since is not None else None,
            "last_error": b.last_error, "last_message": b.last_message,
        })
    return rows


def backlog() -> dict[str, int]:
    with session_for(SYSTEM) as db:
        out = dict(db.execute(select(OutboundEmail.status, func.count()).group_by(OutboundEmail.status)).all())
        hooks = dict(db.execute(select(WebhookDelivery.status, func.count()).group_by(WebhookDelivery.status)).all())
        waiting = db.scalar(select(func.count()).select_from(InboundEmail).where(InboundEmail.status.in_(("held", "reading"))))
        unfinished = db.scalar(select(func.count()).select_from(Ticket).where(Ticket.setup_since < utcnow() - UNFINISHED_AFTER))
    return {
        "emails_to_send": out.get("queued", 0) + out.get("sending", 0),
        "emails_failed": out.get("failed", 0),
        "webhooks_queued": hooks.get("queued", 0),
        "webhooks_failed": hooks.get("failed", 0),
        "inbound_emails_waiting": waiting or 0,
        "tickets_unfinished": unfinished or 0,
    }


@router.get("/status")
def status(_: Principal = Depends(require_roles("lead", "em"))) -> dict[str, Any]:
    started = time.perf_counter()
    with session_for(SYSTEM) as db:
        db.execute(text("SELECT 1"))
    db_ms = round((time.perf_counter() - started) * 1000, 1)
    jobs = job_rows(time.time())
    queues = backlog()
    problems = [f"{j['name']} is {j['state']}" for j in jobs if j["state"] != "ok"]
    if queues["emails_failed"]:
        problems.append(f"{queues['emails_failed']} outgoing email(s) failed")
    if queues["webhooks_failed"]:
        problems.append(f"{queues['webhooks_failed']} webhook delivery(ies) failed")
    if queues["tickets_unfinished"]:
        problems.append(f"{queues['tickets_unfinished']} ticket(s) saved but not yet linked, given a deadline and routed")
    return {
        "overall": "ok" if not problems else "attention",
        "problems": problems,
        "database_ms": db_ms,
        "jobs": jobs,
        "backlog": queues,
        "ai": llm.usage_today(),
    }
