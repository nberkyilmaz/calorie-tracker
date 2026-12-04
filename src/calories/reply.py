"""What every operation answers with, and the days in it as they are said."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any


@dataclass
class Reply:
    """A short text meant to be read aloud, and the same answer as data."""

    text: str
    data: dict[str, Any] = field(default_factory=dict)
    error: bool = False


def short_day(day: date | str) -> str:
    day = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{day:%b} {day.day}"


def day_name(day: date, today: date) -> str:
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    return f"{day:%a} {short_day(day)}"


def days_ago(day: date | str, today: date) -> str:
    ago = (today - (date.fromisoformat(day) if isinstance(day, str) else day)).days
    return "today" if ago == 0 else "yesterday" if ago == 1 else f"{ago} days ago"
