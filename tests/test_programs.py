"""Programs (roadmap item 178c): `std.io` for files and the console, `daponte run prog.dp args` calling main, calls
made as statements, maps that grow with put and remove, and lists and maps grown in place when nothing else holds
them, without changing what any value means."""

import contextlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate

from daponte.cli import main


def run(body: str) -> dict:
    r = check_text("module t {\n" + body + "\n}")
    assert r.ok, [d.render() for d in r.diags.items]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags.items]
    return {s.qualified.split(".")[-1]: v for s, v in ev.values}


def run_program(src: str, *args: str, cwd: str | None = None) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "prog.dp"
        f.write_text(src, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        here = os.getcwd()
        os.chdir(cwd or tmp)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = main(["run", str(f), *args])
        finally:
            os.chdir(here)
        return rc, out.getvalue(), err.getvalue()


def ints(v) -> list:
    return [x.n for x in v]


class Programs(unittest.TestCase):
    def test_main_gets_the_arguments_and_gives_the_exit_code(self):
        rc, out, _ = run_program('''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        for a in args { io.print("arg: " + a); }
        return len(args);
    }
}''', "one", "two words")
        self.assertEqual(out, "arg: one\narg: two words\n")
        self.assertEqual(rc, 2)

    @unittest.skipUnless(__import__("shutil").which("g++"), "needs g++")
    def test_daponte_run_builds_the_program_natively(self):
        """By default `daponte run` builds the program with the native compiler (item 178m), once per version of its
        sources, and runs it; --python runs it in the Python evaluator. Both print the same and give the same code."""
        import subprocess
        import sys

        src = '''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        for a in args { io.print("arg: " + a); }
        return len(args) + 40;
    }
}'''
        env = {k: v for k, v in os.environ.items() if k != "DAPONTE_RUN"}
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "prog.dp"
            f.write_text(src, encoding="utf-8")
            got = []
            for extra in ([], ["--python"]):
                p = subprocess.run([sys.executable, "-m", "daponte", "run", *extra, str(f), "one", "two words"],
                                   capture_output=True, text=True, env=env)
                got.append((p.returncode, p.stdout.replace("\r\n", "\n")))
        self.assertEqual(got[0], (42, "arg: one\narg: two words\n"))
        self.assertEqual(got[0], got[1])

    @unittest.skipUnless(__import__("shutil").which("g++"), "needs g++")
    def test_the_time_now_in_utc(self):
        """io.utc_now() is the time now in UTC, ISO 8601 to the second, in the native program and in Python."""
        import datetime
        import subprocess
        import sys

        src = '''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        io.print(io.utc_now());
        return 0;
    }
}'''
        env = {k: v for k, v in os.environ.items() if k != "DAPONTE_RUN"}
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "clock.dp"
            f.write_text(src, encoding="utf-8")
            for extra in ([], ["--python"]):
                p = subprocess.run([sys.executable, "-m", "daponte", "run", *extra, str(f)], capture_output=True, text=True, env=env)
                said = p.stdout.strip()
                self.assertRegex(said, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$", extra)
                when = datetime.datetime.fromisoformat(said)
                self.assertLess(abs((datetime.datetime.now(datetime.timezone.utc) - when).total_seconds()), 600, extra)
        self.assertEqual(codes('module t { import std.io as io; export const t = io.utc_now(); }'), ["IO_OUTSIDE_PROGRAM"])

    @unittest.skipUnless(__import__("shutil").which("g++"), "needs g++")
    def test_the_working_folder(self):
        """io.working_folder() is the folder the program was started in, in the native program and in Python."""
        import subprocess
        import sys

        src = '''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        io.print(io.working_folder());
        return 0;
    }
}'''
        env = {k: v for k, v in os.environ.items() if k != "DAPONTE_RUN"}
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "here.dp"
            f.write_text(src, encoding="utf-8")
            for extra in ([], ["--python"]):
                p = subprocess.run([sys.executable, "-m", "daponte", "run", *extra, "here.dp"], capture_output=True,
                                   text=True, env=env, cwd=tmp)
                self.assertEqual(Path(p.stdout.strip()).resolve(), Path(tmp).resolve(), (extra, p.stderr))

    @unittest.skipUnless(__import__("shutil").which("g++"), "needs g++")
    def test_the_program_folder(self):
        """io.program_folder() is the folder the running program is in: its executable's natively (so a program finds
        the files shipped beside it), its source's under the Python evaluator."""
        import subprocess
        import sys

        src = '''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        io.print(io.program_folder());
        return 0;
    }
}'''
        env = {k: v for k, v in os.environ.items() if k != "DAPONTE_RUN"}
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as elsewhere:
            f = Path(tmp) / "where.dp"
            f.write_text(src, encoding="utf-8")
            p = subprocess.run([sys.executable, "-m", "daponte", "run", "--python", str(f)], capture_output=True,
                               text=True, env=env, cwd=elsewhere)
            self.assertEqual(Path(p.stdout.strip()).resolve(), Path(tmp).resolve(), p.stderr)
            p = subprocess.run([sys.executable, "-m", "daponte", "run", str(f)], capture_output=True, text=True, env=env,
                               cwd=elsewhere)
            folder = Path(p.stdout.strip())
            self.assertTrue(folder.is_absolute(), p.stdout + p.stderr)
            self.assertTrue(any(x.stem == "where" and x.suffix in ("", ".exe") for x in folder.iterdir()), p.stdout + p.stderr)

    def test_the_standard_input_and_output_as_a_stream(self):
        """io.read_line, io.read_input and io.write: a header line, then a counted UTF-8 body, echoed back framed as it
        came (CR LF kept, no line end added), natively and in Python; err at the end of the input."""
        import subprocess
        import sys

        src = '''module p {
    import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        const head = match io.read_line() { ok(t) => t, err(e) => "none" };
        const n = match parse_int(trim(slice(head, 15, len(head)))) { some(k) => k, none => 0 };
        const blank = match io.read_line() { ok(t) => t, err(e) => "none" };
        const body = match io.read_input(n) { ok(t) => t, err(e) => "short" };
        const after = match io.read_line() { ok(t) => "more", err(e) => e };
        const w = io.write("got " + text(len(body)) + " " + body + char(13) + "\\n" + after + "|" + blank + "|");
        return 0;
    }
}'''
        body = "é→ok".encode("utf-8")
        data = b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
        env = {k: v for k, v in os.environ.items() if k != "DAPONTE_RUN"}
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "stream.dp"
            f.write_text(src, encoding="utf-8")
            for extra in ([], ["--python"]):
                p = subprocess.run([sys.executable, "-m", "daponte", "run", *extra, str(f)], input=data, capture_output=True, env=env)
                self.assertEqual(p.stdout, "got 4 é→ok\r\nthe end of the input||".encode("utf-8"), (extra, p.stderr))
        self.assertEqual(codes('module t { import std.io as io; export const t = io.read_line(); }'), ["IO_OUTSIDE_PROGRAM"])

    def test_files_written_read_and_listed(self):
        with tempfile.TemporaryDirectory() as work:
            rc, out, err = run_program('''module p {
    import std.io as io;
    fn report(r: Result<Text, Text>) -> Text = match r { ok(t) => "ok: " + t, err(why) => "err" };
    export fn main(args: Array<Text>) -> Int {
        const written = io.write_text("a.txt", "line one\\nline two");
        const back = report(io.read_text("a.txt"));
        io.print(back);
        io.print(report(io.read_text("missing.txt")));
        const names = match io.list(".") { ok(xs) => join(xs, ","), err(_) => "?" };
        io.print(names);
        io.print_error("done");
        return if io.exists("a.txt") && !io.exists("b.txt") { 0 } else { 3 };
    }
}''', cwd=work)
            self.assertEqual(rc, 0, err)
            self.assertEqual(out, "ok: line one\nline two\nerr\na.txt\n")
            self.assertEqual(err, "done\n")
            self.assertEqual(Path(work, "a.txt").read_text(encoding="utf-8"), "line one\nline two")

    def test_a_program_needs_main(self):
        rc, _, err = run_program("module p { export fn start(args: Array<Text>) -> Int = 0; }")
        self.assertEqual(rc, 1)
        self.assertIn("PROGRAM_NO_MAIN", err)
        rc, _, err = run_program("module p { export fn main(n: Int) -> Int = 0; }")
        self.assertIn("PROGRAM_NO_MAIN", err)

    def test_a_failure_in_the_program_is_reported(self):
        rc, _, err = run_program('module p { export fn main(args: Array<Text>) -> Int = code(args[0]); }', "xy")
        self.assertEqual(rc, 1)
        self.assertIn("TEXT_INVALID", err)


class OnlyInPrograms(unittest.TestCase):
    def test_not_in_a_constant(self):
        self.assertIn("IO_OUTSIDE_PROGRAM", codes('module t { import std.io as io; '
                                                  'export const t = io.exists("x"); }'))

    def test_not_while_a_design_is_evaluated(self):
        r = check_text('module t { import std.io as io; fn peek() -> Bool = io.exists("x"); '
                       'export const seen = peek(); }')
        assert r.ok, [d.render() for d in r.diags.items]
        evaluate(r)
        self.assertIn("IO_OUTSIDE_PROGRAM", r.diags.codes())

    def test_a_dropped_result_is_an_error(self):
        self.assertIn("RESULT_UNUSED", codes('module t { import std.io as io; fn f() -> Int { '
                                             'io.write_text("a", "b"); return 0; } }'))
        self.assertEqual(codes('module t { import std.io as io; fn f() -> Int { io.print("b"); return 0; } }'), [])

    def test_a_statement_must_be_a_call(self):
        self.assertIn("SYNTAX_ERROR", codes("module t { fn f() -> Int { 1 + 2; return 0; } }")
                      + codes("module t { fn f() -> Int { x; return 0; } }"))


class Maps(unittest.TestCase):
    def test_put_and_remove_give_new_maps(self):
        v = run('''
    export const a: Map<Text, Int> = ["x": 1];
    export const b = put(a, "y", 2);
    export const c = put(b, "x", 10);
    export const d = remove(c, "y");
    export const sizes = [len(a), len(b), len(c), len(d)];
    export const x_in_c = get(c, "x");
''')
        self.assertEqual(ints(v["sizes"]), [1, 2, 2, 1])
        self.assertEqual(v["x_in_c"].value.n, 10)
        self.assertEqual(v["a"].entries[("text", "x")][1].n, 1)  # a is unchanged

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes('module t { export const a: Map<Text, Int> = ["x": 1]; '
                                             'export const b = put(a, 1, 2); }'))
        self.assertIn("TYPE_MISMATCH", codes('module t { export const a: Map<Text, Int> = ["x": 1]; '
                                             'export const b = put(a, "y", "z"); }'))
        self.assertIn("TYPE_MISMATCH", codes('module t { export const b = put([1], 0, 2); }'))


class GrowingInPlace(unittest.TestCase):
    def test_values_keep_their_meaning(self):
        # every alias still sees the value it had: a copy is made whenever anything else holds the value
        v = run('''
    export fn build(seed: Array<Int>) -> Array<Array<Int>> {
        var xs = seed;
        const before = xs;
        xs = xs + [1];
        const middle = xs;
        xs = xs + [2];
        return [seed, before, middle, xs];
    }
    export const out = build([0]);
    export fn table() -> Array<Map<Text, Int>> {
        var m: Map<Text, Int> = [:];
        m = put(m, "a", 1);
        const kept = m;
        m = put(m, "b", 2);
        m = remove(m, "a");
        return [kept, m];
    }
    export const maps = table();
''')
        self.assertEqual([ints(x) for x in v["out"]], [[0], [0], [0, 1], [0, 1, 2]])
        self.assertEqual([sorted(k for k, _ in m.entries.values()) for m in v["maps"]], [["a"], ["b"]])

    def test_a_long_list_grows_in_linear_time(self):
        def timed(n: int) -> float:
            r = check_text(f'''module t {{
    export fn count(n: Int) -> Int {{
        var xs: Array<Int> = [];
        for i in 0..n {{ xs = xs + [i]; }}
        return len(xs);
    }}
    export const c = count({n});
}}''')
            assert r.ok
            t0 = time.perf_counter()
            ev = evaluate(r)
            dt = time.perf_counter() - t0
            assert ev.ok and dict((s.name, x) for s, x in ev.values)["c"].n == n
            return dt

        small = min(timed(40000) for _ in range(3))  # the best of three: a busy machine only slows a run down
        big = min(timed(160000) for _ in range(3))
        self.assertLess(big, small * 9)  # four times the items: about four times the time; growing by copying is sixteen


if __name__ == "__main__":
    unittest.main()
