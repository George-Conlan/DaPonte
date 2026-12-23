"""Revision 0.5 conformance: spec Section 18.8 (N-series) as implemented in M1."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import tolerance as tol
from daponte.impact import impact


def without_teleop():
    """A build in which @teleop is reserved but not implemented (spec 1.2)."""
    from unittest import mock

    from daponte import annotations as ann
    return mock.patch.object(ann, "SUPPORTED_IN_THIS_BUILD", ann.SUPPORTED_IN_THIS_BUILD - {"teleop"})


class Annotations(unittest.TestCase):
    def test_N01_removed_annotation_names_replacement(self):
        r = check_text(wrap("@kinematics module fk {}"))
        self.assertEqual(r.diags.codes(), ["ANNOTATION_REMOVED"])
        self.assertIn("@mechanics", r.diags.items[0].help)

    def test_N02_fabricate_requires_valid_process(self):
        self.assertIn("ANNOTATION_ARG_MISSING", codes(wrap("@fabricate module p {}")))
        self.assertIn("ANNOTATION_ARG_INVALID", codes(wrap("@fabricate(process: lathe) module p {}")))
        self.assertEqual(
            [codes(wrap(f"@fabricate(process: {p}) module m {{}}")) for p in ("cnc", "print3d", "laser")],
            [[], [], []]  # every listed process is available now (items 58-60)
        )

    # covers: L12 (an unsupported annotation fails explicitly; no placeholder output)
    def test_N03_reserved_annotation(self):
        # every catalogued annotation is supported since item 79, so simulate a build without @teleop
        with without_teleop():
            r = check_text(wrap("@teleop module glove {}"))
        self.assertEqual(r.diags.codes(), ["ANNOTATION_NOT_YET_SUPPORTED"])
        self.assertIn("M5", r.diags.items[0].message)

    def test_library_is_supported(self):
        self.assertEqual(codes(wrap("@library module lib { export const a = 1 m; }")), [])

    def test_unknown_annotation_suggests(self):
        r = check_text(wrap("@mechanic module mech {}"))
        self.assertEqual(r.diags.codes(), ["ANNOTATION_UNKNOWN"])
        self.assertIn("@mechanics", r.diags.items[0].help)

    def test_two_domain_annotations(self):
        self.assertIn("ANNOTATION_CONFLICT", codes(wrap("@cad @motion module m {}")))

    def test_control_rate_must_be_frequency(self):
        self.assertIn("TYPE_UNIT_MISMATCH", codes(wrap("@control(rate: 5 ms) module c {}")))
        self.assertEqual(codes(wrap("@control(rate: 500 Hz) module c {}")), ["CONTROL_TICK_INVALID"])  # supported since item 75

    def test_std_import_inside_supported_module(self):
        self.assertEqual(codes(wrap("import std.power as pw;")), ["CAPABILITY_UNSUPPORTED"])

    def test_std_import_inside_reserved_module_not_doubled(self):
        with without_teleop():
            self.assertEqual(
                codes(wrap("@teleop module glove { import std.teleop as tp; const p = tp.map(1 m); }")),
                ["ANNOTATION_NOT_YET_SUPPORTED"],
            )


class Tolerances(unittest.TestCase):
    def test_N04_sum_of_two_tolerances(self):
        v = values(wrap("export const total = (100 mm ± 0.1 mm) + (50 mm ± 0.2 mm);"))["total"]
        r = tol.analyze(v.n, v.c)
        self.assertAlmostEqual(v.n, 0.150)
        self.assertAlmostEqual(r.wc_upper, 0.0003)
        self.assertAlmostEqual(r.wc_lower, -0.0003)
        self.assertAlmostEqual(r.rss_half, math.sqrt(0.0001**2 + 0.0002**2))
        self.assertEqual(len(v.c), 2)

    def test_N05_deviation_units(self):
        self.assertEqual(codes(wrap("const x = 10 mm ± 1 s;")), ["TYPE_UNIT_MISMATCH"])

    def test_N06_declared_type_drops_tolerance(self):
        self.assertEqual(codes(wrap("const x: Length = 1 m ± 1 mm;")), ["TOLERANCE_DROPPED"])
        self.assertEqual(codes(wrap("const x: Length = nominal(1 m ± 1 mm);")), [])
        self.assertEqual(codes(wrap("const x: Toleranced<Length> = 1 m ± 1 mm;")), [])

    def test_asymmetric(self):
        v = values(wrap("export const bore = 12 mm + 0.018 mm - 0 mm tol;"))["bore"]
        r = tol.analyze(v.n, v.c)
        self.assertAlmostEqual(r.wc_upper, 18e-6)
        self.assertAlmostEqual(r.wc_lower, 0.0)

    def test_subtraction_and_scaling(self):
        v = values(wrap("export const gap = 2 * (10 mm ± 0.1 mm) - (5 mm ± 0.05 mm);"))["gap"]
        r = tol.analyze(v.n, v.c)
        self.assertAlmostEqual(v.n, 0.015)
        self.assertAlmostEqual(r.wc_upper, 0.00025)

    def test_same_source_used_twice_is_correlated(self):
        # x - x has zero tolerance: both terms come from the same source.
        v = values(wrap("const x = 10 mm ± 1 mm;\nexport const d = x - x;"))["d"]
        r = tol.analyze(v.n, v.c)
        self.assertAlmostEqual(r.wc_upper, 0.0)

    def test_tolerance_through_user_function(self):
        src = wrap("fn double(x: Length) -> Length = x * 2;\nexport const y = double(1 m ± 1 mm);")
        v = values(src)["y"]
        self.assertAlmostEqual(tol.analyze(v.n, v.c).wc_upper, 0.002)

    def test_N07_planar_two_link_stack_up(self):
        # Independent hand calculation of RSS for x = l1 cos q + l2 cos(q + 45°).
        src = wrap(
            "const l1 = 160 mm ± 0.1 mm;\nconst l2 = 180 mm ± 0.15 mm;\nconst q = 30 deg ± 0.3 deg;\n"
            "export const x = l1 * cos(q) + l2 * cos(q + 45 deg);"
        )
        v = values(src)["x"]
        q, q2 = math.radians(30), math.radians(75)
        dx_dq = -(0.160 * math.sin(q) + 0.180 * math.sin(q2))
        terms = [math.cos(q) * 0.0001, math.cos(q2) * 0.00015, dx_dq * math.radians(0.3)]
        r = tol.analyze(v.n, v.c)
        self.assertAlmostEqual(v.n, 0.160 * math.cos(q) + 0.180 * math.cos(q2))
        self.assertAlmostEqual(r.rss_half, math.sqrt(sum(t * t for t in terms)))
        self.assertAlmostEqual(r.wc_upper, sum(abs(t) for t in terms))
        top = r.shares[0]
        self.assertEqual(top.source, "q")

    def test_upper_lower(self):
        v = values(wrap("export const u = upper(1 m ± 1 mm);\nexport const l = lower(1 m ± 1 mm);"))
        self.assertAlmostEqual(v["u"].n, 1.001)
        self.assertAlmostEqual(v["l"].n, 0.999)

    def test_negative_deviation_rejected(self):
        r = check_text(wrap("const x = 10 mm ± -1 mm;"))
        evaluate(r)
        self.assertIn("TOLERANCE_INVALID", r.diags.codes())

    def test_non_differentiable_point(self):
        r = check_text(wrap("const x = abs(0 mm ± 1 mm);"))
        evaluate(r)
        self.assertIn("TOLERANCE_PROPAGATION_UNSUPPORTED", r.diags.codes())


class Impact(unittest.TestCase):
    SRC = wrap(
        "const a = 1 m;\nconst b = 2 m;\nexport const sum = a + b;\nexport const only_b = b * 2;\n"
        "export const ok = sum < 3.5 m;"
    )

    def test_N13_dependents(self):
        r = check_text(self.SRC)
        rep = impact(r, "a", None)
        self.assertEqual({s.qualified for s in rep.affected}, {"sum", "ok"})
        self.assertIn("only_b", {s.qualified for s in rep.unaffected})

    def test_impact_with_new_value_flips_check(self):
        r = check_text(self.SRC)
        rep = impact(r, "a", "2 m")
        self.assertEqual(rep.checks.get("newly failing"), ["ok"])
        self.assertEqual(rep.before["only_b"], rep.after["only_b"])

    def test_superset_of_clean_rebuild_changes(self):
        # Everything whose value changes after the edit must be in the affected set.
        r = check_text(self.SRC)
        rep = impact(r, "b", "5 m")
        changed = {k for k in rep.before if rep.before[k] != rep.after[k]} - {"b"}
        self.assertTrue(changed <= {s.qualified for s in rep.affected})


if __name__ == "__main__":
    unittest.main()
