"""The hobby turbojet reference project (roadmap item 100): one file carries an engine from cycle to spool, and its
numbers land in the range published for hobby turbines of its size (about 100-140 N on a 66 mm compressor
wheel, fuel consumption roughly 0.13-0.17 kg/(N h)). The blade checks need CadQuery, Gmsh and CalculiX."""

import math
import unittest
from pathlib import Path

from helpers import values

from veyra import rotor as R
from veyra import std_fea

OK, WHY = std_fea.available()
FILE = Path(__file__).resolve().parents[1] / "examples" / "turbojet.vey"


@unittest.skipUnless(OK, WHY)
class Turbojet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(FILE.read_text(encoding="utf-8"))

    def test_performance_in_the_published_class(self):
        run = self.v["engine.ground"]
        self.assertTrue(100 < run.thrust < 150, run.report())
        self.assertTrue(0.12 < run.sfc * 3600 < 0.18, run.report())

    def test_the_parts_agree(self):
        v = self.v
        # the nozzle sized from 1D theory passes the engine's gas flow
        gas = 0.25 + v["engine.fuel"].n
        self.assertAlmostEqual(v["engine.nozzle"].mass_flow(), gas, delta=0.02 * gas)
        for k in ("engine.compressor_ok", "engine.turbine_drives_compressor", "blade.strong", "blade.creep",
                  "blade.starts", "spool.clear"):
            self.assertEqual(v[k].status, "pass", f"{k}: {v[k].message}")


class Spool(unittest.TestCase):
    def test_a_soft_first_spool_runs_through_a_critical_speed(self):
        def disc(m, d, at):
            return R.Disc(at, m, m * d * d / 8, m * d * d / 16)
        soft = R.Rotor((R.Segment(0.015, 0.008), R.Segment(0.07, 0.008), R.Segment(0.015, 0.008)),
                       (disc(0.12, 0.066, 0.0), disc(0.15, 0.06, 0.1)),
                       (R.Bearing(0.015, 5e7, 5e7), R.Bearing(0.085, 5e7, 5e7)), 205e9, 7870)
        crit = [w * 60 / (2 * math.pi) for w, _, _ in R.campbell(soft, 2 * math.pi * 200000 / 60).criticals]
        self.assertTrue(any(35000 <= c <= 120000 for c in crit), crit)


if __name__ == "__main__":
    unittest.main()
