"""Early `return`, `while` loops with `break` and `continue`, comprehensions with several `for`s, and `==` on records:
checked and run by the Python compiler and by the compiler written in Da Ponte, and compiled to C++, Java and
JavaScript, which must give the interpreter's values."""

import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values as qualified_values, wrap

from daponte.cli import main

HAVE_CXX = shutil.which("g++") or shutil.which("clang++")
HAVE_NODE = shutil.which("node")
HAVE_JAVA = shutil.which("javac") and shutil.which("java")

FLOW = """
fn sign(x: Int) -> Int {
    if x > 0 { return 1; } else if x < 0 { return -1; }
    return 0;
}
fn first_over(xs: Array<Length>, lim: Length) -> Int {
    for i in 0..len(xs) { if xs[i] > lim { return i; } }
    return -1;
}
fn pick(b: Bool) -> Scalar {
    if b { return 1; } else { return 2.5; }
}
fn steps(n0: Int) -> Int {
    var n = n0;
    var count = 0;
    while n != 1 {
        if n % 2 == 0 { n = floor(n / 2); } else { n = 3 * n + 1; }
        count = count + 1;
    }
    return count;
}
fn odd_sum(k: Int) -> Int {
    var s = 0;
    var i = 0;
    while true {
        i = i + 1;
        if i > k { break; }
        if i % 2 == 0 { continue; }
        s = s + i;
    }
    return s;
}
fn first_in(g: Array<Array<Int>>, v: Int) -> Int {
    for row in g { for x in row { if x == v { return x * 10; } } }
    return 0;
}
fn skip_threes(n: Int) -> Int {
    var s = 0;
    for i in 0..n { if i % 3 == 0 { continue; } if i > 7 { break; } s = s + i; }
    return s;
}
"""

FUNCTIONS = """
fn doubled(x: Length) -> Length = x * 2;
fn half(x: Length) -> Length = x / 2;
fn twice(f: fn(Length) -> Length, x: Length) -> Length = f(f(x));
fn pick(big: Bool) -> fn(Length) -> Length {
    if big { return doubled; }
    return half;
}
fn total(xs: Array<Length>, f: fn(Length) -> Length) -> Length {
    var s = 0 mm;
    for x in xs { s = s + f(x); }
    return s;
}
fn outer(n: Int) -> Int {
    fn sq(k: Int) -> Int = k * k;
    fn apply(f: fn(Int) -> Int, k: Int) -> Int = f(k);
    return apply(sq, n);
}
record Step { name: Text; apply: fn(Length) -> Length; }
const g = half;
const st = Step(name: "d", apply: doubled);
"""

RECORDS = """
enum Mode { idle, run }
record P { x: Length; y: Length; }
record S { name: Text; at: P; mode: Mode; n: Int; on: Bool; }
const base = S(name: "a", at: P(x: 1 mm, y: 2 mm), mode: Mode.idle, n: 3, on: true);
"""


def values(src: str) -> dict:
    return {k.split(".")[-1]: v for k, v in qualified_values(src).items()}


def module(body: str) -> str:
    return "module m {\n" + body + "\n}\n"


class Language(unittest.TestCase):
    def test_early_return_while_break_continue(self):
        v = values(wrap(FLOW + """
export const a = [sign(5), sign(-3), sign(0)];
export const b = first_over([1 mm, 5 mm, 9 mm], 4 mm);
export const c = pick(true) + pick(false);
export const d = steps(27);
export const e = odd_sum(10);
export const f = first_in([[1, 2], [3, 4]], 3);
export const g = skip_threes(20);"""))
        self.assertEqual([x.n for x in v["a"]], [1, -1, 0])
        self.assertEqual(v["b"].n, 1)
        self.assertEqual(v["c"].n, 3.5)
        self.assertEqual(v["d"].n, 111)
        self.assertEqual(v["e"].n, 25)
        self.assertEqual(v["f"].n, 30)
        self.assertEqual(v["g"].n, 1 + 2 + 4 + 5 + 7)

    def test_comprehension_with_several_fors(self):
        v = values(wrap("""
const grid = [[1, 2], [3], [4]];
export const flat = [x * 2 for row in grid for x in row if x > 1];
export const pairs = [i * 10 + j for i in 0..3 if i > 0 for j in 0..i];
export const rows = [[x for x in row] for row in grid];
export const three = [a + b + c for a in [100, 200] for b in [10] for c in [1, 2]];"""))
        self.assertEqual([x.n for x in v["flat"]], [4, 6, 8])
        self.assertEqual([x.n for x in v["pairs"]], [10, 20, 21])
        self.assertEqual([[x.n for x in r] for r in v["rows"]], [[1, 2], [3], [4]])
        self.assertEqual([x.n for x in v["three"]], [111, 112, 211, 212])

    def test_records_compare_field_by_field(self):
        v = values(wrap(RECORDS + """
export const same = base == S(base, n: 3);
export const moved = base != S(base, at: P(x: 1 mm, y: 3 mm));
export const other_mode = base == S(base, mode: Mode.run);"""))
        self.assertEqual((v["same"], v["moved"], v["other_mode"]), (True, True, False))

    def test_functions_as_values(self):
        v = values(wrap(FUNCTIONS + """
export const a = twice(doubled, 3 mm);
export const b = twice(half, 8 mm);
export const c = pick(true)(5 mm);
export const d = total([1 mm, 2 mm], doubled);
export const e = g(10 mm);
export const s = st.apply(1 mm);
export const o = outer(7);"""))
        self.assertEqual([round(v[k].n * 1000, 9) for k in "abcdes"], [12, 2, 10, 6, 5, 2])
        self.assertEqual(v["o"].n, 49)

    def test_a_while_loop_that_never_ends_stops_at_the_budget(self):
        r = check_text(wrap("fn f() -> Int {\n    var i = 0;\n    while true { i = i + 1; }\n}\nexport const x = f();"))
        self.assertTrue(r.ok, r.diags.render() if hasattr(r.diags, "render") else "")
        evaluate(r)
        self.assertIn("EVAL_BUDGET_EXCEEDED", r.diags.codes())


TICK = """@control(rate: 500 Hz) module c {
    import std.control as control;
    export record State { n: Int; }
    export record Input { x: Scalar; }
    export record Step { state: State; y: Scalar; }
    export const initial = State(n: 0);
    export fn tick(state: State, input: Input) -> Step {
        var k = 0;
        while k < 3 { k = k + 1; }
        return Step(state: State(n: state.n + k), y: input.x);
    }
}"""


class Mistakes(unittest.TestCase):
    def test_a_path_without_return(self):
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    if x > 0 { return 1; }\n}")), ["RETURN_MISSING"])
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    for i in 0..x { return i; }\n}")), ["RETURN_MISSING"])
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    while x > 0 { return 1; }\n}")), ["RETURN_MISSING"])
        # every path returns: an if with an else that both return, or a while true that nothing breaks out of
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    if x > 0 { return 1; } else { return 2; }\n}")), [])
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    while true { if x > 0 { return 1; } }\n}")), [])
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    while true { if x > 0 { break; } }\n}")),
                         ["RETURN_MISSING"])

    def test_code_after_return_break_or_continue(self):
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    return 1;\n    const y = 2;\n    return y;\n}")),
                         ["STATEMENT_UNREACHABLE"])
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    var s = 0;\n    for i in 0..x { break; s = s + i; }\n"
                                    "    return s;\n}")), ["STATEMENT_UNREACHABLE"])
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    if x > 0 { return 1; } else { return 2; }\n"
                                    "    return 3;\n}")), ["STATEMENT_UNREACHABLE"])

    def test_break_outside_a_loop(self):
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    if x > 0 { break; }\n    return x;\n}")),
                         ["LOOP_CONTROL_OUTSIDE_LOOP"])
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    continue;\n    return x;\n}")),
                         ["LOOP_CONTROL_OUTSIDE_LOOP", "STATEMENT_UNREACHABLE"])

    def test_wrong_types(self):
        self.assertEqual(codes(wrap("fn f(x: Int) -> Int {\n    while x { }\n    return 1;\n}")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("fn f(x: Int) -> Length {\n    if x > 0 { return 2 s; }\n    return 1 mm;\n}")),
                         ["TYPE_UNIT_MISMATCH"])

    def test_records_that_do_not_compare(self):
        self.assertEqual(codes(wrap("record L { xs: Array<Int>; }\nconst b = L(xs: [1]) == L(xs: [1]);")),
                         ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("record T { d: Length; }\nconst c = T(d: 1 mm ± 0.1 mm) == T(d: 1 mm);")),
                         ["TOLERANCE_DROPPED"])
        self.assertEqual(codes(wrap("record A { d: Length; }\nrecord B { d: Length; }\n"
                                    "const c = A(d: 1 mm) == B(d: 1 mm);")), ["TYPE_MISMATCH"])

    def test_functions_that_cannot_be_passed_or_called_so(self):
        head = "fn area(x: Length) -> Area = x * x;\nfn same<T>(x: T) -> T = x;\n" \
               "fn twice(f: fn(Length) -> Length, x: Length) -> Length = f(f(x));\n"
        self.assertEqual(codes(wrap(head + "const a = twice(area, 3 mm);")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(head + "const a = twice(same, 3 mm);")), ["FUNCTION_VALUE_UNSUPPORTED"])
        self.assertEqual(codes(wrap(head + "const a = twice(3 mm, 3 mm);")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("fn f(g: fn(Length) -> Length) -> Length = g(x: 1 mm);")), ["ARGUMENT_UNKNOWN"])
        self.assertEqual(codes(wrap("fn f(g: fn(Length) -> Length) -> Length = g(1 mm, 2 mm);")), ["ARGUMENT_COUNT"])
        self.assertEqual(codes(wrap("fn f(g: fn(Length) -> Length) -> Length = g(1 s);")), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap("fn f(g: fn(Length) -> Length) -> Length = g(1 mm ± 0.1 mm);")),
                         ["TOLERANCE_DROPPED"])
        self.assertEqual(codes(wrap("fn twice(f: fn(Int) -> Int, n: Int) -> Int = f(f(n));\n"
                                    "fn outer(k: Int) -> Int {\n    fn addk(n: Int) -> Int = n + k;\n"
                                    "    return twice(addk, 1);\n}")), ["FUNCTION_VALUE_UNSUPPORTED"])

    def test_a_function_value_in_device_code(self):
        src = module(FUNCTIONS.split("record Step")[0] + "export const a = twice(doubled, 3 mm);")
        rc, text = _compile(src)
        self.assertEqual(rc, 0, text)  # host constants: worked out, not compiled
        self.assertIn("exist only on the host", _compile(module(
            "export fn twice(f: fn(Int) -> Int, n: Int) -> Int = f(f(n));"))[1])

    def test_a_while_loop_in_a_control_tick(self):
        src = wrap(TICK)
        self.assertEqual(codes(src), ["CONTROL_LOOP_UNBOUNDED"])


def _compile(src: str, *target: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "prog.dp"
        f.write_text(src, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["compile", str(f), *target, "--out", str(Path(tmp) / "build"), "--check"])
        return rc, out.getvalue()


BACKEND = module(FLOW + RECORDS.replace('name: Text; ', '').replace('name: "a", ', '') + """
export const a = sign(-3) + sign(4) + sign(0);
export const b = first_over([1 mm, 5 mm, 9 mm], 4 mm);
export const c = pick(false);
export const d = steps(27);
export const e = odd_sum(10);
export const g = skip_threes(20);
export const same = base == S(base, n: 3);
export const moved = base != S(base, at: P(x: 1 mm, y: 3 mm));
""")


class Backends(unittest.TestCase):
    @unittest.skipUnless(HAVE_CXX, "needs g++ or clang++")
    def test_cpp(self):
        rc, text = _compile(BACKEND)
        self.assertEqual(rc, 0, text)
        self.assertIn("values match Da Ponte", text)

    @unittest.skipUnless(HAVE_NODE, "needs node")
    def test_javascript(self):
        rc, text = _compile(BACKEND, "--target", "js")
        self.assertEqual(rc, 0, text)
        self.assertIn("values match Da Ponte", text)

    @unittest.skipUnless(HAVE_JAVA, "needs a JDK")
    def test_java(self):
        rc, text = _compile(BACKEND, "--target", "java")
        self.assertEqual(rc, 0, text)
        self.assertIn("values match Da Ponte", text)


# what the Python checker and evaluator say of each, the compiler written in Da Ponte must say to the letter
WRONG = [
    "fn f(x: Int) -> Int {\n    if x > 0 { return 1; }\n}",
    "fn f(x: Int) -> Int {\n    while x > 0 { return 1; }\n}",
    "fn f(x: Int) -> Int {\n    while true { if x > 0 { break; } }\n}",
    "fn f(x: Int) -> Int {\n    return 1;\n    const y = 2;\n    return y;\n}",
    "fn f(x: Int) -> Int {\n    var s = 0;\n    for i in 0..x { break; s = s + i; }\n    return s;\n}",
    "fn f(x: Int) -> Int {\n    if x > 0 { return 1; } else { return 2; }\n    return 3;\n}",
    "fn f(x: Int) -> Int {\n    continue;\n    return x;\n}",
    "fn f(x: Int) -> Int {\n    while x { }\n    return 1;\n}",
    "fn f(x: Int) -> Length {\n    if x > 0 { return 2 s; }\n    return 1 mm;\n}",
    "record L { xs: Array<Int>; }\nconst b = L(xs: [1]) == L(xs: [1]);",
    "record T { d: Length; }\nconst c = T(d: 1 mm ± 0.1 mm) == T(d: 1 mm);",
    "fn area(x: Length) -> Area = x * x;\nfn twice(f: fn(Length) -> Length, x: Length) -> Length = f(f(x));\n"
    "const a = twice(area, 3 mm);",
    "fn same<T>(x: T) -> T = x;\nfn twice(f: fn(Length) -> Length, x: Length) -> Length = f(f(x));\n"
    "const a = twice(same, 3 mm);",
    "fn f(g: fn(Length) -> Length) -> Length = g(x: 1 mm);",
    "fn f(g: fn(Length) -> Length) -> Length = g(1 mm, 2 mm);",
    "fn f(g: fn(Length) -> Length) -> Length = g(1 s);",
    "fn f(g: fn(Length) -> Length) -> Length = g(1 mm ± 0.1 mm);",
    "fn twice(f: fn(Int) -> Int, n: Int) -> Int = f(f(n));\nfn outer(k: Int) -> Int {\n"
    "    fn addk(n: Int) -> Int = n + k;\n    return twice(addk, 1);\n}",
    TICK,
]

RIGHT = [
    FLOW + "export const a = [sign(5), sign(-3), sign(0)];\nexport const b = first_over([1 mm, 5 mm, 9 mm], 4 mm);\n"
    "export const c = pick(true) + pick(false);\nexport const d = steps(27);\nexport const e = odd_sum(10);\n"
    "export const f = first_in([[1, 2], [3, 4]], 3);\nexport const g = skip_threes(20);",
    "const grid = [[1, 2], [3], [4]];\nexport const flat = [x * 2 for row in grid for x in row if x > 1];\n"
    "export const pairs = [i * 10 + j for i in 0..3 if i > 0 for j in 0..i];\n"
    "export const rows = [[x for x in row] for row in grid];",
    RECORDS + "export const same = base == S(base, n: 3);\nexport const moved = base != S(base, at: P(x: 1 mm, y: 3 mm));",
    FUNCTIONS + "export const a = twice(doubled, 3 mm);\nexport const c = pick(true)(5 mm);\n"
    "export const d = total([1 mm, 2 mm], doubled);\nexport const e = g(10 mm);\nexport const s = st.apply(1 mm);\n"
    "export const o = outer(7);",
    "module lib { export fn tripled(x: Int) -> Int = x * 3; export const thrice = tripled; }\nfn apply(f: fn(Int) -> Int, n: Int) -> Int = f(n);\n"
    "export const t = apply(lib.tripled, 4);\nconst h = lib.tripled;\nexport const u = h(5);\nexport const w = lib.thrice(6);",
]


class ByTheCompilerInDaPonte(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from daponte import native

        try:
            native.compiler()
        except native.NativeUnavailable as why:
            raise unittest.SkipTest(str(why))

    def _both(self, src: str, command: str):
        from daponte import native

        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "prog.dp"
            f.write_text(src, encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                main([command, str(f)])
            mine = native.check(f, str(f)) if command == "check" else native.evaluate(f, name=str(f))
            return (out.getvalue(), err.getvalue()), (mine.out, mine.errors)

    def test_mistakes_are_reported_the_same(self):
        for src in WRONG:
            with self.subTest(src):
                py, mine = self._both(wrap(src), "check")
                self.assertEqual(mine[1], py[1])

    def test_values_are_the_same(self):
        for src in RIGHT:
            with self.subTest(src[:40]):
                py, mine = self._both(wrap(src), "eval")
                self.assertEqual(mine[0], py[0])

    def test_device_code_is_the_same(self):
        # the C++ header, the Java class and the JavaScript module, byte for byte as the Python back ends write them
        import os

        from daponte import native

        for target in ("cpp", "java", "js"):
            with self.subTest(target), tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "prog.dp"
                f.write_text(BACKEND, encoding="utf-8")
                a, b = Path(tmp) / "py", Path(tmp) / "dp"
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(main(["compile", str(f), "--python", "--target", target, "--out", str(a)]), 0)
                    b.mkdir()
                    if target == "cpp":
                        native.device(f, b, shown=str(f))
                    elif target == "java":
                        self.assertEqual(native.java(f, str(b) + os.sep, "", str(f)), 0)
                    else:
                        self.assertEqual(native.js(f, str(b) + os.sep, str(f)), 0)
                want = {p.relative_to(a).as_posix(): p.read_bytes() for p in a.rglob("*") if p.is_file()}
                got = {p.relative_to(b).as_posix(): p.read_bytes() for p in b.rglob("*") if p.is_file()}
                self.assertEqual(sorted(got), sorted(want))
                for name in want:
                    self.assertEqual(got[name].decode("utf-8"), want[name].decode("utf-8"), name)


if __name__ == "__main__":
    unittest.main()
