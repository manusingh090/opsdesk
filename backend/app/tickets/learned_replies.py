"""Learned replies (Problem 5): templates proposed from the replies agents keep typing that agencies rate well.

Over the last 90 days, every staff reply to an agency on a resolved ticket is reduced to its
shape: booking numbers become {tboh}, hotel names {hotel}, dates [date] and amounts [amount].
Replies with the same shape on the same theme are one candidate. A candidate is proposed
when it was used at least 15 times, at least 8 of its tickets were rated, those ratings
average 4 or more and beat the theme's average by 0.3, and no template on that theme already
says much the same (word overlap under 60%).

The lead approves one as a template (the agency greeting is added, filled from the ticket),
or dismisses it; dismissed shapes are not proposed again. Nothing changes until a person
approves.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.intent_data import INTENTS
from app.db.models import Booking, Comment, LearnedReplyDismissal, ReplyTemplate, Survey, Ticket, User
from app.db.session import utcnow
from app.tickets.templates import FIELD_RE

WINDOW = timedelta(days=90)
MIN_USES, MIN_RATED = 15, 8
MIN_AVG, MIN_LIFT = 4.0, 0.3
MAX_OVERLAP = 0.6
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
TBOH_RE = re.compile(r"\b\d{7}\b")
DATE_RE = re.compile(rf"\b\d{{1,2}} ({MONTHS})\b|\b({MONTHS}) \d{{1,2}}\b")
AMOUNT_RE = re.compile(r"(₹|INR |AED |USD |GBP |SGD |EUR )[\d,]+(\.\d+)?")
GREETING_RE = re.compile(r"^(hello|hi|dear)\b[^,\n]*,\s*", re.I)


def shape(body: str, hotels: list[str]) -> str:
    """The reply with its specifics replaced by placeholders, greeting dropped, spaces collapsed."""
    t = GREETING_RE.sub("", body.strip())
    t = TBOH_RE.sub("{tboh}", t)
    for h in hotels:
        if h and h in t:
            t = t.replace(h, "{hotel}")
    t = AMOUNT_RE.sub("[amount]", t)
    t = DATE_RE.sub("[date]", t)
    return " ".join(t.split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z{}\[\]_]+", FIELD_RE.sub(lambda m: "{" + m.group(1) + "}", text.lower())) if len(w) > 2}


def overlap(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def fingerprint(intent: str | None, text: str) -> str:
    return hashlib.sha1(f"{intent}|{text}".encode(), usedforsecurity=False).hexdigest()[:16]


@dataclass
class Candidate:
    intent: str | None
    text: str
    uses: int = 0
    rated: int = 0
    csat_sum: int = 0
    ticket_ids: list[int] = field(default_factory=list)

    @property
    def avg(self) -> float | None:
        return self.csat_sum / self.rated if self.rated else None


def suggest(
    rows: list[tuple[int, str | None, str, int | None]],
    hotels: list[str],
    templates: list[tuple[str | None, str]],
    dismissed: set[str],
) -> list[dict[str, Any]]:
    """Pure: rows are (ticket id, intent, reply body, csat or None). Returns the proposals, best first."""
    groups: dict[tuple[str | None, str], Candidate] = {}
    theme: dict[str | None, list[int]] = {}
    for tid, intent, body, csat in rows:
        text = shape(body, hotels)
        if len(text) < 30:
            continue
        c = groups.setdefault((intent, text), Candidate(intent, text, ticket_ids=[]))
        c.uses += 1
        if len(c.ticket_ids) < 5:
            c.ticket_ids.append(tid)
        if csat is not None:
            c.rated += 1
            c.csat_sum += csat
            theme.setdefault(intent, []).append(csat)
    out: list[dict[str, Any]] = []
    for c in groups.values():
        fp = fingerprint(c.intent, c.text)
        if fp in dismissed or c.uses < MIN_USES or c.rated < MIN_RATED:
            continue
        ratings = theme.get(c.intent, [])
        base = sum(ratings) / len(ratings) if ratings else 0.0
        if c.avg is None or c.avg < MIN_AVG or c.avg < base + MIN_LIFT:
            continue
        if any(i == c.intent and overlap(c.text, body) >= MAX_OVERLAP for i, body in templates):
            continue
        out.append({
            "fingerprint": fp, "intent": c.intent, "intent_label": INTENTS.get(c.intent or "", "Any theme"),
            "text": c.text, "uses": c.uses, "rated": c.rated, "avg_csat": round(c.avg, 2),
            "theme_avg_csat": round(base, 2), "sample_ticket_ids": c.ticket_ids,
        })
    out.sort(key=lambda x: (-(x["avg_csat"] - x["theme_avg_csat"]), -x["uses"]))
    return out


def proposals(db: Session, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or utcnow()
    staff = select(User.id).where(User.role != "requester")
    rows = db.execute(
        select(Ticket.id, Ticket.intent, Comment.body, Survey.csat)
        .join(Comment, Comment.ticket_id == Ticket.id)
        .outerjoin(Survey, Survey.ticket_id == Ticket.id)
        .where(
            Ticket.status.in_(("resolved", "closed")), Ticket.resolved_at >= now - WINDOW,
            Comment.visibility == "external", Comment.author_id.in_(staff), Comment.source.is_(None),
        )
    ).all()
    hotels = sorted({h for h in db.scalars(select(Booking.hotel_name).distinct()) if h} |
                    {h for h in db.scalars(select(Ticket.hotel_name).where(Ticket.resolved_at >= now - WINDOW).distinct()) if h},
                    key=len, reverse=True)
    templates = [(t.intent, t.body) for t in db.scalars(select(ReplyTemplate).where(ReplyTemplate.active, ReplyTemplate.channel == "agency"))]
    dismissed = set(db.scalars(select(LearnedReplyDismissal.fingerprint)))
    return suggest([(tid, intent, body, csat) for tid, intent, body, csat in rows], hotels, templates, dismissed)


def template_body(text: str) -> str:
    return "Hello {requester},\n\n" + text + "\n\nKind regards,\n{agent}"


def approve(db: Session, fp: str, name: str | None, by_label: str) -> ReplyTemplate:
    found = next((p for p in proposals(db) if p["fingerprint"] == fp), None)
    if found is None:
        raise LookupError("That suggestion is no longer proposed")
    t = ReplyTemplate(
        name=(name or f"{found['intent_label']} (learned)")[:80], body=template_body(found["text"]),
        intent=found["intent"], channel="agency", active=True,
        updated_by_label=f"Learned from {found['uses']} replies · approved by {by_label}"[:200],
    )
    db.add(t)
    db.add(LearnedReplyDismissal(fingerprint=fp, by_label=f"approved by {by_label}"[:200]))  # never proposed again
    return t


def dismiss(db: Session, fp: str, by_label: str) -> None:
    if db.get(LearnedReplyDismissal, fp) is None:
        db.add(LearnedReplyDismissal(fingerprint=fp, by_label=by_label[:200]))
