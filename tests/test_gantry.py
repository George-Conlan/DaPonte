"""Cartesian gantries (roadmap item 155). Checked against the formulas: resolution is travel per turn over steps; a
ball screw's critical speed and buckling load are the manufacturers' (end-support factors, safety 0.8 and 0.5);
thrust is 2 pi efficiency torque / lead; a belt carriage's natural frequency is that of a mass between two spans;
a tube's sag is beam theory's; and the motor's accelerating torque includes the load's reflected inertia."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

AXES = """@mechanics module m {
    import std.mechanics as mech;
    import std.gantry as gan;
    const stepper = mech.motor(continuous: 0.4 [N*m], peak: 0.45 [N*m], max_speed: 1000 rpm);
    export const x = gan.belt_axis(travel: 600 mm, pulley_teeth: 20, pitch: 2 mm, moving_mass: 1.5 kg, motor: stepper,
                                   tension: 120 N, stiffness: 60000 N, steps_per_rev: 200, microsteps: 16);
    export const bare = gan.belt_axis(travel: 600 mm, pulley_teeth: 20, pitch: 2 mm, moving_mass: 1.5 kg,
                                      motor: stepper);
    export const z = gan.screw_axis(travel: 150 mm, lead: 5 mm, diameter: 12 mm, root: 9.8 mm, length: 250 mm,
                                    supports: "fixed_supported", moving_mass: 3 kg, motor: stepper, rating: 4500 N,
                                    vertical: true);
    export const bridge = gan.beam(length: 800 mm, width: 40 mm, height: 80 mm, wall: 3 mm, material: "aluminium");
    BODY
}"""


def src(body: str) -> str:
    return wrap(AXES.replace("BODY", body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Axes(unittest.TestCase):
    def setUp(self):
        self.v = values(src("export const res = x.resolution;\nexport const cs = z.critical_speed;\n"
                            "export const bk = z.buckling;\nexport const th = z.thrust;\nexport const nf = x.natural_frequency;"))

    def test_resolution(self):
        self.assertAlmostEqual(self.v["m.res"].n, 0.040 / 3200, places=15)

    def test_screw_formulas(self):
        rpm = 15.1 * 9.8 / 250 ** 2 * 1e7 * 0.8
        self.assertAlmostEqual(self.v["m.cs"].n, rpm * 2 * math.pi / 60, places=6)
        self.assertAlmostEqual(self.v["m.bk"].n, 10.2 * 9.8 ** 4 / 250 ** 2 * 1e4 * 0.5, places=6)
        self.assertAlmostEqual(self.v["m.th"].n, 2 * math.pi * 0.9 * 0.4 / 0.005, places=6)

    def test_belt_natural_frequency(self):
        k = 60000 * 2 / 0.33  # two spans of 330 mm (half the travel plus the carriage clearance)
        self.assertAlmostEqual(self.v["m.nf"].n, math.sqrt(k / 1.5) / (2 * math.pi), places=9)


class Checks(unittest.TestCase):
    def test_belt_axis(self):
        v = values(src("export const ok = gan.axis_check(x, speed: 300 [mm/s], accel: 3 [m/s^2], force: 5 N);\n"
                       "export const hard = gan.axis_check(x, speed: 300 [mm/s], accel: 50 [m/s^2], force: 5 N);\n"
                       "export const blind = gan.axis_check(bare, speed: 300 [mm/s], accel: 3 [m/s^2]);"))
        self.assertEqual((v["m.ok"].status, v["m.hard"].status, v["m.blind"].status), ("pass", "fail", "unknown"))

    def test_reflected_inertia_counts(self):
        # pulley radius 40 mm / 2 pi; 1.5 kg reflects 1.5 r^2 onto the motor shaft
        v = values(src("export const c = gan.axis_check(x, speed: 100 [mm/s], accel: 5 [m/s^2]);"))
        r = 0.040 / (2 * math.pi)
        steady = 0.01 * 1.5 * 9.80665 * r / 0.95
        want = steady + 1.5 * r * r * 5 / r
        self.assertIn(f"accelerating torque {want:.3g} N·m", v["m.c"].message)

    def test_screw_axis(self):
        v = values(src("export const ok = gan.axis_check(z, speed: 20 [mm/s], accel: 0.5 [m/s^2], force: 200 N, "
                       "hours: 5000 h);\n"
                       "export const whip = gan.axis_check(z, speed: 300 [mm/s], accel: 0.5 [m/s^2]);"))
        self.assertEqual((v["m.ok"].status, v["m.whip"].status), ("pass", "fail"))
        self.assertIn("critical speed", v["m.whip"].message)

    def test_beam(self):
        v = values(src("export const own = bridge.deflection;\n"
                       "export const loaded = gan.sag(bridge, load: 60 N);\n"
                       "export const ok = gan.beam_check(bridge, load: 60 N, max_deflection: 0.05 mm);\n"
                       "export const soft = gan.beam_check(bridge, load: 600 N, max_deflection: 0.05 mm);"))
        I = (0.04 * 0.08 ** 3 - 0.034 * 0.074 ** 3) / 12
        w = 2700 * (0.04 * 0.08 - 0.034 * 0.074) * 9.80665
        self.assertAlmostEqual(v["m.own"].n, 5 * w * 0.8 ** 4 / (384 * 69e9 * I), places=12)
        self.assertAlmostEqual(v["m.loaded"].n - v["m.own"].n, 60 * 0.8 ** 3 / (48 * 69e9 * I), places=12)
        self.assertEqual((v["m.ok"].status, v["m.soft"].status), ("pass", "fail"))

    def test_refusals(self):
        self.assertIn("GANTRY_UNKNOWN", codes(src("export const c = x.critical_speed;")))
        self.assertIn("GANTRY_INVALID", codes(src("export const s = gan.screw_axis(travel: 100 mm, lead: 5 mm, "
                                                  "diameter: 10 mm, root: 12 mm, moving_mass: 1 kg);")))
        # std.gantry is Da Ponte source (item 168): its support names are checked when it runs
        self.assertIn("GANTRY_INVALID", codes(src('export const s = gan.screw_axis(travel: 100 mm, lead: 5 mm, '
                                                 'diameter: 10 mm, supports: "glued", moving_mass: 1 kg);')))


if __name__ == "__main__":
    unittest.main()
