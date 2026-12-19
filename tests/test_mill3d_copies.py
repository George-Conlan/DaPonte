"""std.mill3d's wheel copies (roadmap item 193): a wheel whose blades repeat round its axis is planned in one sector
and the paths turned round for the rest, as CAM does for a pattern of passages.

The part is test_mill3d_blades' five-bladed blisk on a round disc (that test's disc is square, which is not the same
in every 72° sector). The program is replayed by tests/mill5_check.py against the blisk's exact distance field, so
a copy turned the wrong way, or about the wrong axis, shows as a gouge, a holder strike or blade left standing. The
refusals: the square disc (not the same in every sector), a wrong blade count, and no copies at all.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from mill5_check import check
from needs_tools import missing
from test_mill3d_blades import BLOCK, FOOT, SOURCE, TOLERANCE, blades_only, box, build, evaluated

SQUARE = SOURCE.replace("scallop: 0.15 mm, passes: 2, stepover: 0.5 mm, tolerance: 0.02 mm)", "scallop: 0.15 mm, passes: 2, stepover: 0.5 mm, tolerance: 0.02 mm, copies: 5)")
assert SQUARE != SOURCE
ROUND = SQUARE.replace("const plate = cad.translate(cad.box([50 mm, 50 mm, 3 mm]), z: -1.5 mm);",
                       "const plate = cad.translate(cad.cylinder(radius: 25 mm, height: 3 mm), z: -1.5 mm);")
assert ROUND != SQUARE
FINISH_ONLY = "            mill3d.rough(tool: rougher, stepdown: 2 mm),\n"


def part(p):
    """The blisk on its round disc, in the part's coordinates (the disc's top Z0)."""
    rho = np.hypot(p[:, 0], p[:, 1])
    dr, dz = rho - 10.0, np.abs(p[:, 2] - 4.0) - 4.0
    hub = np.hypot(np.maximum(dr, 0), np.maximum(dz, 0)) + np.minimum(np.maximum(dr, dz), 0)
    pr, pz = rho - 25.0, np.abs(p[:, 2] + 1.5) - 1.5
    disc = np.hypot(np.maximum(pr, 0), np.maximum(pz, 0)) + np.minimum(np.maximum(pr, pz), 0)
    return np.minimum.reduce([hub, disc, blades_only(p)])


def sdf(p):
    p = np.asarray(p, dtype=float).reshape(-1, 3)
    return np.minimum(part(p - [0.0, 0.0, FOOT]), box(p, (0, 0, -62.0), (27, 27, 50)))


@unittest.skipIf(missing("@cad"), missing("@cad"))
class CopiesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        src = cls.dir / "blisk.vey"
        src.write_text(ROUND, encoding="utf-8")
        t0 = time.time()
        build(src, cls.dir / "out")
        cls.seconds = time.time() - t0
        cls.nc = (cls.dir / "out" / "make_job.nc").read_text(encoding="utf-8")
        cls.sheet = (cls.dir / "out" / "make_job.setup.md").read_text(encoding="utf-8")
        cls.replay = check(cls.nc, sdf, BLOCK, voxel=0.3)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_the_turned_copies_cut_nothing_they_should_not(self):
        for step in (1, 2):
            got = self.replay[step]
            self.assertLessEqual(got["gouge"], TOLERANCE + 0.002, (step, got["gouge_at"]))
            self.assertGreaterEqual(got["holder"], 0.5 - 0.002, (step, got["holder_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))
            self.assertLess(got["holder_stock"], 1e-6, (step, got["holder_stock_at"]))

    def test_every_blade_is_finished_not_only_the_first_sector(self):
        left, at = self.replay["left"], self.replay["left_at"]
        rho = np.hypot(at[:, 0], at[:, 1])
        q = at - [0.0, 0.0, FOOT]
        on = (q[:, 2] > 1.5) & (q[:, 2] < 7.9) & (rho > 15.5) & (rho < 21.0) & (blades_only(q) < 0.5)
        self.assertEqual(int(on.sum()), 0, (at[on][:5], left[on][:5]))
        # and the tool's tip goes all the way round: the finishing moves' angles round the axis cover every sector
        pts = [(float(x), float(y)) for x, y in re.findall(r"G1 X(-?[\d.]+) Y(-?[\d.]+) Z-?[\d.]+ I", self.nc)]
        sectors = {int((np.degrees(np.arctan2(y, x)) % 360) // 72) for x, y in pts}
        self.assertEqual(sectors, {0, 1, 2, 3, 4})

    def test_the_sheet_counts_each_ring_once(self):
        # each radius's ring goes all the way round the wheel: one slice, however many arcs it was planned as
        got = re.search(r"mm out from the axis: (\d+) slices on (\d+) radii", self.sheet)
        self.assertIsNotNone(got)
        self.assertEqual(got.group(1), got.group(2))

    def test_copies_are_refused_where_the_wheel_does_not_repeat(self):
        square = evaluated(SQUARE.replace(FINISH_ONLY, ""))
        self.assertIn("MACHINING_SETUP_INVALID", square)
        self.assertIn("is not the same in every sector", square)
        four = evaluated(ROUND.replace(FINISH_ONLY, "").replace("copies: 5)", "copies: 4)"))
        self.assertIn("MACHINING_SETUP_INVALID", four)
        self.assertIn("Give the blades' true count", four)
        self.assertIn("at least 1", evaluated(ROUND.replace(FINISH_ONLY, "").replace("copies: 5)", "copies: 0)")))


if __name__ == "__main__":
    unittest.main()
