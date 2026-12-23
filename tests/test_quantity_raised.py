"""Item 196g: a quantity literal raised to a power (`0.004 m^2`) raises its number too, so it is (0.004 m)^2 =
0.000016 m^2, not 0.004 square metres. Reported (QUANTITY_RAISED) by both compilers alike; parentheses say the power
of the quantity is meant, and `0.004 [m^2]` is the area. Found while testing std.thermal, where an area written so
came out 250 times too small and the solve ran away."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from daponte import native
from daponte.cli import main as cli_main
from daponte.driver import check_text

CODE = "QUANTITY_RAISED"


def codes(body: str) -> list[str]:
    return check_text("module t {\n" + body + "\n}\n", "t.dp").diags.codes()


REPORTED = ("const a = 0.004 m^2;", "const v = 2e-3m^3;", "const a = 5 mm^2 + 1 [mm^2];", "const f = 2 s^-1;",
            "const a = 3 m ^ 2;")
NOT_REPORTED = ("const a = 0.004 [m^2];", "const a = (0.004 m)^2;", "const r = 2 m;\n    const a = r^2;",
                "const a = 2^3;", "const k = 4 [W/m^2/K];", "const a = (3 m) ^ 2;")


class QuantityRaised(unittest.TestCase):
    def test_reported(self):
        for body in REPORTED:
            with self.subTest(body=body):
                self.assertEqual(codes(body).count(CODE), 1)

    def test_not_reported(self):
        for body in NOT_REPORTED:
            with self.subTest(body=body):
                self.assertNotIn(CODE, codes(body))

    def test_message_names_both_readings(self):
        r = check_text("module t {\n    const a = 0.004 m^2;\n}\n", "t.dp")
        self.assertTrue(r.ok)   # a warning
        d = [d for d in r.diags if d.code == CODE][0]
        self.assertIn("it is (0.004 m)^2, not 0.004 m^2", d.message)
        self.assertIn("`0.004 [m^2]`", d.help)


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class BothCompilers(unittest.TestCase):
    def test_the_same_report(self):
        native.compiler()
        with tempfile.TemporaryDirectory() as d:
            for k, body in enumerate(REPORTED + NOT_REPORTED):
                f = Path(d) / f"a{k}.dp"
                f.write_text("module t {\n    " + body + "\n}\n", encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    try:
                        rc = cli_main(["check", "--python", str(f)])
                    except SystemExit as e:
                        rc = e.code
                got = native.check(f, str(f))
                with self.subTest(body=body):
                    self.assertEqual((got.code, got.out, got.errors), (rc, out.getvalue(), err.getvalue()))


if __name__ == "__main__":
    unittest.main()
