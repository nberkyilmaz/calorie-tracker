import asyncio
import json
import unittest
from datetime import datetime, timezone

from tests import FIXTURES

from calories.importer import import_text
from calories.lifts import classify, mentioned
from calories.mcp import handle_message
from calories.service import Tracker
from calories.sqlite_store import SqliteStore

EVENING = datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc)  # Mar 3, 6 pm in Toronto
NOTE = "Weakest area is vertical pulling. Assisted pull-ups need help. Plan: open pull day with chin-ups, add lat pulldowns, then an overhead press."


def run(coro):
    return asyncio.run(coro)


def fresh():
    store = SqliteStore()
    store.create_schema()
    run(store.batch(import_text((FIXTURES / "sample-log.md").read_text(encoding="utf-8"), "x.md")[2]))
    return store, Tracker(store, lambda: EVENING)


class ClassifyTest(unittest.TestCase):
    def test_days(self):
        for name, day in {
            "bench press": "push", "incline dumbbell press": "push", "cable fly": "push", "skull crusher": "push",
            "rope pushdown": "push", "dips": "push", "upright row": "push", "overhead tricep extension": "push",
            "assisted pull-up": "pull", "barbell row": "pull", "lat pulldown": "pull", "rear delt fly": "pull",
            "ez-bar preacher curl": "pull", "rope hammer curl (cable)": "pull", "deadlift": "pull", "face pull": "pull",
            "leg press": "legs", "leg curl machine": "legs", "hip thrust machine": "legs", "romanian deadlift": "legs",
            "bulgarian split squat": "legs", "leg extension": "legs", "calf raise": "legs", "calf press": "legs",
        }.items():
            self.assertEqual(classify(name).day, day, name)
        self.assertIsNone(classify("plank"))

    def test_free_text(self):
        text = "Cable flies, 3 or 4 sets. Barbell skull crushers. Two good sets in a row. Lateral raises, 1 set of 8."
        self.assertEqual([e.name for e in mentioned(text)], ["chest fly", "skull crusher", "lateral raise"])


class GymTest(unittest.TestCase):
    def names(self, tracker, day):
        return [lift["name"] for lift in run(tracker.gym())["lifts"] if lift["day"] == day]

    def test_biggest_compound_first(self):
        store, tracker = fresh()
        run(store.run("INSERT INTO settings (key, value) VALUES ('lift_goals', '{\"bench press\": 225}')"))
        for name in ("cable fly", "incline dumbbell press", "hammer curl", "seated row", "barbell row", "leg curl", "squat"):
            run(tracker.log_lifts([{"exercise": name, "reps": 10, "weight": 50}]))
        run(tracker.log_workout("Gym: push", None, "Barbell skull crushers. Lateral raises, 1 set of 8."))
        self.assertEqual(self.names(tracker, "push"), ["bench press", "incline dumbbell press", "cable fly", "lateral raise", "skull crusher"])
        self.assertEqual(self.names(tracker, "pull"), ["barbell row", "lat pulldown", "seated row", "hammer curl"])
        self.assertEqual(self.names(tracker, "legs"), ["squat", "leg curl"])

    def test_a_training_note_goes_with_the_lifts_and_plans_them(self):
        _, tracker = fresh()
        run(tracker.log_lifts([{"exercise": "assisted pull-up", "sets": 2, "reps": 6, "weight": 20}]))
        self.assertIn("with the gym lifts", run(tracker.log_event(NOTE, about="training")).text)
        gym = run(tracker.gym())
        self.assertEqual(gym["notes"], [{"date": "2026-03-03", "text": NOTE}])
        planned = [lift["name"] for lift in gym["lifts"] if lift["status"] == "planned"]
        self.assertEqual(planned, ["overhead press", "chin-up"])
        # Done already, in words only: the sample log's "Lat pulldown 3 x 10 at 100 lb".
        self.assertEqual({x["name"]: x["status"] for x in gym["lifts"]}["lat pulldown"], "in words")
        data = run(tracker.overview())
        self.assertFalse([e for e in data["events"] if "vertical" in e["text"]])
        self.assertNotIn("vertical", run(tracker.weekly_review()).text)
        # Once it is done, it is no longer only planned.
        run(tracker.log_lifts([{"exercise": "chin-up", "sets": 3, "reps": 5, "weight": 0}]))
        self.assertEqual({x["name"]: x["status"] for x in run(tracker.gym())["lifts"]}["chin-up"], "logged")

    def test_pull_day_by_voice(self):
        _, tracker = fresh()
        run(tracker.log_lifts([{"exercise": "barbell row", "reps": 8, "weight": 175}]))
        run(tracker.log_lifts([{"exercise": "bench", "reps": 8, "weight": 135}]))
        run(tracker.log_event(NOTE, about="training"))
        text = run(tracker.lift_progress(day="pull")).text
        self.assertTrue(text.startswith("Pull, biggest first (last on Mar 3). chin-up: in the plan, no sets yet. barbell row: best 175 lb x 8"), text)
        self.assertIn("open pull day with chin-ups", text)
        self.assertNotIn("bench", text)

    def test_less_help_is_better_and_has_no_one_rep_max(self):
        _, tracker = fresh()
        run(tracker.log_lifts([{"exercise": "assisted pull-up", "reps": 6, "weight": 20}], day="2026-03-01"))
        more_help = run(tracker.log_lifts([{"exercise": "assisted pull-up", "reps": 8, "weight": 40}], day="2026-03-02")).text
        self.assertNotIn("best", more_help)
        self.assertNotIn("estimated", more_help)
        less_help = run(tracker.log_lifts([{"exercise": "assisted pull-up", "reps": 6, "weight": 10}])).text
        self.assertIn("with 10 lb of help, a new best (was 6 reps with 20 lb of help)", less_help)

    def test_the_change_is_best_set_against_best_set(self):
        _, tracker = fresh()
        for day, sets in (("2026-03-01", [(175, 8), (135, 10)]), ("2026-03-03", [(180, 8), (135, 10)])):
            for weight, reps in sets:
                run(tracker.log_lifts([{"exercise": "barbell row", "reps": reps, "weight": weight}], day=day))
        self.assertIn("up 6 since the first session", run(tracker.lift_progress("barbell row")).text)

    def test_bodyweight_needs_no_weight_but_a_bar_does(self):
        _, tracker = fresh()

        def call(exercise):
            message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "log_lifts", "arguments": {"items": [{"exercise": exercise, "sets": 3, "reps": 5}]}}}
            return json.dumps(run(handle_message(message, tracker)))

        self.assertIn("chin-ups 3 x 5 at bodyweight", call("chin-ups"))
        self.assertIn("reps and weight are needed", call("barbell row"))


if __name__ == "__main__":
    unittest.main()
