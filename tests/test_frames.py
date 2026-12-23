"""Frames, points, vectors and transforms (spec 6.3-6.4; P-series in 18.3)."""

import math
import unittest

from helpers import codes, values, wrap

from daponte import tolerance as tol

FRAMES = "frame base;\nframe tool;\n"
T_TOOL_BASE = (
    "const T = transform(from: tool, to: base, rotation: rot_z(90 deg), "
    "translation: vector(100 mm, 0 mm, 0 mm, frame: base));\n"
)


class Frames(unittest.TestCase):
    def test_point_minus_point_is_vector(self):
        src = wrap(FRAMES + "const a = point(1 m, 2 m, 0 m, frame: base);\n"
                   "const b = point(4 m, 6 m, 0 m, frame: base);\nexport const d = norm(b - a);")
        self.assertAlmostEqual(values(src)["d"].n, 5.0)

    def test_frames_must_match(self):
        src = wrap(FRAMES + "const a = point(1 m, 0 m, 0 m, frame: base);\n"
                   "const b = point(1 m, 0 m, 0 m, frame: tool);\nconst d = a - b;")
        self.assertEqual(codes(src), ["FRAME_TRANSFORM_REQUIRED"])

    def test_adding_points_is_invalid(self):
        src = wrap(FRAMES + "const a = point(1 m, 0 m, 0 m, frame: base);\nconst c = a + a;")
        self.assertEqual(codes(src), ["GEOMETRY_INVALID"])

    def test_point_needs_lengths(self):
        self.assertEqual(codes(wrap(FRAMES + "const a = point(1 s, 0 m, 0 m, frame: base);")),
                         ["TYPE_UNIT_MISMATCH"])

    def test_unknown_frame_type(self):
        self.assertEqual(codes(wrap(FRAMES + "fn f(p: Point<world>) -> Length = p.x;")), ["FRAME_UNKNOWN"])

    def test_declared_point_type(self):
        self.assertEqual(codes(wrap(FRAMES + "const p: Point<base> = point(1 m, 0 m, 0 m, frame: base);")), [])
        self.assertEqual(codes(wrap(FRAMES + "const p: Point<tool> = point(1 m, 0 m, 0 m, frame: base);")),
                         ["TYPE_MISMATCH"])

    def test_apply_rotation_and_translation(self):
        src = wrap(FRAMES + T_TOOL_BASE + "export const p = T.apply(point(10 mm, 0 mm, 0 mm, frame: tool));")
        p = values(src)["p"]
        self.assertEqual(p.frame.name, "base")
        self.assertAlmostEqual(p.xyz[0].n, 0.100)
        self.assertAlmostEqual(p.xyz[1].n, 0.010)

    def test_vectors_ignore_translation(self):
        src = wrap(FRAMES + T_TOOL_BASE + "export const v = T.apply(vector(10 mm, 0 mm, 0 mm, frame: tool));")
        v = values(src)["v"]
        self.assertAlmostEqual(v.xyz[0].n, 0.0)
        self.assertAlmostEqual(v.xyz[1].n, 0.010)

    def test_apply_wrong_frame(self):
        src = wrap(FRAMES + T_TOOL_BASE + "const p = T.apply(point(1 m, 0 m, 0 m, frame: base));")
        self.assertEqual(codes(src), ["FRAME_MISMATCH"])

    def test_P01_round_trip(self):
        src = wrap(FRAMES + T_TOOL_BASE + "const p = point(10 mm, 20 mm, 30 mm, frame: tool);\n"
                   "export const back = T.inverse().apply(T.apply(p));\nexport const err = distance(back, p);")
        v = values(src)
        self.assertEqual(v["back"].frame.name, "tool")
        self.assertLess(v["err"].n, 1e-12)

    def test_P02_compose_mismatched_frames(self):
        src = wrap(FRAMES + "frame elbow;\n" + T_TOOL_BASE + "const U = transform(from: elbow, to: tool, "
                   "rotation: rot_z(0 deg), translation: vector(0 mm, 0 mm, 0 mm, frame: tool));\n"
                   "const bad = T.then(U);\nconst good: Transform<elbow, base> = U.then(T);")
        self.assertEqual(codes(src), ["FRAME_MISMATCH"])

    def test_translation_must_be_in_destination_frame(self):
        src = wrap(FRAMES + "const T = transform(from: tool, to: base, rotation: rot_z(0 deg), "
                   "translation: vector(1 m, 0 m, 0 m, frame: tool));")
        self.assertEqual(codes(src), ["FRAME_MISMATCH"])

    def test_direction_normalized_and_scaled(self):
        src = wrap(FRAMES + "const d = direction(3, 4, 0, frame: base);\nexport const v = d * 10 mm;")
        v = values(src)["v"]
        self.assertAlmostEqual(v.xyz[0].n, 0.006)
        self.assertAlmostEqual(v.xyz[1].n, 0.008)

    def test_zero_direction(self):
        from helpers import check_text, evaluate
        r = check_text(wrap(FRAMES + "const d = direction(0, 0, 0, frame: base);"))
        evaluate(r)
        self.assertIn("DIRECTION_ZERO", r.diags.codes())

    def test_two_link_fk_matches_formula_and_tolerance(self):
        src = wrap(
            "frame base;\nframe shoulder;\nframe elbow;\nframe tool;\n"
            "const l1 = 160 mm ± 0.1 mm;\nconst l2 = 180 mm ± 0.15 mm;\nconst q1 = 30 deg ± 0.3 deg;\n"
            "const TA = transform(from: shoulder, to: base, rotation: rot_z(q1), "
            "translation: vector(0 mm, 0 mm, 0 mm, frame: base));\n"
            "const TB = transform(from: elbow, to: shoulder, rotation: rot_z(45 deg), "
            "translation: vector(l1, 0 mm, 0 mm, frame: shoulder));\n"
            "const TC = transform(from: tool, to: elbow, rotation: rot_z(0 deg), "
            "translation: vector(l2, 0 mm, 0 mm, frame: elbow));\n"
            "export const tip = TC.then(TB).then(TA).apply(point(0 mm, 0 mm, 0 mm, frame: tool));\n"
            "export const x_formula = l1 * cos(q1) + l2 * cos(q1 + 45 deg);"
        )
        v = values(src)
        x = v["tip"].xyz[0]
        f = v["x_formula"]
        self.assertAlmostEqual(x.n, f.n)
        rx, rf = tol.analyze(x.n, x.c), tol.analyze(f.n, f.c)
        self.assertAlmostEqual(rx.rss_half, rf.rss_half)
        self.assertAlmostEqual(rx.wc_upper, rf.wc_upper)
        self.assertEqual(v["tip"].xyz[2].c, {})  # z is exactly 0 with no tolerance

    def test_components(self):
        src = wrap(FRAMES + "const p = point(1 m, 2 m, 3 m, frame: base);\nexport const z = p.z;")
        self.assertAlmostEqual(values(src)["z"].n, 3.0)

    def test_frame_from_other_module(self):
        src = wrap("export module world { export frame table; }\n"
                   "fn f(p: Point<world.table>) -> Length = p.x;\n"
                   "export const x = f(point(2 m, 0 m, 0 m, frame: world.table));")
        self.assertAlmostEqual(values(src)["x"].n, 2.0)


class IfExpressions(unittest.TestCase):
    def test_if_else_chain(self):
        src = wrap("fn clamp(x: Length) -> Length = if x > 2 m { 2 m } else if x < 1 m { 1 m } else { x };\n"
                   "export const a = clamp(5 m);\nexport const b = clamp(0.5 m);\nexport const c = clamp(1.5 m);")
        v = values(src)
        self.assertEqual([v[k].n for k in "abc"], [2.0, 1.0, 1.5])

    def test_branches_must_agree(self):
        self.assertEqual(codes(wrap("const x = if true { 1 m } else { 2 s };")), ["TYPE_UNIT_MISMATCH"])

    def test_condition_must_be_bool(self):
        self.assertEqual(codes(wrap("const x = if 1 m { 1 m } else { 2 m };")), ["TYPE_MISMATCH"])

    def test_else_required(self):
        self.assertEqual(codes(wrap("const x = if true { 1 m };")), ["SYNTAX_ERROR"])


if __name__ == "__main__":
    unittest.main()
