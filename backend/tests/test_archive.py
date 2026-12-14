import gzip
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.platform import archive


def test_old_closed_cases_move_to_the_archive_and_recent_ones_stay(tmp_path, monkeypatch):
    from app.db.models import Agency, ArchivedTicket, Comment, Ticket
    from app.db.session import SYSTEM, session_for

    monkeypatch.setattr(archive, "archive_dir", lambda: tmp_path)
    now = datetime.now(UTC)
    tag = uuid.uuid4().hex[:6]
    try:
        with session_for(SYSTEM) as db:
            agency = db.scalars(select(Agency)).first()

            def closed(days: int, title: str) -> Ticket:
                t = Ticket(agency_id=agency.id, title=title, description="x", region="ME", priority="P3", status="closed",
                           created_at=now - timedelta(days=days + 1), resolved_at=now - timedelta(days=days))
                db.add(t)
                db.flush()
                db.add(Comment(agency_id=agency.id, ticket_id=t.id, author_label="Agent", visibility="external",
                               body=f"Done {tag}", created_at=t.resolved_at))
                return t

            old, recent = closed(400, f"Old {tag}"), closed(100, f"Recent {tag}")
            db.commit()
            old_id, recent_id, month = old.id, recent.id, old.resolved_at.strftime("%Y-%m")
    except OperationalError:
        pytest.skip("no database")

    with session_for(SYSTEM) as db:
        while archive.run_batch(db, now) == archive.BATCH:
            pass
    with session_for(SYSTEM) as db:
        assert db.get(Ticket, old_id) is None and db.get(Ticket, recent_id) is not None
        idx = db.get(ArchivedTicket, old_id)
        assert idx is not None and idx.month == month and idx.title == f"Old {tag}"
        assert db.scalar(select(Comment.id).where(Comment.body == f"Done {tag}", Comment.ticket_id == old_id)) is None
    with gzip.open(tmp_path / f"agency-{idx.agency_id}" / f"{month}.ndjson.gz", "rt", encoding="utf-8") as f:
        mine = [r for r in map(json.loads, f) if r["ticket"]["id"] == old_id]
    assert len(mine) == 1 and mine[0]["comments"][0]["body"] == f"Done {tag}"
