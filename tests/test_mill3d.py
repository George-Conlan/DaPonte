"""std.mill3d (roadmap item 184): milling a part's curved surfaces on a 3-axis mill from its CAD.

Each program is replayed by tests/mill3d_check.py, which knows only the G-code and the part's true heights (worked
out here from its shapes, not from the CAD): every move of each tool's real shape is swept over a fine height map of
the block and what is left is compared with the part. So these tests catch a gouge, a rapid through stock, or stock
left behind, however the planner came to it.
"""

from __future__ import annotations

import contextlib
import io
import math
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from mill3d_check import check
from needs_tools import missing

SOURCE = """module boss {
    export @cad module parts {
        import std.cad as cad;
        const plate = cad.box([30 mm, 30 mm, 6 mm]);
        const capped = cad.union(plate, cad.translate(cad.sphere_cap(radius: 10 mm, height: 5 mm), z: 3 mm));
        export const boss = cad.cut(capped, cad.translate(cad.cylinder(radius: 4 mm, height: 4 mm), x: 9.5 mm, y: -9.5 mm, z: 2 mm));
    }
    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const vmc = mill3d.machine(name: "VMC", travel: [400 mm, 300 mm, 200 mm], max_spindle: 12000 rpm, max_feed: 6000 [mm/min], power: 5.5 kW DIALECT);
        const block = mill3d.block(size: [36 mm, 36 mm, 16 mm], material: "6061-t6");
        const ball = mill3d.ball_mill(number: 2, diameter: 4 mm);
        export const job = mill3d.job(part: parts.boss, stock: block, machine: vmc, steps: [
            mill3d.rough(tool: mill3d.flat_mill(number: 1, diameter: 6 mm)),
            mill3d.finish(tool: ball, scallop: 0.05 mm),
            mill3d.walls(tool: ball, scallop: 0.05 mm)]);
    }
}
"""

PLATE = """module plate {
    export @cad module parts {
        import std.cad as cad;
        export const plate = cad.box([30 mm, 30 mm, 4 mm]);
    }
    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const m = mill3d.machine(name: "VMC", travel: [400 mm, 300 mm, 200 mm], max_spindle: 12000 rpm, max_feed: 6000 [mm/min], dialect: "linuxcnc");
        export const job = mill3d.job(part: parts.plate, stock: mill3d.block(size: [36 mm, 36 mm, 9 mm], material: "6061-t6"), machine: m,
                                      steps: [mill3d.rough(tool: mill3d.flat_mill(number: 1, diameter: 6 mm))]);
    }
}
"""

BLOCK = (36.0, 36.0, 16.0)
TOLERANCE = 0.005


def boss(x, y):
    """The part's height at program (x, y): X0 Y0 the block's centre, Z0 its top, the part's top 1 mm below it."""
    z = np.full(x.shape, -12.0)  # the block's base the part stands on (16 - 1 - 11 = 4 mm thick)
    plate = (np.abs(x) <= 15) & (np.abs(y) <= 15)
    z = np.where(plate, -6.0, z)
    z = np.where(plate & ((x - 9.5) ** 2 + (y + 9.5) ** 2 < 4.0 ** 2), -9.0, z)
    rho2 = x * x + y * y
    cap = -11.0 + np.sqrt(np.maximum(100.0 - rho2, 0.0))
    return np.where(plate & (rho2 < 75.0), np.maximum(z, cap), z)


def build(source: Path, out: Path) -> str:
    from veyra.cli import main

    text = io.StringIO()
    with mock.patch.dict(os.environ, {"VEYRA_EVAL": "python"}), contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
        code = main(["build", "--python", str(source), "--out", str(out), "--clean"])
    assert code == 0, text.getvalue()[-3000:]
    return text.getvalue()


@unittest.skipIf(missing("import std.cad"), missing("import std.cad"))
class MillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.nc, cls.sheet = {}, {}
        # the whole job for Fanuc; for LinuxCNC (its words only) a plain plate roughed
        for dialect, text in (("fanuc", SOURCE.replace(" DIALECT", "")), ("linuxcnc", PLATE)):
            src = cls.dir / f"{dialect}.vey"
            src.write_text(text, encoding="utf-8")
            build(src, cls.dir / dialect)
            cls.nc[dialect] = (cls.dir / dialect / "make_job.nc").read_text(encoding="utf-8")
            cls.sheet[dialect] = (cls.dir / dialect / "make_job.setup.md").read_text(encoding="utf-8")
        cls.replay = check(cls.nc["fanuc"], boss, BLOCK)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_no_step_cuts_into_the_part_or_rapids_through_stock(self):
        for step in (1, 2, 3):
            got = self.replay[step]
            # measured square to the surface: the tolerance, and a cell of the replay's grid on a curved face
            self.assertLessEqual(got["normal"], TOLERANCE + 0.002, (step, got["gouge_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))

    def test_roughing_leaves_the_allowance_and_no_more_than_a_rest_level(self):
        top, part, gx, gy = self.replay[1]["top"], self.replay["part"], self.replay["x"], self.replay["y"]
        left = top - part
        self.assertGreaterEqual(left.min(), 0.3 - 0.003)
        # away from the walls (where the allowance stands up them), at most a rest level (0.8 mm for a 3 mm
        # stepdown) and the allowance over the part, slopes included
        from scipy.ndimage import maximum_filter

        away = np.abs(maximum_filter(part, size=11) - part) < 1e-9
        self.assertLessEqual(left[away].max(), 0.8 + 0.3 + 0.05)
        # beside the plate's walls, all four sides: only the allowance (the waterline takes what the lines miss)
        band = ((np.abs(gx) > 15.4) & (np.abs(gx) < 16.5) & (np.abs(gy) < 14)) | ((np.abs(gy) > 15.4) & (np.abs(gy) < 16.5) & (np.abs(gx) < 14))
        self.assertLessEqual(left[band].max(), 0.3 + 0.01)

    def test_finishing_leaves_the_scallop_asked_for(self):
        left = self.replay["top"] - self.replay["part"]
        gx, gy = self.replay["x"], self.replay["y"]
        rho = np.hypot(gx, gy)
        top = (rho < 6) & (left > -1)
        self.assertLessEqual(left[top].max(), 0.05 + TOLERANCE + 0.005)
        # the plate's top clear of the crease where the dome meets it: there the ball's own fillet stands, as far
        # out as r tan(30°) = 1.15 mm on a 60° crease
        plate = (np.abs(gx) < 13) & (np.abs(gy) < 13) & (rho > 8.66 + 1.25) & (np.hypot(gx - 9.5, gy + 9.5) > 7.0)
        self.assertLessEqual(left[plate].max(), 0.05 + TOLERANCE + 0.005)
        # round the pocket's wall a ball of radius 2 leaves its own fillet at the foot, and no more: the waterline
        # passes take the slivers parallel passes leave on a wall that curves round
        d = 4.0 - np.hypot(gx - 9.5, gy + 9.5)
        wall = (d > 0.02) & (d < 0.6)
        fillet = 2.0 - np.sqrt(np.maximum(4.0 - (2.0 - d) ** 2, 0.0))
        self.assertLessEqual((left[wall] - fillet[wall]).max(), 0.06)

    def test_the_program_and_its_sheet(self):
        nc = self.nc["fanuc"]
        for word in ("G17 G21 G40 G49 G80 G90", "G54", "T1 M6", "G43 H1 Z5", "T2 M6", "M3", "M8", "M9", "M5", "G91 G28 Z0", "M30"):
            self.assertIn(word, nc)
        self.assertEqual(nc.count("T2 M6"), 1)  # the finish and the walls share T2: no second change
        lc = self.nc["linuxcnc"]
        self.assertIn("G64 P0.005", lc)
        self.assertIn("T1 M6 G43", lc)
        self.assertIn("G53 G0 Z0", lc)
        sheet = self.sheet["fanuc"]
        self.assertRegex(sheet, r"waterline passes round the walls")
        self.assertRegex(sheet, r"rest levels 0\.8 mm apart")
        self.assertRegex(sheet, r"walls steeper than 60°: \d+ waterline passes")

    def test_a_planted_gouge_and_a_rapid_through_stock_are_caught(self):
        nc = self.nc["fanuc"]
        lines = nc.split("\n")
        # the finishing step's deepest cut taken 0.2 mm deeper
        step2 = lines.index(next(l for l in lines if l.startswith("(STEP 2")))
        cuts = [(i, float(m.group(1))) for i, l in enumerate(lines) if i > step2 and l.startswith("G1") and (m := re.search(r"Z(-?[\d.]+)", l))]
        i, z = min(cuts, key=lambda c: c[1])
        bad = lines[:i] + [re.sub(r"Z-?[\d.]+", f"Z{z - 0.2:.3f}", lines[i])] + lines[i + 1:]
        got = check("\n".join(bad), boss, BLOCK)
        self.assertGreater(max(got[s]["gouge"] for s in (1, 2, 3)), 0.15)
        # a rapid straight down through the block at its middle before roughing
        first = next(i for i, l in enumerate(lines) if l.startswith("G0") and "Z" in l and i > lines.index(next(l for l in lines if l.startswith("(STEP 1"))))
        bad = lines[:first] + ["G0 X0 Y0", "G0 Z-3"] + lines[first:]
        got = check("\n".join(bad), boss, BLOCK)
        self.assertGreater(got[1]["rapid"], 1.0)


if __name__ == "__main__":
    unittest.main()
