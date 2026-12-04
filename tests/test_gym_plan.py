"""Sets that differ, machines and plates, the split, the standing plan, and notes of every kind. Made-up numbers."""

import asyncio
import json
import unittest

from calories import lifts, machines, rotation, tools
from calories.export import export_markdown
from calories.service import Tracker
from tests.test_sessions import FRIDAY, THURSDAY, Case

SPLIT = ["push (no shoulders)", "pull", "legs + shoulders", "chest and back", "legs", "arms + shoulders"]


class SetListTest(Case):
    def entries(self):
        return self.rows("SELECT id, exercise, sets, reps, weight_lb, set_list FROM lifts WHERE deleted_at IS NULL ORDER BY id")

    def test_three_weights_in_one_entry(self):
        reply = self.call("log_lifts", items=[{"exercise": "leg curl", "set_list": [{"weight": w, "reps": 10} for w in (40, 50, 60)]}])
        self.assertIn("Logged leg curl 1 x 10 at 40 lb, 1 x 10 at 50 lb, 1 x 10 at 60 lb, estimated max 80. Under legs.", reply.text)
        (row,) = self.entries()
        self.assertEqual((row["sets"], row["reps"], row["weight_lb"]), (3, 10, 60))
        self.assertEqual([s["lb"] for s in lifts.each(row)], [40, 50, 60])
        self.assertEqual(self.gym()[0]["details"], "Gym: leg curl 1 x 10 at 40 lb, 1 x 10 at 50 lb, 1 x 10 at 60 lb")

    def test_warm_ups_never_count_and_drop_sets_are_kept(self):
        self.lift("bench press", 100, sets=1, reps=5)
        reply = self.call("log_lifts", items=[{"exercise": "bench press", "set_list": [
            {"weight": 95, "reps": 30, "kind": "warm-up"}, {"weight": 110, "reps": 8, "sets": 3},
            {"weight": 80, "reps": 5, "kind": "drop"}, {"weight": 60, "reps": 6, "kind": "drop"},
        ]}])
        self.assertIn(
            "bench press, warm-up 1 x 30 at 95 lb, 3 x 8 at 110 lb, drop set 1 x 5 at 80 lb, 1 x 6 at 60 lb, "
            "estimated max 139, a new best (was 117)", reply.text)
        lift = asyncio.run(Tracker(self.store, lambda: self.now).gym())["lifts"][0]
        self.assertEqual((lift["best_weight"], lift["best_reps"]), (110, 8))  # 95 x 30 would come to more
        self.assertEqual(self.entries()[1]["sets"], 3)

    def test_only_a_warm_up(self):
        self.assertNotIn("estimated", self.call("log_lifts", items=[{"exercise": "squat", "reps": 10, "weight": 95, "kind": "warm-up"}]).text)
        lift = asyncio.run(Tracker(self.store, lambda: self.now).gym())["lifts"][0]
        self.assertEqual((lift["status"], lift["estimated_max"]), ("warmed up", None))
        self.assertIn("No sets logged for squat", self.call("lift_progress", exercise="squat").text)
        self.assertNotIn("a new best", self.lift("squat", 100).text)

    def test_straight_sets_are_kept_as_before(self):
        self.call("log_lifts", items=[{"exercise": "squat", "weight": 150, "set_list": [{"reps": 5}, {"reps": 5}]}])
        self.assertEqual(self.entries()[0], {"id": 1, "exercise": "squat", "sets": 2, "reps": 5, "weight_lb": 150, "set_list": None})

    def test_correcting_one_of_them(self):
        self.call("log_lifts", items=[{"exercise": "leg curl", "set_list": [{"weight": w, "reps": 10} for w in (40, 50, 60)]}])

        def weights():
            return [s["lb"] for s in lifts.each(self.entries()[0])]

        self.call("fix_entry", entry_id="last set", weight=65)
        self.assertEqual(weights(), [40, 50, 65])
        self.call("fix_entry", entry_id="g1.2", weight=52)
        self.call("fix_entry", entry_id="g1", set=1, kind="warm-up")
        self.assertEqual((weights(), self.entries()[0]["sets"]), ([40, 52, 65], 2))
        self.assertIn("without the 52 lb x 10", self.call("remove_entry", entry_id="g1.2").text)
        self.assertEqual(self.gym()[0]["details"], "Gym: leg curl, warm-up 1 x 10 at 40 lb, 1 x 10 at 65 lb")
        self.assertTrue(self.call("fix_entry", entry_id="g1", set=5, weight=1).error)
        self.assertTrue(self.call("fix_entry", entry_id="g1", sets=4).error)
        self.call("fix_entry", entry_id="g1", set_list=[{"weight": 70, "reps": 9}])
        self.assertEqual((weights(), self.entries()[0]["set_list"]), ([70], None))
        self.call("remove_entry", entry_id="g1.1")
        self.assertEqual((self.entries(), self.gym()), ([], []))

    def test_only_the_reps_of_each_set(self):
        self.call("log_lifts", items=[{"exercise": "pull-up", "sets": 3, "reps": 8}])
        self.call("fix_entry", entry_id="last set", set_list=[{"reps": r} for r in (8, 7, 6)])
        self.assertEqual([(s["lb"], s["reps"]) for s in lifts.each(self.entries()[0])], [(0, 8), (0, 7), (0, 6)])

    def test_one_set_of_three_that_were_the_same(self):
        self.lift("squat", 150)
        self.call("fix_entry", entry_id="g1.3", reps=6)
        self.assertEqual([s["reps"] for s in lifts.each(self.entries()[0])], [8, 8, 6])

    def test_the_same_list_is_not_saved_twice(self):
        item = {"exercise": "leg curl", "set_list": [{"weight": 40, "reps": 10, "kind": "warm-up"}, {"weight": 50, "reps": 10}]}
        self.call("log_lifts", items=[item])
        self.assertIn("not saved twice", self.call("log_lifts", items=[item]).text)
        self.call("log_lifts", items=[{"exercise": "leg curl", "set_list": [{"weight": 40, "reps": 10}, {"weight": 50, "reps": 10}]}])
        self.assertEqual(len(self.entries()), 2)  # not the same: the first one was a warm-up

    def test_what_is_not_a_set(self):
        for item in (
            {"exercise": "squat"}, {"exercise": "squat", "set_list": [{"weight": 100}]}, {"exercise": "squat", "set_list": "3 x 5"},
            {"exercise": "squat", "reps": 5, "weight": 100, "kind": "lazy"}, {"exercise": "squat", "reps": 5, "plates_per_side": "two"},
        ):
            with self.assertRaises(tools.ToolError, msg=item):
                self.call("log_lifts", items=[item])
        self.assertEqual(self.entries(), [])


class MachineTest(Case):
    def test_plates_and_the_machine(self):
        self.assertEqual(
            self.call("exercise_setup", exercise="smith machine overhead press", machine="smith machine", start_weight=15).text,
            "Saved for smith machine overhead press: on the smith machine, 15 lb empty.",
        )
        reply = self.call("log_lifts", items=[{"exercise": "overhead press, smith machine", "sets": 3, "reps": 10, "plates_per_side": [25, 10]}])
        self.assertIn("smith machine overhead press 3 x 10 at 85 lb (35 a side and 15 lb for the smith machine itself)", reply.text)

    def test_one_that_is_not_counted_a_bar_and_one_nobody_weighed(self):
        self.call("exercise_setup", exercise="leg press", start_weight=0, machine="sled")
        for item, total, said in (
            ({"exercise": "leg press", "reps": 10, "plates_per_side": 90}, 180, "the machine itself not counted"),
            ({"exercise": "bench", "reps": 8, "plates_per_side": 45}, 135, "45 a side and a 45 lb bar"),
            ({"exercise": "hip thrust machine", "reps": 12, "plates_per_side": 100}, 200, "what the machine itself weighs isn't saved"),
            ({"exercise": "dumbbell bench press", "reps": 8, "plates_per_side": 10}, 20, "isn't saved"),
        ):
            self.assertIn(said, self.call("log_lifts", items=[item]).text)
            self.assertEqual(self.rows("SELECT weight_lb FROM lifts ORDER BY id DESC LIMIT 1"), [{"weight_lb": total}])

    def test_in_kilos(self):
        self.call("set_targets", unit="kg")
        self.assertIn("60 kg (20 a side and a 20 kg bar)", self.call("log_lifts", items=[{"exercise": "squat", "reps": 5, "plates_per_side": 20}]).text)

    def test_correcting_the_plates(self):
        self.call("exercise_setup", exercise="hip thrust machine", start_weight=15)
        self.lift("hip thrust machine", 100)
        self.assertIn("at 215 lb, it was", self.call("fix_entry", entry_id="last set", plates_per_side=100).text)

    def test_names_for_the_same_lift(self):
        known = ["overhead press, smith machine", "leg curl machine", "lateral raise", "bench press"]
        for said, name in (
            ("smith machine overhead press", known[0]), ("leg curl", known[1]), ("dumbbell lateral raises", known[2]),
            ("overhead press", "overhead press"), ("cable lateral raise", "cable lateral raise"), ("dumbbell bench press", "dumbbell bench press"),
            ("bench press machine", "bench press machine"), ("machine bench press", "machine bench press"),
        ):
            self.assertEqual(machines.known_name(said, known), name)
        self.assertEqual(machines.known_name("high to low cable fly", ["low to high cable fly"]), "high to low cable fly")
        self.assertEqual(machines.known_name("machine bench press", ["bench press", "bench press machine"]), "bench press machine")

    def test_a_machine_is_not_the_barbell(self):
        self.lift("bench press", 135)
        reply = self.call("log_lifts", items=[{"exercise": "bench press machine", "reps": 8, "plates_per_side": 45}])
        self.assertIn("bench press machine 1 x 8 at 90 lb", reply.text)
        self.assertNotIn("a new best", reply.text)
        self.call("exercise_setup", exercise="bench press machine", start_weight=20)
        self.assertIn("at 135 lb (45 a side and a 45 lb bar)", self.call("log_lifts", items=[{"exercise": "bench", "reps": 9, "plates_per_side": 45}]).text)
        # A machine nobody weighed gets no bar either.
        self.call("exercise_setup", exercise="squat", machine="smith machine")
        self.assertIn("squat 1 x 5 at 90 lb (45 a side, only the plates", self.call("log_lifts", items=[{"exercise": "squat", "reps": 5, "plates_per_side": 45}]).text)

    def test_the_weight_for_next_time(self):
        self.lift("leg curl", 50)
        self.assertIn("next time 60 lb, 3 x 10.", self.call("exercise_setup", exercise="leg curl", next_weight=60, next_sets=3, next_reps=10).text)
        self.assertIn("best 50 lb x 8 on Mar 5, estimated max 63; next time 60 lb, 3 x 10.", self.call("lift_progress", exercise="leg curl").text)
        self.at(48)
        self.assertNotIn("planned", self.lift("leg curl", 55).text)
        self.assertIn("the 60 lb that was planned", self.lift("leg curl", 60).text)
        self.assertEqual(self.rows("SELECT next_lb, next_reps FROM exercises"), [{"next_lb": None, "next_reps": None}])

    def test_what_is_planned_after_a_set_is_for_the_next_session(self):
        self.lift("bench press", 135)
        self.at(18, 10)
        self.call("exercise_setup", exercise="bench press", next_weight=135, next_reps=10)
        self.at(18, 15)
        self.assertNotIn("planned", self.lift("bench press", 135, sets=1, reps=7).text)
        self.at(48)
        self.assertIn("the 135 lb that was planned", self.lift("bench press", 135, reps=10).text)

    def test_less_help_was_planned(self):
        self.lift("assisted pull-up", 50)
        self.call("exercise_setup", exercise="assisted pull-up", next_weight=40)
        self.at(48)
        self.assertNotIn("planned", self.lift("assisted pull-up", 45).text)
        self.assertIn("the 40 lb that was planned", self.lift("assisted pull-up", 30).text)

    def test_a_variation_without_sets_shows_its_plan(self):
        self.lift("incline press", 100)
        self.call("exercise_setup", exercise="incline dumbbell press", next_weight=50, next_reps=8)
        self.assertIn("incline dumbbell press: in the plan, no sets yet; next time 50 lb, 8 reps", self.call("lift_progress", day="push").text)

    def test_one_thing_cleared_at_a_time(self):
        self.call("exercise_setup", exercise="squat", machine="rack", start_weight=45, next_weight=200, next_reps=5)
        self.call("exercise_setup", exercise="squat", clear=["start_weight", "next_weight"], next_reps=0, machine="rack 2")
        self.assertEqual(self.rows("SELECT machine, start_lb, next_lb, next_reps FROM exercises"), [{"machine": "rack 2", "start_lb": None, "next_lb": None, "next_reps": None}])

    def test_planned_in_plates_and_before_the_first_set(self):
        self.call("exercise_setup", exercise="hip thrust machine", start_weight=15, next_plates_per_side=[45, 45, 25])
        self.assertIn("hip thrust machine: in the plan, no sets yet; 15 lb empty; next time 245 lb (115 a side)", self.call("lift_progress", day="legs").text)

    def test_the_goal_and_clearing(self):
        self.call("exercise_setup", exercise="bench press", goal_weight=225, next_weight=140)
        self.assertIn("54 lb from 225", self.lift("bench press", 135, reps=8).text)
        self.assertIn("Nothing is saved for bench press.", self.call("exercise_setup", exercise="bench press", clear=["next", "goal"]).text)
        self.assertEqual(self.rows("SELECT name FROM exercises"), [])
        self.assertNotIn("225", self.lift("bench press", 136).text)

    def test_reading_changes_nothing(self):
        self.assertEqual(self.call("exercise_setup", exercise="squat").text, "Nothing is saved for squat.")
        self.call("exercise_setup", exercise="squat", note="Rack at 12")
        for _ in range(3):
            self.assertEqual(self.call("exercise_setup", exercise="squat").text, "Saved so far for squat: Rack at 12.")
        self.assertIn("Saved already for squat: Rack at 12.", self.call("exercise_setup", exercise="squat", note="Rack at 12").text)
        self.call("exercise_setup", exercise="squat", goal_weight=300)
        self.assertEqual(self.rows("SELECT name, note FROM exercises"), [{"name": "squat", "note": "Rack at 12"}])


class RotationTest(unittest.TestCase):
    def test_what_a_day_trains(self):
        for name, muscles in (
            ("push (no shoulders)", {"chest", "triceps"}), ("legs + shoulders", {"legs", "shoulders"}), ("chest and back", {"chest", "back"}),
            ("arms + shoulders", {"biceps", "triceps", "shoulders"}), ("itiş", {"chest", "triceps"}), ("bacak, omuz", {"legs", "shoulders"}),
            ("upper, no arms", {"chest", "back", "shoulders", "biceps", "triceps"}), ("rest", set()),
        ):
            self.assertEqual(rotation.muscles(name), muscles, name)

    def days(self, *sessions, start=None):
        dated = [(f"2026-03-{i:02d}", set(done.split())) for i, done in enumerate(sessions, 1)]
        return rotation.following(SPLIT, dated, start)

    def test_around_and_around(self):
        self.assertEqual(self.days()["name"], "push (no shoulders)")
        done = ["chest triceps", "back biceps", "legs shoulders", "chest back", "legs", "biceps triceps shoulders"]
        for n in range(1, 13):
            self.assertEqual(self.days(*(done * 2)[:n])["step"], n % 6 + 1, n)

    def test_a_day_skipped_or_swapped_moves_it_along(self):
        self.assertEqual(self.days("chest triceps", "legs shoulders")["name"], "chest and back")
        self.assertEqual(self.days("chest triceps", "core")["name"], "pull")  # abs alone are no day of the split

    def test_legs_are_the_leg_day_that_was_due(self):
        split = ["legs", "push", "legs", "pull"]
        self.assertEqual(rotation.following(split, [("a", {"legs"}), ("b", {"chest", "triceps"}), ("c", {"legs"})])["name"], "pull")

    def test_not_all_of_the_day_has_to_be_trained(self):
        split = ["push", "pull", "legs", "upper body"]
        self.assertEqual(rotation.following(split, [("a", {"chest", "triceps"}), ("b", {"back", "biceps"}), ("c", {"legs"}), ("d", {"chest", "back"})])["name"], "push")
        # Legs with hardly any shoulders, on the day that is for both.
        self.assertEqual(self.days("chest triceps", "back biceps", "legs")["name"], "chest and back")

    def test_two_of_the_same_kind_stay_apart_for_years(self):
        split = ["upper A", "lower A", "upper B", "lower B"]
        trained = [{"chest", "back", "biceps", "triceps"}, {"legs"}]
        for n in range(200, 208):
            sessions = [(f"{i:05d}", trained[i % 2]) for i in range(n)]
            self.assertEqual(rotation.following(split, sessions)["step"], n % 4 + 1)

    def test_said_to_be_next(self):
        self.assertEqual(self.days(start=3)["name"], "chest and back")
        self.assertEqual(rotation.find("chest and back", SPLIT), 3)
        self.assertEqual(rotation.find("push", SPLIT), 0)
        self.assertEqual(rotation.find("legs", SPLIT), 4)
        self.assertIsNone(rotation.find("yoga", SPLIT))


class PlanTest(Case):
    def test_the_split_and_what_is_next(self):
        self.assertEqual(self.call("training_plan").text, "There is no training plan yet. Say the split and the rules, and it is kept.")
        self.call("training_plan", split=SPLIT, plan="No deadlifts. Lats first on pull day.")
        self.lift("leg press")
        self.lift("overhead press", 80)
        text = self.call("training_plan").text
        self.assertIn("3. legs + shoulders, 4. chest and back", text)
        self.assertIn("Next is chest and back, day 4 of 6, not done yet. The plan: No deadlifts.", text)
        self.lift("bench press", 135, date="yesterday")
        text = self.call("lift_progress", day="next").text
        self.assertIn("Next up is chest and back, day 4 of 6 of the split, not done yet.", text)
        self.assertIn("bench press: best 135 lb x 8", text)
        self.assertNotIn("leg press", text)
        self.assertIn("The owner's training plan: No deadlifts.", text)
        self.assertIn("No deadlifts", self.call("about_me").text)

    def test_saying_which_is_next(self):
        self.call("training_plan", split=SPLIT)
        self.lift("leg press")
        self.assertIn("Next is push (no shoulders), day 1 of 6, not done yet", self.call("training_plan", next="push").text)
        self.assertIn("Next is legs, day 5 of 6, last done on Mar 5", self.call("training_plan", next="legs").text)
        self.call("training_plan", next="push")
        self.at(42)
        self.lift("bench press", 135)
        self.lift("triceps pushdown", 50)
        self.assertIn("Next is pull", self.call("training_plan").text)
        self.assertTrue(self.call("training_plan", next="yoga").error)

    def test_a_session_remembered_late_doesnt_move_it(self):
        self.call("training_plan", split=["push", "pull", "legs"])
        self.call("training_plan", next="legs")
        self.at(19)
        self.lift("bench press", 100, date="2026-03-02")
        self.assertIn("Next is legs", self.call("training_plan").text)

    def test_changed_in_place_and_cleared(self):
        self.call("training_plan", split="push, pull, legs", plan="A")
        self.call("training_plan", plan="B")
        self.assertEqual(self.rows("SELECT value FROM settings WHERE key = 'training_plan'"), [{"value": "B"}])
        self.assertTrue(self.call("training_plan", split=["push", "chess"]).error)
        self.call("training_plan", clear=["split"])
        self.assertEqual(self.call("training_plan").text, "The plan: B")
        # Without a split, the day trained longest ago is next, as before.
        self.lift("leg press")
        self.assertIn("Next up is push", self.call("lift_progress", day="next").text)

    def test_arms_and_chest_by_themselves(self):
        for name in ("bench press", "hammer curl", "triceps pushdown"):
            self.lift(name, 40)
        self.assertNotIn("bench", self.call("lift_progress", day="arms").text)
        self.assertIn("Push, biggest first (last on Mar 5). bench press", self.call("lift_progress", day="chest").text)


class NotesTest(Case):
    def setUp(self):
        super().setUp()
        self.call("log_event", text="Started creatine")
        self.call("log_event", text="Weak grip", about="training")
        self.call("log_event", text="Make the buttons bigger. " * 30, about="app")
        self.call("log_event", text="Buy a belt", about="general")

    def overview(self):
        return asyncio.run(Tracker(self.store, lambda: self.now).overview())

    def test_each_kind_in_its_place(self):
        data = self.overview()
        self.assertEqual([e["text"] for e in data["events"]], ["Started creatine"])
        self.assertEqual([n["text"] for n in data["gym"]["notes"]], ["Weak grip"])
        self.assertEqual([(n["id"], n["kind"]) for n in data["notes"]], [("n4", "general"), ("n3", "app"), ("n2", "training"), ("n1", "body")])
        week = self.call("weekly_review").text
        self.assertIn("creatine", week)
        self.assertNotIn("buttons", week)

    def test_the_list(self):
        text = self.call("list_notes").text
        self.assertTrue(text.startswith("4 notes. [#n4] Today, general: Buy a belt. [#n3] Today, app: Make the buttons bigger."), text)
        self.assertIn("...", text)
        self.assertNotIn("...", self.call("list_notes", about="app").text)
        self.assertEqual(self.call("list_notes", search="belt buy").text, "1 note. [#n4] Today, general: Buy a belt.")
        self.assertEqual(self.call("list_notes", search="yoga").text, "No notes with 'yoga'.")
        self.assertIn("list_notes has all of it", self.call("day_summary", detail=True).text)

    def test_changing_the_kind(self):
        self.assertIn("It now shows with the gym lifts.", self.call("fix_entry", entry_id="n4", about="training").text)
        self.assertEqual(self.rows("SELECT text, kind FROM events WHERE id = 4"), [{"text": "Training note: Buy a belt", "kind": "training"}])
        self.call("fix_entry", entry_id="n4", about="general", text="Buy a lifting belt")
        self.assertEqual(self.rows("SELECT text, kind FROM events WHERE id = 4"), [{"text": "Buy a lifting belt", "kind": "general"}])

    def test_rows_from_before_kinds(self):
        self.store.connection.executescript(f"""
            INSERT INTO events (date, text) VALUES ('{THURSDAY}', 'Training note: tight hips'), ('{THURSDAY}', 'A cold');
            INSERT INTO notes (section, text) VALUES ('Notes and plans', 'Try the bakery'), ('Header', 'Last updated'), ('Notes and plans', 'A cold');
        """)
        self.assertEqual([n["text"] for n in self.overview()["gym"]["notes"]], ["Weak grip", "Tight hips"])
        self.assertIn("A cold", [e["text"] for e in self.overview()["events"]])
        old = [n for n in self.overview()["notes"] if n["kind"] == "old"]
        self.assertEqual([(n["id"], n["text"]) for n in old], [("i1", "Try the bakery")])
        self.call("fix_entry", entry_id="i1", text="Try the new bakery")
        self.assertEqual(self.call("list_notes", about="old").text, "1 note. [#i1] from the old log, old: Try the new bakery.")
        self.call("remove_entry", entry_id="i1")
        self.assertEqual(self.call("list_notes", about="old").text, "No notes about old.")

    def test_one_that_was_there_twice_goes_twice(self):
        self.store.connection.executescript(f"""
            INSERT INTO events (date, text, source) VALUES ('{THURSDAY}', 'Raw onions', 'import'), ('{THURSDAY}', 'Late coffee', 'import');
            INSERT INTO notes (section, text) VALUES ('Notes and plans', 'Raw onions'), ('Notes and plans', 'Late coffee');
        """)
        self.call("remove_entry", entry_id="n5")
        self.call("fix_entry", entry_id="n6", text="Coffee after six")
        self.assertEqual([n["text"] for n in self.overview()["notes"] if n["kind"] == "old"], [])
        text = asyncio.run(export_markdown(Tracker(self.store, lambda: self.now)))
        self.assertNotIn("Raw onions", text)
        self.assertNotIn("Late coffee", text)


class OfferedTest(unittest.TestCase):
    def test_every_schema_is_plain_json(self):
        for tool in tools.TOOLS:
            json.dumps(tool)
            self.assertLess(len(json.dumps(tool)), 6000, tool["name"])


if __name__ == "__main__":
    unittest.main()
