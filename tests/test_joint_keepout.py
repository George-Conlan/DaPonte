"""kin.joint_keepout (Phase 22 item 143): a coupled limit between two joints of every leg, at a pose or over a gait."""

import unittest

from helpers import check_text, evaluate, values, wrap


def model(check: str) -> str:
    return wrap(f"""frame base;
export @mechanics module m {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    fn leg(name: Text, y: Length) -> Branch = kin.branch(name, mount: [0 mm, y, 0 mm], tool: [60 mm, 0 mm, 0 mm],
        joints: [mech.revolute("femur", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),
                 mech.revolute("tibia", axis: "y", offset: [50 mm, 0 mm, 0 mm], lower: 0 deg, upper: 170 deg)]);
    export const robot = kin.tree(base: base, body_mass: 1 kg, branches: [leg("a", 50 mm), leg("b", -50 mm)]);
    const rule = [[52.5 deg, 130 deg], [-91 deg, 160 deg]];
    export const c = {check};
}}""")


def codes(src):
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class JointKeepout(unittest.TestCase):
    def test_clear_pose(self):
        c = values(model('kin.joint_keepout(robot, joint: "femur", other: "tibia", rule: rule, '
                         'q: [60 deg, 120 deg, 0 deg, 90 deg], when: "above", keep: "at_most")'))["m.c"]
        self.assertEqual(c.status, "pass")

    def test_the_strictest_row_applies(self):
        # femur 60 deg is above both bounds: the tibia must be at most 130 deg, and 140 is not
        c = values(model('kin.joint_keepout(robot, joint: "femur", other: "tibia", rule: rule, '
                         'q: [0 deg, 0 deg, 60 deg, 140 deg], when: "above", keep: "at_most")'))["m.c"]
        self.assertEqual(c.status, "fail")
        self.assertIn("b has femur 60 deg (above 52.5), so tibia must be at most 130 deg, but is 140 deg", c.message)

    def test_the_default_reading(self):
        # when below / keep at least: both femurs are below 52.5 deg, so each tibia must be at least 130 deg; the
        # -91 deg row does not apply to a femur at -90
        ok = values(model('kin.joint_keepout(robot, joint: "femur", other: "tibia", rule: rule, '
                          'q: [-90 deg, 135 deg, 0 deg, 140 deg])'))["m.c"]
        bad = values(model('kin.joint_keepout(robot, joint: "femur", other: "tibia", rule: rule, '
                           'q: [-90 deg, 135 deg, 0 deg, 100 deg])'))["m.c"]
        self.assertEqual((ok.status, bad.status), ("pass", "fail"))

    def test_one_of_pose_or_gait(self):
        self.assertIn("ARGUMENT_COUNT", codes(model('kin.joint_keepout(robot, joint: "femur", other: "tibia", '
                                                    'rule: rule)')))

    def test_words(self):
        self.assertIn("TYPE_MISMATCH", codes(model('kin.joint_keepout(robot, joint: "femur", other: "tibia", '
                                                   'rule: rule, q: [0 deg, 0 deg, 0 deg, 0 deg], when: "over")')))

    def test_joints_the_legs_do_not_have(self):
        self.assertIn("KIN_TREE_INVALID", codes(model('kin.joint_keepout(robot, joint: "femur", other: "coxa", '
                                                      'rule: rule, q: [0 deg, 0 deg, 0 deg, 0 deg])')))


if __name__ == "__main__":
    unittest.main()
