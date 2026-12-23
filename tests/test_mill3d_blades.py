"""std.mill3d's blade milling (roadmap item 188e): a ball-nose finishes the blades of a small bladed disc and the
passages between them on a 5-axis mill with a trunnion table, the tool standing on the hub's normal and leaning
under the blades, all five axes moving together under tool centre point control.

The part: five flat blades 1.6 mm thick and 8 mm tall stand on a disc round a hub 10 mm in radius, running out to
22.5 mm. Each is staggered 25° about its own length and leans 20° round from the radius, so one face of each
overhangs the passage beside it by up to 3.7 mm: from above, a tool standing upright cannot reach its root at all.
mill3d.blades slices the part into cylinders round its axis, each ring running over the blades and along the floor
between them, and leans the tool as far as it needs to reach under them.

The program is replayed by tests/mill5_check.py, which knows only the G-code (G43.5's tool tip and axis included)
and the part's exact distance field, built here from the blades' own boxes, turned as the source turns them (not
from the CAD): every move of the tool's real shape is swept through a voxel model of the block. So these tests catch
a gouge, a holder striking the part or the stock, a rapid through stock, or blade left behind, however the planner
came to it.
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

from mill5_check import check, plant
from needs_tools import missing

SOURCE = """module blisk {
    export @cad module parts {
        import std.cad as cad;
        // five flat blades 1.6 mm thick round a hub 10 mm in radius, 8 mm tall, on a disc. Each runs from inside the
        // hub out to 22.5 mm, staggered 25° about its own length and leaning 20° round from the radius, so one face of
        // each overhangs the passage beside it
        const slab = cad.translate(cad.box([60 mm, 60 mm, 8 mm]), z: 4 mm);
        fn blade(k: Int) -> Part {
            const flat = cad.translate(cad.box([13 mm, 1.6 mm, 12 mm]), x: 6.5 mm);
            const staggered = cad.translate(cad.rotate(flat, axis: "x", angle: 25 deg), x: 9.5 mm, z: 4 mm);
            const leaning = cad.translate(cad.rotate(cad.translate(staggered, x: -10 mm), axis: "z", angle: 20 deg), x: 10 mm);
            return cad.rotate(cad.intersect(leaning, slab), axis: "z", angle: k * 72 deg);
        }
        const hub = cad.translate(cad.cylinder(radius: 10 mm, height: 8 mm), z: 4 mm);
        const plate = cad.translate(cad.box([50 mm, 50 mm, 3 mm]), z: -1.5 mm);
        export const blisk = cad.union(cad.union(cad.union(plate, hub), cad.union(blade(0), blade(1))), cad.union(cad.union(blade(2), blade(3)), blade(4)));
    }
    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const umc = mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg], max_spindle: 15000 rpm, max_feed: 6000 [mm/min], power: 7.5 kW);
        const rougher = mill3d.flat_mill(number: 1, diameter: 4 mm, reach: 14 mm, holder: 12 mm);
        const ball = mill3d.ball_mill(number: 2, diameter: 3 mm, reach: 25 mm, holder: 10 mm);
        export const job = mill3d.job(part: parts.blisk, stock: mill3d.block(size: [52 mm, 52 mm, 12 mm], material: "6061-t6"), machine: umc, steps: [
            mill3d.rough(tool: rougher, stepdown: 2 mm),
            mill3d.blades(tool: ball, inner: 15 mm, outer: 21.5 mm, scallop: 0.15 mm, passes: 2, stepover: 0.5 mm, tolerance: 0.02 mm)]);
    }
}
"""

# the refusals need only the finishing step (each is refused before or while it is planned)
BLADES_ONLY = SOURCE.replace("            mill3d.rough(tool: rougher, stepdown: 2 mm),\n", "")
assert BLADES_ONLY != SOURCE

BLOCK = (52.0, 52.0, 12.0)
TOLERANCE = 0.02
FOOT = -9.0  # the disc's top in work coordinates: the block's top is 1 mm over the blades'


def rz(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def rx(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def box(p, centre, half):
    q = np.abs(p - np.array(centre)) - np.array(half)
    m = np.maximum(q, 0.0)
    return np.sqrt(np.einsum("ij,ij->i", m, m)) + np.minimum(q.max(axis=1), 0.0)


def blade(p, k: int):
    """One blade's signed distance in the part's coordinates: the turned box cut by the 8 mm slab. Inside, the
    larger of the two (exact: the blade is convex). Outside, near it, exact too: the nearest point of the blade
    found by Dykstra's alternating projections onto the box and the slab (taking the larger distance alone would
    come out short of the truth by its edges, and the replay would see a gouge that is not there)."""
    q0 = p @ rz(-math.radians(72 * k)).T  # the blade's own turn round the axis undone: the slab is |z - 4| <= 4 here

    def to_box(q):
        q = (q - [10.0, 0, 0]) @ rz(-math.radians(20)).T + [10.0, 0, 0]
        return (q - [9.5, 0, 4]) @ rx(-math.radians(25)).T

    def from_box(b):
        q = b @ rx(math.radians(25)).T + [9.5, 0, 4]
        return (q - [10.0, 0, 0]) @ rz(math.radians(20)).T + [10.0, 0, 0]

    def on_box(q):
        return from_box(np.clip(to_box(q), [0.0, -0.8, -6.0], [13.0, 0.8, 6.0]))

    def on_slab(q):
        return np.clip(q, [-30.0, -30.0, 0.0], [30.0, 30.0, 8.0])

    loose = np.maximum(box(to_box(q0), (6.5, 0, 0), (6.5, 0.8, 6)), box(q0, (0, 0, 4), (30, 30, 4)))
    d = loose.copy()
    near = (loose > 0.0) & (loose < 6.0)
    if near.any():
        x = q0[near]
        pa = np.zeros_like(x)
        pb = np.zeros_like(x)
        for _ in range(400):
            y = on_box(x + pa)
            pa = x + pa - y
            x_new = on_slab(y + pb)
            pb = y + pb - x_new
            done = np.abs(x_new - x).max() < 1e-12
            x = x_new
            if done:
                break
        d[near] = np.linalg.norm(q0[near] - x, axis=1)
    return d


def blades_only(p):
    return np.minimum.reduce([blade(p, k) for k in range(5)])


def part(p):
    """The blisk's signed distance in the part's coordinates (the disc's top Z0)."""
    rho = np.hypot(p[:, 0], p[:, 1])
    dr, dz = rho - 10.0, np.abs(p[:, 2] - 4.0) - 4.0
    hub = np.hypot(np.maximum(dr, 0), np.maximum(dz, 0)) + np.minimum(np.maximum(dr, dz), 0)
    return np.minimum.reduce([hub, box(p, (0, 0, -1.5), (25, 25, 1.5)), blades_only(p)])


def blisk_distance():
    """The part's signed distance in work coordinates (X0 Y0 the block's centre, Z0 its top), with the fixture under
    the block, 1 mm wider each side."""

    def sdf(p):
        p = np.asarray(p, dtype=float).reshape(-1, 3)
        q = p - [0.0, 0.0, FOOT]
        return np.minimum(part(q), box(p, (0, 0, -62.0), (27, 27, 50)))
    return sdf


def nearest_on_triangles(p, a, b, c):
    """The point of each triangle (corners a, b, c: arrays of them) nearest p (Ericson, Real-Time Collision
    Detection, 5.1.5), for checking the distance field against the CAD's mesh."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
    bp, cp = p - b, p - c
    d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
    d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
    vc, vb, va = d1 * d4 - d3 * d2, d5 * d2 - d1 * d6, d3 * d6 - d5 * d4
    den = va + vb + vc
    den = np.where(np.abs(den) < 1e-30, 1e-30, den)
    out = a + ab * (vb / den)[:, None] + ac * (vc / den)[:, None]
    done = np.zeros(len(a), dtype=bool)
    with np.errstate(divide="ignore", invalid="ignore"):
        for region, at in (((d1 <= 0) & (d2 <= 0), a),
                           ((d3 >= 0) & (d4 <= d3), b),
                           ((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + ab * (d1 / (d1 - d3))[:, None]),
                           ((d6 >= 0) & (d5 <= d6), c),
                           ((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + ac * (d2 / (d2 - d6))[:, None]),
                           ((va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0), b + (c - b) * ((d4 - d3) / ((d4 - d3) + (d5 - d6)))[:, None])):
            m = region & ~done
            out[m] = at[m]
            done |= m
    return out


def build(source: Path, out: Path) -> str:
    from daponte.cli import main

    text = io.StringIO()
    with mock.patch.dict(os.environ, {"DAPONTE_EVAL": "python"}), contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
        code = main(["build", "--python", str(source), "--out", str(out), "--clean"])
    assert code == 0, text.getvalue()[-3000:]
    return text.getvalue()


def evaluated(source: str) -> str:
    from daponte.cli import main

    d = Path(tempfile.mkdtemp())
    try:
        f = d / "t.dp"
        f.write_text(source, encoding="utf-8")
        text = io.StringIO()
        with contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
            main(["eval", "--python", str(f)])
        return text.getvalue()
    finally:
        shutil.rmtree(d, ignore_errors=True)


@unittest.skipIf(missing("@cad"), missing("@cad"))
class BladesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        src = cls.dir / "blisk.dp"
        src.write_text(SOURCE, encoding="utf-8")
        build(src, cls.dir / "out")
        cls.nc = (cls.dir / "out" / "make_job.nc").read_text(encoding="utf-8")
        cls.sheet = (cls.dir / "out" / "make_job.setup.md").read_text(encoding="utf-8")
        raw = (cls.dir / "out" / "parts_blisk.stl").read_bytes()
        n = int.from_bytes(raw[80:84], "little")
        cls.stl = np.frombuffer(raw[84:84 + 50 * n], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("x", "<u2")]))["v"].astype(float)
        sdf = blisk_distance()
        cls.sdf = staticmethod(sdf)
        cls.replay = check(cls.nc, sdf, BLOCK, voxel=0.3)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_the_distance_field_is_the_cads_part(self):
        # every corner of the CAD's mesh lies on the field's surface (the field is built from the source's boxes, not
        # from the mesh), and its faces' middles within the mesh's own chord of the round hub
        v = self.stl.reshape(-1, 3)
        self.assertLess(float(np.abs(part(v)).max()), 1e-4)
        self.assertLess(float(np.abs(part(self.stl.mean(axis=1))).max()), 0.01)
        # outside, within 4 mm, where a blade is the nearest thing: the field is the exact distance to the mesh (the
        # blades are flat-faced, so their mesh is exact), checked point by point against every triangle
        rng = np.random.default_rng(3)
        p = np.c_[rng.uniform(-24, 24, 40000), rng.uniform(-24, 24, 40000), rng.uniform(-1, 11, 40000)]
        d = part(p)
        on = (d > 0) & (d < 4.0) & (np.abs(blades_only(p) - d) < 1e-12) & (blades_only(p) < np.hypot(p[:, 0], p[:, 1]) - 10.5)
        p, d = p[on][:300], d[on][:300]
        a, b, c = self.stl[:, 0], self.stl[:, 1], self.stl[:, 2]
        mesh = np.array([np.linalg.norm(nearest_on_triangles(q, a, b, c) - q, axis=1).min() for q in p])
        self.assertEqual(len(p), 300)
        self.assertLess(float(np.abs(d - mesh).max()), 1e-5)
        # in the middle of a blade (1.6 mm thick, swept 20° round (10, 0): at 15.5 mm out it is at y 2.25); over the disc
        got = part(np.array([[15.5, 2.25, 3.5], [0.0, 0.0, 9.0]]))
        self.assertLess(got[0], -0.5)
        self.assertAlmostEqual(got[1], 1.0, places=9)

    def test_no_step_cuts_into_the_part_or_strikes_it_or_rapids_through_stock(self):
        for step in (1, 2):
            got = self.replay[step]
            self.assertLessEqual(got["gouge"], TOLERANCE + 0.002, (step, got["gouge_at"]))
            self.assertGreaterEqual(got["holder"], 0.5 - 0.002, (step, got["holder_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))
            self.assertLess(got["holder_stock"], 1e-6, (step, got["holder_stock_at"]))

    def test_the_blades_are_finished_under_their_overhangs_too(self):
        # nothing stands on a blade's faces from 1.5 mm over the disc (a ball of radius 1.5 leaves the corner with
        # the disc) to the blades' tops, from 15.5 mm out to 21 mm (the band the step finishes)
        left, at = self.replay["left"], self.replay["left_at"]
        rho = np.hypot(at[:, 0], at[:, 1])
        q = at - [0.0, 0.0, FOOT]
        on = (q[:, 2] > 1.5) & (q[:, 2] < 7.9) & (rho > 15.5) & (rho < 21.0) & (blades_only(q) < 0.5)
        self.assertEqual(int(on.sum()), 0, (at[on][:5], left[on][:5]))

    def test_the_tool_leans_under_the_blades(self):
        # the axis words: where the ball works under a blade, the tool leans well past the 15° asked, beyond the
        # blade's own 25° stagger
        axes = [tuple(float(v) for v in m) for m in re.findall(r"I(-?[\d.]+) J(-?[\d.]+) K(-?[\d.]+)", self.nc)]
        self.assertGreater(len(axes), 500)
        leans = [math.degrees(math.acos(min(k, 1.0))) for _, _, k in axes]
        self.assertGreater(max(leans), 27.0)
        self.assertRegex(self.sheet, r"leans further than the 15° asked")

    def test_a_planted_gouge_is_caught(self):
        # one finishing move pushed 0.1 mm into the part along the surface's normal where its ball touches
        got = check(plant(self.nc, self.sdf, 1.5), self.sdf, BLOCK, voxel=1.0)
        self.assertGreater(got[2]["gouge"], 0.05)

    def test_blade_milling_is_refused_where_it_cannot_be_done(self):
        # a 3-axis machine; a table that tilts too little to reach under the blades; a flat end mill; radii the
        # wrong way round
        three = BLADES_ONLY.replace('mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg],',
                                    'mill3d.machine(name: "VMC", travel: [500 mm, 400 mm, 400 mm],')
        self.assertIn("needs a 5-axis one", evaluated(three))
        out = evaluated(BLADES_ONLY.replace("tilt: [-35 deg, 120 deg]", "tilt: [-20 deg, 20 deg]"))
        self.assertIn("MACHINING_GOUGE", out)
        self.assertIn("the tool leans", out)
        self.assertIn("blade milling takes a ball-nose end mill", evaluated(BLADES_ONLY.replace("const ball = mill3d.ball_mill(", "const ball = mill3d.flat_mill(")))
        self.assertIn("from an `inner` radius out to a larger `outer` one", evaluated(BLADES_ONLY.replace("inner: 15 mm, outer: 21.5 mm", "inner: 21.5 mm, outer: 15 mm")))


if __name__ == "__main__":
    unittest.main()
