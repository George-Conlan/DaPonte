"""The remainder operator `%` (spec 5.5): floored, so the result takes the divisor's sign (angles wrap into
[0, 360 deg)); Int % Int is an exact Int; quantities need one unit and keep it; division by zero, temperatures and
tolerances are refused; the C++ and Java backends agree with the interpreter."""

import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import codes, values, wrap


class Remainder(unittest.TestCase):
    def test_ints(self):
        v = values(wrap("export const a = 7 % 2;\nexport const b = -7 % 2;\nexport const c = 7 % -2;\n"
                        "export const d = 12 % 4;"))
        self.assertEqual([v[k].n for k in "abcd"], [1, 1, -1, 0])
        self.assertTrue(all(isinstance(v[k].n, int) for k in "abcd"))

    def test_count_odds(self):
        v = values(wrap("""fn count_odds(xs: Array<Int>) -> Int {
    var n = 0;
    for x in xs { if x % 2 != 0 { n = n + 1; } }
    return n;
}
export const odd = count_odds([3, 8, -5, 0, 11, 14]);"""))
        self.assertEqual(v["odd"].n, 3)

    def test_angles_wrap_into_one_turn(self):
        v = values(wrap("export const w = -10 deg % 360 deg;\nexport const x = 725 deg % 360 deg;\n"
                        "export const t: Angle = 370 deg % 1 rev;"))
        self.assertAlmostEqual(v["w"].n, 350 * 3.141592653589793 / 180)
        self.assertAlmostEqual(v["x"].n, 5 * 3.141592653589793 / 180)
        self.assertAlmostEqual(v["t"].n, 10 * 3.141592653589793 / 180)

    def test_a_gait_phase(self):
        self.assertAlmostEqual(values(wrap("export const p = 2.5 s % 1.6 s;"))["p"].n, 0.9)

    def test_refusals(self):
        self.assertIn("TYPE_UNIT_MISMATCH", codes(wrap("export const x = 10 mm % 2 s;")))
        self.assertIn("TOLERANCE_PROPAGATION_UNSUPPORTED", codes(wrap("export const x = (10 mm ± 0.1 mm) % 3 mm;")))
        self.assertIn("TYPE_KIND_MISMATCH", codes(wrap("export const x = 30 degC % 10 degC;")))
        from helpers import check_text, evaluate

        r = check_text(wrap("export const z = 0;\nexport const x = 5 % z;"))
        evaluate(r)
        self.assertIn("NUMERIC_DIVISION_BY_ZERO", r.diags.codes())

    def test_binds_like_times(self):
        self.assertEqual(values(wrap("export const x = 1 + 7 % 4 * 2;"))["x"].n, 7)  # 1 + ((7 % 4) * 2)


SRC = """module m {
    export fn wrap(a: Angle) -> Angle = a % 360 deg;
    export fn odd(n: Int) -> Bool = n % 2 != 0;
    export const a = wrap(-10 deg);
    export const b = wrap(725 deg);
    export const c = -7 % 2;
    export const d = 7 % -2;
    export const e = odd(-5);
}
"""


class Backends(unittest.TestCase):
    def check(self, target: str, tool: str):
        if shutil.which(tool) is None:
            self.skipTest(f"{tool} is not installed")
        with tempfile.TemporaryDirectory() as d:
            src = Path(d, "m.dp")
            src.write_text(SRC, encoding="utf-8")
            import contextlib
            import io

            from daponte.cli import main

            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                rc = main(["compile", str(src), "--target", target, "--check", "--out", str(Path(d, "out"))])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("5/5 values match Da Ponte", out.getvalue())

    def test_cpp(self):
        self.check("cpp", "g++")

    def test_java(self):
        self.check("java", "javac")


if __name__ == "__main__":
    unittest.main()
