"""Grippers (roadmap item 118): finger squeeze force from joint motors through the finger's Jacobian, and grip
checks (friction against weight and acceleration, with a safety factor) against hand calculations."""

import unittest

from helpers import check_text, evaluate, values, wrap

MOTOR = "mech.motor(continuous: 0.5 [N*m])"


def model(body: str, motor_b: str = f", motor: {MOTOR}") -> str:
    return wrap(f"""frame palm;
export @mechanics module hand {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    export const gripper = kin.tree(base: palm, branches: [
        kin.branch("a", mount: [0 mm, 20 mm, 0 mm], joints: [mech.revolute("j", axis: "z", offset: [0 mm, 0 mm, 0 mm],
                   lower: -45 deg, upper: 45 deg, motor: {MOTOR})], tool: [50 mm, 0 mm, 0 mm]),
        kin.branch("b", mount: [0 mm, -20 mm, 0 mm], joints: [mech.revolute("j", axis: "z", offset: [0 mm, 0 mm, 0 mm],
                   lower: -45 deg, upper: 45 deg{motor_b})], tool: [50 mm, 0 mm, 0 mm])
    ]);
    const open = [0 deg, 0 deg];
    {body}
}}""")


def check(mass: str, extra: str = "", motor_b: str = f", motor: {MOTOR}"):
    v = values(model(f'export const c = kin.grip_check(gripper, open, fingers: ["a", "b"], mass: {mass}, '
                     f"friction: 0.5{extra});", motor_b))
    return v["hand.c"]


class Grip(unittest.TestCase):
    def test_squeeze_force_is_torque_over_lever(self):
        v = values(model("export const f = kin.grip_force(gripper, open, \"a\", toward: point(50 mm, 0 mm, 0 mm, frame: palm));"))
        self.assertAlmostEqual(v["hand.f"].n, 0.5 / 0.050, places=4)  # 0.5 N m over a 50 mm finger

    def test_holds_or_drops_by_hand_calculation(self):
        # two fingers x 10 N x friction 0.5 = 10 N; safety 2 x m x g
        self.assertEqual(check("500 g").status, "pass")   # needs 9.81 N
        c = check("1 kg")                                 # needs 19.6 N
        self.assertEqual(c.status, "fail")
        self.assertIn("friction holds 10 N against 19.6 N", c.message)
        self.assertEqual(check("500 g", ", accel: 5 [m/s^2]").status, "fail")  # shaking it harder needs more

    def test_unknown_without_a_motor_model(self):
        c = check("100 g", motor_b="")
        self.assertEqual(c.status, "unknown")
        self.assertIn("b.j has no motor model", c.message)

    def test_inputs(self):
        r = check_text(model('const c = kin.grip_check(gripper, open, fingers: ["a", "thumb"], mass: 1 kg, friction: 0.5);'))
        self.assertEqual(r.diags.codes(), ["KIN_TREE_INVALID"])
        r = check_text(model('export const c = kin.grip_check(gripper, open, fingers: ["a"], mass: 1 kg, friction: 0.5);'))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["GRIP_INVALID"])


if __name__ == "__main__":
    unittest.main()
