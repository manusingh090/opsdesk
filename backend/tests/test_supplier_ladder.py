import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.tickets import supplier_ladder as ladder

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
H = timedelta(hours=1)


def test_waits_follow_priority_and_shrink_near_check_in():
    assert ladder.wait_for("P1", None, NOW) == H
    assert ladder.wait_for("P4", None, NOW) == 8 * H
    assert ladder.wait_for("P4", NOW + 5 * H, NOW) == H  # guest arrives soon: never more than an hour
    assert ladder.wait_for("P3", NOW + 30 * H, NOW) == 4 * H


def _msg(direction, at, email=None, label="Rohan"):
    return SimpleNamespace(direction=direction, at=at, from_email=email, author_label=label, body="x")


def test_only_silence_since_our_last_message_counts():
    org = ladder.Org("Meridian Supply Co", "supplier", 1, {"reservations@meridian.example"})
    th = SimpleNamespace(messages=[_msg("outbound", NOW - 3 * H)])
    assert ladder.due(th, org, 2 * H, NOW) == (NOW - 3 * H, True)
    assert ladder.due(th, org, 4 * H, NOW) == (NOW - 3 * H, False)
    th.messages.append(_msg("inbound", NOW - 2 * H, "reservations@meridian.example"))
    assert ladder.due(th, org, 2 * H, NOW) is None  # they answered
    th.messages.append(_msg("inbound", NOW - H, "frontoffice@hotel.example"))
    th.messages.append(_msg("outbound", NOW - 30 * timedelta(minutes=1)))
    assert ladder.due(th, org, H, NOW)[1] is False  # our newer message restarts the wait


def test_the_ladder_climbs_one_step_at_a_time_on_the_database():
    from app.db.models import Agency, Contact, SideThread, Ticket, User
    from app.db.session import SYSTEM, session_for
    from app.tickets import side_threads

    tag = uuid.uuid4().hex[:6]
    supplier = f"Ladder Test {tag}"
    now = datetime.now(UTC)
    try:
        with session_for(SYSTEM) as db:
            agency = db.scalars(select(Agency)).first()
            rohan = db.scalar(select(User).where(User.email == "agent03@opsdesk.demo"))
            levels = [Contact(kind="supplier", name=f"{supplier}, {d}", email=f"{d.lower().replace(' ', '')}-{tag}@ladder.example",
                              supplier_name=supplier, level=i) for i, d in enumerate(("Reservations", "Escalations", "Account manager"), 1)]
            db.add_all(levels)
            t = Ticket(agency_id=agency.id, title=f"Ladder {tag}", description="x", region="IN", priority="P2", status="open",
                       assignee_id=rohan.id, created_at=now - 4 * H, supplier_name=supplier)
            db.add(t)
            db.flush()
            th = side_threads.start_thread(db, t, subject=f"Reconfirm {tag}", body="Please reconfirm.", actor=rohan, at=now - 3 * H,
                                           recipients=[side_threads.Recipient(levels[0].name, levels[0].email, "supplier")])
            db.commit()
            thread_id = th.id
    except OperationalError:
        pytest.skip("no database")

    ladder.sweep(now)
    with session_for(SYSTEM) as db:
        th = db.get(SideThread, thread_id)
        assert sorted(p.email for p in th.participants) == sorted([levels[0].email, levels[1].email])
        last = max(th.messages, key=lambda m: m.at)
        assert last.author_label == ladder.LABEL and "Please reconfirm." in last.body and len(last.recipients) == 2

    ladder.sweep(now + 30 * timedelta(minutes=1))  # the new message restarts the 2h wait
    with session_for(SYSTEM) as db:
        assert len(db.get(SideThread, thread_id).participants) == 2
    ladder.sweep(now + 3 * H)
    with session_for(SYSTEM) as db:
        assert len(db.get(SideThread, thread_id).participants) == 3  # the account manager
