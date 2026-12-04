"""Moving what was logged to another day: one gym session with its sets and notes, or everything
from a time on (or up to one), for when a day's end went to the next day or the other way round.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from . import lifts, sessions
from .clock import local_now
from .service import Reply, Tracker, day_name
from .sessions import Row
from .sleep import clock, clock_or
from .store import Statement

DAY = 24 * 60
SMALL_HOURS = 6 * 60  # until 6 am, something logged on the next date can belong to the evening before


def gone(table: str, stamp: str, row_id: int) -> Statement:
    return f"UPDATE {table} SET deleted_at = ? WHERE id = ?", (stamp, row_id)


def dated(table: str, rows: list[Row], day: str, shift: int = 0) -> list[Statement]:
    """Rows under another day, many to a statement: a full day moved one by one would be more queries than the
    free plan allows in a request. `shift` moves foods in the day's order too."""
    also = f", position = position + {int(shift)}" if shift else ""
    ids = [row["id"] for row in rows]
    return [
        (f"UPDATE {table} SET date = ?{also} WHERE id IN ({', '.join('?' for _ in some)})", (day, *some))
        for some in (ids[i:i + 80] for i in range(0, len(ids), 80))
    ]


def rewrite(t: Tracker, workout: Row, sets: list[Row], known: list[Row], unit: str) -> Statement:
    """The session as its sets now are, or taken out when nothing is left of it."""
    new = sessions.rewritten(workout, sets, known, unit)
    return gone("workouts", t.stamp(), workout["id"]) if not sets and workout.get("id") and sessions.is_empty(new) else sessions.save(new)


async def session_to(t: Tracker, workout: Row, sets: list[Row], to: date) -> list[Statement]:
    """A gym session and its sets under another day, as part of the session that day already has."""
    unit, day = (await t.targets()).unit, to.isoformat()
    own = [{**row, "date": day} for row in sessions.kept(sets)]
    statements = dated("lifts", own, day)
    there, there_sets = await sessions.on(t.store, day)
    if not there or there["id"] == workout["id"]:
        return [*statements, sessions.save(sessions.rewritten({**workout, "date": day}, own, sets, unit))]
    earlier, later = (there, workout) if workout["date"] > day else (workout, there)
    name, line = sessions.joined(sessions.said(workout, sets), sessions.said(there, there_sets))
    lines = [*sessions.told(there["details"], there_sets), *sessions.told(workout["details"], sets), *([line] if line else [])]
    kcal = [w["kcal_estimate"] for w in (there, workout) if w["kcal_estimate"]]
    both = {
        **there, "said": name, "details": "\n".join(dict.fromkeys(lines)) or None,
        "kcal_estimate": sum(kcal) or None, **sessions.times_joined(earlier, later),
    }
    every = sorted([*sessions.kept(there_sets), *own], key=lambda row: (row["date"], row["id"]))
    return [
        *statements, gone("workouts", t.stamp(), workout["id"]),
        sessions.save(sessions.rewritten(both, every, [*there_sets, *sets], unit)),
    ]


async def sets_to(t: Tracker, chosen: list[Row], to: date) -> list[Statement]:
    """Some of a day's sets under another day, and both days' sessions rewritten. `chosen` can differ from the
    rows that are stored: a set corrected and moved at once."""
    unit, day = (await t.targets()).unit, to.isoformat()
    ids = {row["id"] for row in chosen}
    moved = [{**row, "date": day} for row in chosen]
    came_from = (await t.store.all("SELECT date FROM lifts WHERE id = ?", (chosen[0]["id"],)))[0]["date"]
    workout, sets = await sessions.on(t.store, came_from)
    there, there_sets = await sessions.on(t.store, day)
    statements = dated("lifts", moved, day)
    if workout:
        statements.append(rewrite(t, workout, [row for row in sessions.kept(sets) if row["id"] not in ids], sets, unit))
    there = there or {"date": day, "summary": "Gym", "said": ""}
    every = sorted([*sessions.kept(there_sets), *moved], key=lambda row: row["id"])
    return [*statements, sessions.save(sessions.rewritten(there, every, [*there_sets, *moved, *sets], unit))]


def moment(row: Row, zone: str) -> int | None:
    """When on its day something was, in minutes: past 1440 for the small hours after it. None when nobody
    said and it was logged on another day, so that the log can't know."""
    logged = local_now(zone, datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")))
    ahead = (logged.date() - date.fromisoformat(row["date"])).days
    minutes = logged.hour * 60 + logged.minute
    if said := clock_or(row.get("time")):  # older rows can have it as it was said: '7:30', '9 pm'
        minutes = int(said[:2]) * 60 + int(said[3:5])
        return minutes + DAY if ahead == 1 and minutes < SMALL_HOURS else minutes
    if ahead == 0:
        return minutes
    return minutes + DAY if ahead == 1 and minutes < SMALL_HOURS else None


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


async def move(t: Tracker, to: Any, day: Any = None, after: Any = None, before: Any = None) -> Reply:
    start, end = await t.day(day, exact=True), await t.day(to, exact=True)
    today = await t.today()
    if start == end:
        return Reply(f"Nothing moved: it is the same day, {start:%a} {start:%b} {start.day}.", error=True)
    if end > (await t.local_now()).date():
        return Reply(f"Nothing moved: {end:%a} {end:%b} {end.day} hasn't come yet.", error=True)
    names = day_name(start, today), day_name(end, today)
    if after is None and before is None:
        return await _move_session(t, start, end, names)
    try:
        limits = [None if text is None else int(clock(text)[:2]) * 60 + int(clock(text)[3:]) for text in (after, before)]
    except ValueError as error:
        return Reply(f"Nothing moved: {error}.", error=True)
    return await _move_window(t, start, end, names, *limits)


async def _move_session(t: Tracker, start: date, end: date, names: tuple[str, str]) -> Reply:
    workout, sets = await sessions.on(t.store, start.isoformat())
    if not workout:
        return Reply(f"Nothing moved: there is no gym session on {names[0]}. To move other things, give after or before, a time.", error=True)
    statements = await session_to(t, workout, sets, end)
    notes = [
        row for row in await t.store.all("SELECT id, text FROM events WHERE date = ? AND deleted_at IS NULL", (start.isoformat(),))
        if lifts.TRAINING_NOTE.match(row["text"])
    ]
    statements += dated("events", notes, end.isoformat())
    await t.store.batch(statements)
    await _move_rest(t, start, end)
    after, _ = await sessions.on(t.store, end.isoformat())
    said = f"the gym session ({after['summary']}" + (f", {_count(len(sessions.kept(sets)), 'entry').replace('entrys', 'entries')}" if sessions.kept(sets) else "") + ")"
    if notes:
        said += f" and {_count(len(notes), 'training note')}"
    return Reply(f"Moved {said} from {names[0]} to {names[1]}.", {"from": start.isoformat(), "to": end.isoformat(), "session": f"x{after['id']}"})


async def _move_rest(t: Tracker, start: date, end: date, only: set[int] | None = None) -> None:
    """The other gym rows of a day from when it could have several. They join the same session."""
    while True:
        rows = await t.store.all(f"SELECT * FROM workouts WHERE date = ? AND deleted_at IS NULL AND {sessions.IS_GYM} ORDER BY id", (start.isoformat(),))
        left = [row for row in rows if lifts.gym_parts(row["summary"]) and (only is None or row["id"] in only)]
        if not left:
            return
        await t.store.batch(await session_to(t, left[0], [], end))


async def _move_window(t: Tracker, start: date, end: date, names: tuple[str, str], after: int | None, before: int | None) -> Reply:
    zone = (await t.targets()).zone
    tables = ("entries", "weigh_ins", "workouts", "lifts", "events")
    order = {"entries": "position, id"}
    found = dict(zip(tables, await t.store.many([
        (f"SELECT * FROM {table} WHERE date = ? AND deleted_at IS NULL ORDER BY {order.get(table, 'id')}", (start.isoformat(),)) for table in tables
    ])))
    when = {(table, row["id"]): moment(row, zone) for table, rows in found.items() for row in rows}
    late = any(m is not None and m >= DAY for m in when.values())
    if after is not None and after < SMALL_HOURS and late:
        after += DAY  # "after 1 am" on a day that ran past midnight is its end, not its start
    if after is not None and before is not None and before <= after:
        before += DAY  # from 23:00 to 02:00

    def inside(table: str, row: Row) -> bool:
        at = when[table, row["id"]]
        return at is not None and (after is None or at >= after) and (before is None or at < before)

    chosen = {table: [row for row in rows if inside(table, row)] for table, rows in found.items()}
    gym, sets = await sessions.on(t.store, start.isoformat())
    live = sessions.kept(sets)
    more = {w["id"] for w in chosen["workouts"] if lifts.gym_parts(w["summary"]) and gym and w["id"] != gym["id"]}
    chosen["workouts"] = [w for w in chosen["workouts"] if w["id"] not in more and (not gym or w["id"] != gym["id"])]
    # The session goes along when all its sets do, or when it has none and was logged then.
    whole = bool(gym) and (len(chosen["lifts"]) == len(live) if live else inside("workouts", gym))
    unknown = sum(1 for (table, row_id), at in when.items() if at is None and not (whole and table in ("lifts", "workouts")))

    day = end.isoformat()
    statements: list[Statement] = []
    said: list[str] = []
    if chosen["entries"]:
        edge = (await t.store.all("SELECT MIN(position) AS low, MAX(position) AS high FROM entries WHERE date = ?", (day,)))[0]
        places = [row["position"] for row in chosen["entries"]]
        # After what that day has, when it is an earlier one, and before it otherwise.
        shift = (edge["high"] or 0) + 1 - min(places) if end < start else (edge["low"] or 0) - 1 - max(places)
        statements += dated("entries", chosen["entries"], day, shift)
        said.append(_count(len(chosen["entries"]), "food"))
    if chosen["weigh_ins"]:
        taken = await t.store.all("SELECT id FROM weigh_ins WHERE date = ? AND kind = 'morning' AND deleted_at IS NULL", (day,))
        if taken:  # one morning weigh-in a day
            statements += [("UPDATE weigh_ins SET kind = 'other' WHERE id = ?", (row["id"],)) for row in chosen["weigh_ins"] if row["kind"] == "morning"]
        statements += dated("weigh_ins", chosen["weigh_ins"], day)
        said.append(_count(len(chosen["weigh_ins"]), "weigh-in"))
    if whole:
        statements += await session_to(t, gym, sets, end)
        said.append(f"the gym session ({gym['summary']})")
    elif chosen["lifts"]:
        statements += await sets_to(t, chosen["lifts"], end)
        said.append(_count(len(chosen["lifts"]), "gym set"))
    for table, word in (("workouts", "workout"), ("events", "note")):
        statements += dated(table, chosen[table], day)
        if chosen[table]:
            said.append(_count(len(chosen[table]), word))
    left = f" {_count(unknown, 'thing')} stayed, because the log doesn't know what time {'it was' if unknown == 1 else 'they were'}." if unknown else ""
    if not statements and not more:
        return Reply(f"Nothing moved: nothing on {names[0]} was logged then.{left}", error=True)
    await t.store.batch(statements)
    if more:
        await _move_rest(t, start, end, more)
        said.append(_count(len(more), "more gym session"))
    line = await t._day_line(end)
    return Reply(f"Moved {sessions.listed(said)} from {names[0]} to {names[1]}.{left} {line['text']}", {
        "from": start.isoformat(), "to": day, "moved": {table: len(rows) for table, rows in chosen.items()}, "session": whole, "day": line["data"],
    })
