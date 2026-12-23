"""Cartesian paths vs joint interpolation (roadmap item 48; spec 9.3): a straight tool line is built
from IK along the line; a joint-space path between the same ends is visibly not straight."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_motion


def model(body: str) -> str:
    return wrap(f"""frame base;
frame other;
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("elbow", axis: "z", offset: [200 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
    export const start = [0 deg, 90 deg];
    export const goal_point = point(250 mm, -100 mm, 0 mm, frame: base);
    export const goal = mech.ik(arm, goal_point, seed: start);
}}
@motion module mo {{
    import std.motion as motion;
    {body}
}}""")


class Cartesian(unittest.TestCase):
    def test_line_is_straight_and_joint_path_is_not(self):
        v = values(model("export const straight = motion.line(m.arm, start: m.start, to: m.goal_point, duration: 2 s);\n"
                         "export const curved = motion.joint_path(m.arm, start: m.start, goal: m.goal, duration: 2 s);\n"
                         "export const s1 = motion.straightness(straight);\n"
                         "export const s2 = motion.straightness(curved);\n"
                         "export const mid = motion.tool_at(straight, 1 s);"))
        self.assertLess(v["mo.s1"].n, 0.00005)  # within 0.05 mm of the line (2 mm waypoint chords)
        self.assertGreater(v["mo.s2"].n, 0.005)  # joint interpolation bows away by millimetres
        x, y, _ = (c.n for c in v["mo.mid"].xyz)
        self.assertAlmostEqual(x, 0.225, places=4)  # halfway from (200, 150) to (250, -100) mm
        self.assertAlmostEqual(y, 0.025, places=4)
        self.assertEqual(v["mo.straight"].kind, "cartesian")

    def test_line_ends_where_asked(self):
        v = values(model("export const p = motion.line(m.arm, start: m.start, to: m.goal_point, duration: 1 s);\n"
                         "export const end = motion.tool_at(p, 1 s);"))
        x, y, _ = (c.n for c in v["mo.end"].xyz)
        self.assertAlmostEqual(x, 0.250, places=4)
        self.assertAlmostEqual(y, -0.100, places=4)

    def test_line_through_the_unreachable_middle_says_where(self):
        src = model("export const p = motion.line(m.arm, start: m.start, "
                    "to: point(-150 mm, 20 mm, 0 mm, frame: base), duration: 1 s);").replace(
            "export const start = [0 deg, 90 deg];", "export const start = mech.ik(arm, point(150 mm, 20 mm, 0 mm, "
                                                     "frame: base), seed: [0 deg, 120 deg]);")
        r = check_text(src)
        evaluate(r)
        self.assertEqual(len(r.diags.codes()), 1)
        self.assertIn(r.diags.codes()[0], ("IK_UNREACHABLE", "SOLVER_INCONCLUSIVE", "PATH_DISCONTINUOUS"))
        self.assertIn("% along the line", r.diags.items[0].message)

    def test_branch_switch_is_detected(self):
        old = std_motion.BRANCH_JUMP_RAD
        std_motion.BRANCH_JUMP_RAD = 1e-6  # any motion counts as a jump: exercises the check itself
        try:
            r = check_text(model("export const p = motion.line(m.arm, start: m.start, to: m.goal_point, duration: 1 s);"))
            evaluate(r)
            self.assertEqual(r.diags.codes(), ["PATH_DISCONTINUOUS"])
        finally:
            std_motion.BRANCH_JUMP_RAD = old

    def test_speed_limit_on_a_line(self):
        r = check_text(model("export const p = motion.line(m.arm, start: m.start, to: m.goal_point, duration: 0.1 s, "
                             "max_speed: 60 [deg/s]);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["MOTION_LIMIT"])

    def test_target_frame_must_match(self):
        r = check_text(model("const p = motion.line(m.arm, start: m.start, to: point(0 mm, 0 mm, 0 mm, frame: other), "
                             "duration: 1 s);"))
        self.assertEqual(r.diags.codes(), ["FRAME_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
