"""C++ backend: generated code must compile cleanly and compute the same values as Da Ponte."""

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]
HAVE_CXX = shutil.which("g++") or shutil.which("clang++")


def compile_check(src: str) -> tuple[int, str]:
    """Write src to a temp .dp, run `daponte compile --check`, return (exit code, combined output)."""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "prog.dp"
        f.write_text(src, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(["compile", str(f), "--out", str(Path(tmp) / "build"), "--check"])
        return rc, out.getvalue() + err.getvalue()


@unittest.skipUnless(HAVE_CXX, "needs g++ or clang++")
class Cpp(unittest.TestCase):
    def assert_matches(self, src: str, expect_values: int | None = None):
        rc, text = compile_check(src)
        self.assertEqual(rc, 0, text)
        self.assertIn("values match Da Ponte", text)
        if expect_values is not None:
            self.assertIn(f"{expect_values}/{expect_values} values match", text)
        return text

    def test_controller_example(self):
        rc, text = 0, ""
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
            rc = main(["compile", str(ROOT / "examples/controller_math.dp"), "--out", tmp, "--check"])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("7/7 values match Da Ponte", out.getvalue())

    def test_arithmetic_units_and_builtins(self):
        self.assert_matches("module p {\n"
                            "export const a = 180 mm + 0.2 m;\n"
                            "export const b = sqrt(3 m * 3 m + 4 m * 4 m);\n"
                            "export const c = (2 m)^3;\n"
                            "export const d = cos(60 deg) + abs(-2);\n"
                            "export const e = 1 / 8;\n}", 5)

    def test_least_int_can_be_written(self):
        # item 179i-4: -9223372036854775808 is Int's least value, in device code too
        self.assert_matches("module p {\nexport const a = -9223372036854775808;\n"
                            "export fn f(x: Int) -> Int = if x > 0 { x } else { -9223372036854775808 };\n"
                            "export const b = f(-1);\n}", 2)

    def test_max_and_min_of_values(self):
        # item 179f-2: max(a, b) and min(a, b) of values compile for a device (of a list they stay on the host)
        self.assert_matches("module p {\n"
                            "export const a = max(2 m, 3 m, 1 m);\n"
                            "export const b = min(1, 2.5);\n"
                            "export const c = max(3, 7);\n"
                            "export const d = min(4 deg, 90 deg) + max(-1 deg, 0 deg);\n}", 4)

    def test_functions_of_numbers_fault_outside_their_domain(self):
        # item 179f-1: where the host stops, device code calls daponte::fault and hands on 0, not a NaN or an infinity
        import subprocess

        from daponte import cpp

        src = ("module p {\n"
               "export fn f(x: Scalar) -> Scalar = sqrt(x) + ln(x + 2.0) + x ^ 0.5 + exp(x) + radians(asin(x / 9.0)) + tan(x * 1 rad);\n}")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "prog.dp"
            f.write_text(src, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = main(["compile", str(f), "--out", tmp])
            self.assertEqual(rc, 0)
            header = (Path(tmp) / "prog.hpp").read_text(encoding="utf-8")
            for fn in ("daponte::fsqrt(", "daponte::fln(", "daponte::fpow(", "daponte::fexp(", "daponte::fasin(", "daponte::ftan("):
                self.assertIn(fn, header)
            (Path(tmp) / "daponte_runtime.hpp").write_text(cpp.RUNTIME, encoding="utf-8")
            (Path(tmp) / "main.cpp").write_text(
                '#include <cstdio>\nint faults = 0;\nvoid on_fault(const char*) { ++faults; }\n'
                '#define DAPONTE_FAULT_HANDLER on_fault\n#include "prog.hpp"\n'
                'int main() { double a = daponte_gen::f(-1.0); double b = daponte_gen::f(4.0);\n'
                '  std::printf("%g %d %g\\n", a, faults, b); return 0; }\n', encoding="utf-8")
            exe = Path(tmp) / "main.exe"
            subprocess.run([shutil.which("g++") or "clang++", "-std=c++17", "-O1", "-o", str(exe), str(Path(tmp) / "main.cpp")],
                           check=True, capture_output=True)
            out = subprocess.run([str(exe)], capture_output=True, text=True).stdout.split()
        self.assertEqual(out[1], "2")  # sqrt and x ^ 0.5 of -1 fault; nothing is NaN
        self.assertNotIn("nan", out[0])

    def test_loops_records_enums_and_lists(self):
        self.assert_matches("""module p {
            enum Side { left, right }
            record Link { length: Length; mass: Mass; side: Side; }
            fn total(links: Array<Link>) -> Mass {
                var m = 0 kg;
                for l in links { if l.side == Side.left { m = m + l.mass; } }
                return m;
            }
            fn tri(n: Int) -> Int {
                var acc = 0;
                for i in 0..n { acc = acc + i; }
                return acc;
            }
            fn local_list() -> Length {
                const xs = [1 m, 2 m, 4 m];
                var s = 0 m;
                for x in xs { s = s + x; }
                return s + xs[2];
            }
            export const m = total([Link(length: 1 m, mass: 2 kg, side: Side.left),
                                    Link(length: 1 m, mass: 3 kg, side: Side.right),
                                    Link(length: 1 m, mass: 4 kg, side: Side.left)]);
            export const t = tri(10);
            export const s = local_list();
            export const big = Link(length: 2 m, mass: 9 kg, side: Side.right);
        }""", 6)

    def test_int_is_int64_with_checked_arithmetic(self):
        text = self.assert_matches("module p {\n"
                                   "fn sq_sum(n: Int) -> Int {\n var acc = 0;\n for i in 0..n { acc = acc + i * i; }\n"
                                   " return acc;\n}\n"
                                   "export const a = sq_sum(10);\n"
                                   "export const b = round(2.5) + floor(-1.5) + ceil(0.2);\n"
                                   "export const c = -(3 ^ 4) + abs(-7);\n"
                                   "export const d = 7 / 2;\n}", 4)
        self.assertIn("4/4 values match", text)

    def test_option_result_and_match(self):
        # Includes a match in a global constant that reads another global (compiled as a named
        # helper: g++ 13 miscompiles the equivalent namespace-scope lambda).
        self.assert_matches("""module dev {
            enum Fault { stale, out_of_range }
            enum Mode { hold, track, stop }
            record Reading { angle: Angle; age: Time; }
            fn checked(r: Reading, max_age: Time) -> Result<Angle, Fault> =
                if r.age > max_age { err(Fault.stale) }
                else if abs(r.angle) > 90 deg { err(Fault.out_of_range) } else { ok(r.angle) };
            fn latest(rs: Array<Reading>, n: Int) -> Option<Reading> =
                if n > 0 { some(rs[n - 1]) } else { none };
            fn command(r: Result<Angle, Fault>, mode: Mode) -> Angle {
                const base = match r { ok(a) => a,
                                       err(f) => match f { Fault.stale => 1 deg, Fault.out_of_range => 2 deg } };
                return match mode { Mode.hold => 0 deg, Mode.track => base, _ => 0 deg };
            }
            export const r1 = checked(Reading(angle: 30 deg, age: 5 ms), 20 ms);
            export const r2 = checked(Reading(angle: 30 deg, age: 50 ms), 20 ms);
            export const l1 = latest([Reading(angle: 1 deg, age: 1 ms), Reading(angle: 2 deg, age: 2 ms)], 2);
            export const l0 = latest([Reading(angle: 1 deg, age: 1 ms)], 0);
            export const c1 = command(r1, Mode.track);
            export const c2 = command(r2, Mode.track);
            export const n = match l1 { some(x) => x.angle, none => -1 deg };
        }""", 11)

    def test_generics_become_templates(self):
        text = self.assert_matches("""module g {
            record Pair<T> { a: T; b: T; }
            fn last<T>(xs: Array<T>, n: Int) -> T = xs[n - 1];
            fn total<Q: quantity>(xs: Array<Q>) -> Q {
                var s = xs[0] * 0;
                for x in xs { s = s + x; }
                return s;
            }
            fn mean<Q: quantity>(xs: Array<Q>, n: Int) -> Q = total(xs) / n;
            fn swap<T>(p: Pair<T>) -> Pair<T> = Pair(a: p.b, b: p.a);
            fn biggest<Q: quantity>(p: Pair<Q>) -> Q = if p.a > p.b { p.a } else { p.b };
            fn or_else<T>(o: Option<T>, fallback: T) -> T = match o { some(x) => x, none => fallback };
            export const a = last([1 mm, 2 mm, 3 mm], 3);
            export const b = total([1 s, 2 s, 3 s]);
            export const c = mean([10 deg, 20 deg], 2);
            export const e = swap(Pair(a: 1, b: 2));
            export const f = biggest(Pair(a: 3 N, b: 5 N));
            export const h: Pair<Length> = Pair(a: 1 m, b: 2 m);
            export const k = or_else(some(4 mm), 1 mm);
            export const m = total([1, 2, 3]);
        }""", 10)
        self.assertIn("10/10", text)

    def test_text_is_a_message_number(self):  # roadmap item 172: once host-only, now a message number
        text = self.assert_matches('module p {\nexport const r: Result<Length, Text> = err("no");\n'
                                   "export const v = match r { ok(x) => x, err(e) => 0 m };\n"
                                   "export const k = 2;\n}", 3)
        self.assertNotIn("host only", text)

    def test_generated_int_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "p.dp"
            f.write_text("module p {\nexport fn add(a: Int, b: Int) -> Int = a + b;\n}", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                main(["compile", str(f), "--out", tmp])
            text = (Path(tmp) / "p.hpp").read_text(encoding="utf-8")
        self.assertIn("inline int64_t add(int64_t a, int64_t b)", text)
        self.assertIn("daponte::iadd(a, b)", text)

    def test_tolerances_compile_to_nominal(self):
        text = self.assert_matches("module p {\nexport const l = 180 mm ± 0.1 mm;\n"
                                   "export const u = upper(l);\n}")
        self.assertIn("host only: u", text)

    def test_arm_example_compiles_with_host_parts_left_out(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
            rc = main(["compile", str(ROOT / "examples/arm_reach.dp"), "--out", tmp, "--check"])
        self.assertEqual(rc, 0, out.getvalue())
        self.assertIn("host only:", out.getvalue())  # upper()/lower() checks stay on the host

    def test_generated_code_is_readable(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            main(["compile", str(ROOT / "examples/controller_math.dp"), "--out", tmp])
            text = (Path(tmp) / "controller_math.hpp").read_text(encoding="utf-8")
        self.assertIn("double target /* Angle, rad */", text)
        self.assertIn("enum class Mode { hold, track, stop };", text)
        self.assertNotIn("std::", text)  # no STL: builds for small microcontrollers
        self.assertNotIn("new ", text)


if __name__ == "__main__":
    unittest.main()
