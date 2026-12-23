"""[targets] and [assets] in daponte.toml; daponte build/run --target; daponte targets (spec 12.3, 15.4)."""

import contextlib
import io
import tempfile
import textwrap
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main
from daponte.driver import check_file

ROOT = Path(__file__).resolve().parents[1]

MANIFEST = """
[package]
name = "bot"
version = "0.1.0"
edition = "robotics-1"
entry = "src/main.dp"
"""

MAIN = """
module main {
    frame base;
    export const link_mass = synthetic(0.1 kg);
    export @mechanics module robot {
        import std.mechanics as mech;
        export const arm = mech.chain(base: base, joints: [
            mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg,
                          mass: link_mass)
        ], tool: [0 mm, 0 mm, 100 mm]);
        const hidden = 1;
    }
    export module control {
        /// Keep an angle inside +-90 deg.
        export fn clamp(a: Angle) -> Angle = if a > 90 deg { 90 deg } else if a < -90 deg { -90 deg } else { a };
        export const limit = 90 deg;
    }
}
"""


class Pkg:
    def __init__(self, extra: str, files: dict | None = None):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "src").mkdir()
        (self.root / "daponte.toml").write_text(MANIFEST + textwrap.dedent(extra), encoding="utf-8")
        (self.root / "src/main.dp").write_text(MAIN, encoding="utf-8")
        for rel, text in (files or {}).items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")

    def run(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main([args[0], str(self.root), *args[1:]])
        return rc, out.getvalue()

    def codes(self) -> list[str]:
        return check_file(self.root / "src/main.dp").diags.codes()


def pkg(test, extra: str, files: dict | None = None) -> Pkg:
    p = Pkg(extra, files)
    test.addCleanup(p.tmp.cleanup)
    return p


TARGETS = """
[targets.model]
kind = "simulation"
export = "robot.arm"

[targets.firmware]
kind = "firmware"
export = "control"

[targets.flight]
kind = "simulation"
export = "robot.arm"
provenance = "release"
"""


class Manifest(unittest.TestCase):
    def test_valid_targets_and_assets(self):
        p = pkg(self, TARGETS + '\n[assets]\nroots = ["assets"]\n', {"assets/meshes/.keep": ""})
        self.assertEqual(p.codes(), [])
        rc, text = p.run("targets")
        self.assertEqual(rc, 0)
        self.assertIn("firmware  firmware      control  (entry src/main.dp)", text)
        self.assertIn("provenance: release", text)

    def test_target_problems_are_manifest_errors(self):
        cases = [
            '[targets.a]\nkind = "rocket"\nexport = "x"\n',
            '[targets.a]\nkind = "cad"\n',
            '[targets.a]\nkind = "cad"\nexport = "x"\nentry = "src/nope.dp"\n',
            '[targets.a]\nkind = "simulation"\nexport = "x"\nformats = ["stl"]\n',
            '[targets.a]\nkind = "cad"\nexport = "x"\nformats = ["obj"]\n',
            '[targets.a]\nkind = "cad"\nexport = "x"\nprovenance = "flight"\n',
            '[targets.a]\nkind = "cad"\nexport = "x"\ncolour = "red"\n',
            '[assets]\nroots = ["missing"]\n',
            '[assets]\nroots = ["../.."]\n',
            '[assets]\nfolders = ["assets"]\n',
        ]
        for extra in cases:
            self.assertIn("MANIFEST_INVALID", pkg(self, extra).codes(), extra)


class Build(unittest.TestCase):
    def test_simulation_target_into_its_own_folder(self):
        p = pkg(self, TARGETS)
        rc, text = p.run("build", "--target", "model")
        self.assertEqual(rc, 0, text)
        self.assertTrue((p.root / "build/model/robot_arm.xml").is_file())

    def test_firmware_target_compiles_one_module(self):
        p = pkg(self, TARGETS)
        rc, text = p.run("build", "--target", "firmware")
        self.assertEqual(rc, 0, text)
        header = (p.root / "build/firmware/firmware.hpp").read_text(encoding="utf-8")
        self.assertIn("/// Keep an angle inside +-90 deg.", header)
        self.assertIn("clamp", header)
        self.assertNotIn("link_mass", header)  # only the exported module's declarations

    def test_per_target_provenance_policy(self):
        p = pkg(self, TARGETS)
        rc, text = p.run("build", "--target", "flight")
        self.assertEqual(rc, 1)
        self.assertIn("PROVENANCE_POLICY_VIOLATION", text)
        self.assertFalse((p.root / "build/flight").exists())

    def test_run(self):
        p = pkg(self, TARGETS)
        rc, text = p.run("run", "--target", "model")
        self.assertEqual(rc, 0, text)
        self.assertIn("model (simulation): robot.arm = Robot<base>(1 joints: shoulder)", text)
        self.assertIn("data: synthetic: link_mass", text)
        rc, text = p.run("run", "--target", "firmware")
        self.assertIn("firmware targets are built, not run", text)

    def test_export_errors(self):
        for export, kind, code in (("robot.hidden", "simulation", "TARGET_EXPORT_INVALID"),
                                   ("robot.nope", "simulation", "TARGET_EXPORT_INVALID"),
                                   ("link_mass.x", "simulation", "TARGET_EXPORT_INVALID"),
                                   ("robot.arm", "cad", "TARGET_KIND_MISMATCH"),
                                   ("control.limit", "firmware", "TARGET_KIND_MISMATCH"),
                                   ("control", "simulation", "TARGET_KIND_MISMATCH")):
            p = pkg(self, f'[targets.t]\nkind = "{kind}"\nexport = "{export}"\n')
            rc, text = p.run("build", "--target", "t")
            self.assertEqual(rc, 1, export)
            self.assertIn(code, text, export)
        p = pkg(self, '[targets.t]\nkind = "simulation"\nexport = "robot.nope"\n')
        self.assertIn("exported members of robot: arm", p.run("build", "--target", "t")[1])

    def test_unknown_target_lists_the_real_ones(self):
        p = pkg(self, TARGETS)
        rc, text = p.run("build", "--target", "modle")
        self.assertEqual(rc, 1)
        self.assertIn("targets: firmware, flight, model", text)

    def test_forearm_example_targets(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(["targets", str(ROOT / "examples/forearm")])
        self.assertEqual(rc, 0)
        for name in ("forearm", "arm_model", "milling"):
            self.assertIn(name, out.getvalue())


if __name__ == "__main__":
    unittest.main()
