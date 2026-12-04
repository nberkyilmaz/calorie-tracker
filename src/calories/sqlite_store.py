"""The Store on this machine: a SQLite file (or memory, in the tests)."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Sequence

from .store import MIGRATIONS, SCHEMA_PATH, Statement, Written, schema_statements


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
        """The tables that are missing, and the columns a file from before a migration is missing."""
        self.connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        for path in sorted(MIGRATIONS.glob("*.sql")):
            for statement in schema_statements(path):
                added = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", statement)
                if not added or added[2] not in {row["name"] for row in self.connection.execute(f"PRAGMA table_info({added[1]})")}:
                    self.connection.execute(statement)
        self.connection.commit()

    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self.connection.execute(sql, tuple(params)).fetchall()]

    async def run(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        cursor = self.connection.execute(sql, tuple(params))
        self.connection.commit()
        return cursor.lastrowid

    async def batch(self, statements: list[Statement]) -> list[Written]:
        done = []
        try:
            for sql, params in statements:
                cursor = self.connection.execute(sql, tuple(params))
                done.append((max(0, cursor.rowcount), cursor.lastrowid))
            self.connection.commit()
            return done
        except Exception:
            self.connection.rollback()
            raise

    async def many(self, queries: list[Statement]) -> list[list[dict[str, Any]]]:
        return [await self.all(sql, params) for sql, params in queries]

    def close(self) -> None:
        self.connection.close()
