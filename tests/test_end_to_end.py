"""Full-stack test on a project unrelated to the arm: a pan-tilt camera turret.

Exercises packages, records, enums, if-expressions, tolerances, frames, @cad, @mechanics,
@motion, @sim, build and impact, then injects one mistake at a time and checks that each
is caught with the right diagnostic.
"""

import contextlib
import io
import math
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from veyra import std_cad, std_sim
from veyra.driver import check_file, evaluate
from veyra.impact import impact

ROOT = Path(__file__).resolve().parents[1]
TURRET = ROOT / "examples/turret"
NEEDS = std_cad.available() and std_sim.available()


@unittest.skipUnless(NEEDS, "needs CadQuery and MuJoCo")
class Turret(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = check_file(TURRET / "src/turret.vey")
        cls.values = {s.qualified: v for s, v in evaluate(cls.result).values}

    def test_checks_and_evaluates_cleanly(self):
        self.assertEqual(self.result.diags.codes(), [])
        for check in ("models_agree", "tilt_ok", "holds_level", "sim_matches", "pan_fast", "sweeps.scan_clear"):
            self.assertIs(self.values[check], True, check)

    def test_hand_calculations(self):
        v = self.values
        lens = v["rig.lens_at_level"]
        self.assertAlmostEqual(lens.xyz[0].n, 0.035)
        self.assertAlmostEqual(lens.xyz[2].n, 0.076)
        self.assertAlmostEqual(abs(v["rig.holding"][1].n), 0.180 * 9.80665 * 0.0175, places=6)
        # Aiming at a face at (2000, 1000, 300) mm: the camera axis passes through the tilt centre
        # (0, 0, 76), so pan = atan(1000/2000) and tilt = -atan((300-76)/hypot(2000, 1000)).
        aim = v["rig.aim"]
        self.assertAlmostEqual(aim[0].n, math.atan2(1000, 2000), places=5)
        self.assertAlmostEqual(aim[1].n, -math.atan2(224, math.hypot(2000, 1000)), places=5)

    def test_build_exports_parts_from_imported_files(self):
        from veyra.cli import main
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["build", str(TURRET / "src/turret.vey"), "--out", out, "--format", "stl"]), 0)
            names = sorted(p.name for p in Path(out).iterdir()  # artifacts only: not the cache or metadata
                           if not p.name.startswith(".") and not p.name.endswith(".meta.json"))
            metas = sorted(p.name for p in Path(out).iterdir() if p.name.endswith(".meta.json"))
        self.assertEqual(metas, ["parts_brackets_base_plate.meta.json", "parts_brackets_yoke.meta.json",
                                 "rig_head.meta.json"])
        self.assertEqual(names, ["parts_brackets_base_plate.stl", "parts_brackets_yoke.stl", "rig_head.sdf",
                                 "rig_head.urdf", "rig_head.xml"])

    def test_impact_of_a_taller_mast(self):
        rep = impact(self.result, "specs.mast_height", "110 mm ± 0.2 mm")
        self.assertEqual(rep.now_fail, {})
        for name in ("parts.brackets.yoke", "rig.lens_at_level", "lens_height", "rig.aim"):
            self.assertIn(name, rep.changed)
        self.assertNotIn("rig.holding", rep.changed)  # tilt torque depends only on the camera


# One injected mistake per case: (file, original text, replacement, expected code).
MISTAKES = [
    ("specs.vey", "torque(1.2 [N*m])", "energy(1.2 J)", "TYPE_KIND_MISMATCH"),
    ("turret.vey", "max_speed: specs.pan_servo.speed", "max_speed: specs.pan_servo.stall", "TYPE_UNIT_MISMATCH"),
    ("specs.vey", "{ 40 mm }", "{ 40 s }", "TYPE_UNIT_MISMATCH"),
    ("parts.vey", "yoke.features.tilt_end.x", "yoke.features.tilt_axis.x", "FEATURE_REFERENCE_INVALID"),
    ("turret.vey", "tilt_axis_height, frame: desk)", "tilt_axis_height, frame: camera)", "FRAME_MISMATCH"),
    ("turret.vey", "start: [-90 deg, 0 deg]", "start: [-90 deg]", "JOINT_COUNT_MISMATCH"),
    ("turret.vey", "import std.sim as sim;", "import std.cad as sim;", "DOMAIN_CAPABILITY_REQUIRED"),
    ("turret.vey", "upper(abs(rig.holding[1])) < specs.tilt_servo.stall",
     "abs(rig.holding[1]) < specs.tilt_servo.stall", "TOLERANCE_DROPPED"),
]


@unittest.skipUnless(NEEDS, "needs CadQuery and MuJoCo")
class TurretMistakes(unittest.TestCase):
    def test_each_mistake_is_caught(self):
        for fname, old, new, code in MISTAKES:
            with self.subTest(mistake=f"{fname}: {old!r} -> {new!r}"), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                shutil.copytree(TURRET, work / "turret")
                shutil.copytree(ROOT / "examples/robot_math", work / "robot_math")
                target = work / "turret/src" / fname
                text = target.read_text(encoding="utf-8")
                self.assertIn(old, text)
                target.write_text(text.replace(old, new, 1), encoding="utf-8")
                codes = check_file(work / "turret/src/turret.vey").diags.codes()
                self.assertIn(code, codes)


if __name__ == "__main__":
    unittest.main()
