"""Ground robots (roadmap item 154): Ackermann, skid-steer and tracked. Checked against closed forms: the ideal
steering angles satisfy cot(outer) - cot(inner) = track / wheelbase; a linkage with parallel arms steers both wheels
alike (so its error is exactly the Ackermann difference); cornering limits are sqrt(mu g R) and sqrt(g B R / 2h);
the scrub moments are mu W a and mu W L / 4; and the soil sinkage puts back the ground pressure through Bekker's law."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

# Wong, Theory of Ground Vehicles, table 2.3: n, kc (kN/m^(n+1)), kphi (kN/m^(n+2)), c (kPa), phi (deg)
DRY_SAND = (1.1, 0.99, 1528.43, 1.04, 28.0)

CART = """@mechanics module m {
    import std.mechanics as mech;
    import std.ground as gnd;
    const motor = mech.motor(continuous: 0.4 [N*m], peak: 1.2 [N*m], max_speed: 3000 rpm);
    export const cart = gnd.ackermann(wheelbase: 400 mm, track: 300 mm, wheel: 60 mm, mass: 12 kg, cg_height: 120 mm,
                                      max_steer: 30 deg, motor: motor, ratio: 10, drive: "rear");
    export const tank = gnd.tracked(length: 500 mm, width: 80 mm, gauge: 350 mm, sprocket: 50 mm, mass: 25 kg,
                                    motor: motor, ratio: 30, friction: 0.8, lateral_friction: 0.5);
    export const skid = gnd.skid_steer(wheelbase: 300 mm, track: 350 mm, wheel: 75 mm, mass: 15 kg, motor: motor,
                                       motors: 4, ratio: 20, friction: 0.9, lateral_friction: 0.6);
    BODY
}"""


def src(body: str) -> str:
    return wrap(CART.replace("BODY", body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Ackermann(unittest.TestCase):
    def test_ideal_angles(self):
        v = values(src("export const a = gnd.steer_angles(cart, radius: 1 m);"))
        inner, outer = (x.n for x in v["m.a"])
        self.assertAlmostEqual(1 / math.tan(outer) - 1 / math.tan(inner), 0.300 / 0.400, places=12)

    def test_parallel_arms_steer_alike(self):
        v = values(src("\n".join(f"export const o{d} = gnd.trapezoid_outer(cart, 50 mm, 0 deg, {d} deg);"
                                  for d in (5, 15, 25))))
        for d in (5, 15, 25):
            self.assertAlmostEqual(v[f"m.o{d}"].value.n, math.radians(d), places=9)

    def test_a_good_trapezoid_beats_parallel_arms(self):
        v = values(src("export const classic = gnd.ackermann_check(cart, arm: 50 mm, angle: 20.56 deg, "
                       "max_error: 2 deg);\n"
                       "export const flat = gnd.ackermann_check(cart, arm: 50 mm, angle: 0 deg, max_error: 2 deg);"))
        self.assertEqual((v["m.classic"].status, v["m.flat"].status), ("pass", "fail"))
        self.assertIn("rear axle's centre 20.6 deg", v["m.classic"].message)  # atan(track / 2 wheelbase)
        best = float(v["m.classic"].message.split("the best angle is ")[1].split(" deg")[0])
        outer = values(src("\n".join(f"export const o{d} = gnd.trapezoid_outer(cart, 50 mm, {best} deg, {d} deg);"
                                      for d in range(1, 31))))
        ideal = lambda i: math.atan(1 / (1 / math.tan(i) + 0.300 / 0.400))  # noqa: E731  cot(o) - cot(i) = B / L
        errs = [abs(outer[f"m.o{d}"].value.n - ideal(math.radians(d))) for d in range(1, 31)]
        self.assertLess(max(errs), math.radians(0.5))  # the searched angle beats the classic rule

    def test_cornering_limits(self):
        v = values(src("export const v1 = gnd.max_corner_speed(cart, radius: 2 m);"))
        self.assertAlmostEqual(v["m.v1"].n, math.sqrt(0.8 * 9.80665 * 2), places=9)  # slides before it tips
        tall = src("export const v2 = gnd.max_corner_speed(cart, radius: 2 m);").replace("cg_height: 120 mm",
                                                                                        "cg_height: 400 mm")
        self.assertAlmostEqual(values(tall)["m.v2"].n, math.sqrt(9.80665 * 0.3 * 2 / (2 * 0.4)), places=9)
        v = values(tall.replace("export const v2", "export const c = gnd.corner_check(cart, speed: 3 [m/s], "
                                                   "radius: 2 m);\n    export const v2"))
        self.assertEqual(v["m.c"].status, "fail")
        self.assertIn("tips over first", v["m.c"].message)

    def test_a_linkage_that_locks(self):
        # arms angled 70 deg inward: the tie rod cannot reach past 46 deg, short of a 50 deg lock
        src_ = src("export const c = gnd.ackermann_check(cart, arm: 60 mm, angle: 70 deg, max_error: 1 deg);")
        self.assertIn("GROUND_LINKAGE_LOCKS", codes(src_.replace("max_steer: 30 deg", "max_steer: 50 deg")))

    def test_too_tight(self):
        self.assertIn("GROUND_TOO_TIGHT", codes(src("export const a = gnd.steer_angles(cart, radius: 400 mm);")))

    def test_straight_line(self):
        v = values(src("export const ok = gnd.straight_check(cart, accel: 1 [m/s^2], speed: 1.5 [m/s]);\n"
                       "export const steep = gnd.straight_check(cart, accel: 0.5 [m/s^2], speed: 1 [m/s], grade: 40 deg);"))
        self.assertEqual((v["m.ok"].status, v["m.steep"].status), ("pass", "fail"))


class SkidSteer(unittest.TestCase):
    def test_scrub_moments(self):
        v = values(src("export const mt = tank.turning_moment;\nexport const ms = skid.turning_moment;"))
        self.assertAlmostEqual(v["m.mt"].n, 0.5 * 25 * 9.80665 * 0.5 / 4, places=9)
        self.assertAlmostEqual(v["m.ms"].n, 0.6 * 15 * 9.80665 * 0.3 / 2, places=9)

    def test_turning(self):
        v = values(src("export const spot = gnd.turn_check(tank, radius: 0 m);\n"
                       "export const wide = gnd.turn_check(skid, radius: 2 m, speed: 0.5 [m/s]);"))
        self.assertEqual((v["m.spot"].status, v["m.wide"].status), ("pass", "pass"))
        long_tank = src("export const spot = gnd.turn_check(tank, radius: 0 m);").replace(
            "length: 500 mm, width: 80 mm, gauge: 350 mm", "length: 1200 mm, width: 80 mm, gauge: 300 mm").replace(
            "lateral_friction: 0.5", "lateral_friction: 0.8")
        v = values(long_tank)
        self.assertEqual(v["m.spot"].status, "fail")  # L/B 4: the tracks cannot drag the long footprint round
        self.assertIn("L/B 4.00", v["m.spot"].message)


class Soil(unittest.TestCase):
    def test_sinkage_gives_back_the_pressure(self):
        v = values(src('export const t = gnd.terrain(tank, soil: "dry_sand");'))
        t = {k: q.n for k, q in v["m.t"].fields.items() if hasattr(q, "n")}
        n, kc, kphi, c, phi = DRY_SAND
        self.assertAlmostEqual((kc / 0.08 + kphi) * 1000 * t["sinkage"] ** n, 25 * 9.80665 / (2 * 0.08 * 0.5), places=6)
        self.assertAlmostEqual(t["drawbar_pull"], t["thrust"] - t["resistance"], places=9)
        self.assertAlmostEqual(t["thrust"], 2 * 0.08 * 0.5 * c * 1000 + 25 * 9.80665 * math.tan(math.radians(phi)),
                               places=9)

    def test_snow_versus_sand(self):
        v = values(src('export const sand = gnd.terrain(tank, soil: "dry_sand");\n'
                       'export const snow = gnd.terrain(tank, soil: "snow");\n'
                       'export const up = gnd.terrain_check(tank, soil: "sandy_loam", grade: 15 deg);'))
        self.assertGreater(v["m.snow"].fields["sinkage"].n, v["m.sand"].fields["sinkage"].n)
        self.assertEqual(v["m.up"].status, "pass")
        top = math.degrees(v["m.snow"].fields["max_grade"].n)
        more = values(src(f'export const c = gnd.terrain_check(tank, soil: "snow", grade: {top + 2:.3f} deg);\n'
                          f'export const d = gnd.terrain_check(tank, soil: "snow", grade: {top - 2:.3f} deg);'))
        self.assertEqual((more["m.c"].status, more["m.d"].status), ("fail", "pass"))
        steep = values(src('export const c = gnd.terrain_check(tank, soil: "dry_sand", grade: 30 deg);'))
        self.assertIn("friction angle (28 deg)", steep["m.c"].message)  # sand does not stand at 30 deg

    def test_refusals(self):
        # names and robot kinds are checked when the library runs (std.ground is Da Ponte source, item 168)
        self.assertIn("GROUND_INVALID", codes(src('export const t = gnd.terrain(tank, soil: "mud");')))
        self.assertIn("GROUND_INVALID", codes(src('export const t = gnd.terrain(skid, soil: "snow");')))
        self.assertIn("GROUND_INVALID", codes(src("export const t = gnd.turn_check(cart, radius: 1 m);")))


if __name__ == "__main__":
    unittest.main()
