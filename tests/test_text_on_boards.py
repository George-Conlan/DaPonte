"""Text on boards (roadmap item 172): in device code a Text is the number of a message, the same text always the same
number, so a controller can report "joint jammed" while the board holds only 1; the header lists the numbers and
their words in comments, `daponte compile` writes them as <name>.messages.json for the host, and the compiled code
computes the same answers as Da Ponte (a text comparison included). Joining texts stays on the host, by name."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main

HAVE_CXX = shutil.which("g++") or shutil.which("clang++")

SRC = """module p {
    export record Step { command: Angle; why: Text; }
    export fn decide(error: Angle) -> Step =
        if error > 10 deg { Step(command: 10 deg, why: "joint jammed") } else { Step(command: error, why: "ok") };
    export fn jammed(s: Step) -> Bool = s.why == "joint jammed";
    export const a = jammed(decide(30 deg));
    export const b = jammed(decide(2 deg));
    export fn joined(s: Step) -> Text = s.why + "!";
}
"""


def compile_(src: str, check: bool):
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "prog.dp"
        f.write_text(src, encoding="utf-8")
        out = io.StringIO()
        args = ["compile", str(f), "--out", str(Path(tmp) / "build")] + (["--check"] if check else [])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(args)
        build = Path(tmp) / "build"
        header = (build / "prog.hpp").read_text(encoding="utf-8")
        table = json.loads((build / "prog.messages.json").read_text(encoding="utf-8"))
        return rc, out.getvalue(), header, table


class Messages(unittest.TestCase):
    def test_numbers_and_table(self):
        rc, text, header, table = compile_(SRC, check=False)
        self.assertEqual(rc, 0, text)
        self.assertEqual(table, {"1": "joint jammed", "2": "ok"})  # each text once, the same number everywhere
        self.assertIn("uint16_t why;", header)
        self.assertIn('UINT16_C(1) /* "joint jammed" */', header)
        self.assertIn('//   1: "joint jammed"', header)
        self.assertIn("joining text runs on the host", text)

    @unittest.skipUnless(HAVE_CXX, "needs g++ or clang++")
    def test_same_answers(self):
        rc, text, _, _ = compile_(SRC, check=True)
        self.assertEqual(rc, 0, text)
        self.assertIn("values match Da Ponte", text)


if __name__ == "__main__":
    unittest.main()
