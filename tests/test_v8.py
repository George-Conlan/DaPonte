"""The V8 reference project (roadmap item 94): one Da Ponte file carries an engine from geometry to a structurally
checked connecting rod, using the loads its own cycle model predicts. Needs CadQuery, Gmsh and CalculiX."""

import math
import unittest
from pathlib import Path

from helpers import values

from daponte import std_fea

OK, WHY = std_fea.available()
V8_FILE = Path(__file__).resolve().parents[1] / "examples" / "v8.dp"


@unittest.skipUnless(OK, WHY)
class V8(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(V8_FILE.read_text(encoding="utf-8"))

    def test_engine(self):
        v = self.v
        self.assertAlmostEqual(v["engine.v8"].displacement, 8 * math.pi / 4 * 0.1016 ** 2 * 0.0884)
        self.assertEqual([round(math.degrees(g.n)) for g in v["engine.gaps"]], [90] * 8)
        self.assertIn("primary couple", v["engine.shake"].report())
        self.assertEqual(v["engine.shake"].daponte_member("free_force").n, 0.0)  # a cross-plane V8 has none

    def test_loads_flow_from_the_cycle_into_the_rod(self):
        v = self.v
        squeeze, run = v["rod_check.squeeze"], v["engine.torque_run"].c
        self.assertGreater(run.rod_force[0], 20e3)  # tens of kilonewtons at 60-ish bar
        self.assertTrue(squeeze.converged, squeeze.report())
        # stress scales with the load: the redline stretch (smaller force) gives a smaller peak stress
        self.assertLess(v["rod_check.stretch"].max_stress(), squeeze.max_stress())
        self.assertEqual(v["rod_check.strong_enough"].status, "pass", v["rod_check.strong_enough"].message)
        self.assertEqual(v["rod_check.lasts"].status, "pass", v["rod_check.lasts"].message)


if __name__ == "__main__":
    unittest.main()
