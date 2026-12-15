"""Slow down password guessing: too many wrong passwords from one address get a short wait.

Two limits over a sliding window: one per (address, email), so guessing one account stops
quickly, and a higher one per address, so spraying many accounts from one place stops too.
Only failures count, so signing in normally is never limited, and a wrong guess from somewhere
else does not lock the real user out. State is in memory: one API process, as deployed here; a
multi-instance deployment would keep it in Redis or the database instead.
"""

import threading
import time
from collections import deque

from fastapi import Request

WINDOW_SECONDS = 15 * 60
PER_ACCOUNT = 10  # wrong passwords for one email from one address
PER_ADDRESS = 50  # wrong passwords from one address, any email

_failures: dict[tuple[str, str], deque[float]] = {}
_lock = threading.Lock()


def client_address(request: Request) -> str:
    """The caller's address. Behind nginx it is the last X-Forwarded-For hop, the one nginx added;
    earlier hops are whatever the client sent and are not trusted."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def _recent(key: tuple[str, str], now: float) -> deque[float]:
    q = _failures.setdefault(key, deque())
    while q and q[0] <= now - WINDOW_SECONDS:
        q.popleft()
    return q


def retry_after(address: str, email: str, now: float | None = None) -> int:
    """Seconds to wait before another try is allowed, or 0 when it is allowed now."""
    now = time.monotonic() if now is None else now
    with _lock:
        waits = []
        for key, limit in (((address, email), PER_ACCOUNT), ((address, ""), PER_ADDRESS)):
            q = _recent(key, now)
            if len(q) >= limit:
                waits.append(int(q[0] + WINDOW_SECONDS - now) + 1)
        return max(waits, default=0)


def failed(address: str, email: str, now: float | None = None) -> None:
    now = time.monotonic() if now is None else now
    with _lock:
        _recent((address, email), now).append(now)
        _recent((address, ""), now).append(now)
        if len(_failures) > 10_000:  # drop keys whose window has passed, so memory stays bounded
            for key in [k for k, q in _failures.items() if not q or q[-1] <= now - WINDOW_SECONDS]:
                del _failures[key]


def succeeded(address: str, email: str) -> None:
    with _lock:
        _failures.pop((address, email), None)


def reset() -> None:
    with _lock:
        _failures.clear()
