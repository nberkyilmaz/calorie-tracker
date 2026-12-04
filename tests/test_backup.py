import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import FIXTURES

from calories import backup
from calories.importer import import_text
from calories.service import Tracker
from calories.sqlite_store import SqliteStore
from calories.store import render
from calories.web import route

TOKEN = "t" * 32


def run(coro):
    return asyncio.run(coro)


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.store = SqliteStore()
        self.store.create_schema()
        run(self.store.batch(import_text((FIXTURES / "sample-log.md").read_text(encoding="utf-8"), "x.md")[2]))
        run(Tracker(self.store).log_lifts([{"exercise": "bench", "sets": 3, "reps": 8, "weight": 135}]))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "calories.db"

    def get(self, path, method="GET", token=TOKEN):
        headers = {"authorization": f"Bearer {token}"}
        status, _, body = run(route(method, f"https://x{path}", headers.get, "", self.store, TOKEN))
        if status != 200:
            raise OSError(f"HTTP {status}")
        return json.loads(body)

    def test_every_row_comes_back(self):
        with mock.patch.object(backup, "PAGE", 4):  # several pages for most tables
            saved = backup.copy(self.get, self.out)
        self.assertGreater(saved["entries"], 8)
        self.assertEqual(saved["lifts"], 1)
        copied = SqliteStore(self.out)
        self.addCleanup(copied.close)
        for table in backup.TABLES:
            rows = f"SELECT rowid, * FROM {table} ORDER BY rowid"
            if table in ("meta", "settings"):  # named by their key; the row number means nothing
                rows = f"SELECT * FROM {table} ORDER BY key"
            self.assertEqual(run(copied.all(rows)), run(self.store.all(rows)), table)

    def test_putting_it_back(self):
        backup.copy(self.get, self.out)
        before = {table: run(self.store.all(f"SELECT * FROM {table} ORDER BY 1")) for table in backup.TABLES}
        tracker = Tracker(self.store)
        run(tracker.log_lifts([{"exercise": "squat", "sets": 3, "reps": 5, "weight": 185}]))
        run(tracker.set_targets(target_kcal=1234))
        run(self.store.run("DELETE FROM weigh_ins"))
        self.store.connection.executescript(render(backup.restore(self.out)))
        self.assertEqual({table: run(self.store.all(f"SELECT * FROM {table} ORDER BY 1")) for table in backup.TABLES}, before)

    def test_only_a_copy_of_the_log_is_put_back(self):
        sqlite3.connect(self.out).close()
        with self.assertRaisesRegex(backup.BackupError, "not a copy of the log"):
            backup.restore(self.out)

    def test_a_copy_cut_short_leaves_the_last_good_one(self):
        self.out.write_bytes(b"the last good copy")
        calls = []

        def drops(path):
            calls.append(path)
            if len(calls) > 6:
                raise OSError("the connection dropped")
            return self.get(path)

        with self.assertRaises(OSError):
            backup.copy(drops, self.out)
        self.assertEqual(self.out.read_bytes(), b"the last good copy")
        self.assertEqual([p.name for p in self.out.parent.iterdir()], [self.out.name])

    def test_missing_rows_are_noticed(self):
        def forgets(path):
            answer = self.get(path)
            if "table=entries" in path:
                answer["rows"] = answer["rows"][:-1]
            return answer

        with self.assertRaisesRegex(backup.BackupError, "entries"):
            backup.copy(forgets, self.out)
        self.assertFalse(self.out.exists())

    def test_only_with_the_token_and_only_real_tables(self):
        for path in ("/api/backup", "/api/backup?table=entries"):
            with self.assertRaisesRegex(OSError, "401"):
                self.get(path, token="wrong")
        with self.assertRaisesRegex(OSError, "404"):
            self.get("/api/backup?table=sqlite_master")

    def test_the_dashboard_knows_when(self):
        self.assertIsNone(self.get("/api/overview")["last_backup"])
        stamp = self.get("/api/backup", "POST")["last_backup"]
        self.assertEqual(self.get("/api/overview")["last_backup"], stamp)


if __name__ == "__main__":
    unittest.main()
