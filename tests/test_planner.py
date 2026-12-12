"""Sampling-based motion planning (roadmap item 51; spec 9.3): seeded RRT-Connect in joint space that
returns ok(path) or an inconclusive err, never a false 'no path exists'."""

import unittest

from helpers import check_text, evaluate, values, wrap


def model(body: str) -> str:
    return wrap(f"""frame base;
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg, radius: 8 mm),
        mech.revolute("elbow", axis: "z", offset: [200 mm, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg, radius: 8 mm)
    ], tool: [150 mm, 0 mm, 0 mm]);
}}
@motion module mo {{
    import std.motion as motion;
    export const wall = motion.keepout(center: point(300 mm, 0 mm, 0 mm, frame: base), size: [100 mm, 40 mm, 100 mm]);
    {body}
}}""")


PLAN = ("export const r = motion.plan(m.arm, start: [-60 deg, 0 deg], goal: [60 deg, 0 deg], duration: 3 s, "
        "zones: [wall], seed: {seed}{extra});")


class Planner(unittest.TestCase):
    def test_finds_a_way_around_the_wall(self):
        v = values(model(PLAN.format(seed=1, extra="") + "\n"
                         "export const direct = motion.joint_path(m.arm, start: [-60 deg, 0 deg], goal: [60 deg, 0 deg], "
                         "duration: 3 s);\n"
                         "export const c_direct = motion.collision_check(direct, zones: [wall]);"))
        r = v["mo.r"]
        self.assertTrue(r.ok, r.value)
        path = r.value
        self.assertAlmostEqual(path.q_at(0)[0], -1.0471975, places=6)
        self.assertAlmostEqual(path.q_at(path.duration)[0], 1.0471975, places=6)
        self.assertEqual(v["mo.c_direct"].status, "fail")  # the straight sweep hits the wall

    def test_planned_path_verifies(self):
        v = values(model(PLAN.format(seed=1, extra="") + "\n"
                         "export const c = match r { ok(p) => motion.collision_check(p, zones: [wall], step: 1 ms), "
                         "err(why) => motion.collision_check(motion.joint_path(m.arm, start: [0 deg, 0 deg], "
                         "goal: [0 deg, 0 deg], duration: 1 s)) };"))
        self.assertEqual(v["mo.c"].status, "pass", v["mo.c"].message)

    def test_same_seed_same_plan(self):
        a = values(model(PLAN.format(seed=4, extra="")))["mo.r"].value
        b = values(model(PLAN.format(seed=4, extra="")))["mo.r"].value
        self.assertEqual(a.waypoints, b.waypoints)

    def test_tiny_budget_is_inconclusive_not_impossible(self):
        r = values(model(PLAN.format(seed=1, extra=", budget: 1")))["mo.r"]
        self.assertFalse(r.ok)
        self.assertIn("inconclusive", r.value)
        self.assertIn("does not prove that none exists", r.value)

    def test_goal_in_collision_says_so(self):
        r = values(model("export const r = motion.plan(m.arm, start: [-60 deg, 0 deg], goal: [0 deg, 0 deg], "
                         "duration: 3 s, zones: [wall]);"))["mo.r"]
        self.assertFalse(r.ok)
        self.assertIn("goal configuration is in collision", r.value)

    def test_result_must_be_handled(self):
        src = model("const r = motion.plan(m.arm, start: [-60 deg, 0 deg], goal: [60 deg, 0 deg], duration: 3 s);\n"
                    "const t = motion.tool_at(r, 1 s);")
        self.assertEqual(check_text(src).diags.codes(), ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
