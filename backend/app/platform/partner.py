"""Partner API keys (USP #9): an agency's own systems call the OpsDesk API.

A key acts as the agency (role "requester"), so row-level security limits it to that
agency's tickets exactly as the portal does: it can raise tickets, read them, reply and
follow a booking, nothing else. Keys cannot manage keys or webhooks (that needs a person
signed in), are stored only as a SHA-256 hash, shown once, revocable, and rate limited.

    Authorization: Bearer odk_<public id>_<secret>
"""

import hashlib
import secrets
import threading
import time
from collections import deque
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import select

from app.db.models import ApiKey
from app.db.session import SYSTEM, session_for, utcnow

PREFIX = "odk_"
RATE_LIMIT = 120  # requests per key per minute
_WINDOW = 60.0
_hits: dict[int, deque[float]] = {}
_lock = threading.Lock()


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> tuple[str, str, str]:
    """(full key, display prefix, hash). The full key is shown once and never stored."""
    public = secrets.token_hex(4)
    full = f"{PREFIX}{public}_{secrets.token_urlsafe(24)}"
    return full, f"{PREFIX}{public}", _hash(full)


def is_api_key(token: str) -> bool:
    return token.startswith(PREFIX)


def allow(key_id: int, now: float | None = None, limit: int = RATE_LIMIT) -> bool:
    """Sliding one-minute window per key (per API process)."""
    now = time.monotonic() if now is None else now
    with _lock:
        q = _hits.setdefault(key_id, deque())
        while q and now - q[0] > _WINDOW:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


def principal_for(token: str):  # noqa: ANN201  -> app.auth.Principal (imported late: auth imports this)
    from app.auth import Principal

    with session_for(SYSTEM) as db:
        k = db.scalar(select(ApiKey).where(ApiKey.key_hash == _hash(token), ApiKey.revoked_at.is_(None)))
        if k is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or revoked API key")
        if not allow(k.id):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, f"Rate limit: {RATE_LIMIT} requests a minute per key")
        now = utcnow()
        if k.last_used_at is None or now - k.last_used_at > timedelta(minutes=1):
            k.last_used_at = now
            db.commit()
        return Principal(k.user_id, "requester", k.agency_id, f"{k.name} (API)", api_key_id=k.id)
