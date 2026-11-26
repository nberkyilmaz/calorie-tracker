"""Where the rows live. Everything above this module talks to a `Store`, so the same code
runs on the laptop (SQLite) and in the Cloudflare Worker (D1, see worker/d1.py)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Protocol, Sequence

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

Statement = tuple[str, Sequence[Any]]


class Store(Protocol):
    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]: ...

    async def run(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        """Run one statement; returns the new row's id for an INSERT."""
        ...

    async def batch(self, statements: list[Statement]) -> None:
        """Run several statements as one transaction."""
        ...


async def one(store: Store, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
    rows = await store.all(sql, params)
    return rows[0] if rows else None


def schema_statements() -> list[str]:
    """schema.sql split into single statements (D1 runs one at a time)."""
    text = "\n".join(
        line for line in SCHEMA_PATH.read_text(encoding="utf-8").splitlines() if not line.strip().startswith("--")
    )
    return [part.strip() for part in text.split(";") if part.strip()]


class SqliteStore:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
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

    def close(self) -> None:
        self.connection.close()


def literal(value: Any) -> str:
    """A value written into SQL text, for the seed file handed to `wrangler d1 execute`."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def render(statements: list[Statement]) -> str:
    """Statements with their parameters filled in, one per line."""
    lines = []
    for sql, params in statements:
        parts = " ".join(sql.split()).split("?")
        if len(parts) - 1 != len(params):
            raise ValueError(f"{len(params)} parameters for {len(parts) - 1} placeholders in: {sql}")
        text = parts[0]
        for value, rest in zip(params, parts[1:]):
            text += literal(value) + rest
        lines.append(text.rstrip() + ";")
    return "\n".join(lines) + "\n"
