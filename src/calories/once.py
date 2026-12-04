"""A store that asks the database each question once, for the length of one request.

Most of what a request costs is the trip to the database, and the parts of an answer ask the same things: the
weight chart and the gym both want the sets. `Once` remembers the rows until something is written. `warm` asks
everything a request will need in one trip, and what it didn't foresee is simply asked when it comes up.

Only for one request: another one can write in the meantime.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Sequence

from .sessions import IS_GYM
from .store import Statement, Store, Written

Row = dict[str, Any]

WINDOW = 60  # days the dashboard and the gym look back


class Once:
    def __init__(self, store: Store):
        self.store = store
        self.known: dict[tuple[str, tuple[Any, ...]], list[Row]] = {}

    async def many(self, queries: list[Statement]) -> list[list[Row]]:
        asked = [(sql, tuple(params)) for sql, params in queries]
        missing = [query for query in dict.fromkeys(asked) if query not in self.known]
        if missing:
            self.known.update(zip(missing, await self.store.many(missing)))
        return [[dict(row) for row in self.known[query]] for query in asked]  # copies: the rows are worked on

    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[Row]:
        return (await self.many([(sql, params)]))[0]

    async def run(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        self.known.clear()
        return await self.store.run(sql, params)

    async def batch(self, statements: list[Statement]) -> list[Written]:
        self.known.clear()
        return await self.store.batch(statements)


async def warm(store: Store, queries: list[Statement]) -> None:
    if isinstance(store, Once):
        await store.many(queries)


# --- the questions several parts ask, each in one wording so that it is asked once ----------


def since(today: date) -> str:
    return (today - timedelta(days=WINDOW - 1)).isoformat()


def entries(start: date, end: date) -> Statement:
    return (
        "SELECT * FROM entries WHERE date BETWEEN ? AND ? AND deleted_at IS NULL ORDER BY date, position, id",
        (start.isoformat(), end.isoformat()),
    )


def days(start: date, end: date) -> Statement:
    return "SELECT * FROM days WHERE date BETWEEN ? AND ?", (start.isoformat(), end.isoformat())


def workouts(today: date) -> Statement:
    return "SELECT * FROM workouts WHERE deleted_at IS NULL AND date >= ? ORDER BY date, id", (since(today),)


SESSIONS: Statement = (
    f"SELECT * FROM workouts WHERE deleted_at IS NULL AND {IS_GYM} ORDER BY date, id", ()
)  # all of them: two months of a split with two leg days don't say which of the two is next
MORNINGS: Statement = ("SELECT id, date, lb, kind, deleted_at FROM weigh_ins WHERE deleted_at IS NULL", ())
SETS: Statement = ("SELECT id, date, exercise, sets, reps, weight_lb, set_list FROM lifts WHERE deleted_at IS NULL ORDER BY date, id", ())
EXERCISES: Statement = ("SELECT * FROM exercises ORDER BY name", ())
NOTES: Statement = ("SELECT * FROM events WHERE deleted_at IS NULL ORDER BY date DESC, id DESC", ())
OLD_NOTES: Statement = ("SELECT * FROM notes WHERE deleted_at IS NULL AND COALESCE(section, '') NOT IN ('Header') ORDER BY id", ())
WAIST: Statement = ("SELECT * FROM waist WHERE deleted_at IS NULL ORDER BY date, id", ())
NIGHTS: Statement = ("SELECT * FROM sleep WHERE deleted_at IS NULL ORDER BY date", ())
MEALS: Statement = ("SELECT name, items FROM meals ORDER BY name", ())
CHECKS: Statement = ("SELECT check_name, level, message, item FROM checks ORDER BY id", ())
RULES: Statement = ("SELECT text FROM rules ORDER BY id", ())
