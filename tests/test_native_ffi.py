"""C functions from Da Ponte (roadmap item 178j): an @native module's body-less functions are C functions, which a
native program calls. A system header, a local C header with its source, and a module with no header (prototypes
from the Da Ponte types) are built by the native compiler and run; Text crosses as UTF-8. Both evaluators, Python's and
the one written in Da Ponte, call the same functions from constants (each module built once into a shared library) with
the same values; the Python back end refuses them by name, and both checkers give the same diagnostics for @native
mistakes."""

import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src on the path)

from daponte.cpp_host import NotCompiled, compile_program
from daponte.driver import check_file, evaluate

HAVE_GXX = shutil.which("g++") is not None

SHIM_H = """#include <stdint.h>
#include <stdbool.h>
int64_t twice(int64_t x);
bool is_even(int64_t x);
const char* greet(const char* name);
"""
SHIM_C = """#include <stdio.h>
#include "shim.h"
int64_t twice(int64_t x) { return 2 * x; }
bool is_even(int64_t x) { return x % 2 == 0; }
const char* greet(const char* name) { static char buf[256]; snprintf(buf, sizeof buf, "hello, %s", name); return buf; }
"""
BARE_C = "double triple(double x) { return 3 * x; }\n"
TWO_C = "double add_one(double x) { return x + 1; }\n"
PROGRAM = """module prog {
    import std.io as io;

    @native(header: "<cmath>")
    module cm {
        export fn hypot(x: Scalar, y: Scalar) -> Scalar;
        export fn cbrt(x: Scalar) -> Scalar;
    }

    @native(header: "c/shim.h", sources: ["c/shim.c"])
    module shim {
        export fn twice(x: Int) -> Int;
        export fn is_even(x: Int) -> Bool;
        export fn greet(name: Text) -> Text;
        /// a Da Ponte function beside them
        export fn four(x: Int) -> Int = twice(twice(x));
    }

    @native(sources: ["c/bare.c", "c/two.c"])
    module bare {
        export fn triple(x: Scalar) -> Scalar;
        export fn add_one(x: Scalar) -> Scalar;
    }

    export fn main(args: Array<Text>) -> Int {
        io.print(text(cm.hypot(3, 4)) + " " + text(cm.cbrt(27.0)));
        io.print(text(shim.twice(21)) + " " + text(shim.four(5)) + " " + text(shim.is_even(7)));
        io.print(shim.greet("Da Ponte ✓"));
        io.print(text(bare.triple(1.5)) + " " + text(bare.add_one(1.5)));
        return 0;
    }
}
"""
MISTAKES = """module bad {
    @native(header: "nope.h", sources: "c/shim.c", libraries: ["m"])
    module c {
        export fn f(x: Length) -> Map<Text, Int>;
        export fn g<T>(x: T) -> Int;
    }
    @native(sources: ["c/shim.c"], free: 3)
    module d {
        export fn total(xs: Array<Scalar>) -> Scalar;
    }
    fn h(x: Scalar) -> Scalar;
}
"""


SHAPES_H = """#include <stddef.h>
int add_box(const double x, const double y, const int tag, int* ierr);
void bbox(const int dim, double* xmin, double* xmax, int* ierr);
void fuse(const int* a, const size_t a_n, const int* b, const size_t b_n, int** out, size_t* out_n, const int tag,
          int* ierr);
void scaled(const double* xs, const size_t n, const double k, double** out, size_t* out_n);
void name_of(const int tag, char** name, int* ierr);
double total(const double* xs, const size_t n);
void* make(int k);
int get(void* h);
void lib_free(void* p);
int freed(void);
"""
SHAPES_C = """#include <stdlib.h>
#include <stdio.h>
#include "shapes.h"
static int released = 0;
void lib_free(void* p) { released++; free(p); }
int freed(void) { return released; }
int add_box(const double x, const double y, const int tag, int* ierr) { *ierr = 0; return tag + (int)(x + y); }
void bbox(const int dim, double* xmin, double* xmax, int* ierr) { *xmin = -dim; *xmax = dim * 1.5; *ierr = 7; }
void fuse(const int* a, const size_t a_n, const int* b, const size_t b_n, int** out, size_t* out_n, const int tag,
          int* ierr) {
    *out_n = a_n + b_n; *out = malloc(sizeof(int) * (*out_n));
    for (size_t i = 0; i < a_n; i++) (*out)[i] = a[i];
    for (size_t i = 0; i < b_n; i++) (*out)[a_n + i] = b[i] * tag;
    *ierr = 0;
}
void scaled(const double* xs, const size_t n, const double k, double** out, size_t* out_n) {
    *out_n = n; *out = malloc(sizeof(double) * n); for (size_t i = 0; i < n; i++) (*out)[i] = xs[i] * k;
}
void name_of(const int tag, char** name, int* ierr) { *name = malloc(32); snprintf(*name, 32, "entity %d", tag); *ierr = 0; }
double total(const double* xs, const size_t n) { double s = 0; for (size_t i = 0; i < n; i++) s += xs[i]; return s; }
static int store[4];
void* make(int k) { store[0] = k; return store; }
int get(void* h) { return ((int*)h)[0]; }
"""
SHAPES = """module shaped {
    import std.io as io;

    @native(header: "c/shapes.h", sources: ["c/shapes.c"], free: "lib_free")
    module shapes {
        export record Added { tag: Int; ierr: Int; }
        export record Box { lo: Scalar; hi: Scalar; ierr: Int; }
        export record Fused { tags: Array<Int>; ierr: Int; }
        export record Named { name: Text; ierr: Int; }
        export fn add_box(x: Scalar, y: Scalar, tag: Int) -> Added;
        export fn bbox(dim: Int) -> Box;
        export fn fuse(a: Array<Int>, b: Array<Int>, tag: Int) -> Fused;
        export fn scaled(xs: Array<Scalar>, k: Scalar) -> Array<Scalar>;
        export fn name_of(tag: Int) -> Named;
        export fn total(xs: Array<Scalar>) -> Scalar;
        export fn make(k: Int) -> Int;
        export fn get(h: Int) -> Int;
        export fn freed() -> Int;
    }

    fn words(xs: Array<Text>) -> Text = join(xs, " ");

    export const a = words([text(shapes.add_box(1.5, 2.0, 10).tag), text(shapes.add_box(1.5, 2.0, 10).ierr)]);
    export const b = words([text(shapes.bbox(2).lo), text(shapes.bbox(2).hi), text(shapes.bbox(2).ierr)]);
    export const c = words([text(x) for x in shapes.fuse([1, 2], [3], 5).tags]);
    export const d = words([text(x) for x in shapes.scaled([1.0, 2.0], 0.5)]);
    export const e = shapes.name_of(4).name + " " + text(shapes.total([1.5, 2.5]));
    export const f = text(shapes.get(shapes.make(9))) + " " + text(len(shapes.fuse([1], [2], 1).tags)) + " " + text(shapes.freed() > 0);

    export fn main(args: Array<Text>) -> Int {
        for line in [a, b, c, d, e, f] { io.print(line); }
        return 0;
    }
}
"""
SHAPES_OUT = ["13 0", "-2 3 7", "1 2 15", "0.5 1", "entity 4 4", "9 2 true"]


def cli_run(argv: list) -> tuple:
    """What `daponte ARGV` exits with and writes on stdout and stderr."""
    from daponte.cli import main

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def folder_with(tmp: str, name: str, source: str) -> Path:
    d = Path(tmp)
    (d / "c").mkdir(exist_ok=True)
    for f, text in (("shim.h", SHIM_H), ("shim.c", SHIM_C), ("bare.c", BARE_C), ("two.c", TWO_C),
                    ("shapes.h", SHAPES_H), ("shapes.c", SHAPES_C)):
        (d / "c" / f).write_text(text, encoding="utf-8")
    src = d / name
    src.write_text(source, encoding="utf-8")
    return src


class Checked(unittest.TestCase):
    def test_mistakes_are_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            codes = check_file(folder_with(tmp, "bad.dp", MISTAKES)).diags.codes()
        self.assertEqual(sorted(codes), sorted(["ASSET_NOT_FOUND", "NATIVE_ARG_INVALID", "NATIVE_TYPE_UNSUPPORTED",
                                                "NATIVE_TYPE_UNSUPPORTED", "NATIVE_TYPE_UNSUPPORTED",
                                                "NATIVE_ARG_INVALID", "NATIVE_TYPE_UNSUPPORTED",
                                                "FUNCTION_BODY_MISSING"]))

    def test_the_python_back_end_refuses_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(NotCompiled) as ctx:
                compile_program(check_file(folder_with(tmp, "p2.dp", PROGRAM)))
            self.assertIn("is a C function of an @native module", str(ctx.exception))


@unittest.skipUnless(HAVE_GXX, "needs g++")
class Native(unittest.TestCase):
    def test_a_program_calls_c(self):
        from daponte import native

        with tempfile.TemporaryDirectory() as tmp:
            exe = native.build(folder_with(tmp, "prog.dp", PROGRAM), Path(tmp) / "out", "prog")
            run = subprocess.run([str(exe)], capture_output=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.decode("utf-8").splitlines(),
                         ["5 3", "42 20 false", "hello, Da Ponte ✓", "4.5 2.5"])

    def test_constants_call_c_as_the_program_does(self):
        """The evaluator builds each module's C code into a library and calls it: the same values and text."""
        consts = ("export const a = text(cm.hypot(3, 4)) + \" \" + text(cm.cbrt(27.0));\n"
                  "    export const b = text(shim.twice(21)) + \" \" + text(shim.four(5)) + \" \" + text(shim.is_even(7));\n"
                  "    export const c = shim.greet(\"Da Ponte ✓\");\n"
                  "    export const d = text(bare.triple(1.5)) + \" \" + text(bare.add_one(1.5));\n"
                  "    export fn main")
        with tempfile.TemporaryDirectory() as tmp:
            r = check_file(folder_with(tmp, "prog.dp", PROGRAM.replace("export fn main", consts)))
            self.assertTrue(r.ok, [d.render() for d in r.diags])
            values = evaluate(r).values
            self.assertFalse(r.diags.has_errors, [d.render() for d in r.diags])
        got = {s.name: v for s, v in values}
        self.assertEqual([got[k] for k in "abcd"], ["5 3", "42 20 false", "hello, Da Ponte ✓", "4.5 2.5"])

    def test_arrays_outputs_and_handles(self):
        """With the header beside the source, the C function's own types say what crosses: arrays as a pointer and
        a count, what it writes through its pointers as the fields of a record, a handle as an Int."""
        with tempfile.TemporaryDirectory() as tmp:
            r = check_file(folder_with(tmp, "shaped.dp", SHAPES))
            self.assertTrue(r.ok, [d.render() for d in r.diags])
            values = evaluate(r).values
            self.assertFalse(r.diags.has_errors, [d.render() for d in r.diags])
        got = {s.name: v for s, v in values}
        self.assertEqual([got[k] for k in "abcdef"], SHAPES_OUT)

    def test_a_program_with_arrays_and_outputs(self):
        from daponte import native

        with tempfile.TemporaryDirectory() as tmp:
            exe = native.build(folder_with(tmp, "shaped.dp", SHAPES), Path(tmp) / "out", "shaped")
            run = subprocess.run([str(exe)], capture_output=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.decode("utf-8").splitlines(), SHAPES_OUT)

    def test_a_build_failure_is_named(self):
        broken = "double triple(double x) { return 3 * ; }\n"
        with tempfile.TemporaryDirectory() as tmp:
            src = folder_with(tmp, "prog.dp", PROGRAM.replace("export fn main", "export const t = bare.triple(2.0);\n"
                                                               "    export fn main"))
            (Path(tmp) / "c" / "bare.c").write_text(broken, encoding="utf-8")
            r = check_file(src)
            evaluate(r)
        self.assertIn("NATIVE_BUILD_FAILED", r.diags.codes())

    def test_the_evaluator_in_daponte_calls_c_as_python_does(self):
        """The evaluator written in Da Ponte builds each module's C code into a library of its own (text in, text
        out: cffi.dp) and calls it through io.call_library: the same values, to the last digit, as Python's."""
        from daponte import native

        consts = ("export const a = text(cm.hypot(3, 4)) + \" \" + text(cm.cbrt(27.0));\n"
                  "    export const b = text(shim.twice(21)) + \" \" + text(shim.four(5)) + \" \" + text(shim.is_even(7));\n"
                  "    export const c = shim.greet(\"Da Ponte ✓\");\n"
                  "    export const d = text(bare.triple(1.5)) + \" \" + text(bare.add_one(0.1));\n"
                  "    export fn main")
        with tempfile.TemporaryDirectory() as tmp:
            for name, source in (("prog.dp", PROGRAM.replace("export fn main", consts)), ("shaped.dp", SHAPES)):
                with self.subTest(name):
                    src = folder_with(tmp, name, source)
                    python = cli_run(["eval", "--python", str(src)])
                    got = native.evaluate(src)
                    self.assertEqual(python[0], 0, python[2])
                    self.assertEqual((got.code, got.out), (0, python[1]), got.errors)

    def test_a_build_failure_is_named_by_the_evaluator_in_daponte(self):
        from daponte import native

        broken = "double triple(double x) { return 3 * ; }\n"
        with tempfile.TemporaryDirectory() as tmp:
            src = folder_with(tmp, "prog.dp", PROGRAM.replace("export fn main", "export const t = bare.triple(2.0);\n"
                                                               "    export fn main"))
            (Path(tmp) / "c" / "bare.c").write_text(broken, encoding="utf-8")
            got = native.evaluate(src)
        self.assertEqual(got.code, 1, got.out)
        self.assertIn("NATIVE_BUILD_FAILED", got.errors)
        self.assertIn("C function triple cannot be called: g++ could not build its C code", got.errors)

    def test_the_daponte_checker_agrees(self):
        from daponte import native

        with tempfile.TemporaryDirectory() as tmp:
            src = folder_with(tmp, "bad.dp", MISTAKES)
            r = check_file(src)
            python = [f"{d.code} {d.span.start} {d.span.end} {d.message}" for d in r.diags.items]
            with self.assertRaises(native.NotCompiled) as ctx:
                native.build(src, Path(tmp) / "out", "bad")
        self.assertEqual(sorted(ctx.exception.lines), sorted(python))


if __name__ == "__main__":
    unittest.main()
