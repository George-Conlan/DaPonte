"""kin.stance_torques / kin.stance_check (Phase 22 item 143): joint torques when the feet carry the body. Checked
against hand calculations: equal shares on a symmetric square, shares shifted by an offset centre of mass, the femur
torque as foot force times lever, and the cases where feet cannot hold the body."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

G = 9.80665


def model(body_x="0 mm", stance='["a", "b", "c", "d"]', extra="", rated="0.5 [N*m]") -> str:
    # four legs on a square pointing out front and back (feet at x = +-160 mm), each a femur (pitch) and a straight-down shin; leg mass zero so the hand sums are exact
    return wrap(f"""frame base;
export @mechanics module m {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    const servo = mech.motor(continuous: {rated}, peak: 1 [N*m]);
    fn leg(name: Text, x: Length, y: Length, yaw: Angle) -> Branch = kin.branch(name, mount: [x, y, 0 mm],
        rotate: rot_z(yaw), tool: [0 mm, 0 mm, -80 mm],
        joints: [mech.revolute("femur", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                               motor: servo),
                 mech.fixed("shin", offset: [60 mm, 0 mm, 0 mm])]);
    export const robot = kin.tree(base: base, body_mass: 2 kg, body_com: [{body_x}, 0 mm, 0 mm], branches: [
        leg("a", 100 mm, 100 mm, 0 deg), leg("b", 100 mm, -100 mm, 0 deg), leg("c", -100 mm, 100 mm, 180 deg),
        leg("d", -100 mm, -100 mm, 180 deg)]);
    export const q = [0 deg, 0 deg, 0 deg, 0 deg];
    export const torques = kin.stance_torques(robot, q, stance: {stance});
    {extra}
}}""")


def codes(src):
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Shares(unittest.TestCase):
    def test_equal_shares_on_a_square(self):
        t = values(model())["m.torques"]
        # each foot holds 2 kg / 4; its femur holds that force at the 60 mm lever
        for x in t:
            self.assertAlmostEqual(abs(x.n), 0.5 * G * 0.060, places=9)

    def test_an_offset_centre_of_mass_loads_the_near_feet(self):
        t = values(model(body_x="50 mm"))["m.torques"]
        # moment balance: front feet (x = 160 mm with the lever) carry more. Feet at x = +-160 mm, com at 50 mm:
        # f_front = W/4 (1 + 50/160), f_back = W/4 (1 - 50/160)
        w = 2 * G
        front, back = w / 4 * (1 + 50 / 160), w / 4 * (1 - 50 / 160)
        self.assertAlmostEqual(abs(t[0].n), front * 0.060, places=9)
        self.assertAlmostEqual(abs(t[2].n), back * 0.060, places=9)

    def test_dynamic_factor_scales_the_load(self):
        v = values(model(extra="export const fast = kin.stance_torques(robot, q, stance: [\"a\", \"b\", \"c\", \"d\"], "
                                "dynamic: 1.3);"))
        self.assertAlmostEqual(v["m.fast"][0].n, 1.3 * v["m.torques"][0].n, places=12)


class Refusals(unittest.TestCase):
    def test_outside_the_feet_tips(self):
        self.assertIn("KIN_STANCE_INVALID", codes(model(body_x="400 mm")))

    def test_two_feet_cannot_hold_it(self):
        self.assertIn("KIN_STANCE_INVALID", codes(model(stance='["a", "b"]')))

    def test_an_unknown_leg(self):
        self.assertIn("KIN_TREE_INVALID", codes(model(stance='["a", "b", "e"]')))


class Check(unittest.TestCase):
    def test_pass_and_fail_against_the_motor(self):
        need = 0.5 * G * 0.060  # 0.294 N m per femur
        ok = values(model(rated="0.5 [N*m]", extra="export const c = kin.stance_check(robot, q, stance: "
                          "[\"a\", \"b\", \"c\", \"d\"]);"))["m.c"]
        bad = values(model(rated="0.2 [N*m]", extra="export const c = kin.stance_check(robot, q, stance: "
                           "[\"a\", \"b\", \"c\", \"d\"]);"))["m.c"]
        self.assertEqual((ok.status, bad.status), ("pass", "fail"))
        self.assertIn(f"safety factor {0.2 / need:.2f}", bad.message)

    def test_peak_duty(self):
        v = values(model(rated="0.2 [N*m]", extra="export const c = kin.stance_check(robot, q, stance: "
                         "[\"a\", \"b\", \"c\", \"d\"], duty: \"peak\");"))["m.c"]
        self.assertEqual(v.status, "pass")
        self.assertTrue(math.isclose(1 / (0.5 * G * 0.060), float(v.message.split("safety factor ")[1][:4]),
                                     rel_tol=0.01))


if __name__ == "__main__":
    unittest.main()
