"""The bugs the whole-language audit of 2026-11-30 found (roadmap item 179), each with the input that showed it.

Each case is run by both compilers, the one written in Da Ponte and Python's (--python): where one crashed with a
traceback, both now give the same diagnostic, with the same exit code."""

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte import native
from daponte.cli import main as cli_main


def module(expr: str) -> str:
    return "module t {\n    export const x = " + expr + ";\n}\n"


# 179a: a Python exception where a diagnostic belongs (the core language)
CRASHES = {
    "subnormal_divisor": (module("1 / 1e-320"), "NUMERIC_NONFINITE"),
    "exp_overflow": (module("exp(1000)"), "NUMERIC_NONFINITE"),
    "huge_power": (module("2 ^ 1000000"), "a number of 301030 digits"),
    "recursion_150": ("module t {\n    fn down(n: Int) -> Int = if n == 0 { 0 } else { 1 + down(n - 1) };\n"
                      "    export const x = down(150);\n}\n", "x = 150"),
    "recursion_250": ("module t {\n    fn down(n: Int) -> Int = if n == 0 { 0 } else { 1 + down(n - 1) };\n"
                      "    export const x = down(250);\n}\n", "EVAL_BUDGET_EXCEEDED"),
    "member_reads_itself": ("module t {\n    record R {\n        a: Int;\n        fn loop(self) -> Int = self.loop + 1;\n"
                            "    }\n    export const x = R(a: 1).loop;\n}\n", "EVAL_BUDGET_EXCEEDED"),
    "unit_exponent": (module("0.03 [g/cm^1e308]"), "a unit exponent must be between -12 and 12"),
    "parentheses_400": (module("(" * 400 + "1" + ")" * 400), "x = 1"),
    "parentheses_2000": (module("(" * 2000 + "1" + ")" * 2000), "brackets nest more than 1000 deep here"),
    "signs_2000": (module("-" * 2000 + "1"), "more than 1000 signs in a row here"),
    "sum_5000": (module(" + ".join(['"a"'] * 5000)), "x = '" + "a" * 20),
    "ifs_300": (module("".join("if true { " for _ in range(300)) + "1" + " } else { 0 }" * 300), "x = 1"),
    "modules_485": ("".join("module m%d {\n" % i for i in range(485)) + "export const x = 1;\n" + "}\n" * 485,
                    "no exported constants"),
}


# 179d-1/2, 179g-1/5, 179h-12: what the lexers accepted silently
LEXED = {
    "too_large": (module("1e400"), "the number 1e400 is too large"),
    "too_small": (module("1e-400"), "the number 1e-400 is too small"),
    "zero_is_zero": (module("0e-400"), "x = 0"),
    "unknown_escape": (module('"\\q"'), "unknown escape \\q in a text"),
    "carriage_return": (module('len("a\\rb")'), "x = 3"),
    "named_character": (module('code("\\u{e9}")'), "x = 233"),
    "nul": (module('len(split("a\\u{0}b", "\\u{0}"))'), "x = 2"),
    "surrogate": (module('"\\u{D800}"'), "a \\u{...} escape names a character"),
}


# 179c: wrong results
WRONG = {
    "round_below_half": (module("round(0.49999999999999994)"), "x = 0"),
    "round_half_away": (module("round(-2.5)"), "x = -3"),
    "difference_in_degC": (module('text(5 delta_K, unit: "degC")'), "x = '5 K'"),
    "difference_in_degF": (module('text(5 delta_K, unit: "degF")'), "x = '9 delta_degF'"),
    "absolute_in_degF": (module('text(20 degC, unit: "degF")'), "x = '68 degF'"),
    "exact_equality": (module("100 mm + 200 mm == 300 mm"), "warning[QUANTITY_EQUALITY_EXACT]"),
    "equal_to_zero": (module("0 mm == 300 mm - 300 mm"), "x = true"),
    "abs_of_least_int": (module("abs(-9223372036854775807 - 1)"), "the exact result would be 9223372036854775808"),
    "below_absolute_zero": (module("-1 K"), "a temperature below absolute zero (0 K)"),
    "below_absolute_zero_degC": (module("-300 degC"), "a temperature below absolute zero (0 K)"),
    "cold_but_possible": (module("-200 degC"), "x = -200 degC"),
    "hex_number": (module("0x10"), "Da Ponte has no 0x numbers"),
    "exponent_without_digits": (module("1e"), "an exponent needs digits after the e"),
    "signed_exponent_without_digits": (module("1e+ 2"), "an exponent needs digits after the e"),
    "trailing_point": (module("1."), "a number cannot end with a point"),
    "byte_order_mark": ("\ufeffmodule t { export const x = 1 mm + 1 s; }\n", "byte_order_mark.dp:1:29"),
    "norm_of_huge": ("module t {\n    frame f;\n    export const x = norm(vector(1e200 mm, 1e200 mm, 0 mm, frame: f));\n}\n",
                     "x = 1.41421e200 mm"),
    "norm_of_tiny": ("module t {\n    frame f;\n    export const x = norm(vector(1e-200 mm, 1e-200 mm, 0 mm, frame: f));\n}\n",
                     "x = 1.41421e-200 mm"),
    "distance_of_huge": ("module t {\n    frame f;\n    export const x = distance(point(1e200 mm, 0 mm, 0 mm, frame: f), "
                         "point(0 mm, 1e200 mm, 0 mm, frame: f));\n}\n", "x = 1.41421e200 mm"),
    "max_of_toleranced": ("module t {\n    const p = 2 mm \u00b1 0.5 mm;\n    export const x = max(p, 2.2 mm);\n}\n",
                          "error[TOLERANCE_DROPPED]: max() of a toleranced value has no single answer"),
    "min_of_toleranced_list": ("module t {\n    const p = 2 mm \u00b1 0.5 mm;\n    export const x = min([p, 3 mm]);\n}\n",
                               "error[TOLERANCE_DROPPED]: min() of a toleranced value has no single answer"),
    "max_of_upper": ("module t {\n    const p = 2 mm \u00b1 0.5 mm;\n    export const x = max(upper(p), 2.2 mm);\n}\n",
                     "x = 2.5 mm"),
    "captured_is_not_a_parameter": ("module t {\n    fn outer(k: Int) -> Int {\n        fn add(x: Int) -> Int = x + k;\n"
                                    "        return add(1, k: 5);\n    }\n    export const x = outer(2);\n}\n",
                                    "add has no parameter 'k'"),
    "unit_per_per": (module("1 [m/s/s]"), "x = 1 m/s^2"),
    "unit_two_below": (module("167 [W/m/K]"), "x = 167 W/m/K"),
    "ohm_named": (module("1 V / 1 A"), "x = 1 ohm"),
    "stiffness_named": (module("1 kN / 1 mm"), "x = 1e6 N/m"),
    "unit_power_zero": (module("1 [m^0]"), "a unit exponent of 0 cancels the unit"),
    "rounding_is_not_a_band": ("module t {\n    const p = 2 mm \u00b1 0.5 mm;\n    export const x = p / p;\n}\n", "x = 1\n"),
    "toleranced_point": ("module t {\n    frame f;\n    const p = 2 mm \u00b1 0.5 mm;\n    export const x = distance(point(p, 0 mm, 0 mm, "
                         "frame: f), point(0 mm, 0 mm, 0 mm, frame: f));\n}\n", "x = 2 mm \u00b1 0.5 mm"),
}


def run(argv: list) -> tuple:
    o, e = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        code = cli_main(argv)
    return code, o.getvalue(), e.getvalue()


class Crashes(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def both(self, argv: list) -> tuple:
        """What Python says, and what the compiler written in Da Ponte says (None when it is not here)."""
        py = run(argv + ["--python"])
        try:
            native.compiler()
        except (native.NativeUnavailable, native.NotCompiled):
            return py, None
        return py, run(argv)

    def test_each_crash_is_a_diagnostic_in_both_compilers(self):
        for name, (source, said) in (CRASHES | LEXED | WRONG).items():
            with self.subTest(name):
                f = self.dir / (name + ".dp")
                f.write_text(source, encoding="utf-8")
                py, ours = self.both(["eval", str(f)])
                self.assertIn(said, py[1] + py[2])
                self.assertNotIn("Traceback", py[2])
                if ours is not None:
                    self.assertEqual(ours, py)

    def test_an_unknown_code_is_named_as_one(self):
        """179h-5: `daponte explain NOPE` said the package declares no entry."""
        py, ours = self.both(["explain", "NOPE"])
        self.assertEqual(py[0], 1)
        self.assertIn("NOPE is not a Da Ponte diagnostic code", py[2])
        if ours is not None:
            self.assertEqual(ours, py)

    def test_a_source_that_cannot_be_read_is_named(self):
        (self.dir / "folder").mkdir()
        (self.dir / "utf16.dp").write_bytes("module t {}".encode("utf-16"))
        cases = [(["eval", str(self.dir / "missing.dp")], "missing.dp: no such file or folder"),
                 (["check", str(self.dir / "folder")], "folder has no daponte.toml to name an entry; give a .dp file"),
                 (["impact", str(self.dir / "folder"), "x"], "folder is a folder; give a .dp file"),
                 (["eval", str(self.dir / "utf16.dp")], "utf16.dp is not UTF-8 text (byte 0)")]
        for argv, said in cases:
            with self.subTest(argv[0]):
                py, ours = self.both(argv)
                self.assertEqual(py[0], 1)
                self.assertIn(said, py[2])
                if ours is not None:
                    self.assertEqual(ours, py)


if __name__ == "__main__":
    unittest.main()
