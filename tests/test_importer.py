import asyncio
import json
import sqlite3
import unittest

from tests import FIXTURES

from calories.importer import import_text, settings_from
from calories.parse import parse
from calories.sqlite_store import SqliteStore
from calories.store import render, schema_statements

SAMPLE = (FIXTURES / "sample-log.md").read_text(encoding="utf-8")


def imported(store=None):
    store = store or SqliteStore()
    store.create_schema()
    _, _, statements = import_text(SAMPLE, "sample-log.md")
    asyncio.run(store.batch(statements))
    return store


def rows(store, sql):
    return asyncio.run(store.all(sql))


class SettingsTest(unittest.TestCase):
    def test_read_from_the_rules_and_profile(self):
        found = settings_from(parse(SAMPLE))
        self.assertEqual(found["target_kcal"], "2000")
        self.assertEqual(found["maintenance_kcal"], "2500-2600")
        self.assertEqual(found["protein_target_g"], "110-140")
        self.assertEqual(found["goal_kg"], "70")
        self.assertEqual(json.loads(found["weekly_limits"])[0]["word"], "sardines")
        self.assertTrue(found["friend_message_format"].startswith("Today's totals: calories = X"))


class ImportTest(unittest.TestCase):
    def test_counts(self):
        store = imported()
        count = lambda table: rows(store, f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
        self.assertEqual(count("entries"), 19)
        self.assertEqual(count("days"), 3)
        self.assertEqual(count("foods"), 13)
        self.assertEqual(count("weigh_ins"), 4)
        self.assertEqual(count("workouts"), 2)
        self.assertEqual(count("events"), 2)

    def test_a_rounded_day_keeps_its_rounding(self):
        day = rows(imported(), "SELECT kcal_stated, kcal_adjust FROM days WHERE date = '2026-03-01'")[0]
        self.assertEqual((day["kcal_stated"], day["kcal_adjust"]), (2100, 80))

    def test_entries_point_at_foods(self):
        found = rows(
            imported(),
            "SELECT f.name FROM entries e JOIN foods f ON f.id = e.food_id WHERE e.text = 'Walnuts, 10 g'",
        )
        self.assertEqual(found, [{"name": "Walnuts"}])

    def test_importing_twice_changes_nothing(self):
        store = imported()
        before = rows(store, "SELECT COUNT(*) AS n FROM entries")[0]["n"]
        imported(store)
        self.assertEqual(rows(store, "SELECT COUNT(*) AS n FROM entries")[0]["n"], before)
        self.assertEqual(rows(store, "SELECT COUNT(*) AS n FROM foods")[0]["n"], 13)

    def test_rows_logged_by_voice_survive_an_import(self):
        store = imported()
        walnuts = rows(store, "SELECT id FROM foods WHERE name = 'Walnuts'")[0]["id"]
        asyncio.run(
            store.run(
                "INSERT INTO entries (date, name, text, kcal, food_id, source) VALUES ('2026-03-04', 'Walnuts', 'Walnuts, 20 g', 140, ?, 'voice')",
                (walnuts,),
            )
        )
        imported(store)
        voice = rows(store, "SELECT kcal, food_id FROM entries WHERE source = 'voice'")
        self.assertEqual(voice, [{"kcal": 140, "food_id": walnuts}])

    def test_a_setting_the_owner_changed_is_kept(self):
        store = imported()
        asyncio.run(store.run("UPDATE settings SET value = '1900', source = 'owner' WHERE key = 'target_kcal'"))
        imported(store)
        self.assertEqual(rows(store, "SELECT value FROM settings WHERE key = 'target_kcal'"), [{"value": "1900"}])


class SeedSqlTest(unittest.TestCase):
    def test_the_rendered_sql_builds_the_same_database(self):
        _, _, statements = import_text(SAMPLE, "sample-log.md")
        script = "".join(s + ";\n" for s in schema_statements()) + render(statements)
        connection = sqlite3.connect(":memory:")
        connection.executescript(script)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 19)
        note = connection.execute("SELECT note FROM days WHERE date = '2026-03-03'").fetchone()[0]
        self.assertEqual(note, "conservative; real total likely 1,050 to 1,150")


if __name__ == "__main__":
    unittest.main()
