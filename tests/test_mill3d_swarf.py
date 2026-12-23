"""std.mill3d's flank milling (roadmap item 188c): the side of a flat end mill finishes a twisted, tapering post's
walls on a 5-axis mill with a trunnion table, all five axes moving together under tool centre point control.

The post is a ruled loft from a rounded square at its foot to a smaller one turned 10 degrees at its top, so each wall
twists: no line's offset fits it exactly, and the planner has to keep what the tool's side cuts in and leaves both
within the tolerance. The program is replayed by tests/mill5_check.py, which knows only the G-code (G43.5's tool tip
and axis included) and the post's exact distance field, worked out here from its outlines (not from the CAD): every
move of the tool's real shape is swept through a voxel model of the block. So these tests catch a gouge, a holder
striking the part or the stock, a rapid through stock, or wall left behind, however the planner came to it.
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

PARTS = """    export @cad module parts {
        import std.cad as cad;
        fn pt(x: Length, y: Length, turn: Angle) -> Array<Length> = [x * cos(turn) - y * sin(turn), x * sin(turn) + y * cos(turn)];
        // a square 2h across, its corners rounded to rc, turned `turn`, at height z
        fn section(h: Length, rc: Length, turn: Angle, z: Length) -> Sketch {
            const e = h - rc;
            const m = rc * 0.7071067811865476;
            return cad.on(cad.outline(start: pt(h, -e, turn), segments: [
                cad.line(to: pt(h, e, turn)), cad.arc(to: pt(e, h, turn), through: pt(e + m, e + m, turn)),
                cad.line(to: pt(-e, h, turn)), cad.arc(to: pt(-h, e, turn), through: pt(-e - m, e + m, turn)),
                cad.line(to: pt(-h, -e, turn)), cad.arc(to: pt(-e, -h, turn), through: pt(-e - m, -e - m, turn)),
                cad.line(to: pt(e, -h, turn)), cad.arc(to: pt(h, -e, turn), through: pt(e + m, -e - m, turn))]), plane: "xy", at: z);
        }
        export const post = cad.union(cad.translate(cad.box([30 mm, 30 mm, 3 mm]), z: -1.5 mm),
            cad.loft([section(9 mm, 3 mm, 0 deg, 0 mm), section(6 mm, 2 mm, 10 deg, 15 mm)], ruled: true));
    }
"""

SOURCE = """module post {
""" + PARTS + """    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const umc = mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg], max_spindle: 12000 rpm, max_feed: 6000 [mm/min], power: 7.5 kW);
        const rougher = mill3d.flat_mill(number: 1, diameter: 6 mm, reach: 22 mm, holder: 16 mm);
        const side = mill3d.flat_mill(number: 3, diameter: 4 mm, reach: 22 mm, holder: 12 mm);
        export const job = mill3d.job(part: parts.post, stock: mill3d.block(size: [32 mm, 32 mm, 19 mm], material: "6061-t6"), machine: umc, steps: [
            mill3d.rough(tool: rougher, stepdown: 3 mm),
            mill3d.swarf(tool: side, low: 0 mm, high: 15 mm, tolerance: 0.02 mm)]);
    }
}
"""

# the refusals need only the flank step (each is refused before or while it is planned)
FLANK_ONLY = SOURCE.replace("            mill3d.rough(tool: rougher, stepdown: 3 mm),\n", "")
assert FLANK_ONLY != SOURCE

BLOCK = (32.0, 32.0, 19.0)
TOLERANCE = 0.02
H, TWIST = 15.0, 10.0


def outline(h, rc, turn):
    """The rounded square's 8 edges, from (h, -e) round anticlockwise, each a function of a fraction w of it."""
    e = h - rc
    c, s = math.cos(turn), math.sin(turn)
    corners = [(e, e, 0.0), (-e, e, 90.0), (-e, -e, 180.0), (e, -e, 270.0)]
    sides = [(h, -e, h, e), (e, h, -e, h), (-h, e, -h, -e), (-e, -h, e, -h)]

    def at(j, w):
        if j % 2 == 0:
            x0, y0, x1, y1 = sides[j // 2]
            x, y = x0 + (x1 - x0) * w, y0 + (y1 - y0) * w
        else:
            cx, cy, a0 = corners[j // 2]
            a = np.radians(a0 + 90.0 * w)
            x, y = cx + rc * np.cos(a), cy + rc * np.sin(a)
        return np.stack([x * c - y * s, x * s + y * c], axis=-1)
    return at


def post_distance():
    """The part's signed distance in work coordinates (X0 Y0 the block's centre, Z0 its top; the post's foot 16 mm
    down, on a 3 mm plate on the block's floor, and the fixture under the block 1 mm wider each side). The wall is
    Open CASCADE's ruled loft: each edge of the foot joined by straight lines to its partner at the top at equal
    fractions (a side's by length, a corner's by angle). Its distance is found by projecting onto that surface
    (seeded from a fine sampling, refined by a shrinking pattern search), exact to about 1e-6 mm near it."""
    from scipy.spatial import cKDTree

    foot, top = outline(9.0, 3.0, 0.0), outline(6.0, 2.0, math.radians(TWIST))

    def S(u, v):
        u = np.mod(u, 8.0)
        j = np.minimum(np.floor(u).astype(int), 7)
        w = u - j
        b, t = np.zeros(u.shape + (2,)), np.zeros(u.shape + (2,))
        for k in range(8):
            m = j == k
            if m.any():
                b[m], t[m] = foot(k, w[m]), top(k, w[m])
        return np.concatenate([b * (1 - v)[..., None] + t * v[..., None], (v * H)[..., None]], axis=-1)

    us, vs = np.meshgrid(np.linspace(0, 8, 1601)[:-1], np.linspace(0, 1, 201))
    us, vs = us.ravel(), vs.ravel()
    tree = cKDTree(S(us, vs))
    rim = S(np.linspace(0, 8, 2001)[:-1], np.ones(2000))[:, :2]

    def project(q):
        d0, k = tree.query(q)
        u, v = us[k].copy(), vs[k].copy()
        best = np.linalg.norm(S(u, v) - q, axis=1)
        near = d0 < 1.0  # elsewhere the sampling (0.04 mm) is near enough
        if near.any():
            qn, un, vn, bn = q[near], u[near], v[near], best[near]
            su, sv = np.full(len(qn), 8.0 / 1600), np.full(len(qn), 1.0 / 200)
            for _ in range(30):
                moved = np.zeros(len(qn), bool)
                for du, dv in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                    uu, vv = un + du * su, np.clip(vn + dv * sv, 0.0, 1.0)
                    d = np.linalg.norm(S(uu, vv) - qn, axis=1)
                    m = d < bn - 1e-15
                    un[m], vn[m], bn[m] = uu[m], vv[m], d[m]
                    moved |= m
                su, sv = np.where(moved, su, su / 2), np.where(moved, sv, sv / 2)
            u[near], v[near], best[near] = un, vn, bn
        return u, v, best

    def inside_rim(xy):
        x, y = xy[:, 0], xy[:, 1]
        inside = np.zeros(len(xy), bool)
        px, py = rim[:, 0], rim[:, 1]
        qx, qy = np.roll(px, -1), np.roll(py, -1)
        for i in range(len(rim)):
            inside ^= ((py[i] > y) != (qy[i] > y)) & (x < (qx[i] - px[i]) * (y - py[i]) / (qy[i] - py[i] + 1e-300) + px[i])
        return inside

    def post(p):
        out = np.full(len(p), 1e9)
        near = (p[:, 2] > -2.0) & (p[:, 2] < H + 2.0)
        q = p[near]
        if len(q):
            u, v, d = project(q)
            e = 1e-6
            n = np.cross(S(u + e, v) - S(u - e, v), S(u, np.clip(v + e, 0, 1)) - S(u, np.clip(v - e, 0, 1)))  # outward
            z = q[:, 2]
            out_side = np.einsum("ij,ij->i", q - S(u, v), n) > 0
            res = np.where(out_side, d, -np.minimum(d, H - z))
            above = z > H
            if above.any():
                res[above] = np.where(inside_rim(q[above, :2]), z[above] - H, d[above])
            below = z < 0
            res[below] = np.maximum(res[below], -z[below])
            out[near] = res
        return out

    def box(p, centre, half):
        q = np.abs(p - np.array(centre)) - np.array(half)
        m = np.maximum(q, 0.0)
        return np.sqrt(np.einsum("ij,ij->i", m, m)) + np.minimum(q.max(axis=1), 0.0)

    def sdf(p):
        p = np.asarray(p, dtype=float).reshape(-1, 3)
        local = p - np.array([0.0, 0.0, -16.0])
        return np.minimum.reduce([post(local), box(p, (0, 0, -17.5), (15, 15, 1.5)), box(p, (0, 0, -69.0), (17, 17, 50))])
    return sdf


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
class SwarfTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        src = cls.dir / "post.dp"
        src.write_text(SOURCE, encoding="utf-8")
        build(src, cls.dir / "out")
        cls.nc = (cls.dir / "out" / "make_job.nc").read_text(encoding="utf-8")
        cls.sheet = (cls.dir / "out" / "make_job.setup.md").read_text(encoding="utf-8")
        sdf = post_distance()
        cls.sdf = staticmethod(sdf)
        cls.replay = check(cls.nc, sdf, BLOCK, voxel=0.3)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_the_distance_field_is_right(self):
        # on the foot's side, at its middle; in the plate; inside the post; above its top
        got = self.sdf(np.array([[9.0, 0.0, -16.0 + 1e-9], [9.5, 9.5, -17.0], [0.0, 0.0, -8.0], [0.0, 0.0, 0.0]]))
        self.assertAlmostEqual(got[0], 0.0, places=5)
        self.assertAlmostEqual(got[1], -1.0, places=9)  # 1 mm under the plate's top
        self.assertLess(got[2], -5.0)
        self.assertAlmostEqual(got[3], 1.0, places=6)

    def test_no_step_cuts_into_the_part_or_strikes_it_or_rapids_through_stock(self):
        for step in (1, 2):
            got = self.replay[step]
            self.assertLessEqual(got["gouge"], TOLERANCE + 0.002, (step, got["gouge_at"]))
            self.assertGreaterEqual(got["holder"], 0.5 - 0.002, (step, got["holder_at"]))
            self.assertLess(got["rapid"], 1e-6, (step, got["rapid_at"]))
            self.assertLess(got["holder_stock"], 1e-6, (step, got["holder_stock_at"]))

    def test_the_walls_are_finished(self):
        # what is left stands only at the walls' foot (the strip under the tool's rim the sheet tells of) and on the
        # plate (the floor's allowance), none up the walls
        left, at = self.replay["left"], self.replay["left_at"]
        wall = at[:, 2] > -16.0 + 1.0
        self.assertEqual(int(wall.sum()), 0, at[wall][:5])
        self.assertRegex(self.sheet, r"rim of the tool's end stays above")

    def test_the_program_turns_tool_centre_point_control_on_and_off(self):
        lines = self.nc.split("\n")
        on = next(i for i, l in enumerate(lines) if l.startswith("G43.5"))
        off = max(i for i, l in enumerate(lines) if l.startswith("G49"))
        self.assertTrue(any(l.startswith("G49") for l in lines[:on]))
        self.assertGreater(off, on)
        moves = [l for l in lines[on + 1:off] if re.match(r"G[01] ", l)]
        self.assertGreater(len(moves), 100)
        for l in moves:
            self.assertRegex(l, r"X-?[\d.]+ Y-?[\d.]+ Z-?[\d.]+ I-?[\d.]+ J-?[\d.]+ K-?[\d.]+", l)
        tail = "\n".join(lines[off:])
        self.assertIn("G91 G28 Z0", tail)
        self.assertIn("A0 C0", tail)

    def test_a_planted_gouge_is_caught(self):
        lines = self.nc.split("\n")
        on = next(i for i, l in enumerate(lines) if l.startswith("G43.5"))
        cuts = [i for i, l in enumerate(lines) if i > on and l.startswith("G1") and " I" in l]
        i = cuts[len(cuts) // 2]
        x, y = (float(re.search(w + r"(-?[\d.]+)", lines[i]).group(1)) for w in ("X", "Y"))
        k = 0.1 / math.hypot(x, y)  # 0.1 mm toward the post's axis
        bad = re.sub(r"X-?[\d.]+ Y-?[\d.]+", f"X{x * (1 - k):.4f} Y{y * (1 - k):.4f}", lines[i])
        # the stock's voxels coarse: only the gouge is wanted
        got = check("\n".join(lines[:i] + [bad] + lines[i + 1:]), self.sdf, BLOCK, voxel=1.0)
        self.assertGreater(got[2]["gouge"], 0.05)

    def test_flank_milling_is_refused_where_it_cannot_be_done(self):
        # a 3-axis machine; a table that tilts too little; a tool too short; a ball-nose
        three = FLANK_ONLY.replace('mill3d.trunnion(name: "UMC", travel: [500 mm, 400 mm, 400 mm], tilt: [-35 deg, 120 deg],',
                                   'mill3d.machine(name: "VMC", travel: [500 mm, 400 mm, 400 mm],')
        self.assertIn("flank milling needs a 5-axis one", evaluated(three))
        out = evaluated(FLANK_ONLY.replace("tilt: [-35 deg, 120 deg]", "tilt: [-5 deg, 5 deg]"))
        self.assertIn("MACHINING_SETUP_INVALID", out)
        self.assertIn("table tilts at most", out)
        out = evaluated(FLANK_ONLY.replace("diameter: 4 mm, reach: 22 mm", "diameter: 4 mm, reach: 12 mm"))
        self.assertIn("MACHINING_TOOL_INVALID", out)
        self.assertIn("use a longer tool", out)
        self.assertIn("flank milling takes a flat end mill", evaluated(FLANK_ONLY.replace("const side = mill3d.flat_mill(", "const side = mill3d.ball_mill(")))

    def test_a_wall_too_twisted_for_the_tool_or_not_ruled_is_refused(self):
        # turned 40 degrees, the walls twist more than a 4 mm tool's side can follow within 0.02 mm
        out = evaluated(FLANK_ONLY.replace("section(6 mm, 2 mm, 10 deg, 15 mm)", "section(6 mm, 2 mm, 40 deg, 15 mm)"))
        self.assertIn("MACHINING_GOUGE", out)
        self.assertRegex(out, r"twist more than a ⌀4 mm tool")
        # a smooth loft (not ruled) through three sections bulges: its walls are not straight lines
        out = evaluated(FLANK_ONLY.replace(
            "cad.loft([section(9 mm, 3 mm, 0 deg, 0 mm), section(6 mm, 2 mm, 10 deg, 15 mm)], ruled: true)",
            "cad.loft([section(9 mm, 3 mm, 0 deg, 0 mm), section(9 mm, 3 mm, 5 deg, 7.5 mm), section(6 mm, 2 mm, 10 deg, 15 mm)])"))
        self.assertIn("MACHINING_GOUGE", out)
        self.assertIn("is not made of straight lines", out)


if __name__ == "__main__":
    unittest.main()
