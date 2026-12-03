"""Local dates and times. A food day starts at the owner's midnight, not at UTC's.

The Worker's Python may have no time zone database, so the common North American zones
are worked out here from their rules (standard offset, and daylight time from the second
Sunday in March to the first Sunday in November, at 2 am local).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

# Standard offset from UTC in hours, and whether the zone keeps daylight time.
ZONES: dict[str, tuple[float, bool]] = {
    "America/St_Johns": (-3.5, True),
    "America/Halifax": (-4, True),
    "America/Toronto": (-5, True),
    "America/New_York": (-5, True),
    "America/Winnipeg": (-6, True),
    "America/Chicago": (-6, True),
    "America/Regina": (-6, False),
    "America/Edmonton": (-7, True),
    "America/Denver": (-7, True),
    "America/Phoenix": (-7, False),
    "America/Vancouver": (-8, True),
    "America/Los_Angeles": (-8, True),
    "Europe/Istanbul": (3, False),
    "UTC": (0, False),
}
ALIASES = {
    "eastern": "America/Toronto",
    "toronto": "America/Toronto",
    "waterloo": "America/Toronto",
    "ottawa": "America/Toronto",
    "montreal": "America/Toronto",
    "new york": "America/New_York",
    "central": "America/Winnipeg",
    "winnipeg": "America/Winnipeg",
    "mountain": "America/Edmonton",
    "calgary": "America/Edmonton",
    "edmonton": "America/Edmonton",
    "pacific": "America/Vancouver",
    "vancouver": "America/Vancouver",
    "atlantic": "America/Halifax",
    "halifax": "America/Halifax",
    "newfoundland": "America/St_Johns",
    "istanbul": "Europe/Istanbul",
    "ankara": "Europe/Istanbul",
    "izmir": "Europe/Istanbul",
    "turkey": "Europe/Istanbul",
    "türkiye": "Europe/Istanbul",
    "utc": "UTC",
}
DEFAULT_ZONE = "America/Toronto"


def zone_name(text: str | None) -> str:
    """'Calgary' -> 'America/Edmonton'. Unknown names fall back to the default."""
    if not text:
        return DEFAULT_ZONE
    if text in ZONES:
        return text
    # "İstanbul" in lower case keeps the dot as a separate character.
    return ALIASES.get(text.strip().lower().replace("i\u0307", "i"), DEFAULT_ZONE)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(weeks=n - 1)


def utc_offset(zone: str, at_utc: datetime) -> timedelta:
    standard, keeps_dst = ZONES[zone_name(zone)]
    offset = timedelta(hours=standard)
    if not keeps_dst:
        return offset
    year = at_utc.year
    # 2 am local standard time on the day daylight time starts; 2 am local daylight time when it ends.
    starts = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time(), timezone.utc) + timedelta(hours=2) - offset
    ends = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time(), timezone.utc) + timedelta(hours=1) - offset
    if starts <= at_utc < ends:
        return offset + timedelta(hours=1)
    return offset


def local_now(zone: str | None = None, now_utc: datetime | None = None) -> datetime:
    """The owner's wall-clock time, without a tzinfo attached."""
    now_utc = now_utc or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    return (now_utc + utc_offset(zone or DEFAULT_ZONE, now_utc)).replace(tzinfo=None)


def today(zone: str | None = None, now_utc: datetime | None = None) -> date:
    return local_now(zone, now_utc).date()


def week_start(day: date) -> date:
    """Weeks run Monday to Sunday."""
    return day - timedelta(days=day.weekday())


def parse_day(text: str | None, zone: str | None = None, now_utc: datetime | None = None) -> date:
    """'2026-11-25', 'today', 'yesterday' or nothing (today)."""
    current = today(zone, now_utc)
    if not text:
        return current
    lowered = text.strip().lower()
    if lowered == "today":
        return current
    if lowered == "yesterday":
        return current - timedelta(days=1)
    return date.fromisoformat(text.strip()[:10])
