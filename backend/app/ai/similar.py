"""Similar tickets: resolved tickets that read like this one, so staff can see how they were handled.

Two ways to match, best first:
- meaning: each ticket gets an embedding (pgvector, tickets.embedding) of its title, the
  triage summary and the start of its description, with personal details masked. The
  closest resolved tickets by cosine distance are returned, if they are close enough.
- rules: when this ticket has no embedding (embeddings off, failed, or not done yet), resolved
  tickets with the same intent and the same hotel or supplier, most recent first.

Embedding happens in a background job, never in a request: a short transaction claims a
few tickets (SKIP LOCKED, and embed_tried_at so a failure is retried hours later, not every
minute), the provider is called with no transaction open, and the vectors are written in
a second short transaction. The job only takes tickets created in the last two days; older
ones are done by ``python -m app.ai.similar backfill``, run by hand.

Staff only: results can come from any agency, which is fine for TBO staff and never shown
to agencies.
"""

import logging
import sys
from datetime import timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.ai import llm
from app.ai.intent_data import INTENTS
from app.ai.redact import mask_pii
from app.auth import STAFF_ROLES
from app.db.session import SYSTEM, session_for, utcnow

log = logging.getLogger(__name__)

BATCH = 16
RETRY_AFTER = timedelta(hours=6)
NEW_WINDOW = timedelta(days=2)  # the background job only embeds tickets this new
MIN_SCORE = 0.40  # cosine similarity below this is not "similar"; tune against real tickets
LIMIT = 5
REPLY_CHARS = 600
DONE = ("resolved", "closed")


def ticket_text(title: str, description: str, triage: dict[str, Any] | None) -> str:
    summary = (triage or {}).get("summary") or ""
    parts = [title.strip(), summary.strip(), description.strip()[:2000]]
    return mask_pii("\n".join(p for p in parts if p))


def _vector_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def embed_pending(limit: int = BATCH, *, backfill: bool = False) -> int:
    """Embed up to ``limit`` tickets that have no embedding yet. Returns how many were stored."""
    if not llm.available():
        return 0
    now = utcnow()
    with session_for(SYSTEM) as db:
        rows = db.execute(
            text(
                """
                SELECT id, title, description, triage FROM tickets
                WHERE embedding IS NULL AND reading_since IS NULL
                  AND (embed_tried_at IS NULL OR embed_tried_at < :retry)
                  AND (:backfill OR created_at >= :since)
                ORDER BY id DESC LIMIT :n
                FOR UPDATE SKIP LOCKED
                """
            ),
            {"retry": now - RETRY_AFTER, "since": now - NEW_WINDOW, "backfill": backfill, "n": limit},
        ).all()
        if not rows:
            return 0
        ids = [r.id for r in rows]
        db.execute(text("UPDATE tickets SET embed_tried_at = :now WHERE id = ANY(:ids)"), {"now": now, "ids": ids})
        db.commit()
    texts = [ticket_text(r.title, r.description, r.triage) for r in rows]
    vectors = llm.embed(texts)  # no transaction open while the provider works
    if vectors is None:
        return 0
    with session_for(SYSTEM) as db:
        for ticket_id, v in zip(ids, vectors, strict=True):
            db.execute(
                text("UPDATE tickets SET embedding = CAST(:v AS vector) WHERE id = :id"),
                {"v": _vector_literal(v), "id": ticket_id},
            )
        db.commit()
    return len(ids)


def _last_staff_replies(db: Session, ticket_ids: list[int]) -> dict[int, dict[str, Any]]:
    if not ticket_ids:
        return {}
    rows = db.execute(
        text(
            """
            SELECT DISTINCT ON (c.ticket_id) c.ticket_id, c.author_label, c.body, c.created_at
            FROM comments c JOIN users u ON u.id = c.author_id
            WHERE c.ticket_id = ANY(:ids) AND c.visibility = 'external' AND u.role = ANY(:staff)
            ORDER BY c.ticket_id, c.created_at DESC
            """
        ),
        {"ids": ticket_ids, "staff": list(STAFF_ROLES)},
    ).all()
    return {
        r.ticket_id: {"author_label": r.author_label, "body": r.body[:REPLY_CHARS], "at": r.created_at, "cut": len(r.body) > REPLY_CHARS}
        for r in rows
    }


def find(db: Session, ticket_id: int) -> dict[str, Any]:
    """Up to five resolved tickets like this one, with how each was matched and the last staff reply."""
    by_meaning = db.execute(
        text(
            """
            SELECT t.id, 1 - (t.embedding <=> s.embedding) AS score
            FROM tickets s JOIN tickets t ON t.id <> s.id
            WHERE s.id = :id AND s.embedding IS NOT NULL AND t.embedding IS NOT NULL
              AND t.status = ANY(:done)
            ORDER BY t.embedding <=> s.embedding
            LIMIT :n
            """
        ),
        {"id": ticket_id, "done": list(DONE), "n": LIMIT},
    ).all()
    has_vector = db.scalar(text("SELECT embedding IS NOT NULL FROM tickets WHERE id = :id"), {"id": ticket_id})
    if has_vector:
        method = "meaning"
        scored: list[tuple[Any, float | None]] = [(r.id, float(r.score)) for r in by_meaning if r.score >= MIN_SCORE]
    else:
        method = "rules"
        rows = db.execute(
            text(
                """
                SELECT t.id FROM tickets s JOIN tickets t ON t.id <> s.id
                WHERE s.id = :id AND s.intent IS NOT NULL AND t.intent = s.intent
                  AND t.status = ANY(:done)
                  AND ((s.hotel_name IS NOT NULL AND t.hotel_name = s.hotel_name)
                    OR (s.supplier_name IS NOT NULL AND t.supplier_name = s.supplier_name))
                ORDER BY t.resolved_at DESC NULLS LAST, t.id DESC
                LIMIT :n
                """
            ),
            {"id": ticket_id, "done": list(DONE), "n": LIMIT},
        ).all()
        scored = [(r.id, None) for r in rows]
    ids = [i for i, _ in scored]
    info = {
        r.id: r
        for r in db.execute(
            text(
                """
                SELECT t.id, t.title, t.intent, t.hotel_name, t.supplier_name, t.status, t.resolved_at, a.name AS agency
                FROM tickets t JOIN agencies a ON a.id = t.agency_id WHERE t.id = ANY(:ids)
                """
            ),
            {"ids": ids},
        ).all()
    } if ids else {}
    replies = _last_staff_replies(db, ids)
    items = [
        {
            "id": i, "title": info[i].title, "intent": info[i].intent,
            "intent_label": INTENTS.get(info[i].intent) if info[i].intent else None, "hotel": info[i].hotel_name,
            "supplier": info[i].supplier_name, "agency": info[i].agency, "status": info[i].status,
            "resolved_at": info[i].resolved_at, "score": None if s is None else round(s, 3),
            "last_reply": replies.get(i),
        }
        for i, s in scored
        if i in info
    ]
    return {"method": method, "items": items}


def best_reply(db: Session, ticket_id: int) -> str | None:
    """The last staff reply on the closest similar ticket, for reply drafts. None if there is none."""
    for item in find(db, ticket_id)["items"]:
        if item["last_reply"]:
            return item["last_reply"]["body"]
    return None


if __name__ == "__main__" and sys.argv[1:] == ["backfill"]:
    logging.basicConfig(level=logging.INFO)
    total = 0
    while n := embed_pending(BATCH, backfill=True):
        total += n
        log.info("embedded %d tickets so far", total)
    log.info("backfill done: %d tickets embedded (failures are retried after %s)", total, RETRY_AFTER)
