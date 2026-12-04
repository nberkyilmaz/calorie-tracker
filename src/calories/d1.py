"""The Store in the Cloudflare Worker: D1, reached through the Worker's JavaScript binding.

Nulls need care both ways. Python's None crosses into JavaScript as `undefined`, which D1
refuses to bind, so every None is swapped for a real JavaScript null first; and a SQL NULL
comes back as Pyodide's JsNull, which is turned back into None.
"""

from __future__ import annotations

from typing import Any, Sequence

import js  # the Worker's JavaScript globals (Pyodide)
from pyodide.ffi import to_js

from .store import Statement, Written

_NULL = js.JSON.parse("null")


def _values(params: Sequence[Any]) -> list[Any]:
    return [_NULL if value is None else (1 if value is True else 0 if value is False else value) for value in params]


def _python(value: Any) -> Any:
    if value is None or type(value).__name__ in ("JsNull", "JsUndefined") or value is _NULL:
        return None
    return value


class D1Store:
    def __init__(self, database: Any):
        self.database = database

    def _prepare(self, sql: str, params: Sequence[Any]) -> Any:
        statement = self.database.prepare(sql)
        return statement.bind(*_values(params)) if params else statement

    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        result = await self._prepare(sql, params).all()
        return [{key: _python(value) for key, value in dict(row).items()} for row in result.results.to_py()]

    async def run(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        result = await self._prepare(sql, params).run()
        return result.meta.last_row_id

    async def batch(self, statements: list[Statement]) -> list[Written]:
        if not statements:
            return []
        results = await self.database.batch(to_js([self._prepare(sql, params) for sql, params in statements]))
        return [(int(result.meta.changes), result.meta.last_row_id) for result in results]

    async def many(self, queries: list[Statement]) -> list[list[dict[str, Any]]]:
        """D1 runs a batch in one round trip, which is most of what a request costs."""
        if not queries:
            return []
        results = await self.database.batch(to_js([self._prepare(sql, params) for sql, params in queries]))
        return [
            [{key: _python(value) for key, value in dict(row).items()} for row in result.results.to_py()]
            for result in results
        ]
