"""Changing or taking out anything that was logged: foods, weigh-ins, nights, gym sets,
workouts and notes.

A row is named the way it is said ("last" for the latest food, "last weigh-in", "last set")
or by its number in the day's detail, where a letter says what it is: 140 is a food, w16 a
weigh-in, s2 a night, g12 a gym set, x3 a workout, n5 a note.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from . import analytics, lifts, sleep
from .service import Reply, Tracker, body_pounds, day_name, drop_mornings
from .store import Statement, one

TABLES = {"": "entries", "w": "weigh_ins", "s": "sleep", "g": "lifts", "x": "workouts", "n": "events"}
NAMES = {"": "food", "w": "weigh-in", "s": "night", "g": "gym set", "x": "workout", "n": "note"}
SAID = [  # in this order: a "gym note" is a note, a "gym set" is a set
    ("n", r"\bnotes?\b|\bevents?\b"),
    ("w", r"weigh|\bweight\b|\bscale\b"),
    ("s", r"sleep|slept|\bnights?\b"),
    ("g", r"\bsets?\b|\blifts?\b"),
    ("x", r"workout|exercise|training|\bgym\b"),
]
NUMBERED = re.compile(r"^([wsgxn]?)\s*#?\s*(\d+)$")
LATEST = re.compile(r"^(?:the |my )?(?:last|latest|previous|most recent)\b")
FOOD_FIELDS = ("food", "kcal", "grams", "count", "likely_kcal", "protein_g", "fat_g", "carbs_g", "fibre_g")
HELP = "Ask for the day with detail to see the numbers, or say 'last' and what it is: 'last weigh-in'."


async def _latest(t: Tracker, letter: str) -> dict[str, Any] | None:
    return await one(t.store, f"SELECT * FROM {TABLES[letter]} WHERE deleted_at IS NULL ORDER BY created_at DESC, id DESC LIMIT 1")


async def _guess(t: Tracker, changes: dict[str, Any]) -> str:
    """What a bare 'last' means, going by what changes: a new weight isn't for a food."""
    if any(changes.get(key) is not None for key in ("asleep", "awake", "hours", "feel")):
        return "s"
    if any(changes.get(key) is not None for key in ("reps", "sets", "exercise")):
        return "g"
    if changes.get("kind"):
        return "w"
    if changes.get("weight") is not None:
        rows = [(row["created_at"], letter) for letter in "gw" if (row := await _latest(t, letter))]
        return max(rows)[1] if rows else "w"
    return ""


async def find(t: Tracker, entry_id: Any, changes: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]] | None:
    """What kind of row it is (its letter) and the row, or None."""
    said = str(entry_id).strip().strip("[]").lstrip("#").strip().lower()
    if match := NUMBERED.match(said):
        row = await one(t.store, f"SELECT * FROM {TABLES[match[1]]} WHERE id = ? AND deleted_at IS NULL", (int(match[2]),))
        return (match[1], row) if row else None
    if not LATEST.match(said):
        return None
    letter = next((letter for letter, pattern in SAID if re.search(pattern, said)), None)
    if letter is None:
        letter = await _guess(t, changes or {})
    row = await _latest(t, letter)
    return (letter, row) if row else None


def _set_line(row: dict[str, Any], unit: str) -> str:
    return lifts.set_line(row["exercise"], int(row["sets"]), int(row["reps"]), row["weight_lb"], unit)


def _gone(table: str, stamp: str, row_id: int) -> Statement:
    return f"UPDATE {table} SET deleted_at = ? WHERE id = ?", (stamp, row_id)


# --- taking something out -------------------------------------------------------------


async def remove(t: Tracker, entry_id: Any) -> Reply:
    found = await find(t, entry_id)
    if not found:
        return Reply(f"Nothing logged under {entry_id}. {HELP}", error=True)
    letter, row = found
    if letter == "":
        return await t.remove_entry(row["id"])
    targets = await t.targets()
    when = date.fromisoformat(row["date"])
    day = day_name(when, await t.today())
    statements = [_gone(TABLES[letter], t.stamp(), row["id"])]
    if letter == "w":
        said = f"the {targets.weight(row['lb'])} weigh-in"
    elif letter == "s":
        said = f"the night of {sleep.night_text(row)}"
    elif letter == "g":
        said = _set_line(row, targets.unit)
        statements += await _rewrite_session(t, row, None)
    elif letter == "x":
        said = row["summary"]
        if sets := await _sets_of(t, row):
            statements += [_gone("lifts", t.stamp(), s["id"]) for s in sets]
            said += f", with its {len(sets)} logged set{'s' if len(sets) != 1 else ''}"
    else:
        said = f"the note: {row['text'].rstrip('.')}"
    await t.store.batch(statements)
    return Reply(f"Removed {said} ({day}).", {"id": f"{letter}{row['id']}", "date": row["date"]})


# --- changing something -----------------------------------------------------------------


async def fix(t: Tracker, entry_id: Any, changes: dict[str, Any]) -> Reply:
    """`changes` holds only what was given; the rest of the row stays."""
    changes = {key: value for key, value in changes.items() if value is not None}
    found = await find(t, entry_id, changes)
    if not found:
        return Reply(f"Nothing logged under {entry_id}. {HELP}", error=True)
    letter, row = found
    useful = {
        "": (*FOOD_FIELDS, "date"),
        "w": ("weight", "kind", "text", "date"),
        "s": ("asleep", "awake", "hours", "feel", "text", "date"),
        "g": ("exercise", "sets", "reps", "weight", "date"),
        "x": ("text", "kcal", "date"),
        "n": ("text", "date"),
    }[letter]
    if not any(key in changes for key in useful):
        return Reply(f"Not changed: for a {NAMES[letter]}, give what changes ({', '.join(useful)}).", error=True)
    if letter == "":
        return await t.fix_entry(row["id"], **{k: changes[k] for k in FOOD_FIELDS if k in changes}, day=changes.get("date"))
    when = await t.day(changes["date"]) if "date" in changes else date.fromisoformat(row["date"])
    return await {"w": _fix_weigh_in, "s": _fix_night, "g": _fix_set, "x": _fix_workout, "n": _fix_note}[letter](t, row, changes, when)


async def _changed(t: Tracker, letter: str, row: dict[str, Any], when: date, said: str) -> Reply:
    day = day_name(when, await t.today())
    return Reply(f"{day}'s {NAMES[letter]} is changed: {said}.", {"id": f"{letter}{row['id']}", "date": when.isoformat()})


async def _fix_weigh_in(t: Tracker, row: dict[str, Any], changes: dict[str, Any], when: date) -> Reply:
    targets = await t.targets()
    lb = row["lb"]
    if "weight" in changes:
        unit = changes.get("unit") or targets.unit
        pounds = body_pounds(changes["weight"], unit)
        if pounds is None:
            return Reply(f"Not changed: {changes['weight']:g} {unit} doesn't look like a body weight.", error=True)
        lb = round(pounds, 1)
    kind = changes["kind"] if changes.get("kind") in ("morning", "daytime", "other") else row["kind"]
    statements: list[Statement] = [(
        "UPDATE weigh_ins SET lb = ?, kind = ?, note = ?, date = ? WHERE id = ?",
        (lb, kind, changes.get("text", row["note"]), when.isoformat(), row["id"]),
    )]
    if kind == "morning":
        statements.append(drop_mornings(when, t.stamp(), keep=row["id"]))
    await t.store.batch(statements)
    return await _changed(t, "w", row, when, f"{targets.weight(lb)} ({kind}), it was {targets.weight(row['lb'])} ({row['kind']})")


async def _fix_night(t: Tracker, row: dict[str, Any], changes: dict[str, Any], when: date) -> Reply:
    said = {key: changes.get(key) for key in ("asleep", "awake", "hours", "feel")}
    try:
        night = sleep.merge(row, {**said, "note": changes.get("text")})
    except ValueError as error:
        return Reply(f"Not changed: {error}.", error=True)
    await t.store.batch([
        # One night a day: the corrected one stays.
        ("UPDATE sleep SET deleted_at = ? WHERE date = ? AND deleted_at IS NULL AND id <> ?", (t.stamp(), when.isoformat(), row["id"])),
        (
            "UPDATE sleep SET asleep = ?, awake = ?, hours = ?, feel = ?, note = ?, date = ? WHERE id = ?",
            (*(night[key] for key in ("asleep", "awake", "hours", "feel", "note")), when.isoformat(), row["id"]),
        ),
    ])
    return await _changed(t, "s", row, when, sleep.night_text(night))


async def _fix_note(t: Tracker, row: dict[str, Any], changes: dict[str, Any], when: date) -> Reply:
    text = str(changes.get("text") or row["text"]).strip()
    if lifts.TRAINING_NOTE.match(row["text"]) and not lifts.TRAINING_NOTE.match(text):
        text = f"Training note: {text}"  # it stays with the gym lifts
    await t.store.run("UPDATE events SET text = ?, date = ? WHERE id = ?", (text, when.isoformat(), row["id"]))
    return await _changed(t, "n", row, when, text.rstrip("."))


async def _fix_workout(t: Tracker, row: dict[str, Any], changes: dict[str, Any], when: date) -> Reply:
    summary = lifts.gym_summary(str(changes["text"])) if changes.get("text") else row["summary"]
    kcal = int(changes["kcal"]) if "kcal" in changes else row["kcal_estimate"]
    statements: list[Statement] = [(
        "UPDATE workouts SET summary = ?, kcal_estimate = ?, date = ? WHERE id = ?", (summary, kcal, when.isoformat(), row["id"])
    )]
    if when.isoformat() != row["date"]:
        statements += [("UPDATE lifts SET date = ? WHERE id = ?", (when.isoformat(), s["id"])) for s in await _sets_of(t, row)]
    await t.store.batch(statements)
    return await _changed(t, "x", row, when, summary + (f", about {kcal} kcal" if kcal else ""))


async def _fix_set(t: Tracker, row: dict[str, Any], changes: dict[str, Any], when: date) -> Reply:
    unit = (await t.targets()).unit
    lb = row["weight_lb"]
    if "weight" in changes:
        lb = round(analytics.pounds(changes["weight"], changes.get("unit") or unit), 2)
    new = {
        **row,
        "exercise": lifts.exercise_name(str(changes["exercise"])) if changes.get("exercise") else row["exercise"],
        "sets": int(changes.get("sets", row["sets"])), "reps": int(changes.get("reps", row["reps"])),
        "weight_lb": lb, "date": when.isoformat(),
    }
    if new["sets"] < 1 or new["reps"] < 1 or lb < 0:
        return Reply("Not changed: sets and reps start at 1. To take the set out, use remove_entry.", error=True)
    statements: list[Statement] = [(
        "UPDATE lifts SET exercise = ?, sets = ?, reps = ?, weight_lb = ?, date = ? WHERE id = ?",
        (new["exercise"], new["sets"], new["reps"], lb, new["date"], row["id"]),
    )]
    if new["date"] == row["date"]:
        statements += await _rewrite_session(t, row, new)
    else:
        statements += await _rewrite_session(t, row, None)
        statements.append(await t.gym_session(when, [new["exercise"]], [_set_line(new, unit)]))
    await t.store.batch(statements)
    return await _changed(t, "g", row, when, f"{_set_line(new, unit)}, it was {_set_line(row, unit)}")


# --- the gym workout a set is written in ------------------------------------------------
# log_lifts saves each set as a row and also writes it in the day's gym workout, so both change.


async def _gym_workouts(t: Tracker, day: str) -> list[dict[str, Any]]:
    return await t.store.all(
        "SELECT * FROM workouts WHERE date = ? AND deleted_at IS NULL AND summary LIKE 'Gym%' ORDER BY id", (day,)
    )


async def _sets_of(t: Tracker, workout: dict[str, Any]) -> list[dict[str, Any]]:
    """The sets that belong to a workout: the day's, when it is the day's only gym workout."""
    if [w["id"] for w in await _gym_workouts(t, workout["date"])] != [workout["id"]]:
        return []
    return await t.store.all("SELECT * FROM lifts WHERE date = ? AND deleted_at IS NULL ORDER BY id", (workout["date"],))


def swap_line(details: str | None, old: str, new: str | None) -> str | None:
    """The details with one set's line changed, or taken out. None when the line isn't there."""
    rows = (details or "").split("\n")
    for index, text in enumerate(rows):
        if not text.startswith("Gym: "):
            continue
        parts = text[len("Gym: "):].split("; ")
        if old in parts:
            at = parts.index(old)
            parts[at:at + 1] = [new] if new else []
            rows[index:index + 1] = ["Gym: " + "; ".join(parts)] if parts else []
            return "\n".join(rows)
    return None


async def _rewrite_session(t: Tracker, old: dict[str, Any], new: dict[str, Any] | None) -> list[Statement]:
    unit = (await t.targets()).unit
    sets = await t.store.all("SELECT id, exercise FROM lifts WHERE date = ? AND deleted_at IS NULL ORDER BY id", (old["date"],))
    before = list(dict.fromkeys(s["exercise"] for s in sets))
    after = list(dict.fromkeys(
        new["exercise"] if new and s["id"] == old["id"] else s["exercise"] for s in sets if new or s["id"] != old["id"]
    ))
    for workout in await _gym_workouts(t, old["date"]):
        # It was written in the unit of that day, which can have changed since.
        details = None
        for written in (unit, "lb" if unit == "kg" else "kg"):
            if details is None:
                details = swap_line(workout["details"], _set_line(old, written), _set_line(new, unit) if new else None)
        if details is None:
            continue
        summary = workout["summary"]
        named = summary[len("Gym: "):].split(", ") if summary.startswith("Gym: ") else []
        if named and set(named) <= set(before):  # written by log_lifts: just the exercises
            if not after and not details.strip():
                return [_gone("workouts", t.stamp(), workout["id"])]
            summary = "Gym: " + ", ".join(after) if after else "Gym"
        return [("UPDATE workouts SET summary = ?, details = ? WHERE id = ?", (summary, details or None, workout["id"]))]
    return []
