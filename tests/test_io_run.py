"""Running another program (item 178i): `io.run(program, args:, input:, limit:)` gives its exit status, output and
errors, or an `err` when it cannot be started or runs past its limit (then it is stopped, with what it started).
Each program here runs by `daponte run` and as the native program, with the same output; and the checker holds
io.run to programs, as it does every std.io call."""

import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

from helpers import codes
from test_host_cpp import both

HAVE_GXX = shutil.which("g++") is not None

CHILD = r'''import sys, subprocess, time
mode = sys.argv[1]
if mode == "echo":
    sys.stdout.write("|".join(sys.argv[2:]) + "\n" + sys.stdin.read().upper())
    sys.stderr.buffer.write("warned ±\n".encode("utf-8"))  # UTF-8, whatever the console code page is
    sys.exit(3)
if mode == "where":
    import os
    sys.stdout.write(os.path.basename(os.getcwd()))
    sys.exit(0)
if mode == "nap":  # a second's work, then its argument back
    time.sleep(1.0)
    sys.stdout.write("done " + sys.argv[2])
    sys.exit(int(sys.argv[3]) if len(sys.argv) > 3 else 0)
if mode == "hang":
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # a child that outlives it
    time.sleep(60)
'''

PROGRAM = '''module p { import std.io as io;
    fn shown(r: Result<ProgramRun, Text>) -> Text = match r {
        ok(x) => "status " + text(x.status) + " out [" + x.output + "] errors [" + x.errors + "]",
        err(why) => "err " + why,
    };
    export fn main(args: Array<Text>) -> Int {
        io.print(shown(io.run(args[0], args: [args[1], "echo", "two words", "q\\"uote", "back\\\\slash\\\\"],
                              input: "hello" + char(10) + "world")));
        io.print(shown(io.run("no_such_program_daponte", args: [])));
        io.print(shown(io.run(args[0], args: [args[1], "hang"], limit: 1.5 s)));
        return 0;
    }
}
'''


@unittest.skipUnless(HAVE_GXX, "needs g++")
class BothWays(unittest.TestCase):
    def test_a_program_run_both_ways(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            child = Path(d) / "child.py"
            child.write_text(CHILD, encoding="utf-8")
            t = time.time()
            py, native = both(PROGRAM, sys.executable, str(child))
            self.assertLess(time.time() - t, 60)  # each hang stopped at its limit, not waited out
        self.assertEqual(py, native)
        lines = py[1].replace("\r", "").split("\n")  # the child writes Windows line ends as it likes
        self.assertEqual(lines[0], 'status 3 out [two words|q"uote|back\\slash\\')  # the words as given
        self.assertEqual(lines[1], "HELLO")
        self.assertEqual(lines[2], "WORLD] errors [warned ±")
        self.assertIn("err no_such_program_daponte: cannot be started", py[1])
        self.assertIn(": did not finish within its time limit, and was stopped", py[1])

    def test_a_program_run_in_a_folder(self):
        """folder: is the folder the program runs in (its working folder)."""
        program = '''module p { import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        const r = io.run(args[0], args: [args[1], "where"], folder: args[2]);
        io.print(match r { ok(x) => "in " + x.output, err(why) => "err " + why });
        const gone = io.run(args[0], args: [args[1], "where"], folder: args[2] + "_not_there");
        io.print(match gone { ok(x) => "in " + x.output, err(why) => "err " + why });
        return 0;
    }
}
'''
        with tempfile.TemporaryDirectory() as d:
            child = Path(d) / "child.py"
            child.write_text(CHILD, encoding="utf-8")
            inside = Path(d) / "inside_here"
            inside.mkdir()
            py, native = both(program, sys.executable, str(child), str(inside))
        self.assertEqual(py, native)
        self.assertIn("in inside_here", py[1])
        self.assertIn("cannot be started", py[1])


EACH = '''module p { import std.io as io;
    fn shown(r: Result<ProgramRun, Text>) -> Text = match r {
        ok(x) => "status " + text(x.status) + " [" + x.output + "]",
        err(why) => "err " + why,
    };
    export fn main(args: Array<Text>) -> Int {
        const runs = [[args[1], "nap", "a"], [args[1], "nap", "b", "2"], [args[1], "nap", "c"], [args[1], "nap", "d"]];
        const got = io.run_each(args[0], runs: runs, limit: 30 s, jobs: 4);
        for r in got { io.print(shown(r)); }
        const gone = io.run_each("no_such_program_daponte", runs: [["x"], ["y"]], jobs: 2);
        for r in gone { io.print(shown(r)); }
        const none_given: Array<Array<Text>> = [];
        io.print(text(len(io.run_each(args[0], runs: none_given, jobs: 3))));
        return 0;
    }
}
'''


@unittest.skipUnless(HAVE_GXX, "needs g++")
class Each(unittest.TestCase):
    def test_runs_side_by_side_in_order(self):
        """io.run_each runs one program once for each list of arguments, at most `jobs` at a time: four one-second
        runs at four at once take about a second, not four, and come back in the lists' order, each as io.run
        gives it (a status other than 0, a program that cannot be started), the same by `daponte run` and natively."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            child = Path(d) / "child.py"
            child.write_text(CHILD, encoding="utf-8")
            t = time.time()
            py, native = both(EACH, sys.executable, str(child))
            took = time.time() - t
        self.assertEqual(py, native)
        lines = py[1].replace("\r", "").strip().split("\n")
        self.assertEqual(lines, ["status 0 [done a]", "status 2 [done b]", "status 0 [done c]", "status 0 [done d]",
                                 "err no_such_program_daponte: cannot be started",
                                 "err no_such_program_daponte: cannot be started", "0"])
        self.assertLess(took, 40)  # both ways, with a native build: serial naps alone would add 8 s


SLEEP = '''module p { import std.io as io;
    export fn main(args: Array<Text>) -> Int {
        const w = io.sleep(1.2 s);
        const z = io.sleep(0 s);
        io.print("slept " + text(w + z));
        return 0;
    }
}
'''


@unittest.skipUnless(HAVE_GXX, "needs g++")
class Sleep(unittest.TestCase):
    def test_sleep_waits_both_ways(self):
        """io.sleep waits the time it is given (a watch loop's pause), by `daponte run` and natively alike."""
        t = time.time()
        py, native = both(SLEEP)
        self.assertEqual(py, native)
        self.assertIn("slept 0", py[1])
        self.assertGreater(time.time() - t, 2.3)  # 1.2 s each way at the least

    def test_a_negative_sleep_fails_both_ways(self):
        """io.sleep of a negative time stops the program with IO_FAILED, by `daponte run` and natively alike."""
        py, native = both(SLEEP.replace("io.sleep(1.2 s)", "io.sleep(-1 s)"))
        for side in (py, native):
            self.assertNotEqual(side[0], 0)
            self.assertEqual(side[2], "IO_FAILED")


class Checks(unittest.TestCase):
    def test_runs_are_lists_of_text(self):
        self.assertIn("TYPE_MISMATCH", codes('module t { import std.io as io;\n'
                                             '    export fn main(args: Array<Text>) -> Int {\n'
                                             '        const r = io.run_each("x", runs: ["a", "b"]);\n        return 0;\n    }\n}'))

    def test_only_in_a_program(self):
        self.assertIn("IO_OUTSIDE_PROGRAM", codes('module t { import std.io as io; export const r = io.run("x"); }'))

    def test_args_are_text(self):
        self.assertIn("TYPE_MISMATCH", codes('module t { import std.io as io;\n'
                                             '    export fn main(args: Array<Text>) -> Int {\n'
                                             '        const r = io.run("x", args: [1, 2]);\n        return 0;\n    }\n}'))

    def test_members(self):
        self.assertIn("MEMBER_UNDEFINED", codes('module t { import std.io as io;\n'
                                                '    export fn main(args: Array<Text>) -> Int {\n'
                                                '        const n = match io.run("x") { ok(r) => r.code, err(_) => 0 };\n'
                                                '        return n;\n    }\n}'))


if __name__ == "__main__":
    unittest.main()
