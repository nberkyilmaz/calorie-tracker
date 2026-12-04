"""One gym session a day: what it is called, what is written in it, and how long it took.

Sets are rows of their own (`lifts`). The day's gym workout is written from them, so a set
added, changed or taken out later shows in its name and its details.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from . import lifts
from .sleep import clock, hours_text, span
from .store import Statement, Store

Row = dict[str, Any]

LIVE_GAP = 90  # minutes: a set logged later than this after the last one is not part of the same hour at the gym
LONGEST = 6 * 60
# What the other names people give a session already take in.
_TAKES_IN = {
    "Full": {"push", "pull", "legs", "shoulders"}, "Upper": {"push", "pull", "shoulders"}, "Lower": {"legs"},
    "Arms": {"push", "pull"}, "Back": {"pull"}, "Chest": {"push"},
}
_ONLY_DAYS = re.compile(r"gym\W*(?:(?:push|pull|legs?|shoulders?|day|and|itis|cekis|bacak|omuz|gunu|ve)\W*)+", re.I)


# --- the rows ----------------------------------------------------------------------------


async def on(store: Store, day: str) -> tuple[Row | None, list[Row]]:
    """The day's gym workout, or None, and every set ever logged under the day, removed ones too."""
    gym, sets = await store.many([
        ("SELECT * FROM workouts WHERE date = ? AND deleted_at IS NULL AND summary LIKE 'Gym%' ORDER BY id LIMIT 1", (day,)),
        ("SELECT * FROM lifts WHERE date = ? ORDER BY id", (day,)),
    ])
    return (gym[0] if gym else None), sets


def kept(sets: list[Row]) -> list[Row]:
    return [row for row in sets if not row.get("deleted_at")]


# --- its name ----------------------------------------------------------------------------


def listed(words: list[str]) -> str:
    """'push, pull and legs'"""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _is_list(part: str, sets: list[Row]) -> bool:
    """Whether a name is only the exercises again ('Gym: bench press, dip'), which the sets say themselves."""
    text = lifts.plain(re.sub(r"^\s*gym\s*:?", "", part, flags=re.I))
    if not text.strip():
        return False
    for name in sorted({lifts.plain(row["exercise"]) for row in sets}, key=len, reverse=True):
        text = text.replace(name, " ")
    return not lifts.without_exercises(text).replace("and", "").strip(" ,;&()")


def named(said: str | None, sets: list[Row]) -> str:
    """The session's name: what the owner called it, with what they trained and didn't mention."""
    groups = lifts.trained(sets)
    parts = [part.strip() for part in (said or "").split(";") if part.strip()]
    at = next((i for i, part in enumerate(parts) if part.lower().startswith("gym")), None)
    if at is None:
        own = "Gym"
    else:
        own = "Gym" if sets and _is_list(parts[at], sets) else parts[at]
    if own.strip(" :").lower() == "gym":
        names = list(dict.fromkeys(row["exercise"] for row in sets))
        own = "Gym: " + (listed(groups) if groups else ", ".join(names)) if names else "Gym"
    else:
        covered = lifts.days_named(own)
        for label in lifts.other_names(own):
            covered |= _TAKES_IN.get(label, set())
        missing = [group for group in groups if group not in covered and group != "arms"]
        if missing and not covered:
            own += f" ({listed(missing)})"
        elif missing and _ONLY_DAYS.fullmatch(lifts.plain(own)):
            own = "Gym: " + listed([day for day in lifts.DAYS if day in covered] + missing)
        elif missing:
            own += f", plus {listed(missing)}"
    if at is None:
        return "; ".join([own, *parts])
    return "; ".join([*parts[:at], own, *parts[at + 1:]])


def said(workout: Row, sets: list[Row]) -> str:
    """What the owner called it. A row from before that was kept has only its name, which may have been
    the list of its first exercises."""
    if workout.get("said") is not None:
        return workout["said"]
    return "" if _is_list(workout["summary"], sets) else workout["summary"]


def joined(before: str, now: str) -> str:
    """Two names for one session: the later one, with the walk that only the first one had."""
    if not before or not now:
        return now or before
    parts = [part.strip() for part in now.split(";")]
    if [part.strip(" :").lower() for part in parts] == ["gym"]:
        return before
    return "; ".join([*parts, *(p for p in (p.strip() for p in before.split(";")) if not p.lower().startswith("gym") and p not in parts)])


def repeated(new: list[Row], before: list[Row]) -> list[Row]:
    """The sets that are logged already. One more set like the last is how people log at the gym, so only a
    line of several sets counts as a repeat, or a whole list of them that is all there already."""
    def key(row: Row) -> tuple:
        return row["exercise"], int(row["reps"]), round(float(row["weight_lb"]), 1)

    have: Counter[tuple] = Counter()
    for row in before:
        have[key(row)] += int(row["sets"])
    there = [row for row in new if have[key(row)] >= row["sets"]]
    return there if len(new) > 1 and len(there) == len(new) else [row for row in there if row["sets"] > 1]


# --- its details -------------------------------------------------------------------------


def _line(row: Row, unit: str) -> str:
    return lifts.set_line(row["exercise"], int(row["sets"]), int(row["reps"]), row["weight_lb"], unit)


def told(details: str | None, known: list[Row]) -> list[str]:
    """The lines the owner told. The others only repeat sets (`known`), in the unit of the day they were written."""
    written = {_line(row, unit) for row in known for unit in ("lb", "kg")}
    return [
        line for line in (details or "").split("\n")
        if line.strip() and not (line.startswith("Gym: ") and set(line[len("Gym: "):].split("; ")) <= written)
    ]


def rewritten(workout: Row, sets: list[Row], known: list[Row], unit: str) -> Row:
    """The workout as its sets now are. `known`: every set that may be written in its details."""
    own = said(workout, known)
    lines = told(workout.get("details"), known)
    if sets:
        lines.append("Gym: " + "; ".join(_line(row, unit) for row in sets))
    return {**workout, "said": own, "summary": named(own, sets), "details": "\n".join(lines) or None}


def is_empty(workout: Row) -> bool:
    """Nothing left: the last set was taken out of a session nobody said anything about."""
    return not workout["said"] and not workout.get("details")


FIELDS = ("date", "summary", "details", "said", "kcal_estimate", "started", "ended", "minutes", "timing")


def save(workout: Row) -> Statement:
    if workout.get("id"):
        return f"UPDATE workouts SET {', '.join(f'{f} = ?' for f in FIELDS)} WHERE id = ?", (*(workout.get(f) for f in FIELDS), workout["id"])
    return (
        f"INSERT INTO workouts ({', '.join(FIELDS)}, source) VALUES ({', '.join('?' for _ in FIELDS)}, 'voice')",
        tuple(workout.get(f) for f in FIELDS),
    )


# --- when it was and how long it took -----------------------------------------------------


def _minutes(start: str, end: str) -> int:
    return round(span(start, end) * 60)


def _later(start: str, minutes: int) -> str:
    total = (int(start[:2]) * 60 + int(start[3:5]) + minutes) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def times_said(before: Row, start: Any = None, end: Any = None, minutes: float | None = None) -> Row:
    """The workout with the times just said. ValueError, in words to pass on, when they don't add up."""
    if start is None and end is None and minutes is None:
        return before
    fixed = before.get("timing") == "said"
    started = clock(start) if start is not None else before.get("started")
    ended = clock(end) if end is not None else before.get("ended")
    length = int(round(minutes)) if minutes is not None else before.get("minutes") if fixed else None
    if start is None and end is None and not fixed and not before.get("minutes"):
        started = ended = None  # told all at once, afterwards: when it was logged isn't when it was
    if minutes is not None or length and not (started and ended):  # the length was said, one of the times follows
        if end is not None and start is None:
            started = _later(ended, -length)
        elif end is None and started:
            ended = _later(started, length)
        elif end is None:
            ended = None
    elif started and ended:
        length = _minutes(started, ended)
    if length is not None and not 0 < length <= LONGEST:
        raise ValueError(f"that comes to {hours_text(length / 60)}; check the times")
    # With only the start said, the sets still say when it ended.
    return {**before, "started": started, "ended": ended, "minutes": length, "timing": "said" if fixed or end is not None or minutes is not None else "logged"}


def times_logged(before: Row, now: str, sets_before: int) -> Row:
    """The same from when the sets are logged, for a session nobody gave times for."""
    if before.get("timing") == "said":
        return before
    if not before.get("started"):
        if sets_before:  # they were logged without a time; the first of them isn't now
            return before
        return {**before, "started": now, "ended": now, "minutes": None, "timing": "logged"}
    last = before.get("ended") or before["started"]
    if _minutes(last, now) > LIVE_GAP:
        return before
    length = _minutes(before["started"], now)
    return {**before, "ended": now, "minutes": length if length >= 10 else None, "timing": "logged"}


def times_joined(earlier: Row, later: Row) -> Row:
    """The times of one session that was logged as two, on either side of midnight. Otherwise of the one that has them."""
    keys = ("started", "ended", "minutes", "timing")
    for one, other in ((earlier, later), (later, earlier)):
        if one.get("timing") == "said" or not other.get("started"):
            return {key: one.get(key) for key in keys}
    if not earlier.get("started"):
        return {key: later.get(key) for key in keys}
    last = earlier.get("ended") or earlier["started"]
    if _minutes(last, later["started"]) > LIVE_GAP:
        return {key: earlier.get(key) for key in keys}
    ended = later.get("ended") or later["started"]
    length = _minutes(earlier["started"], ended)
    return {"started": earlier["started"], "ended": ended, "minutes": length if length >= 10 else None, "timing": "logged"}


def length_text(workout: Row) -> str:
    """'1 h 10 min (18:00 to 19:10)', or '' without a length."""
    if not workout.get("minutes"):
        return f"from {workout['started']}" if workout.get("started") and not workout.get("ended") else ""
    text = hours_text(workout["minutes"] / 60).removeprefix("0 h ")
    if workout.get("started") and workout.get("ended"):
        text += f" ({workout['started']} to {workout['ended']}"
        text += ", going by when the sets were logged)" if workout.get("timing") == "logged" else ")"
    return text
