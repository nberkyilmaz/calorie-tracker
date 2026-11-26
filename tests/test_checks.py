import unittest

from tests import FIXTURES

from calories import checks
from calories.parse import link_foods, parse

SAMPLE = (FIXTURES / "sample-log.md").read_text(encoding="utf-8")


def run(text):
    log = parse(text)
    link_foods(log)
    return {f.check: f for f in checks.run(log)}


class SumsTest(unittest.TestCase):
    def test_the_sample_adds_up(self):
        found = run(SAMPLE)["sums"]
        self.assertEqual(found.level, "ok")
        self.assertIn("Mar 1 rounded up from 2,020 to 2,100", found.message)

    def test_a_wrong_total_is_an_error(self):
        found = run(SAMPLE.replace("- Apple, 150 g: 80", "- Apple, 150 g: 90"))["sums"]
        self.assertEqual(found.level, "error")
        self.assertIn("Mar 3: the items add up to 1,190, the day says 1,180", found.items)

    def test_more_than_the_items_without_saying_so_is_an_error(self):
        found = run(SAMPLE.replace("(items sum to about 2,020, rounded up)", ""))["sums"]
        self.assertEqual(found.level, "error")


class SummaryTest(unittest.TestCase):
    def test_matches(self):
        self.assertEqual(run(SAMPLE)["summary"].level, "ok")

    def test_a_different_total(self):
        found = run(SAMPLE.replace("| Mon Mar 2 | 168.0 | 1,250 |", "| Mon Mar 2 | 168.0 | 1,300 |"))["summary"]
        self.assertEqual(found.level, "error")

    def test_a_day_missing_from_the_table(self):
        text = SAMPLE.replace("| Tue Mar 3 | 168.6 | 1,180 | 80 | 40 | 120 | 9 | Gym: back |\n", "")
        found = run(text)["summary"]
        self.assertEqual(found.level, "look")


class WeekdayTest(unittest.TestCase):
    def test_matches(self):
        self.assertEqual(run(SAMPLE)["weekdays"].level, "ok")

    def test_a_wrong_weekday(self):
        found = run(SAMPLE.replace("### Mon Mar 2 - 1,250 kcal", "### Tue Mar 2 - 1,250 kcal"))["weekdays"]
        self.assertEqual(found.level, "error")
        self.assertIn("Mar 2 2026 is a Monday, but the log says Tue", found.items)


class UnderLabelTest(unittest.TestCase):
    def test_flags_only_the_walnuts(self):
        found = run(SAMPLE)["under label"]
        self.assertEqual(found.level, "look")
        self.assertEqual(found.items, ["Mar 1  Walnuts, 10 g: logged 50, the label gives 66"])
        self.assertTrue(found.message.startswith("1 of 12 entries checked"))


if __name__ == "__main__":
    unittest.main()
