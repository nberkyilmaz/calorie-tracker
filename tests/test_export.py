import asyncio
import unittest
from datetime import datetime, timezone

from tests import FIXTURES

from calories.export import export_markdown
from calories.importer import import_text
from calories.service import Tracker
from calories.sqlite_store import SqliteStore

SAMPLE = (FIXTURES / "sample-log.md").read_text(encoding="utf-8")
LATER = datetime(2026, 3, 4, 23, 0, tzinfo=timezone.utc)  # Mar 4, 6 pm in Toronto


def run(coro):
    return asyncio.run(coro)


def store_from(text):
    store = SqliteStore()
    store.create_schema()
    log, findings, statements = import_text(text, "x.md")
    run(store.batch(statements))
    return store, log, findings


def snapshot(store):
    tracker = Tracker(store, lambda: LATER)
    days = run(tracker.overview(days=10))["days"]
    return {d["date"]: (d["kcal"], d["entries"], d["protein_g"], d["likely_low"], d["likely_high"]) for d in days}


class RoundTripTest(unittest.TestCase):
    def setUp(self):
        self.store, _, _ = store_from(SAMPLE)
        tracker = Tracker(self.store, lambda: LATER)
        # A day logged by voice, with macros per item, a weigh-in, a workout and a note.
        run(tracker.log_food([{"food": "Walnuts, 20 g"}, {"food": "Apple", "kcal": 95, "likely_kcal": 80, "protein_g": 0.5}]))
        run(tracker.log_weight(167.9))
        run(tracker.log_workout("Soccer, 1 h", 400))
        run(tracker.log_event("Very salty ramen for dinner"))
        run(tracker.save_meal("usual breakfast", [{"food": "Eggs, 3, no oil"}]))
        self.text = run(export_markdown(Tracker(self.store, lambda: LATER)))

    def test_reads_back_without_errors(self):
        _, log, findings = store_from(self.text)
        errors = [f for f in findings if f.level == "error"]
        self.assertEqual(errors, [], [(f.message, f.items) for f in errors])
        self.assertEqual(len(log.days), 4)
        self.assertFalse([w for w in log.warnings if "Unknown section" in w])

    def test_the_totals_survive(self):
        again, _, _ = store_from(self.text)
        self.assertEqual(snapshot(again), snapshot(self.store))

    def test_exporting_the_reimport_gives_the_same_text(self):
        again, _, _ = store_from(self.text)
        second = run(export_markdown(Tracker(again, lambda: LATER)))
        self.assertEqual(second, self.text)

    def test_what_it_contains(self):
        self.assertIn("### Sun Mar 1 - logged 2,100 kcal (items sum to about 2,020, rounded up)", self.text)
        self.assertIn("- Apple: 95 (likely 80)", self.text)
        self.assertIn("| Wed Mar 4 | 167.9 |", self.text)
        self.assertIn("Soccer, 1 h (about 400)", self.text)
        self.assertIn("- Very salty ramen for dinner (on Mar 4)", self.text)
        self.assertIn('- Saved meal "usual breakfast": Eggs, 3, no oil', self.text)
        self.assertIn("Other weight note: 171.2 lb at 11:15 PM on Mar 2, after dinner.", self.text)
        self.assertIn("| Walnuts | 330 per 50 g | 7 g protein |", self.text)

    def test_a_day_without_food_and_free_text_workouts_survive(self):
        later = datetime(2026, 3, 5, 14, 0, tzinfo=timezone.utc)
        tracker = Tracker(self.store, lambda: later)
        details = "Barbell row: warm-up, then 95 lb for 8\nSeated row: 100"
        run(tracker.log_workout("Gym: pull day", None, details, "2026-03-04"))
        run(tracker.log_weight(167.2))
        run(tracker.log_workout("Gym: legs", None, "Gym: squats 3 x 5\nLeg press, easy"))
        text = run(export_markdown(tracker))
        self.assertIn("| Thu Mar 5 | 167.2 | - | - | - | - | - | Gym: legs |", text)

        again, log, findings = store_from(text)
        self.assertEqual([f for f in findings if f.check == "summary"][0].level, "ok")
        self.assertEqual([w for w in log.warnings if "Barbell" in w or "Seated" in w], [])
        self.assertNotIn("2026-03-05", [d.date.isoformat() for d in log.days])  # not a day of 0 kcal
        mornings = run(again.all("SELECT lb FROM weigh_ins WHERE date = '2026-03-05' AND kind = 'morning'", ()))
        self.assertEqual([row["lb"] for row in mornings], [167.2])
        kept = {r["date"]: r["details"] or "" for r in run(again.all("SELECT date, details FROM workouts", ()))}
        for line in details.splitlines():
            self.assertIn(line, kept["2026-03-04"])
        self.assertIn("Gym: squats 3 x 5", kept["2026-03-05"])
        self.assertIn("Leg press, easy", kept["2026-03-05"])
        self.assertEqual(run(export_markdown(Tracker(again, lambda: later))), text)


if __name__ == "__main__":
    unittest.main()
