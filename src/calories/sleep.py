"""Nights: when the owner fell asleep and woke up, how long that is, and how it felt.

A night belongs to the day they woke up, however late they went to bed.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

CLOCK = re.compile(r"^\s*(\d{1,2})(?:[:.](\d{2}))?\s*(?:([ap])\.?m\.?)?\s*$", re.I)
LONGEST = 16  # hours: past this, one of the two times was misheard


def clock(text: Any) -> str:
    """'1', '01:00', '11:30 pm' -> 'HH:MM'. ValueError when it isn't a time."""
    match = CLOCK.match(str(text))
    if not match:
        raise ValueError(f"{text} isn't a time; give it as HH:MM")
    hour, minute = int(match[1]), int(match[2] or 0)
    if match[3]:
        if not 1 <= hour <= 12:
            raise ValueError(f"{text} isn't a time; give it as HH:MM")
        hour = hour % 12 + (12 if match[3].lower() == "p" else 0)
    if hour > 23 or minute > 59:
        raise ValueError(f"{text} isn't a time; give it as HH:MM")
    return f"{hour:02d}:{minute:02d}"


def clock_or(text: Any) -> str | None:
    """A time of day as HH:MM, or None for nothing and for what isn't one."""
    words = {"noon": "12:00", "midday": "12:00", "midnight": "00:00"}
    try:
        return clock(words.get(str(text).strip().lower(), text)) if text else None
    except ValueError:
        return None


def is_past(text: Any, now: datetime) -> bool:
    """Whether a time given for waking up is one today that has been. False when it isn't a time."""
    try:
        return clock(text) <= now.strftime("%H:%M")
    except ValueError:
        return False


def span(asleep: str, awake: str) -> float:
    """Hours from one clock time to the next: '23:30' to '07:00' is 7.5."""
    minutes = [int(t[:2]) * 60 + int(t[3:5]) for t in (asleep, awake)]
    return (minutes[1] - minutes[0]) % (24 * 60) / 60


def merge(before: dict[str, Any] | None, said: dict[str, Any]) -> dict[str, Any]:
    """The night after what was just said about it; what wasn't mentioned stays as it was.
    ValueError, in words to pass on, when it doesn't add up."""
    night = {key: (before or {}).get(key) for key in ("asleep", "awake", "hours", "feel", "note")}
    said = {key: value for key, value in said.items() if value is not None}
    for key in ("asleep", "awake"):
        if key in said:
            night[key] = clock(said[key])
    if "note" in said:
        night["note"] = str(said["note"]).strip() or None
    if "feel" in said:
        if not 1 <= float(said["feel"]) <= 5:
            raise ValueError("how it felt goes from 1 (awful) to 5 (great)")
        night["feel"] = int(round(float(said["feel"])))
    between = span(night["asleep"], night["awake"]) if night["asleep"] and night["awake"] else None
    if "hours" in said:
        night["hours"] = float(said["hours"])  # can be less than the time in bed: awake for a while
        if between is not None and night["hours"] > between + 0.01:
            if "asleep" in said or "awake" in said:
                raise ValueError(f"{hours_text(night['hours'])} is longer than {night['asleep']} to {night['awake']}")
            night["asleep"] = night["awake"] = None  # the earlier times were wrong
    elif between is not None and ("asleep" in said or "awake" in said):
        night["hours"] = between
    if not night["hours"]:
        raise ValueError("say when they fell asleep and woke up, or how many hours they slept")
    if not 0 < night["hours"] <= LONGEST:
        raise ValueError(f"that comes to {hours_text(night['hours'])}; check the two times")
    night["hours"] = round(night["hours"], 2)
    return night


def middle(times: list[str]) -> str | None:
    """The usual clock time of several, counted from noon, so that 23:30 and 00:30 come to midnight."""
    if not times:
        return None
    minutes = [(int(t[:2]) * 60 + int(t[3:5]) - 720) % 1440 for t in times]
    usual = round(sum(minutes) / len(minutes) / 5) * 5 + 720
    return f"{usual // 60 % 24:02d}:{usual % 60:02d}"


def overview(nights: list[dict[str, Any]], today: date, start: date) -> dict[str, Any]:
    """For the page: last night, every night since `start`, and this week and last week on average."""
    monday = today - timedelta(days=today.weekday())

    def week(first: date) -> dict[str, Any]:
        own = [n for n in nights if first.isoformat() <= n["date"] < (first + timedelta(days=7)).isoformat()]
        felt = [n["feel"] for n in own if n["feel"]]
        return {
            "nights": len(own), "hours": round(sum(n["hours"] for n in own) / len(own), 2) if own else None,
            "feel": round(sum(felt) / len(felt), 1) if felt else None,
            "asleep": middle([n["asleep"] for n in own if n["asleep"]]), "awake": middle([n["awake"] for n in own if n["awake"]]),
        }

    shown = [{key: n[key] for key in ("date", "asleep", "awake", "hours", "feel")} for n in nights if n["date"] >= start.isoformat()]
    return {
        "last": next((n for n in reversed(shown) if n["date"] == today.isoformat()), None), "nights": shown,
        "week": week(monday), "last_week": week(monday - timedelta(days=7)),
    }


def hours_text(hours: float) -> str:
    """7.5 -> '7 h 30 min'"""
    minutes = round(hours * 60)
    return f"{minutes // 60} h" + (f" {minutes % 60} min" if minutes % 60 else "")


def night_text(night: dict[str, Any]) -> str:
    text = hours_text(night["hours"])
    if night.get("asleep") and night.get("awake"):
        text += f" ({night['asleep']} to {night['awake']})"
    if night.get("feel"):
        text += f", felt {night['feel']} of 5"
    return text
