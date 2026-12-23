"""std.cad's surface queries (roadmap item 188g): the nearest point of a triangulated surface to a point, and the
points of a sampled surface inside a tool's shank or near its holder. std.mill3d asks these hundreds of thousands
of times while it plans a 5-axis path; written in Da Ponte they ran as interpreted code in both compilers. Here they
are built-ins, written operation for operation as std.mill3d had them (and as the native compiler's surfq.dp has
them), so both compilers give the same numbers to the last bit.

Sizes are plain numbers in millimetres, as std.mill3d holds its geometry.

    surface(points, triangles, cell)   the index: each point [x, y, z, ...] in cubes `cell` wide, each triangle in
                                       every 1 mm cube its box touches, with its box and outward normal
    nearest(s, q, reach)               [gap, triangle, x, y, z]: q's distance from the nearest triangle within
                                       `reach`, positive in front of it (outside the part), and that nearest point;
                                       [reach, -1, q] where none is that near
    shank(s, ctr, a, r, length)        the most a sampled point lies inside the cylinder (radius r, from ctr along
                                       the unit axis a for `length`, cut short where it leaves the points' box)
    tool(s, tip, a, r, reach)          the most a sampled point lies inside the tool (its depth measured from the
                                       side and from the tip)
    holder(s, tip, a, hr, reach)       how far the sampled points stay from the holder (radius hr, from `reach` up
                                       the axis for 40 mm)
"""

from __future__ import annotations

import math


class Surface:
    """A surface's index for the queries: as std.mill3d's Cloud was built (cloud())."""

    __slots__ = ("pts", "tris", "normals", "boxes", "cell", "lo", "n", "cubes", "tn", "tcubes")

    def daponte_fmt(self) -> str:  # as the native compiler shows it (values.dp)
        return f"Surface({len(self.tris)} triangles, {len(self.pts)} points)"

    __repr__ = daponte_fmt


def _floor(x: float) -> int:
    return math.floor(x)


def _unit(v):
    d = v[0] * v[0] + v[1] * v[1] + v[2] * v[2]
    k = 1.0 / max(math.sqrt(d), 1.0e-300)
    return [v[0] * k, v[1] * k, v[2] * k]


def surface(points: list, triangles: list, cell: float) -> Surface:
    s = Surface()
    s.pts = points
    s.tris = triangles
    s.cell = cell
    lo = [1.0e18, 1.0e18, 1.0e18]
    hi = [-1.0e18, -1.0e18, -1.0e18]
    for p in points:
        lo = [min(lo[q], p[q]) for q in range(3)]
        hi = [max(hi[q], p[q]) for q in range(3)]
    lo = [x - cell for x in lo]
    n = [_floor((hi[q] - lo[q]) / cell) + 2 for q in range(3)]
    cubes: dict[int, list[int]] = {}
    for i, p in enumerate(points):
        key = _floor((p[0] - lo[0]) / cell) + n[0] * (_floor((p[1] - lo[1]) / cell) + n[1] * _floor((p[2] - lo[2]) / cell))
        cubes.setdefault(key, []).append(i)
    tn = [_floor((hi[q] - lo[q]) / 1.0) + 2 for q in range(3)]
    tcubes: dict[int, list[int]] = {}
    normals, boxes = [], []
    for ti, t in enumerate(triangles):
        a, b, c = t[0], t[1], t[2]
        u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
        v = [c[0] - a[0], c[1] - a[1], c[2] - a[2]]
        normals.append(_unit([u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]))
        bx = [min(min(a[q], b[q]), c[q]) for q in range(3)] + [max(max(a[q], b[q]), c[q]) for q in range(3)]
        boxes.append(bx)
        for iz in range(max(_floor((bx[2] - lo[2]) / 1.0), 0), min(_floor((bx[5] - lo[2]) / 1.0), tn[2] - 1) + 1):
            for iy in range(max(_floor((bx[1] - lo[1]) / 1.0), 0), min(_floor((bx[4] - lo[1]) / 1.0), tn[1] - 1) + 1):
                for ix in range(max(_floor((bx[0] - lo[0]) / 1.0), 0), min(_floor((bx[3] - lo[0]) / 1.0), tn[0] - 1) + 1):
                    tcubes.setdefault(ix + tn[0] * (iy + tn[1] * iz), []).append(ti)
    s.lo, s.n, s.cubes, s.tn, s.tcubes, s.normals, s.boxes = lo, n, cubes, tn, tcubes, normals, boxes
    return s


def _nearest_on(p, a, b, c):
    """The point of triangle (a, b, c) nearest p (Ericson, Real-Time Collision Detection, 5.1.5). A degenerate
    triangle (a zero-length edge) divides by nothing: its corner a, or the edge's start."""
    ab = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
    ac = [c[0] - a[0], c[1] - a[1], c[2] - a[2]]
    ap = [p[0] - a[0], p[1] - a[1], p[2] - a[2]]
    d1 = ab[0] * ap[0] + ab[1] * ap[1] + ab[2] * ap[2]
    d2 = ac[0] * ap[0] + ac[1] * ap[1] + ac[2] * ap[2]
    bp = [p[0] - b[0], p[1] - b[1], p[2] - b[2]]
    d3 = ab[0] * bp[0] + ab[1] * bp[1] + ab[2] * bp[2]
    d4 = ac[0] * bp[0] + ac[1] * bp[1] + ac[2] * bp[2]
    cp = [p[0] - c[0], p[1] - c[1], p[2] - c[2]]
    d5 = ab[0] * cp[0] + ab[1] * cp[1] + ab[2] * cp[2]
    d6 = ac[0] * cp[0] + ac[1] * cp[1] + ac[2] * cp[2]
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4
    if d1 <= 0.0 and d2 <= 0.0:
        return a
    if d3 >= 0.0 and d4 <= d3:
        return b
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        k = 0.0 if d1 - d3 == 0.0 else d1 / (d1 - d3)
        return [a[0] + ab[0] * k, a[1] + ab[1] * k, a[2] + ab[2] * k]
    if d6 >= 0.0 and d5 <= d6:
        return c
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        k = 0.0 if d2 - d6 == 0.0 else d2 / (d2 - d6)
        return [a[0] + ac[0] * k, a[1] + ac[1] * k, a[2] + ac[2] * k]
    if va <= 0.0 and d4 - d3 >= 0.0 and d5 - d6 >= 0.0:
        k = 0.0 if (d4 - d3) + (d5 - d6) == 0.0 else (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return [b[0] + (c[0] - b[0]) * k, b[1] + (c[1] - b[1]) * k, b[2] + (c[2] - b[2]) * k]
    den = va + vb + vc
    if den == 0.0:
        return a
    v, w = vb / den, vc / den
    return [a[0] + (ab[0] * v + ac[0] * w), a[1] + (ab[1] * v + ac[1] * w), a[2] + (ab[2] * v + ac[2] * w)]


def nearest(s: Surface, q: list, reach: float) -> list:
    least = reach
    got = [reach, -1.0, q[0], q[1], q[2]]
    lo, tn, boxes, tris, normals, tcubes = s.lo, s.tn, s.boxes, s.tris, s.normals, s.tcubes
    i0 = [max(_floor((q[k] - reach - lo[k]) / 1.0), 0) for k in range(3)]
    i1 = [min(_floor((q[k] + reach - lo[k]) / 1.0), tn[k] - 1) for k in range(3)]
    for iz in range(i0[2], i1[2] + 1):
        for iy in range(i0[1], i1[1] + 1):
            for ix in range(i0[0], i1[0] + 1):
                # a cube no nearer than the best so far holds nothing nearer
                cx = max(max(lo[0] + ix - q[0], q[0] - lo[0] - ix - 1.0), 0.0)
                cy = max(max(lo[1] + iy - q[1], q[1] - lo[1] - iy - 1.0), 0.0)
                cz = max(max(lo[2] + iz - q[2], q[2] - lo[2] - iz - 1.0), 0.0)
                if cx * cx + cy * cy + cz * cz >= least * least:
                    continue
                for ti in tcubes.get(ix + tn[0] * (iy + tn[1] * iz), ()):
                    b = boxes[ti]
                    dx = max(max(b[0] - q[0], q[0] - b[3]), 0.0)
                    dy = max(max(b[1] - q[1], q[1] - b[4]), 0.0)
                    dz = max(max(b[2] - q[2], q[2] - b[5]), 0.0)
                    # tested only in the cube that holds its box's point nearest q
                    home = (_floor((min(max(q[0], b[0]), b[3]) - lo[0]) / 1.0) == ix
                            and _floor((min(max(q[1], b[1]), b[4]) - lo[1]) / 1.0) == iy
                            and _floor((min(max(q[2], b[2]), b[5]) - lo[2]) / 1.0) == iz)
                    if home and dx * dx + dy * dy + dz * dz < least * least:
                        t = tris[ti]
                        f = _nearest_on(q, t[0], t[1], t[2])
                        w = [q[0] - f[0], q[1] - f[1], q[2] - f[2]]
                        d = math.sqrt(w[0] * w[0] + w[1] * w[1] + w[2] * w[2])
                        nm = normals[ti]
                        front = w[0] * nm[0] + w[1] * nm[1] + w[2] * nm[2] >= 0.0
                        if d < least - 1.0e-9:
                            least = d
                            got = [d if front else -d, ti * 1.0, f[0], f[1], f[2]]
                        elif d <= least + 1.0e-9 and front and got[1] >= 0.0 and got[0] < 0.0:
                            # the same nearest point on another triangle (an edge or corner they share): outside if
                            # in front of either face
                            got = [d, ti * 1.0, f[0], f[1], f[2]]
    return got


def _in_box(s: Surface, a, b):
    i0 = [max(_floor((a[q] - s.lo[q]) / s.cell), 0) for q in range(3)]
    i1 = [min(_floor((b[q] - s.lo[q]) / s.cell), s.n[q] - 1) for q in range(3)]
    n, cubes = s.n, s.cubes
    for iz in range(i0[2], i1[2] + 1):
        for iy in range(i0[1], i1[1] + 1):
            for ix in range(i0[0], i1[0] + 1):
                yield from cubes.get(ix + n[0] * (iy + n[1] * iz), ())


def shank(s: Surface, ctr: list, a: list, r: float, length: float) -> list:
    lo, n, cell, pts, cubes = s.lo, s.n, s.cell, s.pts, s.cubes
    ends = []
    for q in range(3):
        if a[q] > 1.0e-6:
            ends.append(max((lo[q] + n[q] * cell + r - ctr[q]) / a[q], 0.0))
        elif a[q] < -1.0e-6:
            ends.append(max((lo[q] - r - ctr[q]) / a[q], 0.0))
        else:
            ends.append(length)
    long = min(min(length, ends[2]), min(ends[0], ends[1]))
    top = [ctr[0] + a[0] * long, ctr[1] + a[1] * long, ctr[2] + a[2] * long]
    worst = [-1.0e9, 0.0, 0.0, 0.0]
    i0 = [max(_floor((min(ctr[q], top[q]) - r - lo[q]) / cell), 0) for q in range(3)]
    i1 = [min(_floor((max(ctr[q], top[q]) + r - lo[q]) / cell), n[q] - 1) for q in range(3)]
    big = r + 0.5 + 0.8661 * cell
    ca = 1.0 - a[0] * a[0]
    for iz in range(i0[2], i1[2] + 1):
        for iy in range(i0[1], i1[1] + 1):
            py = lo[1] + (iy + 0.5) * cell - ctr[1]
            pz = lo[2] + (iz + 0.5) * cell - ctr[2]
            sd = a[1] * py + a[2] * pz
            k0 = py * py + pz * pz - sd * sd - big * big
            disc = a[0] * a[0] * sd * sd - ca * k0
            if ca < 1.0e-9:
                span = [i0[0] * 1.0, i1[0] * 1.0] if k0 <= 0.0 else [1.0, 0.0]
            elif disc < 0.0:
                span = [1.0, 0.0]
            else:
                span = [(ctr[0] + (a[0] * sd - math.sqrt(disc)) / ca - lo[0]) / cell - 0.5,
                        (ctr[0] + (a[0] * sd + math.sqrt(disc)) / ca - lo[0]) / cell - 0.5]
            jx0 = max(i0[0], _floor(span[0]))
            jx1 = min(i1[0], _floor(span[1]) + 1)
            for ix in range(jx0, (jx1 + 1) if jx1 >= jx0 else jx0):
                for i in cubes.get(ix + n[0] * (iy + n[1] * iz), ()):
                    p = pts[i]
                    w0, w1, w2 = p[0] - ctr[0], p[1] - ctr[1], p[2] - ctr[2]
                    up = w0 * a[0] + w1 * a[1] + w2 * a[2]
                    if up >= 0.0 and up <= long:
                        sx = w0 - a[0] * up
                        sy = w1 - a[1] * up
                        sz = w2 - a[2] * up
                        d = r - math.sqrt(sx * sx + sy * sy + sz * sz)
                        if d > worst[0]:
                            worst = [d, p[0], p[1], p[2]]
    return worst


def _side(w, a, up):
    v = [w[0] - a[0] * up, w[1] - a[1] * up, w[2] - a[2] * up]
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def tool(s: Surface, tip: list, a: list, r: float, reach: float) -> list:
    top = [tip[0] + a[0] * reach, tip[1] + a[1] * reach, tip[2] + a[2] * reach]
    worst = [-1.0e9, 0.0, 0.0, 0.0]
    for i in _in_box(s, [min(tip[q], top[q]) - r for q in range(3)], [max(tip[q], top[q]) + r for q in range(3)]):
        p = s.pts[i]
        w = [p[0] - tip[0], p[1] - tip[1], p[2] - tip[2]]
        up = w[0] * a[0] + w[1] * a[1] + w[2] * a[2]
        if up >= 0.0 and up <= reach:
            d = min(r - _side(w, a, up), up)
            if d > worst[0]:
                worst = [d, p[0], p[1], p[2]]
    return worst


def holder(s: Surface, tip: list, a: list, hr: float, reach: float) -> list:
    lo = [tip[0] + a[0] * reach, tip[1] + a[1] * reach, tip[2] + a[2] * reach]
    hi = [tip[0] + a[0] * (reach + 40.0), tip[1] + a[1] * (reach + 40.0), tip[2] + a[2] * (reach + 40.0)]
    least = [1.0e9, 0.0, 0.0, 0.0]
    for i in _in_box(s, [min(lo[q], hi[q]) - hr - 1.0 for q in range(3)], [max(lo[q], hi[q]) + hr + 1.0 for q in range(3)]):
        p = s.pts[i]
        w = [p[0] - tip[0], p[1] - tip[1], p[2] - tip[2]]
        up = w[0] * a[0] + w[1] * a[1] + w[2] * a[2]
        side = _side(w, a, up)
        room = math.sqrt((reach - up) * (reach - up) + max(side - hr, 0.0) * max(side - hr, 0.0)) if up < reach else side - hr
        if room < least[0]:
            least = [room, p[0], p[1], p[2]]
    return least
