"""std.mill3d on a rotary (4th) axis (roadmap item 188b): a bar held in the axis's chuck is turned to an angle and
milled from the top there, here a hexagon milled from a round bar at six angles.

Each program is replayed by tests/mill5_check.py, which knows only the G-code (its A moves included) and the part's
exact distance field (worked out here, not from the CAD), with the bar between the part and the chuck and the chuck
itself: every move of each tool's real shape is swept through a voxel model of the round bar, and what is left is
compared with the part. So these tests catch a gouge, a holder striking the part, the bar or the chuck, a rapid
through stock, or stock left behind, however the planner came to it.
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

from mill5_check import check, rot_x
from needs_tools import missing

PART = """    export @cad module parts {
        import std.cad as cad;
        // a hexagon 24 mm across its flats and 30 mm long, round the x axis: three slabs 24 mm thick, crossed
        const slab = cad.translate(cad.box([30 mm, 100 mm, 24 mm]), x: 15 mm);
        export const hex = cad.intersect(cad.intersect(slab, cad.rotate(slab, axis: "x", angle: 60 deg)), cad.rotate(slab, axis: "x", angle: 120 deg));
    }
"""

STEPS = ", ".join(f"mill3d.indexed(mill3d.rough(tool: rougher, allowance: 0 mm), a: {a} deg)" for a in range(0, 360, 60))

SOURCE = """module hexbar {
""" + PART + """    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const mill = mill3d.rotary(name: "VMC with a 4th axis", travel: [400 mm, 300 mm, 200 mm], max_spindle: 12000 rpm, max_feed: 6000 [mm/min],
                                   power: 5.5 kW, chuck: 80 mm);
        const bar = mill3d.bar(diameter: 30 mm, length: 70 mm, material: "6061-t6");
        const rougher = mill3d.flat_mill(number: 1, diameter: 8 mm, reach: 20 mm, holder: 20 mm);
        export const job = mill3d.job(part: parts.hex, stock: bar, machine: mill, steps: [""" + STEPS + """]);
    }
}
"""

CAM = """module cam {
    export @cad module parts {
        import std.cad as cad;
        // a round lobe 22 mm across and 30 mm long, 2 mm off the bar's axis
        export const lobe = cad.translate(cad.rotate(cad.cylinder(radius: 11 mm, height: 30 mm), axis: "y", angle: 90 deg), x: 15 mm, z: 2 mm);
    }
    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const mill = mill3d.rotary(name: "VMC with a 4th axis", travel: [400 mm, 300 mm, 200 mm], max_spindle: 12000 rpm, max_feed: 6000 [mm/min],
                                   power: 5.5 kW, chuck: 80 mm);
        const bar = mill3d.bar(diameter: 30 mm, length: 70 mm, material: "6061-t6");
        const rougher = mill3d.flat_mill(number: 1, diameter: 8 mm, reach: 20 mm, holder: 20 mm);
        const ball = mill3d.ball_mill(number: 2, diameter: 4 mm, reach: 18 mm, holder: 16 mm);
        export const job = mill3d.job(part: parts.lobe, stock: bar, machine: mill, steps: [
            mill3d.indexed(mill3d.rough(tool: rougher), a: 0 deg), mill3d.indexed(mill3d.rough(tool: rougher), a: 90 deg),
            mill3d.indexed(mill3d.rough(tool: rougher), a: 180 deg), mill3d.indexed(mill3d.rough(tool: rougher), a: 270 deg),
            mill3d.wrap(tool: ball, scallop: 0.01 mm)]);
    }
}
"""

# the milled length: 2 mm short of the part, the part (30 mm) and 1 mm of bar beyond it; X0 its middle, Z0 the bar's
# top, the axis at Z-15; the part from X-14.5 to X15.5, 24 mm of bar between it and the chuck's face (X-38.5)
BLOCK = (33.0, 30.0, 30.0)
R = 15.0
TOLERANCE = 0.01


def hexagon(y, z, r):
    """The exact signed distance from a hexagon with its flats at z = ±r (Inigo Quilez's sdHexagon)."""
    kx, ky, kz = -0.866025404, 0.5, 0.577350269
    px, py = np.abs(y), np.abs(z)
    d = 2.0 * np.minimum(kx * px + ky * py, 0.0)
    px, py = px - d * kx, py - d * ky
    px = px - np.clip(px, -kz * r, kz * r)
    py = py - r
    return np.hypot(px, py) * np.sign(py)


def extruded(d2, x, x0, x1):
    """A 2D distance d2 extruded along x from x0 to x1, exactly."""
    dx = np.maximum(x0 - x, x - x1)
    return np.minimum(np.maximum(d2, dx), 0.0) + np.hypot(np.maximum(d2, 0.0), np.maximum(dx, 0.0))


def hexbar(p):
    """The part, the bar from it to the chuck and the chuck (⌀80, 60 mm long), in work coordinates at A0."""
    x, y, z = p[:, 0], p[:, 1], p[:, 2] + R  # z from the axis
    rho = np.hypot(y, z)
    return np.minimum.reduce([
        extruded(hexagon(y, z, 12.0), x, -14.5, 15.5),
        extruded(rho - R, x, -38.5, -14.5),
        extruded(rho - 40.0, x, -98.5, -38.5),
    ])


def lobe(p):
    """The cam's lobe (its axis 2 mm above the bar's), the bar to the chuck and the chuck, in work coordinates at A0."""
    x, y, z = p[:, 0], p[:, 1], p[:, 2] + R
    rho = np.hypot(y, z)
    return np.minimum.reduce([
        extruded(np.hypot(y, z - 2.0) - 11.0, x, -14.5, 15.5),
        extruded(rho - R, x, -38.5, -14.5),
        extruded(rho - 40.0, x, -98.5, -38.5),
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
class RotaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        src = cls.dir / "hexbar.vey"
        src.write_text(SOURCE, encoding="utf-8")
        build(src, cls.dir / "out")
        cls.nc = (cls.dir / "out" / "make_job.nc").read_text(encoding="utf-8")
        cls.sheet = (cls.dir / "out" / "make_job.setup.md").read_text(encoding="utf-8")
        cls.replay = check(cls.nc, hexbar, BLOCK, bar=True)
        src = cls.dir / "cam.vey"
        src.write_text(CAM, encoding="utf-8")
        build(src, cls.dir / "cam")
        cls.cam = (cls.dir / "cam" / "make_job.nc").read_text(encoding="utf-8")
        cls.cam_sheet = (cls.dir / "cam" / "make_job.setup.md").read_text(encoding="utf-8")
        cls.cam_replay = check(cls.cam, lobe, BLOCK, bar=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_no_step_cuts_into_the_part_or_strikes_it_or_rapids_through_stock(self):
        for step in range(1, 7):
            got = self.replay[step]
            self.assertLessEqual(got["gouge"], TOLERANCE, (step, got["gouge_at"]))
            # the holder keeps 0.5 mm clear of the part, the bar and the chuck
            self.assertGreaterEqual(got["holder"], 0.5 - 0.002, (step, got["holder_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))
            self.assertLess(got["holder_stock"], 1e-6, (step, got["holder_stock_at"]))

    def test_six_indexes_leave_the_hexagon(self):
        # every flat is milled from its own index, down to the part: nothing more than a voxel's rounding is left
        self.assertLessEqual(self.replay["left"].max(initial=0.0), 0.35)

    def test_the_bar_turns_only_with_the_tool_up(self):
        lines = self.nc.splitlines()
        turns = [i for i, l in enumerate(lines) if l.startswith("G0 A")]
        self.assertEqual([lines[i].split()[1] for i in turns], ["A0", "A0", "A60", "A120", "A180", "A240", "A300"])
        for i in turns[1:]:
            self.assertTrue(any(x.startswith("G91 G28 Z0") for x in lines[max(0, i - 8):i]), lines[max(0, i - 8):i + 1])
        self.assertIn("A turns about Y0 Z-15", self.nc)
        self.assertIn("## Bar and workholding", self.sheet)
        self.assertIn("⌀30 × 70 mm, 6061-t6, held **15 mm** deep", self.sheet)
        self.assertIn("**24 mm** of bar between it and the chuck", self.sheet)
        self.assertIn("## Indexed positions", self.sheet)
        self.assertIn("- Step 4: `G0 A180`", self.sheet)

    def test_a_planted_gouge_at_an_index_is_caught(self):
        # step 2 (A60): the cut that comes nearest the part, taken 0.3 mm deeper
        lines = self.nc.split("\n")
        start = lines.index(next(l for l in lines if l.startswith("(STEP 2")))
        end = lines.index(next(l for l in lines if l.startswith("(STEP 3")))
        turn, c = rot_x(math.radians(60.0)), np.array([0.0, 0.0, -R])
        pos, best = [None, None, None], (1e9, None)
        for i in range(start, end):
            for w, v in re.findall(r"([XYZ])(-?[\d.]+)", lines[i].split("(")[0]):
                pos["XYZ".index(w)] = float(v)
            if lines[i].startswith("G1") and "Z" in lines[i] and None not in pos:
                gap = float(hexbar((turn @ (np.array(pos) - c) + c)[None, :])[0])
                if gap < best[0]:
                    best = (gap, i)
        i = best[1]
        z = float(re.search(r"Z(-?[\d.]+)", lines[i]).group(1))
        bad = lines[:i] + [re.sub(r"Z-?[\d.]+", f"Z{z - 0.3:.3f}", lines[i])] + lines[i + 1:]
        self.assertGreater(check("\n".join(bad), hexbar, BLOCK, bar=True)[2]["gouge"], 0.2)

    def test_the_wrapped_finish_goes_round_the_cam_without_a_gouge(self):
        for step in range(1, 6):
            got = self.cam_replay[step]
            self.assertLessEqual(got["gouge"], TOLERANCE, (step, got["gouge_at"]))
            self.assertGreaterEqual(got["holder"], 0.5 - 0.002, (step, got["holder_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))
            self.assertLess(got["holder_stock"], 1e-6, (step, got["holder_stock_at"]))
        # four indexes leave the roughing allowance and corners; the wrap takes everything to the part, but in the
        # corner where the lobe meets the bar at X-14.5 the ball (radius 2) leaves its own radius: at most
        # 2 (sqrt 2 - 1) from the part there, and within a voxel's rounding elsewhere
        left, at = self.cam_replay["left"], self.cam_replay["left_at"]
        self.assertLessEqual(left.max(initial=0.0), 2.0 * (2 ** 0.5 - 1.0))
        self.assertLessEqual(left[at[:, 0] > -14.5 + 2.0].max(initial=0.0), 0.35)
        lines = self.cam.splitlines()
        start = lines.index(next(l for l in lines if l.startswith("(STEP 5")))
        turns = [l for l in lines[start:] if l.startswith("G0 A")]
        self.assertEqual(len(turns), 236)  # 2 pi 15 / 0.4 passes: 0.4 mm apart on the bar's surface for a 0.01 mm scallop
        self.assertIn("wrapped finish: 236 passes along x", self.cam_sheet)
        ridge = float(re.search(r"the highest ridge between two of them, from their ball centres, is ([\d.]+) mm", self.cam_sheet).group(1))
        self.assertLessEqual(ridge, 0.0105)

    def test_bars_and_indexes_are_refused_where_they_cannot_be_used(self):
        vmc = SOURCE.replace('mill3d.rotary(name: "VMC with a 4th axis",', 'mill3d.machine(name: "VMC",').replace(", chuck: 80 mm", "")
        self.assertIn("a bar is turned by a rotary axis, and VMC has none", evaluated(vmc))
        block = SOURCE.replace('mill3d.bar(diameter: 30 mm, length: 70 mm, material: "6061-t6")', 'mill3d.block(size: [40 mm, 40 mm, 40 mm], material: "6061-t6")')
        self.assertIn("step 1 is indexed, and indexed steps turn a bar", evaluated(block))
        short = SOURCE.replace("length: 70 mm", "length: 55 mm")
        self.assertIn("the part needs at least 18 mm of bar between it and the chuck", evaluated(short))
        thin = SOURCE.replace("diameter: 30 mm, length", "diameter: 26 mm, length")
        self.assertIn("mm from its x axis (the bar's), and the bar's radius is 13 mm", evaluated(thin))


if __name__ == "__main__":
    unittest.main()
