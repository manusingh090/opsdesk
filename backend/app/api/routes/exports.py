"""Uncapped ticket export (Problem 6).

Today: ~3K rows per export, one export every 10 minutes, rate-limited APIs.
Here: POST returns a signed link valid for 2 minutes; GET streams every matching
row (CSV or NDJSON) straight from a Postgres server-side cursor, 2,000 rows at a
time, so memory stays flat whether the export is 50 rows or 5 million.

`updated_since` makes the same endpoint an incremental feed for near-realtime
sync: a consumer keeps the max `updated_at` it has seen and asks for newer rows.

Row-level security still applies: an agency exporting gets only its own tickets.
"""

import csv
import io
import json
import logging
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.api.schemas import Priority, Status
from app.auth import (
    EXPORT_LINK_SECONDS,
    Principal,
    decode_export_token,
    get_db,
    issue_export_token,
    require_roles,
)
from app.config import get_settings
from app.db.models import Agency, ArchivedTicket, Ticket, User
from app.db.session import RlsContext, session_for, utcnow
from app.platform import archive

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/exports", tags=["data"])
require_export = require_roles("lead", "em", "requester")

CHUNK_ROWS = 2000
COLUMNS = [
    "id", "created_at", "updated_at", "resolved_at", "agency", "region", "tboh", "hotel", "supplier",
    "check_in", "lcd", "priority", "intent", "theme", "status", "owner", "sla_due_at", "sla_outcome",
    "escalated_at", "title",
]


class ExportFilters(BaseModel):
    format: Literal["csv", "ndjson"] = "csv"
    created_from: date | None = None
    created_to: date | None = None  # inclusive; dates are UTC days
    updated_since: datetime | None = None
    status: Status | None = None
    priority: Priority | None = None
    region: str | None = Field(None, max_length=8)
    intent: str | None = Field(None, max_length=40)


def _conditions(f: ExportFilters) -> list:
    conds = []
    if f.created_from:
        conds.append(Ticket.created_at >= datetime.combine(f.created_from, time.min, tzinfo=UTC))
    if f.created_to:
        conds.append(Ticket.created_at < datetime.combine(f.created_to + timedelta(days=1), time.min, tzinfo=UTC))
    if f.updated_since:
        conds.append(Ticket.updated_at > f.updated_since)
    for col, value in ((Ticket.status, f.status), (Ticket.priority, f.priority), (Ticket.region, f.region), (Ticket.intent, f.intent)):
        if value:
            conds.append(col == value)
    return conds


def _count(db: Session, f: ExportFilters) -> int:
    return db.scalar(select(func.count(Ticket.id)).where(*_conditions(f))) or 0


@router.post("")
def request_export(body: ExportFilters, p: Principal = Depends(require_export), db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = _count(db, body)
    token = issue_export_token(p, body.model_dump(mode="json"))
    stamp = utcnow().strftime("%Y%m%d-%H%M")
    return {
        "url": f"/api/exports/download?token={token}",
        "rows": rows,
        "format": body.format,
        "filename": f"opsdesk-tickets-{stamp}.{'csv' if body.format == 'csv' else 'ndjson'}",
        "expires_in": EXPORT_LINK_SECONDS,
    }


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def _outcome(due: datetime | None, resolved: datetime | None, now: datetime) -> str:
    if due is None:
        return ""
    if resolved is not None:
        return "met" if resolved <= due else "missed"
    return "breached" if now > due else "open"


# A cell starting with one of these is run as a formula by Excel, LibreOffice and Google Sheets
# (e.g. a ticket titled =HYPERLINK(...) or =cmd|...). Prefixing an apostrophe makes it plain text.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: Any) -> Any:
    """Neutralise spreadsheet formula injection in one CSV cell; non-text values pass through."""
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return value


def _stream(rls: RlsContext, f: ExportFilters, who: str) -> Iterator[bytes]:
    owner = aliased(User)
    stmt = (
        select(
            Ticket.id, Ticket.created_at, Ticket.updated_at, Ticket.resolved_at, Agency.name, Ticket.region,
            Ticket.tboh, Ticket.hotel_name, Ticket.supplier_name, Ticket.check_in, Ticket.lcd, Ticket.priority,
            Ticket.intent, Ticket.themes, Ticket.status, owner.name, Ticket.sla_due_at, Ticket.escalated_at, Ticket.title,
        )
        .join(Agency, Agency.id == Ticket.agency_id)
        .outerjoin(owner, owner.id == Ticket.assignee_id)
        .where(*_conditions(f))
        .order_by(Ticket.id)
    )
    now = utcnow()
    n = 0
    buf = io.StringIO()
    writer = csv.writer(buf)
    if f.format == "csv":
        buf.write("﻿")  # BOM so Excel reads UTF-8
        writer.writerow(COLUMNS)
    # A fresh session inside the generator: the request's session is gone once streaming starts.
    with session_for(rls) as db:
        result = db.execute(stmt, execution_options={"yield_per": CHUNK_ROWS})
        for r in result:
            row = [
                r[0], _iso(r[1]), _iso(r[2]), _iso(r[3]), r[4], r[5], r[6], r[7], r[8], _iso(r[9]), _iso(r[10]),
                r[11], r[12], (r[13] or [""])[0], r[14], r[15], _iso(r[16]), _outcome(r[16], r[3], now), _iso(r[17]), r[18],
            ]
            if f.format == "csv":
                writer.writerow([csv_safe(v) for v in row])
            else:
                buf.write(json.dumps(dict(zip(COLUMNS, row, strict=True)), ensure_ascii=False) + "\n")
            n += 1
            if n % CHUNK_ROWS == 0:
                yield buf.getvalue().encode()
                buf.seek(0)
                buf.truncate()
    yield buf.getvalue().encode()
    log.info("export by %s: %d rows (%s)", who, n, f.format)


@router.get("/download")
def download(token: str = Query(..., max_length=4000)) -> StreamingResponse:
    p, raw = decode_export_token(token)
    f = ExportFilters.model_validate(raw)
    ext, media = ("csv", "text/csv; charset=utf-8") if f.format == "csv" else ("ndjson", "application/x-ndjson")
    stamp = utcnow().strftime("%Y%m%d-%H%M")
    return StreamingResponse(
        _stream(p.rls, f, p.name),
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="opsdesk-tickets-{stamp}.{ext}"',
            "Cache-Control": "no-store",
        },
    )


# ---------------- archive (closed cases past the retention period) ----------------


@router.get("/archive")
def archived_months(p: Principal = Depends(require_export), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Archived months the caller can see (an agency only its own), and the retention stance."""
    names = dict(db.execute(select(Agency.id, Agency.name)).all())
    rows = [{**m, "agency": names.get(m["agency_id"])} for m in archive.months(db)]
    return {"after_days": get_settings().archive_after_days, "months": rows}


@router.get("/archive/{agency_id}/{month}")
def archived_file(agency_id: int, month: str, p: Principal = Depends(require_export), db: Session = Depends(get_db)) -> FileResponse:
    """One agency's archived month as gzipped NDJSON. RLS on the index decides who may see it."""
    if len(month) != 7 or month[4] != "-" or not (month[:4] + month[5:]).isdigit():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Month must be YYYY-MM")
    seen = db.scalar(select(ArchivedTicket.id).where(ArchivedTicket.agency_id == agency_id, ArchivedTicket.month == month).limit(1))
    path = archive.month_file(agency_id, month)
    if seen is None or not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No archive for that agency and month")
    return FileResponse(path, media_type="application/gzip", filename=f"opsdesk-archive-agency-{agency_id}-{month}.ndjson.gz")
