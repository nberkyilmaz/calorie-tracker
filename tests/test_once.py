import asyncio
import json
import unittest
from datetime import datetime, timezone

from calories import tools
from calories.once import Once
from calories.service import Tracker
from calories.sqlite_store import SqliteStore
from tests import FIXTURES
from calories.importer import import_text

NOW = datetime(2026, 3, 6, 19, 0, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


class Counting:
    """The database, counting the trips to it."""

    def __init__(self, store):
        self.store, self.trips, self.queries = store, 0, 0

    async def _go(self, n, answer):
        self.trips += 1
        self.queries += n
        return await answer

    def all(self, sql, params=()):
        return self._go(1, self.store.all(sql, params))

    def run(self, sql, params=()):
        return self._go(1, self.store.run(sql, params))

    def many(self, queries):
        return self._go(len(queries), self.store.many(queries))

    def batch(self, statements):
        return self._go(len(statements), self.store.batch(statements))


class OnceTest(unittest.TestCase):
    def setUp(self):
        store = SqliteStore()
        store.create_schema()
        run(store.batch(import_text((FIXTURES / "sample-log.md").read_text(encoding="utf-8"), "x.md")[2]))
        self.count = Counting(store)
        for name, arguments in (
            ("log_lifts", {"items": [{"exercise": "bench press", "sets": 3, "reps": 8, "weight": 100}]}), ("log_weight", {"weight": 170}),
            ("training_plan", {"split": ["push", "pull", "legs"], "plan": "Slowly"}), ("set_phase", {"kind": "cut", "goal_weight": 160, "start": "2026-03-01"}),
            ("exercise_setup", {"exercise": "bench press", "next_weight": 110}), ("log_waist", {"waist": 90}), ("log_event", {"text": "A cold"}),
        ):
            self.assertFalse(self.call(name, **arguments).error, name)

    def tracker(self):
        return Tracker(Once(self.count), lambda: NOW)

    def call(self, name, /, **arguments):
        return run(tools.call(self.tracker(), name, arguments))

    def trips(self, what):
        self.count.trips = self.count.queries = 0
        answer = run(what)
        self.assertLess(self.count.queries, 50)  # what the free plan allows in a request
        return self.count.trips, answer

    def test_the_page_takes_two_trips(self):
        trips, page = self.trips(self.tracker().overview())
        self.assertEqual(trips, 2)  # the settings and the foods, then everything else
        self.assertEqual(json.dumps(page), json.dumps(run(Tracker(self.count, lambda: NOW).overview())))

    def test_so_do_the_answers_that_are_heard(self):
        for name, arguments, most in (
            ("log_food", {"items": [{"food": "Soup", "kcal": 200}]}, 3), ("log_lifts", {"items": [{"exercise": "bench", "reps": 8, "weight": 105}]}, 3),
            ("lift_progress", {"day": "next"}, 2), ("day_summary", {}, 2), ("progress", {}, 2), ("exercise_setup", {"exercise": "bench"}, 2),
        ):
            trips, answer = self.trips(tools.call(self.tracker(), name, arguments))
            self.assertFalse(answer.error)
            self.assertLessEqual(trips, most, name)

    def test_what_was_written_is_seen(self):
        tracker = self.tracker()
        before = run(tracker.overview())
        run(tracker.log_food([{"food": "Soup", "kcal": 200}]))
        run(tracker.log_weight(168, kind="morning"))
        after = run(tracker.overview())
        self.assertEqual(after["days"][-1]["kcal"], 200)
        self.assertEqual(after["weights"]["points"][-1][1], 168)
        self.assertNotEqual(before["weights"]["points"], after["weights"]["points"])

    def test_rows_handed_out_are_copies(self):
        store = Once(self.count)
        run(store.all("SELECT * FROM lifts"))[0]["reps"] = 99
        self.assertEqual(run(store.all("SELECT * FROM lifts"))[0]["reps"], 8)


if __name__ == "__main__":
    unittest.main()
