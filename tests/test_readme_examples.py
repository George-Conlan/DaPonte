"""The Da Ponte programs in README.md check, and the one that teaches the syntax passes its tests."""

import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main
from daponte.driver import check_text
from daponte.fmt import format_source

ROOT = Path(__file__).resolve().parents[1]


def programs() -> list[str]:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    return [b for b in re.findall(r"```daponte\n(.*?)```", text, re.S) if b.lstrip().startswith("module")]


class ReadmePrograms(unittest.TestCase):
    def test_every_program_checks(self):
        found = programs()
        self.assertGreaterEqual(len(found), 2)
        for src in found:
            with self.subTest(module=src.split("{", 1)[0].strip()):
                r = check_text(src)
                self.assertTrue(r.ok, [d.message for d in r.diags])

    def test_the_syntax_example_passes_its_tests(self):
        src = next(b for b in programs() if b.startswith("module shelf"))
        self.assertEqual(format_source(src), src)  # written as `daponte fmt` lays it out
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "shelf.dp"
            f.write_text(src, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["test", str(f), "-v", "--python"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("3 tests: 3 passed, 0 failed, 0 unknown", out.getvalue())
        self.assertNotIn("overloaded", out.getvalue())  # a passing test.expect keeps its reason to itself


if __name__ == "__main__":
    unittest.main()
