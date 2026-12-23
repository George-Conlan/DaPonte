"""Keep the bug benchmark green: every fixture must stay caught or prevented by Da Ponte."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))

import run_bug_benchmark as bench  # noqa: E402


class BugBenchmark(unittest.TestCase):
    def test_every_fixture_caught_by_daponte(self):
        fixtures = [v for v in sorted(bench.BUGS.glob("*.dp")) if not v.name.endswith(".fixed.dp")]
        self.assertGreaterEqual(len(fixtures), 17)
        for vey in fixtures:
            with self.subTest(fixture=vey.stem):
                status, detail = bench.run_daponte(vey)
                self.assertIn(status, ("caught", "prevented"), detail)

    def test_no_false_alarm_on_the_corrected_versions(self):
        # a checker that flagged everything would catch every bug: each corrected twin must pass clean
        twins = sorted(bench.BUGS.glob("*.fixed.dp"))
        self.assertGreaterEqual(len(twins), 13)
        for vey in twins:
            with self.subTest(fixture=vey.stem):
                self.assertEqual(bench.run_fixed(vey), "clean")

    def test_the_false_alarm_check_can_fail(self):
        # the harness itself: a file with a mistake must not count as clean
        self.assertTrue(bench.run_fixed(bench.BUGS / "05_swapped_arguments.dp").startswith("FALSE ALARM"))


if __name__ == "__main__":
    unittest.main()
