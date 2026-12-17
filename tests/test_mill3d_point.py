"""std.mill3d's point milling (roadmap item 188d): a ball-nose finishes a waisted spool on a 5-axis mill with a
trunnion table, the tool leaning out from the wall and back from its travel, all five axes moving together under
tool centre point control.

The spool's side is a concave arc (radius 17 mm): 10 mm in radius at its foot and top, 8 mm at its waist. Its upper
half overhangs: from above, a tool standing upright cannot reach it at all, and 3-axis roughing leaves a ring of
stock up to 2.3 mm thick under the overhang. The finishing step takes that down in three passes and leans the tool
as far as it needs to (further than asked where its shank would strike the rim above).

The program is replayed by tests/mill5_check.py, which knows only the G-code (G43.5's tool tip and axis included)
and the spool's exact distance field, worked out here from its profile (not from the CAD): every move of the tool's
real shape is swept through a voxel model of the block. So these tests catch a gouge, a holder striking the part or
the stock, a rapid through stock, or wall left behind, however the planner came to it.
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

from mill5_check import check
from needs_tools import missing

SOURCE = """module spool {
    export @cad module parts {
        import std.cad as cad;
        // a spool waisted by a concave arc (radius 17 mm): 10 mm in radius at its foot and top, 8 mm at its waist
        const profile = cad.outline(start: [0 mm, 0 mm], segments: [cad.line(to: [10 mm, 0 mm]), cad.arc(to: [10 mm, 16 mm], through: [8 mm, 8 mm]),
                                                                      cad.line(to: [0 mm, 16 mm]), cad.line(to: [0 mm, 0 mm])]);
        export const spool = cad.union(cad.translate(cad.box([30 mm, 30 mm, 3 mm]), z: -1.5 mm), cad.revolve(profile));
    }
    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const umc = mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg], max_spindle: 12000 rpm, max_feed: 6000 [mm/min], power: 7.5 kW);
        const rougher = mill3d.flat_mill(number: 1, diameter: 6 mm, reach: 24 mm, holder: 16 mm);
        const ball = mill3d.ball_mill(number: 2, diameter: 6 mm, reach: 30 mm, holder: 16 mm);
        export const job = mill3d.job(part: parts.spool, stock: mill3d.block(size: [32 mm, 32 mm, 20 mm], material: "6061-t6"), machine: umc, steps: [
            mill3d.rough(tool: rougher, stepdown: 3 mm),
            mill3d.point(tool: ball, low: 0 mm, high: 16 mm, scallop: 0.1 mm, passes: 3, stepover: 0.8 mm, tolerance: 0.02 mm)]);
    }
}
"""

# the refusals need only the finishing step (each is refused before or while it is planned)
POINT_ONLY = SOURCE.replace("            mill3d.rough(tool: rougher, stepdown: 3 mm),\n", "")
assert POINT_ONLY != SOURCE

BLOCK = (32.0, 32.0, 20.0)
TOLERANCE = 0.02
FOOT = -17.0  # the spool's foot (the plate's top) in work coordinates: the block's top is 1 mm over the spool's
C_RHO, C_Z, ARC = 25.0, 8.0, 17.0  # the side's arc: its centre (radius, height) and radius
EDGE = math.atan2(8.0, 15.0)  # the arc runs within this angle of the -radius direction, seen from its centre


def spool_distance():
    """The part's signed distance in work coordinates (X0 Y0 the block's centre, Z0 its top): the spool (a solid of
    revolution, its distance worked out in the plane of its profile: to the arc, the top's and the foot's discs),
    the 3 mm plate under it on the block's floor, and the fixture under the block, 1 mm wider each side."""

    def spool(p):
        rho = np.hypot(p[:, 0], p[:, 1])
        z = p[:, 2] - FOOT
        vr, vz = rho - C_RHO, z - C_Z
        ang = np.arctan2(vz, vr)  # from the arc's centre: the arc is where |ang| >= pi - EDGE
        on_arc = np.abs(ang) >= math.pi - EDGE
        d_arc = np.where(on_arc, np.abs(np.hypot(vr, vz) - ARC), np.minimum(np.hypot(rho - 10.0, z), np.hypot(rho - 10.0, z - 16.0)))
        d_top = np.hypot(np.maximum(rho - 10.0, 0.0), z - 16.0)
        d_foot = np.hypot(np.maximum(rho - 10.0, 0.0), z)
        d = np.minimum.reduce([d_arc, d_top, d_foot])
        inside = (z >= 0.0) & (z <= 16.0) & (rho <= C_RHO - np.sqrt(np.maximum(ARC * ARC - vz * vz, 0.0)))
        return np.where(inside, -d, d)

    def box(p, centre, half):
        q = np.abs(p - np.array(centre)) - np.array(half)
        m = np.maximum(q, 0.0)
        return np.sqrt(np.einsum("ij,ij->i", m, m)) + np.minimum(q.max(axis=1), 0.0)

    def sdf(p):
        p = np.asarray(p, dtype=float).reshape(-1, 3)
        return np.minimum.reduce([spool(p), box(p, (0, 0, FOOT - 1.5), (15, 15, 1.5)), box(p, (0, 0, -70.0), (17, 17, 50))])
    return sdf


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


@unittest.skipIf(missing("@cad"), missing("@cad"))
class PointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        src = cls.dir / "spool.vey"
        src.write_text(SOURCE, encoding="utf-8")
        build(src, cls.dir / "out")
        cls.nc = (cls.dir / "out" / "make_job.nc").read_text(encoding="utf-8")
        cls.sheet = (cls.dir / "out" / "make_job.setup.md").read_text(encoding="utf-8")
        sdf = spool_distance()
        cls.sdf = staticmethod(sdf)
        cls.replay = check(cls.nc, sdf, BLOCK, voxel=0.3)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_the_distance_field_is_right(self):
        # on the waist; at the foot's rim; inside; above the top; under the overhang, 1 mm off the wall square to it
        n = np.array([15.0 / 17.0, 0.0, -8.0 / 17.0])  # the wall's normal where it meets the top
        on_top_edge = np.array([10.0, 0.0, FOOT + 16.0])
        got = self.sdf(np.array([[8.0, 0.0, FOOT + 8.0], [0.0, 10.0, FOOT + 1e-9], [0.0, 0.0, FOOT + 8.0], [0.0, 0.0, FOOT + 17.0],
                                 list(on_top_edge - 1e-3 * np.array([0, 0, 1]) + 1.0 * n)]))
        self.assertAlmostEqual(got[0], 0.0, places=9)
        self.assertAlmostEqual(got[1], 0.0, places=6)
        self.assertLess(got[2], -7.9)
        self.assertAlmostEqual(got[3], 1.0, places=9)
        self.assertAlmostEqual(got[4], 1.0, places=2)

    def test_no_step_cuts_into_the_part_or_strikes_it_or_rapids_through_stock(self):
        for step in (1, 2):
            got = self.replay[step]
            self.assertLessEqual(got["gouge"], TOLERANCE + 0.002, (step, got["gouge_at"]))
            self.assertGreaterEqual(got["holder"], 0.5 - 0.002, (step, got["holder_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))
            self.assertLess(got["holder_stock"], 1e-6, (step, got["holder_stock_at"]))

    def test_the_side_is_finished_under_the_overhang_too(self):
        # nothing stands on the side between 1.5 mm over the foot (a ball of radius 3 leaves the corner with the
        # plate) and the top
        left, at = self.replay["left"], self.replay["left_at"]
        rho = np.hypot(at[:, 0], at[:, 1])
        side = (at[:, 2] > FOOT + 1.5) & (at[:, 2] < FOOT + 16.0) & (rho < 11.0)
        self.assertEqual(int(side.sum()), 0, (at[side][:5], left[side][:5]))

    def test_the_tool_leans_under_the_overhang(self):
        # the axis words: where the ball works under the rim, the tool leans out well past the 15° asked
        axes = [tuple(float(v) for v in m) for m in re.findall(r"I(-?[\d.]+) J(-?[\d.]+) K(-?[\d.]+)", self.nc)]
        self.assertGreater(len(axes), 500)
        leans = [math.degrees(math.acos(min(k, 1.0))) for _, _, k in axes]
        self.assertGreater(max(leans), 25.0)
        self.assertRegex(self.sheet, r"leans further than the 15° asked")
        self.assertRegex(self.sheet, r"the ball cuts at least [\d.]+° from its tip")

    def test_a_planted_gouge_is_caught(self):
        lines = self.nc.split("\n")
        on = next(i for i, l in enumerate(lines) if l.startswith("G43.5"))
        cuts = [i for i, l in enumerate(lines) if i > on and l.startswith("G1") and " I" in l]
        i = cuts[-len(cuts) // 3]
        x, y = (float(re.search(w + r"(-?[\d.]+)", lines[i]).group(1)) for w in ("X", "Y"))
        k = 0.1 / math.hypot(x, y)  # 0.1 mm toward the spool's axis
        bad = re.sub(r"X-?[\d.]+ Y-?[\d.]+", f"X{x * (1 - k):.4f} Y{y * (1 - k):.4f}", lines[i])
        got = check("\n".join(lines[:i] + [bad] + lines[i + 1:]), self.sdf, BLOCK, voxel=1.0)
        self.assertGreater(got[2]["gouge"], 0.05)

    def test_point_milling_is_refused_where_it_cannot_be_done(self):
        # a 3-axis machine; a table that tilts too little to reach under the overhang; a flat end mill
        three = POINT_ONLY.replace('mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg],',
                                   'mill3d.machine(name: "VMC", travel: [500 mm, 400 mm, 400 mm],')
        self.assertIn("point milling needs a 5-axis one", evaluated(three))
        out = evaluated(POINT_ONLY.replace("tilt: [-35 deg, 120 deg]", "tilt: [-20 deg, 20 deg]"))
        self.assertIn("MACHINING_GOUGE", out)
        self.assertIn("however far up to UMC's 20° the tool leans", out)
        self.assertIn("point milling takes a ball-nose end mill", evaluated(POINT_ONLY.replace("const ball = mill3d.ball_mill(", "const ball = mill3d.flat_mill(")))


if __name__ == "__main__":
    unittest.main()
