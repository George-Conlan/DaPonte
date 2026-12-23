"""The electric-car reference project (roadmap item 112): one file takes a car from cells to range, and its numbers
land where mid-size electric cars do (about 130-250 Wh/km on mixed driving, 300-500 km of range from 75-80 kWh,
0-100 km/h in 6-12 s). The chassis check needs CadQuery, Gmsh and CalculiX."""

import unittest
from pathlib import Path

from helpers import values

from daponte import std_fea

OK, WHY = std_fea.available()
FILE = Path(__file__).resolve().parents[1] / "examples" / "electric_car.dp"


@unittest.skipUnless(OK, WHY)
class ElectricCar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(FILE.read_text(encoding="utf-8"))

    def test_in_the_class_of_real_cars(self):
        v = self.v
        self.assertTrue(70 < v["power.pack"].p.energy / 3.6e6 < 85)
        self.assertTrue(130 < v["car.per_km"].n / 3.6 < 250, v["car.drive"].r.report())
        self.assertTrue(300e3 < v["car.range"].n < 500e3)
        self.assertTrue(6 < v["car.launch"].t < 12, v["car.launch"].report())
        self.assertLess(v["car.motor_limit"].n, v["car.v_max"].n)  # the motor's speed caps this car first

    def test_the_parts_agree(self):
        v = self.v
        for k in ("power.inverter_ok", "power.protected"):
            self.assertEqual(v[k].status, "pass", f"{k}: {v[k].message}")
        self.assertTrue(v["power.sprint"].ok)
        self.assertFalse(v["power.cold_sprint"].ok)  # cold cells and low charge: the same demand fails
        self.assertTrue(v["car.trip"].ok, v["car.trip"].report())
        self.assertGreater(v["chassis.stiffness"].n, 0)


if __name__ == "__main__":
    unittest.main()
