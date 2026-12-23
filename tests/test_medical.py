"""Medical mechanisms (roadmap item 163). Checked against hand calculations: a leg built from height and mass has
Winter's segment lengths and masses, and holding it straight out takes the sum of each segment's weight times its
reach; an instrument solved through a port has its shaft passing through the port; and an exoskeleton motor carries
its share of the joint torque through its gearing."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte.std_mechanics import fk_pose

G = 9.80665

BODY = """frame base;
frame hip;
@mechanics module m {
    import std.mechanics as mech;
    import std.medical as med;
    export const leg = med.limb(base: hip, kind: "leg", height: 1.75 m, mass: 70 kg);
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("j1", axis: "z", offset: [0 mm, 0 mm, 300 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("j2", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute("j3", axis: "y", offset: [0 mm, 0 mm, 350 mm], lower: -150 deg, upper: 150 deg),
        mech.revolute("j4", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("j5", axis: "y", offset: [0 mm, 0 mm, 300 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute("j6", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)
    ], tool: [0 mm, 0 mm, 150 mm], tool_axis: "z");
    BODY
}"""


def src(body: str) -> str:
    return wrap(BODY.replace("BODY", body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Limbs(unittest.TestCase):
    def test_winter_segments(self):
        leg = values(src("export const z = 1;"))["m.leg"]
        toe = fk_pose(leg, [0.0, 0.0, 0.0])[0]
        self.assertAlmostEqual(toe[0], 0.152 * 1.75, places=12)  # the foot points forward
        self.assertAlmostEqual(toe[2], -(0.245 + 0.246) * 1.75, places=12)
        self.assertAlmostEqual(sum(j.mass.n for j in leg.movable), (0.100 + 0.0465 + 0.0145) * 70, places=12)

    def test_holding_a_leg_out(self):
        v = values(src("export const t = mech.gravity_torques(leg, [-90 deg, 0 deg, 0 deg]);"))
        lt, ls = 0.245 * 1.75, 0.246 * 1.75
        want = G * (7.0 * 0.433 * lt + 0.0465 * 70 * (lt + 0.433 * ls) + 0.0145 * 70 * (lt + ls))
        self.assertAlmostEqual(abs(v["m.t"][0].n), want, places=9)

    def test_assist(self):
        v = values(src("const m1 = mech.motor(continuous: 1.5 [N*m]);\n"
                       "export const half = med.assist_check(leg, [-90 deg, 0 deg, 0 deg], share: 0.5, motor: m1, ratio: 50);\n"
                       "export const full = med.assist_check(leg, [-90 deg, 0 deg, 0 deg], share: 1, motor: m1, ratio: 30);"))
        self.assertEqual((v["m.half"].status, v["m.full"].status), ("pass", "fail"))  # 87 N·m: 1.1 vs 3.6 N·m at the motor
        self.assertIn("LIMIT", "".join(codes(src("const m1 = mech.motor(continuous: 1 [N*m]);\n"
                                                 "export const x = med.assist_check(leg, [-90 deg, -90 deg, 0 deg], "
                                                 "share: 0.5, motor: m1, ratio: 50);"))))  # a knee bent backwards


class Ports(unittest.TestCase):
    def test_shaft_through_the_port(self):
        v = values(src("export const q = med.through_port(arm, port: point(450 mm, 0 mm, 300 mm, frame: base), "
                       "tip: point(480 mm, 40 mm, 200 mm, frame: base));"))
        rob = v["m.arm"]
        tip, axis = fk_pose(rob, [x.n for x in v["m.q"]])
        self.assertLess(math.dist(tip, (0.48, 0.04, 0.2)), 1e-4)
        port = (0.45, 0.0, 0.3)
        d = [p - t for p, t in zip(port, tip)]
        along = sum(a * b for a, b in zip(d, axis))
        miss = math.sqrt(sum((x - along * a) ** 2 for x, a in zip(d, axis)))
        self.assertLess(miss, 1e-3)

    def test_port_check_between_poses(self):
        v = values(src("const p = point(450 mm, 0 mm, 300 mm, frame: base);\n"
                       "const q1 = med.through_port(arm, port: p, tip: point(480 mm, 40 mm, 200 mm, frame: base));\n"
                       "const q2 = med.through_port(arm, port: p, tip: point(420 mm, -40 mm, 210 mm, frame: base), seed: q1);\n"
                       "export const at_poses = med.port_check(arm, poses: [q1], port: p, tolerance: 1 mm);\n"
                       "export const moving = med.port_check(arm, poses: [q1, q2], port: p, tolerance: 0.001 mm);"))
        self.assertEqual(v["m.at_poses"].status, "pass")
        self.assertEqual(v["m.moving"].status, "fail")  # a straight joint move drifts off the port
        self.assertIn("of the way from pose 1 to 2", v["m.moving"].message)

    def test_a_planned_path_keeps_the_port(self):
        v = values(src("const p = point(450 mm, 0 mm, 300 mm, frame: base);\n"
                       "export const path = med.port_path(arm, port: p, tips: [point(480 mm, 40 mm, 200 mm, frame: base), "
                       "point(420 mm, -40 mm, 210 mm, frame: base)]);\n"
                       "export const keeps = med.port_check(arm, poses: path, port: p, tolerance: 0.5 mm);"))
        self.assertGreater(len(v["m.path"]), 40)  # 2 mm steps over about 100 mm
        self.assertEqual(v["m.keeps"].status, "pass")
        P = [[x.n for x in q] for q in v["m.path"]]
        jump = max(abs(a - b) for p, q in zip(P, P[1:]) for a, b in zip(p, q))
        self.assertLess(jump, math.radians(10))  # one branch throughout: no wrist flip between poses

    def test_refusals(self):
        self.assertIn("MEDICAL_INVALID", codes(src("export const q = med.through_port(arm, port: point(450 mm, 0 mm, "
                                                   "300 mm, frame: base), tip: point(450 mm, 0 mm, 300 mm, frame: base));")))
        self.assertIn("TYPE_MISMATCH", codes(src('export const t = med.limb(base: hip, kind: "tail", height: 1 m, '
                                                 'mass: 5 kg);')))


if __name__ == "__main__":
    unittest.main()
