"""Core language conformance: spec Section 18.2 (L-series) plus parser basics."""

import math
import unittest

from helpers import codes, values, wrap


class Units(unittest.TestCase):
    def test_L01_add_mm_and_m(self):
        v = values(wrap("export const x = 100 mm + 0.2 m;"))["x"]
        self.assertAlmostEqual(v.n, 0.3)

    def test_L02_length_plus_time(self):
        self.assertEqual(codes(wrap("const x = 1 m + 2 s;")), ["TYPE_UNIT_MISMATCH"])

    def test_L03_scalar_where_angle_required(self):
        src = wrap("fn f(a: Angle) -> Scalar = cos(a);\nconst x = f(0.5);")
        self.assertEqual(codes(src), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const x = cos(0.5);")), ["TYPE_KIND_MISMATCH"])

    def test_L04_energy_where_torque_required(self):
        src = wrap("fn f(t: Torque) -> Torque = t;\nconst e: Energy = 3 J;\nconst x = f(e);")
        self.assertEqual(codes(src), ["TYPE_KIND_MISMATCH"])

    def test_composite_literal_takes_kind_from_context(self):
        v = values(wrap("export const t: Torque = 0.5 [N*m];"))["t"]
        self.assertEqual(v.kind, "torque")

    def test_kind_constructor_does_not_convert_energy(self):
        self.assertEqual(codes(wrap("const e: Energy = 1 J;\nconst t = torque(e);")), ["TYPE_KIND_MISMATCH"])

    def test_L05_wrong_units_to_function(self):
        src = wrap(
            "fn average_speed(distance: Length, duration: Time) -> LinearSpeed = distance / duration;\n"
            "const x = average_speed(180 mm, 2 kg);"
        )
        result_codes = codes(src)
        self.assertEqual(result_codes, ["TYPE_UNIT_MISMATCH"])

    def test_spec_12_5_average_speed(self):
        v = values(wrap(
            "fn average_speed(distance: Length, duration: Time) -> LinearSpeed = distance / duration;\n"
            "export const speed = average_speed(180 mm, 2 s);"
        ))["speed"]
        self.assertAlmostEqual(v.n, 0.09)

    def test_zero_duration_is_an_error_not_infinity(self):
        result = check_text_eval(wrap("const speed = 1 m / 0 s;"))
        self.assertIn("NUMERIC_DIVISION_BY_ZERO", result)

    def test_degrees_convert(self):
        v = values(wrap("export const a = 90 deg;"))["a"]
        self.assertAlmostEqual(v.n, math.pi / 2)

    def test_angle_per_time_is_angular_velocity(self):
        self.assertEqual(codes(wrap("const w: AngularVelocity = 90 [deg/s];")), [])
        self.assertEqual(codes(wrap("const w: AngularVelocity = 2 Hz;")), ["TYPE_KIND_MISMATCH"])

    def test_unit_symbols_are_ordinary_names(self):
        # Unit symbols are ordinary names except right after a number (spec 5.2).
        v = values(wrap("const m = 3;\nconst A = 2 m;\nexport const s = m * A;"))
        self.assertAlmostEqual(v["s"].n, 6.0)  # 3 * (2 metres)
        self.assertEqual(codes(wrap("const m = 3;\nconst x = 2 m;")), ["UNIT_SHADOWS_NAME"])
        self.assertEqual(codes(wrap("const m = 3;\nconst x = 2 * m;")), [])

    def test_unknown_unit(self):
        self.assertEqual(codes(wrap("const x = 3 furlongs;")), ["UNIT_UNKNOWN"])


class Visibility(unittest.TestCase):
    def test_L06_private_helper(self):
        src = wrap("module lib {\n fn helper(x: Length) -> Length = x;\n}\nconst y = lib.helper(1 m);")
        self.assertEqual(codes(src), ["PRIVATE_SYMBOL"])

    def test_exported_member_ok(self):
        src = wrap("export module lib {\n export const a = 2 m;\n}\nexport const b = lib.a * 2;")
        self.assertAlmostEqual(values(src)["b"].n, 4.0)

    def test_lexical_access_to_ancestors(self):
        src = wrap("const base = 1 m;\nexport module inner {\n export const x = base + 1 m;\n}")
        self.assertAlmostEqual(values(src)["inner.x"].n, 2.0)

    def test_order_does_not_matter(self):
        self.assertAlmostEqual(values(wrap("export const a = b * 2;\nconst b = 3 m;"))["a"].n, 6.0)


class Structure(unittest.TestCase):
    def test_L08_constant_cycle(self):
        self.assertIn("CONST_CYCLE", codes(wrap("const a = b;\nconst b = a;")))

    def test_L09_unused_function_is_checked(self):
        self.assertEqual(codes(wrap("fn unused(x: Length) -> Length = x + 1 s;")), ["TYPE_UNIT_MISMATCH"])

    def test_duplicate_declaration(self):
        self.assertEqual(codes(wrap("const a = 1 m;\nconst a = 2 m;")), ["DUPLICATE_DECLARATION"])

    def test_one_root_module(self):
        self.assertEqual(codes("module a {}\nmodule b {}"), ["SYNTAX_ERROR"])

    def test_positional_after_named(self):
        src = wrap("fn f(a: Length, b: Length) -> Length = a + b;\nconst x = f(a: 1 m, 2 m);")
        self.assertEqual(codes(src), ["SYNTAX_ERROR"])

    def test_named_arguments_and_defaults(self):
        src = wrap("fn f(a: Length, b: Length = 1 m) -> Length = a - b;\nexport const x = f(b: 3 m, a: 10 m);"
                   "\nexport const y = f(5 m);")
        v = values(src)
        self.assertAlmostEqual(v["x"].n, 7.0)
        self.assertAlmostEqual(v["y"].n, 4.0)

    def test_block_body(self):
        src = wrap("fn hyp(a: Length, b: Length) -> Length {\n const sq = a^2 + b^2;\n return sqrt(sq);\n}\n"
                   "export const hyp_len = hyp(3 m, 4 m);")
        self.assertAlmostEqual(values(src)["hyp_len"].n, 5.0)

    def test_chained_comparison_rejected(self):
        self.assertEqual(codes(wrap("const x = 1 m < 2 m < 3 m;")), ["SYNTAX_ERROR"])

    def test_recursion_budget(self):
        result = check_text_eval(wrap("fn f(x: Length) -> Length = f(x);\nconst y = f(1 m);"))
        self.assertIn("EVAL_BUDGET_EXCEEDED", result)

    def test_choose_reports_unresolved(self):
        src = wrap("const l: Length = choose in 150 mm .. 250 mm minimizing l2 subject to [l2 > 1 m];\n"
                   "const l2 = 2 m;")
        self.assertEqual(codes(src), ["CHOICE_UNRESOLVED"])

    def test_planned_type(self):
        self.assertEqual(codes(wrap("fn f(x: ArtifactRef) -> Scalar = 1;")), ["TYPE_NOT_YET_SUPPORTED"])


def check_text_eval(src: str) -> list[str]:
    from helpers import check_text, evaluate

    r = check_text(src)
    evaluate(r)
    return r.diags.codes()


if __name__ == "__main__":
    unittest.main()
