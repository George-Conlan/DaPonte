"""JavaScript backend: one ES module for web pages and simulators, run with Node and checked value by value against
Da Ponte's interpreter; Int is an exact 64-bit BigInt; controllers step like the host; faults never throw."""

import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import values

from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def compile_check(src: str, *extra) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "prog.dp"
        f.write_text(src, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["compile", str(f), "--target", "js", "--out", tmp, *extra])
        js = (Path(tmp) / "prog.js").read_text(encoding="utf-8") if (Path(tmp) / "prog.js").exists() else ""
        return rc, out.getvalue(), js


def run_node(folder: Path, script: str) -> str:
    (folder / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (folder / "drive.js").write_text(script, encoding="utf-8")
    return subprocess.run([NODE, str(folder / "drive.js")], capture_output=True, text=True, check=True).stdout


@unittest.skipUnless(NODE, "needs node")
class JavaScript(unittest.TestCase):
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
export const h = -7 % 3;
export const i = max(2, 2.5) + min(3, 4);
}""", "--check")
        self.assertEqual(rc, 0, text)
        self.assertIn("11/11 values match Da Ponte", text)  # lim has two fields

    def test_int_is_exact_past_two_to_the_53(self):
        rc, text, _ = compile_check("""module p {
export const big = 9007199254740993 * 3;
export const top = 9223372036854775807;
export const low = -9223372036854775808;
}""", "--check")
        self.assertEqual(rc, 0, text)
        self.assertIn("3/3 values match Da Ponte", text)

    def test_option_result_match_and_generics(self):
        rc, text, src = compile_check("""module p {
fn half(n: Int) -> Option<Int> = if n % 2 == 0 { some(floor(n / 2)) } else { none };
fn or_zero(o: Option<Int>) -> Scalar = match o { some(v) => v, none => 0 };
fn checked(x: Length) -> Result<Length, Int> = if x > 0 m { ok(x) } else { err(7) };
fn code(r: Result<Length, Int>) -> Int = match r { ok(_) => 0, err(e) => e };
fn pick<T>(a: T, b: T, first: Bool) -> T = if first { a } else { b };
export const a = or_zero(half(10));
export const b = or_zero(half(7));
export const c = code(checked(-1 m));
export const d = pick(3 mm, 4 mm, false);
}""", "--check")
        self.assertEqual(rc, 0, text)
        self.assertIn("4/4 values match Da Ponte", text)
        self.assertNotIn("not compiled", src)

    def test_overflow_and_bad_maths_are_recorded_faults_not_exceptions(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "prog.dp"
            f.write_text("module p { export fn sq(n: Int) -> Int = n * n; export fn root(x: Scalar) -> Scalar = sqrt(x); }",
                         encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["compile", str(f), "--target", "js", "--out", tmp]), 0)
            out = run_node(Path(tmp), 'import { sq, root, Da Ponte } from "./prog.js";\n'
                                      'const seen = [];\nDaPonte.onFault = (w) => seen.push(w);\n'
                                      'console.log(String(sq(3n)), String(sq(4000000000n)), root(-4), DaPonte.faults, seen.join("|"));\n')
        self.assertEqual(out.strip(), "9 0 0 2 Int overflow|sqrt of a negative value")

    def test_controller_steps_like_the_host(self):
        example = ROOT / "examples" / "cursor_arm.dp"
        host = [s.fields["command"] for s in values(example.read_text(encoding="utf-8"))["follow.trial"]]
        want = [[c.fields[q].n for q in ("q1", "q2", "q3")] for c in host]
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["compile", str(example), "--target", "js", "--out", tmp]), 0)
            out = run_node(Path(tmp), 'import { follow_controller } from "./cursor_arm.js";\n'
                                      'const c = new follow_controller();\nconst got = [];\n'
                                      'for (let k = 0; k < 2; k++) { const s = c.step({ x: -0.3, y: 0.2, age: 0.001 });\n'
                                      '  got.push([s.command.q1, s.command.q2, s.command.q3]); }\n'
                                      'console.log(JSON.stringify(got));\n')
        got = json.loads(out)
        for g, w in zip(got, want):
            for a, b in zip(g, w):
                self.assertAlmostEqual(a, b, places=12)
        self.assertEqual(len(got), len(want))



SOURCES = {
    "prog": """module p {
export enum Mode { hold, track, stop }
export record Limits { lower: Angle; upper: Angle; }
const lim = Limits(lower: -90 deg, upper: 90 deg);
/// Clamp an angle.
/// Second line.
fn clamp(a: Angle, l: Limits) -> Angle = if a < l.lower { l.lower } else if a > l.upper { l.upper } else { a };
fn total(xs: Array<Scalar>) -> Scalar { var s = 0.0; for x in xs { s = s + x; } return s; }
fn squares(n: Int) -> Int { var acc = 0; for i in 0..n { acc = acc + i * i; } if acc > 3 { acc = acc - 1; } else { acc = -acc; } return acc; }
fn bits(a: Int) -> Int = bit_xor(bit_and(a, 3), bit_or(shift_left(a, 2), shift_right(a, 1)));
export const a = clamp(120 deg, lim);
export const b = total([1.5, 2, 3.25]);
export const c = squares(10);
export const d = Mode.track;
export const e = 7 / 2;
export const f = round(2.5) + floor(-1.5) + ceil(0.2);
export const g = [10 mm, 20 mm, 30 mm][2];
export const k = bits(9);
export const m = 7 % 3 + abs(-2);
export const n = !(1.0 > 2.0) && true;
export const q = "hello";
export const big = 9007199254740993 * 3;
}""",
    "shapes": """module p {
fn half(n: Int) -> Option<Int> = if n % 2 == 0 { some(floor(n / 2)) } else { none };
fn or_zero(o: Option<Int>) -> Scalar = match o { some(v) => v, none => 0 };
fn checked(x: Length) -> Result<Length, Int> = if x > 0 m { ok(x) } else { err(7) };
fn code(r: Result<Length, Int>) -> Int = match r { ok(_) => 0, err(e) => e };
fn pick<T>(a: T, b: T, first: Bool) -> T = if first { a } else { b };
record Pair<T> { a: T; b: T; }
export const w = Pair(a: 1.0, b: 2.0);
export const a = or_zero(half(10));
export const c = code(checked(-1 m));
export const d = pick(3 mm, 4 mm, false);
export const r = sqrt(2.0) + radians(atan2(1.0, 2.0)) + exp(0.5) + ln(3.0) + 2.0 ^ 0.5;
}""",
}


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class WrittenInDaPonte(unittest.TestCase):
    def test_written_as_python_writes_it(self):
        """`daponte compile --target js` in Da Ponte: the module Python writes, to the character, and what it reports, for
        records, enums, loops, lists, bits, exact Ints, Option, Result, match, generics, controllers and examples
        with host-only declarations."""
        import os
        from unittest import mock

        from daponte import native

        calls, real = [], native.js

        def spy(*a, **k):
            calls.append(real(*a, **k))
            return calls[-1]

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "src"
            folder.mkdir()
            cases = [ROOT / "examples" / f"{n}.dp" for n in ("cursor_arm", "joint_controller", "balancer", "scara_uno")]
            for name, text in SOURCES.items():
                (folder / f"{name}.dp").write_text(text, encoding="utf-8")
                cases.append(folder / f"{name}.dp")
            for src in cases:
                said = []
                for side in ("native", "python"):
                    out = Path(tmp) / side / src.stem
                    o, e = io.StringIO(), io.StringIO()
                    with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), mock.patch.object(native, "js", spy), \
                            contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
                        code = main(["compile", str(src), "--target", "js", "--out", str(out)]
                                    + (["--python"] if side == "python" else []))
                    said.append((code, o.getvalue().replace(str(out), "OUT"), e.getvalue(),
                                 {p.name: p.read_bytes() for p in sorted(out.iterdir())}))
                self.assertEqual(said[0], said[1], src.name)
        self.assertEqual(calls, [0] * len(cases))  # each written by the compiler written in Da Ponte


if __name__ == "__main__":
    unittest.main()
