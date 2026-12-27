"""Function-body statements: var, assignment, bounded for loops, if statements (spec 5.1, 5.4)."""

import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import tolerance as tol


def run_errors(src):
    r = check_text(src)
    evaluate(r)
    return r.diags.codes()


class Statements(unittest.TestCase):
    def test_accumulate_over_a_list(self):
        src = wrap("fn total(links: Array<Length>) -> Length {\n var sum = 0 mm;\n"
                   " for l in links { sum = sum + l; }\n return sum;\n}\n"
                   "export const reach = total([160 mm, 180 mm, 60 mm]);")
        self.assertAlmostEqual(values(src)["reach"].n, 0.4)

    def test_range_loop_is_end_exclusive(self):
        src = wrap("fn sum_to(k: Int) -> Int {\n var acc = 0;\n for i in 0..k { acc = acc + i; }\n"
                   " return acc;\n}\nexport const x = sum_to(5);")
        self.assertEqual(values(src)["x"].n, 10)

    def test_if_statement_and_else_if(self):
        src = wrap("fn grade(x: Length) -> Scalar {\n var g = 0;\n"
                   " if x > 2 m { g = 3; } else if x > 1 m { g = 2; } else { g = 1; }\n return g;\n}\n"
                   "export const a = grade(3 m);\nexport const b = grade(1.5 m);\nexport const c = grade(0.5 m);")
        v = values(src)
        self.assertEqual([v[k].n for k in "abc"], [3, 2, 1])

    def test_tolerance_flows_through_var(self):
        src = wrap("fn stack(a: Length, b: Length) -> Length {\n var s = 0 mm;\n s = s + a;\n s = s + b;\n"
                   " return s;\n}\nexport const t = stack(160 mm ± 0.1 mm, 180 mm ± 0.15 mm);")
        v = values(src)["t"]
        self.assertAlmostEqual(tol.analyze(v.n, v.c).wc_upper, 0.00025)

    def test_var_that_later_gets_a_tolerance_is_checked(self):
        src = wrap("fn g() -> Bool {\n var total = 0 mm;\n total = total + (1 mm ± 0.1 mm);\n"
                   " return total < 1 m;\n}")
        self.assertEqual(codes(src), ["TOLERANCE_DROPPED"])

    def test_cannot_assign_to_const_or_parameter(self):
        self.assertEqual(codes(wrap("fn f() -> Length {\n const y = 1 m;\n y = 2 m;\n return y;\n}")),
                         ["ASSIGN_TO_CONST"])
        self.assertEqual(codes(wrap("fn f(x: Length) -> Length {\n x = 2 m;\n return x;\n}")), ["ASSIGN_TO_CONST"])
        self.assertEqual(codes(wrap("const k = 1 m;\nfn f() -> Length {\n k = 2 m;\n return k;\n}")),
                         ["ASSIGN_TO_CONST"])

    def test_assignment_keeps_units(self):
        self.assertEqual(codes(wrap("fn f() -> Length {\n var d = 0 mm;\n d = 2 s;\n return d;\n}")),
                         ["TYPE_UNIT_MISMATCH"])

    def test_loop_bounds_must_be_int(self):
        # Caught by the checker now (spec 5.1): neither a length nor a Scalar like 2.5 is a loop bound.
        self.assertEqual(codes(wrap("fn f() -> Int {\n var n = 0;\n for i in 0..2 m { n = n + 1; }\n"
                                    " return n;\n}")), ["LOOP_BOUND_INVALID"])
        self.assertEqual(codes(wrap("fn f() -> Int {\n var n = 0;\n for i in 0..2.5 { n = n + 1; }\n"
                                    " return n;\n}")), ["LOOP_BOUND_INVALID"])

    def test_block_scoping(self):
        src = wrap("fn f() -> Scalar {\n for i in 0..3 { const sq = i * i; }\n return sq;\n}")
        self.assertEqual(codes(src), ["NAME_UNDEFINED"])

    def test_no_shadowing_inside_a_function(self):
        self.assertEqual(codes(wrap("fn f(x: Scalar) -> Scalar {\n var x = 1;\n return x;\n}")),
                         ["DUPLICATE_DECLARATION"])

    def test_var_not_allowed_in_modules(self):
        self.assertEqual(codes(wrap("var x = 1;")), ["VAR_NOT_ALLOWED"])

    def test_return_anywhere_in_a_body(self):
        # an early return is fine (tests/test_control_flow.py has the rest); a path without one is not
        self.assertEqual(codes(wrap("fn f() -> Scalar {\n if true { return 1; }\n return 2;\n}")), [])
        self.assertEqual(codes(wrap("fn f() -> Scalar {\n if true { return 1; }\n}")), ["RETURN_MISSING"])

    def test_loop_budget(self):
        src = wrap("fn f() -> Scalar {\n var n = 0;\n for i in 0..2000000 { n = n + 1; }\n return n;\n}\n"
                   "const x = f();")
        self.assertIn("EVAL_BUDGET_EXCEEDED", run_errors(src))

    def test_loop_over_records(self):
        src = wrap("record Link { length: Length; mass: Mass; }\n"
                   "fn heaviest(links: Array<Link>) -> Mass {\n var best = 0 kg;\n"
                   " for l in links { if l.mass > best { best = l.mass; } }\n return best;\n}\n"
                   "export const m = heaviest([Link(length: 1 m, mass: 2 kg), Link(length: 1 m, mass: 5 kg)]);")
        self.assertAlmostEqual(values(src)["m"].n, 5.0)


if __name__ == "__main__":
    unittest.main()
