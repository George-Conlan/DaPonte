"""Drag to edit in the VS Code extension (roadmap item 191a): the scanner, the handles and the values written back
(tests/drag_edit_check.js, against meshes made there), and the editor side on the forearm example
(tests/drag_edit_session.js, with a stand-in for VS Code). Needs Node; the session also builds the model."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src/ on the path)

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "needs Node")
class DragEdit(unittest.TestCase):
    def node(self, *args, timeout=900, env=None):
        r = subprocess.run([NODE, *map(str, args)], capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                           env=dict(os.environ, **(env or {})))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "ok", r.stdout + r.stderr)

    def test_scanner_handles_and_values(self):
        self.node(ROOT / "tests" / "drag_edit_check.js", timeout=120)

    @helpers.needs_cad  # the forearm's @cad module checks only where CadQuery is
    def test_the_editor_side_on_the_forearm(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "forearm"
            shutil.copytree(ROOT / "examples" / "forearm", pkg, ignore=shutil.ignore_patterns("build"))
            src = pkg / "src" / "forearm.dp"
            shutil.copy(src, pkg / "src" / "forearm.orig")
            env = {"PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""),
                   "PYTHONIOENCODING": "utf-8", "TMP": tmp, "TEMP": tmp, "TMPDIR": tmp}
            how = {"command": sys.executable, "args": ["-m", "daponte"], "env": env}
            # the scratch copies go in this test's own folder (Node's os.tmpdir() reads TMP)
            self.node(ROOT / "tests" / "drag_edit_session.js", src, json.dumps(how), env={"TMP": tmp, "TEMP": tmp, "TMPDIR": tmp})


if __name__ == "__main__":
    unittest.main()
