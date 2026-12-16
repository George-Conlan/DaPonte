"""std.lathe (roadmap item 183): turning a part on a 2-axis lathe from its CAD.

Each program is replayed by tests/lathe_check.py, which knows only the G-code and the part's own outline: every
tool's real cutting shape is swept over the bar's half-section and what is left is compared with the part. So these
tests catch a gouge, a rapid through metal, an insert dragged down too steep a slope or stock left behind, however
the planner came to it.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lathe_check import check
from needs_tools import missing

ROOT = Path(__file__).resolve().parents[1]

# the spindle of examples/lathe_spindle.vey, as (z, r) in program coordinates (Z0 on the faced end)
SPINDLE = [(z - 60.0, r) for r, z in [(5, 0), (15, 0), (15, 18), (12, 18), (12, 26), (11, 26), (11, 28), (12, 28), (12, 33),
                                      (8.8, 33), (8.8, 36), (10, 36), (10, 59), (9, 60), (5, 60)]]

SHAFT = """module shaft {
    export @cad module parts {
        import std.cad as cad;
        export const shaft = cad.revolve(cad.polygon([[0 mm, 0 mm], [15 mm, 0 mm], [15 mm, 20 mm], [10 mm, 22 mm], [10 mm, 50 mm], [0 mm, 50 mm]]));
    }
    export @fabricate(process: cnc) module make {
        import std.lathe as lathe;
        const m = lathe.machine(name: "2-axis lathe", max_spindle: 4000 rpm, max_feed: 5000 [mm/min], power: 7.5 kW DIALECT);
        const bar = lathe.bar(diameter: 32 mm, length: 90 mm, material: "6061-t6");
        const rougher = lathe.turning_tool(number: 1, insert: "C", nose_radius: 0.8 mm);
        const finisher = lathe.turning_tool(number: 2, insert: "V", nose_radius: 0.4 mm);
        const parter = lathe.parting_tool(number: 3, width: 3 mm);
        export const job = lathe.job(part: parts.shaft, stock: bar, machine: m, steps: [
            lathe.face(tool: rougher), lathe.rough(tool: rougher), lathe.finish(tool: finisher), lathe.part_off(tool: parter)]);
    }
}
"""
SHAFT_PART = [(z - 50.0, r) for r, z in [(0, 0), (15, 0), (15, 20), (10, 22), (10, 50), (0, 50)]]


def build(source: Path, out: Path) -> str:
    from veyra.cli import main

    text = io.StringIO()
    with mock.patch.dict(os.environ, {"VEYRA_EVAL": "python"}), contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
        code = main(["build", "--python", str(source), "--out", str(out), "--clean"])
    assert code == 0, text.getvalue()[-3000:]
    return text.getvalue()


@unittest.skipIf(missing("import std.cad"), missing("import std.cad"))
class LatheTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="veyra_lathe_"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def clean(self, result, left_most=0.011):
        self.assertLessEqual(result["gouge"], 0.011, result["gouge_at"])
        self.assertLessEqual(result["rapid"], 0.011, result["rapid_at"])
        self.assertEqual(result["steep"], [])
        self.assertEqual(result["unknown"], [])
        self.assertLessEqual(result["left"], left_most, result["left_at"])

    def test_the_spindle_is_turned_to_its_drawing(self):
        """Every pass of examples/lathe_spindle.vey, replayed on the bar: no gouge, no rapid through metal, and the
        relief, the oil groove and the collar's corner cut to size (only the thread's own form is left out)."""
        out = self.dir / "spindle"
        said = build(ROOT / "examples" / "lathe_spindle.vey", out)
        self.assertIn("make.job: CNC program, 8 steps", said)
        gcode = (out / "make_job.nc").read_text(encoding="utf-8")
        self.clean(check(gcode, SPINDLE, 16.0, 1.0, 67.0, thread=(0.0, -24.0, 10 - 0.6134 * 1.5, 10.0)))
        for word in ("G18", "G21", "G99", "G50 S4000", "T0101", "T0707", "G32 Z-24 F1.5", "M30"):
            self.assertIn(word, gcode)
        self.assertTrue(gcode.startswith("%\n") and gcode.rstrip().endswith("%"))
        # the grooves go to their floors: the relief at X17.6, the oil groove at X22
        self.assertIn("G1 X17.6", gcode)
        self.assertIn("G1 X22", gcode)
        # the thread's last pass reaches the minor diameter: 20 - 2 x 0.6134 x 1.5
        passes = [float(x) for x in re.findall(r"G0 X([\d.]+)  \(pass \d+", gcode)]
        self.assertAlmostEqual(min(passes), 20 - 2 * 0.6134 * 1.5, places=2)
        # and the replay is not blind: a groove plunged 0.3 mm too deep is a 0.3 mm gouge, and a rapid run along the
        # journal instead of clear of it goes through metal
        deep = check(gcode.replace("G1 X17.6 F0.06  (plunge)", "G1 X17.0 F0.06  (plunge)", 1), SPINDLE, 16.0, 1.0, 67.0, thread=(0.0, -24.0, 10 - 0.6134 * 1.5, 10.0))
        self.assertAlmostEqual(deep["gouge"], 0.3, delta=0.011)
        self.assertEqual(deep["gouge_at"][0], 3)
        dragged = check(gcode.replace("G0 X32.8\nG0 Z-32\n", "G0 X23\nG0 Z-32\n", 1), SPINDLE, 16.0, 1.0, 67.0,
                        thread=(0.0, -24.0, 10 - 0.6134 * 1.5, 10.0))
        self.assertGreater(dragged["rapid"], 0.4)
        self.assertGreater(dragged["gouge"], 0.4)
        sheet = (out / "make_job.setup.md").read_text(encoding="utf-8")
        for said_there in ("**67 mm** sticking out", "| T6 | boring bar, D 55° insert", "Peak cutting power", "Ra ≈", "## Not checked"):
            self.assertIn(said_there, sheet)

    def test_an_inside_corner_keeps_the_nose_radius_and_says_so(self):
        """A shaft with a taper into its journal and no groove step: the finishing insert's nose leaves a fillet in
        that corner, the replay measures it, and the setup sheet names it, to within the replay's grid."""
        src = self.dir / "shaft.vey"
        src.write_text(SHAFT.replace(" DIALECT", ""), encoding="utf-8")
        build(src, self.dir / "shaft")
        result = check((self.dir / "shaft" / "make_job.nc").read_text(encoding="utf-8"), SHAFT_PART, 16.0, 1.0, 57.0)
        self.clean(result, left_most=0.08)
        self.assertAlmostEqual(result["left_at"][0], -28.0, delta=0.1)
        note = re.search(r"Inside corners keep the finishing tool's 0.4 mm nose radius \(the most left, ([\d.]+) mm, at Z(-[\d.]+)\)",
                         (self.dir / "shaft" / "make_job.setup.md").read_text(encoding="utf-8"))
        self.assertIsNotNone(note)
        self.assertAlmostEqual(float(note.group(1)), result["left"], delta=0.011)
        self.assertAlmostEqual(float(note.group(2)), result["left_at"][0], delta=0.05)

    def test_linuxcnc_gets_its_own_words(self):
        """The same job for LinuxCNC: diameter mode G7, feed per revolution G95, a speed limit on G96 (D), tool
        changes with M6 and the tool length offset; it still replays clean."""
        src = self.dir / "shaft_linuxcnc.vey"
        src.write_text(SHAFT.replace(" DIALECT", ', dialect: "linuxcnc"'), encoding="utf-8")
        build(src, self.dir / "shaft_lcnc")
        gcode = (self.dir / "shaft_lcnc" / "make_job.nc").read_text(encoding="utf-8")
        for word in ("G7", "G95", "G96 D4000", "T1 M6 G43", "M30"):
            self.assertIn(word, gcode)
        self.assertNotIn("G50", gcode)
        self.clean(check(gcode, SHAFT_PART, 16.0, 1.0, 57.0), left_most=0.08)


if __name__ == "__main__":
    unittest.main()
