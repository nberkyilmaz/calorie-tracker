import asyncio
import json
import unittest
from datetime import datetime, timezone

from calories import lifts, sleep, tools
from calories import sessions
from calories.service import Tracker
from calories.sqlite_store import SqliteStore

# 2 pm in Toronto on Thu Mar 5, 2026.
NOW = datetime(2026, 3, 5, 19, 0, tzinfo=timezone.utc)
TODAY = "2026-03-05"


class Case(unittest.TestCase):
    def setUp(self):
        self.store = SqliteStore()
        self.store.create_schema()
        self.now = NOW
        self.tracker = Tracker(self.store, lambda: self.now)

    def call(self, name, /, **arguments):
        return asyncio.run(tools.call(self.tracker, name, arguments))

    def rows(self, sql, *params):
        return asyncio.run(self.store.all(sql, params))

    def mornings(self):
        return asyncio.run(self.tracker.morning_points())


class WeighInTest(Case):
    def test_a_second_morning_weigh_in_replaces_the_first(self):
        self.call("log_weight", weight=160.4, kind="morning")
        reply = self.call("log_weight", weight=159.8, kind="morning", note="after the bathroom")
        self.assertIn("It replaces the 160.4 lb from that morning.", reply.text)
        self.assertEqual([lb for _, lb in self.mornings()], [159.8])
        self.assertEqual(len(self.rows("SELECT id FROM weigh_ins WHERE deleted_at IS NULL")), 1)

    def test_a_later_one_not_said_to_be_the_mornings_is_kept_beside_it(self):
        self.call("log_weight", weight=160.4)
        reply = self.call("log_weight", weight=163)
        self.assertEqual(reply.data["kind"], "other")
        self.assertIn("The 160.4 lb from that morning still counts", reply.text)
        self.assertEqual([lb for _, lb in self.mornings()], [160.4])

    def test_another_day_is_left_alone(self):
        self.call("log_weight", weight=161, date="yesterday")
        self.call("log_weight", weight=160)
        self.assertEqual([lb for _, lb in self.mornings()], [161, 160])

    def test_fix_the_last_one(self):
        self.call("log_weight", weight=160.4)
        reply = self.call("fix_entry", entry_id="last weigh-in", weight=159.8)
        self.assertEqual(reply.text, "Today's weigh-in is changed: 159.8 lb (morning), it was 160.4 lb (morning).")
        self.assertEqual([lb for _, lb in self.mornings()], [159.8])

    def test_a_bare_last_with_a_weight_is_the_weigh_in_not_the_food(self):
        self.call("log_weight", weight=160.4)
        self.call("log_food", items=[{"food": "Apple", "kcal": 95}])
        self.call("fix_entry", entry_id="last", weight=159.8)
        self.assertEqual([lb for _, lb in self.mornings()], [159.8])

    def test_by_its_number_from_the_days_detail(self):
        self.call("log_weight", weight=160.4)
        text = self.call("day_summary", detail=True).text
        self.assertIn("[#w1] 160.4 lb (morning)", text)
        self.call("remove_entry", entry_id="#w1")
        self.assertEqual(self.mornings(), [])
        self.assertTrue(self.call("remove_entry", entry_id="w1").error)

    def test_making_the_later_one_the_mornings(self):
        self.call("log_weight", weight=160.4)
        self.call("log_weight", weight=159.8, kind="other")
        self.call("fix_entry", entry_id="w2", kind="morning")
        self.assertEqual([lb for _, lb in self.mornings()], [159.8])

    def test_a_weight_nobody_has_is_refused(self):
        self.call("log_weight", weight=160.4)
        self.assertTrue(self.call("fix_entry", entry_id="last weigh-in", weight=16).error)
        self.assertEqual([lb for _, lb in self.mornings()], [160.4])


class FoodTest(Case):
    def test_last_is_still_the_last_food(self):
        self.call("log_food", items=[{"food": "Apple", "kcal": 95}])
        self.call("log_weight", weight=160.4)
        self.assertIn("Changed to Apple: 80", self.call("fix_entry", entry_id="last", kcal=80).text)
        self.assertIn("Removed Apple (80)", self.call("remove_entry", entry_id="last").text)

    def test_move_it_to_another_day(self):
        self.call("log_food", items=[{"food": "Apple", "kcal": 95}])
        self.call("fix_entry", entry_id="1", date="yesterday")
        self.assertEqual(self.rows("SELECT date, kcal FROM entries"), [{"date": "2026-03-04", "kcal": 95}])

    def test_nothing_that_fits_a_food_changes_nothing(self):
        self.call("log_food", items=[{"food": "Apple", "kcal": 95}])
        reply = self.call("fix_entry", entry_id="1", weight=80)
        self.assertTrue(reply.error)
        self.assertIn("for a food, give what changes", reply.text)

    def test_something_it_cannot_find(self):
        self.assertIn("Nothing logged under last", self.call("fix_entry", entry_id="last", kcal=80).text)
        self.assertIn("Nothing logged under yesterday's lunch", self.call("remove_entry", entry_id="yesterday's lunch").text)


class SetTest(Case):
    def setUp(self):
        super().setUp()
        self.call("log_lifts", items=[
            {"exercise": "incline bench press", "sets": 3, "reps": 8, "weight": 100},
            {"exercise": "bench press", "sets": 3, "reps": 8, "weight": 100},
        ])

    def workout(self):
        return self.rows("SELECT summary, details FROM workouts WHERE deleted_at IS NULL")

    def test_fix_changes_the_row_and_the_workout_it_is_written_in(self):
        self.assertEqual(self.workout()[0]["summary"], "Gym: push")
        reply = self.call("fix_entry", entry_id="last set", weight=110, reps=6)
        self.assertIn("bench press 3 x 6 at 110 lb, it was bench press 3 x 8 at 100 lb", reply.text)
        self.assertEqual(self.workout(), [{
            "summary": "Gym: push",
            "details": "Gym: incline bench press 3 x 8 at 100 lb; bench press 3 x 6 at 110 lb",
        }])

    def test_remove_one_then_the_other(self):
        self.call("remove_entry", entry_id="g2")
        self.assertEqual(self.workout(), [
            {"summary": "Gym: push", "details": "Gym: incline bench press 3 x 8 at 100 lb"}
        ])
        self.call("remove_entry", entry_id="g1")
        self.assertEqual(self.workout(), [])

    def test_another_exercise(self):
        self.call("fix_entry", entry_id="g2", exercise="overhead press")
        self.assertEqual(self.workout()[0]["summary"], "Gym: push and shoulders")

    def test_move_a_set_to_yesterday(self):
        self.call("fix_entry", entry_id="g2", date="yesterday")
        self.assertEqual(self.rows("SELECT date, summary, details FROM workouts WHERE deleted_at IS NULL ORDER BY date"), [
            {"date": "2026-03-04", "summary": "Gym: push", "details": "Gym: bench press 3 x 8 at 100 lb"},
            {"date": TODAY, "summary": "Gym: push", "details": "Gym: incline bench press 3 x 8 at 100 lb"},
        ])

    def test_a_workout_takes_its_sets_with_it(self):
        self.call("fix_entry", entry_id="last workout", date="yesterday")
        self.assertEqual({r["date"] for r in self.rows("SELECT date FROM lifts")}, {"2026-03-04"})
        reply = self.call("remove_entry", entry_id="last workout")
        self.assertIn("with its 2 logged sets", reply.text)
        self.assertEqual(self.rows("SELECT id FROM lifts WHERE deleted_at IS NULL"), [])

    def test_a_walk_does_not_touch_the_sets(self):
        self.call("log_workout", summary="Walk, 30 min")
        self.call("fix_entry", entry_id="last workout", text="Walk, 45 min", kcal=150)
        self.call("remove_entry", entry_id="last workout")
        self.assertEqual(len(self.rows("SELECT id FROM lifts WHERE deleted_at IS NULL")), 2)

    def test_the_details_of_a_workout_told_in_words_stay(self):
        squat = [{"exercise": "squat", "sets": 3, "reps": 5, "weight_lb": 100}]
        told = "Legs felt heavy; squat 3 x 5 at 100 lb\nGym: back. Lat pulldown 3 x 10 at 100 lb"
        self.assertEqual(sessions.told(f"{told}\nGym: squat 3 x 5 at 100 lb", squat), told.split("\n"))
        self.assertEqual(sessions.told("Gym: squat 3 x 5 at 45.36 kg", squat), [])  # written while the log was in kg
        self.assertEqual(lifts.set_line("pull-up", 3, 6, 0), "pull-up 3 x 6 at bodyweight")


class NoteTest(Case):
    def test_fix_and_remove(self):
        self.call("log_event", text="Started creatine")
        self.call("fix_entry", entry_id="last note", text="Started creatine, 5 g a day", date="2026-03-02")
        self.assertEqual(self.rows("SELECT date, text FROM events"), [{"date": "2026-03-02", "text": "Started creatine, 5 g a day"}])
        self.assertIn("Removed the note: Started creatine, 5 g a day (Mon Mar 2).", self.call("remove_entry", entry_id="n1").text)

    def test_a_training_note_stays_one(self):
        self.call("log_event", text="Weak grip", about="training")
        self.call("fix_entry", entry_id="last gym note", text="Grip is fine now")
        self.assertEqual(self.rows("SELECT text FROM events"), [{"text": "Training note: Grip is fine now"}])


class SleepTest(Case):
    def test_log_a_night(self):
        reply = self.call("log_sleep", asleep="01:00", awake="08:30", feel=4)
        self.assertEqual(reply.text, "Logged last night: 7 h 30 min (01:00 to 08:30), felt 4 of 5.")
        self.assertEqual(self.rows("SELECT date, hours, feel FROM sleep"), [{"date": TODAY, "hours": 7.5, "feel": 4}])
        self.assertIn("Slept 7 h 30 min (01:00 to 08:30), felt 4 of 5.", self.call("day_summary").text)

    def test_on_the_page(self):
        for day, asleep, awake in (("2026-02-26", "23:30", "07:00"), ("2026-03-03", "00:30", "08:00"), ("2026-03-04", "23:40", "07:10")):
            self.call("log_sleep", asleep=asleep, awake=awake, date=day)
        self.call("log_sleep", hours=6, feel=3)
        shown = asyncio.run(self.tracker.overview())["sleep"]
        self.assertEqual(shown["last"], {"date": TODAY, "asleep": None, "awake": None, "hours": 6, "feel": 3})
        self.assertEqual(shown["week"], {"nights": 3, "hours": 7, "feel": 3, "asleep": "00:05", "awake": "07:35"})
        self.assertEqual((shown["last_week"]["hours"], len(shown["nights"])), (7.5, 4))

    def test_past_midnight_and_the_average(self):
        self.call("log_sleep", asleep="23:30", awake="07:00", date="yesterday")
        reply = self.call("log_sleep", asleep="05:00", awake="11:30")
        self.assertIn("Averaging 7 h over the last 2 nights logged.", reply.text)
        self.assertIn("Slept 7 h a night over 2 nights.", self.call("weekly_review").text)

    def test_saying_more_changes_the_same_night(self):
        self.call("log_sleep", asleep="01:00", awake="08:30")
        self.call("log_sleep", feel=2)
        reply = self.call("log_sleep", awake="08:00")
        self.assertEqual(reply.text, "Changed last night: 7 h (01:00 to 08:00), felt 2 of 5.")
        self.assertEqual(len(self.rows("SELECT id FROM sleep")), 1)

    def test_awake_for_part_of_it(self):
        self.call("log_sleep", asleep="01:00", awake="08:30", hours=6.5)
        self.assertEqual(self.rows("SELECT asleep, hours FROM sleep"), [{"asleep": "01:00", "hours": 6.5}])

    def test_only_the_hours(self):
        self.assertIn("Logged last night: 6 h 45 min.", self.call("log_sleep", hours=6.75).text)

    def test_what_does_not_add_up_is_not_logged(self):
        for arguments in (
            {"feel": 4}, {"asleep": "01:00"}, {"asleep": "09:00", "awake": "08:30"}, {"hours": 30}, {"hours": 7, "feel": 9},
            {"asleep": "late", "awake": "08:30"}, {"asleep": "01:00", "awake": "08:30", "hours": 9},
        ):
            self.assertTrue(self.call("log_sleep", **arguments).error, arguments)
        self.assertEqual(self.rows("SELECT id FROM sleep"), [])

    def test_fix_and_remove(self):
        self.call("log_sleep", asleep="01:00", awake="08:30", feel=4)
        self.assertIn("6 h 30 min (02:00 to 08:30), felt 4 of 5", self.call("fix_entry", entry_id="last night", asleep="02:00").text)
        self.assertIn("5 h", self.call("fix_entry", entry_id="last", hours=5).text)
        self.call("remove_entry", entry_id="s1")
        self.assertEqual(asyncio.run(self.tracker.nights(*[datetime(2026, 3, 5).date()] * 2)), [])

    def test_clock(self):
        self.assertEqual([sleep.clock(t) for t in ("1", "1:05", "11:30 pm", "12 am", "08.30")], ["01:00", "01:05", "23:30", "00:00", "08:30"])
        for bad in ("25:00", "soon", "13 pm"):
            self.assertRaises(ValueError, sleep.clock, bad)


class SchemaTest(unittest.TestCase):
    def test_every_field_of_fix_entry_is_read(self):
        fix = next(t for t in tools.TOOLS if t["name"] == "fix_entry")
        self.assertEqual(set(fix["inputSchema"]["properties"]), {"entry_id", *tools.FIX_NUMBERS, *tools.FIX_WORDS, *tools.FIX_LISTS})
        json.dumps(tools.TOOLS)


if __name__ == "__main__":
    unittest.main()
