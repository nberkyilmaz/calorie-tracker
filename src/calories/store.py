"""Where the rows live. Everything above this module talks to a `Store`, so the same code
runs on the laptop (SQLite, `sqlite_store.py`) and in the Cloudflare Worker (D1, `d1.py`).

Nothing here imports sqlite3: the Worker's Python has no use for it."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, Sequence

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"  # for databases that exist already; not in the Worker

Statement = tuple[str, Sequence[Any]]
Written = tuple[int, int | None]


class Store(Protocol):
    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]: ...

    async def run(self, sql: str, params: Sequence[Any] = ()) -> int | None:
        """Run one statement; returns the new row's id for an INSERT."""
        ...

    async def batch(self, statements: list[Statement]) -> list[Written]:
        """Run several statements as one transaction; how many rows each changed, and the id of a new one."""
        ...

    async def many(self, queries: list[Statement]) -> list[list[dict[str, Any]]]:
        """Several reads in one round trip; one list of rows per query."""
        ...


async def one(store: Store, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
    rows = await store.all(sql, params)
    return rows[0] if rows else None


def schema_statements(path: Path = SCHEMA_PATH) -> list[str]:
    """schema.sql, or a migration, split into single statements (D1 runs one at a time)."""
    text = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.strip().startswith("--"))
    return [part.strip() for part in text.split(";") if part.strip()]


def migrations_done() -> list[str]:
    """What a database made from schema.sql tells wrangler: it has a migration's changes already. Run on a database from
    before, which schema.sql adds no columns to, it says nothing, and the migration still comes."""
    out = [
        "CREATE TABLE IF NOT EXISTS d1_migrations (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, "
        "applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)",
    ]
    for path in sorted(MIGRATIONS.glob("*.sql")):
        there = [
            f"EXISTS (SELECT 1 FROM pragma_table_info('{words[2]}') WHERE name = '{words[5]}')"
            for words in (statement.split() for statement in schema_statements(path)) if words[:2] == ["ALTER", "TABLE"]
        ]
        out.append(f"INSERT OR IGNORE INTO d1_migrations (name) SELECT '{path.name}' WHERE {' AND '.join(there) or '1'}")
    return out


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
