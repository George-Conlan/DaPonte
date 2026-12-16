"""std.mill3d's tilted steps (roadmap item 188, "3+2"): a 5-axis mill with a trunnion table tilts the part so the
tool reaches what the top cannot, here the underside of a mushroom's cap and the stem under it.

Each program is replayed by tests/mill5_check.py, which knows only the G-code (its tilted work planes included) and
the part's exact distance field (worked out here from its boxes, not from the CAD): every move of each tool's real
shape is swept through a voxel model of the block, and what is left is compared with the part. So these tests
catch a gouge, a holder striking the part or the stock, a rapid through stock, or stock left behind, however the
planner came to it.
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

import numpy as np

from mill5_check import check, euler
from needs_tools import missing

PART = """    export @cad module parts {
        import std.cad as cad;
        const plate = cad.translate(cad.box([26 mm, 26 mm, 3 mm]), z: 1.5 mm);
        const stem = cad.translate(cad.box([8 mm, 8 mm, 8 mm]), z: 7 mm);
        const cap = cad.translate(cad.box([18 mm, 18 mm, 3 mm]), z: 12.5 mm);
        export const mushroom = cad.union(cad.union(plate, stem), cap);
    }
"""

SOURCE = """module mushroom {
""" + PART + """    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const umc = mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg], max_spindle: 12000 rpm, max_feed: 6000 [mm/min], power: 7.5 kW);
        const block = mill3d.block(size: [30 mm, 30 mm, 20 mm], material: "6061-t6");
        const rougher = mill3d.flat_mill(number: 1, diameter: 6 mm, reach: 16 mm, holder: 20 mm);
        const ball = mill3d.ball_mill(number: 2, diameter: 4 mm, reach: 18 mm, holder: 16 mm);
        export const job = mill3d.job(part: parts.mushroom, stock: block, machine: umc, steps: [
            mill3d.rough(tool: rougher),
            mill3d.tilted(mill3d.rough(tool: rougher), tilt: 90 deg, turn: 90 deg),
            mill3d.tilted(mill3d.rough(tool: rougher), tilt: 90 deg, turn: 270 deg),
            mill3d.tilted(mill3d.rough(tool: rougher), tilt: 90 deg, turn: 0 deg),
            mill3d.tilted(mill3d.rough(tool: rougher), tilt: 90 deg, turn: 180 deg),
            mill3d.finish(tool: ball, scallop: 0.05 mm),
            mill3d.tilted(mill3d.walls(tool: ball, scallop: 0.05 mm), tilt: 90 deg, turn: 90 deg),
            mill3d.tilted(mill3d.walls(tool: ball, scallop: 0.05 mm), tilt: 45 deg, turn: 225 deg)]);
    }
}
"""

FROM_TOP = """module mushroom {
""" + PART + """    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const vmc = mill3d.machine(name: "VMC", travel: [400 mm, 300 mm, 200 mm], max_spindle: 12000 rpm, max_feed: 6000 [mm/min]);
        export const job = mill3d.job(part: parts.mushroom, stock: mill3d.block(size: [30 mm, 30 mm, 20 mm], material: "6061-t6"), machine: vmc,
                                      steps: [mill3d.rough(tool: mill3d.flat_mill(number: 1, diameter: 6 mm, reach: 16 mm, holder: 20 mm))]);
    }
}
"""

BLOCK = (30.0, 30.0, 20.0)
TOLERANCE = 0.005


def box(p, centre, half):
    """The exact signed distance from a box."""
    q = np.abs(p - np.array(centre)) - np.array(half)
    m = np.maximum(q, 0.0)
    return np.sqrt(np.einsum("ij,ij->i", m, m)) + np.minimum(q.max(axis=1), 0.0)


def mushroom(p):
    """The part, the block's base under it and the fixture under the block (1 mm wider each side), in work
    coordinates (X0 Y0 the block's centre, Z0 its top; the part's top 1 mm below it). A union of boxes: its distance
    is exact outside them all, which is where a tool must be."""
    return np.minimum.reduce([
        box(p, (0, 0, -13.5), (13, 13, 1.5)),   # the plate
        box(p, (0, 0, -8.0), (4, 4, 4)),        # the stem
        box(p, (0, 0, -2.5), (9, 9, 1.5)),      # the cap
        box(p, (0, 0, -17.5), (15, 15, 2.5)),   # the block's base the part stands on
        box(p, (0, 0, -70.0), (16, 16, 50)),    # the fixture under the block
    ])


def build(source: Path, out: Path) -> str:
    from veyra.cli import main

    text = io.StringIO()
    with mock.patch.dict(os.environ, {"VEYRA_EVAL": "python"}), contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
        code = main(["build", "--python", str(source), "--out", str(out), "--clean"])
    assert code == 0, text.getvalue()[-3000:]
    return text.getvalue()


def evaluated(source: str) -> str:
    from veyra.cli import main

    d = Path(tempfile.mkdtemp())
    try:
        f = d / "t.vey"
        f.write_text(source, encoding="utf-8")
        text = io.StringIO()
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            main(["eval", "--python", str(f)])
        return text.getvalue()
    finally:
        shutil.rmtree(d, ignore_errors=True)


@unittest.skipIf(missing("import std.cad"), missing("import std.cad"))
class TiltedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.nc, cls.sheet = {}, {}
        for name, text in (("tilted", SOURCE), ("top", FROM_TOP)):
            src = cls.dir / f"{name}.vey"
            src.write_text(text, encoding="utf-8")
            build(src, cls.dir / name)
            cls.nc[name] = (cls.dir / name / "make_job.nc").read_text(encoding="utf-8")
            cls.sheet[name] = (cls.dir / name / "make_job.setup.md").read_text(encoding="utf-8")
        cls.replay = check(cls.nc["tilted"], mushroom, BLOCK)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_no_step_cuts_into_the_part_or_strikes_it_or_rapids_through_stock(self):
        for step in range(1, 9):
            got = self.replay[step]
            self.assertLessEqual(got["gouge"], TOLERANCE + 0.002, (step, got["gouge_at"]))
            # the holder keeps 0.5 mm clear of the part (and of the fixture, modelled 1 mm wider than the block)
            self.assertGreaterEqual(got["holder"], 0.5 - 0.002, (step, got["holder_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))
            self.assertLess(got["holder_stock"], 1e-6, (step, got["holder_stock_at"]))

    def test_the_tilted_steps_reach_under_the_cap(self):
        # from the top alone, the stock under the cap stays: the gap between the plate and the cap is 8 mm high,
        # so its middle stands 4 mm from the part (3.9 at the nearest voxel)
        top = check(self.nc["top"], mushroom, BLOCK)
        under = (np.abs(top["left_at"][:, 2] + 8.0) < 3.5)
        self.assertGreater(top["left"][under].max(), 3.5)
        # tilted, everything is taken down to the roughing allowance (0.3 mm) or the finish, and the corners a
        # tool cannot get into: a 6 mm end mill's allowance across a corner, sqrt(2) x 0.3 = 0.42 mm
        self.assertLessEqual(self.replay["left"].max(), 0.3 * 2 ** 0.5 + 0.01)

    def test_the_program_enters_and_leaves_each_plane_with_the_tool_up(self):
        nc = self.nc["tilted"]
        planes = [l for l in nc.splitlines() if l.startswith("G68.2")]
        self.assertEqual(len(planes), 6)
        lines = nc.splitlines()
        for i, l in enumerate(lines):
            if l.startswith("G68.2"):
                self.assertEqual(lines[i + 1].split()[0], "G53.1")
                before = [x for x in lines[max(0, i - 8):i] if x.startswith("G91 G28 Z0")]
                self.assertTrue(before, lines[max(0, i - 8):i + 1])
            if l.startswith("G69") and i > lines.index(next(x for x in lines if x.startswith("(STEP 1"))):
                self.assertTrue(lines[i - 2].startswith("G91 G28 Z0"), lines[i - 3:i + 2])
                self.assertTrue(lines[i + 1].startswith("G0 A0 C0"))
        sheet = self.sheet["tilted"]
        self.assertIn("## Tilted work planes", sheet)
        self.assertIn("the tool leans 90° toward the right", sheet)
        self.assertIn("the tool leans 45° turned 225°", sheet)

    def test_a_planted_gouge_in_a_tilted_plane_is_caught(self):
        # the right-tilted walls step: the cut that comes nearest the part, taken 0.3 mm deeper along the tool
        nc = self.nc["tilted"]
        lines = nc.split("\n")
        start = lines.index(next(l for l in lines if l.startswith("(STEP 7")))
        at = next(i for i in range(start, len(lines)) if lines[i].startswith("G68.2"))
        plane = lines[at]  # (step 2 enters the same plane: the line is found from step 7's start)
        got = {w: float(v) for w, v in re.findall(r"([XYZIJK])(-?[\d.]+)", plane.split("(")[0].replace("G68.2", ""))}
        o = np.array([got["X"], got["Y"], got["Z"]])
        R = euler(got["I"], got["J"], got.get("K", 0.0))
        pos, best = [None, None, None], (1e9, None)
        for i in range(at + 1, len(lines)):
            l = lines[i]
            if l.startswith("G69"):
                break
            for w, v in re.findall(r"([XYZ])(-?[\d.]+)", l.split("(")[0]):
                pos["XYZ".index(w)] = float(v)
            if l.startswith("G1") and "Z" in l and None not in pos:
                centre = o + R @ np.array(pos) + 2.0 * R[:, 2]  # the ball's centre (radius 2)
                gap = float(mushroom(centre[None, :])[0]) - 2.0
                if gap < best[0]:
                    best = (gap, i)
        i = best[1]
        z = float(re.search(r"Z(-?[\d.]+)", lines[i]).group(1))
        bad = lines[:i] + [re.sub(r"Z-?[\d.]+", f"Z{z - 0.3:.3f}", lines[i])] + lines[i + 1:]
        # the nearest cuts run along walls, so 0.3 mm along the tool is less into the part: far beyond the tolerance
        self.assertGreater(check("\n".join(bad), mushroom, BLOCK)[7]["gouge"], 0.05)

    def test_tilted_steps_are_refused_where_the_machine_cannot_tilt(self):
        three = SOURCE.replace('mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg],',
                               'mill3d.machine(name: "VMC", travel: [500 mm, 400 mm, 400 mm],')
        out = evaluated(three)
        self.assertIn("MACHINING_SETUP_INVALID", out)
        self.assertIn("tilted steps need a 5-axis one", out)
        short = SOURCE.replace("tilt: [-35 deg, 120 deg]", "tilt: [-30 deg, 30 deg]")
        out = evaluated(short)
        self.assertIn("table tilts from -30° to 30°", out)
        steep = SOURCE.replace("tilt: 45 deg, turn: 225 deg", "tilt: 100 deg, turn: 225 deg")
        self.assertIn("at most 90° from vertical", evaluated(steep))


if __name__ == "__main__":
    unittest.main()
