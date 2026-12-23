"""Item 192c: an angle in radians written as a rounded pi (3.1416, 1.5708, 6.28) is reported (ANGLE_NEAR_PI), by
both compilers alike. Two real joint-limit and tool-frame bugs in ROS robot descriptions were this mistake
(benchmarks/field/f14, f15)."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from daponte import native
from daponte.cli import main as cli_main
from daponte.driver import check_text

CODE = "ANGLE_NEAR_PI"


def codes(body: str) -> list[str]:
    return check_text("module t {\n" + body + "\n}\n", "t.dp").diags.codes()


REPORTED = ("const a = 3.1416 rad;", "const a = -3.1416 rad;", "const a = 1.5708 rad;", "const a = 3.14 rad;",
            "const a = 6.28 rad;", "const a = 4.7124 rad;", "const a = 12.566 rad;",
            "const a: Angle = 2 * 3.1416 rad;", "const w = rot_z(-3.1416 rad);")
NOT_REPORTED = ("const a = 3.141592653589793 rad;", "const a = 3.1 rad;", "const a = 0.5 rad;", "const a = 2 rad;",
                "const a = 180 deg;", "const a = 179.9 deg;", "const a = 3.1416 mm;", "const a = 3.1416;",
                "const a = 1.5707963267948966 rad;", "const a = 15.7 rad;", "const a = 0.0001 rad;")


class AngleNearPi(unittest.TestCase):
    def test_rounded_pi_is_reported(self):
        for body in REPORTED:
            with self.subTest(body=body):
                self.assertEqual(codes(body).count(CODE), 1)

    def test_other_angles_are_not(self):
        for body in NOT_REPORTED:
            with self.subTest(body=body):
                self.assertNotIn(CODE, codes(body))

    def test_message_names_the_multiple_and_the_fix(self):
        r = check_text("module t {\n    const a = 1.5708 rad;\n}\n", "t.dp")
        self.assertTrue(r.ok)   # a warning
        d = [d for d in r.diags if d.code == CODE][0]
        self.assertIn("`1.5708 rad` is close to pi/2", d.message)
        self.assertIn("`90 deg`", d.help)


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
