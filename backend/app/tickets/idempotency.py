"""Idempotent writes: a client sends `Idempotency-Key: <uuid>` with each new request.

The key is claimed with INSERT ... ON CONFLICT DO NOTHING in the same transaction as
the write itself. If two identical requests race (a double-click, a retry after a
timeout), Postgres makes the second wait on the unique index until the first
commits, and the second then replays the first one's result instead of acting
again. Reusing a key for a different request is refused.

Keys are kept for 24 hours.
"""

import hashlib
import json
import re
from datetime import timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth import Principal
from app.db.models import IdempotencyKey
from app.db.session import SYSTEM, rowcount, session_for, utcnow

KEY_PATTERN = re.compile(r"^[A-Za-z0-9_\-:.]{8,100}$")
RETENTION = timedelta(hours=24)
REPLAY_HEADER = "Idempotent-Replayed"


def request_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def claim(db: Session, p: Principal, key: str | None, scope: str, payload: Any) -> int | None:
    """Claim ``key`` for this request.

    Returns None if the request is new (the caller goes ahead and then calls ``bind``),
    or the ref id an earlier identical request produced (the caller replays it).
    """
    if not key:
        return None
    if not KEY_PATTERN.match(key):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Idempotency-Key must be 8-100 letters, digits or -_:.")
    digest = request_hash(payload)
    inserted = db.execute(
        insert(IdempotencyKey)
        .values(user_id=p.user_id, agency_id=p.agency_id, key=key, scope=scope, request_hash=digest)
        .on_conflict_do_nothing(constraint="idempotency_keys_user_key_uq")
        .returning(IdempotencyKey.id)
    ).first()
    if inserted is not None:
        db.info["idempotency_key"] = inserted[0]
        return None
    existing = db.scalar(select(IdempotencyKey).where(IdempotencyKey.user_id == p.user_id, IdempotencyKey.key == key))
    if existing is None or existing.scope != scope or existing.request_hash != digest:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This Idempotency-Key was already used for a different request")
    if existing.ref_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The original request with this Idempotency-Key did not finish; retry with a new key")
    return existing.ref_id


def bind(db: Session, ref_id: int) -> None:
    """Attach the created object's id to the key claimed in this transaction."""
    key_id = db.info.pop("idempotency_key", None)
    if key_id is not None:
        row = db.get(IdempotencyKey, key_id)
        if row is not None:
            row.ref_id = ref_id


def purge_expired() -> int:
    with session_for(SYSTEM) as db:
        n = rowcount(db.execute(delete(IdempotencyKey).where(IdempotencyKey.created_at < utcnow() - RETENTION)))
        db.commit()
        return n or 0
