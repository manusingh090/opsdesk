"""Promise ledger: what we told the agency we'd do, and by when.

Journey A's real failure was a promise: "it should reach your wallet in 2 working days",
written in a reply and tracked nowhere. SLAs are tracked; promises to agencies were not.

When staff reply to an agency, OpsDesk reads the reply for time commitments ("within
2 working days", "in 3 hours", "by tomorrow", "by Friday", "by 15 Dec", "by end of day")
in a sentence that commits to something ("will", "should", "expect", "update"...). Each
becomes a promise with a due time in the agency's own time zone. Working days skip
weekends and the region's holidays (the SLA calendar).

- The owner is alerted when a promise is close to due.
- At due time it is "kept" if someone went back to the agency since (a later reply),
  otherwise "broken", which alerts the owner and is written on the timeline.
- Agents can mark one kept or withdraw it. The handover brief and the Promises page show
  what is due, and each agent's kept rate.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Comment, Holiday, Promise, Ticket
from app.db.session import SYSTEM, session_for, utcnow
from app.platform import alerts
from app.tickets.calendar import REGION_TZ
from app.tickets.timeline import add_event

END_OF_DAY = time(18, 0)
MAX_PER_REPLY = 2
DUE_SOON_MIN = timedelta(hours=1)
DUE_SOON_SHARE = 0.2

_NUM = {"one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10,
        "twenty-four": 24, "forty-eight": 48}
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_COMMIT = re.compile(
    r"\b(will|should|shall|expect|expected|aim|promise|get back|revert|update|confirm|credit|refund|process|send|share|"
    r"reach|arrange|resolve|fix|reply|respond|let you know|'ll)\b", re.I)
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")
_N = r"(\d{1,3}|one|two|three|four|five|six|seven|ten|twenty-four|forty-eight|an?)"
_RULES = [
    ("span", re.compile(rf"\b(?:within|in)\s+(?:the\s+next\s+)?{_N}\s+(working\s+|business\s+)?(hours?|hrs?|days?)\b", re.I)),
    ("hour", re.compile(r"\bwithin\s+(?:the|an)\s+hour\b", re.I)),
    ("eod", re.compile(r"\b(?:by\s+(?:the\s+)?end\s+of\s+(?:the\s+)?(?:business\s+)?day|by\s+eod|by\s+today|later\s+today|by\s+tonight)\b", re.I)),
    ("tomorrow", re.compile(r"\bby\s+tomorrow\b", re.I)),
    ("weekday", re.compile(r"\bby\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)),
    ("date", re.compile(r"\bby\s+(?:(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+(\d{1,2}))\b", re.I)),
]


@dataclass(frozen=True)
class Found:
    phrase: str
    sentence: str
    due_at: datetime


def _n(s: str) -> int:
    return int(s) if s.isdigit() else _NUM.get(s.lower(), 1)


def _working_day_end(start_local: datetime, days: int, holidays: set[date]) -> datetime:
    d, added = start_local.date(), 0
    while added < days:
        d += timedelta(days=1)
        if d.weekday() < 5 and d not in holidays:
            added += 1
    return datetime.combine(d, END_OF_DAY, tzinfo=start_local.tzinfo)


def find(text: str, now: datetime, tz: str = "UTC", holidays: set[date] | None = None) -> list[Found]:
    """Time commitments in ``text``, with their due time. Pure."""
    zone = ZoneInfo(tz)
    local = now.astimezone(zone)
    hol = holidays or set()
    out: list[Found] = []
    for sentence in (m.group(0).strip() for m in _SENTENCE.finditer(text or "")):
        if not sentence or not _COMMIT.search(sentence):
            continue
        for kind, rx in _RULES:
            m = rx.search(sentence)
            if not m:
                continue
            due: datetime | None = None
            if kind == "span":
                n, working, unit = _n(m.group(1)), bool(m.group(2)), m.group(3).lower()
                if unit.startswith("h"):
                    due = now + timedelta(hours=n)
                elif working:
                    due = _working_day_end(local, n, hol)
                else:
                    due = datetime.combine(local.date() + timedelta(days=n), END_OF_DAY, tzinfo=zone)
            elif kind == "hour":
                due = now + timedelta(hours=1)
            elif kind == "eod":
                due = datetime.combine(local.date(), END_OF_DAY, tzinfo=zone)
                if due <= now:
                    due = now + timedelta(hours=2)
            elif kind == "tomorrow":
                due = datetime.combine(local.date() + timedelta(days=1), END_OF_DAY, tzinfo=zone)
            elif kind == "weekday":
                ahead = (_WEEKDAYS.index(m.group(1).lower()) - local.weekday()) % 7 or 7
                due = datetime.combine(local.date() + timedelta(days=ahead), END_OF_DAY, tzinfo=zone)
            elif kind == "date":
                day = int(m.group(1) or m.group(4))
                month = _MONTHS[(m.group(2) or m.group(3)).lower()[:3]]
                try:
                    d = date(local.year, month, day)
                except ValueError:
                    continue
                if d < local.date():
                    d = date(local.year + 1, month, day)
                due = datetime.combine(d, END_OF_DAY, tzinfo=zone)
            if due is not None and due > now:
                out.append(Found(m.group(0), sentence[:300], due.astimezone(ZoneInfo("UTC"))))
                break  # one promise per sentence
        if len(out) >= MAX_PER_REPLY:
            break
    return out


def _holidays(db: Session, region: str, now: datetime) -> set[date]:
    return set(db.scalars(select(Holiday.day).where(Holiday.region == region, Holiday.day >= now.date(),
                                                    Holiday.day <= (now + timedelta(days=60)).date())))


def capture(db: Session, t: Ticket, c: Comment, now: datetime | None = None) -> list[Promise]:
    """Record the promises in a staff reply to the agency."""
    if c.visibility != "external":
        return []
    now = now or c.created_at or utcnow()
    tz = REGION_TZ.get(t.region, "UTC")
    made = []
    with db.no_autoflush:
        hol = _holidays(db, t.region, now)
    for f in find(c.body, now, tz, hol):
        p = Promise(ticket_id=t.id, agency_id=t.agency_id, comment_id=c.id, owner_id=t.assignee_id or c.author_id,
                    made_by_label=c.author_label, phrase=f.phrase, sentence=f.sentence, due_at=f.due_at,
                    status="open", created_at=now)
        db.add(p)
        made.append(p)
        add_event(db, t, "promise", f"Promise to the agency: “{f.phrase}”, due {f.due_at:%d %b %H:%M} UTC",
                  actor_label=c.author_label, actor_id=c.author_id, at=now)
    return made


def due_soon(p: Promise, now: datetime) -> bool:
    window = p.due_at - p.created_at
    return p.status == "open" and now < p.due_at and p.due_at - now <= max(DUE_SOON_MIN, window * DUE_SOON_SHARE)


def _followed_up(db: Session, p: Promise) -> bool:
    """Someone went back to the agency after the promise and before it was due."""
    return db.scalar(
        select(Comment.id).where(
            Comment.ticket_id == p.ticket_id, Comment.visibility == "external", Comment.id != p.comment_id,
            Comment.created_at > p.created_at, Comment.created_at <= p.due_at, Comment.author_id.is_not(None),
        ).limit(1)
    ) is not None


def settle(db: Session, p: Promise, now: datetime) -> str | None:
    """Close a promise that has reached its due time. Returns the new status, or None if still open."""
    if p.status != "open" or now < p.due_at:
        return None
    t = db.get_one(Ticket, p.ticket_id)
    if _followed_up(db, p):
        p.status, p.closed_at = "kept", now
        add_event(db, t, "promise", f"Promise kept: the agency was updated before “{p.phrase}” ran out", actor_label="Promise ledger")
        return "kept"
    p.status, p.closed_at = "broken", now
    add_event(db, t, "promise", f"Promise broken: “{p.phrase}” passed with no update to the agency", actor_label="Promise ledger")
    alerts.alert(db, user_id=p.owner_id, ticket=t, kind="promise_broken",
                 text_=f"Promise broken: “{p.phrase}” ({alerts.snippet(p.sentence)})", actor_label="Promise ledger",
                 dedupe_key=f"promise_broken:{p.id}")
    return "broken"


def sweep(now: datetime | None = None) -> dict[str, int]:
    """Worker: warn before a promise is due, settle the ones that are."""
    now = now or utcnow()
    counts = {"warned": 0, "kept": 0, "broken": 0}
    with session_for(SYSTEM) as db:
        ids = list(db.scalars(select(Promise.id).where(Promise.status == "open").order_by(Promise.id)))
        db.rollback()
        # One promise per transaction: an alert locks its owner's user row (foreign key), and routing
        # locks every agent row in id order, so a long transaction alerting several owners can deadlock.
        for pid in ids:
            p = db.scalar(select(Promise).where(Promise.id == pid, Promise.status == "open").with_for_update(skip_locked=True))
            if p is None:
                continue
            if now >= p.due_at:
                res = settle(db, p, now)
                if res:
                    counts[res] += 1
            elif due_soon(p, now) and p.warned_at is None:
                t = db.get_one(Ticket, p.ticket_id)
                left = int((p.due_at - now).total_seconds() // 60)
                when = f"{left // 60}h {left % 60:02d}m" if left >= 60 else f"{left} min"
                if not _followed_up(db, p):
                    alerts.alert(db, user_id=p.owner_id, ticket=t, kind="promise_due",
                                 text_=f"Promise due in {when}: “{p.phrase}”. Update the agency.",
                                 actor_label="Promise ledger", dedupe_key=f"promise_due:{p.id}")
                    counts["warned"] += 1
                p.warned_at = now
            db.commit()
    return counts


def out(p: Promise, now: datetime) -> dict:
    return {
        "id": p.id, "ticket_id": p.ticket_id, "phrase": p.phrase, "sentence": p.sentence, "due_at": p.due_at,
        "status": p.status, "made_by": p.made_by_label, "created_at": p.created_at, "closed_at": p.closed_at,
        "due_soon": due_soon(p, now), "overdue": p.status == "open" and now >= p.due_at,
    }
