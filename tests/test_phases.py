"""The verdict on a week, what is burned a day, the phases, the waist, protein, and how lifts move. Made-up numbers."""

import asyncio
import unittest
from datetime import date, datetime, timedelta, timezone

from calories import analytics, phases, tools
from calories.analytics import DayTotal, Targets
from calories.service import Tracker, maintenance_text, verdict_text
from tests.test_sessions import Case

MONDAY = date(2026, 3, 2)


def week_of(start, average, mornings=7, wiggle=0.4):
    """Weigh-ins that average to a number, going up and down around it."""
    ups = [wiggle * (1 if i % 2 else -1) for i in range(mornings)]
    mean = sum(ups) / len(ups) if ups else 0
    return [(start + timedelta(days=i), average + up - mean) for i, up in enumerate(ups)]


class VerdictTest(unittest.TestCase):
    def judge(self, *averages, mornings=7, kcal=2000, **targets):
        """The last of these weekly averages, judged."""
        points = [p for i, lb in enumerate(averages) for p in week_of(MONDAY - timedelta(weeks=len(averages) - 1 - i), lb, mornings)]
        self.targets = Targets(kcal=kcal, chosen=True, goal_kg=60, **targets)
        return analytics.verdict(points, MONDAY, self.targets)

    def said(self, *averages, **more):
        return verdict_text(self.judge(*averages, **more), self.targets)

    def test_the_bands(self):
        for lost, kind in ((2.4, "fast"), (2.0, "good"), (1.0, "good"), (0.9, "fair"), (0.5, "fair"), (0.4, "slow"), (0, "slow"), (-1, "slow")):
            self.assertEqual(self.judge(180, 180 - lost).kind, kind, lost)

    def test_one_slow_week_changes_nothing(self):
        self.assertEqual(
            self.said(182, 180, 179.8), "Verdict: 0.2 lb a week down, slow, no change yet. A second week in a row under 0.5 lb would mean trimming 100 to 200 kcal."
        )
        # Nor one whose week before can't be judged.
        self.assertEqual(self.judge(180, 179.8).kind, "slow")

    def test_two_in_a_row_trim(self):
        self.assertEqual(self.said(180, 179.8, 179.5), "Verdict: under 0.5 lb two weeks in a row, so trim 100 to 200 kcal: 1,800 to 1,900 a day.")
        self.assertEqual(self.judge(180, 180.5, 180.6).kind, "trim")
        self.assertEqual(self.judge(180, 179.8, 178).kind, "good")  # it picked up again

    def test_faster_than_two_pounds(self):
        self.assertIn("add 100 to 200 kcal: 2,100 to 2,200 a day", self.said(181, 180, 177.5))

    def test_never_towards_too_little_food(self):
        self.assertEqual(self.judge(180, 179.9, 179.8, kcal=1550).kind, "low")
        judged = self.judge(180, 179.9, 179.8, kcal=1650)
        self.assertEqual((judged.kind, judged.target_low, judged.target_high), ("trim", 1500, 1550))

    def test_it_needs_four_mornings_in_both_weeks(self):
        judged = self.judge(180, 178, mornings=3)
        self.assertEqual((judged.kind, judged.mornings), ("early", 3))
        self.assertEqual(self.judge(180, 178.5, mornings=4).kind, "good")

    def test_half_a_week_is_not_slow_by_being_half(self):
        # A pound a week, every morning, and it is Thursday.
        points = [(MONDAY - timedelta(days=14) + timedelta(days=i), 180 - i / 7) for i in range(18)]
        targets = Targets(kcal=2000, chosen=True, goal_kg=60)
        judged = analytics.verdict(points, MONDAY, targets, complete=False)
        self.assertEqual((judged.kind, judged.lost_lb, judged.so_far), ("good", 1.0, True))

    def test_nothing_is_changed_on_half_a_week(self):
        points = [p for i, lb in enumerate((180, 179.9)) for p in week_of(MONDAY - timedelta(weeks=2 - i), lb)] + week_of(MONDAY, 179.8, 4)
        targets = Targets(kcal=2000, chosen=True, goal_kg=60)
        self.assertIn("so trim", verdict_text(analytics.verdict(points, MONDAY, targets), targets))
        so_far = verdict_text(analytics.verdict(points, MONDAY, targets, complete=False), targets)
        self.assertIn("slow, so see what the whole week says before changing the target", so_far)

    def test_the_water_of_the_first_week(self):
        cut = [{"kind": "cut", "started": (MONDAY - timedelta(days=7)).isoformat()}]
        self.assertEqual(self.judge(184, 180, phases=cut).kind, "water")
        long_ago = [{"kind": "cut", "started": "2026-01-01"}]
        self.assertEqual(self.judge(184, 180, phases=long_ago).kind, "fast")

    def test_holding_a_weight(self):
        hold = {"phases": [{"kind": "maintain", "started": "2026-01-01", "kcal": 2400}], "kcal": 2400}
        self.assertEqual(self.said(170, 170.3, 170.1, **hold), "Verdict: holding steady.")
        self.assertEqual(self.said(170, 170, 168.8, **hold), "Verdict: drifting down, no change yet.")
        self.assertIn("two weeks in a row, so add 100 to 200 kcal: 2,500 to 2,600", self.said(170, 169, 167.8, **hold))
        self.assertIn("so trim 100 to 200 kcal: 2,200 to 2,300", self.said(170, 171, 172.2, **hold))

    def weeks(self, *averages):
        return [p for i, lb in enumerate(averages) for p in week_of(MONDAY - timedelta(weeks=len(averages) - 1 - i), lb)]

    def test_advice_that_was_followed_is_not_given_again(self):
        slow = self.weeks(180, 179.8, 179.5)
        next_monday = (MONDAY + timedelta(days=7)).isoformat()
        for now, history in ((1850, [{"from": "", "kcal": 2000}, {"from": next_monday, "kcal": 1850}]), (1600, [{"from": "", "kcal": 2000}, {"from": next_monday, "kcal": 1600}])):
            targets = Targets(kcal=now, chosen=True, goal_kg=60, history=history)
            judged = analytics.verdict(slow, MONDAY, targets)
            self.assertEqual((judged.kind, judged.followed, judged.target_high), ("trim", True, 1900))  # from the 2,000 of that week
            self.assertIn("the target has changed since: give it two weeks", verdict_text(judged, targets))

    def test_a_new_target_gets_two_weeks_of_its_own(self):
        history = [{"from": "", "kcal": 2000}, {"from": MONDAY.isoformat(), "kcal": 1850}]
        targets = Targets(kcal=1850, chosen=True, goal_kg=60, history=history)
        self.assertEqual(analytics.verdict(self.weeks(180, 179.9, 179.8), MONDAY, targets).kind, "slow")

    def test_the_weeks_before_a_cut_are_not_slow_weeks_of_it(self):
        cut = {"phases": [{"kind": "cut", "started": MONDAY.isoformat()}]}
        self.assertEqual(self.judge(180, 180, 179.7, **cut).kind, "slow")
        cut["phases"][0]["started"] = (MONDAY - timedelta(days=7)).isoformat()
        self.assertEqual(self.judge(180, 180, 179.7, **cut).kind, "trim")  # both of them now

    def test_a_week_a_phase_began_in_says_nothing(self):
        for kind in ("cut", "maintain"):
            phase = {"phases": [{"kind": kind, "started": (MONDAY + timedelta(days=3)).isoformat()}]}
            self.assertEqual(self.judge(180, 178.5, 178.5, **phase).kind, "beginning")

    def test_the_end_of_a_cut_is_no_drift_of_maintenance(self):
        # A pound and a half a week, then flat from the day maintenance starts.
        for days in (0, 3, 6):
            began = MONDAY - timedelta(days=7) + timedelta(days=days)
            points = [(MONDAY - timedelta(days=21) + timedelta(days=i), 175 - 1.5 * min(i, 14 + days) / 7) for i in range(35)]
            targets = Targets(kcal=2400, chosen=True, phases=[{"kind": "cut", "started": "2026-01-01"}, {"kind": "maintain", "started": began.isoformat()}])
            for week in range(3):
                judged = analytics.verdict(points, MONDAY + timedelta(weeks=week - 1), targets)
                self.assertFalse(judged.adjust, (days, week, judged.kind))

    def test_a_goal_that_is_reached(self):
        cut = {"phases": [{"kind": "cut", "goal_lb": 180, "started": "2026-01-01"}]}
        self.assertIn("time for maintenance", self.said(180.2, 180, 179.9, **cut))

    def test_nothing_to_judge(self):
        points = week_of(MONDAY, 180)
        self.assertIsNone(analytics.verdict(points, MONDAY, Targets()))
        self.assertIsNone(analytics.verdict(points, MONDAY, Targets(chosen=True, goal_kg=90)))  # past the goal, and no phase

    def test_in_kilos(self):
        self.assertIn("0.7 kg a week down, right in the 0.5 to 0.9 kg", self.said(180, 178.5, unit="kg"))


class MaintenanceTest(unittest.TestCase):
    """Someone who burns 2,500 and eats 2,000 loses a pound a week, after a first week that is mostly water."""

    START = date(2026, 1, 1)

    def log(self, days, noise=0.3):
        totals, points = {}, []
        for i in range(days):
            day = self.START + timedelta(days=i)
            totals[day] = DayTotal(day, 2000, 2000, 2000, entries=1)
            water = 5 * max(0, 7 - i) / 7
            points.append((day, 180 - i * 500 / 7700 * analytics.LB_PER_KG + water + (noise if i % 2 else -noise)))
        return totals, points, self.START + timedelta(days=days - 2)

    def test_not_before_two_weeks(self):
        burn = analytics.maintenance(*self.log(13))
        self.assertFalse(burn.ready)
        self.assertIn("7 logged days after the first week (has 5)", burn.reason)

    def test_a_range_while_it_settles(self):
        burn = analytics.maintenance(*self.log(20))
        self.assertTrue(burn.ready)
        self.assertFalse(burn.settled)
        self.assertLessEqual(burn.low, 2500)
        self.assertGreaterEqual(burn.high, 2500)
        self.assertGreaterEqual(burn.high - burn.low, 200)
        text = maintenance_text(burn)
        self.assertIn("kcal, still settling. It has 12 of 28 days, without the first week of the cut.", text)
        self.assertIn(f"{burn.low:,} to {burn.high:,}", text)

    def test_one_number_after_four_weeks_of_data(self):
        self.assertFalse(analytics.maintenance(*self.log(35)).settled)
        burn = analytics.maintenance(*self.log(40))
        self.assertTrue(burn.settled)
        self.assertAlmostEqual(burn.likely, 2500, delta=40)
        self.assertIn("about 2,", maintenance_text(burn))

    def test_the_first_week_is_left_out(self):
        totals, points, end = self.log(20)
        with_it = analytics.maintenance(totals, points, end, start=self.START - timedelta(days=30))
        without = analytics.maintenance(totals, points, end)
        self.assertGreater(with_it.likely, without.likely + 400)  # the water would count as fat
        self.assertEqual(without.since, "2026-01-08")


class PhaseTest(Case):
    def setUp(self):
        super().setUp()
        self.call("set_targets", target_kcal=2000, goal_kg=70)

    def weigh(self, *pounds, start="2026-02-16"):
        for i, lb in enumerate(pounds):
            self.call("log_weight", weight=lb, kind="morning", date=(date.fromisoformat(start) + timedelta(days=i)).isoformat())

    def overview(self):
        return asyncio.run(Tracker(self.store, lambda: self.now).overview())

    def targets(self):
        return asyncio.run(Tracker(self.store, lambda: self.now).targets())

    def test_a_cut_then_maintenance(self):
        self.assertIn("There are no phases yet", self.call("set_phase").text)
        self.call("set_phase", kind="cut", goal_weight=160, start="2026-02-10")
        text = self.call("set_phase", kind="maintain", kcal=2400, kcal_low=2300, kcal_high=2500).text
        self.assertEqual(text, (
            "Changed. Now a cut to 160 lb on 2,000 kcal a day, since Feb 10. Then maintenance on 2,400 kcal a day (2,300 to 2,500 is fine)."
        ))
        self.assertEqual(self.targets().kcal, 2000)
        self.assertIn("a cut to 160 lb", self.call("about_me").text)

    def test_starting_the_next_one_switches_the_target(self):
        self.call("set_phase", kind="cut", goal_weight=160, start="2026-02-10")
        self.call("set_phase", kind="maintain", kcal_low=2300, kcal_high=2500)
        self.call("log_food", items=[{"food": "Feast", "kcal": 2200}], date="yesterday")
        self.call("set_phase", kind="maintain", start="today")
        self.assertEqual(self.targets().kcal, 2400)  # the middle of the range
        self.call("log_food", items=[{"food": "Feast", "kcal": 2200}])
        self.assertIn("2,200 of 2,400, 200 left", self.call("day_summary").text)
        # A day of the cut is still judged by the cut's target.
        self.assertIn("2,200 of 2,000, 200 over", self.call("day_summary", date="yesterday").text)
        self.assertIn("averaging 2,200 against 2,000. Over target on 1", self.call("weekly_review").text)
        self.call("set_targets", target_kcal=2450)
        self.assertEqual((self.targets().kcal, self.targets().phases[-1]["kcal"], self.targets().phases[0]["kcal"]), (2450, 2450, 2000))

    def test_the_first_phase_keeps_the_days_before_it(self):
        self.call("log_food", items=[{"food": "Feast", "kcal": 2200}], date="2026-03-01")
        self.call("set_phase", kind="maintain", kcal=2400, start="today")
        self.assertIn("2,200 of 2,000, 200 over", self.call("day_summary", date="2026-03-01").text)
        self.assertEqual(self.targets().history, [{"from": "", "kcal": 2000}, {"from": "2026-03-05", "kcal": 2400}])

    def test_back_to_a_cut_eats_like_the_last_one(self):
        self.call("set_phase", kind="cut", goal_weight=165, start="2026-02-01")
        self.call("set_phase", kind="maintain", kcal=2400, start="2026-02-20")
        self.assertEqual(self.targets().kcal, 2400)
        text = self.call("set_phase", kind="cut", goal_weight=160, start="today").text
        self.assertIn("Now a cut to 160 lb on 2,000 kcal a day, since Mar 5.", text)
        targets = self.targets()
        self.assertEqual((targets.kcal, [p["kind"] for p in targets.phases]), (2000, ["cut", "maintain", "cut"]))
        self.assertEqual([targets.kcal_on(date(2026, *day)) for day in ((2, 10), (2, 25), (3, 5))], [2000, 2400, 2000])

    def test_started_by_mistake_and_taken_back(self):
        self.call("set_phase", kind="cut", goal_weight=165, start="2026-02-01")
        self.call("set_phase", kind="maintain", kcal=2400)
        self.call("set_phase", kind="maintain", start="today")
        self.assertIn("Now maintenance", self.call("set_phase").text)
        text = self.call("set_phase", kind="cut", start="today").text
        self.assertIn("Now a cut to 165 lb on 2,000 kcal a day, since Feb 1. Then maintenance on 2,400", text)
        self.assertEqual((self.targets().kcal, self.targets().history), (2000, [{"from": "", "kcal": 2000}]))

    def test_two_phases_on_one_day(self):
        self.call("set_phase", kind="cut", goal_weight=165, start="today")
        self.assertIn("Now maintenance on 2,400", self.call("set_phase", kind="maintain", kcal=2400, start="today").text)

    def test_saying_it_again_moves_nothing_but_a_date_does(self):
        self.call("set_phase", kind="maintain", kcal=2400, start="2026-03-01")
        self.assertIn("the phase they are in, since Mar 1", self.call("set_phase", kind="maintain", start="today").text)
        self.assertEqual(self.targets().phases[0]["started"], "2026-03-01")
        self.call("set_phase", kind="maintain", start="2026-02-25")
        self.assertEqual((self.targets().phases[0]["started"], self.targets().history[-1]), ("2026-02-25", {"from": "2026-02-25", "kcal": 2400}))

    def test_the_calories_stay_in_their_range(self):
        self.call("set_phase", kind="maintain", kcal_low=2200, kcal_high=2400)
        self.call("set_phase", kind="maintain", kcal_low=2500, kcal_high=2700)
        self.assertEqual(self.targets().phases[0]["kcal"], 2600)
        self.call("set_phase", kind="maintain", kcal=2800)
        self.assertEqual([self.targets().phases[0][key] for key in ("low", "kcal", "high")], [2700, 2800, 2900])

    def test_a_cut_that_is_only_planned_takes_the_target_there_is(self):
        self.call("set_phase", kind="cut", goal_weight=165)
        self.call("set_targets", target_kcal=1850)
        self.call("set_phase", kind="cut", start="today")
        self.assertEqual(self.targets().kcal, 1850)
        self.call("set_phase", clear=["phases"])
        self.assertTrue(self.call("set_phase", kind="maintain", start="today").error)  # on how much?

    def test_a_target_that_was_misheard(self):
        self.assertTrue(self.call("set_targets", target_kcal=0).error)
        self.assertEqual(self.targets().kcal, 2000)

    def test_the_estimate_leaves_out_the_water_of_this_cut(self):
        self.call("set_phase", kind="cut", start="2025-10-01")
        self.call("set_phase", kind="maintain", kcal=2400, start="2025-12-01")
        self.call("set_phase", kind="cut", goal_weight=160, start="2026-02-10")
        for i in range(23):
            day = (date(2026, 2, 10) + timedelta(days=i)).isoformat()
            self.call("log_food", items=[{"food": "Day", "kcal": 2000}], date=day)
            self.call("log_weight", weight=round(175 + 5 * max(0, 7 - i) / 7 - i / 7, 1), kind="morning", date=day)
        burn = self.overview()["weights"]["maintenance"]
        self.assertEqual(burn["since"], "2026-02-17")
        self.assertLess(abs(burn["likely"] - 2500), 120)

    def test_it_can_be_edited(self):
        self.call("set_phase", kind="maintain", kcal=2250)
        self.call("set_phase", kind="maintain", kcal=2350)
        self.assertEqual([p["kcal"] for p in self.targets().phases], [2350])
        self.assertEqual(self.targets().kcal, 2000)  # it hasn't started
        for arguments in ({"kcal": 2250}, {"kind": "maintain", "kcal": 300}, {"kind": "cut", "start": "soon"}, {"kind": "cut", "start": "2026-04-01"}, {"milestone_date": "someday"}):
            self.assertTrue(self.call("set_phase", **arguments).error, arguments)
        self.call("set_phase", clear=["phases"])
        self.assertEqual(self.targets().phases, [])

    def test_both_goals_and_the_milestone(self):
        self.weigh(*(172 - i / 7 for i in range(18)))  # a pound a week
        self.call("set_phase", kind="cut", goal_weight=160, start="2026-02-10", milestone_date="2026-07", milestone_name="Trip")
        goals = self.overview()["weights"]["goals"]
        self.assertEqual([g["lb"] for g in goals], [160, 154.3])
        self.assertLess(goals[0]["date"], goals[1]["date"])
        text = self.call("set_phase").text
        self.assertIn("160 lb comes around May", text)
        self.assertRegex(text, r"The milestone: Trip, July 2026, 16 weeks away, with \d+ weeks to spare\.")
        self.assertRegex(self.call("progress").text, r"Goal 160 lb \(73 kg\), around May \d+ at this rate\. Then 154 lb \(70 kg\), around")
        self.assertIn("Verdict: 1.0 lb a week down, right in the 1 to 2 lb to aim for, so no change.", self.call("weekly_review").text)

    def test_milestones_as_they_are_said(self):
        today = date(2026, 12, 4)
        for said, when, shown in (
            ("2027-06", "2027-06-01", "June 2027"), ("June", "2027-06-01", "June 2027"), ("2027-06-12", "2027-06-12", "Jun 12, 2027"),
            ("July 3", "2027-07-03", "Jul 3, 2027"), ("December", "2026-12-01", "December 2026"),
        ):
            self.assertEqual(phases.milestone(said, today), {"date": when, "said": shown}, said)
        for said in ("2026-06", "2027-13", "Juneish 5 5", "soon"):
            self.assertRaises(ValueError, phases.milestone, said, today)

    def test_reaching_it(self):
        self.weigh(*(160.4 - i / 7 for i in range(14)), start="2026-02-20")
        self.call("set_phase", kind="cut", goal_weight=160, start="2026-01-10")
        self.assertTrue(self.overview()["plan"]["reached"])


class WaistTest(Case):
    def test_measured_every_few_weeks(self):
        self.call("set_targets", height_cm=180)
        self.assertIn("Logged a waist of 92 cm. The first one", self.call("log_waist", waist=92, date="2026-02-05").text)
        self.call("log_weight", weight=170)
        reply = self.call("log_waist", waist=35.5, unit="in")
        self.assertEqual(reply.text, (
            "Logged a waist of 90.2 cm. That is down 1.8 cm from Feb 5. Waist to height is 0.50; under 0.5 is 90 cm at this height. "
            "BMI 23.8 from the 7-day average."
        ))
        self.assertIn("Changed to a waist of 90 cm.", self.call("log_waist", waist=90).text)
        self.assertEqual(len(self.rows("SELECT id FROM waist")), 2)

    def test_too_soon_and_not_a_waist(self):
        self.call("log_waist", waist=92, date="2026-03-01")
        self.assertIn("Every two to four weeks is enough", self.call("log_waist", waist=91).text)
        self.assertTrue(self.call("log_waist", waist=9).error)

    def test_correcting_it(self):
        self.call("log_waist", waist=92)
        self.call("fix_entry", entry_id="last waist", waist=91)
        self.call("fix_entry", entry_id="m1", date="2026-03-01")
        self.assertEqual(self.rows("SELECT date, cm FROM waist"), [{"date": "2026-03-01", "cm": 91}])
        self.assertIn("Removed the waist of 91 cm", self.call("remove_entry", entry_id="m1").text)
        data = asyncio.run(Tracker(self.store, lambda: self.now).overview())["waist"]
        self.assertEqual((data["points"], data["next_from"]), ([], None))


class ProteinTest(Case):
    def setUp(self):
        super().setUp()
        self.call("set_targets", target_kcal=2000, protein_low=100, protein_high=130)

    def eat(self, kcal, protein):
        return self.call("log_food", items=[{"food": "Plate", "kcal": kcal, "protein_g": protein}]).text

    def behind(self):
        return asyncio.run(Tracker(self.store, lambda: self.now).overview())["protein"]

    def test_left_is_said_with_the_calories(self):
        self.assertIn("500 of 2,000, 1,500 left. Protein 30 g of 100 to 130, 70 g to go.", self.eat(500, 30))
        self.assertNotIn("to go", self.eat(500, 80))

    def test_the_warning_when_most_calories_are_used(self):
        self.assertNotIn("protein is behind", self.eat(1400, 20))
        self.assertFalse(self.behind()["behind"])
        self.call("save_food", name="Yoghurt", kcal=60, amount=100, unit="g", protein_g=10)
        self.assertIn("protein is behind", self.eat(200, 5))
        self.assertTrue(self.behind()["behind"])
        self.assertEqual(self.behind()["ideas"][0]["food"], "Yoghurt")
        self.eat(600, 50)  # over the target and still short: nothing lean fits any more
        self.assertEqual((self.behind()["behind"], self.behind()["ideas"]), (True, []))

    def test_not_at_a_pace_that_gets_there(self):
        self.assertNotIn("behind", self.eat(1600, 85))

    def test_the_day_that_ends_short(self):
        self.assertIn("behind", self.eat(2060, 87))


class ReadingTest(Case):
    def test_reading_changes_nothing(self):
        self.call("set_targets", target_kcal=2000, protein_low=100, height_cm=180, goal_kg=70)
        self.call("log_food", items=[{"food": "Soup", "kcal": 300, "protein_g": 10}])
        self.call("save_meal", name="Usual", items=[{"food": "Soup", "kcal": 300}])
        self.call("log_weight", weight=165)
        self.call("log_waist", waist=85)
        self.lift("bench press", 100)
        self.call("exercise_setup", exercise="bench press", next_weight=110, start_weight=45, goal_weight=200)
        self.call("training_plan", split=["push", "pull", "legs"], plan="Slowly")
        self.call("set_phase", kind="cut", goal_weight=160, start="today", milestone_date="2026-09")
        self.call("log_event", text="A cold")
        tables = [r["name"] for r in self.rows("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]

        def everything():
            return {table: self.rows(f"SELECT * FROM {table}") for table in tables}

        before = everything()
        reads = [(tool["name"], {}) for tool in tools.TOOLS if tool["annotations"].get("readOnlyHint")]
        reads += [("exercise_setup", {"exercise": "bench press"}), ("training_plan", {}), ("set_phase", {}), ("lift_progress", {"day": "next"}),
                  ("lift_progress", {"exercise": "bench"}), ("day_summary", {"detail": True})]
        for name, arguments in reads * 2:
            self.call(name, **({"query": "soup"} if name == "find_food" else arguments))
        asyncio.run(Tracker(self.store, lambda: self.now).overview())
        self.assertEqual(everything(), before)


class LiftHistoryTest(Case):
    def lifts(self):
        return {x["name"]: x for x in asyncio.run(Tracker(self.store, lambda: self.now).gym())["lifts"]}

    def test_last_time_best_and_the_days_of_a_new_best(self):
        for day, weight, reps in (("2026-02-20", 100, 8), ("2026-02-24", 95, 8), ("2026-02-28", 105, 8), ("2026-03-04", 100, 8)):
            self.call("log_lifts", items=[{"exercise": "bench press", "set_list": [
                {"weight": 45, "reps": 10, "kind": "warm-up"}, {"weight": weight, "reps": reps, "sets": 2},
            ]}], date=day)
        bench = self.lifts()["bench press"]
        self.assertEqual([point["lb"] for point in bench["history"]], [100, 95, 105, 100])
        self.assertEqual(bench["best_dates"], ["2026-02-28"])
        self.assertEqual(bench["last_sets"], [{"n": 2, "lb": 100, "reps": 8, "kind": None}])
        sessions = asyncio.run(Tracker(self.store, lambda: self.now).gym())["sessions"]
        self.assertEqual([s["bests"] for s in sessions], [[], ["bench press"], [], []])

    def test_less_help_is_a_new_best_too(self):
        for day, help_lb in (("2026-03-01", 40), ("2026-03-04", 30)):
            self.call("log_lifts", items=[{"exercise": "assisted pull-up", "reps": 6, "weight": help_lb}], date=day)
        lift = self.lifts()["assisted pull-up"]
        self.assertEqual((lift["best_dates"], lift["history"][0]["max"]), (["2026-03-04"], None))


if __name__ == "__main__":
    unittest.main()
