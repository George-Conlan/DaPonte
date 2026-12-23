"""Drop-cutter: where a ball-nose, bull-nose or flat end mill, lowered straight down at (x, y), first touches a part's
triangulated surface (roadmap item 184). The tool's tip height is the highest of its contacts with every
triangle's face, edges and corners; this is the standard method (as in OpenCAMLib), and a path built from these
heights never cuts into the triangulated part.

Along a line the heights are sampled at most `step` apart and then refined: wherever the true height at a quarter,
the middle or three quarters of the way between two neighbouring points is off the straight line between them by
more than 0.8 of `tolerance`, the middle is added. Where the true heights bend at one point between two (an edge
the tool rolls over), the straight move strays from them by at most 7/6 of what those three points show, so a
straight move between the final points stays within `tolerance` of the true height.

compiler/src/dropcut.vey does the same for the native compiler, operation for operation.

Finding the heights fast (roadmap item 188j): the triangles are bucketed on a grid seen from above (Index), and at
each point the tool meets only the triangles that can lift it above where it already rests. A triangle cannot
when its box seen from above is further than the radius, when the tool already rests at or above its highest
corner, or when its highest corner less the tool's rise at the box's nearest approach is no higher; a bull-nose's
edge is searched only where a bound on its peak, piece by piece along it, is higher. Each of these passes over
only what could not change the answer, so the heights are the ones every triangle gives, to the bit (tests/
test_mill3d_drop_speed.py checks them against the brute force, heights(), over every triangle).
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


def _block(t: np.ndarray, x: np.ndarray, y: np.ndarray, r: float, ball: bool, pairs: bool = False, pl=None) -> np.ndarray:
    """Heights (triangles x points) for one block; -BIG where a triangle does not hold the tool. With `pairs`,
    triangle k is met only at point k (one column), each height worked out as in the block."""
    X, Y = (x[:, None], y[:, None]) if pairs else (x[None, :], y[None, :])
    best = np.full((len(t), 1 if pairs else x.size), -BIG)
    r2 = r * r
    for i in range(3):  # corners
        vx, vy, vz = t[:, i, 0:1], t[:, i, 1:2], t[:, i, 2:3]
        d2 = (X - vx) ** 2 + (Y - vy) ** 2
        z = vz + (np.sqrt(np.maximum(r2 - d2, 0.0)) - r if ball else 0.0)
        best = np.where(d2 <= r2 + TOUCH, np.maximum(best, z), best)
    for i in range(3):  # edges
        best = np.maximum(best, _edges(t[:, i], t[:, (i + 1) % 3], X, Y, r, ball))
    return np.maximum(best, _facets(t, X, Y, r, ball, pl))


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


def _planes(t):
    """Each triangle's plane, as a column per triangle: its unit normal turned up (nx, ny, nz), whether it faces up
    at all (a vertical face: its edges and corners hold the tool), nz or 1 where it does not (nzs), its offset
    along the normal, the way up its slope seen from above (ux, uy), and its determinant seen from above (det, and
    dets: 1 where it is flat seen from above). Worked out once for an Index's triangles."""
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    norm = np.sqrt((n * n).sum(axis=1))
    n = n / np.where(norm > 1e-24, norm, 1.0)[:, None]
    n = np.where(n[:, 2:3] < 0, -n, n)
    nx, ny, nz = n[:, 0:1], n[:, 1:2], n[:, 2:3]
    up = (norm[:, None] > 1e-24) & (nz > 1e-12)
    nzs = np.where(up, nz, 1.0)
    off = (n * t[:, 0]).sum(axis=1)[:, None]
    g = np.sqrt(nx * nx + ny * ny)
    gs = np.where(g > 1e-12, g, 1.0)
    ux, uy = np.where(g > 1e-12, -nx / gs, 0.0), np.where(g > 1e-12, -ny / gs, 0.0)
    x0, y0, x1, y1, x2, y2 = (t[:, i, j:j + 1] for i in range(3) for j in range(2))
    det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    dets = np.where(np.abs(det) > 1e-24, det, 1.0)
    return {"nx": nx, "ny": ny, "nz": nz, "up": up, "nzs": nzs, "off": off, "ux": ux, "uy": uy, "det": det, "dets": dets}


def _inside(t, pl, qx, qy):
    """Whether (qx, qy) is in the triangle seen from above (to 1e-12 of its barycentric coordinates)."""
    x0, y0, x1, y1, x2, y2 = (t[:, i, j:j + 1] for i in range(3) for j in range(2))
    dets = pl["dets"]
    l0 = ((y1 - y2) * (qx - x2) + (x2 - x1) * (qy - y2)) / dets
    l1 = ((y2 - y0) * (qx - x2) + (x0 - x2) * (qy - y2)) / dets
    e = -1e-12
    return (np.abs(pl["det"]) > 1e-24) & (l0 >= e) & (l1 >= e) & (1 - l0 - l1 >= e)


def _facets(t, X, Y, r, ball, pl=None):
    pl = _planes(t) if pl is None else pl
    nx, ny, nzs, off = pl["nx"], pl["ny"], pl["nzs"], pl["off"]
    if ball:
        # the centre is r out from the plane along its normal; the contact point is r back along it
        z = (r + off - nx * X - ny * Y) / nzs - r
        qx, qy = X - r * nx, Y - r * ny
    else:
        # the flat bottom's rim touches the plane where the plane is highest: up its slope, r out
        qx, qy = X + r * pl["ux"], Y + r * pl["uy"]
        z = (off - nx * qx - ny * qy) / nzs
    return np.where(pl["up"] & _inside(t, pl, qx, qy), z, -BIG)


def _profile(d, R, c):
    """How far above the tip a bull-nose's surface is at distance d from its axis (corner radius c, radius R)."""
    a = R - c
    s = np.minimum(np.maximum(d - a, 0.0), c)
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
    best, E = _bull_first(t, X, Y, R, c)
    floor_here = best.max(axis=0)
    if known is not None:
        floor_here = np.maximum(floor_here, known)
    for ok, lo, hi, up_b, dx, dy, dz, ax, ay, az, wx, wy, _, _ in E:
        need = ok & (up_b > floor_here[None, :] + 1e-12)
        if not need.any():
            continue
        ti, pi = np.nonzero(need)
        top = _peak(lo[ti, pi], hi[ti, pi], dx[ti, 0], dy[ti, 0], dz[ti, 0], az[ti, 0], wx[ti, pi], wy[ti, pi], R, c)
        best[ti, pi] = np.maximum(best[ti, pi], top)
    return best


def _bull_first(t: np.ndarray, X: np.ndarray, Y: np.ndarray, R: float, c: float, pl=None):
    """A bull-nose's closed-form heights over triangles and points (X, Y shaped to broadcast against a column per
    triangle): its corners, its faces, and each edge at its point nearest the axis, a height the tool must at least
    rise to; with, for each edge, what its search needs: where it is in reach (ok, lo to hi along it) and the bound
    on its peak (up_b)."""
    best = np.full(np.broadcast_shapes((len(t), 1), X.shape), -BIG)
    R2 = R * R
    for i in range(3):  # corners
        vx, vy, vz = t[:, i, 0:1], t[:, i, 1:2], t[:, i, 2:3]
        d2 = (X - vx) ** 2 + (Y - vy) ** 2
        z = vz - _profile(np.sqrt(d2), R, c)
        best = np.where(d2 <= R2 + TOUCH, np.maximum(best, z), best)
    # faces: the torus's tube centre is c out from the plane along its normal, at R - c from the axis towards where
    # the plane is highest; the contact is c back along the normal from there
    pl = _planes(t) if pl is None else pl
    nx, ny = pl["nx"], pl["ny"]
    cx, cy = X + (R - c) * pl["ux"], Y + (R - c) * pl["uy"]
    z = (c + pl["off"] - nx * cx - ny * cy) / pl["nzs"] - c
    qx, qy = cx - c * nx, cy - c * ny
    best = np.maximum(best, np.where(pl["up"] & _inside(t, pl, qx, qy), z, -BIG))
    # edges: the closed-form bounds of each first, then the search where an edge can still lift the tool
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
        E.append((ok, lo, hi, up_b, dx, dy, dz, ax, ay, az, wx, wy, tc, h2))
    return best, E


GOLD = (math.sqrt(5.0) - 1.0) / 2.0
PIECES = 16
CELLS = 4_000_000
# the cells' outlines grown a little past the radius, so they hold every triangle within TOUCH of it
GROW = 1e-6


def _bound(lo, hi, dx, dy, dz, az, wx, wy, tc, h2, R, c, pieces=PIECES):
    """A bound on the highest contact along each edge between lo and hi, closer than its highest point less the
    profile at its nearest approach: the reach cut in `pieces` pieces, each bounded by its own highest point less the
    profile at its own nearest approach to the axis (taken 1e-9 mm nearer, so rounding cannot put a point of the
    piece nearer than that). The searches it spares cannot lift the tool."""
    out = np.full(lo.shape, -BIG)
    ends = [lo] + [lo + (hi - lo) * (j / pieces) for j in range(1, pieces)] + [hi]
    for a, b in zip(ends[:-1], ends[1:]):
        z = az + np.where(dz > 0, b, a) * dz
        u = np.minimum(np.maximum(tc, a), b)
        d = np.where((tc >= a) & (tc <= b), np.sqrt(np.maximum(h2, 0.0)), np.sqrt((wx - u * dx) ** 2 + (wy - u * dy) ** 2))
        out = np.maximum(out, z - _profile(np.maximum(d - 1e-9, 0.0), R, c))
    return out


def _peak(l, h, dxs, dys, dzs, azs, wxs, wys, R, c):
    """The highest contact along each edge between l and h (golden-section search, 80 steps, as above)."""
    k = GOLD

    def g(u):
        return azs + u * dzs - _profile(np.sqrt((wxs - u * dxs) ** 2 + (wys - u * dys) ** 2), R, c)

    p, q = h - k * (h - l), l + k * (h - l)
    gp, gq = g(p), g(q)
    for _ in range(80):
        # the peak left of q: [l, q], q becomes p and the new p is tried; else [p, h], p becomes q and the new q
        left = gp >= gq
        h = np.where(left, q, h)
        l = np.where(left, l, p)
        q2 = np.where(left, p, l + k * (h - l))
        p2 = np.where(left, h - k * (h - l), q)
        new = g(np.where(left, p2, q2))
        gq, gp = np.where(left, gp, new), np.where(left, new, gq)
        p, q = p2, q2
    return np.maximum(np.maximum(g(l), g(h)), np.maximum(gp, gq))


class Index:
    """Triangles bucketed on a square grid seen from above, each in every cell its outline (grown by the tool's
    radius) covers, so a point meets only the triangles that can hold the tool there."""

    def __init__(self, tris: np.ndarray, radius: float, cell: float | None = None):
        lo = tris[:, :, :2].min(axis=1) - radius
        hi = tris[:, :, :2].max(axis=1) + radius
        # the triangles a point meets: those whose outline, grown by the radius, covers the point's square of a grid
        # max(radius, 1 mm) across. Where the tool just touches a triangle (TOUCH: within 1e-9 mm^2 of the radius)
        # the squares decide whether it is met, so they stay as they were before roadmap item 188j, and the G-code
        # with them; the finer cells below only find those triangles faster.
        self.grid = max(radius, 1.0)
        self.own = (np.floor(lo / self.grid).astype(np.int64), np.floor(hi / self.grid).astype(np.int64))
        lo, hi = lo - GROW, hi + GROW
        if cell is None:
            # a quarter of the radius (at least 1 mm), so a point meets little more than the triangles within its
            # reach; doubled while the triangles would fill more than CELLS places in all (big triangles, a small tool)
            cell = max(radius, 1.0) / 4.0
            while True:
                i0, j0 = np.floor(lo / cell).astype(np.int64).T
                i1, j1 = np.floor(hi / cell).astype(np.int64).T
                if int(((i1 - i0 + 1) * (j1 - j0 + 1)).sum()) <= CELLS:
                    break
                cell *= 2.0
        self.tris, self.cell = tris, cell
        i0, j0 = np.floor(lo / cell).astype(np.int64).T
        i1, j1 = np.floor(hi / cell).astype(np.int64).T
        # each triangle's box seen from above, to pass over one further than the tool's radius from a point
        self.box = (tris[:, :, 0].min(axis=1), tris[:, :, 1].min(axis=1), tris[:, :, 0].max(axis=1), tris[:, :, 1].max(axis=1))
        self.top = top = tris[:, :, 2].max(axis=1)
        self.planes = _planes(tris)
        # every (triangle, cell) its grown outline covers, in triangle order; then each cell's triangles highest
        # first (by their highest corner, which no tool touching them can rest above), equal tops in triangle order
        ni, nj = i1 - i0 + 1, j1 - j0 + 1
        count = ni * nj
        k = np.repeat(np.arange(len(tris), dtype=np.int64), count)
        at = np.arange(int(count.sum()), dtype=np.int64) - np.repeat(np.cumsum(count) - count, count)
        ci = i0[k] + at // nj[k]
        cj = j0[k] + at % nj[k]
        self.i_lo, self.j_lo = (int(ci.min()), int(cj.min())) if len(k) else (0, 0)
        self.ni = (int(ci.max()) - self.i_lo + 1) if len(k) else 0
        self.nj = (int(cj.max()) - self.j_lo + 1) if len(k) else 0
        cid = (ci - self.i_lo) * self.nj + (cj - self.j_lo)
        order = np.lexsort((k, -top[k], cid))
        self.ks = k[order]
        self.first = np.searchsorted(cid[order], np.arange(self.ni * self.nj + 1))

    def heights(self, xs, ys, radius, ball, floor, corner=None):
        """The tool tip's height at each point, never below the floor: the same maximum, to the last bit, as over
        every triangle. All the points are worked together, a slice of each one's cell at a time, highest first: a
        point the tool already rests at or above a triangle's highest corner cannot be lifted by it, nor by any
        after it; a triangle whose box (seen from above) lies further than the radius cannot hold the tool; nor can
        one whose highest corner less the tool's rise at the box's nearest approach is no higher than the tool."""
        xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
        shape = xs.shape
        xs, ys = xs.ravel(), ys.ravel()
        best = np.full(xs.size, float(floor))
        ci = np.floor(xs / self.cell).astype(np.int64) - self.i_lo
        cj = np.floor(ys / self.cell).astype(np.int64) - self.j_lo
        inside = (ci >= 0) & (ci < self.ni) & (cj >= 0) & (cj < self.nj)
        cid = np.where(inside, ci * self.nj + cj, 0)
        start = np.where(inside, self.first[cid], 0)
        end = np.where(inside, self.first[cid + 1], 0)
        lx, ly, hx, hy = self.box
        reach = radius * radius + TOUCH
        (gi0, gj0), (gi1, gj1) = self.own[0].T, self.own[1].T
        gi = np.floor(xs / self.grid).astype(np.int64)
        gj = np.floor(ys / self.grid).astype(np.int64)
        size = 64
        while True:
            live = np.nonzero(start < end)[0]
            if live.size:
                live = live[best[live] < self.top[self.ks[start[live]]]]
            if live.size == 0:
                break
            n = np.minimum(end[live] - start[live], size)
            pt = np.repeat(live, n)
            k = self.ks[np.repeat(start[live] - np.cumsum(n) + n, n) + np.arange(int(n.sum()), dtype=np.int64)]
            start[live] += n
            size = min(size * 2, 4096)
            x, y = xs[pt], ys[pt]
            gx = np.maximum(np.maximum(lx[k] - x, x - hx[k]), 0.0)
            gy = np.maximum(np.maximum(ly[k] - y, y - hy[k]), 0.0)
            g2 = gx * gx + gy * gy
            keep = ((self.top[k] > best[pt]) & (g2 <= reach) & (gi0[k] <= gi[pt]) & (gi[pt] <= gi1[k])
                    & (gj0[k] <= gj[pt]) & (gj[pt] <= gj1[k]))
            pt, k, x, y, g2 = pt[keep], k[keep], x[keep], y[keep], g2[keep]
            if corner is not None or ball:
                # nor can one whose highest corner, less the tool's rise over the triangle's nearest approach to
                # the axis (taken 1e-9 mm nearer), is no higher than where the tool already rests
                d = np.maximum(np.sqrt(g2) - 1e-9, 0.0)
                rise = _profile(d, radius, corner) if corner is not None else radius - np.sqrt(np.maximum(radius * radius - d * d, 0.0))
                keep = self.top[k] - rise + 1e-12 > best[pt]
                pt, k, x, y = pt[keep], k[keep], x[keep], y[keep]
            if pt.size == 0:
                continue
            t = self.tris[k]
            pl = {name: v[k] for name, v in self.planes.items()}
            if corner is None:
                _lift(best, pt, _block(t, x, y, radius, ball, pairs=True, pl=pl)[:, 0])
                continue
            low, E = _bull_first(t, x[:, None], y[:, None], radius, corner, pl)
            _lift(best, pt, low[:, 0])
            # the edges' searches, only where an edge can still lift the tool: its bound (as _block_bull's, then
            # piece by piece, _bound) above what the tool rests on there already
            cand = [np.concatenate(v) for v in zip(*[(pt[ok[:, 0]], lo[ok], hi[ok], up_b[ok], dx[ok], dy[ok], dz[ok], az[ok], wx[ok], wy[ok], tc[ok], h2[ok])
                                                     for ok, lo, hi, up_b, dx, dy, dz, ax, ay, az, wx, wy, tc, h2 in E])]
            need = cand[3] > best[cand[0]] + 1e-12
            cand = [v[need] for v in cand]
            for pieces in (4, PIECES):  # a coarser bound first, to spare the finer one where it already says no
                need = _bound(*cand[1:3], *cand[4:], radius, corner, pieces) > best[cand[0]] + 1e-12
                cand = [v[need] for v in cand]
            order = np.argsort(cand[0], kind="stable")
            q, l, h, _, dx, dy, dz, az, wx, wy = (v[order] for v in cand[:10])
            _lift(best, q, _peak(l, h, dx, dy, dz, az, wx, wy, radius, corner))
        # never below the floor: where the tool meets only what lies under it (a face's lower part, seen from a
        # point exactly the tool's radius off it), it stays at the floor
        return np.maximum(best, float(floor)).reshape(shape)


def _lift(best, pt, v):
    """best[p] raised to the highest of v where pt is p (pt ascending)."""
    if pt.size:
        at = np.flatnonzero(np.r_[True, pt[1:] != pt[:-1]])
        q = pt[at]
        best[q] = np.maximum(best[q], np.maximum.reduceat(v, at))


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
