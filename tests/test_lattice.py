"""Lattices for powder-bed printing (roadmap item 189; std.lattice, written in Da Ponte). Checked against independent
working:

- every mesh is closed: each edge is used by exactly two triangles, once each way, and no triangle has no area;
- every triangle faces outwards (the mesh's volume is positive and equals the reported one) and the box comes out
  exactly (its bounding box);
- the volume against the solid's own definition, sampled here on a fine grid with numpy: a gyroid sheet's signed
  distance within half its wall, struts' distance from their axes (the neighbouring cells' struts included), and a
  std.heat gyroid core's level set against the solid share std.heat rates it with;
- the STL bytes read back with struct: header, count, 50 bytes a triangle, the same corners to float precision.

The Python evaluator is slow on meshes, so the cases here are a cell or two on a coarse grid; the volume
tolerances allow for the grid (the error falls as the grid squared: about 4 % at 12 steps a cell, 1 % at 24)."""

import struct
import unittest
from collections import Counter

from helpers import check_text, evaluate, values

try:
    import numpy as np
except ImportError:  # numpy is only for the independent volumes
    np = None


def src(body: str) -> str:
    return "module t {\n    import std.lattice as lattice;\n    import std.heat as heat;\n    " + \
        body.replace("\n", "\n    ") + "\n}\n"


def codes(body: str) -> list:
    r = check_text(src(body))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def num(x):
    return x.n if hasattr(x, "n") else x


def field(rec, name):
    return rec.fields[name]


def tris_of(rec):
    t = [num(v) for v in field(rec, "triangles")]
    return [t[i:i + 9] for i in range(0, len(t), 9)]


def closed(tris):
    """(unmatched directed edges, triangles with no area) of a triangle soup, its corners welded at 1e-7 mm."""
    key = {}
    edges = Counter()
    flat = 0
    for t in tris:
        ids = []
        for c in range(3):
            p = tuple(round(v * 1e7) for v in t[3 * c:3 * c + 3])
            ids.append(key.setdefault(p, len(key)))
        ux, uy, uz = (t[3 + i] - t[i] for i in range(3))
        vx, vy, vz = (t[6 + i] - t[i] for i in range(3))
        n = ((uy * vz - uz * vy) ** 2 + (uz * vx - ux * vz) ** 2 + (ux * vy - uy * vx) ** 2) ** 0.5
        flat += n < 1e-12
        for i in range(3):
            edges[(ids[i], ids[(i + 1) % 3])] += 1
    bad = sum(1 for (a, b), c in edges.items() if c != 1 or edges.get((b, a), 0) != 1)
    return bad, flat


def volume(tris):
    v = 0.0
    for t in tris:
        a, b, c = t[0:3], t[3:6], t[6:9]
        v += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
              + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
    return v


def grid(size, n):
    xs = [(np.arange(int(n * s / min(size))) + 0.5) / int(n * s / min(size)) * s for s in size]
    return np.meshgrid(*xs, indexing="ij")


def gyroid(X, Y, Z, a):
    x, y, z = (2 * np.pi * c / a for c in (X, Y, Z))
    sx, cx, sy, cy, sz, cz = np.sin(x), np.cos(x), np.sin(y), np.cos(y), np.sin(z), np.cos(z)
    g = sx * cy + sy * cz + sz * cx
    gr = np.maximum(np.sqrt((cx * cy - sz * sx) ** 2 + (cy * cz - sx * sy) ** 2 + (cz * cx - sy * sz) ** 2), 0.2)
    return g, gr * 2 * np.pi / a


def bcc_share(size, a, r, n=160):
    """The share of a box inside bcc struts (corners to the centre of every cell), by sampling."""
    X, Y, Z = grid(size, n)
    P = np.stack([X / a % 1, Y / a % 1, Z / a % 1], -1)
    best = np.full(X.shape, 1e9)
    for ox in (-1, 0, 1):
        for oy in (-1, 0, 1):
            for oz in (-1, 0, 1):
                A = np.array([0.5 + ox, 0.5 + oy, 0.5 + oz])
                for c in [(i, j, k) for i in (0, 1) for j in (0, 1) for k in (0, 1)]:
                    B = np.array(c, float) + np.array([ox, oy, oz])
                    d = B - A
                    t = np.clip(((P - A) @ d) / (d @ d), 0, 1)
                    q = P - A - t[..., None] * d
                    best = np.minimum(best, np.sqrt((q * q).sum(-1)))
    return float((best * a <= r).mean())


SHEET = 'export const s = lattice.sheet("gyroid", x: 5 mm, y: 4 mm, z: 3 mm, cell: 4 mm, wall: 0.3 mm, steps: 12);\n'
STRUTS = 'export const b = lattice.struts("bcc", x: 4 mm, y: 4 mm, z: 4 mm, cell: 4 mm, diameter: 0.8 mm, steps: 12);\n'
CORE = ('const core = heat.gyroid(length: 150 mm, width: 300 mm, height: 300 mm, cell: 3 mm, wall: 0.3 mm);\n'
        'export const c = lattice.core(core, x: some(3 mm), y: some(3 mm), z: some(3 mm), steps: 12);\n'
        'export const whole = core;\n')


class Lattices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        got = values(src(SHEET + STRUTS + CORE + 'export const sok = lattice.check(s);\n'
                         'export const bok = lattice.check(b);\nexport const cok = lattice.check(c);\n'
                         'export const bytes = lattice.stl(b);\n'))
        cls.got = {k.split(".")[-1]: v for k, v in got.items()}

    def test_meshes_are_closed_and_face_out(self):
        for name, size in (("s", (5, 4, 3)), ("b", (4, 4, 4)), ("c", (3, 3, 3))):
            with self.subTest(name):
                rec = self.got[name]
                tris = tris_of(rec)
                self.assertEqual(num(field(rec, "count")), len(tris))
                self.assertEqual(closed(tris), (0, 0))
                v = volume(tris)
                self.assertGreater(v, 0)
                self.assertAlmostEqual(num(field(rec, "volume")) * 1e9, v, delta=1e-6 * v)     # mm^3
                pts = [t[i:i + 3] for t in tris for i in (0, 3, 6)]
                for d in range(3):
                    self.assertAlmostEqual(min(p[d] for p in pts), 0, places=9)
                    self.assertAlmostEqual(max(p[d] for p in pts), size[d], places=9)

    @unittest.skipIf(np is None, "numpy is needed for the independent volumes")
    def test_volumes_against_the_definitions(self):
        X, Y, Z = grid((5, 4, 3), 120)
        g, gr = gyroid(X, Y, Z, 4.0)
        sheet = float((np.abs(g / gr) <= 0.15).mean())
        self.assertAlmostEqual(num(field(self.got["s"], "solid")) / sheet, 1, delta=0.05)
        self.assertAlmostEqual(num(field(self.got["b"], "solid")) / bcc_share((4, 4, 4), 4.0, 0.4), 1, delta=0.05)
        # the core's sheet is the level set std.heat rated: its solid share is the core's own
        core = self.got["whole"]
        phi = num(field(core, "mass")) / (num(field(core, "length")) * num(field(core, "width"))
                                          * num(field(core, "height")) * 8440)                # Inconel 625
        X, Y, Z = grid((3, 3, 3), 120)
        g, _ = gyroid(X, Y, Z, 3.0)
        level = num(field(core, "level"))
        self.assertAlmostEqual(float((np.abs(g) <= level).mean()) / phi, 1, delta=0.01)
        self.assertAlmostEqual(num(field(self.got["c"], "solid")) / phi, 1, delta=0.05)

    def test_stl_bytes(self):
        b = bytes(num(x) for x in self.got["bytes"])
        tris = tris_of(self.got["b"])
        self.assertTrue(b[:80].startswith(b"Da Ponte std.lattice: bcc"))
        n = struct.unpack("<I", b[80:84])[0]
        self.assertEqual(n, len(tris))
        self.assertEqual(len(b), 84 + 50 * n)
        for k in (0, n // 2, n - 1):
            rec = struct.unpack("<12fH", b[84 + 50 * k:84 + 50 * (k + 1)])
            for i in range(9):
                self.assertAlmostEqual(rec[3 + i], tris[k][i], delta=1e-6 * max(1.0, abs(tris[k][i])))
            t = tris[k]
            u = [t[3 + i] - t[i] for i in range(3)]
            w = [t[6 + i] - t[i] for i in range(3)]
            nrm = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]]
            ln = sum(c * c for c in nrm) ** 0.5
            for i in range(3):
                self.assertAlmostEqual(rec[i], nrm[i] / ln, delta=1e-6)
            self.assertEqual(rec[12], 0)

    def test_checks(self):
        self.assertEqual(self.got["sok"].status, "pass")       # gyroid, 4 mm cells, 0.3 mm wall
        self.assertIn("Hao", self.got["sok"].message)
        self.assertEqual(self.got["cok"].status, "pass")       # the core's 0.26 mm thinnest wall
        self.assertEqual(self.got["bok"].status, "unknown")    # bcc struts lean 35.3 degrees
        self.assertIn("lean less than 45 deg", self.got["bok"].message)

    def test_mistakes(self):
        self.assertIn("LATTICE_INVALID", codes(
            'export const s = lattice.sheet("gyroid", x: 4 mm, y: 4 mm, z: 4 mm, cell: 4 mm, wall: 1.2 mm);'))
        self.assertIn("LATTICE_INVALID", codes(
            'export const s = lattice.sheet("schwarz", x: 4 mm, y: 4 mm, z: 4 mm, cell: 4 mm, wall: 0.3 mm);'))
        self.assertIn("LATTICE_INVALID", codes(
            'export const s = lattice.struts("bcc", x: 4 mm, y: 4 mm, z: 4 mm, cell: 4 mm, diameter: 0.8 mm, steps: 6);'))
        self.assertIn("LATTICE_TOO_LARGE", codes(
            'export const s = lattice.sheet("gyroid", x: 300 mm, y: 300 mm, z: 150 mm, cell: 3 mm, wall: 0.3 mm);'))
        self.assertIn("LATTICE_INVALID", codes(
            'const core = heat.checkerboard(length: 100 mm, width: 60 mm, height: 60 mm, channel: 1.5 mm, wall: 0.3 mm);\n'
            'export const s = lattice.core(core, x: some(3 mm), y: some(3 mm), z: some(3 mm));'))


if __name__ == "__main__":
    unittest.main()
