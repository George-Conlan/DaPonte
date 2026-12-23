"""Absolute temperatures vs temperature differences, with offset conversions (spec 6.2)."""

import unittest

from helpers import check_text, codes, values, wrap

from daponte import units
from daponte import tolerance as tol
from daponte.evaluator import fmt_value


def v(src: str) -> dict:
    return values(wrap(src))


class Conversions(unittest.TestCase):
    def test_offsets_not_scaling(self):
        r = v("export const c = 20 degC;\nexport const f = 68 degF;\nexport const k = 293.15 K;\n"
              "export const zero = 0 degC;")
        self.assertAlmostEqual(r["c"].n, 293.15)
        self.assertAlmostEqual(r["f"].n, 293.15)
        self.assertAlmostEqual(r["k"].n, 293.15)
        self.assertAlmostEqual(r["zero"].n, 273.15)  # not 0: degC is an offset unit
        self.assertEqual(fmt_value(r["c"]), "20 degC")

    def test_text_in_other_units(self):
        r = v('export const a = text(20 degC, unit: "degF", digits: 1);\nexport const b = text(20 degC, unit: "K");\n'
              'export const c = text(37 degC, unit: "degF", digits: 1);')
        self.assertEqual([r["a"], r["b"], r["c"]], ["68.0 degF", "293.15 K", "98.6 degF"])

    def test_differences_have_no_offset(self):
        r = v("export const a = 5 delta_degC;\nexport const b = 9 delta_degF;")
        self.assertAlmostEqual(r["a"].n, 5)
        self.assertAlmostEqual(r["b"].n, 5)


class Rules(unittest.TestCase):
    def test_results_and_kinds(self):
        r = v("const room = 20 degC;\nexport const limit = room + 15 delta_K;\n"
              "export const span = 80 degC - room;\nexport const back = 80 degC - span;\n"
              "export const mid = room + (80 degC - room) / 2;\nexport const f_span = 212 degF - 32 degF;\n"
              "export const hotter = 80 degC > room;")
        self.assertEqual(fmt_value(r["limit"]), "35 degC")
        self.assertEqual(fmt_value(r["span"]), "60 K")
        self.assertEqual(fmt_value(r["back"]), "20 degC")
        self.assertEqual(fmt_value(r["mid"]), "50 degC")
        self.assertEqual(fmt_value(r["f_span"]), "180 delta_degF")
        self.assertEqual(r["span"].kind, units.TEMP_DIFF)
        self.assertIs(r["hotter"], True)

    def test_negative_literals(self):
        # -20 degC is a temperature written down (253.15 K), not 20 degC negated; negating a value stays an error
        r = v("export const a = -20 degC;\nexport const b = -40 degF;")
        self.assertAlmostEqual(r["a"].n, 253.15, places=9)
        self.assertAlmostEqual(r["b"].n, 233.15, places=9)  # -40 is the same on both scales

    def test_meaningless_operations(self):
        r = check_text(wrap("const a = 20 degC + 30 degC;"))
        self.assertEqual(r.diags.codes(), ["TYPE_KIND_MISMATCH"])
        self.assertIn("a + (b - a) / 2", r.diags.items[0].help)
        self.assertEqual(codes(wrap("const a = 5 delta_K - 20 degC;")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const a = 20 degC > 5 delta_K;")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const t0 = 20 degC;\nconst a = -t0;")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const a: Temperature = 5 delta_K;")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const a: TemperatureDifference = 20 degC;")), ["TYPE_KIND_MISMATCH"])

    def test_tolerance_band_is_a_difference(self):
        r = check_text(wrap("const a = 20 degC ± 0.5 degC;"))
        self.assertEqual(r.diags.codes(), ["TYPE_KIND_MISMATCH"])
        self.assertIn("delta_degC", r.diags.items[0].help)
        t = v("export const a = 20 degC ± 0.5 delta_degC;")["a"]
        self.assertAlmostEqual(tol.analyze(t.n, t.c).wc_upper, 0.5)  # not 273.65


class Cpp(unittest.TestCase):
    def test_device_code_uses_kelvin(self):
        import shutil
        if not (shutil.which("g++") or shutil.which("clang++")):
            self.skipTest("needs g++ or clang++")
        from test_cpp import compile_check
        rc, text = compile_check("module p {\nexport const t = 20 degC;\nexport const d = 80 degC - t;\n"
                                 "export fn over(x: Temperature, limit: Temperature) -> Bool = x > limit;\n"
                                 "export const hot = over(t + 50 delta_K, 60 degC);\n}")
        self.assertEqual(rc, 0, text)
        self.assertIn("3/3 values match", text)


if __name__ == "__main__":
    unittest.main()
