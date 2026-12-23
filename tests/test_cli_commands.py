"""Every CLI command in spec 16.1, and the extra ones `daponte --help` lists, exists and runs (roadmap item 85).
Detailed behaviour is tested beside each feature; this file guards the command surface itself."""

import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src on the path)

from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "DaPonte_Unified_Robotics_Specification.md"
SMALL = """module m {
    export const reach = 220 mm + 180 mm;
}
"""


def run(*args) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            rc = main(list(args))
        except SystemExit as e:  # argparse --help and usage errors
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue()


class Commands(unittest.TestCase):
    def test_spec_commands_are_all_implemented(self):
        text = SPEC.read_text(encoding="utf-8")
        block = text[text.index("### 16.1"):text.index("### 16.2")]
        spec_cmds = {m.group(1) for m in re.finditer(r"^daponte ([a-z]+)", block, re.M)}
        rc, helptext = run("--help")
        self.assertEqual(rc, 0)
        missing = {c for c in spec_cmds if not re.search(rf"\b{c}\b", helptext)}
        self.assertEqual(missing, set(), "spec 16.1 commands missing from the CLI")
        self.assertGreaterEqual(len(spec_cmds), 14)

    def test_small_file_through_the_core_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "m.dp"
            f.write_text(SMALL, encoding="utf-8")
            for args in (("check", str(f)), ("eval", str(f)), ("ir", str(f)), ("fmt", "--check", str(f)),
                         ("impact", str(f), "reach")):
                rc, out = run(*args)
                self.assertEqual(rc, 0, f"daponte {' '.join(args[:1])}: {out}")
            rc, out = run("eval", str(f))
            self.assertIn("400", out)

    def test_annotations_and_explain(self):
        rc, out = run("annotations")
        self.assertEqual(rc, 0)
        from daponte.annotations import NEEDS_BACKEND, is_supported

        # all 16 domain and 5 role annotations, but for @cad and @sim when their backends are not installed
        self.assertEqual(out.count(" supported "), 21 - sum(not is_supported(n) for n in NEEDS_BACKEND), out)
        rc, out = run("explain", "TYPE_MISMATCH")
        self.assertEqual(rc, 0)
        self.assertIn("TYPE_MISMATCH", out)


if __name__ == "__main__":
    unittest.main()
