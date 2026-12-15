import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app import demo


def test_every_moment_is_checked_once():
    names = [n for n, _fn in demo.checks("token")]
    assert len(names) == len(set(names)) == 12


def test_the_accounts_to_sign_in_are_seeded():
    from app.db.models import User
    from app.db.session import SYSTEM, session_for

    try:
        with session_for(SYSTEM) as db:
            emails = set(db.scalars(select(User.email)))
    except OperationalError:
        pytest.skip("no database")
    assert {e for _who, e in demo.ACCOUNTS} <= emails
