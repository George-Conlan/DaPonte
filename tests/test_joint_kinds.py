"""Prismatic and fixed joints, and mixed joint vectors (roadmap item 42; spec 6.5, 9.3-9.4)."""

import unittest

from helpers import check_text, evaluate, values, wrap

ARM = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("turn", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg),
        mech.prismatic("lift", axis: "z", offset: [0 mm, 0 mm, 100 mm], lower: 0 mm, upper: 200 mm, mass: 1 kg),
        mech.fixed("mount", offset: [50 mm, 0 mm, 0 mm])
    ], tool: [20 mm, 0 mm, 0 mm]);
    export const q = mech.q(arm, turn: 90 deg, lift: 50 mm);
"""


def model(body: str) -> str:
    return wrap(ARM + body + "\n}")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class JointKinds(unittest.TestCase):
    def test_fk_through_revolute_prismatic_and_fixed(self):
        v = values(model("export const p = mech.fk(arm, q);"))
        x, y, z = (c.n for c in v["m.p"].xyz)
        self.assertAlmostEqual(x, 0.0, places=9)
        self.assertAlmostEqual(y, 0.070, places=9)
        self.assertAlmostEqual(z, 0.150, places=9)

    def test_joint_vector_members_have_their_own_kinds(self):
        r = check_text(model("export const h = q.lift + 1 mm;\nexport const a = q.turn + 1 deg;"))
        self.assertTrue(r.ok, r.diags.codes())
        self.assertEqual(codes(model("const bad = q.lift + 1 deg;")), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(model("const bad = q[0];")), ["TYPE_MISMATCH"])

    def test_fixed_joints_take_no_value(self):
        r = check_text(model("const x = q.mount;"))
        self.assertEqual(r.diags.codes(), ["MEMBER_UNDEFINED"])

    def test_a_list_of_angles_is_refused_for_a_sliding_robot(self):
        r = check_text(model("const p = mech.fk(arm, [90 deg, 50 deg]);"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("joint 'lift' of this robot slides", r.diags.items[0].message)
        self.assertIn("mech.q(robot, turn: …, lift: …)", r.diags.items[0].help)

    def test_mech_q_checks_every_joint(self):
        self.assertEqual(codes(model("const a = mech.q(arm, turn: 0 deg);")), ["JOINT_COUNT_MISMATCH"])
        self.assertEqual(codes(model("const a = mech.q(arm, turn: 0 deg, lift: 10 deg);")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(model("const a = mech.q(arm, turn: 0 deg, lift: 1 mm, lfit: 1 mm);")),
                         ["MEMBER_UNDEFINED"])

    def test_prismatic_limit_is_reported_in_millimetres(self):
        r = check_text(model("export const p = mech.fk(arm, mech.q(arm, turn: 0 deg, lift: 300 mm));"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["JOINT_LIMIT"])
        self.assertIn("at 300 mm is outside its limits [0 mm, 200 mm]", r.diags.items[0].message)

    def test_gravity_on_a_slide_is_a_force(self):
        v = values(model("export const g = mech.gravity_torques(arm, q);\n"
                         "export const lift = g.lift;\nexport const turn = g.turn;"))
        self.assertAlmostEqual(v["m.lift"].n, 9.80665, places=6)  # the slide pushes the 1 kg link up
        self.assertAlmostEqual(v["m.turn"].n, 0.0, places=9)
        r = check_text(model("const g = mech.gravity_torques(arm, q);\nconst bad = g.lift + 1 [N*m];"))
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])  # a force is not a torque

    def test_ik_returns_typed_values(self):
        v = values(model("export const s = mech.ik(arm, point(0 mm, 70 mm, 150 mm, frame: base), seed: q);\n"
                         "export const lift = s.lift;"))
        self.assertAlmostEqual(v["m.lift"].n, 0.050, places=4)

    def test_linear_speed_limit(self):
        src = wrap(ARM + """    export const home = mech.q(arm, turn: 0 deg, lift: 0 mm);
}
@motion module mo {
    import std.motion as motion;
    export const path = motion.joint_path(m.arm, start: m.home,
        goal: m.q, duration: 1 s, max_linear_speed: 20 [mm/s]);
}""")
        r = check_text(src)
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["MOTION_LIMIT"])
        self.assertIn("slide at 50 mm/s", r.diags.items[0].message)

    def test_a_robot_needs_a_moving_joint(self):
        src = wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    const arm = mech.chain(base: base, joints: [mech.fixed("post", offset: [0 mm, 0 mm, 10 mm])],
                           tool: [0 mm, 0 mm, 5 mm]);
}""")
        self.assertEqual(check_text(src).diags.codes(), ["TYPE_MISMATCH"])

    def test_mujoco_agrees_with_daponte(self):
        from daponte import std_sim

        if not std_sim.available():
            self.skipTest("MuJoCo is not installed")
        v = values(model("export const p = mech.fk(arm, q);"))
        xml = std_sim.mjcf(v["m.arm"])
        self.assertIn('type="slide"', xml)
        self.assertEqual(xml.count("<joint "), 2)  # the fixed mount has no joint
        self.assertLess(std_sim.fk_agreement(v["m.arm"], v["m.q"]), 1e-9)


if __name__ == "__main__":
    unittest.main()
