"""Functions declared inside other functions. A local function sees the enclosing function's parameters and the
constants declared before it, calls itself and the local functions declared before it, and is visible only in the
rest of that body. The checker lifts it to the module as its own function, the values it reads passed as extra
arguments, so the evaluator and both C++ backends run it as an ordinary function."""

import shutil
import unittest

from helpers import check_text, values, wrap

HAVE_GXX = shutil.which("g++") is not None

GOOD = """
fn spaced(count: Int, pitch: Length) -> Array<Length> {
    const start = -(count - 1) * pitch / 2;
    fn at(k: Int) -> Length = start + k * pitch;
    return [at(k) for k in 0..count];
}
fn fact(n: Int) -> Int {
    fn go(k: Int, acc: Int) -> Int = if k <= 1 { acc } else { go(k - 1, acc * k) };
    return go(n, 1);
}
fn layered(base: Int) -> Int {
    const step = 3;
    fn one(x: Int) -> Int = x + step;
    fn two(x: Int) -> Int {
        fn inner(y: Int) -> Int = one(y) * base;
        return inner(x) + one(0);
    }
    return two(base);
}
fn branches(flag: Bool) -> Int {
    var total = 0;
    if flag {
        fn ten() -> Int = 10;
        total = ten();
    }
    return total;
}
export const holes = spaced(4, 10 mm);
export const f5 = fact(5);
export const layers = layered(2);
export const yes = branches(true);
"""


def codes(body: str) -> list:
    return check_text(wrap(body)).diags.codes()


class LocalFunctions(unittest.TestCase):
    def test_values(self):
        v = values(wrap(GOOD))
        self.assertEqual([round(x.n * 1000, 9) for x in v["holes"]], [-15, -5, 5, 15])
        self.assertEqual(v["f5"].n, 120)
        self.assertEqual(v["layers"].n, 13)  # inner(2) = one(2) * 2 = 10, plus one(0) = 3
        self.assertEqual(v["yes"].n, 10)

    def test_a_var_is_not_read(self):
        self.assertEqual(codes("""
fn total(xs: Array<Int>) -> Int {
    var sum = 0;
    fn add(x: Int) -> Int = sum + x;
    for x in xs { sum = add(x); }
    return sum;
}"""), ["LOCAL_FN_CAPTURES_VAR"])

    def test_not_generic(self):
        self.assertEqual(codes("""
fn pick(a: Int) -> Int {
    fn first<T>(x: T, y: T) -> T = x;
    return first(a, 2);
}"""), ["LOCAL_FN_GENERIC"])

    def test_scope(self):
        # visible only after it is declared, only in its own body, and its name is not reused
        self.assertEqual(codes("""
fn early() -> Int {
    const x = later();
    fn later() -> Int = 1;
    return x;
}"""), ["NAME_UNDEFINED"])
        self.assertEqual(codes("""
fn a() -> Int {
    fn helper() -> Int = 1;
    return helper();
}
fn b() -> Int = helper();"""), ["NAME_UNDEFINED"])
        self.assertEqual(codes("""
fn block(flag: Bool) -> Int {
    if flag { fn ten() -> Int = 10; }
    return ten();
}"""), ["NAME_UNDEFINED"])
        self.assertEqual(codes("""
fn twice() -> Int {
    const n = 1;
    fn n() -> Int = 2;
    return n;
}"""), ["DUPLICATE_DECLARATION"])

    def test_its_own_mistakes_are_reported_once(self):
        self.assertEqual(codes("""
fn outer(a: Int) -> Int {
    fn bad(x: Int) -> Int = x + 1 mm;
    return bad(a);
}"""), ["TYPE_UNIT_MISMATCH"])


@unittest.skipUnless(HAVE_GXX, "needs g++")
class Natively(unittest.TestCase):
    def test_the_same_both_ways(self):
        from test_host_cpp import both

        py, native = both("""module p { import std.io as io;
    fn words(t: Text) -> Array<Text> {
        const sep = " ";
        fn clean(w: Text) -> Text = trim(w);
        fn keep(w: Text) -> Bool = len(clean(w)) > 0 && w != sep;
        return [clean(w) for w in split(t, sep) if keep(w)];
    }
    export fn main(args: Array<Text>) -> Int {
        const scale = 3;
        fn tri(n: Int) -> Int = if n == 0 { 0 } else { n * scale + tri(n - 1) };
        io.print(join(words("a  local fn  works"), ","));
        io.print(text(tri(4)));
        return 0;
    }
}""")
        self.assertEqual(py, native)
        self.assertEqual(py[1], "a,local,fn,works\n30\n")


@unittest.skipUnless(HAVE_GXX, "needs g++")
class OnADevice(unittest.TestCase):
    def test_a_tick_with_a_local_function_compiles_and_steps(self):
        import contextlib
        import io
        import subprocess
        import tempfile
        from pathlib import Path

        from daponte.cli import main

        src = wrap("""@control(rate: 500 Hz) module c {
    import std.control as control;
    export record State { n: Int; }
    export record Input { x: Scalar; }
    export record Step { state: State; y: Scalar; }
    export const initial = State(n: 0);
    export fn tick(state: State, input: Input) -> Step {
        const gain = 2.5;
        fn scaled(v: Scalar) -> Scalar = v * gain;
        return Step(state: State(n: state.n + 1), y: scaled(input.x) + scaled(1.0));
    }
}""")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "tick.dp"
            f.write_text(src, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["compile", str(f), "--out", tmp]), 0)
            # the generated header, not the runtime beside it (the folder's order differs between systems)
            header = next(h for h in sorted(Path(tmp).glob("*.hpp")) if "namespace daponte_gen" in h.read_text(encoding="utf-8"))
            driver = Path(tmp) / "drive.cpp"
            driver.write_text(f'#include "{header.name}"\n#include <stdio.h>\nusing namespace daponte_gen;\n'
                              "int main() {\n    c_controller k;\n    c__Step s = k.step(c__Input{2.0});\n"
                              '    printf("%.17g\\n", s.y);\n    return 0;\n}\n', encoding="utf-8")
            exe = Path(tmp) / "drive.exe"
            built = subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", tmp, str(driver), "-o",
                                    str(exe)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout
        self.assertAlmostEqual(float(out), 2.0 * 2.5 + 2.5, places=12)


if __name__ == "__main__":
    unittest.main()
