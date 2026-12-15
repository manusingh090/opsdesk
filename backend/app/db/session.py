"""Database engines and the row-level-security (RLS) session context.

Every API request runs on a least-privilege Postgres role. At the start of each
transaction we set three transaction-local settings, ``app.role``,
``app.agency_id`` and ``app.user_id``; the RLS policies in ``setup.py`` read them.
If they are not set, the policies return no agency rows (fail closed). The user id
is only used where rows belong to one person (alerts).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, cast

from sqlalchemy import URL, CursorResult, Engine, Result, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


def rowcount(result: Result[Any]) -> int:
    """Rows an INSERT, UPDATE or DELETE touched (Session.execute is typed as returning a plain Result)."""
    return cast(CursorResult[Any], result).rowcount


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class RlsContext:
    role: str  # requester | agent | em | lead | system
    agency_id: int | None = None
    user_id: int | None = None


SYSTEM = RlsContext("system")


def _url(user: str, password: str) -> URL:
    s = get_settings()
    return URL.create(
        "postgresql+psycopg",
        username=user,
        password=password,
        host=s.db_host,
        port=s.db_port,
        database=s.db_name,
    )


@lru_cache
def app_engine() -> Engine:
    s = get_settings()
    return create_engine(_url(s.db_app_user, s.db_app_password), pool_pre_ping=True, pool_size=10)


@lru_cache
def admin_engine() -> Engine:
    s = get_settings()
    return create_engine(_url(s.db_admin_user, s.db_admin_password), pool_pre_ping=True, pool_size=2)


@event.listens_for(Session, "after_begin")
def _apply_rls_context(session: Session, transaction, connection) -> None:
    ctx: RlsContext | None = session.info.get("rls")
    role = ctx.role if ctx else ""
    agency = str(ctx.agency_id) if ctx and ctx.agency_id is not None else ""
    user = str(ctx.user_id) if ctx and ctx.user_id is not None else ""
    connection.execute(
        text(
            "SELECT set_config('app.role', :r, true), set_config('app.agency_id', :a, true), "
            "set_config('app.user_id', :u, true)"
        ),
        {"r": role, "a": agency, "u": user},
    )


@contextmanager
def session_for(ctx: RlsContext) -> Iterator[Session]:
    """A session on the app role, scoped to one principal by RLS."""
    session = Session(app_engine(), expire_on_commit=False)
    session.info["rls"] = ctx
    try:
        yield session
    finally:
        session.close()


def admin_session() -> Session:
    """Owner session (bypasses RLS). Only for schema setup and seeding."""
    return sessionmaker(admin_engine(), expire_on_commit=False)()
