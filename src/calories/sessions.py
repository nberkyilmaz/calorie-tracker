"""One gym session a day: what it is called, what is written in it, and how long it took.

Sets are rows of their own (`lifts`). The day's gym workout is written from them, so a set
added, changed or taken out later shows in its name and its details.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Callable, Sequence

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


# 'Gym: legs', and 'Walk, 20 min; Gym: legs'.
IS_GYM = "(summary LIKE 'Gym%' OR summary LIKE '%;%Gym%')"


async def on(store: Store, day: str) -> tuple[Row | None, list[Row]]:
    """The day's gym workout, or None, and every set ever logged under the day, removed ones too."""
    gym, sets = await store.many([
        (f"SELECT * FROM workouts WHERE date = ? AND deleted_at IS NULL AND {IS_GYM} ORDER BY id", (day,)),
        ("SELECT * FROM lifts WHERE date = ? ORDER BY id", (day,)),
    ])
    return next((row for row in gym if lifts.gym_parts(row["summary"])), None), sets


async def write(store: Store, day: str, change: Callable[[Row | None, list[Row]], Row], read: tuple[Row | None, list[Row]],
                also: Sequence[Statement] = ()) -> Row:
    """Changes the day's session and writes it, over again when another call wrote it in between: a model can log the sets
    and tell about the workout in the same moment, and each answer has read the row before the other changed it.
    `read`: the row and the sets as they were just read. `also`: statements that go with it, once."""
    for _ in range(6):
        gym, sets = read
        workout = change(gym, sets)
        done = await store.batch([*also, save(workout, gym, guard=True)])
        changes, new_id = done[-1]
        if changes:
            return {**workout, "id": gym["id"] if gym else new_id}
        also = ()
        read = await on(store, day)
    raise RuntimeError("the session of that day kept changing; say it once more")


def kept(sets: list[Row]) -> list[Row]:
    return [row for row in sets if not row.get("deleted_at")]


# --- its name ----------------------------------------------------------------------------


def listed(words: list[str]) -> str:
    """'push, pull and legs'"""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _is_list(part: str, sets: list[Row]) -> bool:
    """Whether a name is only the exercises again ('Gym: bench press, dip'), and the sets have every one of them."""
    text = lifts.plain(re.sub(r"^\s*gym\s*:?", "", part, flags=re.I))
    if not text.strip() or not sets:
        return False
    for name in sorted({lifts.plain(row["exercise"]) for row in sets}, key=len, reverse=True):
        text = text.replace(name, " ")
    there = {exercise.name for row in sets if (exercise := lifts.classify(row["exercise"]))}
    text = lifts.without_exercises(text, frozenset(there))
    return not re.sub(r"\b(?:and|ve)\b", "", text).strip(" ,;&()")


def _is_bare(part: str) -> bool:
    return part.strip(" :").lower() == "gym"


def _split(name: str) -> tuple[str, list[str], int]:
    """The gym part of a name ('Gym' when it has none), the other parts, and where the gym one stood."""
    parts = [part.strip() for part in name.split(";") if part.strip()]
    at = next((i for i, part in enumerate(parts) if part.lower().startswith("gym")), None)
    return ("Gym", parts, 0) if at is None else (parts[at], parts[:at] + parts[at + 1:], at)


def _covered(part: str) -> set[str]:
    """The groups a name takes in already: by name, by another name for them, or by the exercises in it."""
    covered = lifts.days_named(part) | {exercise.day for exercise in lifts.mentioned(part)}
    for label in lifts.other_names(part):
        covered |= _TAKES_IN.get(label, set())
    return covered


def _with(part: str, missing: list[str]) -> str:
    """'Gym: legs' with shoulders -> 'Gym: legs and shoulders'; 'Gym: leg day with Alex' -> 'Gym: leg day with Alex, plus shoulders'."""
    if not missing:
        return part
    if not _covered(part):
        return f"{part} ({listed(missing)})"
    if _ONLY_DAYS.fullmatch(lifts.plain(part)):
        return "Gym: " + listed([day for day in lifts.DAYS if day in lifts.days_named(part)] + missing)
    return f"{part}, plus {listed(missing)}"


def named(said: str | None, sets: list[Row]) -> str:
    """The session's name: what the owner called it, with what they trained and didn't mention."""
    groups = lifts.trained(sets)
    own, others, at = _split(said or "")
    if _is_bare(own) or _is_list(own, sets):
        names = list(dict.fromkeys(row["exercise"] for row in sets))
        own = "Gym: " + (listed(groups) if groups else ", ".join(names)) if names else "Gym"
    else:
        own = _with(own, [group for group in groups if group not in _covered(own) and group != "arms"])
    return "; ".join([*others[:at], own, *others[at:]])


def said(workout: Row, sets: list[Row]) -> str:
    """What the owner called it. A row from before that was kept has only its name, which may have been
    the list of its first exercises."""
    if workout.get("said") is not None:
        return workout["said"]
    return "" if _is_list(workout["summary"], sets) else workout["summary"]


def joined(before: str, now: str) -> tuple[str, str | None]:
    """Two names for one session: (the later one with the days and the walk only the first one had, and the first one
    itself when it said more than that, for the details)."""
    if not before or not now:
        return now or before, None
    (old, walks, _), (new, others, at) = _split(before), _split(now)
    others += [part for part in walks if part not in others]
    line = None
    if _is_bare(new):
        own = old
    elif _is_bare(old):
        own = new
    else:
        own = _with(new, [day for day in lifts.DAYS if day in lifts.days_named(old) and day not in _covered(new)])
        if not _ONLY_DAYS.fullmatch(lifts.plain(old)) and old.lower() not in new.lower():
            line = old
    return "; ".join([*others[:at], own, *others[at:]]), line


# --- what is logged already ----------------------------------------------------------------


def _key(row: Row) -> tuple:
    return row["exercise"], int(row["reps"]), round(float(row["weight_lb"]), 1)


def repeated(new: list[Row], before: list[Row]) -> list[Row]:
    """The lines of several sets that are logged already, with that many sets. One more set like the last is how people
    log at the gym, so single sets are always new."""
    have: Counter[tuple] = Counter()
    for row in before:
        have[_key(row)] += int(row["sets"])
    out = []
    for row in new:
        if row["sets"] > 1 and have[_key(row)] >= row["sets"]:
            have[_key(row)] -= row["sets"]  # used up: the same line twice in one go is two lines
            out.append(row)
    return out


def look_alike(new: list[Row], before: list[Row]) -> list[Row]:
    """Single sets of a list that are all there already: a list sent twice, or the next round of a superset. They are
    saved, and the answer says so."""
    have: Counter[tuple] = Counter()
    for row in before:
        have[_key(row)] += int(row["sets"])
    out = []
    for row in new:
        if row["sets"] == 1 and have[_key(row)] > 0:
            have[_key(row)] -= 1
            out.append(row)
    return out if len(out) > 1 and len(new) > 1 else []


# --- its details -------------------------------------------------------------------------


def _line(row: Row, unit: str) -> str:
    return lifts.set_line(row["exercise"], int(row["sets"]), int(row["reps"]), row["weight_lb"], unit)


def told(details: str | None, known: list[Row]) -> list[str]:
    """The lines the owner told. The others only repeat sets (`known`), in the unit of the day they were written."""
    written = {_line(row, unit) for row in known for unit in ("lb", "kg")}
    written |= {f"{row['exercise']} {row['sets']} x {row['reps']} at {lifts.load_text(row['weight_lb'], unit)}" for row in known for unit in ("lb", "kg")}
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
    return not any(workout.get(key) for key in ("said", "details", "kcal_estimate")) and workout.get("timing") != "said"


FIELDS = ("date", "summary", "details", "said", "kcal_estimate", "started", "ended", "minutes", "timing")


def save(workout: Row, was: Row | None = None, guard: bool = False) -> Statement:
    """With `guard`, only when the row is still as it was read (`was`), or, for a new one, the day still has none."""
    values = tuple(workout.get(field) for field in FIELDS)
    if workout.get("id"):
        sql, params = f"UPDATE workouts SET {', '.join(f'{f} = ?' for f in FIELDS)} WHERE id = ?", (*values, workout["id"])
        if guard:
            sql += " AND deleted_at IS NULL" + "".join(f" AND {field} IS ?" for field in FIELDS)
            params += tuple(was.get(field) for field in FIELDS)
        return sql, params
    sql = f"INSERT INTO workouts ({', '.join(FIELDS)}, source) SELECT {', '.join('?' for _ in FIELDS)}, 'voice'"
    if guard:
        return sql + f" WHERE NOT EXISTS (SELECT 1 FROM workouts WHERE date = ? AND deleted_at IS NULL AND {IS_GYM})", (*values, workout["date"])
    return sql, values


# --- when it was and how long it took -----------------------------------------------------


def _minutes(start: str, end: str) -> int:
    return round(span(start, end) * 60)


def _later(start: str, minutes: int) -> str:
    total = (int(start[:2]) * 60 + int(start[3:5]) + minutes) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def times_said(before: Row, start: Any = None, end: Any = None, minutes: float | None = None) -> Row:
    """The workout with the times just said. ValueError, in words to pass on, when they don't add up. Times that only come
    from when the sets were logged give way to what is said: a session told in the evening was logged in the evening."""
    if start is None and end is None and minutes is None:
        return before
    fixed = before.get("timing") == "said"
    live = not fixed and before.get("minutes")  # logged set by set, so its times are worth something
    started = clock(start) if start is not None else before.get("started") if fixed or live else None
    ended = clock(end) if end is not None else before.get("ended") if fixed or live else None
    length = int(round(minutes)) if minutes is not None else before.get("minutes") if fixed else None
    if minutes is not None or length and not (started and ended):  # the length was said, one of the times follows
        if end is not None and start is None:
            started = _later(ended, -length)
        elif end is None and started:
            ended = _later(started, length)
        elif end is None:
            ended = None
    elif started and ended:
        length = _minutes(started, ended)
        if not 0 < length <= LONGEST and not fixed and (start is None or end is None):
            # The other end of it is from the log, and it isn't this session's.
            started, ended, length = (started if start is not None else None), (ended if end is not None else None), None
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
    for one in (earlier, later):
        if one.get("timing") == "said":
            return {key: one.get(key) for key in keys}
    for one, other in ((earlier, later), (later, earlier)):
        if not other.get("started"):
            return {key: one.get(key) for key in keys}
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
