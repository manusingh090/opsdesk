"""Holiday calendars (USP #12): P3 and P4 targets skip a region's public holidays.

A holiday is a whole day in the region's own time zone. The lead keeps the calendar on
the SLA calendar page; adding or removing a day recalculates the open P3 and P4 tickets
of that region straight away. P1 and P2 tickets, and every travel anchor (check-in,
LCD), are never moved by a holiday.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Holiday

REGION_TZ = {"ME": "Asia/Dubai", "IN": "Asia/Kolkata", "EU": "Europe/London", "APAC": "Asia/Singapore", "AM": "America/New_York"}
LOOKAHEAD = timedelta(days=30)


def window(region: str, day: date) -> tuple[datetime, datetime]:
    """The holiday's start and end in UTC (local midnight to midnight)."""
    tz = ZoneInfo(REGION_TZ.get(region, "UTC"))
    start = datetime.combine(day, time(0), tzinfo=tz)
    return start.astimezone(ZoneInfo("UTC")), (start + timedelta(days=1)).astimezone(ZoneInfo("UTC"))


def windows(db: Session, region: str, start: datetime, end: datetime | None = None) -> list[tuple[datetime, datetime, str]]:
    end = end or start + LOOKAHEAD
    rows = db.scalars(
        select(Holiday).where(Holiday.region == region, Holiday.day >= (start - timedelta(days=1)).date(),
                              Holiday.day <= (end + timedelta(days=1)).date()).order_by(Holiday.day)
    ).all()
    return [(*window(region, h.day), h.name) for h in rows]


def defaults(year: int) -> list[tuple[str, date, str]]:
    """A starting calendar per region for ``year`` and the next (the lead edits it)."""
    out: list[tuple[str, date, str]] = []
    for y in (year, year + 1):
        out += [(r, date(y, 1, 1), "New Year's Day") for r in REGION_TZ]
        out += [(r, date(y, 12, 25), "Christmas Day") for r in ("IN", "EU", "APAC", "AM")]
        out += [("EU", date(y, 12, 26), "Boxing Day"), ("ME", date(y, 12, 2), "UAE National Day"),
                ("ME", date(y, 12, 3), "UAE National Day"), ("IN", date(y, 1, 26), "Republic Day"),
                ("IN", date(y, 8, 15), "Independence Day"), ("IN", date(y, 10, 2), "Gandhi Jayanti"),
                ("APAC", date(y, 8, 9), "National Day"), ("AM", date(y, 7, 4), "Independence Day")]
    return out
