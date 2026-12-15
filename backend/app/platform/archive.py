"""Archiving (Problem 6): closed cases leave the hot tables after the retention period, and stay exportable.

The stance: Postgres is the system of record; closed cases stay hot for 12 months, then move
to object storage. Here "object storage" is a directory (a Docker volume, `OPSDESK_ARCHIVE_DIR`)
holding one gzipped NDJSON file per agency and month, the shape you would put in S3 or GCS.

Each archived ticket is written in full (the ticket, its comments, timeline, side
conversations, links and rating) and indexed in `archived_tickets` (id, agency, title,
booking, month, file), then deleted; every table that points at a ticket cascades. The
index keeps it findable, and the month's file downloads from the Export page (an agency
gets only its own). Runs every 6 hours behind the "Archive closed cases" kill switch, in
batches, each batch written and indexed before anything is deleted.
"""

import gzip
import json
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.db.models import ArchivedTicket, Comment, SideThread, Survey, Ticket, TicketLink, TimelineEvent
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import automations

AUTOMATION_KEY = "archive_closed"
BATCH = 2000


def archive_dir() -> Path:
    return Path(get_settings().archive_dir)


def cutoff(now: datetime) -> datetime:
    return now - timedelta(days=get_settings().archive_after_days)


def month_file(agency_id: int, month: str) -> Path:
    return archive_dir() / f"agency-{agency_id}" / f"{month}.ndjson.gz"


def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, datetime) else v


def _row(obj: Any, skip: tuple[str, ...] = ()) -> dict[str, Any]:
    return {c.key: _iso(getattr(obj, c.key)) for c in obj.__table__.columns if c.key not in skip}


def record(db: Session, t: Ticket) -> dict[str, Any]:
    """Everything about one ticket, as one JSON-able record."""
    threads = db.scalars(
        select(SideThread).options(selectinload(SideThread.participants), selectinload(SideThread.messages))
        .where(SideThread.ticket_id == t.id)
    ).all()
    return {
        "ticket": _row(t),
        "comments": [_row(c) for c in db.scalars(select(Comment).where(Comment.ticket_id == t.id).order_by(Comment.id))],
        "timeline": [_row(e) for e in db.scalars(select(TimelineEvent).where(TimelineEvent.ticket_id == t.id).order_by(TimelineEvent.id))],
        "side_threads": [
            {**_row(th), "participants": [_row(p) for p in th.participants], "messages": [_row(m) for m in th.messages]}
            for th in threads
        ],
        "links": [_row(lk) for lk in db.scalars(select(TicketLink).where((TicketLink.a_id == t.id) | (TicketLink.b_id == t.id)))],
        "survey": next((_row(s) for s in db.scalars(select(Survey).where(Survey.ticket_id == t.id))), None),
    }


def candidates(db: Session, now: datetime, limit: int = BATCH) -> list[Ticket]:
    return list(db.scalars(
        select(Ticket).where(Ticket.status == "closed", Ticket.resolved_at < cutoff(now)).order_by(Ticket.resolved_at).limit(limit)
    ))


def month_of(t: Ticket, now: datetime) -> str:
    """The archive file a closed ticket goes to: the month it was resolved (candidates always have one)."""
    return (t.resolved_at or now).strftime("%Y-%m")


def run_batch(db: Session, now: datetime | None = None) -> int:
    """Archive one batch: write every file, index, then delete. Returns how many were archived."""
    now = now or utcnow()
    tickets = candidates(db, now)
    if not tickets:
        return 0
    by_file: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for t in tickets:
        by_file[(t.agency_id, month_of(t, now))].append(record(db, t))
    for (agency_id, month), records in by_file.items():
        path = month_file(agency_id, month)
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "at", encoding="utf-8") as f:  # each run appends a gzip member: still one valid file
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for t in tickets:
        db.add(ArchivedTicket(
            id=t.id, agency_id=t.agency_id, title=t.title[:200], tboh=t.tboh, intent=t.intent,
            created_at=t.created_at, resolved_at=t.resolved_at, month=month_of(t, now), archived_at=now,
        ))
    db.flush()
    for t in tickets:
        db.delete(t)
    db.commit()
    return len(tickets)


def sweep(now: datetime | None = None, max_batches: int = 10) -> int:
    total = 0
    with session_for(SYSTEM) as db:
        if not automations.is_enabled(db, AUTOMATION_KEY):
            return 0
        for _ in range(max_batches):
            n = run_batch(db, now)
            total += n
            if n < BATCH:
                break
    return total


def months(db: Session) -> list[dict[str, Any]]:
    """Archived months the caller can see (RLS limits an agency to its own), newest first."""
    from sqlalchemy import func

    rows = db.execute(
        select(ArchivedTicket.agency_id, ArchivedTicket.month, func.count(), func.max(ArchivedTicket.archived_at))
        .group_by(ArchivedTicket.agency_id, ArchivedTicket.month)
        .order_by(ArchivedTicket.month.desc(), ArchivedTicket.agency_id)
    ).all()
    return [{"agency_id": a, "month": m, "tickets": n, "archived_at": at} for a, m, n, at in rows]
