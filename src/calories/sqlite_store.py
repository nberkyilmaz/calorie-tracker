"""The Store on this machine: a SQLite file (or memory, in the tests)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Sequence

from .store import SCHEMA_PATH, Statement


class SqliteStore:
    def __init__(self, path: str | Path = ":memory:", threads: bool = False):
        """`threads`: the connection is shared by several threads, which the caller serializes."""
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, check_same_thread=not threads)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")

    def create_schema(self) -> None:
        self.connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.connection.commit()

    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self.connection.execute(sql, tuple(params)).fetchall()]

    async def run(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        cursor = self.connection.execute(sql, tuple(params))
        self.connection.commit()
        return cursor.lastrowid

    async def batch(self, statements: list[Statement]) -> None:
        try:
            for sql, params in statements:
                self.connection.execute(sql, tuple(params))
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    async def many(self, queries: list[Statement]) -> list[list[dict[str, Any]]]:
        return [await self.all(sql, params) for sql, params in queries]

    def close(self) -> None:
        self.connection.close()
