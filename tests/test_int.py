"""Int: whole numbers with checked overflow (spec 5.1)."""

import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte.evaluator import fmt_value


def typ(src: str, name: str) -> str:
    r = check_text(wrap(src))
    assert r.ok, [d.render() for d in r.diags]
    return str(next(s for s in r.checker.symbols if s.qualified == name).type)


def run_codes(src: str) -> list[str]:
    r = check_text(wrap(src))
    evaluate(r)
    return r.diags.codes()


class Types(unittest.TestCase):
    def test_literals(self):
        self.assertEqual(typ("const a = 3;", "a"), "Int")
        self.assertEqual(typ("const a = 3.0;", "a"), "Scalar")
        self.assertEqual(typ("const a = 1_000;", "a"), "Int")
        self.assertEqual(typ("const a = 1e3;", "a"), "Scalar")
        self.assertEqual(typ("const a = 3 mm;", "a"), "Length")

    def test_arithmetic(self):
        self.assertEqual(typ("const a = 2 + 3 * 4 - 1;", "a"), "Int")
        self.assertEqual(typ("const a = -(2 ^ 3);", "a"), "Int")
        self.assertEqual(typ("const a = 2 ^ -1;", "a"), "Scalar")
        self.assertEqual(typ("const a = 2 + 0.5;", "a"), "Scalar")
        self.assertEqual(typ("const a = 3 * 10 mm;", "a"), "Length")
        # "/" never truncates: 7 / 2 is 3.5
        self.assertEqual(typ("const a = 7 / 2;", "a"), "Scalar")
        self.assertEqual(values(wrap("export const a = 7 / 2;"))["a"].n, 3.5)

    def test_int_widens_to_scalar_but_not_back(self):
        self.assertEqual(codes(wrap("const a: Scalar = 3;")), [])
        self.assertEqual(codes(wrap("fn half(x: Scalar) -> Scalar = x / 2;\nconst h = half(3);")), [])
        r = check_text(wrap("const n: Int = 2.5;"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("round(x)", r.diags.items[0].message)
        self.assertEqual(codes(wrap("fn f() -> Int {\n var n = 0;\n n = n + 0.5;\n return n;\n}")), ["TYPE_MISMATCH"])

    def test_common_types(self):
        self.assertEqual(typ("const a = [1, 2, 3];", "a"), "Array<Int>")
        self.assertEqual(typ("const a = [1, 2.5];", "a"), "Array<Scalar>")
        self.assertEqual(typ("const a = if true { 1 } else { 2 };", "a"), "Int")
        self.assertEqual(typ("const a = if true { 1 } else { 2.5 };", "a"), "Scalar")

    def test_toleranced_number_is_not_an_int(self):
        self.assertEqual(typ("const a = 10 ± 1;", "a"), "Toleranced<Scalar>")
        self.assertEqual(typ("const a = 10 ± 0.5;", "a"), "Toleranced<Scalar>")


class Values(unittest.TestCase):
    def test_exact_beyond_double_precision(self):
        v = values(wrap("export const a = 2 ^ 62 + 1;"))["a"]
        self.assertEqual(v.n, 2**62 + 1)
        self.assertIsInstance(v.n, int)
        self.assertEqual(fmt_value(v), str(2**62 + 1))

    def test_overflow_is_an_error(self):
        self.assertIn("INT_OVERFLOW", run_codes("const a = 9223372036854775807 + 1;"))
        self.assertIn("INT_OVERFLOW", run_codes("const a = 3037000500 * 3037000500;"))
        self.assertIn("INT_OVERFLOW", run_codes("const a = 2 ^ 63;"))
        self.assertEqual(run_codes("const a = 9223372036854775807;"), [])
        self.assertEqual(codes(wrap("const a = 9223372036854775808;")), ["INT_OVERFLOW"])

    def test_round_floor_ceil(self):
        v = values(wrap("export const a = round(2.5);\nexport const b = round(-2.5);\nexport const c = floor(-1.5);\n"
                        "export const d = ceil(1.2);\nexport const e = round(37.4 mm / 1 mm);"))
        self.assertEqual([v[k].n for k in "abcde"], [3, -3, -2, 2, 37])
        self.assertTrue(all(isinstance(v[k].n, int) for k in "abcde"))

    def test_round_needs_a_plain_untoleranced_number(self):
        r = check_text(wrap("const a = round(1.5 m);"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("1 mm", r.diags.items[0].help)
        self.assertEqual(codes(wrap("const a = round(1.5 ± 0.1);")), ["TOLERANCE_DROPPED"])

    def test_index_must_be_int(self):
        self.assertEqual(values(wrap("const xs = [1 m, 2 m, 3 m];\nexport const b = xs[1 + 1];"))["b"].n, 3)
        r = check_text(wrap("const xs = [1 m, 2 m];\nconst b = xs[1.0];"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("Int", r.diags.items[0].message)

    def test_loop_variable_is_int(self):
        src = "fn f(n: Int) -> Int {\n var acc = 0;\n for i in 0..n { acc = acc + i * i; }\n return acc;\n}\n" \
              "export const s = f(4);"
        v = values(wrap(src))["s"]
        self.assertEqual(v.n, 14)
        self.assertIsInstance(v.n, int)

    def test_counts_must_be_whole_numbers(self):
        r = check_text(wrap("@fabricate(process: cnc) module m {\nimport std.cnc as cnc;\n"
                            "const t = cnc.end_mill(number: 1.5, diameter: 6 mm, flutes: 2);\n}"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("number: 2", r.diags.items[0].help)


if __name__ == "__main__":
    unittest.main()
