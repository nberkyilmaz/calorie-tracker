import unittest
from datetime import date

from tests import FIXTURES

from calories.parse import DateResolver, link_foods, parse, quantities


def sample():
    log = parse((FIXTURES / "sample-log.md").read_text(encoding="utf-8"))
    link_foods(log)
    return log


class HeaderTest(unittest.TestCase):
    def test_title_and_updated(self):
        log = sample()
        self.assertEqual(log.title, "Calorie Log - Sam")
        self.assertEqual(log.updated, date(2026, 3, 3))

    def test_a_date_after_the_export_belongs_to_the_year_before(self):
        resolver = DateResolver(date(2026, 1, 2))
        self.assertEqual(resolver.resolve("Dec", "31"), date(2025, 12, 31))
        self.assertEqual(resolver.resolve("Jan", "1"), date(2026, 1, 1))

    def test_no_updated_line_uses_the_given_year(self):
        log = parse("## Daily detail\n\n### Mon Mar 2 - 100 kcal\n- Apple: 100\n", year=2026)
        self.assertEqual(log.days[0].date, date(2026, 3, 2))


class DaysTest(unittest.TestCase):
    def test_days_and_totals(self):
        log = sample()
        self.assertEqual([d.date.day for d in log.days], [1, 2, 3])
        self.assertEqual([d.kcal for d in log.days], [2100, 1250, 1180])
        self.assertEqual([len(d.entries) for d in log.days], [6, 8, 5])

    def test_the_day_likely_range(self):
        log = sample()
        self.assertEqual((log.days[2].likely_low, log.days[2].likely_high), (1050, 1150))
        self.assertIsNone(log.days[1].likely_low)

    def test_an_entry_keeps_both_numbers(self):
        pizza = sample().days[0].entries[2]
        self.assertEqual(pizza.kcal, 900)
        self.assertEqual((pizza.likely_low, pizza.likely_high), (700, 800))
        self.assertEqual(pizza.note, "counted high; likely 700 to 800")

    def test_gym_lines_are_exercise_not_food(self):
        log = sample()
        self.assertEqual(log.days[2].exercise, ["Gym: back and biceps. Lat pulldown 3 x 10 at 100 lb."])
        self.assertNotIn("Gym", [e.name for e in log.days[2].entries])

    def test_a_line_without_calories_is_kept_with_a_warning(self):
        log = parse("## Daily detail\n\n### Mon Mar 2 - 100 kcal\n- Apple: 100\n- Felt great\n", year=2026)
        self.assertEqual(len(log.days[0].entries), 1)
        self.assertIn(("Daily detail 2026-03-02", "Felt great"), log.notes)
        self.assertTrue(any("Felt great" in w for w in log.warnings))


class QuantitiesTest(unittest.TestCase):
    def test_grams(self):
        self.assertEqual(quantities("Walnuts, 10 g")[0], 10)
        self.assertEqual(quantities("Sukkary dates, 10 (about 125 g)")[0], 125)

    def test_more_than_one_weight_is_left_alone(self):
        self.assertIsNone(quantities("Chicken thighs, 3, skin off, 239 g meat (290 g minus 51 g bones)")[0])

    def test_millilitres_range(self):
        self.assertEqual(quantities("Unsweetened almond milk, 500 to 600 ml")[1:3], (500, 600))

    def test_count(self):
        self.assertEqual(quantities("Sukkary dates, 4 (52 g)")[3], 4)
        self.assertEqual(quantities("Eggs, 4 large, no oil")[3], 4)
        self.assertIsNone(quantities("Unsweetened almond milk, 500 to 600 ml")[3])
        self.assertIsNone(quantities("Mozzarella, 65 g")[3])


class SummaryTest(unittest.TestCase):
    def test_rows_and_macros(self):
        log = sample()
        self.assertEqual(len(log.summary), 3)
        self.assertEqual(log.summary[1].protein_g, 90)
        self.assertIsNone(log.summary[0].protein_g)
        self.assertEqual(log.summary[0].exercise_kcal, 120)

    def test_weigh_ins(self):
        kinds = [(w.date.day, w.lb, w.kind, w.time) for w in sample().weigh_ins]
        self.assertEqual(
            kinds,
            [(1, 170.4, "daytime", None), (2, 168.0, "morning", None), (3, 168.6, "morning", None), (2, 171.2, "other", "23:15")],
        )


class FoodsAndEventsTest(unittest.TestCase):
    def test_foods(self):
        log = sample()
        self.assertEqual(sum(1 for f in log.foods if f.basis == "label"), 9)
        self.assertEqual(sum(1 for f in log.foods if f.basis == "estimate"), 4)

    def test_events_come_from_dated_lines(self):
        events = [(e.date.day, e.section) for e in sample().events]
        self.assertIn((2, "Profile"), events)
        self.assertIn((3, "Notes and plans"), events)

    def test_entries_point_at_their_food(self):
        log = sample()
        names = {e.text: (log.food(e.food_id).name if e.food_id else None) for e in log.entries()}
        self.assertEqual(names["Walnuts, 10 g"], "Walnuts")
        self.assertEqual(names["Greek yoghurt, 200 g"], "Plain Greek yoghurt")
        self.assertEqual(names["Dates, 2"], "Medjool dates")
        self.assertEqual(names["Sushi, 120 g"], "Sushi tray")
        self.assertEqual(names["Pizza slices at a party, 3"], "Pizza slice")
        self.assertIsNone(names["Milk chocolate, 20 g"])
        self.assertIsNone(names["Oatmeal, 80 g dry"])


class UnknownSectionTest(unittest.TestCase):
    def test_is_kept_as_notes(self):
        log = parse("## Shopping\n\n- Oats\n- Eggs\n", year=2026)
        self.assertEqual(log.notes, [("Shopping", "Oats"), ("Shopping", "Eggs")])
        self.assertTrue(log.warnings)


if __name__ == "__main__":
    unittest.main()
