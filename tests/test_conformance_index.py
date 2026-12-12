"""The conformance index (tools/conformance.py) must stay accurate, and coverage must never shrink."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import conformance  # noqa: E402

# Spec test IDs covered so far. Add IDs here as phases cover them; never remove one.
COVERED = {
    "L01", "L02", "L03", "L04", "L05", "L06", "L07", "L08", "L09", "L12", "L13", "L14",
    "P01", "P02", "P04", "P05", "P09",
    "B02", "B03", "B04", "B05", "B07", "B08", "B10", "B12",
    "N01", "N02", "N03", "N04", "N05", "N06", "N07", "N08", "N11", "N12", "N13", "N14",
}


class ConformanceIndex(unittest.TestCase):
    def test_reads_every_spec_test_id(self):
        ids = conformance.spec_ids()
        self.assertEqual(len(ids), 74)
        for prefix, count in (("L", 14), ("P", 10), ("B", 12), ("N", 18), ("PCB", 20)):
            n = sum(1 for i in ids if i.rstrip("0123456789") == prefix)
            self.assertEqual(n, count, prefix)

    def test_coverage_never_shrinks(self):
        have = set(conformance.covered())
        lost = COVERED - have
        self.assertEqual(lost, set(), f"spec test IDs no longer covered: {sorted(lost)}")


if __name__ == "__main__":
    unittest.main()
