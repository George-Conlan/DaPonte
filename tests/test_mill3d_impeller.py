"""std.mill3d's impeller milling (roadmap item 188f): a ball-nose finishes the blades of a small centrifugal
impeller along its passages (flow lines), on a 5-axis mill with a trunnion table, all five axes moving together under
tool centre point control.

The part: a hub that turns from along the axis (8 mm out at the inlet, 16 mm up) to out along the radius (a disc at
22 mm), and six straight blades 1.2 mm thick filling the passage between it and the shroud, 8 mm away all along.
mill3d.impeller slices the part into surfaces of revolution between hub and shroud, so each ring runs along a blade
from its leading edge to its trailing edge at one span, round the turn.

The program is replayed by tests/mill5_check.py, which knows only the G-code and the part's distance field, built
here from its own profiles and blade boxes (not from the CAD), exact near the blades' edges (alternating
projections), and checked against the CAD's mesh. So these tests catch a gouge, a holder striking the part or the
stock, a rapid through stock, or blade left behind, however the planner came to it.
"""

from __future__ import annotations

import contextlib
import io
import math
import os
import re
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from mill5_check import check, plant
from needs_tools import missing
from test_mill3d_blades import nearest_on_triangles

SOURCE = """module wheel {
    export @cad module parts {
        import std.cad as cad;
        // a small centrifugal impeller: its hub turns from along the axis (radius 8 mm at the inlet, 16 mm up) to
        // out along the radius (a disc 2 mm thick at 22 mm), and six straight blades 1.2 mm thick fill the passage
        // between it and the shroud, 8 mm away all along
        const body = cad.revolve(cad.polygon([[0.0000 mm, 0.0000 mm], [24.0000 mm, 0.0000 mm], [24.0000 mm, 2.0000 mm], [22.0000 mm, 2.0000 mm], [19.2687 mm, 2.2690 mm], [16.6424 mm, 3.0657 mm], [14.2220 mm, 4.3594 mm], [12.1005 mm, 6.1005 mm], [10.3594 mm, 8.2220 mm], [9.0657 mm, 10.6424 mm], [8.2690 mm, 13.2687 mm], [8.0000 mm, 16.0000 mm], [0.0000 mm, 16.0000 mm]]));
        const passage = cad.revolve(cad.polygon([[8.0000 mm, 16.0000 mm], [8.2690 mm, 13.2687 mm], [9.0657 mm, 10.6424 mm], [10.3594 mm, 8.2220 mm], [12.1005 mm, 6.1005 mm], [14.2220 mm, 4.3594 mm], [16.6424 mm, 3.0657 mm], [19.2687 mm, 2.2690 mm], [22.0000 mm, 2.0000 mm], [22.0000 mm, 10.0000 mm], [20.8295 mm, 10.1153 mm], [19.7039 mm, 10.4567 mm], [18.6666 mm, 11.0112 mm], [17.7574 mm, 11.7574 mm], [17.0112 mm, 12.6666 mm], [16.4567 mm, 13.7039 mm], [16.1153 mm, 14.8295 mm], [16.0000 mm, 16.0000 mm]]));
        fn blade(k: Int) -> Part = cad.rotate(cad.translate(cad.box([30 mm, 1.2 mm, 20 mm]), x: 15 mm, z: 10 mm), axis: "z", angle: k * 60 deg);
        const blades = cad.union(cad.union(cad.union(blade(0), blade(1)), cad.union(blade(2), blade(3))), cad.union(blade(4), blade(5)));
        export const wheel = cad.union(body, cad.intersect(passage, blades));
    }
    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const umc = mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg], max_spindle: 15000 rpm, max_feed: 6000 [mm/min], power: 7.5 kW);
        const rougher = mill3d.flat_mill(number: 1, diameter: 4 mm, reach: 22 mm, holder: 12 mm);
        const ball = mill3d.ball_mill(number: 2, diameter: 3 mm, reach: 25 mm, holder: 10 mm);
        export const job = mill3d.job(part: parts.wheel, stock: mill3d.block(size: [50 mm, 50 mm, 18 mm], material: "6061-t6"), machine: umc, steps: [
            mill3d.rough(tool: rougher, stepdown: 2 mm),
            mill3d.impeller(tool: ball, hub: [[8.0000 mm, 16.0000 mm], [8.2690 mm, 13.2687 mm], [9.0657 mm, 10.6424 mm], [10.3594 mm, 8.2220 mm], [12.1005 mm, 6.1005 mm], [14.2220 mm, 4.3594 mm], [16.6424 mm, 3.0657 mm], [19.2687 mm, 2.2690 mm], [22.0000 mm, 2.0000 mm]],
                            shroud: [[16.0000 mm, 16.0000 mm], [16.1153 mm, 14.8295 mm], [16.4567 mm, 13.7039 mm], [17.0112 mm, 12.6666 mm], [17.7574 mm, 11.7574 mm], [18.6666 mm, 11.0112 mm], [19.7039 mm, 10.4567 mm], [20.8295 mm, 10.1153 mm], [22.0000 mm, 10.0000 mm]],
                            low: 0.0, high: 1.0, floor: 2 mm, scallop: 0.15 mm, tolerance: 0.02 mm)]);
    }
}
"""

BLOCK = (50.0, 50.0, 18.0)
TOLERANCE = 0.02
SCALLOP = 0.15


def arc(R, n=9):
    return [(22 - R * math.cos(math.radians(90 * i / (n - 1))), 16 - R * math.sin(math.radians(90 * i / (n - 1)))) for i in range(n)]

def poly_sdf(poly, r, z):
    """Signed distance in the plane [r, z] to a closed polygon (negative inside)."""
    P = np.array(poly, dtype=float)
    d = np.full(r.shape, np.inf)
    inside = np.zeros(r.shape, dtype=bool)
    for i in range(len(P)):
        a, b = P[i], P[(i + 1) % len(P)]
        e = b - a
        t = np.clip(((r - a[0]) * e[0] + (z - a[1]) * e[1]) / (e @ e), 0.0, 1.0)
        d = np.minimum(d, np.hypot(r - a[0] - t * e[0], z - a[1] - t * e[1]))
        cond = (a[1] > z) != (b[1] > z)
        xint = a[0] + (z - a[1]) * e[0] / np.where(e[1] == 0, 1e-300, e[1])
        inside ^= cond & (r < xint)
    return np.where(inside, -d, d)

def box_sdf(p, half):
    q = np.abs(p) - half
    return np.linalg.norm(np.maximum(q, 0.0), axis=1) + np.minimum(q.max(axis=1), 0.0)

HUB, SHROUD = arc(14), arc(6)
BODY = [(0, 0), (24, 0), (24, 2)] + HUB[::-1] + [(0, 16)]
PASSAGE = HUB + SHROUD[::-1]
DZ = -17.0  # the part's z = 0 in work coordinates: the block's top 1 mm over the part's 16 mm

def poly_project(poly, r, z):
    """The nearest point of the closed polygon's region (itself where inside) in the plane [r, z]."""
    P = np.array(poly, dtype=float)
    best = np.full(r.shape, np.inf)
    br, bz = r.copy(), z.copy()
    for i in range(len(P)):
        a, b = P[i], P[(i + 1) % len(P)]
        e = b - a
        t = np.clip(((r - a[0]) * e[0] + (z - a[1]) * e[1]) / (e @ e), 0.0, 1.0)
        qr, qz = a[0] + t * e[0], a[1] + t * e[1]
        d = np.hypot(r - qr, z - qz)
        m = d < best
        best = np.where(m, d, best)
        br, bz = np.where(m, qr, br), np.where(m, qz, bz)
    inside = poly_sdf(poly, r, z) <= 0.0
    return np.where(inside, r, br), np.where(inside, z, bz)


def on_passage(q):
    """The nearest point of the revolved passage: the nearest in the half-plane through q's radius."""
    r = np.hypot(q[:, 0], q[:, 1])
    u = np.stack([q[:, 0], q[:, 1]], axis=1) / np.maximum(r, 1e-12)[:, None]
    nr, nz = poly_project(PASSAGE, r, q[:, 2])
    return np.stack([u[:, 0] * nr, u[:, 1] * nr, nz], axis=1)


def turn(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def blade(q, k):
    """Blade k (its box cut by the passage), in the part's coordinates. Inside, the larger of the two (exact). Outside,
    near it, the nearest point found by alternating projections onto the box and the passage (Dykstra's), so it does
    not come out short of the truth by the blade's edges."""
    R = turn(math.radians(60 * k))
    def on_box(x):
        loc = x @ R  # into the blade's frame
        loc = np.clip(loc, [0.0, -0.6, 0.0], [30.0, 0.6, 20.0])
        return loc @ R.T
    loc = q @ R
    dbox = box_sdf(loc - [15.0, 0.0, 10.0], np.array([15.0, 0.6, 10.0]))
    dpas = poly_sdf(PASSAGE, np.hypot(q[:, 0], q[:, 1]), q[:, 2])
    loose = np.maximum(dbox, dpas)
    d = loose.copy()
    near = (loose > 0.0) & (loose < 4.0)
    if near.any():
        x = q[near]
        pa = np.zeros_like(x)
        pb = np.zeros_like(x)
        for _ in range(300):
            y = on_box(x + pa)
            pa = x + pa - y
            x_new = on_passage(y + pb)
            pb = y + pb - x_new
            done = np.abs(x_new - x).max() < 1e-10
            x = x_new
            if done:
                break
        d[near] = np.linalg.norm(q[near] - x, axis=1)
    return d


def part(q):
    body = poly_sdf(BODY, np.hypot(q[:, 0], q[:, 1]), q[:, 2])
    return np.minimum(body, np.minimum.reduce([blade(q, k) for k in range(6)]))


def sdf(pts):
    pts = np.asarray(pts, dtype=float).reshape(-1, 3)
    return part(pts - [0.0, 0.0, DZ])



def build(source: Path, out: Path) -> str:
    from daponte.cli import main

    text = io.StringIO()
    with mock.patch.dict(os.environ, {"DAPONTE_EVAL": "python"}), contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
        code = main(["build", "--python", str(source), "--out", str(out), "--clean"])
    assert code == 0, text.getvalue()[-3000:]
    return text.getvalue()


def window(text: str, i: int, after: int = 6) -> str:
    """`text` cut down to its header, the opening of the 5-axis step that line i is in, and that step's path from the
    rapid approach before line i to a few moves after it."""
    lines = text.split("\n")
    on = max(j for j in range(i) if lines[j].startswith("G43.5"))
    step = max(j for j in range(on) if lines[j].startswith("(STEP"))
    first = next(j for j, l in enumerate(lines) if l.startswith("(STEP"))
    start = max(j for j in range(on + 1, i) if lines[j].startswith("G0"))
    while start - 1 > on and lines[start - 1].startswith("G0"):
        start -= 1
    return "\n".join(lines[:first] + lines[step:on + 1] + lines[start:i + after + 1] + ["M30", "%"])


@unittest.skipIf(missing("@cad"), missing("@cad"))
class ImpellerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        src = cls.dir / "wheel.dp"
        src.write_text(SOURCE, encoding="utf-8")
        build(src, cls.dir / "out")
        cls.nc = (cls.dir / "out" / "make_job.nc").read_text(encoding="utf-8")
        cls.sheet = (cls.dir / "out" / "make_job.setup.md").read_text(encoding="utf-8")
        cls.replay = check(cls.nc, sdf, BLOCK, voxel=0.25)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_the_distance_field_is_the_cads_part(self):
        data = (self.dir / "out" / "parts_wheel.stl").read_bytes()
        n = struct.unpack("<I", data[80:84])[0]
        tris = np.frombuffer(data[84:84 + 50 * n], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("x", "<u2")]))["v"].reshape(-1, 3, 3).astype(float)
        rng = np.random.default_rng(6)
        k = rng.integers(0, len(tris), 1500)
        w = rng.dirichlet([1, 1, 1], 1500)
        p = (tris[k] * w[:, :, None]).sum(axis=1) + rng.normal(size=(1500, 3)) * 0.8
        f = part(p)
        p, f = p[f > 0.05], f[f > 0.05]  # outside the part, where the replay relies on it
        a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
        d = np.array([np.sqrt(((nearest_on_triangles(np.repeat(q[None], len(tris), 0), a, b, c) - q) ** 2).sum(1)).min() for q in p])
        # never further from the part than the mesh (a gouge would be missed); nearer by at most the STL's facets
        self.assertLess((f - d).max(), 1e-3)
        self.assertGreater((f - d).min(), -0.02)

    def test_no_gouge_no_holder_strike_no_rapid_through_stock(self):
        for step in (1, 2):
            got = self.replay[step]
            self.assertLessEqual(got["gouge"], TOLERANCE + 0.005, (step, got["gouge_at"]))
            self.assertGreater(got["holder"], 0.0, (step, got["holder_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))
            self.assertLess(got["holder_stock"], 1e-6, (step, got["holder_stock_at"]))

    def test_the_blades_are_finished_hub_to_shroud(self):
        # nothing stands on a blade, from 1.6 mm off the hub (a ball of radius 1.5 leaves the corner with it) out to
        # the shroud, round the turn
        at = self.replay["left_at"]
        q = at - [0.0, 0.0, DZ]
        r = np.hypot(q[:, 0], q[:, 1])
        body = poly_sdf(BODY, r, q[:, 2])
        blades = np.minimum.reduce([blade(q, k) for k in range(6)])
        on = (blades < body) & (body > 1.6) & (poly_sdf(PASSAGE, r, q[:, 2]) < -0.05)
        self.assertEqual(int(on.sum()), 0, at[on][:5])

    def test_the_tool_turns_with_the_passage(self):
        # on the slice's normal, leaning from it: out along the radius where the passage runs along the axis (the
        # inlet, high up), up along the axis where it runs out along the radius (the outlet, low down)
        moves = re.findall(r"G1 X(-?[\d.]+) Y(-?[\d.]+) Z(-?[\d.]+) I(-?[\d.]+) J(-?[\d.]+) K(-?[\d.]+)", self.nc)
        self.assertGreater(len(moves), 500)
        inlet, outlet = [], []
        for m in moves:
            x, y, z, i, j, k = map(float, m)
            r = math.hypot(x, y)
            radial = (i * x + j * y) / max(r, 1e-9)
            if z - DZ > 13.0 and r < 14.0:
                inlet.append((radial, k))
            if z - DZ < 6.0 and r > 19.0:
                outlet.append((radial, k))
        self.assertGreater(len(inlet), 20)
        self.assertGreater(len(outlet), 20)
        self.assertGreater(np.median([a for a, _ in inlet]), 0.7)
        self.assertGreater(np.median([k for _, k in outlet]), 0.7)

    def test_impeller_milling_is_refused_where_it_cannot_be_done(self):
        from test_mill3d_blades import evaluated

        self.assertIn("impeller milling takes a ball-nose end mill", evaluated(SOURCE.replace("const ball = mill3d.ball_mill(", "const ball = mill3d.flat_mill(")))
        self.assertIn("both from 0 (the hub) to 1 (the shroud)", evaluated(SOURCE.replace("low: 0.0, high: 1.0", "low: 0.6, high: 0.4")))
        a = SOURCE.index("shroud: [") + len("shroud: ")
        b = SOURCE.index("]],", a) + 2
        self.assertIn("at least two [r, z] points", evaluated(SOURCE[:a] + "[[16 mm, 16 mm]]" + SOURCE[b:]))

    def test_the_program_and_its_sheet(self):
        self.assertIn("G43.5 H2", self.nc)
        self.assertRegex(self.sheet, r"point-mill the passages from 0 to 1 of the way from hub to shroud: \d+ slices on \d+ spans")

    def test_a_planted_gouge_is_caught(self):
        # one finishing move pushed 0.1 mm into the part along the surface's normal. A whole replay takes an hour, so
        # both programs are cut to the path around that move, and the clean one's window shows nothing: the plant is
        # what is caught, not the cut
        bad = plant(self.nc, sdf, 1.5, depth=0.1)
        i = next(j for j, (x, y) in enumerate(zip(bad.split("\n"), self.nc.split("\n"))) if x != y)
        clean = check(window(self.nc, i), sdf, BLOCK, voxel=1.0)  # the gouge is measured against the part, not the voxels
        got = check(window(bad, i), sdf, BLOCK, voxel=1.0)
        self.assertLessEqual(clean[2]["gouge"], 0.02 + 0.005)
        self.assertGreater(got[2]["gouge"], 0.09)


if __name__ == "__main__":
    unittest.main()
