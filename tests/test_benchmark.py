"""Keep the bug benchmarks honest: Da Ponte does what each fixture's header says, and a miss stays marked as one."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))

import run_bug_benchmark as bench  # noqa: E402


def fixtures(folder):
    return [v for v in sorted(folder.glob("*.dp")) if not v.name.endswith(".fixed.dp")]


class BugBenchmark(unittest.TestCase):
    def as_the_header_says(self, folder, at_least, most_missed):
        files = fixtures(folder)
        self.assertGreaterEqual(len(files), at_least)
        missed = 0
        for vey in files:
            with self.subTest(fixture=vey.stem):
                status, detail = bench.run_daponte(vey)
                expect = bench.header(vey, "expect")
                want = {"correct": "prevented", "missed": "missed"}.get(expect, "caught")
                # a miss that is now caught is good news: change its header and write the results again
                self.assertEqual(status, want, detail)
                if want == "missed":
                    missed += 1
                    self.assertTrue(bench.header(vey, "why"))
                self.assertTrue(vey.with_suffix(".py").exists())
                self.assertTrue(vey.with_name(vey.stem + ".pint.py").exists())
        self.assertLessEqual(missed, most_missed)   # what Da Ponte catches today it must go on catching

    def test_written_fixtures(self):
        self.as_the_header_says(bench.BUGS, 70, 15)

    def test_bugs_from_real_projects(self):
        self.as_the_header_says(bench.FIELD, 99, 29)
        for vey in fixtures(bench.FIELD):
            with self.subTest(fixture=vey.stem):
                self.assertTrue(bench.header(vey, "source").startswith("https://"))

    def test_no_false_alarm_on_the_corrected_versions(self):
        # a checker that flagged everything would catch every bug: each corrected twin must pass clean
        for folder, at_least in ((bench.BUGS, 66), (bench.FIELD, 54)):
            twins = sorted(folder.glob("*.fixed.dp"))
            self.assertGreaterEqual(len(twins), at_least)
            for vey in twins:
                with self.subTest(fixture=vey.stem):
                    self.assertEqual(bench.run_fixed(vey), "clean")

    def test_every_written_fixture_has_an_area(self):
        numbers = [int(v.name[:2]) for v in fixtures(bench.BUGS)]
        self.assertEqual(sorted(n for group in bench.AREAS.values() for n in group), sorted(numbers))

    def test_the_false_alarm_check_can_fail(self):
        # the harness itself: a file with a mistake must not count as clean
        self.assertTrue(bench.run_fixed(bench.BUGS / "05_swapped_arguments.dp").startswith("FALSE ALARM"))


if __name__ == "__main__":
    unittest.main()
