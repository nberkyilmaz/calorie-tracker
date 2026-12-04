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

from . import analytics, lifts, moving, sessions, sleep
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
    if any(changes.get(key) is not None for key in ("start", "end", "minutes")):
        return "x"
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
    statements = [moving.gone(TABLES[letter], t.stamp(), row["id"])]
    if letter == "w":
        said = f"the {targets.weight(row['lb'])} weigh-in"
    elif letter == "s":
        said = f"the night of {sleep.night_text(row)}"
    elif letter == "g":
        said = _set_line(row, targets.unit)
        workout, sets = await sessions.on(t.store, row["date"])
        if workout:
            statements.append(moving.rewrite(t, workout, [s for s in sessions.kept(sets) if s["id"] != row["id"]], sets, targets.unit))
    elif letter == "x":
        said = row["summary"]
        if sets := sessions.kept(await _sets_of(t, row)):
            statements += [moving.gone("lifts", t.stamp(), s["id"]) for s in sets]
            said += f", with its {len(sets)} logged set{'s' if len(sets) != 1 else ''}"
    else:
        said = f"the note: {row['text'].rstrip('.')}"
    await t.store.batch(statements)
    t._up.clear()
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
        "x": ("text", "kcal", "start", "end", "minutes", "date"),
        "n": ("text", "date"),
    }[letter]
    if not any(key in changes for key in useful):
        return Reply(f"Not changed: for a {NAMES[letter]}, give what changes ({', '.join(useful)}).", error=True)
    if letter == "":
        return await t.fix_entry(row["id"], **{k: changes[k] for k in FOOD_FIELDS if k in changes}, day=changes.get("date"))
    when = await t.day(changes["date"], exact=True) if "date" in changes else date.fromisoformat(row["date"])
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
    t._up.clear()
    return await _changed(t, "s", row, when, sleep.night_text(night))


async def _fix_note(t: Tracker, row: dict[str, Any], changes: dict[str, Any], when: date) -> Reply:
    text = str(changes.get("text") or row["text"]).strip()
    if lifts.TRAINING_NOTE.match(row["text"]) and not lifts.TRAINING_NOTE.match(text):
        text = f"Training note: {text}"  # it stays with the gym lifts
    await t.store.run("UPDATE events SET text = ?, date = ? WHERE id = ?", (text, when.isoformat(), row["id"]))
    return await _changed(t, "n", row, when, text.rstrip("."))


async def _fix_workout(t: Tracker, row: dict[str, Any], changes: dict[str, Any], when: date) -> Reply:
    sets, unit = await _sets_of(t, row), (await t.targets()).unit
    try:
        workout = dict(sessions.times_said(row, changes.get("start"), changes.get("end"), changes.get("minutes")))
    except ValueError as error:
        return Reply(f"Not changed: {error}.", error=True)
    if "kcal" in changes:
        workout["kcal_estimate"] = int(changes["kcal"])
    if changes.get("text"):
        workout["summary"] = lifts.gym_summary(str(changes["text"]))
        workout["said"] = workout["summary"] if lifts.gym_parts(workout["summary"]) else None
    if not lifts.gym_parts(workout["summary"]):
        statements = [sessions.save({**workout, "date": when.isoformat()})]
    elif when.isoformat() != row["date"]:
        statements = await moving.session_to(t, workout, sets, when)
    else:
        statements = [sessions.save(sessions.rewritten(workout, sessions.kept(sets), sets, unit))]
    await t.store.batch(statements)
    after = await one(t.store, "SELECT * FROM workouts WHERE id = ?", (row["id"],))
    if after["deleted_at"]:  # it joined the session of the day it was moved to
        after, _ = await sessions.on(t.store, when.isoformat())
    said = after["summary"]
    if length := sessions.length_text(after):
        said += f", {length}"
    if after["kcal_estimate"]:
        said += f", about {after['kcal_estimate']} kcal"
    return await _changed(t, "x", after, when, said)


async def _sets_of(t: Tracker, workout: dict[str, Any]) -> list[dict[str, Any]]:
    """The sets that belong to a workout, removed ones too: the day's, when it is the day's only gym workout."""
    rows = await t.store.all(f"SELECT id, summary FROM workouts WHERE date = ? AND deleted_at IS NULL AND {sessions.IS_GYM}", (workout["date"],))
    gym = [row["id"] for row in rows if lifts.gym_parts(row["summary"])]
    return (await sessions.on(t.store, workout["date"]))[1] if gym == [workout["id"]] else []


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
    if new["date"] != row["date"]:
        statements += await moving.sets_to(t, [new], when)
    else:
        workout, sets = await sessions.on(t.store, row["date"])
        if workout:
            after = [new if s["id"] == row["id"] else s for s in sessions.kept(sets)]
            statements.append(moving.rewrite(t, workout, after, [*sets, new], unit))
    await t.store.batch(statements)
    return await _changed(t, "g", row, when, f"{_set_line(new, unit)}, it was {_set_line(row, unit)}")
