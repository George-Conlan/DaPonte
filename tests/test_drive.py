"""Mobile-base drivetrains (roadmap item 117): differential, mecanum, omni and swerve kinematics, motor and
traction checks against hand calculations, odometry bounds, and a navigation base made from a drivetrain."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

MOTOR = "mech.motor(continuous: 0.05 [N*m], peak: 0.12 [N*m], max_speed: 600 rpm)"


def model(kind: str, body: str, extra: str = ", wheelbase: 300 mm") -> str:
    return wrap(f"""frame lab;
export @mechanics module base {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    export const d = kin.drive(kind: "{kind}", wheel_radius: 50 mm, track: 400 mm, mass: 10 kg{extra},
                               motor: {MOTOR}, ratio: 10, efficiency: 0.9);
    {body}
}}""")


def speeds(kind: str, vx="0 [m/s]", vy="0 [m/s]", wz="0 [deg/s]", extra=", wheelbase: 300 mm"):
    v = values(model(kind, f"export const w = kin.wheel_speeds(d, vx: {vx}, vy: {vy}, wz: {wz});", extra))
    return v["base.w"]


class Kinematics(unittest.TestCase):
    def test_mecanum_strafes(self):
        w = speeds("mecanum", vy="0.2 [m/s]")
        self.assertTrue(w.ok)
        self.assertEqual([round(x.n, 9) for x in w.value], [-4.0, 4.0, 4.0, -4.0])  # 0.2 / 0.05 = 4 rad/s

    def test_differential_cannot_strafe(self):
        w = speeds("differential", vy="0.1 [m/s]", extra="")
        self.assertFalse(w.ok)
        self.assertIn("cannot move sideways", w.value)
        w = speeds("differential", vx="0.1 [m/s]", wz="30 [deg/s]", extra="")
        b = 0.2
        self.assertAlmostEqual(w.value[0].n, (0.1 - math.pi / 6 * b) / 0.05)
        self.assertAlmostEqual(w.value[1].n, (0.1 + math.pi / 6 * b) / 0.05)

    def test_round_trip_for_every_holonomic_drive(self):
        for kind in ("mecanum", "omni4", "omni3"):
            v = values(model(kind, "export const w = kin.wheel_speeds(d, vx: 0.05 [m/s], vy: -0.03 [m/s], wz: 20 [deg/s]);\n"
                                   "    export const back = kin.body_velocity(d, wheels: match w { ok(ws) => ws, "
                                   "err(why) => [0 rpm] });"))
            b = v["base.back"]
            self.assertAlmostEqual(b.vx, 0.05, places=9, msg=kind)
            self.assertAlmostEqual(b.vy, -0.03, places=9, msg=kind)
            self.assertAlmostEqual(b.wz, math.radians(20), places=9, msg=kind)

    def test_swerve_points_its_wheels(self):
        v = values(model("swerve", "export const strafe = kin.steer(d, vx: 0 [m/s], vy: 0.2 [m/s]);\n"
                                   "    export const spin = kin.steer(d, vx: 0 [m/s], wz: 45 [deg/s]);"))
        self.assertEqual([round(a.n, 9) for a in v["base.strafe"]], [round(math.pi / 2, 9)] * 4)
        fl = v["base.spin"][0].n  # front-left at (+0.15, +0.2): spinning moves it toward -x, +y... tangent
        self.assertAlmostEqual(fl, math.atan2(0.15, -0.2), places=9)

    def test_too_fast_for_the_motor(self):
        w = speeds("mecanum", vx="2 [m/s]")  # 40 rad/s at the wheel; the motor gives 6.28 after the 10:1 gear
        self.assertFalse(w.ok)
        self.assertIn("more than the motor allows", w.value)


class Checks(unittest.TestCase):
    def check(self, accel: str, speed: str):
        return values(model("mecanum", f"export const c = kin.drive_check(d, accel: {accel}, speed: {speed});"))["base.c"]

    def test_motor_and_speed_against_hand_calculation(self):
        c = self.check("2 [m/s^2]", "0.3 [m/s]")
        self.assertEqual(c.status, "pass", c.message)
        need = 10 * (2 + 9.80665 * 0.015) / 4 * 0.05 / (10 * 0.9)
        self.assertIn(f"{need:.3g} N m", c.message)
        self.assertIn("top speed 0.314 m/s", c.message)  # 600 rpm / 10 * 50 mm
        self.assertEqual(self.check("2 [m/s^2]", "0.5 [m/s]").status, "fail")

    def test_traction_limits_acceleration(self):
        c = self.check("9 [m/s^2]", "0.3 [m/s]")  # more than friction 0.8 x g can deliver
        self.assertEqual(c.status, "fail")
        self.assertIn("the wheels would spin", c.message)

    def test_odometry_bound(self):
        v = values(model("mecanum", "export const e = kin.odometry(d, distance: 1 m, counts_per_rev: 537.7, slip: 0.02);"))
        self.assertAlmostEqual(v["base.e"].n, 2 * math.pi * 0.05 / (537.7 * 10) + 0.02)

    def test_kind_needs_its_geometry(self):
        self.assertEqual(check_text(model("mecanum", "", extra="")).diags.codes(), ["DRIVE_MOTION_IMPOSSIBLE"])
        self.assertEqual(check_text(model("tank", "", extra="")).diags.codes(), ["TYPE_MISMATCH"])


class Navigation(unittest.TestCase):
    def test_base_from_a_drivetrain(self):
        src = model("differential", "", extra="").replace("}\n}", """}
@navigate module go {
    import std.navigate as nav;
    export const rover = nav.base_from(base.d, name: "rover", footprint: 250 mm, localization: "wheel odometry");
}
}""")
        v = values(src)
        b = v["go.rover"]
        self.assertAlmostEqual(b.max_speed, 600 * 2 * math.pi / 60 / 10 * 0.05)
        self.assertAlmostEqual(b.max_turn, 2 * b.max_speed / 0.4)


if __name__ == "__main__":
    unittest.main()
