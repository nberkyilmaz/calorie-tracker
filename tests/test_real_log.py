"""Runs on the owner's own log when it is on this machine (data/ is never committed)."""

import unittest

from tests import ROOT

from calories.importer import import_text

REAL = ROOT / "data" / "calorie-log.md"


@unittest.skipUnless(REAL.exists(), "no data/calorie-log.md on this machine")
class RealLogTest(unittest.TestCase):
    def test_imports_without_errors(self):
        log, findings, statements = import_text(REAL.read_text(encoding="utf-8-sig"), REAL.name)
        errors = [f for f in findings if f.level == "error"]
        self.assertEqual(errors, [], "\n".join(item for f in errors for item in [f.message, *f.items]))
        self.assertGreaterEqual(len(log.days), 8)
        self.assertTrue(statements)


if __name__ == "__main__":
    unittest.main()
