"""std.mill3d bull-nose end mills (roadmap item 188f): the drop-cutter for a flat end with a rounded corner, and
roughing with one.

The drop is checked against brute force: the tool's lowest safe height over a set of triangles found by testing
its true shape (a disc of radius R - c swept by a ball of radius c) at thousands of points of every triangle. The
roughing is replayed by tests/mill3d_check.py, which knows only the G-code, the tool's shape and the part's true
heights, worked out here from its shapes.
"""

from __future__ import annotations

import math
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from mill3d_check import check
from needs_tools import missing
from test_mill3d import BLOCK, TOLERANCE, boss, build

SOURCE = """module boss {
    export @cad module parts {
        import std.cad as cad;
        const plate = cad.box([30 mm, 30 mm, 6 mm]);
        const capped = cad.union(plate, cad.translate(cad.sphere_cap(radius: 10 mm, height: 5 mm), z: 3 mm));
        export const boss = cad.cut(capped, cad.translate(cad.cylinder(radius: 4 mm, height: 4 mm), x: 9.5 mm, y: -9.5 mm, z: 2 mm));
    }
    export @fabricate(process: cnc) module make {
        import std.mill3d as mill3d;
        const vmc = mill3d.machine(name: "VMC", travel: [400 mm, 300 mm, 200 mm], max_spindle: 12000 rpm, max_feed: 6000 [mm/min], power: 5.5 kW);
        const block = mill3d.block(size: [36 mm, 36 mm, 16 mm], material: "6061-t6");
        export const job = mill3d.job(part: parts.boss, stock: block, machine: vmc, steps: [
            mill3d.rough(tool: mill3d.bull_mill(number: 1, diameter: 6 mm, corner: 1 mm))]);
    }
}
"""


def bull_floor(tris: np.ndarray, x: float, y: float, R: float, c: float, n: int = 60) -> float:
    """Brute force: the lowest tip height at (x, y) where a bull-nose (radius R, corner c) touches no triangle,
    found from n x n points of each triangle (a lower bound on the true height, which it approaches as n grows)."""
    best = -1e9
    u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n))
    keep = u + v <= 1.0
    u, v = u[keep], v[keep]
    for t in tris:
        p = t[0] + u[:, None] * (t[1] - t[0]) + v[:, None] * (t[2] - t[0])
        d = np.hypot(p[:, 0] - x, p[:, 1] - y)
        k = np.clip(d - (R - c), 0.0, c)
        bottom = c - np.sqrt(np.maximum(c * c - k * k, 0.0))
        ok = d <= R
        if ok.any():
            best = max(best, float((p[ok, 2] - bottom[ok]).max()))
    return best


class DropTest(unittest.TestCase):
    def test_the_bull_nose_drop_against_brute_force(self):
        from daponte.cad_drop import heights

        rng = np.random.default_rng(20261217)
        worst_under, worst_over = 0.0, 0.0
        for _ in range(40):
            tris = rng.uniform([-4, -4, -2], [4, 4, 2], size=(3, 3, 3))
            x, y = rng.uniform(-2, 2, size=2)
            got = float(heights(tris, np.array([x]), np.array([y]), 3.0, False, -1e9, corner=1.0)[0])
            want = bull_floor(tris, x, y, 3.0, 1.0)
            if want < -1e8 or got < -1e8:
                continue
            worst_under = max(worst_under, want - got)  # the tool below a touching point: a gouge
            worst_over = max(worst_over, got - want)
        self.assertLess(worst_under, 1e-9)
        self.assertLess(worst_over, 5e-3)  # the brute force's own sampling slack

    def test_the_brute_force_catches_a_tool_too_low(self):
        # a bigger corner sits lower: taken for a corner of 1 mm, it would gouge, and the check must say so
        from daponte.cad_drop import heights

        rng = np.random.default_rng(20261217)
        worst = 0.0
        for _ in range(40):
            tris = rng.uniform([-4, -4, -2], [4, 4, 2], size=(3, 3, 3))
            x, y = rng.uniform(-2, 2, size=2)
            got = float(heights(tris, np.array([x]), np.array([y]), 3.0, False, -1e9, corner=2.0)[0])
            want = bull_floor(tris, x, y, 3.0, 1.0)
            if want > -1e8 and got > -1e8:
                worst = max(worst, want - got)
        self.assertGreater(worst, 0.05)

    def test_the_limits_are_the_ball_and_the_flat(self):
        from daponte.cad_drop import heights

        rng = np.random.default_rng(7)
        tris = rng.uniform([-4, -4, -2], [4, 4, 2], size=(12, 3, 3))
        xs, ys = rng.uniform(-2, 2, size=(2, 50))
        ball = heights(tris, xs, ys, 3.0, True, -1e9)
        flat = heights(tris, xs, ys, 3.0, False, -1e9)
        self.assertLess(np.abs(heights(tris, xs, ys, 3.0, False, -1e9, corner=3.0) - ball).max(), 1e-9)
        self.assertLess(np.abs(heights(tris, xs, ys, 3.0, False, -1e9, corner=1e-7) - flat).max(), 1e-5)


@unittest.skipIf(missing("@cad"), missing("@cad"))
class RoughTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        src = cls.dir / "bull.dp"
        src.write_text(SOURCE, encoding="utf-8")
        build(src, cls.dir / "out")
        cls.nc = (cls.dir / "out" / "make_job.nc").read_text(encoding="utf-8")
        cls.sheet = (cls.dir / "out" / "make_job.setup.md").read_text(encoding="utf-8")
        cls.replay = check(cls.nc, boss, BLOCK)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_the_tool_is_named_with_its_corner(self):
        self.assertIn("bull-nose end mill ⌀6 mm (corner R1 mm)", self.nc)
        self.assertIn("bull-nose end mill ⌀6 mm (corner R1 mm)", self.sheet)

    def test_no_gouge_and_no_rapid_through_stock(self):
        got = self.replay[1]
        self.assertLessEqual(got["normal"], TOLERANCE + 0.002, got["gouge_at"])
        self.assertLess(got["rapid"], 1e-6, got["rapid_at"])

    def test_it_leaves_the_allowance_and_its_corner_no_more(self):
        top, part = self.replay[1]["top"], self.replay["part"]
        left = top - part
        # the allowance, less the roughing path's tolerance (0.01 mm): on a curved top the bull's path is a hump,
        # and a straight move between its points dips below it by up to that (the flat end sits flat there)
        self.assertGreaterEqual(left.min(), 0.3 - 0.01 - 0.003)
        from scipy.ndimage import maximum_filter

        # away from the walls: at most a rest level, the allowance, and the corner's fillet at the foot of a step
        away = np.abs(maximum_filter(part, size=11) - part) < 1e-9
        self.assertLessEqual(left[away].max(), 0.8 + 0.3 + 1.0 + 0.05)

    def test_a_bull_nose_goes_deeper_on_a_slope_than_a_flat_one(self):
        # the dome's slope: the flat end's rim strikes the slope where the bull's round corner does not
        flat = check(self.nc.replace("bull-nose end mill ⌀6 mm (corner R1 mm)", "flat end mill ⌀6 mm"), boss, BLOCK)
        self.assertGreater(flat[1]["gouge"], 0.05)  # the same path with a sharp corner cuts the part

    def test_a_corner_as_big_as_the_radius_is_refused(self):
        from daponte.cli import main
        import contextlib
        import io

        src = self.dir / "bad.dp"
        src.write_text(SOURCE.replace("corner: 1 mm", "corner: 3 mm"), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["check", "--python", str(src)])
        text = out.getvalue()
        if code == 0:  # the corner is checked when the job is built
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = main(["build", "--python", str(src), "--out", str(self.dir / "bad")])
            text = out.getvalue()
        self.assertNotEqual(code, 0)
        self.assertIn("ball-nose (mill3d.ball_mill)", text)


if __name__ == "__main__":
    unittest.main()
