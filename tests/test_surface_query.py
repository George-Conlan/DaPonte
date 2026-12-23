"""std.cad's surface queries (src/daponte/surface_query.py, item 188g) against answers worked out without them.

The index (points in cubes, triangles in 1 mm cubes) must change nothing: every answer is compared with a brute
force over all triangles or all points. The nearest point on a triangle is compared with the nearest of a fine
grid of points over it, which shares no code with it. The sign is compared with the octahedron's own inside test
(|x| + |y| + |z| < 10). And each check is shown able to fail on a planted fault.
"""
import math
import random
import unittest

import helpers  # noqa: F401
from daponte import surface_query as sq

CORNERS = [(10, 0, 0), (-10, 0, 0), (0, 10, 0), (0, -10, 0), (0, 0, 10), (0, 0, -10)]
FACES = [(0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4), (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5)]


def sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def dist(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def normal(t):
    u, v = sub(t[1], t[0]), sub(t[2], t[0])
    n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    k = math.sqrt(sum(x * x for x in n)) or 1.0
    return [x / k for x in n]


def octahedron(split: int):
    """The octahedron's faces cut into split^2 triangles each (many small triangles, as a mesh has)."""
    out = []
    for f in FACES:
        a, b, c = (list(map(float, CORNERS[i])) for i in f)
        at = lambda i, j: [a[q] + (b[q] - a[q]) * i / split + (c[q] - a[q]) * j / split for q in range(3)]
        for i in range(split):
            for j in range(split - i):
                out.append([at(i, j), at(i + 1, j), at(i, j + 1)])
                if i + j + 1 < split:
                    out.append([at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)])
    return out


def sampled(tris, h):
    """Points over each triangle at most about h apart, [x, y, z, nx, ny, nz, triangle] (as std.mill3d samples)."""
    out = []
    for ti, t in enumerate(tris):
        n = normal(t)
        m = max(1, math.ceil(max(dist(t[0], t[1]), dist(t[1], t[2]), dist(t[2], t[0])) / h))
        for i in range(m + 1):
            for j in range(m + 1 - i):
                w = [i / m, j / m]
                p = [t[0][q] + (t[1][q] - t[0][q]) * w[0] + (t[2][q] - t[0][q]) * w[1] for q in range(3)]
                out.append(p + n + [float(ti)])
    return out


def grid_nearest(p, t, m=60):
    """The nearest of a grid of points over triangle t: within its spacing of the true nearest distance."""
    best = 1e18
    for i in range(m + 1):
        for j in range(m + 1 - i):
            x = [t[0][q] + (t[1][q] - t[0][q]) * i / m + (t[2][q] - t[0][q]) * j / m for q in range(3)]
            best = min(best, dist(p, x))
    return best


def brute_nearest(tris, q, reach):
    """Every triangle, no index: the least distance to any of them."""
    return min(dist(q, sq._nearest_on(q, *t)) for t in tris)


def brute_shank(pts, ctr, a, r, length):
    worst = -1e9
    for p in pts:
        w = sub(p, ctr)
        up = sum(w[i] * a[i] for i in range(3))
        if 0.0 <= up <= length:
            side = math.sqrt(max(sum(x * x for x in w) - up * up, 0.0))
            worst = max(worst, r - side)
    return worst


def brute_tool(pts, tip, a, r, reach):
    worst = -1e9
    for p in pts:
        w = sub(p, tip)
        up = sum(w[i] * a[i] for i in range(3))
        if 0.0 <= up <= reach:
            side = math.sqrt(max(sum(x * x for x in w) - up * up, 0.0))
            worst = max(worst, min(r - side, up))
    return worst


def brute_holder(pts, tip, a, hr, reach):
    least = 1e9
    lo = [tip[i] + a[i] * reach for i in range(3)]
    hi = [tip[i] + a[i] * (reach + 40.0) for i in range(3)]
    for p in pts:
        if any(p[i] < min(lo[i], hi[i]) - hr - 1.0 or p[i] > max(lo[i], hi[i]) + hr + 1.0 for i in range(3)):
            continue  # the query looks only in the holder's box (and 1 mm round it)
        w = sub(p, tip)
        up = sum(w[i] * a[i] for i in range(3))
        side = math.sqrt(max(sum(x * x for x in w) - up * up, 0.0))
        room = math.hypot(reach - up, max(side - hr, 0.0)) if up < reach else side - hr
        least = min(least, room)
    return least


def unit(v):
    k = math.sqrt(sum(x * x for x in v))
    return [x / k for x in v]


class SurfaceQueries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tris = octahedron(6)
        cls.pts = sampled(cls.tris, 0.7)
        cls.s = sq.surface(cls.pts, cls.tris, 0.5)
        rnd = random.Random(188)
        cls.qs = [[rnd.uniform(-14, 14) for _ in range(3)] for _ in range(400)]

    def test_the_nearest_point_on_a_triangle_is_the_grids_nearest(self):
        rnd = random.Random(7)
        for _ in range(300):
            t = [[rnd.uniform(-5, 5) for _ in range(3)] for _ in range(3)]
            p = [rnd.uniform(-8, 8) for _ in range(3)]
            f = sq._nearest_on(p, *t)
            spacing = max(dist(t[0], t[1]), dist(t[1], t[2]), dist(t[2], t[0])) / 60
            self.assertLessEqual(dist(p, f), grid_nearest(p, t) + 1e-9)  # no grid point is nearer
            self.assertGreaterEqual(dist(p, f), grid_nearest(p, t) - spacing)

    def test_the_index_finds_what_every_triangle_finds(self):
        for q in self.qs:
            reach = 6.0
            got = sq.nearest(self.s, q, reach)
            want = brute_nearest(self.tris, q, reach)
            if want < reach - 1e-9:
                self.assertAlmostEqual(abs(got[0]), want, places=9, msg=q)
                self.assertGreaterEqual(got[1], 0)
            else:
                self.assertEqual(got[1], -1, q)

    def test_the_sign_is_inside_or_outside(self):
        for q in self.qs:
            got = sq.nearest(self.s, q, 30.0)
            inside = abs(q[0]) + abs(q[1]) + abs(q[2]) < 10.0
            if abs(got[0]) > 1e-6:
                self.assertEqual(got[0] < 0, inside, q)

    def test_the_tool_shank_and_holder_find_what_every_point_finds(self):
        rnd = random.Random(31)
        for _ in range(150):
            ctr = [rnd.uniform(-14, 14) for _ in range(3)]
            a = unit([rnd.uniform(-1, 1) for _ in range(3)])
            r, reach = rnd.uniform(0.5, 4), rnd.uniform(2, 25)
            # each query reads only the cubes round the tool: the points it reads are some of all, so its answer
            # is never worse than every point's, and the same wherever a point comes into the tool (or within
            # 1 mm of the holder: every such point lies in the box it reads)
            got, want = sq.tool(self.s, ctr, a, r, reach)[0], brute_tool(self.pts, ctr, a, r, reach)
            self.assertLessEqual(got, want + 1e-9)
            if want >= 0.0:
                self.assertAlmostEqual(got, want, places=9)
            got, want = sq.holder(self.s, ctr, a, r, reach)[0], brute_holder(self.pts, ctr, a, r, reach)
            if want < 1.0:
                self.assertAlmostEqual(got, want, places=9)
            else:
                self.assertGreaterEqual(got, 1.0 - 1e-9)
            # the shank stops where it leaves the part's box, and the cubes read are those within r + 0.5 mm of
            # the axis: wherever a point comes within 0.3 mm of the shank the answer is exact
            got, want = sq.shank(self.s, ctr, a, r, reach)[0], brute_shank(self.pts, ctr, a, r, reach)
            if want > -0.3:
                self.assertAlmostEqual(got, want, places=9)
            else:
                self.assertLessEqual(got, -0.3 + 1e-9)

    def test_each_check_can_fail(self):
        """A planted fault in each answer is caught by the comparison that guards it."""
        q = [5.0, 5.0, 5.0]
        good = sq.nearest(self.s, q, 6.0)
        self.assertNotAlmostEqual(good[0] + 0.01, brute_nearest(self.tris, q, 6.0), places=9)
        self.assertNotEqual(-good[0] < 0, abs(q[0]) + abs(q[1]) + abs(q[2]) < 10.0)  # a flipped sign is seen
        tip, a = [0.0, 0.0, 8.0], [0.0, 0.0, 1.0]
        self.assertNotAlmostEqual(sq.tool(self.s, tip, a, 3.0, 10.0)[0] - 0.01, brute_tool(self.pts, tip, a, 3.0, 10.0), places=9)
        t = [[0.0, 0.0, 0.0], [4.0, 0.0, 0.0], [0.0, 4.0, 0.0]]
        p = [3.0, 3.0, 1.0]
        wrong = [x - 0.3 for x in sq._nearest_on(p, *t)]  # off the true nearest point, by more than the grid's spacing
        self.assertGreater(dist(p, wrong), grid_nearest(p, t) + 4.0 / 60)

    def test_a_triangle_with_no_area_is_no_trouble(self):
        t = [[30.0, 0.0, 0.0], [31.0, 0.0, 0.0], [32.0, 0.0, 0.0]]
        self.assertEqual(sq._nearest_on([31.0, 0.5, 0.0], *t), [31.0, 0.0, 0.0])
        same = [[1.0, 1.0, 1.0]] * 3
        self.assertEqual(sq._nearest_on([3.0, 3.0, 3.0], *same), [1.0, 1.0, 1.0])


if __name__ == "__main__":
    unittest.main()
