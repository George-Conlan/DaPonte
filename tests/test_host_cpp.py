"""The host C++ backend (roadmap item 178d): every program here runs twice, by `daponte run` (the Python evaluator)
and as the native program the host backend builds, and both must print the same, exit with the same status, and
stop with the same diagnostic code when they fail."""

import contextlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main
from daponte.cpp_host import NotCompiled, build_program
from daponte.driver import check_file

HAVE_GXX = shutil.which("g++") is not None


def both(src: str, *args: str) -> tuple:
    """((exit, stdout, error code) by daponte run, (the same) natively)."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        f = Path(tmp) / "prog.dp"
        f.write_text(src, encoding="utf-8")
        here = os.getcwd()
        os.chdir(tmp)
        try:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = main(["run", str(f), *args])
            py = (rc, out.getvalue(), _code(err.getvalue()))
            exe = build_program(check_file(str(f)), Path(tmp) / "build")
            for leftover in Path(tmp).glob("*.txt"):
                leftover.unlink()  # the native run starts from the same empty folder
            p = subprocess.run([str(exe), *args], capture_output=True)
            native = (p.returncode, p.stdout.decode("utf-8").replace("\r\n", "\n"), _code(p.stderr.decode("utf-8")))
        finally:
            os.chdir(here)
    return py, native


def _code(stderr: str) -> str | None:
    m = re.search(r"error\[([A-Z_]+)\]", stderr)
    return m.group(1) if m else None


PROGRAMS = {
    "arithmetic": ('''module p { import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        io.print(text(7 / 2) + " " + text(-7 % 3) + " " + text(7.5 % 2.0) + " " + text(2 ^ 10) + " " + text(-2.5));
        io.print(text(round(2.5)) + " " + text(floor(-1.5)) + " " + text(ceil(1.2)) + " " + text(abs(-3)));
        io.print(text(sqrt(2.0)) + " " + text(1e-7) + " " + text(123456.7) + " " + text(1234567.0));
        io.print(text(0.1 + 0.2, exact: true) + " " + text(1e16, exact: true) + " " + text(1e-5, exact: true)
                 + " " + text(123.0, exact: true) + " " + text(-0.0001, exact: true));
        io.print(text(max(3, 9, 4)) + " " + text(min([2.5, 1.5])) + " " + text(sum([1, 2, 3])));
        return 0;
    }
}''', ()),
    "text": ('''module p { import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        const t = "  Da Ponte, ± a language  ";
        const s = trim(t);
        io.print(s + "|" + text(len(s)) + "|" + s[7] + "|" + slice(s, 0, 5));
        io.print(join(split("a,b,,c", ","), "/") + " " + text(starts_with(s, "Vey")) + " " + text(ends_with(s, "x")));
        io.print(match find(s, "a", 6) { some(i) => text(i), none => "none" } + " " + text(code("€")) + char(8364));
        io.print(match parse_int("+17") { some(n) => text(n), none => "no" } + " "
                 + match parse_int("17.0") { some(n) => text(n), none => "no" } + " "
                 + match parse_number("-.5e1") { some(x) => text(x), none => "no" });
        return 0;
    }
}''', ()),
    "lists_and_maps": ('''module p { import std.io as io;
    fn squares(n: Int) -> Array<Int> {
        var xs: Array<Int> = [];
        for i in 0..n { xs = xs + [i * i]; }
        return xs;
    }
    export fn main(args: Array<Text>) -> Int {
        const xs = squares(6);
        const kept = xs;
        io.print(join([text(x) for x in xs if x % 2 == 0], " ") + " / " + text(len(kept)));
        var m: Map<Text, Int> = ["one": 1, "two": 2];
        m = put(m, "three", 3);
        m = put(m, "one", 10);
        const before = m;
        m = remove(m, "two");
        io.print(join(keys(m), ",") + " " + text(len(before)) + " " + text(has(m, "two")) + " "
                 + match get(m, "one") { some(v) => text(v), none => "-" });
        io.print(match first(xs) { some(v) => text(v), none => "-" } + " " + match get(xs, 9) { some(v) => text(v), none => "-" }
                 + " " + text(any([false, true])) + text(all([true, false])));
        return 0;
    }
}''', ()),
    "trees": ('''module p { import std.io as io;
    export enum Tree { leaf(value: Int), node(left: Tree, right: Tree), empty }
    fn total(t: Tree) -> Int = match t {
        Tree.leaf(value) => value,
        Tree.node(left, right) => total(left) + total(right),
        Tree.empty => 0,
    };
    fn build(depth: Int, start: Int) -> Tree =
        if depth == 0 { Tree.leaf(value: start) } else {
            Tree.node(left: build(depth - 1, start), right: build(depth - 1, start + depth)) };
    fn shape(t: Tree) -> Text = match t {
        Tree.node(left: Tree.leaf(value: v), right: Tree.empty) => "leaf then empty " + text(v),
        Tree.node(left: Tree.node) => "deep left",
        Tree.node => "node",
        Tree.leaf => "leaf",
        _ => "empty",
    };
    export fn main(args: Array<Text>) -> Int {
        io.print(text(total(build(10, 1))));
        io.print(shape(Tree.node(left: Tree.leaf(value: 4), right: Tree.empty)) + "; " + shape(build(2, 0)) + "; "
                 + shape(Tree.node(left: Tree.empty, right: Tree.empty)) + "; " + shape(Tree.empty) + "; "
                 + text(Tree.empty));
        return 0;
    }
}''', ()),
    "records_options_results": ('''module p { import std.io as io;
    export enum Fault { jam, cold }
    export record Joint { name: Text; lower: Scalar; upper: Scalar; mode: Fault; }
    fn check(j: Joint, a: Scalar) -> Result<Scalar, Text> =
        if a < j.lower || a > j.upper { err(j.name + " cannot reach " + text(a)) } else { ok(a) };
    fn describe(r: Result<Scalar, Text>) -> Text = match r { ok(a) => "fine " + text(a), err(why) => why };
    fn half(x: Option<Int>) -> Option<Int> = match x { some(v) => if v % 2 == 0 { some(v - v % 2 - 1 + 1) } else { none }, none => none };
    export fn main(args: Array<Text>) -> Int {
        const j = Joint(name: "elbow", lower: -1.5, upper: 2, mode: Fault.cold);
        io.print(describe(check(j, 0.5)) + "; " + describe(check(j, 3)) + "; " + text(j.mode) + " " + text(j.upper));
        io.print(match half(some(8)) { some(v) => text(v), none => "odd" } + " " + match half(some(3)) { some(v) => text(v), none => "odd" });
        return 3;
    }
}''', ()),
    "arguments_and_files": ('''module p { import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        const n = match io.write_text("notes.txt", join(args, "\\n")) { ok(k) => k, err(_) => -1 };
        const nothing: Array<Text> = [];
        const back = match io.read_text("notes.txt") { ok(t) => split(t, "\\n"), err(_) => nothing };
        io.print(text(n) + " " + text(len(back)) + " " + join(back, "+") + " " + text(io.exists("notes.txt")));
        io.print(match io.read_text("missing.txt") { ok(_) => "?", err(_) => "missing is an err" });
        io.print_error("to stderr");
        return len(args);
    }
}''', ("alpha", "βeta", "two words")),
    # a list of Bool is packed in C++ (an item is not a `const bool&`): indexing one once crashed the native program
    "lists_of_bool": ('''module p { import std.io as io;
    fn lower(t: Text) -> Array<Bool> = [code(t[k]) >= 97 && code(t[k]) <= 122 for k in 0..len(t)];
    export fn main(args: Array<Text>) -> Int {
        const t = "bot_x";
        const a = lower(t);
        const b = [a[k] || t[k] == "_" for k in 0..len(t)];
        io.print(text(a[0]) + " " + text(a[3]) + " " + text(all(b)) + " " + text(any(a)));
        const lit = [true, false, true];
        io.print(text(lit[1]) + " " + text(lit[2]) + " " + text(len(t) > 0 && lit[0] && all(lit)));
        var grown: Array<Bool> = [];
        for k in 0..3 { grown = grown + [k > 0]; }
        io.print(text(grown[0]) + " " + text(grown[2]) + " " + text(len(grown)));
        return 0;
    }
}''', ()),
    "index_failure": ('module p { export fn main(args: Array<Text>) -> Int = len(args[5]); }', ("x",)),
    "require_failure": ('''module p { import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        io.print("before");
        require(len(args) > 3, "needs four arguments", code: "REQUIREMENT_FAILED");
        return 0;
    }
}''', ()),
    "overflow_failure": ('''module p {
    fn grow(n: Int, k: Int) -> Int = if k == 0 { n } else { grow(n * 1000, k - 1) };
    export fn main(args: Array<Text>) -> Int = grow(7, 9);
}''', ()),
    "text_failure": ('module p { export fn main(args: Array<Text>) -> Int = code("ab"); }', ()),
    # item 179e: what the evaluator refuses, refused natively with its code (not an inf or a nan printed)
    "nonfinite_failure": ('''module p {
    import std.io as io;
    fn grow(x: Scalar, k: Int) -> Scalar = if k == 0 { x } else { grow(x * 1e100, k - 1) };
    export fn main(args: Array<Text>) -> Int { io.print(text(grow(1.0, 4))); return 0; }
}''', ()),
    "domain_failure": ('''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int { io.print(text(ln(1.0 * len(args)))); return 0; }
}''', ()),
    "power_failure": ('''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int { io.print(text((-8.0 + len(args)) ^ 0.5)); return 0; }
}''', ()),
    "depth_failure": ('''module p {
    fn down(n: Int) -> Int = if n == 0 { 0 } else { 1 + down(n - 1) };
    export fn main(args: Array<Text>) -> Int = down(100000000);
}''', ()),
    # item 179i-4: Int's least value can be written
    "least_int": ('''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        const m = -9223372036854775808;
        io.print(text(m) + " " + text(m == -9223372036854775807 - 1));
        return 0;
    }
}''', ()),
    # item 179g-4: two operands that both act are worked out left to right, as the evaluator does
    "operand_order": ('''module p {
    import std.io as io;
    fn say(t: Text, n: Int) -> Int { io.print(t); return n; }
    fn sayx(t: Text, x: Scalar) -> Scalar { io.print(t); return x; }
    export fn main(args: Array<Text>) -> Int {
        const a = say("first", 1) + say("second", 2);
        const b = sayx("third", 1.5) * sayx("fourth", 2.0);
        const c = say("fifth", 3) < say("sixth", 4);
        io.print(text(a) + " " + text(b) + " " + text(c));
        return 0;
    }
}''', ()),
    # a computed exponent gives a Number, as the checker types it; radians() gives a plain number
    "power_and_radians": ('''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        const n = 2 + len(args);
        io.print(text(2 ^ 3 ^ 2, exact: true));
        io.print(text(n ^ 3, exact: true));
        io.print(text(n ^ n, exact: true));
        io.print(text(radians(180 deg)));
        return 0;
    }
}''', ()),
    # early return, while with break and continue, functions as values, record ==, nested loops and comprehensions
    "control_flow": ('''module p {
    import std.io as io;
    record Pt { x: Int; y: Int; }
    record Op { name: Text; apply: fn(Int) -> Int; }
    fn double(n: Int) -> Int = n * 2;
    fn inc(n: Int) -> Int = n + 1;
    fn twice(f: fn(Int) -> Int, n: Int) -> Int = f(f(n));
    fn pick(big: Bool) -> fn(Int) -> Int {
        if big { return double; }
        return inc;
    }
    fn first_over(xs: Array<Int>, limit: Int) -> Int {
        for x in xs {
            if x > limit { return x; }
        }
        return -1;
    }
    fn collatz(n0: Int) -> Int {
        var n = n0;
        var steps = 0;
        while n != 1 {
            if n % 2 == 0 { n = floor(n / 2); } else { n = 3 * n + 1; }
            steps = steps + 1;
        }
        return steps;
    }
    fn odd_sum(limit: Int) -> Int {
        var i = 0;
        var s = 0;
        while true {
            i = i + 1;
            if i > limit { break; }
            if i % 2 == 0 { continue; }
            s = s + i;
        }
        return s;
    }
    export fn main(args: Array<Text>) -> Int {
        io.print(text(first_over([1, 5, 9], 4)) + " " + text(first_over([1], 4)));
        io.print(text(collatz(27)) + " " + text(odd_sum(9)));
        io.print(text(twice(double, 3)) + " " + text(twice(inc, 3)) + " " + text(pick(true)(5)) + " " + text(pick(false)(5)));
        const op = Op(name: "double", apply: double);
        const g = inc;
        io.print(op.name + " " + text(op.apply(4)) + " " + text(g(4)));
        io.print(text(Pt(x: 1, y: 2) == Pt(x: 1, y: 2)) + " " + text(Pt(x: 1, y: 2) != Pt(x: 1, y: 3)));
        const grid = [[1, 2], [3], [4, 5, 6]];
        var total = 0;
        for row in grid { for x in row { total = total + x; } }
        const flat = [x * 10 for row in grid for x in row if x != 3];
        const pairs = [[i * j for j in 1..3] for i in 1..3];
        io.print(text(total) + " " + text(len(flat)) + " " + text(flat[0]) + " " + text(pairs[1][1]));
        return 0;
    }
}''', ()),
}


@unittest.skipUnless(HAVE_GXX, "needs g++")
class SameProgramBothWays(unittest.TestCase):
    def test_programs(self):
        for name, (src, args) in PROGRAMS.items():
            with self.subTest(name):
                py, native = both(src, *args)
                self.assertEqual(native, py)

    def test_programs_by_the_native_compiler(self):
        # the compiler written in Da Ponte (item 178) builds each program too, and it runs as `daponte run` runs it
        from daponte import native

        try:
            native.compiler()
        except native.NativeUnavailable as why:
            self.skipTest(str(why))
        for name, (src, args) in PROGRAMS.items():
            with self.subTest(name):
                with tempfile.TemporaryDirectory() as tmp:
                    f = Path(tmp) / "prog.dp"
                    f.write_text(src, encoding="utf-8")
                    out, err = io.StringIO(), io.StringIO()
                    here = os.getcwd()
                    os.chdir(tmp)
                    try:
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                            rc = main(["run", str(f), *args])
                        py = (rc, out.getvalue(), _code(err.getvalue()))
                        exe = native.build(f, Path(tmp) / "build", "prog")
                        for leftover in Path(tmp).glob("*.txt"):
                            leftover.unlink()
                        p = subprocess.run([str(exe), *args], capture_output=True)
                        mine = (p.returncode, p.stdout.decode("utf-8").replace("\r\n", "\n"), _code(p.stderr.decode("utf-8")))
                    finally:
                        os.chdir(here)
                self.assertEqual(mine, py)

    def test_failures_stop_with_the_same_code(self):
        expect = {"index_failure": "INDEX_OUT_OF_RANGE", "require_failure": "REQUIREMENT_FAILED",
                  "overflow_failure": "INT_OVERFLOW", "text_failure": "TEXT_INVALID",
                  "nonfinite_failure": "NUMERIC_NONFINITE", "domain_failure": "NUMERIC_DOMAIN",
                  "power_failure": "NUMERIC_NONFINITE", "depth_failure": "EVAL_BUDGET_EXCEEDED"}
        for name, code in expect.items():
            with self.subTest(name):
                py, native = both(*PROGRAMS[name][:1], *PROGRAMS[name][1])
                self.assertEqual((py[0], py[2]), (1, code))
                self.assertEqual(native, py)

    def test_examples_constants_both_ways(self):
        # every constant of these files the backend can compile is worked out natively exactly as by Python (the
        # whole set of examples is compared the same way: 229 constants, none different)
        from daponte.cpp_host import compare_constants

        root = Path(__file__).resolve().parents[1]
        for rel in ("examples/controller_math.dp", "examples/arm_project/src/project.dp",
                    "examples/turret/src/specs.dp", "src/daponte/stdlib/space.dp"):
            with self.subTest(rel), tempfile.TemporaryDirectory() as tmp:
                same, differ, _ = compare_constants(str(root / rel), tmp)
                self.assertEqual(differ, [])
                self.assertGreater(same, 0)

    def test_daponte_compile_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "hello.dp"
            f.write_text('module hello { import std.io as io; export fn main(args: Array<Text>) -> Int { '
                         'io.print("hello, " + join(args, " ")); return 0; } }', encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = main(["compile", str(f), "--program", "--out", str(Path(tmp) / "out")])
            self.assertEqual(rc, 0)
            exe = Path(tmp, "out", "hello.exe") if Path(tmp, "out", "hello.exe").exists() else Path(tmp, "out", "hello")
            p = subprocess.run([str(exe), "native", "world"], capture_output=True)
            self.assertEqual(p.stdout.decode().replace("\r\n", "\n"), "hello, native world\n")

    def test_what_cannot_be_compiled_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "p.dp"
            f.write_text('module p { export fn main(args: Array<Text>) -> Int = len(text(3 mm)); }', encoding="utf-8")
            with self.assertRaises(NotCompiled) as ctx:
                build_program(check_file(str(f)), Path(tmp) / "b")
            self.assertIn("text() of a quantity with units", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
