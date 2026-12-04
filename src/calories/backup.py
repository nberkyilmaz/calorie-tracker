"""A full copy of the live database on this machine, as a SQLite file.

The server hands out its tables a page at a time (`dump`); `copy` puts them together, checks
the result, and only then gives it its final name. The copy opens like any other database:
`python cli.py serve --db data/backups/calories-2026-12-06.db`.
"""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from .store import SCHEMA_PATH, Statement, Store, schema_statements

PAGE = 400
TABLES = [m[1] for s in schema_statements() if (m := re.match(r"CREATE TABLE IF NOT EXISTS (\w+)", s))]


class BackupError(Exception):
    pass


async def dump(store: Store, table: str | None, after: int) -> dict[str, Any] | None:
    """Without a table, how many rows each has; with one, its next page. None for an unknown table."""
    if not table:
        counts = await store.many([(f"SELECT COUNT(*) AS n FROM {name}", ()) for name in TABLES])
        return {"tables": {name: rows[0]["n"] for name, rows in zip(TABLES, counts)}}
    if table not in TABLES:
        return None
    rows = await store.all(
        f"SELECT rowid AS _rowid, * FROM {table} WHERE rowid > ? ORDER BY rowid LIMIT {PAGE}", (after,)
    )
    return {"rows": rows, "next": rows[-1]["_rowid"] if len(rows) == PAGE else None}


def restore(path: Path) -> list[Statement]:
    """What puts a saved copy back over a database: every table the copy has, emptied and filled again.
    In the order of the schema, so that a food is there before the entries that point to it."""
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        have = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        tables = [table for table in TABLES if table in have]
        if not tables:
            raise BackupError(f"{path.name} is not a copy of the log")
        statements: list[Statement] = [(f"DELETE FROM {table}", ()) for table in reversed(tables)]
        for table in tables:
            cursor = db.execute(f"SELECT * FROM {table}")
            names = [column[0] for column in cursor.description]
            into = f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})"
            statements += [(into, row) for row in cursor]
        return statements
    finally:
        db.close()


def copy(get: Callable[[str], dict[str, Any]], out: Path) -> dict[str, int]:
    """Read everything through `get(path)` into a new SQLite file at `out`; rows per table."""
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name(out.name + ".partial")
    partial.unlink(missing_ok=True)
    expected = get("/api/backup")["tables"]
    missing = sorted(set(expected) - set(TABLES))
    if missing:
        raise BackupError(f"the server has tables this copy of the code doesn't know: {', '.join(missing)}")
    saved: dict[str, int] = {}
    db = sqlite3.connect(partial)
    try:
        db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        for table in expected:
            after: int | None = 0
            saved[table] = 0
            while after is not None:
                page = get(f"/api/backup?table={quote(table)}&after={after}")
                for row in page["rows"]:
                    row.pop("_rowid")
                    names = list(row)
                    db.execute(
                        f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
                        [row[name] for name in names],
                    )
                saved[table] += len(page["rows"])
                after = page["next"]
        db.commit()
        for table, count in expected.items():
            stored = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            # Something may be logged while this runs, so more is fine and fewer is not.
            if stored != saved[table] or stored < count:
                raise BackupError(f"{table}: {stored} rows saved, the server has {count}")
        if (state := db.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
            raise BackupError(f"the saved file is damaged: {state}")
    except BaseException:
        db.close()
        partial.unlink(missing_ok=True)
        raise
    db.close()
    os.replace(partial, out)
    return saved
