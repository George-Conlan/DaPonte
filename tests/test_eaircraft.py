"""The small electric aircraft reference project (roadmap item 113): geometry, stability, structure and endurance in
one file, compared with the published figures for two-seat electric trainers of the same size (about 600 kg,
10.7 m span, 9.5 m^2 of wing, 57.6 kW, about 25 kWh, about 50 minutes of flight plus reserve). The comparison
uses wide bands: the design here is our own, built from those figures, not a copy of any aircraft."""

import unittest
from pathlib import Path

from helpers import values

FILE = Path(__file__).resolve().parents[1] / "examples" / "electric_aircraft.dp"


class ElectricAircraft(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(FILE.read_text(encoding="utf-8"))

    def test_size_matches_the_class(self):
        v = self.v
        self.assertAlmostEqual(v["airframe.wing_area"].n, 9.5, delta=0.2)
        self.assertAlmostEqual(v["flight.battery"].n / 3.6e6, 25, delta=1.5)

    def test_flies_like_one(self):
        v = self.v
        self.assertTrue(20 < v["flight.perf"].v_stall < 28, v["flight.perf"].report())  # stall near 45-50 kt
        minutes = v["flight.cruise_endurance"].n / 60
        self.assertTrue(45 < minutes < 90, minutes)  # about 50 minutes plus a reserve
        self.assertLess(v["flight.matched"].run["power"], 49e3)  # cruise inside the continuous rating
        self.assertTrue(v["flight.stab"].stable, v["flight.stab"].report())
        self.assertTrue(v["flight.matched"].daponte_member("ok"), v["flight.matched"].report())
        self.assertTrue(v["flight.takeoff"].ok)

    def test_structure_holds(self):
        v = self.v
        self.assertGreaterEqual(v["structure.vn"].d["design_pos"], 3.8)
        self.assertEqual(v["structure.caps_hold"].status, "pass", v["structure.caps_hold"].message)


if __name__ == "__main__":
    unittest.main()
