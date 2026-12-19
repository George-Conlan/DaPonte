"""Drop-cutter: where a ball-nose, bull-nose or flat end mill, lowered straight down at (x, y), first touches a part's
triangulated surface (roadmap item 184). The tool's tip height is the highest of its contacts with every
triangle's face, edges and corners; this is the standard method (as in OpenCAMLib), and a path built from these
heights never cuts into the triangulated part.

Along a line the heights are sampled at most `step` apart and then refined: wherever the true height at a quarter,
the middle or three quarters of the way between two neighbouring points is off the straight line between them by
more than 0.8 of `tolerance`, the middle is added. Where the true heights bend at one point between two (an edge
the tool rolls over), the straight move strays from them by at most 7/6 of what those three points show, so a
straight move between the final points stays within `tolerance` of the true height.

src/veyra/runtime/vy_occt.h (vy_occt_drop) does the same in C++ for the native compiler, operation for operation.
"""

from __future__ import annotations

import math

import numpy as np

BIG = 1e300


# a tool exactly touching (a sample exactly the tool's radius from a corner or an edge) counts as touching: 1e-9 mm^2
# of slack, so the last bit of rounding cannot decide whether the tool holds there or falls
TOUCH = 1e-9


def heights(tris: np.ndarray, xs: np.ndarray, ys: np.ndarray, radius: float, ball: bool, floor: float,
            corner: float | None = None) -> np.ndarray:
    """The tool tip's height at each (x, y): tris is (n, 3, 3), vertices in mm. Worked over triangles and points
    together, a block of triangles at a time."""
    xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    out = np.full(xs.shape, -BIG)
    if len(tris) == 0 or xs.size == 0:
        return np.where(out <= -BIG / 2, floor, out)
    block = max(1, 2_000_000 // max(xs.size, 1))
    for k in range(0, len(tris), block):
        part = (_block(tris[k:k + block], xs, ys, radius, ball) if corner is None
                else _block_bull(tris[k:k + block], xs, ys, radius, corner, out))
        out = np.maximum(out, part.max(axis=0))
    return np.where(out <= -BIG / 2, floor, out)


def _block(t: np.ndarray, x: np.ndarray, y: np.ndarray, r: float, ball: bool) -> np.ndarray:
    """Heights (triangles x points) for one block; -BIG where a triangle does not hold the tool."""
    X, Y = x[None, :], y[None, :]
    best = np.full((len(t), x.size), -BIG)
    r2 = r * r
    for i in range(3):  # corners
        vx, vy, vz = t[:, i, 0:1], t[:, i, 1:2], t[:, i, 2:3]
        d2 = (X - vx) ** 2 + (Y - vy) ** 2
        z = vz + (np.sqrt(np.maximum(r2 - d2, 0.0)) - r if ball else 0.0)
        best = np.where(d2 <= r2 + TOUCH, np.maximum(best, z), best)
    for i in range(3):  # edges
        best = np.maximum(best, _edges(t[:, i], t[:, (i + 1) % 3], X, Y, r, ball))
    return np.maximum(best, _facets(t, X, Y, r, ball))


def _edges(a, b, X, Y, r, ball):
    d = b - a
    dx, dy, dz = d[:, 0:1], d[:, 1:2], d[:, 2:3]
    ax, ay, az = a[:, 0:1], a[:, 1:2], a[:, 2:3]
    dxy2 = dx * dx + dy * dy
    real = dxy2 > 1e-24  # a vertical edge: its ends are the corners
    safe = np.where(real, dxy2, 1.0)
    wx, wy = X - ax, Y - ay
    p = wx * dx + wy * dy
    if ball:
        # the ball's centre (x, y, c) is r from the edge's line, touching it between its ends: with u = c - a_z,
        # |w|^2 - (w.d)^2 / L2 = r^2 is a quadratic in u
        L2 = dxy2 + dz * dz
        L2s = np.where(real, L2, 1.0)
        A = 1.0 - dz * dz / L2s
        B = -2.0 * p * dz / L2s
        C = wx * wx + wy * wy - p * p / L2s - r * r
        disc = B * B - 4 * A * C
        u = (-B + np.sqrt(np.maximum(disc, 0.0))) / (2 * np.where(A > 1e-300, A, 1.0))
        tt = (p + u * dz) / L2s
        ok = real & (disc >= -TOUCH) & (tt >= 0) & (tt <= 1)
        return np.where(ok, az + u - r, -BIG)
    # the flat bottom's rim: the edge's highest point within r of (x, y), seen from above
    tc = p / safe
    h2 = wx * wx + wy * wy - tc * tc * dxy2
    half = np.sqrt(np.maximum(r * r - h2, 0.0) / safe)
    t0, t1 = np.maximum(tc - half, 0.0), np.minimum(tc + half, 1.0)
    ok = real & (h2 <= r * r + TOUCH) & (t0 <= t1)
    return np.where(ok, np.maximum(az + t0 * dz, az + t1 * dz), -BIG)


def _facets(t, X, Y, r, ball):
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    norm = np.sqrt((n * n).sum(axis=1))
    n = n / np.where(norm > 1e-24, norm, 1.0)[:, None]
    n = np.where(n[:, 2:3] < 0, -n, n)
    nx, ny, nz = n[:, 0:1], n[:, 1:2], n[:, 2:3]
    up = (norm[:, None] > 1e-24) & (nz > 1e-12)  # a vertical face: its edges and corners hold the tool
    nzs = np.where(up, nz, 1.0)
    off = (n * t[:, 0]).sum(axis=1)[:, None]
    if ball:
        # the centre is r out from the plane along its normal; the contact point is r back along it
        z = (r + off - nx * X - ny * Y) / nzs - r
        qx, qy = X - r * nx, Y - r * ny
    else:
        # the flat bottom's rim touches the plane where the plane is highest: up its slope, r out
        g = np.sqrt(nx * nx + ny * ny)
        gs = np.where(g > 1e-12, g, 1.0)
        ux, uy = np.where(g > 1e-12, -nx / gs, 0.0), np.where(g > 1e-12, -ny / gs, 0.0)
        qx, qy = X + r * ux, Y + r * uy
        z = (off - nx * qx - ny * qy) / nzs
    x0, y0, x1, y1, x2, y2 = (t[:, i, j:j + 1] for i in range(3) for j in range(2))
    det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    dets = np.where(np.abs(det) > 1e-24, det, 1.0)
    l0 = ((y1 - y2) * (qx - x2) + (x2 - x1) * (qy - y2)) / dets
    l1 = ((y2 - y0) * (qx - x2) + (x0 - x2) * (qy - y2)) / dets
    e = -1e-12
    inside = (np.abs(det) > 1e-24) & (l0 >= e) & (l1 >= e) & (1 - l0 - l1 >= e)
    return np.where(up & inside, z, -BIG)


def _profile(d, R, c):
    """How far above the tip a bull-nose's surface is at distance d from its axis (corner radius c, radius R)."""
    a = R - c
    s = np.clip(d - a, 0.0, c)
    return c - np.sqrt(np.maximum(c * c - s * s, 0.0))


def _block_bull(t: np.ndarray, x: np.ndarray, y: np.ndarray, R: float, c: float, known: np.ndarray | None = None) -> np.ndarray:
    """A bull-nose end mill: a flat bottom of radius R - c with a quarter-round corner of radius c (a torus). Corners
    and faces in closed form; along an edge the tip's height for contact at the edge's point t, the point's height
    less the profile at its distance from the axis, is concave in t (the distance is convex in t and the profile
    convex and rising), so its one peak is found by golden-section search to 1e-12 of the edge. The search runs only
    where it can matter: an edge's peak is at most its highest end (within reach) less the profile at the edge's
    nearest approach to the axis, and where that is no higher than what the tool already rests on there (`known`,
    the corners, the faces, any point of any edge) the edge cannot lift it."""
    X, Y = x[None, :], y[None, :]
    best = np.full((len(t), x.size), -BIG)
    R2 = R * R
    for i in range(3):  # corners
        vx, vy, vz = t[:, i, 0:1], t[:, i, 1:2], t[:, i, 2:3]
        d2 = (X - vx) ** 2 + (Y - vy) ** 2
        z = vz - _profile(np.sqrt(d2), R, c)
        best = np.where(d2 <= R2 + TOUCH, np.maximum(best, z), best)
    # faces: the torus's tube centre is c out from the plane along its normal, at R - c from the axis towards where
    # the plane is highest; the contact is c back along the normal from there
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    norm = np.sqrt((n * n).sum(axis=1))
    n = n / np.where(norm > 1e-24, norm, 1.0)[:, None]
    n = np.where(n[:, 2:3] < 0, -n, n)
    nx, ny, nz = n[:, 0:1], n[:, 1:2], n[:, 2:3]
    up = (norm[:, None] > 1e-24) & (nz > 1e-12)
    nzs = np.where(up, nz, 1.0)
    off = (n * t[:, 0]).sum(axis=1)[:, None]
    gl = np.sqrt(nx * nx + ny * ny)
    gs = np.where(gl > 1e-12, gl, 1.0)
    ux, uy = np.where(gl > 1e-12, -nx / gs, 0.0), np.where(gl > 1e-12, -ny / gs, 0.0)
    cx, cy = X + (R - c) * ux, Y + (R - c) * uy
    z = (c + off - nx * cx - ny * cy) / nzs - c
    qx, qy = cx - c * nx, cy - c * ny
    x0, y0, x1, y1, x2, y2 = (t[:, i, j:j + 1] for i in range(3) for j in range(2))
    det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    dets = np.where(np.abs(det) > 1e-24, det, 1.0)
    l0 = ((y1 - y2) * (qx - x2) + (x2 - x1) * (qy - y2)) / dets
    l1 = ((y2 - y0) * (qx - x2) + (x0 - x2) * (qy - y2)) / dets
    inside = (np.abs(det) > 1e-24) & (l0 >= -1e-12) & (l1 >= -1e-12) & (1 - l0 - l1 >= -1e-12)
    best = np.maximum(best, np.where(up & inside, z, -BIG))
    # edges: the closed-form bounds of each first, then the search where an edge can still lift the tool
    k = (math.sqrt(5.0) - 1.0) / 2.0
    E = []
    for i in range(3):
        a, b = t[:, i], t[:, (i + 1) % 3]
        dx, dy, dz = (b - a)[:, 0:1], (b - a)[:, 1:2], (b - a)[:, 2:3]
        ax, ay, az = a[:, 0:1], a[:, 1:2], a[:, 2:3]
        dxy2 = dx * dx + dy * dy
        real = dxy2 > 1e-24
        safe = np.where(real, dxy2, 1.0)
        wx, wy = X - ax, Y - ay
        tc = (wx * dx + wy * dy) / safe
        h2 = wx * wx + wy * wy - tc * tc * dxy2
        half = np.sqrt(np.maximum(R2 - h2, 0.0) / safe)
        lo, hi = np.maximum(tc - half, 0.0), np.minimum(tc + half, 1.0)
        ok = real & (h2 <= R2 + TOUCH) & (lo <= hi)
        lo, hi = np.where(ok, lo, 0.0), np.where(ok, hi, 0.0)
        mid = np.clip(tc, lo, hi)
        low = az + mid * dz - _profile(np.sqrt((wx - mid * dx) ** 2 + (wy - mid * dy) ** 2), R, c)
        up_b = az + np.where(dz > 0, hi, lo) * dz  # the edge's highest point within reach
        up_b = up_b - _profile(np.sqrt(np.maximum(h2, 0.0)), R, c)
        best = np.maximum(best, np.where(ok, low, -BIG))
        E.append((ok, lo, hi, up_b, dx, dy, dz, ax, ay, az, wx, wy))
    floor_here = best.max(axis=0)
    if known is not None:
        floor_here = np.maximum(floor_here, known)
    for ok, lo, hi, up_b, dx, dy, dz, ax, ay, az, wx, wy in E:
        need = ok & (up_b > floor_here[None, :] + 1e-12)
        if not need.any():
            continue
        ti, pi = np.nonzero(need)
        dxs, dys, dzs, azs = dx[ti, 0], dy[ti, 0], dz[ti, 0], az[ti, 0]
        wxs, wys = wx[ti, pi], wy[ti, pi]
        l, h = lo[ti, pi], hi[ti, pi]

        def g(u):
            return azs + u * dzs - _profile(np.sqrt((wxs - u * dxs) ** 2 + (wys - u * dys) ** 2), R, c)

        p, q = h - k * (h - l), l + k * (h - l)
        gp, gq = g(p), g(q)
        for _ in range(80):
            left = gp >= gq
            h = np.where(left, q, h)
            l = np.where(left, l, p)
            q2 = np.where(left, p, l + k * (h - l))
            p2 = np.where(left, h - k * (h - l), q)
            gq, gp = np.where(left, gp, g(q2)), np.where(left, g(p2), gq)
            p, q = p2, q2
        top = np.maximum(np.maximum(g(l), g(h)), np.maximum(gp, gq))
        best[ti, pi] = np.maximum(best[ti, pi], top)
    return best


class Index:
    """Triangles bucketed on a square grid seen from above, each in every cell its outline (grown by the tool's
    radius) covers, so a point meets only the triangles that can hold the tool there."""

    def __init__(self, tris: np.ndarray, radius: float, cell: float):
        self.tris, self.cell = tris, cell
        lo = tris[:, :, :2].min(axis=1) - radius
        hi = tris[:, :, :2].max(axis=1) + radius
        i0, j0 = np.floor(lo / cell).astype(np.int64).T
        i1, j1 = np.floor(hi / cell).astype(np.int64).T
        buckets: dict = {}
        for k in range(len(tris)):
            for i in range(i0[k], i1[k] + 1):
                for j in range(j0[k], j1[k] + 1):
                    buckets.setdefault((i, j), []).append(k)
        # each cell's triangles highest first (by their highest corner, which no tool touching them can rest above)
        top = tris[:, :, 2].max(axis=1)
        self.buckets = {}
        for key, v in buckets.items():
            ks = np.array(v, dtype=np.int64)
            order = np.argsort(-top[ks], kind="stable")
            self.buckets[key] = (ks[order], top[ks][order])

    def heights(self, xs, ys, radius, ball, floor, corner=None):
        xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
        out = np.full(xs.shape, float(floor))
        keys = np.stack([np.floor(xs / self.cell), np.floor(ys / self.cell)], axis=1).astype(np.int64)
        for key in {tuple(k) for k in keys}:
            got = self.buckets.get(key)
            if got is None:
                continue
            ks, tops = got
            here = np.nonzero((keys[:, 0] == key[0]) & (keys[:, 1] == key[1]))[0]
            best = np.full(here.size, float(floor))
            # a chunk of triangles at a time, highest first: a point the tool already rests at or above the next
            # chunk's highest corner cannot be lifted by it, or by any after it (the result is the same maximum,
            # to the last bit, as over every triangle)
            start = 0
            size = 64
            while start < len(ks):
                live = best < tops[start]
                if not live.any():
                    break
                pts = here[live]
                got_h = heights(self.tris[ks[start:start + size]], xs[pts], ys[pts], radius, ball, floor, corner)
                best[live] = np.maximum(best[live], got_h)
                start += size
                size = min(size * 2, 4096)
            out[here] = best
        # never below the floor: where the tool meets only what lies under it (a face's lower part, seen from a
        # point exactly the tool's radius off it), it stays at the floor
        return np.maximum(out, float(floor))


def along(index: Index, line, radius: float, ball: bool, step: float, tolerance: float, floor: float,
          corner: float | None = None) -> list:
    """The tool tip's points [x, y, z] along the line [x0, y0, x1, y1], adaptively refined."""
    x0, y0, x1, y1 = line
    length = math.hypot(x1 - x0, y1 - y0)
    n = max(int(math.ceil(length / step - 1e-9)), 1)
    us = [i / n for i in range(n + 1)]

    def zs(u):
        u = np.asarray(u, dtype=float)
        return index.heights(x0 + u * (x1 - x0), y0 + u * (y1 - y0), radius, ball, floor, corner)

    zv = [float(z) for z in zs(us)]
    for _ in range(30):
        m = len(us) - 1
        # each interval checked at its quarter, half and three-quarter points: where the true heights bend at a
        # point between (an edge the tool rolls over), the straight move strays furthest there, at most 7/6 of
        # the furthest of the three; refining past 0.8 of the tolerance keeps it within the tolerance
        q = [us[i] + (us[i + 1] - us[i]) * f for i in range(m) for f in (0.25, 0.5, 0.75)]
        zq = zs(q)
        mids = [q[3 * i + 1] for i in range(m)]
        zm = [float(zq[3 * i + 1]) for i in range(m)]
        add = [i for i in range(m) if length * (us[i + 1] - us[i]) > 1e-4 and
               max(abs(zq[3 * i + k] - (zv[i] + (zv[i + 1] - zv[i]) * f)) for k, f in enumerate((0.25, 0.5, 0.75))) > 0.8 * tolerance]
        if not add:
            break
        nu, nz = [us[0]], [zv[0]]
        k = 0
        for i in range(len(mids)):
            if k < len(add) and add[k] == i:
                nu.append(mids[i])
                nz.append(float(zm[i]))
                k += 1
            nu.append(us[i + 1])
            nz.append(zv[i + 1])
        us, zv = nu, nz
    # a point on the straight between the points either side of it adds nothing to the path
    # and a point between two others less than 2.5e-4 mm either side (refining stops at about 1.2e-4), its height
    # between theirs, is on a drop
    # straight down (an edge the tool falls off): where exactly the tool's radius from a face, which triangles
    # hold it there is down to the last bit of rounding
    ku, kz = [us[0]], [zv[0]]
    for i in range(1, len(us) - 1):
        a_u, a_z = ku[-1], kz[-1]
        on = abs(a_z + (zv[i + 1] - a_z) * (us[i] - a_u) / (us[i + 1] - a_u) - zv[i]) <= 1e-7
        drop = (length * (us[i] - a_u) < 2.5e-4 and length * (us[i + 1] - us[i]) < 2.5e-4
                and min(a_z, zv[i + 1]) - 1e-9 <= zv[i] <= max(a_z, zv[i + 1]) + 1e-9)
        if not on and not drop:
            ku.append(us[i])
            kz.append(zv[i])
    ku.append(us[-1])
    kz.append(zv[-1])
    return [[x0 + u * (x1 - x0), y0 + u * (y1 - y0), z] for u, z in zip(ku, kz)]
