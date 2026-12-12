"""Aerial robots (roadmap item 122b): multirotor sizing from the propeller model (thrust-to-weight, hover throttle,
hover power and time) against hand calculations, and a simulated climb-and-hold at a declared control rate."""

import math
import unittest

from helpers import check_text, values, wrap

RHO, G = 1.225, 9.80665


def model(mass: str = "650 g", body: str = "", rate: str = "400 Hz") -> str:
    return wrap(f"""@electrical module power {{
    import std.electrical as elec;
    export const pack = elec.battery(name: "4S 1500", voltage: 14.8 V, capacity: 1500 [mA*h], max_current: 100 A);
}}
module drone {{
    import std.aerial as air;
    const prop = air.rotor(diameter: 127 mm, ct: 0.11, cp: 0.045, max_speed: 18000 rpm);
    export const quad = air.multirotor(name: "5-inch quad", mass: {mass}, layout: "quad_x", arm: 110 mm,
                                       rotor: prop, battery: power.pack);
    export const ok = air.check(quad);
    export const hop = air.fly(quad, climb: 1 m, rate: {rate}, duration: 4 s);
    {body}
}}""")


class Sizing(unittest.TestCase):
    def test_hover_against_the_propeller_model(self):
        v = values(model("550 g", "export const t = quad.hover_time; export const r = quad.thrust_to_weight;"))
        n_max = 300.0
        t_max = 0.11 * RHO * n_max ** 2 * 0.127 ** 4
        self.assertAlmostEqual(v["drone.r"].n, 4 * t_max / (0.55 * G))
        n = math.sqrt(0.55 * G / 4 / (0.11 * RHO * 0.127 ** 4))
        power = 4 * 0.045 * RHO * n ** 3 * 0.127 ** 5 / 0.75
        self.assertAlmostEqual(v["drone.t"].n, 1.5 * 0.8 * 14.8 * 3600 / power)
        self.assertEqual(v["drone.ok"].status, "pass", v["drone.ok"].message)
        self.assertIn(f"{n / n_max:.0%} of full rotor speed", v["drone.ok"].message)

    def test_too_heavy_fails_thrust_to_weight(self):
        c = values(model("650 g"))["drone.ok"]  # 1.98 : 1, under the 2 : 1 asked for
        self.assertEqual(c.status, "fail")
        self.assertIn("thrust-to-weight 1.98", c.message)

    def test_layout_is_checked(self):
        self.assertEqual(check_text(model().replace('"quad_x"', '"tricopter"')).diags.codes(), ["TYPE_MISMATCH"])


class Flight(unittest.TestCase):
    def test_climbs_and_holds(self):
        f = values(model("550 g"))["drone.hop"]
        self.assertFalse(f.failed(), f.report())
        self.assertAlmostEqual(f.reached, 1.0, delta=0.05)
        self.assertLess(f.max_tilt, math.radians(5))  # the initial roll disturbance is rejected

    def test_too_slow_a_controller_crashes(self):
        f = values(model("550 g", rate="5 Hz"))["drone.hop"]
        self.assertIsNotNone(f.crashed, f.report())
        self.assertIn("CRASHED", f.report())


if __name__ == "__main__":
    unittest.main()
