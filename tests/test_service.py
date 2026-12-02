import asyncio
import json
import unittest
from datetime import datetime, timezone

from tests import FIXTURES

from calories.importer import import_text
from calories.parse import leading_count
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
        self.assertIn("1 day logged, averaging 1,250", reply.text)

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

    def test_overview_carries_lifts_workouts_and_what_was_salty(self):
        store, tracker = fresh()
        run(store.run("INSERT INTO settings (key, value) VALUES ('lift_goals', '{\"bench press\": 225}')"))
        run(tracker.log_lifts([{"exercise": "Barbell row", "sets": 1, "reps": 8, "weight": 155}]))
        run(tracker.log_workout("Walk, 1 h", 200))
        run(tracker.log_food([{"food": "Smoked salmon, 75 g"}]))
        run(tracker.log_event("Creatine 5 g a day (3 to 5 g is enough)"))
        data = run(tracker.overview())
        json.dumps(data)
        lifts = {lift["name"]: lift for lift in data["lifts"]}
        self.assertEqual((lifts["barbell row"]["best_weight"], lifts["barbell row"]["best_date"]), (155, "2026-03-03"))
        self.assertEqual((lifts["bench press"]["goal"], lifts["bench press"]["estimated_max"]), (225.0, None))
        self.assertIn(("Walk, 1 h", 200), [(w["summary"], w["kcal_estimate"]) for w in data["workouts"]])
        self.assertEqual([lift["day"] for lift in data["lifts"]][:2], ["push", "pull"])
        self.assertIn({"date": "2026-03-03", "foods": ["Smoked salmon"]}, data["salty_days"])
        self.assertIn("Creatine 5 g a day", [event["short"] for event in data["events"]])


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


class SpokenAmountTest(unittest.TestCase):
    def test_the_amount_said_first(self):
        self.assertEqual(leading_count("Two eggs"), (2.0, "Eggs"))
        self.assertEqual(leading_count("half a shawarma wrap"), (0.5, "Shawarma wrap"))
        self.assertEqual(leading_count("3 sukkary dates"), (3.0, "Sukkary dates"))
        self.assertEqual(leading_count("150 grams of Greek yoghurt"), (None, "Greek yoghurt"))
        self.assertEqual(leading_count("250 ml almond milk"), (None, "Almond milk"))
        for name in ("2% milk latte", "Eggs", "2 cups of rice", "Tenderloin steak"):
            self.assertIsNone(leading_count(name), name)

    def test_said_or_typed_every_way_it_is_the_same(self):
        logged = set()
        for text in ("Medjool dates, 3", "Three medjool dates", "3 medjool dates", "Medjool dates, fresh, 3"):
            store, tracker = fresh()
            self.assertFalse(run(tracker.log_food([{"food": text}])).error, text)
            row = run(store.all("SELECT kcal, count, food_id FROM entries WHERE source = 'voice'", ()))[0]
            logged.add((row["kcal"], row["count"], row["food_id"]))
        self.assertEqual(len(logged), 1, logged)

    def test_a_weight_said_in_full_is_a_weight(self):
        for text in ("Medjool dates, 50 grams", "50 grams of medjool dates", "50 g medjool dates", "Medjool dates, 50 g"):
            store, tracker = fresh()
            self.assertFalse(run(tracker.log_food([{"food": text}])).error, text)
            row = run(store.all("SELECT kcal, grams, count FROM entries WHERE source = 'voice'", ()))[0]
            self.assertEqual((row["kcal"], row["grams"], row["count"]), (140, 50, None), text)
        store, tracker = fresh()
        run(tracker.log_food([{"food": "250 millilitres of almond milk"}]))
        self.assertEqual(run(store.all("SELECT kcal FROM entries WHERE source = 'voice'", ()))[0]["kcal"], 35)

    def test_a_number_in_a_name_is_left_alone(self):
        store, tracker = fresh()
        run(tracker.log_food([{"food": "7 up", "kcal": 140}]))
        self.assertEqual(run(store.all("SELECT name FROM entries WHERE source = 'voice'", ()))[0]["name"], "7 up")


class RoundingTest(unittest.TestCase):
    def test_round_up(self):
        self.assertEqual([round_up(v) for v in (0, 1, 5, 132, 135.0, 135.2)], [0, 5, 5, 135, 135, 140])


if __name__ == "__main__":
    unittest.main()


class VoiceDetailsTest(unittest.TestCase):
    def test_a_name_said_without_accents_still_matches(self):
        _, tracker = fresh()
        run(tracker.save_food("Liberté 0% Greek yoghurt", 70, 115, "g", protein_g=11))
        reply = run(tracker.log_food([{"food": "Liberte Greek yoghurt, 150 g"}]))
        self.assertFalse(reply.error)
        self.assertEqual(reply.data["logged"][0]["food"], "Liberté 0% Greek yoghurt")

    def test_bones_are_taken_off(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Chicken thighs, 3, skin off", "gross_grams": 290, "bone_grams": 51}]))
        logged = reply.data["logged"][0]
        self.assertEqual(logged["grams"], 239)
        self.assertEqual(logged["kcal"], 445)  # 185 per 100 g x 239 g = 442 -> 445

    def test_bones_heavier_than_the_plate(self):
        _, tracker = fresh()
        reply = run(tracker.log_food([{"food": "Chicken thighs", "gross_grams": 50, "bone_grams": 60}]))
        self.assertTrue(reply.error)

    def test_save_and_log_a_meal(self):
        _, tracker = fresh()
        run(tracker.save_meal("usual breakfast", [{"food": "Eggs, 3, no oil"}, {"food": "Unsweetened almond milk, 250 ml"}]))
        reply = run(tracker.log_meal("my usual breakfast"))
        self.assertFalse(reply.error)
        self.assertTrue(reply.text.startswith("usual breakfast: Logged Eggs, 3, no oil: 225"))
        self.assertEqual(len(reply.data["logged"]), 2)

    def test_an_unknown_meal_lists_the_saved_ones(self):
        _, tracker = fresh()
        run(tracker.save_meal("usual breakfast", [{"food": "Apple", "kcal": 95}]))
        reply = run(tracker.log_meal("dinner"))
        self.assertTrue(reply.error)
        self.assertIn("Saved meals: usual breakfast.", reply.text)

    def test_notes_are_short_enough_to_say(self):
        from calories.service import short_note

        self.assertEqual(
            short_note("Supplements: creatine 5 g per day since Mar 2 (3 to 5 g is enough; holds 1 to 2 lb of water)"),
            "Supplements: creatine 5 g per day since Mar 2",
        )
        self.assertEqual(
            short_note("Two big coffees (700 ml) may have raised the reading on Mar 2."),
            "Two big coffees may have raised the reading on Mar 2",
        )


class PositionTest(unittest.TestCase):
    def test_new_items_go_after_the_day_s_last(self):
        store, tracker = fresh()
        run(tracker.log_food([{"food": "Apple", "kcal": 95}, {"food": "Pear", "kcal": 100}]))
        rows = run(store.all("SELECT name, position FROM entries WHERE date = '2026-03-03' ORDER BY position"))
        self.assertEqual([r["position"] for r in rows], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual([r["name"] for r in rows[-2:]], ["Apple", "Pear"])


class NudgeTest(unittest.TestCase):
    def test_due_at_nine_in_the_evening_local(self):
        nine_pm = datetime(2026, 3, 4, 2, 10, tzinfo=timezone.utc)  # 21:10 in Toronto, Mar 3
        _, tracker = fresh(nine_pm)
        self.assertTrue(run(tracker.nudge_due()))
        _, tracker = fresh(EVENING)  # 18:00
        self.assertFalse(run(tracker.nudge_due()))

    def test_the_hour_can_change(self):
        store, tracker = fresh(EVENING)
        run(store.run("INSERT INTO settings (key, value) VALUES ('nudge_hour', '18')"))
        self.assertTrue(run(Tracker(store, lambda: EVENING).nudge_due()))

    def test_the_note(self):
        _, tracker = fresh()
        note = run(tracker.evening_note())
        self.assertTrue(note.text.startswith("Today: 1,180 of 2,000, 820 left. Protein 80 g of 110 to 140."))
        self.assertIn("Protein is 30 g short.", note.text)
        self.assertIn("For your friend: Today's totals: calories = 1,180", note.text)

    def test_nothing_logged(self):
        _, tracker = fresh(datetime(2026, 3, 5, 2, 0, tzinfo=timezone.utc))  # Mar 4, nothing logged
        self.assertTrue(run(tracker.evening_note()).text.startswith("Nothing logged today."))


class SmallerVoiceTest(unittest.TestCase):
    def test_amounts_said_as_words(self):
        from calories.parse import quantities

        self.assertEqual(quantities("Dates, three")[3], 3)
        self.assertEqual(quantities("Chicken shawarma wrap, half")[3], 0.5)
        self.assertEqual(quantities("Granola bar, a couple of")[3], 2)
        self.assertEqual(quantities("Apple, a big one")[3], 1)
        self.assertIsNone(quantities("Unsweetened almond milk, half a glass of 250 ml")[3])

    def test_the_restaurant_s_own_version_comes_first(self):
        _, tracker = fresh()
        run(tracker.save_food("Chicken kofta skewer", 280, 1, "piece", basis="estimate", place="Kabob House"))
        run(tracker.save_food("Chicken kofta skewer, homemade", 150, 1, "piece", basis="estimate"))
        reply = run(tracker.log_food([{"food": "Chicken kofta skewer, 2", "place": "Kabob House"}]))
        self.assertEqual(reply.data["logged"][0]["kcal"], 560)
        self.assertIn("at Kabob House", run(tracker.find_food("kofta")).text)


class LiftTest(unittest.TestCase):
    def test_log_and_progress_against_a_goal(self):
        store, tracker = fresh()
        run(store.run("INSERT INTO settings (key, value) VALUES ('lift_goals', '{\"bench press\": 225}')"))
        tracker = Tracker(store, lambda: EVENING)
        first = run(tracker.log_lifts([{"exercise": "Bench", "sets": 3, "reps": 8, "weight": 135}], day="2026-03-02"))
        self.assertIn("bench press 3 x 8 at 135 lb, estimated max 171; 54 lb from 225", first.text)
        second = run(tracker.log_lifts([{"exercise": "bench press", "sets": 3, "reps": 6, "weight": 155}]))
        self.assertIn("a new best (was 171)", second.text)
        progress = run(tracker.lift_progress("bench"))
        self.assertIn("bench press: best 155 lb x 6 on Mar 3, estimated max 186, up 15 since the first session; 39 lb to the 225 goal.", progress.text)

    def test_lifts_fill_in_the_day_s_gym_workout(self):
        store, tracker = fresh()
        # Mar 3 already has "Gym: back" from the import.
        run(tracker.log_lifts([{"exercise": "Lat pulldown", "sets": 3, "reps": 10, "weight": 100}]))
        rows = run(store.all("SELECT summary, details FROM workouts WHERE date = '2026-03-03'"))
        self.assertEqual(len(rows), 1)
        self.assertIn("Gym: lat pulldown 3 x 10 at 100 lb", rows[0]["details"])

    def test_the_goal_comes_from_the_profile(self):
        from calories.importer import settings_from
        from calories.parse import parse

        log = parse("## Profile\n\n- Fitness goals: bench press 225 lb, a faster 5 km\n", year=2026)
        self.assertEqual(json.loads(settings_from(log)["lift_goals"]), {"bench press": 225.0})
