"""When a day ends, one gym session a day, and moving things to another day. Made-up numbers."""

import asyncio
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from calories import lifts, sessions, tools
from calories.service import Tracker
from calories.sqlite_store import SqliteStore
from calories.store import MIGRATIONS, SCHEMA_PATH, migrations_done, schema_statements

# Thu Mar 5, 2026, 6 pm in Toronto.
EVENING = datetime(2026, 3, 5, 23, 0, tzinfo=timezone.utc)
THURSDAY, FRIDAY = "2026-03-05", "2026-03-06"


class Case(unittest.TestCase):
    day_ends = 5

    def setUp(self):
        self.store = SqliteStore()
        self.store.create_schema()
        self.now = EVENING
        if self.day_ends:
            self.call("set_targets", day_ends=self.day_ends)

    def call(self, name, /, **arguments):
        # created_at is the database's own clock, which the tests don't run on.
        before = {table: self.top(table) for table in ("entries", "weigh_ins", "workouts", "lifts", "events", "sleep")}
        reply = asyncio.run(tools.call(Tracker(self.store, lambda: self.now), name, arguments))
        for table, top in before.items():
            self.store.connection.execute(f"UPDATE {table} SET created_at = ? WHERE id > ?", (self.now.strftime("%Y-%m-%dT%H:%M:%SZ"), top))
        return reply

    def top(self, table):
        return self.store.connection.execute(f"SELECT COALESCE(MAX(id), 0) FROM {table}").fetchone()[0]

    def rows(self, sql, *params):
        return [dict(row) for row in self.store.connection.execute(sql, params)]

    def at(self, hour, minute=0):
        """The clock in Toronto: 18 is Thursday evening, 25 is 1 am on Friday."""
        self.now = datetime(2026, 3, 5, 5, 0, tzinfo=timezone.utc) + timedelta(hours=hour, minutes=minute)

    def lift(self, exercise="leg press", weight=200, sets=3, reps=8, **more):
        return self.call("log_lifts", items=[{"exercise": exercise, "sets": sets, "reps": reps, "weight": weight}], **more)

    def gym(self):
        return self.rows("SELECT id, date, summary, details, started, ended, minutes, timing FROM workouts WHERE deleted_at IS NULL ORDER BY date, id")


class DayEndTest(Case):
    def test_past_midnight_it_is_still_the_day_before(self):
        self.at(25)
        reply = self.call("log_food", items=[{"food": "Toast", "kcal": 100}])
        self.assertIn("Today: 100 of", self.call("set_targets", target_kcal=2000) and self.call("day_summary").text)
        self.assertTrue(reply.text.endswith("It counts for Thursday, Mar 5: the day ends at 5 am."), reply.text)
        self.lift()
        self.call("log_event", text="Late dinner")
        self.call("log_weight", weight=160, kind="other")
        for table in ("entries", "lifts", "workouts", "events", "weigh_ins"):
            self.assertEqual([r["date"] for r in self.rows(f"SELECT date FROM {table}")], [THURSDAY], table)
        self.assertEqual(self.rows("SELECT time FROM entries"), [{"time": "01:00"}])

    def test_at_five_the_next_one_starts(self):
        for hour, minute, day in ((28, 59, THURSDAY), (29, 0, FRIDAY), (34, 0, FRIDAY)):
            self.at(hour, minute)
            self.assertEqual(self.call("log_event", text="x").error, False)
            self.assertEqual(self.rows("SELECT date FROM events ORDER BY id DESC LIMIT 1"), [{"date": day}])

    def test_the_calendars_date_said_at_one_am_is_the_evening_too(self):
        self.at(25)
        self.lift(date=FRIDAY)
        self.lift("squat", date="today")
        self.lift("leg curl", date="yesterday")
        self.assertEqual([r["date"] for r in self.rows("SELECT date FROM lifts ORDER BY id")], [THURSDAY, THURSDAY, "2026-03-04"])
        # Moving is different: then the date is the point.
        self.call("fix_entry", entry_id="g1", date=FRIDAY)
        self.assertEqual(self.rows("SELECT date FROM lifts WHERE id = 1"), [{"date": FRIDAY}])

    def test_logging_the_night_ends_the_day(self):
        self.at(27, 30)
        self.call("log_sleep", asleep="20:00", awake="03:00")  # up early, at 3:30
        self.assertEqual(self.rows("SELECT date FROM sleep"), [{"date": FRIDAY}])
        self.assertNotIn("It counts for", self.call("log_food", items=[{"food": "Toast", "kcal": 100}]).text)
        self.assertEqual(self.rows("SELECT date FROM entries"), [{"date": FRIDAY}])
        self.call("remove_entry", entry_id="last night")
        self.assertIn("Nothing logged yet", self.call("day_summary").text)

    def test_up_early_with_the_date_the_model_fills_in(self):
        self.call("log_sleep", asleep="01:00", awake="08:30")
        self.call("log_weight", weight=170, kind="morning")
        self.at(28, 15)
        for arguments in ({"asleep": "21:30", "awake": "04:00", "date": FRIDAY}, {"asleep": "21:30", "awake": "04:00", "date": "today"}, {"hours": 6.5}):
            self.store.connection.execute("DELETE FROM sleep WHERE date = ?", (FRIDAY,))
            self.call("log_sleep", **arguments)
            self.assertEqual([r["date"] for r in self.rows("SELECT date FROM sleep ORDER BY date")], [THURSDAY, FRIDAY], arguments)
            self.assertEqual(self.rows("SELECT asleep, awake FROM sleep WHERE date = ?", THURSDAY), [{"asleep": "01:00", "awake": "08:30"}])
        self.store.connection.execute("DELETE FROM sleep WHERE date = ?", (FRIDAY,))
        self.call("log_weight", weight=169, kind="morning")
        self.assertEqual(self.rows("SELECT date, lb FROM weigh_ins WHERE deleted_at IS NULL ORDER BY date"), [{"date": THURSDAY, "lb": 170}, {"date": FRIDAY, "lb": 169}])

    def test_at_one_am_a_correction_is_for_the_day_before(self):
        self.call("log_sleep", asleep="01:00", awake="08:30")
        self.call("log_weight", weight=170, kind="morning")
        self.at(25)
        self.call("log_sleep", hours=7, date=FRIDAY)
        self.call("log_weight", weight=169.4, kind="morning")
        self.assertEqual(self.rows("SELECT date, hours FROM sleep"), [{"date": THURSDAY, "hours": 7}])
        self.assertEqual(self.rows("SELECT date, lb FROM weigh_ins WHERE deleted_at IS NULL"), [{"date": THURSDAY, "lb": 169.4}])

    def test_last_nights_sleep_told_late_is_still_last_nights(self):
        self.at(25)
        self.call("log_sleep", asleep="01:00", awake="08:30")
        self.assertEqual(self.rows("SELECT date FROM sleep"), [{"date": THURSDAY}])
        self.call("log_event", text="x")
        self.assertEqual(self.rows("SELECT date FROM events"), [{"date": THURSDAY}])

    def test_the_setting(self):
        self.assertTrue(self.call("set_targets", day_ends=12).error)
        self.call("set_targets", day_ends=0)
        self.at(25)
        self.lift()
        self.assertEqual(self.rows("SELECT date FROM lifts"), [{"date": FRIDAY}])

    def test_the_model_is_told(self):
        def text():
            return asyncio.run(Tracker(self.store, lambda: self.now).instructions())
        self.assertIn("The owner's day ends at 5 am, not at midnight", text())
        self.call("set_targets", day_ends=0)
        self.assertNotIn("not at midnight", text())


class MidnightTest(Case):
    day_ends = 0

    def test_midnight_unless_they_choose(self):
        self.at(24, 5)
        self.call("log_food", items=[{"food": "Toast", "kcal": 100}])
        self.assertEqual(self.rows("SELECT date FROM entries"), [{"date": FRIDAY}])


class OneSessionTest(Case):
    def test_the_workout_joins_the_sets(self):
        self.lift()
        reply = self.call("log_workout", summary="Gym: legs", details="Felt strong", kcal_estimate=250)
        self.assertTrue(reply.text.startswith("Added to the gym session already logged that day: Gym: legs, about 250 kcal."), reply.text)
        self.assertEqual([(w["summary"], w["details"]) for w in self.gym()], [("Gym: legs", "Felt strong\nGym: leg press 3 x 8 at 200 lb")])

    def test_the_sets_join_the_workout(self):
        self.call("log_workout", summary="Gym: leg day with Alex")
        self.lift()
        self.assertEqual([w["summary"] for w in self.gym()], ["Gym: leg day with Alex"])

    def test_the_name_follows_what_is_added(self):
        self.lift()
        self.assertEqual(self.gym()[0]["summary"], "Gym: legs")
        self.lift("dumbbell lateral raise", 20)
        self.assertEqual(self.gym()[0]["summary"], "Gym: legs and shoulders")
        self.assertIn("dumbbell lateral raise 3 x 8 at 20 lb", self.gym()[0]["details"])
        self.call("remove_entry", entry_id="last set")
        self.assertEqual((self.gym()[0]["summary"], self.gym()[0]["details"]), ("Gym: legs", "Gym: leg press 3 x 8 at 200 lb"))

    def test_what_they_called_it_stays_in_the_name(self):
        for said, kept in (
            ("Gym: legs", "Gym: legs and shoulders"), ("Gym: bacak günü", "Gym: legs and shoulders"), ("Gym: leg day with Alex", "Gym: leg day with Alex, plus shoulders"),
            ("Gym: lower body", "Gym: lower body, plus shoulders"), ("Gym: full body", "Gym: full body"), ("Gym: first session", "Gym: first session (legs and shoulders)"),
            ("Gym", "Gym: legs and shoulders"), ("Gym: leg press, overhead press", "Gym: legs and shoulders"),
            ("Gym: legs; Walk, 20 min", "Gym: legs and shoulders; Walk, 20 min"),
        ):
            sets = [{"exercise": name, "sets": 3, "reps": 8, "weight_lb": 100} for name in ("leg press", "overhead press")]
            self.assertEqual(sessions.named(said, sets), kept)

    def test_a_curl_at_the_end_of_push_day(self):
        def day(*names):
            return lifts.trained([{"exercise": name, "sets": 3} for name in names])
        self.assertEqual(day("bench press", "chest fly", "hammer curl", "curl"), ["push"])
        self.assertEqual(day("hammer curl", "triceps pushdown"), ["arms"])
        self.assertEqual(day("bench press", "barbell row", "chest fly"), ["chest", "back"])
        self.assertEqual(day("bench press", "barbell row", "triceps pushdown"), ["push", "pull"])
        self.assertEqual(day("plank"), [])

    def test_a_list_of_exercises_from_before_gives_way_to_the_sets(self):
        # As the log used to write it: the first exercises only, one of them with a comma in its name.
        self.store.connection.executescript(f"""
            INSERT INTO workouts (date, summary, details) VALUES ('{THURSDAY}', 'Gym: leg press, overhead press, smith machine', 'Gym: lateral raise 3 x 12 at 20 lb');
            INSERT INTO lifts (date, exercise, sets, reps, weight_lb) VALUES ('{THURSDAY}', 'leg press', 3, 8, 200),
              ('{THURSDAY}', 'overhead press, smith machine', 3, 10, 80), ('{THURSDAY}', 'lateral raise', 3, 12, 20);
        """)
        self.lift("leg curl", 50)
        self.assertEqual([(w["summary"], w["details"]) for w in self.gym()], [(
            "Gym: legs and shoulders",
            "Gym: leg press 3 x 8 at 200 lb; overhead press, smith machine 3 x 10 at 80 lb; lateral raise 3 x 12 at 20 lb; leg curl 3 x 8 at 50 lb",
        )])

    def test_the_same_sets_are_not_saved_twice(self):
        self.lift()
        reply = self.lift()
        self.assertFalse(reply.error)
        self.assertIn("Already logged that day, so not saved twice: leg press 3 x 8 at 200 lb.", reply.text)
        self.assertEqual(len(self.rows("SELECT id FROM lifts")), 1)
        self.lift(again=True)
        self.assertEqual(len(self.rows("SELECT id FROM lifts")), 2)

    def test_set_by_set_is_never_a_repeat(self):
        for _ in range(3):
            self.assertNotIn("logged before", self.lift(sets=1).text)
        self.assertEqual(len(self.rows("SELECT id FROM lifts")), 3)
        self.assertIn("not saved twice", self.lift(sets=3).text)
        # Two more of them in one go are two more.
        self.call("log_lifts", items=[{"exercise": "leg press", "reps": 8, "weight": 200}] * 2)
        self.assertEqual(len(self.rows("SELECT id FROM lifts")), 5)

    def test_a_superset_is_saved_and_a_list_sent_twice_is_pointed_out(self):
        items = [{"exercise": "curl", "reps": 10, "weight": 40}, {"exercise": "triceps pushdown", "reps": 12, "weight": 50}]
        self.assertNotIn("logged before", self.call("log_lifts", items=items).text)
        for _ in range(2):
            self.assertIn("All of these were logged before that day. If it is the same list again", self.call("log_lifts", items=items).text)
        self.assertEqual(len(self.rows("SELECT id FROM lifts")), 6)

    def test_what_is_new_in_a_list_that_repeats_the_rest(self):
        self.lift()
        # What is new in a list that repeats the rest is saved.
        reply = self.call("log_lifts", items=[{"exercise": "leg press", "sets": 3, "reps": 8, "weight": 200}, {"exercise": "squat", "sets": 2, "reps": 5, "weight": 150}])
        self.assertIn("Logged squat 2 x 5", reply.text)
        self.assertIn("not saved twice: leg press", reply.text)
        self.assertEqual(len(self.rows("SELECT id FROM lifts")), 2)

    def test_a_session_told_as_exercises_keeps_them(self):
        """Rows from before have no `said`, and their exercises may never have been logged as sets."""
        for touch in (
            lambda: self.call("fix_entry", entry_id="last workout", kcal=250), lambda: self.call("fix_entry", entry_id="last workout", minutes=60),
            lambda: self.call("log_workout", summary="Gym"), lambda: self.call("move_entries", to="yesterday"),
        ):
            for name in ("Gym: bench press, squat, deadlift", "Gym: göğüs presi, şınav, mekik"):
                self.store.connection.execute("DELETE FROM workouts")
                self.store.connection.execute("INSERT INTO workouts (date, summary) VALUES (?, ?)", (THURSDAY, name))
                touch()
                self.assertEqual([w["summary"] for w in self.gym()], [name])
        # Nor do a few sets push it out, or take it with them.
        self.call("fix_entry", entry_id="last workout", text="Gym: bench press, squat, deadlift", date="today")
        self.lift("hammer curl", 30)
        self.assertEqual([w["summary"] for w in self.gym()], ["Gym: bench press, squat, deadlift"])
        self.call("remove_entry", entry_id="last set")
        self.assertEqual([w["summary"] for w in self.gym()], ["Gym: bench press, squat, deadlift"])

    def test_a_second_thing_said_adds_to_the_first(self):
        self.call("log_workout", summary="Gym: push, bench 3x8 at 135, dips to failure")
        self.call("log_workout", summary="Gym: legs")
        self.assertEqual([(w["summary"], w["details"]) for w in self.gym()], [("Gym: legs and push", "Gym: push, bench 3x8 at 135, dips to failure")])
        self.assertEqual(sessions.joined("Gym: push", "Gym: legs with Alex"), ("Gym: legs with Alex, plus push", None))
        self.assertEqual(sessions.joined("Gym: legs; Walk, 20 min", "Gym: legs and shoulders"), ("Gym: legs and shoulders; Walk, 20 min", None))

    def test_its_own_name_moves_along(self):
        self.call("log_workout", summary="Gym: push", date="yesterday")
        self.call("log_workout", summary="Gym: leg day with Alex, knee hurt on the last set")
        self.lift()
        self.call("move_entries", to="yesterday")
        (row,) = self.gym()
        self.assertEqual(row["summary"], "Gym: push and legs")
        self.assertIn("Gym: leg day with Alex, knee hurt on the last set", row["details"])

    def test_the_walk_first(self):
        self.lift("bench press", 100)
        self.call("log_workout", summary="Walk, 20 min; Gym: push")
        self.lift("dip", 10)
        (row,) = self.gym()
        self.assertEqual((row["summary"], row["details"]), ("Walk, 20 min; Gym: push", "Gym: bench press 3 x 8 at 100 lb; dip 3 x 8 at 10 lb"))
        self.assertIn("Moved the gym session", self.call("move_entries", to="yesterday").text)
        self.assertIn("with its 2 logged sets", self.call("remove_entry", entry_id="last workout").text)

    def test_lines_from_before_help_had_words_of_its_own(self):
        self.store.connection.executescript(f"""
            INSERT INTO workouts (date, summary, details) VALUES ('{THURSDAY}', 'Gym: chin-up', 'Gym: chin-up 3 x 8 at 0 lb; assisted dip 2 x 8 at 50 lb');
            INSERT INTO lifts (date, exercise, sets, reps, weight_lb) VALUES ('{THURSDAY}', 'chin-up', 3, 8, 0), ('{THURSDAY}', 'assisted dip', 2, 8, 50);
        """)
        self.lift("lat pulldown", 100)
        self.assertEqual(self.gym()[0]["details"], "Gym: chin-up 3 x 8 at bodyweight; assisted dip 2 x 8 with 50 lb of help; lat pulldown 3 x 8 at 100 lb")

    def test_a_walk_is_never_joined_but_the_same_one_twice_is_pointed_out(self):
        self.call("log_workout", summary="Walk, 30 min")
        self.assertIn("The same one was already logged that day", self.call("log_workout", summary="Walk, 30 min").text)
        self.assertEqual(len(self.gym()), 2)


class SameMomentTest(Case):
    """A model can call two tools at once, and each request reads before the other has written."""

    class Slow:
        def __init__(self, store):
            self.store = store

        def __getattr__(self, name):
            async def later(*arguments):
                await asyncio.sleep(0.002)
                return await getattr(self.store, name)(*arguments)
            return later

    def both(self):
        async def go():
            slow = self.Slow(self.store)
            return await asyncio.gather(
                tools.call(Tracker(slow, lambda: self.now), "log_lifts", {"items": [{"exercise": "leg curl", "sets": 3, "reps": 10, "weight": 50}]}),
                tools.call(Tracker(slow, lambda: self.now), "log_workout", {"summary": "Gym: leg day with Alex", "details": "Knee hurt", "minutes": 60, "kcal_estimate": 250}),
                tools.call(Tracker(slow, lambda: self.now), "log_lifts", {"items": [{"exercise": "squat", "sets": 3, "reps": 5, "weight": 150}]}),
            )
        self.assertFalse(any(reply.error for reply in asyncio.run(go())))

    def test_nothing_is_lost(self):
        for already in (False, True):
            self.store.connection.executescript("DELETE FROM lifts; DELETE FROM workouts;")
            if already:
                self.lift()
            self.both()
            (row,) = self.rows("SELECT * FROM workouts WHERE deleted_at IS NULL")
            self.assertEqual((row["summary"], row["kcal_estimate"], row["minutes"]), ("Gym: leg day with Alex", 250, 60))
            for part in ("Knee hurt", "leg curl 3 x 10 at 50 lb", "squat 3 x 5 at 150 lb", *(["leg press 3 x 8 at 200 lb"] if already else [])):
                self.assertEqual(row["details"].count(part), 1, part)


class TimesTest(Case):
    def times(self):
        return [tuple(w[k] for k in ("started", "ended", "minutes", "timing")) for w in self.gym()]

    def test_from_when_the_sets_are_logged(self):
        self.at(18, 5)
        self.lift()
        self.assertEqual(self.times(), [("18:05", "18:05", None, "logged")])
        for minute in (25, 60, 80):
            self.at(18, minute)
            self.lift("leg curl", 40 + minute)
        self.assertEqual(self.times(), [("18:05", "19:20", 75, "logged")])
        self.assertIn("Gym: legs, 1 h 15 min (18:05 to 19:20, going by when the sets were logged)", self.call("day_summary").text)
        # One more told in the evening isn't three more hours at the gym.
        self.at(22, 30)
        self.lift("calf raise", 90)
        self.assertEqual(self.times(), [("18:05", "19:20", 75, "logged")])

    def test_past_midnight(self):
        self.at(23, 30)
        self.lift()
        self.at(24, 40)
        self.lift("leg curl", 50)
        self.assertEqual(self.times(), [("23:30", "00:40", 70, "logged")])

    def test_what_they_say_wins(self):
        self.lift()
        self.call("log_workout", summary="Gym: legs", start="17:00", end="18:10")
        self.lift("leg curl", 50)
        self.assertEqual(self.times(), [("17:00", "18:10", 70, "said")])
        self.call("fix_entry", entry_id="last workout", end="18:30")
        self.assertEqual(self.times(), [("17:00", "18:30", 90, "said")])
        self.call("fix_entry", entry_id="last workout", minutes=60)
        self.assertEqual(self.times(), [("17:00", "18:00", 60, "said")])
        self.assertTrue(self.call("fix_entry", entry_id="last workout", start="18:00").error)

    def test_only_the_length_or_only_the_start(self):
        self.assertIn("Logged Walk, 45 min.", self.call("log_workout", summary="Walk", minutes=45).text)
        self.assertEqual(self.times(), [(None, None, 45, "said")])
        self.call("log_workout", summary="Gym: legs", start="5:30 pm")
        self.lift()
        self.assertEqual(self.times()[1], ("17:30", "18:00", 30, "logged"))

    def test_the_length_of_one_told_afterwards(self):
        self.lift()
        self.lift("leg curl", 50)
        self.assertIn("Gym: legs, 50 min.", self.call("log_workout", summary="Gym: legs", minutes=50).text)
        self.assertEqual(self.times(), [(None, None, 50, "said")])

    def test_times_said_after_it_was_all_logged_in_the_evening(self):
        for said, kept in (
            ({"end": "19:10"}, (None, "19:10", None, "said")), ({"start": "18:00"}, ("18:00", None, None, "logged")),
            ({"start": "18:00", "end": "19:10"}, ("18:00", "19:10", 70, "said")),
        ):
            self.store.connection.executescript("DELETE FROM lifts; DELETE FROM workouts;")
            self.at(22)
            self.lift()
            self.assertFalse(self.call("log_workout", summary="Gym: legs", **said).error, said)
            self.assertEqual(self.times(), [kept], said)

    def test_a_second_visit_the_same_day(self):
        self.at(8)
        self.lift()
        self.at(18, 30)
        self.assertFalse(self.call("log_workout", summary="Gym: pull", start="18:00").error)
        self.assertEqual(self.times(), [("18:00", None, None, "logged")])

    def test_sets_from_another_day_say_nothing_about_the_time(self):
        self.lift(date="yesterday")
        self.assertEqual(self.times(), [(None, None, None, None)])


class MoveTest(Case):
    day_ends = 0  # how things end up under the wrong day

    def test_the_session_with_its_sets_and_notes(self):
        self.at(25)
        self.call("log_workout", summary="Gym: legs")
        self.lift()
        self.lift("overhead press", 80)
        self.call("log_event", text="Plan: leg press 210", about="training")
        self.call("log_event", text="Started creatine")
        self.call("log_food", items=[{"food": "Toast", "kcal": 100}])
        reply = self.call("move_entries", to="yesterday")
        self.assertEqual(reply.text, "Moved the gym session (Gym: legs and shoulders, 2 entries) and 1 training note from Today to Yesterday.")
        self.assertEqual({r["date"] for r in self.rows("SELECT date FROM lifts")}, {THURSDAY})
        self.assertEqual([(w["date"], w["summary"]) for w in self.gym()], [(THURSDAY, "Gym: legs and shoulders")])
        self.assertEqual([r["date"] for r in self.rows("SELECT date FROM events ORDER BY id")], [THURSDAY, FRIDAY])
        self.assertEqual(self.rows("SELECT date FROM entries"), [{"date": FRIDAY}])

    def test_everything_before_a_time_joins_the_evening(self):
        self.at(23, 30)
        self.lift()
        self.call("log_food", items=[{"food": "Soup", "kcal": 200}])
        self.at(24, 20)
        self.lift("leg curl", 50)
        self.call("log_food", items=[{"food": "Toast", "kcal": 100}, {"food": "Jam", "kcal": 50}])
        self.at(34)
        self.call("log_weight", weight=160)
        self.call("log_food", items=[{"food": "Eggs", "kcal": 150}])
        self.assertEqual(len(self.gym()), 2)
        reply = self.call("move_entries", to=THURSDAY, date=FRIDAY, before="05:00")
        self.assertIn("Moved 2 foods and the gym session (Gym: legs) from Today to Yesterday.", reply.text)
        self.assertEqual(self.gym(), [{
            "id": 1, "date": THURSDAY, "summary": "Gym: legs", "details": "Gym: leg press 3 x 8 at 200 lb; leg curl 3 x 8 at 50 lb",
            "started": "23:30", "ended": "00:20", "minutes": 50, "timing": "logged",
        }])
        self.assertEqual([r["name"] for r in self.rows("SELECT name FROM entries WHERE date = ? ORDER BY position", THURSDAY)], ["Soup", "Toast", "Jam"])
        self.assertEqual([r["name"] for r in self.rows("SELECT name FROM entries WHERE date = ?", FRIDAY)], ["Eggs"])
        self.assertEqual(self.rows("SELECT date, kind FROM weigh_ins"), [{"date": FRIDAY, "kind": "morning"}])

    def test_everything_after_a_time_to_the_next_day(self):
        self.call("set_targets", day_ends=5)
        self.at(22)
        self.lift()
        self.call("log_food", items=[{"food": "Soup", "kcal": 200}])
        self.at(27)  # 3 am, under Thursday: an early start, it turns out
        self.lift("leg curl", 50)
        self.call("log_food", items=[{"food": "Toast", "kcal": 100}])
        self.at(34)
        self.call("log_food", items=[{"food": "Eggs", "kcal": 150}])
        self.call("move_entries", to="today", date="yesterday", after="02:00")
        self.assertEqual([(w["date"], w["details"]) for w in self.gym()], [
            (THURSDAY, "Gym: leg press 3 x 8 at 200 lb"), (FRIDAY, "Gym: leg curl 3 x 8 at 50 lb"),
        ])
        self.assertEqual([r["name"] for r in self.rows("SELECT name FROM entries WHERE date = ? ORDER BY position", FRIDAY)], ["Toast", "Eggs"])

    def test_a_very_full_day_stays_a_few_queries(self):
        self.at(12)
        self.call("log_food", items=[{"food": f"Bite {i}", "kcal": 10} for i in range(120)])
        for i in range(12):
            self.lift("squat", 100 + i)
        sent = []
        send = self.store.batch
        self.store.batch = lambda statements: (sent.append(len(statements)), send(statements))[1]
        self.call("move_entries", to="yesterday", after="10:00")
        self.assertLess(sum(sent), 12)
        rows = self.rows("SELECT name, date FROM entries ORDER BY position")
        self.assertEqual([r["name"] for r in rows], [f"Bite {i}" for i in range(120)])
        self.assertEqual({r["date"] for r in rows}, {"2026-03-04"})

    def test_back_and_forth_is_the_same_again(self):
        self.lift()
        self.lift("overhead press", 80)
        self.call("log_workout", summary="Gym: legs", details="Felt strong", minutes=60)
        before = self.gym(), self.rows("SELECT * FROM lifts")
        self.call("move_entries", to="yesterday")
        self.call("move_entries", to="today", date="yesterday")
        self.assertEqual((self.gym(), self.rows("SELECT * FROM lifts")), before)

    def test_two_sessions_told_in_words_keep_both_names(self):
        self.call("log_workout", summary="Gym: legs", date="yesterday", kcal_estimate=100)
        self.call("log_workout", summary="Gym: pull", kcal_estimate=150, details="Rows")
        self.call("move_entries", to="yesterday")
        self.assertEqual([(w["date"], w["summary"], w["details"]) for w in self.gym()], [("2026-03-04", "Gym: legs and pull", "Rows")])
        self.assertEqual(self.rows("SELECT kcal_estimate FROM workouts WHERE deleted_at IS NULL"), [{"kcal_estimate": 250}])

    def test_a_length_that_was_said_survives(self):
        self.at(23)
        self.lift()
        self.at(24, 30)
        self.call("log_workout", summary="Gym: legs", minutes=75)
        self.call("move_entries", to="yesterday")
        self.assertEqual([(w["date"], w["minutes"], w["timing"]) for w in self.gym()], [(THURSDAY, 75, "said")])

    def test_times_as_they_were_said(self):
        for time in ("7:30 pm", "19:45", "9 pm"):
            self.call("log_food", items=[{"food": "Snack", "kcal": 10}], time=time)
        self.assertEqual([r["time"] for r in self.rows("SELECT time FROM entries ORDER BY id")], ["19:30", "19:45", "21:00"])
        self.store.connection.execute("UPDATE entries SET time = '7:30' WHERE id = 1")  # as older rows can have it
        self.store.connection.execute("UPDATE entries SET time = 'late' WHERE id = 2")
        self.assertIn("Moved 2 foods", self.call("move_entries", to="yesterday", after="17:00").text)

    def test_a_window_across_midnight(self):
        self.call("set_targets", day_ends=5)
        for hour, food in ((22, "Soup"), (23.5, "Toast"), (25, "Jam"), (27, "Tea")):
            self.at(0, int(hour * 60))
            self.call("log_food", items=[{"food": food, "kcal": 10}])
        self.call("move_entries", to="2026-03-04", date=THURSDAY, after="23:00", before="02:00")
        self.assertEqual([r["name"] for r in self.rows("SELECT name FROM entries WHERE date = '2026-03-04' ORDER BY position")], ["Toast", "Jam"])

    def test_a_day_that_has_two_gym_rows_from_before(self):
        for arguments in ({}, {"after": "00:00"}):
            self.store.connection.executescript(f"""
                DELETE FROM lifts; DELETE FROM workouts;
                INSERT INTO workouts (date, summary, details, created_at) VALUES ('{THURSDAY}', 'Gym: bench press', 'Gym: bench press 3 x 8 at 100 lb', '2026-03-05T22:00:00Z'),
                  ('{THURSDAY}', 'Gym: push, 1 h', 'Felt good', '2026-03-05T23:00:00Z');
                INSERT INTO lifts (date, exercise, sets, reps, weight_lb, created_at) VALUES ('{THURSDAY}', 'bench press', 3, 8, 100, '2026-03-05T22:00:00Z');
            """)
            self.call("move_entries", to="yesterday", **arguments)
            (row,) = self.gym()
            self.assertEqual((row["date"], row["summary"]), ("2026-03-04", "Gym: push, 1 h"))
            self.assertEqual(sorted(row["details"].split("\n")), ["Felt good", "Gym: bench press 3 x 8 at 100 lb"])

    def test_one_morning_weigh_in_a_day(self):
        self.call("log_weight", weight=161, date="yesterday")
        self.at(8)
        self.call("log_weight", weight=160)
        self.call("move_entries", to="yesterday", after="07:00")
        self.assertEqual(self.rows("SELECT date, lb, kind FROM weigh_ins ORDER BY id"), [
            {"date": "2026-03-04", "lb": 161, "kind": "morning"}, {"date": "2026-03-04", "lb": 160, "kind": "other"},
        ])

    def test_what_has_no_time_stays_and_is_said(self):
        self.at(12)
        self.call("log_food", items=[{"food": "Soup", "kcal": 200}], date="2026-03-03")
        self.call("log_food", items=[{"food": "Bread", "kcal": 100}], date="2026-03-03", time="19:00")
        reply = self.call("move_entries", to="2026-03-02", date="2026-03-03", after="18:00")
        self.assertIn("Moved 1 food from Tue Mar 3 to Mon Mar 2. 1 thing stayed, because the log doesn't know what time it was.", reply.text)

    def test_what_makes_no_sense_moves_nothing(self):
        self.call("log_food", items=[{"food": "Soup", "kcal": 200}])
        for arguments in (
            {"to": "today"}, {"to": "yesterday"}, {"to": "2026-03-09", "after": "10:00"}, {"to": "yesterday", "after": "late"},
            {"to": "yesterday", "before": "05:00"},
        ):
            self.assertTrue(self.call("move_entries", **arguments).error, arguments)
        self.assertEqual(self.rows("SELECT date FROM entries"), [{"date": THURSDAY}])

    def test_one_fixed_to_a_day_that_has_a_session_joins_it(self):
        self.lift("leg curl", 50, date="yesterday")
        self.lift()
        reply = self.call("fix_entry", entry_id="last workout", date="yesterday")
        self.assertIn("Yesterday's workout is changed: Gym: legs", reply.text)
        self.assertEqual([(w["date"], w["details"]) for w in self.gym()], [("2026-03-04", "Gym: leg curl 3 x 8 at 50 lb; leg press 3 x 8 at 200 lb")])


class ProfileTest(Case):
    def test_height(self):
        self.store.connection.executescript(
            "INSERT INTO settings (key, value, source) VALUES ('height_cm', '181', 'import');"
            "INSERT INTO profile (value) VALUES ('Sam, 30, 5''11\" (181 cm)');"
        )
        self.assertTrue(self.call("set_targets", height_cm=18).error)
        self.call("set_targets", height_cm=180)
        text = self.call("about_me").text
        self.assertIn("Height 180 cm.", text)
        self.assertIn("(180 cm)", text)
        self.assertNotIn("181", text)
        # The owner's own: an import of the old log doesn't put it back.
        self.assertEqual(self.rows("SELECT source FROM settings WHERE key = 'height_cm'"), [{"source": "owner"}])


class MigrationTest(unittest.TestCase):
    """A database from before gets what schema.sql has now, with everything in it as it was."""

    def columns(self, db):
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'd1_%' AND name NOT LIKE 'sqlite_%'")]
        return {table: {row[1] for row in db.execute(f"PRAGMA table_info({table})")} for table in tables}

    def before(self):
        """The schema without what the migrations add."""
        text = SCHEMA_PATH.read_text(encoding="utf-8")
        for path in MIGRATIONS.glob("*.sql"):
            for statement in schema_statements(path):
                if statement.startswith("ALTER TABLE"):
                    column = statement.split()[5]
                    table = statement.split()[2]
                    start = text.index(f"CREATE TABLE IF NOT EXISTS {table} (")
                    end = text.index("\n);", start)
                    body = "\n".join(line for line in text[start:end].split("\n") if not line.strip().startswith(f"{column} "))
                    text = text[:start] + body.rstrip(",") + text[end:]
        return text

    def test_the_files_add_up_to_the_schema(self):
        old, new = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
        old.executescript(self.before())
        new.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertNotEqual(self.columns(old), self.columns(new))
        for path in sorted(MIGRATIONS.glob("*.sql")):
            for statement in schema_statements(path):
                old.execute(statement)
        self.assertEqual(self.columns(old), self.columns(new))

    def test_an_old_file_is_brought_up_to_date_when_it_is_opened(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            db = sqlite3.connect(path)
            db.executescript(self.before())
            db.execute("INSERT INTO workouts (date, summary) VALUES ('2026-03-01', 'Gym: legs')")
            db.commit()
            db.close()
            for _ in range(2):  # and opening it again changes nothing
                store = SqliteStore(path)
                store.create_schema()
                row = dict(store.connection.execute("SELECT * FROM workouts").fetchone())
                store.close()
                self.assertEqual((row["summary"], row["said"], row["minutes"]), ("Gym: legs", None, None))

    def test_the_schema_run_on_an_old_database_doesnt_hide_what_is_missing(self):
        db = sqlite3.connect(":memory:")
        db.executescript(self.before())
        db.executescript("".join(f"{statement};\n" for statement in [*schema_statements(), *migrations_done()]))
        done = {row[0] for row in db.execute("SELECT name FROM d1_migrations")}
        for path in MIGRATIONS.glob("*.sql"):
            adds = any(statement.startswith("ALTER") for statement in schema_statements(path))
            self.assertEqual(path.name in done, not adds, path.name)

    def test_a_new_database_has_them_already(self):
        db = sqlite3.connect(":memory:")
        db.executescript("".join(f"{statement};\n" for statement in [*schema_statements(), *migrations_done()]))
        self.assertEqual([row[0] for row in db.execute("SELECT name FROM d1_migrations ORDER BY id")], [p.name for p in sorted(MIGRATIONS.glob("*.sql"))])


if __name__ == "__main__":
    unittest.main()
