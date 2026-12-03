"""More than one person: whose log a request is for, and what each one is offered and told."""

import argparse
import asyncio
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from calories import __main__ as cli
from calories import tools
from calories.clock import local_now, zone_name
from calories.export import export_markdown
from calories.importer import import_text
from calories.service import Tracker
from calories.sqlite_store import SqliteStore
from calories.web import route, whose

NOW = datetime(2026, 3, 5, 19, 0, tzinfo=timezone.utc)
FIRST, SECOND = "token-of-the-first-person", "token-of-the-second-person"


def run(coro):
    return asyncio.run(coro)


def person(**settings):
    store = SqliteStore()
    store.create_schema()
    tracker = Tracker(store, lambda: NOW)
    if settings:
        run(tracker.save_settings(settings))
    return store


class WhoseTest(unittest.TestCase):
    def setUp(self):
        self.people = [(FIRST, person()), (SECOND, person(unit="kg", language="tr", extras="none"))]

    def request(self, method, path, body=None, token=None):
        header = {"authorization": f"Bearer {token}"}.get if token else {}.get
        url = f"https://example.test{path}"
        token, store = whose(url, header, self.people)
        return run(route(method, url, header, json.dumps(body) if body else "", store, token, now=lambda: NOW))

    def say(self, token, name, **arguments):
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
        return json.loads(self.request("POST", f"/mcp/{token}", message)[2])["result"]["content"][0]["text"]

    def test_each_token_opens_its_own_log(self):
        self.say(FIRST, "log_food", items=[{"food": "Apple", "kcal": 95}])
        self.say(SECOND, "log_food", items=[{"food": "Simit", "kcal": 280}])
        for token, food in ((FIRST, "Apple"), (SECOND, "Simit")):
            seen = json.loads(self.request("GET", "/api/overview", token=token)[2])
            self.assertEqual([item["text"] for item in seen["today_items"]], [food])

    def test_a_wrong_or_missing_token_opens_nobodys(self):
        self.assertEqual(self.request("GET", "/api/overview", token="wrong")[0], 401)
        self.assertEqual(self.request("GET", "/api/overview")[0], 401)
        self.assertEqual(self.request("POST", "/mcp/wrong", {"jsonrpc": "2.0", "id": 1, "method": "ping"})[0], 404)

    def test_a_database_without_a_token_stays_closed(self):
        self.people.append((None, person()))
        self.assertEqual(self.request("GET", "/api/overview", token="None")[0], 401)
        self.assertEqual(self.request("POST", "/mcp/", {"jsonrpc": "2.0", "id": 1, "method": "ping"})[0], 401)


class FoodAndWeightOnlyTest(unittest.TestCase):
    def setUp(self):
        self.store = person(unit="kg", language="tr", extras="none")
        self.tracker = Tracker(self.store, lambda: NOW)

    def call(self, name, /, **arguments):
        return run(tools.call(self.tracker, name, arguments))

    def test_no_gym_sleep_or_friend_tools(self):
        offered = tools.offered(run(self.tracker.targets()))
        names = {t["name"] for t in offered}
        self.assertEqual({t["name"] for t in tools.TOOLS} - names, {"log_lifts", "lift_progress", "log_workout", "log_sleep", "friend_message"})
        fields = next(t for t in offered if t["name"] == "fix_entry")["inputSchema"]["properties"]
        self.assertIn("weight", fields)
        self.assertNotIn("reps", fields)
        self.assertNotIn("asleep", fields)

    def test_everything_is_offered_by_default(self):
        self.assertEqual(tools.offered(run(Tracker(person()).targets())), tools.TOOLS)

    def test_what_the_model_is_told(self):
        text = run(self.tracker.instructions())
        self.assertIn("always answer in Turkish", text)
        self.assertIn("Say body weights in kg.", text)
        self.assertIn("hasn't chosen a daily target yet", text)
        for word in ("gym", "log_lifts", "log_sleep", "night"):
            self.assertNotIn(word, text)
        self.call("set_targets", target_kcal=1900, goal_kg=80)
        self.assertIn("The daily target is 1,900 kcal.", run(self.tracker.instructions()))

    def test_weights_in_kilos_all_the_way(self):
        for day, kg in (("2026-03-03", 90.5), ("2026-03-04", 90.3), ("2026-03-05", 90.1)):
            reply = self.call("log_weight", weight=kg, date=day)
        self.assertIn("Logged 90.1 kg, morning. 7-day average 90.3 over 3 mornings.", reply.text)
        self.assertIn("90.0 kg (morning), it was 90.1 kg", self.call("fix_entry", entry_id="last weigh-in", weight=90).text)
        self.call("set_targets", goal_kg=85)
        for name in ("progress", "weekly_review", "day_summary"):
            text = self.call(name).text
            self.assertIn(" kg", text)
            self.assertNotIn(" lb", text)

    def test_every_tenth_of_a_kilo_comes_back_as_it_was_said(self):
        targets = run(self.tracker.targets())
        for tenths in range(500, 1500):
            self.assertEqual(targets.weight(round(tenths / 10 * 2.20462, 1)), f"{tenths / 10:.1f} kg")

    def test_food_in_turkish(self):
        self.call("save_food", name="Süzme yoğurt", kcal=60, amount=100, unit="g", protein_g=10)
        self.call("save_food", name="Yumurta", kcal=70, amount=1, unit="piece")
        for said, kcal in (("suzme yogurt, 200 gr", 120), ("200 gram süzme yoğurt", 120), ("2 haşlanmış yumurta", 140), ("Yumurta, 3 adet", 210)):
            self.assertEqual(self.call("log_food", items=[{"food": said}]).data["logged"][0]["kcal"], kcal, said)
        foods = run(self.tracker.overview())["foods"]
        self.assertEqual([f["text"] for f in foods], [
            "Süzme yoğurt (etiket): 100 g = 60 kcal, 10 g protein.", "Yumurta (etiket): 1 adet = 70 kcal.",
        ])

    def test_the_evening_note_leaves_the_friend_out(self):
        self.call("log_food", items=[{"food": "Simit", "kcal": 280}])
        self.assertNotIn("friend", run(self.tracker.evening_note()).text)

    def test_istanbul(self):
        self.assertEqual({zone_name(z) for z in ("Istanbul", "İstanbul", "Türkiye")}, {"Europe/Istanbul"})
        self.assertEqual(local_now("Europe/Istanbul", NOW).hour, 22)


class CommandLineTest(unittest.TestCase):
    def test_a_new_persons_database(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "schema.sql"
            with mock.patch("builtins.print"):
                self.assertEqual(cli.main(["schema-sql", "--out", str(out), "--unit", "kg", "--language", "tr", "--extras", "none"]), 0)
            db = sqlite3.connect(":memory:")
            db.executescript(out.read_text(encoding="utf-8"))
            self.assertEqual(dict(db.execute("SELECT key, value FROM settings")), {"unit": "kg", "language": "tr", "extras": "none"})
            db.close()

    def test_the_backup_takes_everyones(self):
        people = {FIRST: person(), SECOND: person()}
        run(Tracker(people[SECOND], lambda: NOW).log_weight(150))

        def urlopen(request, timeout):
            path = request.full_url.removeprefix("https://example.test")
            token = request.get_header("Authorization").removeprefix("Bearer ")
            status, _, out = run(route(request.get_method(), request.full_url, {"authorization": f"Bearer {token}"}.get, "", people[token], token))
            assert status == 200, path
            return mock.MagicMock(__enter__=lambda s: mock.Mock(read=lambda: out.encode()))

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(cli, "DATA", Path(folder)), \
                mock.patch("urllib.request.urlopen", urlopen), mock.patch("builtins.print"):
            (Path(folder) / ".token").write_text(FIRST)
            (Path(folder) / ".token-2").write_text(SECOND + "\n")
            args = argparse.Namespace(url="https://example.test", out=Path(folder) / "backups", tries=1)
            self.assertEqual(cli._backup(args), 0)
            counts = {}
            for path in args.out.glob("*.db"):
                db = sqlite3.connect(path)
                counts[path.name[:-len("2026-03-05.db")]] = db.execute("SELECT COUNT(*) FROM weigh_ins").fetchone()[0]
                db.close()
            self.assertEqual(counts, {"calories-": 0, "calories-2-": 1})


class ExportTest(unittest.TestCase):
    def test_nights_survive_a_round_trip(self):
        tracker = Tracker(person(), lambda: NOW)
        run(tracker.log_sleep("01:00", "08:30", None, 4, "2026-03-04", "Woke up once"))
        run(tracker.log_sleep(None, None, 6.25, None, "2026-03-05"))
        text = run(export_markdown(tracker))
        self.assertIn("- Wed Mar 4: 7 h 30 min (01:00 to 08:30), felt 4 of 5. Woke up once", text)
        again = SqliteStore()
        again.create_schema()
        run(again.batch(import_text(text, "log.md")[2]))
        columns = "SELECT date, asleep, awake, hours, feel, note FROM sleep ORDER BY date"
        self.assertEqual(run(again.all(columns)), run(tracker.store.all(columns)))


if __name__ == "__main__":
    unittest.main()
