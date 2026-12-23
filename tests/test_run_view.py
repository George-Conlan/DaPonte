"""`daponte run --view` (roadmap item 175): a robot target's MuJoCo model is written and opened in MuJoCo's viewer
(here, with DAPONTE_NO_GUI set, the command is printed instead), and a target that is not a robot is refused."""

import contextlib
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
from helpers import needs_cad, needs_sim

from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]


@needs_cad
@needs_sim
class RunView(unittest.TestCase):
    def test_robot_model_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "forearm"
            shutil.copytree(ROOT / "examples" / "forearm", pkg, ignore=shutil.ignore_patterns("build"))
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"DAPONTE_NO_GUI": "1"}), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(out):
                rc = main(["run", str(pkg), "--target", "arm_model", "--view"])
            self.assertEqual(rc, 0, out.getvalue())
            models = list((pkg / "build").glob("*.xml"))
            self.assertEqual(len(models), 1, out.getvalue())
            text = models[0].read_text(encoding="utf-8")
            self.assertIn("<mujoco", text)
            self.assertIn("<joint", text)
            self.assertIn("mujoco.viewer --mjcf=", out.getvalue())


if __name__ == "__main__":
    unittest.main()
