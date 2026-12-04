"""The owner's split: the gym days in the order they train them, and which one is next.

A split is a list of names in their own words ("legs + shoulders"). What a day trains is read from its
name, what a session was from its sets and what it was called, and the next day is the one after the last
one done. A day that was skipped or swapped moves the order along instead of breaking it.
"""

from __future__ import annotations

import re
from typing import Any

from . import lifts

Row = dict[str, Any]

_ALL = {"chest", "back", "shoulders", "biceps", "triceps", "legs"}
# In the plain letters of `lifts.plain`, English and Turkish.
_WORDS = [
    (r"\bpush\b|\bitis\b", {"chest", "triceps"}), (r"\bpull\b|\bcekis\b", {"back", "biceps"}),
    (r"\blegs?\b|\blower\b|\bglutes?\b|\bbacak\b|\balt vucut\b", {"legs"}), (r"\bshoulders?\b|\bdelts?\b|\bomuz\b", {"shoulders"}),
    (r"\bchest\b|\bgogus\b", {"chest"}), (r"\bback\b|\blats?\b|\bsirt\b", {"back"}),
    (r"\barms?\b|\bkol\b", {"biceps", "triceps"}), (r"\bbiceps?\b|\bpazu\b", {"biceps"}), (r"\btriceps?\b", {"triceps"}),
    (r"\bupper\b|\bust vucut\b", _ALL - {"legs"}), (r"\bfull[- ]?body\b|\btum vucut\b", _ALL),
]
_WITHOUT = re.compile(r"\((?:no|without)\b[^)]*\)|\b(?:no|without)\s+\w+", re.I)
CLOSE_ENOUGH = 0.6
DUE = 0.2  # what the day that is due gets on top: legs with a couple of raises on "legs + shoulders" day is that day
LONGEST = 14


def muscles(name: str) -> set[str]:
    """'push (no shoulders)' -> chest and triceps; 'legs + shoulders' -> legs and shoulders."""
    text = lifts.without_exercises(_WITHOUT.sub(" ", name))
    return set().union(*(trains for pattern, trains in _WORDS if re.search(pattern, text)))


def short(name: str) -> str:
    """The name without what is in brackets, for where there is little room."""
    return re.sub(r"\s*\([^)]*\)", "", name).strip() or name


def groups(name: str) -> list[str]:
    """The groups of the Gym tab a day's exercises are in."""
    wanted = muscles(name)
    return [
        group for group in lifts.DAYS
        if {"push": {"chest", "triceps"}, "pull": {"back", "biceps"}, "legs": {"legs"}, "shoulders": {"shoulders"}}.get(group, set()) & wanted
    ]


def trains(name: str, exercise: str) -> bool:
    """Whether an exercise belongs to a day of the split."""
    kind = lifts.classify(exercise)
    return bool(kind) and kind.muscle in muscles(name)


def trained(said: str, sets: list[Row]) -> set[str]:
    """What a session trained: what the owner called it, and every muscle with a compound lift or three sets."""
    count: dict[str, int] = {}
    whole: set[str] = set()
    for row in sets:
        exercise = lifts.classify(row["exercise"])
        if exercise and (done := len(lifts.counted(row))):
            count[exercise.muscle] = count.get(exercise.muscle, 0) + done
            if exercise.compound:
                whole.add(exercise.muscle)
    return muscles(said) | {muscle for muscle in count if muscle in whole or count[muscle] >= 3} & _ALL


def step_of(done: set[str], split: list[str], last: int | None) -> int | None:
    """Which day of the split a session was: the one that fits best, and of equals the one that was due first.
    What was trained has to belong to the day; not all of the day has to be trained."""
    best, found = 0.0, None
    for ahead in range(1, len(split) + 1):
        step = ((last if last is not None else -1) + ahead) % len(split)
        day = muscles(split[step])
        both = len(day & done)
        fit = 0.65 * both / len(done) + 0.35 * both / len(day) if both else 0.0
        if fit < CLOSE_ENOUGH:
            continue
        fit += DUE if ahead == 1 and last is not None else 0.0
        if fit > best + 1e-9:
            best, found = fit, step
    return found


def following(split: list[str], sessions: list[tuple[str, set[str]]], start: int | None = None) -> Row | None:
    """The day that is next, after these sessions (date and what each trained, oldest first). `start`: the one
    the owner said is next, before any of them."""
    if not split:
        return None
    last = None if start is None else (start - 1) % len(split)
    dates: dict[int, str] = {}
    for day, done in sessions:
        step = step_of(done, split, last)
        if step is not None:
            last, dates[step] = step, day
    step = 0 if last is None else (last + 1) % len(split)
    return {
        "day": short(split[step]), "name": split[step], "last": dates.get(step), "step": step + 1, "of": len(split),
        "groups": groups(split[step]), "dates": [dates.get(i) for i in range(len(split))],
    }


def read(said: Any) -> list[str]:
    """The split as given: a list of names, or one line with commas. ValueError, in words to pass on, when a
    day says nothing about what it trains."""
    names = said if isinstance(said, list) else re.split(r"[,;\n]", str(said))
    names = [" ".join(str(name).split()) for name in names]
    names = [name for name in names if name]
    if not 1 <= len(names) <= LONGEST:
        raise ValueError(f"a split has 1 to {LONGEST} days")
    unclear = [name for name in names if not muscles(name)]
    if unclear:
        raise ValueError(f"{unclear[0]} doesn't say what it trains; name it by push, pull, legs, shoulders, chest, back or arms")
    return names


def find(name: str, split: list[str], after: int | None = None) -> int | None:
    """The day of the split they mean by a name. Of two that fit, the first one after `after`."""
    wanted = muscles(name)
    exact = [i for i, day in enumerate(split) if short(day).lower() == short(name).lower()]
    fits = exact or [i for i, day in enumerate(split) if wanted and muscles(day) == wanted]
    return min(fits, key=lambda i: (i - (after if after is not None else 0)) % len(split)) if fits else None
