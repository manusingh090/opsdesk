"""Tests run against their own database, never the one you use.

The name is set here, before any test module imports the app settings, so every session,
the FastAPI app and the background helpers all connect to it. It is created, set up and
seeded on first use, and left in place between runs (tests add rows; nothing reads them
back across runs). Tests that need the database skip themselves when Postgres is down.
"""

import os

TEST_DB = os.environ.get("OPSDESK_TEST_DB_NAME", "opsdesk_test")
if not TEST_DB.endswith("_test"):
    raise RuntimeError(f"refusing to run tests against {TEST_DB!r}: the test database name must end in _test")
os.environ["OPSDESK_DB_NAME"] = TEST_DB  # environment beats .env in the settings

import pytest  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _test_database() -> None:
    from app.config import get_settings
    from app.db import session as db_session
    from app.db.seed import seed_if_empty
    from app.db.setup import setup_database

    get_settings.cache_clear()
    s = get_settings()
    assert s.db_name == TEST_DB, s.db_name
    server = db_session._url(s.db_admin_user, s.db_admin_password).set(database="postgres")
    try:
        engine = create_engine(server, isolation_level="AUTOCOMMIT")
        with engine.connect() as conn:
            if not conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": TEST_DB}):
                conn.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
        engine.dispose()
    except OperationalError:
        return  # no database: the tests that need one skip themselves
    setup_database()
    seed_if_empty()
