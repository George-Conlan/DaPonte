"""AngularAcceleration as a named quantity type (found missing by the arm project, roadmap item 132)."""

import math
import unittest

from helpers import codes, values, wrap


class AngularAcceleration(unittest.TestCase):
    def test_inertia_torque(self):
        r = values(wrap("fn spin(m: Mass, r: Length, a: AngularAcceleration) -> Torque = torque(m * r * r * (a / 1 rad));\n"
                        "export const alpha: AngularAcceleration = 360 [deg/s^2];\n"
                        "export const tq = spin(1 kg, 100 mm, alpha);"))
        self.assertAlmostEqual(r["alpha"].n, 2 * math.pi)
        self.assertAlmostEqual(r["tq"].n, 0.02 * math.pi)

    def test_rejects_a_speed(self):
        self.assertIn("TYPE_UNIT_MISMATCH", codes(wrap("export const bad: AngularAcceleration = 360 [deg/s];")))


if __name__ == "__main__":
    unittest.main()
