"""Keep the bug benchmark green: every fixture must stay caught or prevented by Veyra."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))

import run_bug_benchmark as bench  # noqa: E402


class BugBenchmark(unittest.TestCase):
    def test_every_fixture_caught_by_veyra(self):
        fixtures = sorted(bench.BUGS.glob("*.vey"))
        self.assertGreaterEqual(len(fixtures), 11)
        for vey in fixtures:
            with self.subTest(fixture=vey.stem):
                status, detail = bench.run_veyra(vey)
                self.assertIn(status, ("caught", "prevented"), detail)


if __name__ == "__main__":
    unittest.main()
