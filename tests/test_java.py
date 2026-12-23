"""Java backend (roadmap item 121): one Java 8 class (FTC SDK compatible), compiled with javac --release 8 and
checked value by value against Da Ponte's interpreter; controllers step like the host; faults never throw."""

import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import values

from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]
HAVE_JAVA = shutil.which("javac") and shutil.which("java")


def compile_check(src: str, *extra) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "prog.dp"
        f.write_text(src, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["compile", str(f), "--target", "java", "--out", tmp, *extra])
        java = (Path(tmp) / "Prog.java").read_text(encoding="utf-8") if (Path(tmp) / "Prog.java").exists() else ""
        return rc, out.getvalue(), java


@unittest.skipUnless(HAVE_JAVA, "needs javac and java")
class Java(unittest.TestCase):
    def test_numbers_records_enums_loops_and_lists(self):
        rc, text, _ = compile_check("""module p {
export enum Mode { hold, track, stop }
export record Limits { lower: Angle; upper: Angle; }
const lim = Limits(lower: -90 deg, upper: 90 deg);
fn clamp(a: Angle, l: Limits) -> Angle = if a < l.lower { l.lower } else if a > l.upper { l.upper } else { a };
fn total(xs: Array<Scalar>) -> Scalar { var s = 0.0; for x in xs { s = s + x; } return s; }
fn squares(n: Int) -> Int { var acc = 0; for i in 0..n { acc = acc + i * i; } return acc; }
export const a = clamp(120 deg, lim);
export const b = total([1.5, 2, 3.25]);
export const c = squares(10);
export const d = Mode.track;
export const e = 7 / 2;
export const f = round(2.5) + floor(-1.5) + ceil(0.2);
export const g = [10 mm, 20 mm, 30 mm][2];
}""", "--check")
        self.assertEqual(rc, 0, text)
        self.assertIn("9/9 values match Da Ponte", text)  # lim has two fields

    def test_package_line_for_ftc(self):
        rc, text, src = compile_check("module p { export const x = 1 m; }", "--package", "org.firstinspires.ftc.teamcode")
        self.assertEqual(rc, 0, text)
        self.assertTrue(src.startswith("package org.firstinspires.ftc.teamcode;"))

    def test_overflow_is_a_recorded_fault_not_an_exception(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "prog.dp"
            f.write_text("module p { export fn sq(n: Int) -> Int = n * n; }", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["compile", str(f), "--target", "java", "--out", tmp]), 0)
            (Path(tmp) / "Drive.java").write_text(
                "public class Drive { public static void main(String[] a) {\n"
                "  System.out.println(Prog.sq(3) + \" \" + Prog.sq(4000000000L) + \" \" + Prog.DaPonte.lastFault); } }\n",
                encoding="utf-8")
            subprocess.run(["javac", "--release", "8", "-Xlint:-options", "-d", tmp, str(Path(tmp) / "Prog.java"),
                            str(Path(tmp) / "Drive.java")], check=True, capture_output=True)
            out = subprocess.run(["java", "-cp", tmp, "Drive"], capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.split(), ["9", "0", "Int", "overflow"])

    def test_controller_steps_like_the_host(self):
        example = ROOT / "examples" / "joint_controller.dp"
        host = [s.fields["command"].n for s in values(example.read_text(encoding="utf-8"))["shoulder.trial"]]
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["compile", str(example), "--target", "java", "--out", tmp]), 0)
            (Path(tmp) / "Drive.java").write_text(
                "public class Drive { public static void main(String[] a) {\n"
                "  JointController.shoulder_controller c = new JointController.shoulder_controller();\n"
                "  double t = Math.toRadians(10); double[] ages = {0.001, 0.001, 0.045, 0.002};\n"
                "  for (double age : ages) { JointController.shoulder__Step s = c.step(new JointController.shoulder__Input(t, age));\n"
                "    System.out.println(Double.toString(s.command) + \" \" + s.stale); } } }\n", encoding="utf-8")
            subprocess.run(["javac", "--release", "8", "-Xlint:-options", "-d", tmp, str(Path(tmp) / "JointController.java"),
                            str(Path(tmp) / "Drive.java")], check=True, capture_output=True)
            rows = [r.split() for r in subprocess.run(["java", "-cp", tmp, "Drive"], capture_output=True, text=True,
                                                      check=True).stdout.splitlines()]
        self.assertEqual([r[1] for r in rows], ["false", "false", "true", "false"])
        for r, h in zip(rows, host):
            self.assertAlmostEqual(float(r[0]), h, places=12)


if __name__ == "__main__":
    unittest.main()
