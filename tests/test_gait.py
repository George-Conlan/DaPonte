"""Legged locomotion (roadmap item 116): explicit gaits (which legs swing together), foot paths solved by IK at
every sample and checked for joint limits and static stability, then walked in MuJoCo."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_sim


def leg(name: str, x: int, side: int) -> str:
    y = 30 * side
    return (f'kin.branch("{name}", mount: [{x} mm, {40 * side} mm, 0 mm], joints: ['
            'mech.revolute("coxa", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -70 deg, upper: 70 deg, mass: 15 g), '
            f'mech.revolute("femur", axis: "x", offset: [0 mm, {y} mm, 0 mm], lower: -90 deg, upper: 90 deg, mass: 20 g, '
            f'com: [0 mm, {25 * side} mm, 0 mm]), '
            f'mech.revolute("tibia", axis: "x", offset: [0 mm, {50 * side} mm, 0 mm], lower: -120 deg, upper: 120 deg, '
            f'mass: 25 g, com: [0 mm, 0 mm, -30 mm])], tool: [0 mm, 0 mm, -60 mm])')


LEGS = (("lf", 70, 1), ("lm", 0, 1), ("lb", -70, 1), ("rf", 70, -1), ("rm", 0, -1), ("rb", -70, -1))
TRIPOD = '[["lf", "rm", "lb"], ["rf", "lm", "rb"]]'
STAND = "[" + ", ".join(["0 deg"] * 18) + "]"


def model(body: str) -> str:
    legs = ",\n        ".join(leg(*t) for t in LEGS)
    return wrap(f"""frame body;
export @mechanics module spider {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    export const robot = kin.tree(base: body, body_mass: 400 g, branches: [
        {legs}
    ]);
    const stand = {STAND};
    {body}
}}""")


def gait(stride: str = "40 mm", phases: str = TRIPOD, extra: str = "") -> str:
    return f"kin.gait(robot, stand: stand, phases: {phases}, stride: {stride}, lift: 20 mm, cycle: 1 s{extra})"


class Gaits(unittest.TestCase):
    def test_tripod_gait_is_checked_at_every_sample(self):
        v = values(model(f"export const plan = {gait()};\n    export const ok = plan.feasible;\n    export const v = plan.speed;"))
        g = v["spider.plan"]
        self.assertTrue(v["spider.ok"], g.report())
        self.assertAlmostEqual(v["spider.v"].n, 0.040)
        self.assertGreater(min(g.margins), 0.005)
        self.assertEqual(len(g.qs), 48)
        self.assertIn("duty factor 0.5", g.report())

    def test_a_stride_too_long_is_reported_not_faked(self):
        g = values(model(f"export const plan = {gait('300 mm')};"))["spider.plan"]
        self.assertFalse(g.feasible)  # reachable, but the tripod tips: the body leaves the support triangle
        self.assertTrue(any("the margin is" in p for p in g.problems))
        g = values(model(f"export const plan = {gait('600 mm')};"))["spider.plan"]
        self.assertTrue(any("cannot reach its foot target" in p for p in g.problems))

    def test_wave_gait_has_a_bigger_margin_than_tripod(self):
        wave = '[["lf"], ["rm"], ["lb"], ["rf"], ["lm"], ["rb"]]'
        v = values(model(f"export const t = {gait()};\n    export const w = {gait(phases=wave)};"))
        self.assertGreater(min(v["spider.w"].margins), min(v["spider.t"].margins))  # five feet down, not three

    def test_inputs(self):
        def codes(phases: str) -> list:
            r = check_text(model(f"export const plan = {gait(phases=phases)};"))
            if r.ok:
                evaluate(r)
            return r.diags.codes()

        self.assertEqual(codes('[["lf"]]'), ["GAIT_INVALID"])  # one group: nothing stands while it swings
        self.assertEqual(codes('[["tail"], ["lf"]]'), ["GAIT_INVALID"])  # not a leg of this robot
        self.assertEqual(codes('["lf", "rf"]'), ["TYPE_MISMATCH"])  # groups, not single names

    @unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
    def test_the_spider_walks(self):
        v = values(model(f"export const plan = {gait()};\n    export const w = kin.walk(plan, cycles: 3);"))
        w = v["spider.w"]
        self.assertFalse(w.fell, w.report())
        self.assertGreater(w.distance, 0.5 * w.expected, w.report())
        self.assertLess(w.distance, 1.3 * w.expected, w.report())


if __name__ == "__main__":
    unittest.main()
