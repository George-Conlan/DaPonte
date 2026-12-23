"""Quaternions, Euler conventions, wrenches, twists and typed joint vectors (spec 6.4-6.5)."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import tolerance as tol

FRAMES = "frame base;\nframe tool;\n"


def run_codes(src: str) -> list[str]:
    r = check_text(wrap(src))
    evaluate(r)
    return r.diags.codes()


def turned(rotation: str) -> str:
    """Where the tool-frame point (1 m, 0, 0) lands under a rotation."""
    return (FRAMES + f"export const p = transform(from: tool, to: base, rotation: {rotation}, "
            "translation: vector(0 mm, 0 mm, 0 mm, frame: base)).apply(point(1 m, 0 m, 0 m, frame: tool));")


class Quaternions(unittest.TestCase):
    def test_rotation_and_round_trip(self):
        h = math.sqrt(0.5)
        v = values(wrap(turned(f"quaternion({h}, 0, 0, {h}).to_rotation()")))["p"]
        self.assertAlmostEqual(v.xyz[0].n, 0, places=9)
        self.assertAlmostEqual(v.xyz[1].n, 1, places=9)
        for rot in ("rot_x(30 deg).then(rot_y(-50 deg)).then(rot_z(170 deg))", "rot_y(180 deg)", "rot_z(0 deg)"):
            q = values(wrap(f"export const q = ({rot}).to_quaternion();\n"
                            "export const back = q.to_rotation().to_quaternion();"))
            for c in "wxyz":
                self.assertAlmostEqual(getattr(q["q"], c).n, getattr(q["back"], c).n, places=9)
            self.assertGreaterEqual(q["q"].w.n, 0)  # w >= 0 convention
            norm = math.sqrt(sum(getattr(q["q"], c).n ** 2 for c in "wxyz"))
            self.assertAlmostEqual(norm, 1, places=12)

    def test_components_are_w_x_y_z(self):
        v = values(wrap("export const a = quaternion(1, 0, 0, 0).w;\nexport const b = quaternion(w: 0, x: 1, y: 0, z: 0).x;"))
        self.assertEqual([v["a"].n, v["b"].n], [1, 1])

    def test_validation(self):
        self.assertIn("QUATERNION_NOT_UNIT", run_codes("const q = quaternion(2, 0, 0, 0);"))
        self.assertIn("QUATERNION_INVALID", run_codes("const q = quaternion(0, 0, 0, 0, normalize: true);"))
        self.assertEqual(run_codes("const q = quaternion(2, 0, 0, 0, normalize: true);"), [])
        self.assertEqual(run_codes("const q = quaternion(1.0000005, 0, 0, 0);"), [])  # within 1e-6
        self.assertEqual(codes(wrap("const q = quaternion(1 m, 0, 0, 0);")), ["TYPE_UNIT_MISMATCH"])

    def test_tolerance_flows_through(self):
        v = values(wrap("export const q = rot_z(30 deg ± 1 deg).to_quaternion();"))["q"]
        self.assertGreater(tol.analyze(v.z.n, v.z.c).wc_upper, 0)


class Euler(unittest.TestCase):
    def test_conventions(self):
        cases = {
            'euler(convention: "zyx-intrinsic", angles: [90 deg, 0 deg, 0 deg])': (0, 1, 0),
            'euler(convention: "xyz-extrinsic", angles: [0 deg, 0 deg, 90 deg])': (0, 1, 0),
            'euler(convention: "zyz-intrinsic", angles: [90 deg, 90 deg, 0 deg])': (0, 0, -1),
        }
        for rot, want in cases.items():
            p = values(wrap(turned(rot)))["p"]
            for got, w in zip(p.xyz, want):
                self.assertAlmostEqual(got.n, w, places=9, msg=rot)

    def test_intrinsic_equals_reversed_extrinsic(self):
        a = values(wrap(turned('euler(convention: "zyx-intrinsic", angles: [30 deg, 20 deg, 10 deg])')))["p"]
        b = values(wrap(turned('euler(convention: "xyz-extrinsic", angles: [10 deg, 20 deg, 30 deg])')))["p"]
        c = values(wrap(turned("rot_z(30 deg).then(rot_y(20 deg)).then(rot_x(10 deg))")))["p"]
        for x, y in zip(a.xyz, b.xyz):
            self.assertAlmostEqual(x.n, y.n, places=12)
        self.assertNotAlmostEqual(a.xyz[2].n, c.xyz[2].n, places=3)  # composition order matters

    def test_convention_is_required_and_named(self):
        r = check_text(wrap("const r = euler(angles: [1 deg, 2 deg, 3 deg]);"))
        self.assertEqual(r.diags.codes(), ["ARGUMENT_MISSING"])
        self.assertIn("zyx-intrinsic", r.diags.items[0].help)
        for bad in ('"zyx"', '"zzx-intrinsic"', '"abc-intrinsic"', '"zyx-sideways"'):
            self.assertEqual(codes(wrap(f"const r = euler(convention: {bad}, angles: [1 deg, 2 deg, 3 deg]);")),
                             ["EULER_CONVENTION_INVALID"], bad)
        self.assertEqual(codes(wrap('const r = euler(convention: "zyx-intrinsic", angles: [1 deg, 2 deg]);')),
                         ["TYPE_MISMATCH"])


WRENCH = (FRAMES + "const w = wrench(force: [0 N, 0 N, -10 N], moment: [0 [N*m], 0 [N*m], 0 [N*m]], "
          "about: point(1 m, 0 m, 0 m, frame: base));\n")
TWIST = (FRAMES + "const t = twist(angular: [0 [rad/s], 0 [rad/s], 1 [rad/s]], linear: [0 [m/s], 0 [m/s], 0 [m/s]], "
         "about: point(0 m, 0 m, 0 m, frame: base));\n")


class WrenchesAndTwists(unittest.TestCase):
    def test_moving_a_wrench_shifts_its_moment(self):
        v = values(wrap(WRENCH + "export const m = w.moved_to(point(0 m, 0 m, 0 m, frame: base)).moment;"))["m"]
        self.assertEqual([round(c.n, 12) for c in v], [0, 10, 0])  # r x F = (1,0,0) x (0,0,-10)

    def test_moving_a_twist_shifts_its_velocity(self):
        v = values(wrap(TWIST + "export const lin = t.moved_to(point(2 m, 0 m, 0 m, frame: base)).linear;"))["lin"]
        self.assertEqual([round(c.n, 12) for c in v], [0, 2, 0])  # w x r = (0,0,1) x (2,0,0)

    def test_adding_needs_the_same_point(self):
        ok = WRENCH + "export const s = w + w;\nexport const f = s.force[2];"
        self.assertAlmostEqual(values(wrap(ok))["f"].n, -20)
        bad = WRENCH + "const s = w + w.moved_to(point(0 m, 0 m, 0 m, frame: base));"
        self.assertIn("REFERENCE_POINT_MISMATCH", run_codes(bad))
        moved = WRENCH + "const o = point(0 m, 0 m, 0 m, frame: base);\nconst s = w.moved_to(o) + w.moved_to(o);"
        self.assertEqual(run_codes(moved), [])

    def test_transform_rotates_parts_and_moves_the_point(self):
        src = (FRAMES + "const w = wrench(force: [1 N, 0 N, 0 N], moment: [0 [N*m], 0 [N*m], 1 [N*m]], "
               "about: point(1 m, 0 m, 0 m, frame: tool));\n"
               "const T = transform(from: tool, to: base, rotation: rot_z(90 deg), "
               "translation: vector(0 m, 0 m, 5 m, frame: base));\nexport const wb = T.apply(w);\n"
               "export const f = wb.force;\nexport const p = wb.about;")
        v = values(wrap(src))
        self.assertEqual([round(c.n, 12) for c in v["f"]], [0, 1, 0])
        self.assertEqual([round(c.n, 12) for c in v["p"].xyz], [0, 1, 5])

    def test_frames_and_kinds_are_checked(self):
        self.assertEqual(codes(wrap(WRENCH + "const s = w.moved_to(point(0 m, 0 m, 0 m, frame: tool));")),
                         ["FRAME_MISMATCH"])
        self.assertEqual(codes(wrap(WRENCH + TWIST.replace(FRAMES, "") + "const s = w + t;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(FRAMES + "const w = wrench(force: [1 N, 0 N, 0 N], moment: [1 J, 0 J, 0 J], "
                                    "about: point(0 m, 0 m, 0 m, frame: base));")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap(FRAMES + "const w = wrench(force: [1 N, 0 N], moment: [0 [N*m], 0 [N*m], 0 [N*m]], "
                                    "about: point(0 m, 0 m, 0 m, frame: base));")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(FRAMES + "const w: Wrench<base> = wrench(force: [1 N, 0 N, 0 N], "
                                    "moment: [0 [N*m], 0 [N*m], 0 [N*m]], about: point(0 m, 0 m, 0 m, frame: tool));")),
                         ["TYPE_MISMATCH"])


ROBOT = """
frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute(name: "elbow", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg)
    ], tool: [0 mm, 0 mm, 150 mm]);
    export const other = mech.chain(base: base, joints: [
        mech.revolute(name: "a", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute(name: "b", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg)
    ], tool: [0 mm, 0 mm, 150 mm]);
    export const q = mech.ik(arm, point(200 mm, 0 mm, 200 mm, frame: base));
    EXTRA
}
"""


class JointVectors(unittest.TestCase):
    def test_named_joints(self):
        r = check_text(wrap(ROBOT.replace("EXTRA", "export const e = q.elbow;\nexport const s = q[0];\n"
                                          "export const tip = mech.fk(arm, q);")))
        self.assertEqual(r.diags.codes(), [])
        q_t = next(s for s in r.checker.symbols if s.qualified.endswith("m.q")).type
        self.assertEqual(str(q_t), "JointAngles<base>(shoulder, elbow)")
        v = {s.qualified: x for s, x in evaluate(r).values}
        self.assertEqual(v["m.e"].n, v["m.q"][1].n)
        self.assertEqual(v["m.s"].n, v["m.q"][0].n)

    def test_angles_for_another_robot_are_refused(self):
        r = check_text(wrap(ROBOT.replace("EXTRA", "const tip = mech.fk(other, q);")))
        self.assertEqual(r.diags.codes(), ["JOINT_VECTOR_MISMATCH"])
        self.assertIn("(shoulder, elbow)", r.diags.items[0].message)

    def test_unknown_joint_and_plain_list_use(self):
        r = check_text(wrap(ROBOT.replace("EXTRA", "const w = q.wrist;")))
        self.assertEqual(r.diags.codes(), ["MEMBER_UNDEFINED"])
        self.assertIn("shoulder, elbow", r.diags.items[0].help)
        self.assertEqual(codes(wrap(ROBOT.replace("EXTRA", "const l: Array<Angle> = q;\n"
                                                  "fn first(xs: Array<Angle>) -> Angle = xs[0];\n"
                                                  "const f = first(q);"))), [])


if __name__ == "__main__":
    unittest.main()
