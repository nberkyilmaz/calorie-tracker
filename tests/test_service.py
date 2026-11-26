import asyncio
import json
import unittest
from datetime import datetime, timezone

from tests import FIXTURES

from calories.importer import import_text
from calories.service import Tracker, round_up
from calories.sqlite_store import SqliteStore

SAMPLE = (FIXTURES / "sample-log.md").read_text(encoding="utf-8")
# 6 pm in Toronto on Tue Mar 3, 2026 (still standard time: daylight time starts Mar 8).
EVENING = datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


def fresh(now=EVENING):
    store = SqliteStore()
    store.create_schema()
    _, _, statements = import_text(SAMPLE, "sample-log.md")
    run(store.batch(statements))
    return store, Tracker(store, lambda: now)


class LogFoodTest(unittest.TestCase):
    def test_works_out_calories_from_the_label(self):
        store, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Walnuts, 20 g"}]))
        self.assertFalse(reply.error)
        logged = reply.data["logged"][0]
        self.assertEqual(logged["kcal"], 135)  # 330 per 50 g -> 132, rounded up to 135
        self.assertEqual(logged["food"], "Walnuts")
        self.assertAlmostEqual(logged["protein_g"], 2.8)
        self.assertIn("(label)", reply.text)

    def test_counts_pieces(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Dates, 3"}]))
        self.assertEqual(reply.data["logged"][0]["kcal"], 200)  # 66 each -> 198 -> 200

    def test_a_number_under_the_label_is_raised(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Cheddar, 50 g", "kcal": 150}]))
        self.assertEqual(reply.data["logged"][0]["kcal"], 200)
        self.assertIn("raised to the label", reply.text)

    def test_an_estimate_is_kept_and_rounded_up(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Banana, 1 medium", "kcal": 104, "likely_kcal": 100}]))
        logged = reply.data["logged"][0]
        self.assertEqual((logged["kcal"], logged["kcal_likely_low"]), (105, 100))

    def test_an_unknown_food_without_calories_is_refused(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Mystery stew, one bowl"}]))
        self.assertTrue(reply.error)
        self.assertIn("estimate the calories", reply.text)

    def test_reports_the_running_total(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Walnuts, 20 g"}, {"food": "Apple", "kcal": 95}]))
        # Mar 3 already had 1,180; plus 135 and 95.
        self.assertIn("Today: 1,410 of 2,000, 590 left.", reply.text)

    def test_counts_against_a_weekly_limit(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Sardines, 1 can", "kcal": 190}]))
        self.assertIn("1 of 3 cans of sardines this week", reply.text)

    def test_logs_to_another_day(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Apple", "kcal": 95}], day="yesterday"))
        self.assertEqual(reply.data["date"], "2026-03-02")


class FixingTest(unittest.TestCase):
    def test_remove_the_last_item(self):
        _, tracker = fresh()
        run(tracker.log_food([{"food": "Apple", "kcal": 95}]))
        reply = run(tracker.remove_entry("last"))
        self.assertIn("Removed Apple (95)", reply.text)
        self.assertIn("1,180 of 2,000", reply.text)

    def test_fix_an_amount_recomputes_from_the_label(self):
        _, tracker = fresh()
        logged = run(tracker.log_food([{"food": "Walnuts, 20 g"}])).data["logged"]
        reply = run(tracker.fix_entry("last", grams=30))
        self.assertIn("Walnuts, 20 g", logged[0]["text"])
        self.assertIn(": 200 (label)", reply.text)  # 330 per 50 g x 30 = 198 -> 200

    def test_an_unknown_id(self):
        _, tracker = fresh()
        self.assertTrue(run(tracker.remove_entry("99999")).error)


class ReadingTest(unittest.TestCase):
    def test_day_summary_with_detail_lists_ids(self):
        _, tracker = fresh()
        reply = run(tracker.day_summary(detail=True))
        self.assertIn("Today: 1,180 of 2,000, 820 left.", reply.text)
        self.assertIn("[#", reply.text)
        self.assertIn("Likely 1,050 to 1,150.", reply.text)
        self.assertIn("Gym: back", reply.text)

    def test_find_food_with_an_amount(self):
        _, tracker = fresh()
        reply = run(tracker.find_food("greek yoghurt", grams=150))
        self.assertTrue(reply.text.startswith("Plain Greek yoghurt (label): 60 per 100 g"))
        self.assertIn("150 g comes to 90, 15 g protein.", reply.text)

    def test_find_food_not_there(self):
        _, tracker = fresh()
        self.assertIn("not in the food list", run(tracker.find_food("durian")).text)

    def test_friend_message(self):
        _, tracker = fresh()
        reply = run(tracker.friend_message("2026-03-02"))
        self.assertTrue(
            reply.text.startswith("Today's totals: calories = 1,250, protein = 90 g, fat = 50 g, carbs = 140 g, fiber = 12 g.")
        )
        self.assertIn("Eggs, 3 large, no oil", reply.text)

    def test_weekly_review(self):
        _, tracker = fresh()
        reply = run(tracker.weekly_review())
        self.assertIn("Week of Mar 2, so far (through Mon)", reply.text)
        self.assertIn("1 days logged, averaging 1,250", reply.text)

    def test_progress_says_what_it_still_needs(self):
        _, tracker = fresh()
        reply = run(tracker.progress())
        self.assertIn("Last morning weigh-in 168.6 lb on Mar 3.", reply.text)
        self.assertIn("Real maintenance: not yet", reply.text)

    def test_what_fits_prefers_protein(self):
        _, tracker = fresh()
        reply = run(tracker.what_fits(kcal_left=200, protein_short=30))
        self.assertTrue(reply.data["options"])
        best = reply.data["options"][0]
        self.assertLessEqual(best["kcal"], 200)
        self.assertIn(best["food"], {"Smoked salmon", "Plain Greek yoghurt", "Skinless chicken thigh meat"})

    def test_overview_is_json(self):
        _, tracker = fresh()
        data = run(tracker.overview())
        json.dumps(data)
        self.assertEqual(data["today"], "2026-03-03")
        self.assertEqual(len(data["days"]), 3)


class SettingsTest(unittest.TestCase):
    def test_set_and_use_a_target(self):
        _, tracker = fresh()
        run(tracker.set_targets(target_kcal=1900))
        tracker = Tracker(tracker.store, lambda: EVENING)
        self.assertIn("of 1,900", run(tracker.day_summary()).text)

    def test_the_day_follows_the_time_zone(self):
        # 03:30 UTC on Mar 4 is still Mar 3 in Toronto, and Mar 3 in Calgary too.
        late = datetime(2026, 3, 4, 3, 30, tzinfo=timezone.utc)
        _, tracker = fresh(late)
        self.assertEqual(str(run(tracker.today())), "2026-03-03")
        run(tracker.set_targets(timezone_name="UTC"))
        tracker = Tracker(tracker.store, lambda: late)
        self.assertEqual(str(run(tracker.today())), "2026-03-04")

    def test_instructions_carry_the_rules(self):
        _, tracker = fresh()
        text = run(tracker.instructions())
        self.assertIn("2,000 kcal", text)
        self.assertIn("Be conservative", text)


class RoundingTest(unittest.TestCase):
    def test_round_up(self):
        self.assertEqual([round_up(v) for v in (0, 1, 5, 132, 135.0, 135.2)], [0, 5, 5, 135, 135, 140])


if __name__ == "__main__":
    unittest.main()
