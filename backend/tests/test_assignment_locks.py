"""Routing and escalation must not decide on stale load counts.

These tests talk to the real database (the compose one, via .env) because the bug is
about two transactions at once. They roll back, so the demo data is left unchanged.
Skipped when the database is not reachable.
"""

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.db.models import WORKABLE_STATUSES, Ticket
from app.db.session import SYSTEM, session_for
from app.tickets import escalation, routing


def _db_or_skip() -> None:
    try:
        with session_for(SYSTEM) as db:
            db.execute(text("SELECT 1"))
    except Exception as exc:  # no database configured or running
        pytest.skip(f"database not reachable: {exc}")


def _two_workable_ticket_ids() -> tuple[int, int]:
    with session_for(SYSTEM) as db:
        ids = db.scalars(select(Ticket.id).where(Ticket.status.in_(WORKABLE_STATUSES)).order_by(Ticket.id).limit(2)).all()
    if len(ids) < 2:
        pytest.skip("needs two open tickets in the database")
    return ids[0], ids[1]


def test_second_routing_waits_for_the_first():
    _db_or_skip()
    id1, id2 = _two_workable_ticket_ids()
    with session_for(SYSTEM) as first, session_for(SYSTEM) as second:
        try:
            t1 = first.get(Ticket, id1)
            routing.route_ticket(first, t1, {id1})  # holds the staff locks, not yet committed

            # Without the lock the second routing would read the same loads and carry on.
            second.execute(text("SET LOCAL lock_timeout = '300ms'"))
            t2 = second.get(Ticket, id2)
            with pytest.raises(OperationalError, match="lock timeout"):
                routing.route_ticket(second, t2, {id2})
        finally:
            first.rollback()
            second.rollback()


def test_escalation_waits_for_routing():
    _db_or_skip()
    id1, _ = _two_workable_ticket_ids()
    with session_for(SYSTEM) as first, session_for(SYSTEM) as second:
        try:
            routing.route_ticket(first, first.get(Ticket, id1), {id1})
            second.execute(text("SET LOCAL lock_timeout = '300ms'"))
            with pytest.raises(OperationalError, match="lock timeout"):
                escalation.pick_escalation_manager(second, "ME")
        finally:
            first.rollback()
            second.rollback()


def test_routing_proceeds_once_the_first_finishes():
    _db_or_skip()
    id1, id2 = _two_workable_ticket_ids()
    with session_for(SYSTEM) as first:
        routing.route_ticket(first, first.get(Ticket, id1), {id1})
        first.rollback()  # releases the locks
    with session_for(SYSTEM) as second:
        second.execute(text("SET LOCAL lock_timeout = '300ms'"))
        routing.route_ticket(second, second.get(Ticket, id2), {id2})
        second.rollback()
