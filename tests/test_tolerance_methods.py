"""Tolerance analysis methods beyond the linearized ones: interval and monte_carlo (spec 6.8)."""

import contextlib
import io
import math
import unittest
from pathlib import Path

from helpers import check_text, values, wrap

from daponte import montecarlo
from daponte import tolerance as tol
from daponte.evaluator import hidden_spread, tolerance_lines

ROOT = Path(__file__).resolve().parents[1]
MM = 1e-3


def one(src: str, name: str):
    return values(wrap(src))[name]


def sample(src: str, name: str, n: int, seed: int = 1, distribution: str = "uniform"):
    r = check_text(wrap(src))
    sym = next(s for s in r.checker.symbols if s.qualified == name)
    return montecarlo.run(r.checker, sym, n, seed, distribution)


class Interval(unittest.TestCase):
    def test_sum_is_exact(self):
        v = one("export const total = (100 mm ± 0.1 mm) + (50 mm ± 0.2 mm);", "total")
        self.assertAlmostEqual(v.iv[0], 149.7 * MM)
        self.assertAlmostEqual(v.iv[1], 150.3 * MM)

    def test_product_sees_the_curvature(self):
        v = one("const a = 10 mm ± 1 mm;\nconst b = 10 mm ± 1 mm;\nexport const area = a * b;", "area")
        self.assertAlmostEqual(v.iv[0], 81 * MM * MM)
        self.assertAlmostEqual(v.iv[1], 121 * MM * MM)
        r = tol.analyze(v.n, v.c)
        self.assertAlmostEqual(r.wc_upper, 20 * MM * MM)  # linear: ±20, interval: +21/-19

    def test_stationary_point_is_not_hidden(self):
        # cos has zero slope at 0: the linear methods see no tolerance, the interval does.
        v = one("export const c = cos(0 deg ± 10 deg);", "c")
        self.assertEqual(v.c, {})
        self.assertTrue(hidden_spread(v))
        self.assertAlmostEqual(v.iv[0], math.cos(math.radians(10)))
        self.assertAlmostEqual(v.iv[1], 1.0)
        lines = tolerance_lines(v, {})
        self.assertTrue(any(line.startswith("interval") and "second-order" in line for line in lines))

    def test_sin_through_its_peak(self):
        v = one("export const s = sin(80 deg ± 20 deg);", "s")
        self.assertAlmostEqual(v.iv[1], 1.0)
        self.assertAlmostEqual(v.iv[0], math.sin(math.radians(60)))

    def test_divisor_band_reaching_zero_has_no_enclosure(self):
        v = one("export const q = 5 mm / (1 ± 2);", "q")
        self.assertIsNone(v.iv)
        self.assertTrue(any("not available" in line for line in tolerance_lines(v, {})))

    def test_interval_rules(self):
        self.assertEqual(tol.iv_abs((-3.0, 2.0)), (0.0, 3.0))
        self.assertEqual(tol.iv_pow((-2.0, 3.0), 2), (0.0, 9.0))
        self.assertEqual(tol.iv_pow((-2.0, 3.0), 3), (-8.0, 27.0))
        self.assertIsNone(tol.iv_sqrt((-1.0, 4.0)))
        self.assertEqual(tol.iv_sin((0.0, 7.0)), (-1.0, 1.0))


class MonteCarlo(unittest.TestCase):
    ARM = ("const l1 = 160 mm ± 0.1 mm;\nconst l2 = 180 mm ± 0.15 mm;\nconst q = 30 deg ± 0.3 deg;\n"
           "export const x = l1 * cos(q) + l2 * cos(q + 45 deg);")

    def test_seeded_and_reproducible(self):
        a, _ = sample(self.ARM, "x", 50, seed=7)
        b, _ = sample(self.ARM, "x", 50, seed=7)
        c, _ = sample(self.ARM, "x", 50, seed=8)
        self.assertEqual([v.n for v in a], [v.n for v in b])
        self.assertNotEqual([v.n for v in a], [v.n for v in c])

    def test_samples_lie_inside_the_interval_and_linear_bound(self):
        x = one(self.ARM, "x")
        vals, errors = sample(self.ARM, "x", 400, seed=3)
        self.assertEqual(errors, [])
        r = tol.analyze(x.n, x.c)
        for v in vals:
            self.assertEqual(v.c, {})  # sampled values are plain numbers
            self.assertLessEqual(x.iv[0] - 1e-12, v.n)
            self.assertLessEqual(v.n, x.iv[1] + 1e-12)
        spread = max(v.n for v in vals) - min(v.n for v in vals)
        self.assertLess(spread, r.wc_upper - r.wc_lower + 1e-6)
        self.assertGreater(spread, 0.5 * (r.wc_upper - r.wc_lower))

    def test_normal_distribution_stays_in_the_band(self):
        vals, _ = sample("export const a = 10 mm + 0.3 mm - 0.1 mm tol;", "a", 300, distribution="normal")
        for v in vals:
            self.assertTrue(9.9 * MM - 1e-12 <= v.n <= 10.3 * MM + 1e-12)
        mean = sum(v.n for v in vals) / len(vals)
        self.assertAlmostEqual(mean, 10.1 * MM, delta=0.02 * MM)  # centred in the band

    def test_failed_samples_are_counted_not_hidden(self):
        # x ranges over [-1, 3]; sqrt fails for the quarter of samples below zero.
        vals, errors = sample("const x = 1 ± 2;\nexport const y = sqrt(x) * 1 mm;", "y", 200, seed=2)
        failed = sum(v is None for v in vals)
        self.assertGreater(failed, 20)
        self.assertLess(failed, 90)
        self.assertTrue(errors[0].startswith("NUMERIC_NONFINITE"))
        st = montecarlo.stats([v.n if v else None for v in vals], 2, "uniform", errors)
        self.assertIn("samples failed", "\n".join(tolerance_lines(one("const x = 1 ± 2;\nexport const y = sqrt(x) * 1 mm;", "y"), {}, st)))

    def test_cli_reports_every_method(self):
        from daponte.cli import main
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["eval", str(ROOT / "examples/arm_reach.dp"), "--monte-carlo", "40", "--seed", "5"]), 0)
        text = out.getvalue()
        for method in ("worst_case_linear", "rss", "interval", "monte_carlo"):
            self.assertIn(method, text)
        self.assertIn("40 samples, seed 5, uniform", text)


if __name__ == "__main__":
    unittest.main()
