"""Running another program (item 178i): `io.run(program, args:, input:, limit:)` gives its exit status, output and
errors, or an `err` when it cannot be started or runs past its limit (then it is stopped, with what it started).
Each program here runs by `veyra run` and as the native program, with the same output; and the checker holds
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
        io.print(shown(io.run("no_such_program_veyra", args: [])));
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
        self.assertIn("err no_such_program_veyra: cannot be started", py[1])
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


class Checks(unittest.TestCase):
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
