"""tan, asin, acos, atan, atan2, exp and ln (roadmap item 168a): values, units, tolerances through the
derivative, domain errors, and the same numbers from the generated C++."""

import math
import shutil
import unittest

from helpers import codes, values, wrap

from daponte import tolerance as tol


def v(src):
    return values(wrap(src))


class Values(unittest.TestCase):
    def test_against_python(self):
        r = v("export const a = atan2(30 mm, 40 mm);\nexport const b = asin(0.5);\nexport const c = acos(-0.25);\n"
              "export const d = atan(2.0);\nexport const e = tan(35 deg);\nexport const f = exp(1.5);\n"
              "export const g = ln(0.2);\nexport const h = atan2(-1 m, -1 m);")
        want = {"a": math.atan2(30, 40), "b": math.asin(0.5), "c": math.acos(-0.25), "d": math.atan(2.0),
                "e": math.tan(math.radians(35)), "f": math.exp(1.5), "g": math.log(0.2),
                "h": math.atan2(-1, -1)}
        for k, w in want.items():
            self.assertAlmostEqual(r[k].n, w, places=14, msg=k)
        self.assertEqual(r["a"].kind, "angle")
        self.assertIsNone(r["f"].kind)

    def test_tolerances_follow_the_derivative(self):
        r = v("export const a = atan2(3 mm ± 0.1 mm, 4 mm ± 0.2 mm);\nexport const b = ln(2.0 ± 0.01);\n"
              "export const c = asin(0.6 ± 0.02);")
        h = 1e-7
        # atan2: d/dy = x / r^2, d/dx = -y / r^2, so the bands add as |0.16 0.1| + |0.12 0.2| (per mm)
        rep = tol.analyze(r["a"].n, r["a"].c)
        self.assertAlmostEqual(rep.wc_upper, 0.16 * 0.1 + 0.12 * 0.2, places=12)
        for key, f, x, band in (("b", math.log, 2.0, 0.01), ("c", math.asin, 0.6, 0.02)):
            slope = (f(x + h) - f(x - h)) / (2 * h)
            self.assertAlmostEqual(tol.analyze(r[key].n, r[key].c).wc_upper, abs(slope) * band, places=6)

    def test_interval_method(self):
        r = v("export const a = exp(1.0 ± 0.5);\nexport const b = acos(0.0 ± 0.5);")
        self.assertAlmostEqual(r["a"].iv[0], math.exp(0.5), places=12)
        self.assertAlmostEqual(r["a"].iv[1], math.exp(1.5), places=12)
        self.assertAlmostEqual(r["b"].iv[0], math.acos(0.5), places=12)  # decreasing: the ends swap
        self.assertAlmostEqual(r["b"].iv[1], math.acos(-0.5), places=12)


class Errors(unittest.TestCase):
    def test_domain(self):
        for src in ("export const a = asin(1.5);", "export const a = ln(0.0);", "export const a = tan(90 deg);",
                    "export const a = acos(-2.0);"):
            r = __import__("helpers").check_text(wrap(src))
            from helpers import evaluate
            evaluate(r)
            self.assertIn("NUMERIC_DOMAIN", r.diags.codes(), src)

    def test_types(self):
        self.assertEqual(codes(wrap("const a = atan2(1 mm, 1 s);")), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap("const a = atan2(1 mm);")), ["ARGUMENT_COUNT"])
        self.assertEqual(codes(wrap("const a = ln(2 bar);")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const a = asin(30 deg);")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const a = tan(0.5);")), ["TYPE_KIND_MISMATCH"])
        self.assertEqual(codes(wrap("const a: Angle = atan(1.0);")), [])


class LibraryStatements(unittest.TestCase):
    """require and verdict, which the standard library written in Da Ponte uses (and anyone may)."""

    def run_codes(self, src):
        from helpers import check_text, evaluate

        r = check_text(wrap(src))
        if r.ok:
            evaluate(r)
        return r

    def test_require(self):
        body = ('fn reach(arm: Length) -> Length {\n    require(arm > 0 mm, "an arm is longer than nothing");\n'
                '    return 2 * arm;\n}\n')
        self.assertEqual(v(body + "export const a = reach(3 mm);")["a"].n, 0.006)
        r = self.run_codes(body + "export const b = reach(-3 mm);")
        d = next(d for d in r.diags.items if d.code == "REQUIREMENT_FAILED")
        self.assertIn("an arm is longer than nothing", d.message)
        self.assertEqual(codes(wrap('fn f(x: Length) -> Length {\n    require(x > 0 mm, "x", code: "NOT_A_CODE");\n'
                                    '    return x;\n}')), ["UNKNOWN_DIAGNOSTIC_CODE"])
        self.assertEqual(codes(wrap('fn f(x: Length) -> Length {\n    require(x, "x");\n    return x;\n}')),
                         ["TYPE_MISMATCH"])
        # `require` is a word only in place: still usable as a name
        self.assertEqual(v("export const require = 3 mm;")["require"].n, 0.003)

    def test_verdict(self):
        r = v('export fn fits(a: Length) -> TestResult = verdict(a < 10 mm, "under 10 mm");\n'
              'export const yes = fits(3 mm);\nexport const no = fits(30 mm);')
        self.assertEqual((r["yes"].status, r["no"].status), ("pass", "fail"))
        self.assertEqual(r["no"].message, "under 10 mm")

    def test_an_undecided_verdict_is_unknown(self):
        # an Option<Bool>: none is a check that cannot be decided (no motor model, say), some(ok) passes or fails
        r = v('fn rated(torque: Option<Torque>) -> Option<Bool> = match torque { some(t) => some(t <= 1 [N*m]), '
              'none => none };\n'
              'export const a = verdict(rated(some(0.5 [N*m])), "within 1 N*m");\n'
              'export const b = verdict(rated(some(2 [N*m])), "within 1 N*m");\n'
              'export const c = verdict(rated(none), "no motor model: unknown");')
        self.assertEqual((r["a"].status, r["b"].status, r["c"].status), ("pass", "fail", "unknown"))
        self.assertEqual(codes(wrap('const a = verdict(some(3 mm), "x");')), ["TYPE_MISMATCH"])

    def test_a_motor_tells_its_ratings(self):
        r = values(wrap('@mechanics module m {\n    import std.mechanics as mech;\n'
                        '    const full = mech.motor(continuous: 0.4 [N*m], peak: 1.2 [N*m], max_speed: 3000 rpm);\n'
                        '    const bare = mech.motor(continuous: 0.4 [N*m]);\n'
                        '    export const c = full.continuous;\n'
                        '    export const p = match full.peak { some(t) => t, none => 0 [N*m] };\n'
                        '    export const s = match bare.max_speed { some(w) => w, none => -1 rpm };\n}'))
        self.assertAlmostEqual(r["m.c"].n, 0.4)
        self.assertAlmostEqual(r["m.p"].n, 1.2)
        self.assertAlmostEqual(r["m.s"].n, -2 * math.pi / 60)  # a motor without max_speed: none

    def test_a_computed_exponent_on_a_plain_number(self):
        # Bekker's sinkage (p / k)^(1 / n): a plain number to a computed power is a plain number
        r = v("fn root(x: Scalar, n: Scalar) -> Scalar = x ^ (1 / n);\nexport const a = root(8.0, 3.0);")
        self.assertAlmostEqual(r["a"].n, 2.0, places=12)
        self.assertEqual(codes(wrap("fn f(x: Length, n: Scalar) -> Length = x ^ n;")), ["EXPONENT_NOT_CONSTANT"])
        self.assertEqual(codes(wrap("fn f(x: Scalar, n: Length) -> Scalar = x ^ n;")), ["EXPONENT_NOT_CONSTANT"])
        r = self.run_codes("fn f(n: Scalar) -> Scalar = 2.0 ^ n;\nexport const a = f(2.0 ± 0.1);")
        self.assertIn("TOLERANCE_PROPAGATION_UNSUPPORTED", r.diags.codes())


class TextAndTypes(unittest.TestCase):
    def test_significant_figures(self):
        r = v('export const a = text(177.7329 N, unit: "N", significant: 4);\n'
              'export const b = text(0.0123456 m, unit: "mm", significant: 3);\n'
              'export const c = text(25.613 N, significant: 4);')
        self.assertEqual((r["a"], r["b"], r["c"]), ("177.7 N", "12.3 mm", "25.61 N"))
        self.assertEqual(codes(wrap('const a = text(3 N, digits: 1, significant: 2);')), ["ARGUMENT_COUNT"])
        self.assertEqual(codes(wrap('const a = text(3 N, significant: 0);')), ["TYPE_MISMATCH"])

    def test_flow_and_momentum_types(self):
        r = v("export const q: VolumeFlow = 20 [L/min];\nexport const p: Momentum = 15 [N*s];\n"
              "export const h: AngularMomentum = 2 [kg*m^2/s];\nexport const j: MomentOfInertia = 1.6 [kg*m^2];\n"
              "export const mf: MassFlow = 3 [kg/s];")
        self.assertAlmostEqual(r["q"].n, 20e-3 / 60, places=15)
        self.assertEqual(codes(wrap("const q: VolumeFlow = 20 mL;")), ["TYPE_UNIT_MISMATCH"])


class Device(unittest.TestCase):
    @unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "needs g++ or clang++")
    def test_cpp_matches(self):
        from test_cpp import compile_check

        rc, text = compile_check("module p {\n"
                                 "export fn heading(dy: Length, dx: Length) -> Angle = atan2(dy, dx);\n"
                                 "export fn decay(t: Scalar) -> Scalar = exp(-t) * ln(2.0 + t);\n"
                                 "export fn slope(a: Angle) -> Scalar = tan(a) + atan(0.3) / 1 rad;\n"
                                 "export fn tilt(x: Scalar) -> Angle = asin(x) + acos(x);\n"
                                 "export const h = heading(1 m, -2 m);\nexport const d = decay(0.7);\n"
                                 "export const s = slope(20 deg);\nexport const t = tilt(0.3);\n}")
        self.assertEqual(rc, 0, text)
        self.assertIn("4/4 values match", text)


if __name__ == "__main__":
    unittest.main()
