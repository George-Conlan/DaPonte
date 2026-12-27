"""Holes a user found building a Dyson sphere: absolute temperatures scaled by a number, astronomical lengths,
missing logarithms, cube roots and units, results shown in base units, sunlight inside the Sun, and unknown names
that did not say what a module has. Each is checked in Python here and in the evaluator written in Da Ponte."""

import math
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values, wrap

from daponte import native, units
from daponte.evaluator import fmt_quantity

ROOT = Path(__file__).resolve().parents[1]


def v(src):
    return values(wrap(src))


def shown(src):
    return {k.split(".")[-1]: fmt_quantity(x) for k, x in v(src).items()}


class AbsoluteTemperatures(unittest.TestCase):
    def test_scaling_an_absolute_temperature_is_refused(self):
        for src in ("const a = 20 degC * 2;", "const a = 20 degC / 2;", "const a = 2 * 20 degC;",
                    "fn f(t: Temperature) -> Temperature = t * 0.5;"):
            r = check_text(wrap(src))
            self.assertEqual(r.diags.codes(), ["TYPE_KIND_MISMATCH"], src)
            self.assertIn("absolute zero", r.diags.items[0].message)
            self.assertIn("t / 1 K * 2", r.diags.items[0].help)

    def test_what_still_works(self):
        self.assertEqual(codes(wrap("const a = 2.5 * 1 K;\nconst b = (20 degC - 0 degC) * 2;\n"
                                    "const c = 300 K / 1 K * 2;\nconst d = 5.67e-8 [W/m^2/K^4] * (300 K) ^ 4;\n"
                                    "const e = 1 [W/K] * 20 degC;\nconst f = 300 K / (200 K);")), [])


class LongLengths(unittest.TestCase):
    def test_astronomical_units(self):
        r = v("export const a = 1 AU;\nexport const b = 4.2 ly;\nexport const c = 1 pc;\nexport const d = 4 Gm + 2 Tm;")
        self.assertEqual(r["a"].n, 1.495978707e11)
        self.assertEqual(r["b"].n, 4.2 * 9460730472580800.0)
        self.assertAlmostEqual(r["c"].n / 1.495978707e11, 648000 / math.pi, places=6)
        self.assertEqual(r["d"].n, 4e9 + 2e12)

    def test_the_new_prefixes_and_tonnes(self):
        for sym, scale in (("TW", 1e12), ("YW", 1e24), ("Gm", 1e9), ("Tm", 1e12), ("Mm", 1e6), ("pm", 1e-12),
                           ("fs", 1e-15), ("PJ", 1e15), ("t", 1000.0), ("kt", 1e6), ("Mt", 1e9), ("Gt", 1e12),
                           ("TWh", 3.6e15), ("THz", 1e12)):
            self.assertEqual(units.lookup(sym).scale, scale, sym)
        for gone in ("Mg", "Tg", "Grad", "Yrad"):
            self.assertIsNone(units.lookup(gone), gone)
        self.assertEqual(units.lookup("t").dim, units.dim(M=1))


class Logarithms(unittest.TestCase):
    def test_values(self):
        r = v("export const a = log10(1000.0);\nexport const b = log(10.0);\nexport const c = cbrt(27 [cm^3]);\n"
              "export const d = cbrt(-8.0);\nexport const e = log10(2.0 ± 0.01);")
        self.assertEqual(r["a"].n, 3.0)
        self.assertEqual(r["b"].n, math.log(10.0))
        self.assertAlmostEqual(r["c"].n, 0.03, places=15)
        self.assertEqual(r["c"].dim, units.dim(L=1))  # the cube root of a volume is a length
        self.assertEqual(r["d"].n, -2.0)
        from daponte import tolerance as tol

        self.assertAlmostEqual(tol.analyze(r["e"].n, r["e"].c).wc_upper, 0.01 / (2 * math.log(10)), places=12)

    def test_types_and_domain(self):
        self.assertEqual(codes(wrap("const a = log10(2 bar);")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const a = cbrt(2 [m^2]);")), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap("const a: Length = cbrt(8 [m^3]);")), [])
        r = check_text(wrap("export const a = log10(0.0);"))
        evaluate(r)
        self.assertIn("NUMERIC_DOMAIN", r.diags.codes())


class ShownUnits(unittest.TestCase):
    def test_named_units_over_base_ones(self):
        got = shown("const c = 299792458 [m/s];\nexport const flux = 1361 W / 1 [m^2];\n"
                    "export const sheet = 5 kg / 1 [m^2];\nexport const flow = 3 kg / 1 s;\n"
                    "export const rest = 2 kg * c * c;\nexport const turn = 3 N * 2 m;\n"
                    "export const held: Torque = 2 kg * (9.81 [m/s^2] * 0.1 m);\n"
                    "export const odd = 1 kg / 1 s ^ 3 / 1 A;")
        self.assertEqual(got["flux"], "1361 W/m^2")
        self.assertEqual(got["sheet"], "5 kg/m^2")
        self.assertEqual(got["flow"], "3 kg/s")
        self.assertEqual(got["rest"], "1.79751e17 J")
        self.assertEqual(got["turn"], "6 N·m")
        self.assertEqual(got["held"], "1.962 N·m")  # declared a Torque: never shown in J
        self.assertEqual(got["odd"], "1 kg/s^3/A")

    def test_a_limit_reads_in_the_value_unit(self):
        r = check_text(wrap("@test module c {\n    import std.test as t;\n"
                            "    const limit = 1361 [W/m^2] / 299792458 [m/s] / 6 [m/s^2];\n"
                            "    export const light = t.at_most(0.7 [g/m^2], limit);\n}"))
        from daponte import testing

        (o,) = testing.run(r)
        self.assertEqual(o.message, "0.7 g/m^2 is not at most 0.000756635 g/m^2")


class Sunlight(unittest.TestCase):
    def test_inside_the_star_is_refused(self):
        r = check_text(wrap("import std.space as space;\n"
                            "export const a = space.sunlight(1 km, absorptivity: 0.9, emissivity: 0.9);"))
        evaluate(r)
        d = next(d for d in r.diags.items if d.code == "SPACE_INVALID")
        self.assertIn("inside the star (695700 km in radius)", d.message)
        ok = v("import std.space as space;\n"
               "export const a = space.sunlight(1 AU, absorptivity: 0.9, emissivity: 0.9);")
        self.assertAlmostEqual(ok["a"].fields["flux"].n, 1361.17, delta=0.01)

    def test_an_unknown_name_lists_the_module(self):
        r = check_text(wrap("import std.space as space;\nconst a = space.zzz(1 AU);"))
        self.assertEqual(r.diags.codes(), ["MEMBER_UNDEFINED"])
        self.assertIn("available: ", r.diags.items[0].help)
        self.assertIn("sunlight", r.diags.items[0].help)
        r = check_text(wrap("import std.space as space;\nconst a = space.sunlite(1 AU);"))
        self.assertEqual(r.diags.items[0].help, "did you mean 'sunlight'?")


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class InDaPonte(unittest.TestCase):
    """The same, from the compiler written in Da Ponte."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        native.compiler()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def source(self, text, name="t.dp"):
        f = self.dir / name
        f.write_text(text, encoding="utf-8")
        return f

    def test_checks_agree(self):
        f = self.source(wrap("const a = 20 degC * 2;\nconst b = cbrt(2 [m^2]);\nimport std.space as space;\n"
                             "const c = space.zzz(1 AU);"))
        got = native.check(f, str(f))
        self.assertIn("TYPE_KIND_MISMATCH", got.errors)
        self.assertIn("absolute zero", got.errors)
        self.assertIn("TYPE_UNIT_MISMATCH", got.errors)
        self.assertIn("available: Body, Orbit", got.errors)

    def test_a_long_length_builds(self):
        f = self.source("module m {\n    export const r = 1 AU;\n    export const far = 4.2 ly;\n"
                        "    export @cad module parts {\n        import std.cad as cad;\n"
                        "        export const plate = cad.box(size: [10 mm, 10 mm, 2 mm]);\n    }\n}\n", "far.dp")
        got = native.evaluate(f)
        self.assertEqual(got.code, 0, got.errors)
        self.assertIn("r", got.out)
        self.assertIn("1 AU", got.out)
        import contextlib
        import io
        import os
        from unittest import mock

        from daponte.cli import main

        out = io.StringIO()
        with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = main(["build", str(f), "--out", str(self.dir / "out"), "--format", "stl"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertNotIn("INT_OVERFLOW", out.getvalue())
