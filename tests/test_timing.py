"""Time parameterization and dynamic feasibility (roadmap item 49; spec 9.3, 9.4)."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap


def model(motion_body: str, motors: str = ", motor: strong", gear: str = "") -> str:
    return wrap(f"""frame base;
@mechanics module m {{
    import std.mechanics as mech;
    export const strong = mech.motor(continuous: 5 [N*m]);
    export const weak = mech.motor(continuous: 0.01 [N*m]);
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg,
                      mass: 0.5 kg, com: [100 mm, 0 mm, 0 mm]{motors}{gear}),
        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg,
                      mass: 0.2 kg, com: [75 mm, 0 mm, 0 mm]{motors})
    ], tool: [150 mm, 0 mm, 0 mm]);
    export const a = [0 deg, 0 deg];
    export const b = [90 deg, -60 deg];
    export const target = point(250 mm, 0 mm, -100 mm, frame: base);
}}
@motion module mo {{
    import std.motion as motion;
    export const path = motion.joint_path(m.arm, start: m.a, goal: m.b, duration: 1 s);
    {motion_body}
}}""")


class Retime(unittest.TestCase):
    def test_shortest_min_jerk_duration_meets_the_limits(self):
        v = values(model("export const fast = motion.retime(path, max_speed: 90 [deg/s], max_accel: 180 [deg/s^2]);\n"
                         "export const v = motion.peak_speed(fast);\nexport const acc = motion.peak_accel(fast);"))
        # min-jerk peaks: s' = 1.875, s'' = 10/sqrt(3); the 90° joint sets both limits
        T_speed = 1.875 * (math.pi / 2) / (math.pi / 2)
        T_accel = math.sqrt(10 / math.sqrt(3) * (math.pi / 2) / math.pi)
        self.assertAlmostEqual(v["mo.fast"].duration, max(T_speed, T_accel), delta=0.005)
        self.assertAlmostEqual(v["mo.v"].n, math.pi / 2, delta=0.002)
        self.assertLessEqual(v["mo.acc"].n, math.pi * 1.001)

    def test_jerk_limit_slows_it_down(self):
        v = values(model("export const p1 = motion.retime(path, max_speed: 90 [deg/s], max_accel: 180 [deg/s^2]);\n"
                         "export const p2 = motion.retime(path, max_speed: 90 [deg/s], max_accel: 180 [deg/s^2], "
                         "max_jerk: 50 [deg/s^3]);"))
        self.assertGreater(v["mo.p2"].duration, v["mo.p1"].duration * 1.2)

    def test_linear_timing_has_no_finite_acceleration(self):
        r = check_text(model("export const acc = motion.peak_accel(path);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["MOTION_UNBOUNDED"])

    def test_retimed_line_respects_the_speed_limit(self):
        v = values(model("export const l = motion.line(m.arm, start: [0 deg, 90 deg], to: m.target, duration: 1 s);\n"
                         "export const t = motion.retime(l, max_speed: 45 [deg/s], max_accel: 90 [deg/s^2]);\n"
                         "export const v = motion.peak_speed(t);\nexport const end = motion.tool_at(t, t_end);\n"
                         "const t_end = 100 s;"))
        self.assertLessEqual(v["mo.v"].n, math.radians(45) * 1.01)
        x, _, z = (c.n for c in v["mo.end"].xyz)
        self.assertAlmostEqual(x, 0.250, places=3)
        self.assertAlmostEqual(z, -0.100, places=3)

    def test_units_are_checked(self):
        r = check_text(model("const p = motion.retime(path, max_speed: 90 [deg/s], max_accel: 90 [deg/s]);"))
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])


class DynamicCheck(unittest.TestCase):
    def test_linear_timing_is_unknown(self):
        v = values(model("export const c = motion.dynamic_check(path);"))
        self.assertEqual(v["mo.c"].status, "unknown")
        self.assertIn("starts and stops instantly", v["mo.c"].message)

    def test_strong_motors_pass(self):
        v = values(model("const fast = motion.retime(path, max_speed: 90 [deg/s], max_accel: 180 [deg/s^2]);\n"
                         "export const c = motion.dynamic_check(fast);"))
        self.assertEqual(v["mo.c"].status, "pass", v["mo.c"].message)
        self.assertIn("needs up to", v["mo.c"].message)

    def test_weak_motors_fail(self):
        v = values(model("const fast = motion.retime(path, max_speed: 90 [deg/s], max_accel: 180 [deg/s^2]);\n"
                         "export const c = motion.dynamic_check(fast);", motors=", motor: weak"))
        self.assertEqual(v["mo.c"].status, "fail")

    def test_missing_motor_is_unknown(self):
        v = values(model("const fast = motion.retime(path, max_speed: 90 [deg/s], max_accel: 180 [deg/s^2]);\n"
                         "export const c = motion.dynamic_check(fast);", motors=""))
        self.assertEqual(v["mo.c"].status, "unknown")
        self.assertIn("no motor model", v["mo.c"].message)

    def test_acceleration_adds_to_gravity(self):
        slow = values(model("const p = motion.retime(path, max_speed: 10 [deg/s], max_accel: 10 [deg/s^2]);\n"
                            "export const c = motion.dynamic_check(p);"))["mo.c"].message
        fast = values(model("const p = motion.retime(path, max_speed: 400 [deg/s], max_accel: 4000 [deg/s^2]);\n"
                            "export const c = motion.dynamic_check(p);"))["mo.c"].message

        def shoulder(msg):
            line = next(x for x in msg.splitlines() if "shoulder" in x)
            return float(line.split("needs up to ")[1].split(" ")[0])
        # slow: the peak is the static gravity torque at the horizontal start, 9.80665 * (0.5*0.1 + 0.2*0.275)
        self.assertAlmostEqual(shoulder(slow), 9.80665 * (0.05 + 0.055), delta=0.001)
        # fast: inertial torque raises the peak (the swing runs with gravity, so speeding up eases the start,
        # but the motor still needs more than the static torque elsewhere on the path)
        self.assertGreater(shoulder(fast), shoulder(slow) * 1.05)


if __name__ == "__main__":
    unittest.main()
