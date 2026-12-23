"""@mechanics / std.mechanics (milestone M3 slice; spec 9.3-9.4)."""

import math
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values, wrap

from daponte import std_cad
from daponte import tolerance as tol

ROOT = Path(__file__).resolve().parents[1]


def mech(body: str) -> str:
    return wrap("frame base;\nframe other;\n@mechanics module m {\nimport std.mechanics as mech;\n" + body + "\n}")


# Planar two-link arm in the x-z plane: both joints about y, links along +z at zero angles.
TWO_LINK = """
export const arm = mech.chain(base: base, joints: [
    mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg,
                  mass: 1 kg, com: [0 mm, 0 mm, 500 mm]),
    mech.revolute(name: "elbow", axis: "y", offset: [0 mm, 0 mm, 1000 mm ± 1 mm], lower: -150 deg, upper: 150 deg)
], tool: [0 mm, 0 mm, 800 mm]);
"""


def run_errors(src: str) -> list[str]:
    r = check_text(src)
    evaluate(r)
    return r.diags.codes()


class Mechanics(unittest.TestCase):
    def test_fk_matches_formula(self):
        v = values(mech(TWO_LINK + "export const tip = mech.fk(arm, [30 deg, 45 deg]);"))
        tip = v["m.tip"]
        # Rotation about +y takes +z toward +x: x = L1 sin q1 + L2 sin(q1+q2), z = L1 cos q1 + L2 cos(q1+q2)
        q1, q12 = math.radians(30), math.radians(75)
        self.assertAlmostEqual(tip.xyz[0].n, 1.0 * math.sin(q1) + 0.8 * math.sin(q12))
        self.assertAlmostEqual(tip.xyz[2].n, 1.0 * math.cos(q1) + 0.8 * math.cos(q12))
        self.assertAlmostEqual(tol.analyze(tip.xyz[0].n, tip.xyz[0].c).wc_upper, 0.001 * math.sin(q1))

    def test_ik_round_trip(self):
        v = values(mech(TWO_LINK + "export const target = point(900 mm, 0 mm, 700 mm, frame: base);\n"
                        "export const q = mech.ik(arm, target);\n"
                        "export const err = distance(mech.fk(arm, q), target);"))
        self.assertLess(v["m.err"].n, 1e-4)
        self.assertEqual(len(v["m.q"]), 2)

    def test_ik_unreachable_is_proven_by_bound(self):
        self.assertIn("IK_UNREACHABLE", run_errors(mech(TWO_LINK + "const q = mech.ik(arm, point(3 m, 0 m, 0 m, frame: base));")))

    def test_ik_failure_is_inconclusive_not_unreachable(self):
        # One joint about z with the tool sideways: the tool sweeps a circle in the xy plane,
        # so a point straight above is within the distance bound but never reached.
        src = mech('const spin = mech.chain(base: base, joints: [mech.revolute(name: "j", axis: "z", '
                   'offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg)], tool: [100 mm, 0 mm, 0 mm]);\n'
                   "const q = mech.ik(spin, point(0 mm, 0 mm, 100 mm, frame: base));")
        errs = run_errors(src)
        self.assertIn("SOLVER_INCONCLUSIVE", errs)

    def test_ik_found_is_a_bool_check(self):
        v = values(mech(TWO_LINK + "export const yes = mech.ik_found(arm, point(900 mm, 0 mm, 700 mm, frame: base));\n"
                        "export const no = mech.ik_found(arm, point(5 m, 0 m, 0 m, frame: base));"))
        self.assertIs(v["m.yes"], True)
        self.assertIs(v["m.no"], False)

    def test_ik_with_tool_axis(self):
        # Reach (1000, 0, -800) mm with the tool pointing straight down (position + axis, spec 2.3).
        # Expected pose: shoulder 90° (upper arm horizontal), elbow 90° (forearm pointing down).
        v = values(mech(TWO_LINK + "export const down = direction(0, 0, -1, frame: base);\n"
                        "export const q = mech.ik(arm, point(1000 mm, 0 mm, -800 mm, frame: base), axis: down);\n"
                        "export const ax = mech.tool_axis(arm, q);\n"
                        "export const tip = mech.fk(arm, q);"))
        self.assertAlmostEqual(v["m.ax"].xyz[2].n, -1.0, places=5)
        self.assertAlmostEqual(v["m.tip"].xyz[0].n, 1.0, places=4)
        self.assertAlmostEqual(v["m.tip"].xyz[2].n, -0.8, places=4)

    def test_aim_points_the_tool_axis_at_a_point(self):
        src = mech('const head = mech.chain(base: base, joints: ['
                   'mech.revolute(name: "pan", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),'
                   'mech.revolute(name: "tilt", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -90 deg, upper: 90 deg)'
                   '], tool: [30 mm, 0 mm, 0 mm], tool_axis: "x");\n'
                   'export const q = mech.aim(head, at: point(1000 mm, 1000 mm, 100 mm, frame: base));')
        q = values(src)["m.q"]
        self.assertAlmostEqual(q[0].n, math.radians(45), places=5)
        self.assertAlmostEqual(q[1].n, 0.0, places=5)

    def test_aim_beyond_joint_limits_is_inconclusive(self):
        src = mech('const head = mech.chain(base: base, joints: ['
                   'mech.revolute(name: "pan", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -30 deg, upper: 30 deg),'
                   'mech.revolute(name: "tilt", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -30 deg, upper: 30 deg)'
                   '], tool: [30 mm, 0 mm, 0 mm], tool_axis: "x");\n'
                   'const q = mech.aim(head, at: point(-1000 mm, 0 mm, 100 mm, frame: base));')
        errs = run_errors(src)
        self.assertIn("SOLVER_INCONCLUSIVE", errs)

    def test_axis_must_be_in_base_frame(self):
        src = mech(TWO_LINK + "const q = mech.ik(arm, point(1 m, 0 m, 0 m, frame: base), "
                   "axis: direction(0, 0, 1, frame: other));")
        self.assertEqual(codes(src), ["FRAME_MISMATCH"])

    # ---- full orientation targets (6 constraints)

    SIX = """
export const six = mech.chain(base: base, joints: [
    mech.revolute(name: "j1", axis: "z", offset: [0 mm, 0 mm, 100 mm], lower: -170 deg, upper: 170 deg),
    mech.revolute(name: "j2", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg),
    mech.revolute(name: "j3", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg),
    mech.revolute(name: "j4", axis: "z", offset: [0 mm, 0 mm, 200 mm], lower: -170 deg, upper: 170 deg),
    mech.revolute(name: "j5", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg),
    mech.revolute(name: "j6", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)
], tool: [0 mm, 0 mm, 60 mm]);
// A reachable pose, built from known joint angles (20, 30, 40, 25, 35, 15 deg):
// the last link's rotation is Rz(j1) Ry(j2) Ry(j3) Rz(j4) Ry(j5) Rz(j6).
const known = [20 deg, 30 deg, 40 deg, 25 deg, 35 deg, 15 deg];
export const target = mech.fk(six, known);
export const want = rot_z(15 deg).then(rot_y(35 deg)).then(rot_z(25 deg)).then(rot_y(40 deg))
                    .then(rot_y(30 deg)).then(rot_z(20 deg));
"""

    def test_six_joint_arm_reaches_position_and_orientation(self):
        from daponte.std_mechanics import fk_frame, rotation_angle
        v = values(mech(self.SIX + "export const q = mech.ik(six, target, orientation: want);"))
        robot, q = v["m.six"], [a.n for a in v["m.q"]]
        tip, R = fk_frame(robot, q)
        want = tuple(tuple(x.n for x in row) for row in v["m.want"].m)
        self.assertLess(math.dist(tip, tuple(c.n for c in v["m.target"].xyz)), 1e-4)
        self.assertLess(math.degrees(rotation_angle(R, want)), 0.05)

    # covers: P09 (a five-joint arm given a fully constrained pose: no invented sixth degree of freedom)
    def test_P09_five_joint_arm_cannot_meet_any_full_pose(self):
        # Planar after the base yaw, so the point fixes the yaw at 0, but this orientation needs a yaw of 30°.
        five = """
const arm5 = mech.chain(base: base, joints: [
    mech.revolute(name: "yaw", axis: "z", offset: [0 mm, 0 mm, 100 mm], lower: -170 deg, upper: 170 deg),
    mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg),
    mech.revolute(name: "elbow", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg),
    mech.revolute(name: "wrist", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -120 deg, upper: 120 deg),
    mech.revolute(name: "roll", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)
], tool: [0 mm, 0 mm, 60 mm]);
const q = mech.ik(arm5, point(300 mm, 0 mm, 150 mm, frame: base), orientation: rot_y(90 deg).then(rot_z(30 deg)));
"""
        errs = run_errors(mech(five))
        self.assertIn("SOLVER_INCONCLUSIVE", errs)
        self.assertNotIn("IK_UNREACHABLE", errs)

    def test_axis_and_orientation_together_is_an_error(self):
        src = mech(self.SIX + "const q = mech.ik(six, target, axis: direction(0, 0, 1, frame: base), "
                   "orientation: want);")
        self.assertIn("MOTION_INVALID", run_errors(src))

    def test_orientation_must_be_a_rotation(self):
        self.assertEqual(codes(mech(self.SIX + "const q = mech.ik(six, target, orientation: 90 deg);")),
                         ["TYPE_MISMATCH"])

    def test_joint_limit(self):
        self.assertIn("JOINT_LIMIT", run_errors(mech(TWO_LINK + "const tip = mech.fk(arm, [0 deg, 170 deg]);")))

    def test_joint_count_mismatch(self):
        self.assertEqual(codes(mech(TWO_LINK + "const tip = mech.fk(arm, [0 deg]);")), ["JOINT_COUNT_MISMATCH"])

    def test_angles_must_be_angles(self):
        self.assertEqual(codes(mech(TWO_LINK + "const tip = mech.fk(arm, [0 mm, 0 mm]);")), ["TYPE_MISMATCH"])

    def test_duplicate_joint_names(self):
        src = mech('const r = mech.chain(base: base, joints: ['
                   'mech.revolute(name: "j", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -1 deg, upper: 1 deg),'
                   'mech.revolute(name: "j", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -1 deg, upper: 1 deg)'
                   '], tool: [0 mm, 0 mm, 1 mm]);')
        self.assertEqual(codes(src), ["JOINT_DUPLICATE"])

    def test_invalid_axis(self):
        src = mech('const j = mech.revolute(name: "j", axis: "w", offset: [0 mm, 0 mm, 0 mm], lower: -1 deg, upper: 1 deg);')
        self.assertEqual(codes(src), ["AXIS_INVALID"])

    def test_target_frame_must_match(self):
        src = mech(TWO_LINK + "const q = mech.ik(arm, point(1 m, 0 m, 0 m, frame: other));")
        self.assertEqual(codes(src), ["FRAME_MISMATCH"])

    def test_gravity_torque_hand_calc(self):
        v = values(mech(TWO_LINK + "export const t = mech.gravity_torques(arm, [90 deg, 0 deg], payload: 0.5 kg);"))
        g = 9.80665
        # Horizontal arm: 1 kg at 0.5 m plus 0.5 kg payload at 1.8 m about the shoulder; payload at 0.8 m about the elbow.
        self.assertAlmostEqual(abs(v["m.t"][0].n), g * (1 * 0.5 + 0.5 * 1.8), places=6)
        self.assertAlmostEqual(abs(v["m.t"][1].n), g * (0.5 * 0.8), places=6)
        self.assertEqual(v["m.t"][0].kind, "torque")

    def test_upright_arm_needs_no_torque(self):
        v = values(mech(TWO_LINK + "export const t = mech.gravity_torques(arm, [0 deg, 0 deg], payload: 0.5 kg);"))
        self.assertAlmostEqual(v["m.t"][0].n, 0.0)

    def test_std_mechanics_needs_mechanics_module(self):
        self.assertEqual(codes(wrap("import std.mechanics as mech;")), ["DOMAIN_CAPABILITY_REQUIRED"])

    @unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
    def test_B04_forearm_revision_propagates_from_cad_to_robot(self):
        from daponte.driver import check_file
        from daponte.impact import impact
        r = check_file(ROOT / "examples/forearm/src/arm.dp")
        self.assertEqual(r.diags.codes(), [])
        rep = impact(r, "forearm.length", "220 mm ± 0.15 mm")
        for name in ("forearm.parts.forearm", "forearm.parts.mass", "robot.arm", "robot.tool_at_pose",
                     "robot.holding", "robot.cup_pose"):
            self.assertIn(name, rep.changed)
        self.assertIn("shoulder_ok", rep.checks["newly failing"])
        self.assertIn("forearm.fits_printer", rep.checks["newly failing"])
        from daponte import std_sim
        if std_sim.available():  # the MuJoCo hold test agrees with the static torque check
            self.assertIn("trials.holds_pose", rep.checks["newly failing"])
            self.assertIn("trials.export_ok", rep.checks["still passing"])


if __name__ == "__main__":
    unittest.main()
