"""Command line: `python cli.py import`, `python cli.py seed-sql`, ...

Run from the repository root; `cli.py` puts `src/` on the path.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from .checks import Finding
from .importer import import_text
from .parse import Log
from .sqlite_store import SqliteStore
from .store import migrations_done, render, schema_statements
from .text import short_date

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
DEFAULT_LOG = DATA / "calorie-log.md"
DEFAULT_DB = DATA / "calories.db"


def main(argv: list[str] | None = None) -> int:
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="calories", description="The calorie log, kept somewhere permanent.")
    commands = parser.add_subparsers(dest="command", required=True)

    imp = commands.add_parser("import", help="read an exported log into the local database")
    imp.add_argument("log", nargs="?", type=Path, default=DEFAULT_LOG)
    imp.add_argument("--db", type=Path, default=DEFAULT_DB)
    imp.add_argument("--snapshot", action="store_true", help="also keep a dated copy in data/snapshots/")
    imp.add_argument("--year", type=int, help="the year, if the log has no 'Last updated' line")

    seed = commands.add_parser("seed-sql", help="write the import as SQL for `wrangler d1 execute --file`")
    seed.add_argument("log", nargs="?", type=Path, default=DEFAULT_LOG)
    seed.add_argument("--out", type=Path, default=DATA / "seed.sql")
    seed.add_argument("--schema", action="store_true", help="put the schema first (a new, empty database)")
    seed.add_argument("--year", type=int)

    exp = commands.add_parser("export", help="write the whole log as Markdown (the importer reads it back)")
    exp.add_argument("--db", type=Path, default=DEFAULT_DB)
    exp.add_argument("--out", type=Path, default=None, help="defaults to data/exports/calorie-log-<date>.md")

    schema = commands.add_parser("schema-sql", help="write the schema alone, for a new database (one that exists gets migrations/)")
    schema.add_argument("--out", type=Path, default=DATA / "schema.sql")
    schema.add_argument("--unit", choices=["lb", "kg"], help="for a new person: what they weigh themselves in")
    schema.add_argument("--language", choices=["tr"], help="for a new person: what they speak, when it isn't English")
    schema.add_argument("--extras", help="for a new person: of gym,sleep,friend the ones they want, or none")

    back = commands.add_parser("backup", help="save a checked copy of the live database in data/backups/")
    back.add_argument("--url", help="the Worker's address; defaults to the one in data/.url")
    back.add_argument("--out", type=Path, default=DATA / "backups")
    back.add_argument("--tries", type=int, default=5, help="the network may not be up yet when a schedule runs this")

    put_back = commands.add_parser("restore-sql", help="turn a backup into SQL that puts it back over a D1 database")
    put_back.add_argument("backup", type=Path, help="data/backups/calories-<date>.db")
    put_back.add_argument("--out", type=Path, default=DATA / "restore.sql")

    serve = commands.add_parser("serve", help="run the connector and the dashboard on this machine")
    serve.add_argument("--db", type=Path, default=DEFAULT_DB)
    serve.add_argument("--port", type=int, default=8787)
    serve.add_argument("--token", help="defaults to $CALORIES_TOKEN, or a new random one")

    stdio = commands.add_parser("stdio", help="the connector over stdin/stdout, for a local MCP client")
    stdio.add_argument("--db", type=Path, default=DEFAULT_DB)

    args = parser.parse_args(argv)
    if args.command == "import":
        return asyncio.run(_import(args))
    if args.command == "seed-sql":
        return _seed_sql(args)
    if args.command == "export":
        return asyncio.run(_export(args))
    if args.command == "schema-sql":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        chosen = [(key, value) for key in ("unit", "language", "extras") if (value := getattr(args, key))]
        settings = render([
            ("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", pair)
            for pair in chosen
        ])
        args.out.write_bytes(("".join(f"{statement};\n" for statement in [*schema_statements(), *migrations_done()]) + settings.lstrip()).encode("utf-8"))
        print(f"Wrote {_shown(args.out)}")
        return 0
    if args.command == "backup":
        return _backup(args)
    if args.command == "restore-sql":
        from .backup import BackupError, restore

        if not args.backup.is_file():
            print(f"No backup at {_shown(args.backup)}")
            return 2
        try:
            statements = restore(args.backup)
        except BackupError as error:
            print(error)
            return 2
        args.out.write_bytes(render(statements).encode("utf-8"))
        print(f"Wrote {_shown(args.out)}: {len(statements)} statements")
        return 0
    if args.command == "serve":
        from .local import serve as run_server

        return run_server(args.db, args.port, args.token)
    if args.command == "stdio":
        from .local import stdio as run_stdio

        return run_stdio(args.db)
    return 2


async def _import(args: argparse.Namespace) -> int:
    if not args.log.exists():
        print(f"No log at {_shown(args.log)}")
        return 2
    raw = args.log.read_bytes()
    text = raw.decode("utf-8-sig")
    log, findings, statements = import_text(text, args.log.name, year=args.year)
    store = SqliteStore(args.db)
    store.create_schema()
    await store.batch(statements)
    store.close()
    print(report(log, findings, args.log))
    if args.snapshot:
        path, made = snapshot(raw, log, DATA / "snapshots")
        print(f"{'Saved a copy as' if made else 'Already saved as'} {_shown(path)}")
    print(f"Wrote {_shown(args.db)}")
    return 1 if any(f.level == "error" for f in findings) else 0


async def _export(args: argparse.Namespace) -> int:
    from .export import export_markdown
    from .service import Tracker

    store = SqliteStore(args.db)
    store.create_schema()
    tracker = Tracker(store)
    text = await export_markdown(tracker)
    out = args.out or DATA / "exports" / f"calorie-log-{await tracker.today()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(text.encode("utf-8"))
    store.close()
    print(f"Wrote {_shown(out)}")
    return 0


def _backup(args: argparse.Namespace) -> int:
    """Everyone's log: the token in data/.token, and data/.token-2 and so on for more people."""
    import json
    import time
    from datetime import datetime
    from urllib.request import Request, urlopen

    from .backup import copy

    args.out.mkdir(parents=True, exist_ok=True)

    def note(line: str) -> None:
        if sys.stdout:  # None when a schedule runs it without a window
            print(line)
        with (args.out / "backup.log").open("a", encoding="utf-8") as log:
            log.write(f"{datetime.now():%Y-%m-%d %H:%M} {line}\n")

    try:
        url = (args.url or (DATA / ".url").read_text(encoding="utf-8")).strip().rstrip("/")
        tokens = {"": (DATA / ".token").read_text(encoding="utf-8").strip()}
        for path in sorted(DATA.glob(".token-*")):
            tokens[path.name.removeprefix(".token")] = path.read_text(encoding="utf-8").strip()
    except OSError as error:
        note(f"FAILED: {error}")
        return 2

    def save(person: str, token: str) -> bool:
        def call(path: str, method: str = "GET") -> dict:
            headers = {"Authorization": f"Bearer {token}", "User-Agent": "calorie-tracker-backup"}
            with urlopen(Request(url + path, headers=headers, method=method), timeout=60) as response:
                return json.loads(response.read())

        out = args.out / f"calories{person}-{date.today()}.db"
        for attempt in range(1, args.tries + 1):
            try:
                saved = copy(call, out)
                call("/api/backup", "POST")
                note(
                    f"Saved {_shown(out)}: {saved['entries']} entries, {saved['weigh_ins']} weigh-ins, "
                    f"{saved['lifts']} sets, {saved.get('sleep', 0)} nights"
                )
                return True
            except Exception as error:  # any failure has to end up in the log, whatever it is
                note(f"FAILED {out.name} (try {attempt} of {args.tries}): {type(error).__name__}: {error}")
                if attempt < args.tries:
                    time.sleep(60)
        return False

    return 0 if all([save(person, token) for person, token in tokens.items()]) else 1


def _seed_sql(args: argparse.Namespace) -> int:
    text = args.log.read_bytes().decode("utf-8-sig")
    log, findings, statements = import_text(text, args.log.name, year=args.year)
    body = render(statements)
    if args.schema:
        body = "".join(statement + ";\n" for statement in [*schema_statements(), *migrations_done()]) + body
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(body.encode("utf-8"))  # LF only: CRLF would end up inside stored text
    print(report(log, findings, args.log))
    print(f"Wrote {len(statements)} statements to {_shown(args.out)}")
    return 1 if any(f.level == "error" for f in findings) else 0


def snapshot(raw: bytes, log: Log, folder: Path) -> tuple[Path, bool]:
    """A dated copy of the export, unless the same bytes are already saved under that date."""
    stamp = (log.updated or date.today()).isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        name = f"{stamp}-calorie-log.md" if number == 1 else f"{stamp}-calorie-log-{number}.md"
        path = folder / name
        if not path.exists():
            path.write_bytes(raw)
            return path, True
        if path.read_bytes() == raw:
            return path, False
        number += 1


def report(log: Log, findings: list[Finding], source: Path) -> str:
    entries = log.entries()
    matched = sum(1 for entry in entries if entry.food_id)
    labels = sum(1 for food in log.foods if food.basis == "label")
    morning = sum(1 for weigh in log.weigh_ins if weigh.kind == "morning")
    span = f" ({short_date(log.days[0].date)} to {short_date(log.days[-1].date)})" if log.days else ""
    lines = [
        f"Read {_shown(source)}" + (f", last updated {log.updated_text}" if log.updated_text else ""),
        f"  {len(log.days)} days{span}, {len(entries)} entries ({matched} matched to a food)",
        f"  {labels} label foods, {len(log.foods) - labels} estimates, {len(log.weigh_ins)} weigh-ins "
        f"({morning} morning), {len(log.events)} events",
        "",
        "Checks",
    ]
    for finding in findings:
        lines.append(f"  {finding.level:<5} {finding.message}")
        for item in finding.items:
            lines.append(f"          {item}")
    sources = top_sources(log)
    if sources:
        total = sum(entry.kcal for entry in entries) or 1
        lines += ["", "Where the calories went"]
        for name, kcal, days in sources[:6]:
            lines.append(f"  {name:<34} {kcal:>6,} kcal  {kcal / total:>5.1%}  on {days} day(s)")
    return "\n".join(lines)


def top_sources(log: Log) -> list[tuple[str, int, int]]:
    names = {food.id: food.name for food in log.foods}
    kcal: dict[str, int] = defaultdict(int)
    days: dict[str, set] = defaultdict(set)
    for entry in log.entries():
        name = names.get(entry.food_id, entry.name)
        kcal[name] += entry.kcal
        days[name].add(entry.date)
    return sorted(((name, kcal[name], len(days[name])) for name in kcal), key=lambda item: -item[1])


def _shown(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(path)


if __name__ == "__main__":
    sys.exit(main())
