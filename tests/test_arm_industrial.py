"""Industrial arms (roadmap item 153): gearboxes, redundant arms and two arms together. Checked against what must hold:
a gearbox's sag and backlash at the tool match the hand calculation for a single horizontal link; a redundant
answer puts the tool exactly where and how it was asked (by the robot's own forward kinematics); self-motion moves
the joints while the tool stays put, and an arm with no spare joint has none; capsule clearance matches geometry."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte.std_arm import _seg_dist
from daponte.std_mechanics import fk_frame

SEVEN = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.arm as arm;
    const motor = mech.motor(continuous: 0.6 [N*m], peak: 1.8 [N*m]);
    const wave = arm.harmonic(ratio: 100, rated: 40 [N*m], peak: 80 [N*m], stiffness: 30000 [N*m/rad]);
    const small = arm.harmonic(ratio: 100, rated: 12 [N*m]);
    export const iiwa = mech.chain(base: base, joints: [
        mech.revolute("a1", axis: "z", offset: [0 mm, 0 mm, 340 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("a2", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg,
                      mass: 4 kg, com: [0 mm, 0 mm, 200 mm], motor: motor, transmission: wave),
        mech.revolute("a3", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("a4", axis: "y", offset: [0 mm, 0 mm, 400 mm], lower: -120 deg, upper: 120 deg,
                      mass: 3 kg, com: [0 mm, 0 mm, 200 mm], motor: motor, transmission: small),
        mech.revolute("a5", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("a6", axis: "y", offset: [0 mm, 0 mm, 400 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute("a7", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -175 deg, upper: 175 deg)
    ], tool: [0 mm, 0 mm, 126 mm]);
    export const six = mech.chain(base: base, joints: [
        mech.revolute("j1", axis: "z", offset: [0 mm, 0 mm, 300 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("j2", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute("j3", axis: "y", offset: [0 mm, 0 mm, 400 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute("j4", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("j5", axis: "y", offset: [0 mm, 0 mm, 400 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute("j6", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)
    ], tool: [0 mm, 0 mm, 100 mm]);
    BODY
}"""


def seven(body: str) -> str:
    return wrap(SEVEN.replace("BODY", body))


def codes(src):
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Gearboxes(unittest.TestCase):
    LINK = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.arm as arm;
    const motor = mech.motor(continuous: 1 [N*m]);
    const gear = arm.cycloidal(ratio: 50, rated: 20 [N*m], stiffness: 10000 [N*m/rad], backlash: 2 arcmin);
    export const boom = mech.chain(base: base, joints: [
        mech.revolute("lift", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                      mass: 2 kg, com: [500 mm, 0 mm, 0 mm], motor: motor, transmission: gear)
    ], tool: [500 mm, 0 mm, 0 mm]);
    BODY
}"""

    def test_sag_and_backlash_by_hand(self):
        v = values(wrap(self.LINK.replace("BODY", "export const d = arm.deflection(boom, [0 deg], payload: 1 kg);")))
        torque = (2 * 0.5 + 1 * 0.5) * 9.80665  # about the joint, horizontal
        self.assertAlmostEqual(v["m.d"].daponte_member("compliance").n, 0.5 * torque / 10000, places=8)
        self.assertAlmostEqual(v["m.d"].daponte_member("backlash").n, 0.5 * math.radians(2 / 60) / 2, places=9)

    def test_rating_check(self):
        v = values(wrap(self.LINK.replace("BODY", "export const light = arm.gearbox_check(boom, [0 deg], payload: 1 kg);\n"
                                                  "export const heavy = arm.gearbox_check(boom, [0 deg], payload: 5 kg);\n"
                                                  "export const peak = arm.gearbox_check(boom, [0 deg], payload: 5 kg, "
                                                  'duty: "peak");')))
        self.assertEqual((v["m.light"].status, v["m.heavy"].status, v["m.peak"].status), ("pass", "fail", "pass"))

    def test_a_gearbox_is_a_transmission(self):
        # the motor check sees the gearbox's ratio and efficiency: 1 N*m x 50 x 0.85 holds what 14.7 N*m needs
        v = values(wrap(self.LINK.replace("BODY", "export const t = mech.torque_check(boom, [0 deg], payload: 1 kg);")))
        self.assertEqual(v["m.t"].status, "pass")

    def test_defaults_and_refusals(self):
        v = values(seven("export const w = arm.harmonic(ratio: 100, rated: 12 [N*m]);"))
        self.assertIn("typical efficiency, stiffness, backlash", v["m.w"].daponte_fmt())
        self.assertIn("ARM_INVALID", codes(seven("export const w = arm.harmonic(ratio: 100, rated: 12 [N*m], "
                                                 "peak: 5 [N*m]);")))

    def test_no_ratings_is_unknown(self):
        v = values(seven("export const g = arm.gearbox_check(six, [0 deg, 0 deg, 0 deg, 0 deg, 0 deg, 0 deg]);"))
        self.assertEqual(v["m.g"].status, "unknown")


class Redundant(unittest.TestCase):
    def test_the_tool_lands_where_and_how_it_was_asked(self):
        v = values(seven("export const q = arm.ik(iiwa, target: point(500 mm, 100 mm, 300 mm, frame: base), "
                         "orientation: rot_y(180 deg));"))
        r = v["m.q"]
        self.assertTrue(r.reached)
        p, R = fk_frame(v["m.iiwa"], r.q)
        self.assertLess(math.dist(p, (0.5, 0.1, 0.3)), 1e-5)
        want = ((-1, 0, 0), (0, 1, 0), (0, 0, -1))  # rot_y(180 deg)
        self.assertLess(max(abs(R[i][j] - want[i][j]) for i in range(3) for j in range(3)), 1e-4)
        self.assertGreater(r.margin, math.radians(10))  # the spare joint kept everything off its limits

    def test_self_motion_holds_the_tool(self):
        v = values(seven("const q = arm.ik(iiwa, target: point(500 mm, 100 mm, 300 mm, frame: base), "
                         "orientation: rot_y(180 deg));\n"
                         "export const s = arm.self_motion(iiwa, q.q, step: 2 deg, max_steps: 60);"))
        s = v["m.s"]
        self.assertGreater(max(s.swing), math.radians(20))
        self.assertLess(s.drift, 1e-6)

    def test_six_joints_have_no_self_motion(self):
        self.assertIn("ARM_NOT_REDUNDANT", codes(seven(
            "export const s = arm.self_motion(six, [0 deg, 30 deg, 60 deg, 0 deg, 30 deg, 0 deg]);")))

    def test_out_of_reach(self):
        v = values(seven("export const q = arm.ik(iiwa, target: point(3000 mm, 0 mm, 0 mm, frame: base));"))
        self.assertFalse(v["m.q"].reached)


TWO = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.kinematics as kin;
    import std.arm as arm;
    fn side(name: Text, y: Length) -> Branch = kin.branch(name, mount: [0 mm, y, 0 mm], tool: [300 mm, 0 mm, 0 mm],
        joints: [mech.revolute("yaw", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                               radius: 20 mm)]);
    export const pair = kin.tree(base: base, branches: [side("left", 100 mm), side("right", -100 mm)]);
    BODY
}"""


class MovingLoads(unittest.TestCase):
    SWING = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.arm as arm;
    const motor = mech.motor(continuous: 0.5 [N*m], peak: 1.5 [N*m], max_speed: 3000 rpm);
    const gear = arm.harmonic(ratio: 50, rated: 20 [N*m], peak: 40 [N*m], efficiency: 0.8, life: 7000 h,
                              rated_speed: 2000 rpm);
    export const yaw = mech.chain(base: base, joints: [
        mech.revolute("yaw", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg,
                      mass: 0 kg, motor: motor, transmission: gear)
    ], tool: [400 mm, 0 mm, 0 mm]);
    export const boom = mech.chain(base: base, joints: [
        mech.revolute("lift", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                      mass: 2 kg, com: [300 mm, 0 mm, 0 mm], motor: motor, transmission: gear)
    ], tool: [500 mm, 0 mm, 0 mm]);
    BODY
}"""

    def src(self, body):
        return wrap(self.SWING.replace("BODY", body))

    def test_holding_still_is_static_gravity(self):
        v = values(self.src("export const l = arm.move_loads(boom, poses: [[20 deg], [20 deg]], time: 1 s, payload: 1 kg);\n"
                            "export const g = mech.gravity_torques(boom, [20 deg], payload: 1 kg);"))
        self.assertAlmostEqual(v["m.l"].peak[0], abs(v["m.g"][0].n), places=9)
        self.assertAlmostEqual(v["m.l"].rms[0], abs(v["m.g"][0].n), places=9)

    def test_a_level_swing_is_inertia_times_acceleration(self):
        # 3 kg at 400 mm swung 90 deg in 1 s: the quintic's peak acceleration is 5.7735 x 90 deg / 1 s^2
        v = values(self.src("export const l = arm.move_loads(yaw, poses: [[0 deg], [90 deg]], time: 1 s, payload: 3 kg, "
                            "rate: 20000 Hz);"))
        want = 3 * 0.4 ** 2 * (10 / math.sqrt(3)) * math.pi / 2
        self.assertAlmostEqual(v["m.l"].peak[0], want, delta=want * 1e-4)

    def test_life_scales_by_the_catalogue_rule(self):
        v = values(self.src("export const z = 1;"))
        g = v["m.yaw"].movable[0].transmission
        self.assertAlmostEqual(g.life_at(20.0, 2000 * 2 * math.pi / 60) / 3600, 7000.0)
        self.assertAlmostEqual(g.life_at(10.0, 1000 * 2 * math.pi / 60) / 3600, 7000.0 * 8 * 2)

    def test_drive_check(self):
        body = ("const l = arm.move_loads(boom, poses: [[-30 deg], [30 deg], [-30 deg]], time: 2 s, payload: PAY);\n"
                "export const short = arm.drive_check(l, hours: 1000 h);\nexport const long = arm.drive_check(l, hours: "
                "1000000 h);")
        v = values(self.src(body.replace("PAY", "1 kg")))
        self.assertEqual((v["m.short"].status, v["m.long"].status), ("pass", "fail"))
        self.assertIn("cube-mean", v["m.long"].message)
        v = values(self.src(body.replace("PAY", "8 kg")))
        self.assertEqual(v["m.short"].status, "fail")  # the motor cannot hold 8 kg out at 500 mm

    def test_refusals(self):
        self.assertIn("ARM_INVALID", codes(self.src("export const l = arm.move_loads(yaw, poses: [[0 deg]], time: 1 s);")))
        self.assertIn("JOINT_LIMIT", codes(self.src("export const l = arm.move_loads(boom, poses: [[0 deg], [120 deg]], "
                                                    "time: 1 s);")))
        self.assertIn("TYPE_MISMATCH", codes(self.src("export const c = arm.drive_check(yaw, hours: 10 h);")))


class TwoArms(unittest.TestCase):
    def test_parallel_arms(self):
        v = values(wrap(TWO.replace("BODY", "export const gap = arm.clearance(pair, [0 deg, 0 deg], a: \"left\", "
                                            "b: \"right\");")))
        self.assertAlmostEqual(v["m.gap"].n, 0.200 - 0.040, places=9)

    def test_arms_that_cross(self):
        v = values(wrap(TWO.replace("BODY", """export const ok = arm.clearance_check(pair, poses: [[0 deg, 0 deg],
        [10 deg, -10 deg]], a: "left", b: "right", min: 20 mm);
    export const crash = arm.clearance_check(pair, poses: [[0 deg, 0 deg], [-45 deg, 45 deg]], a: "left", b: "right",
        min: 20 mm);""")))
        self.assertEqual((v["m.ok"].status, v["m.crash"].status), ("pass", "fail"))
        self.assertIn("of the way from pose 1 to 2", v["m.crash"].message)  # they meet on the way, not at the end

    def test_segment_distance(self):
        self.assertAlmostEqual(_seg_dist((0, 0, 0), (1, 0, 0), (0.5, 1, -1), (0.5, 1, 1)), 1.0)
        self.assertAlmostEqual(_seg_dist((0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 0, 0)), 1.0)

    def test_unknown_branch(self):
        self.assertIn("ARM_INVALID", codes(wrap(TWO.replace("BODY", "export const g = arm.clearance(pair, "
                                                                    "[0 deg, 0 deg], a: \"left\", b: \"middle\");"))))


if __name__ == "__main__":
    unittest.main()
