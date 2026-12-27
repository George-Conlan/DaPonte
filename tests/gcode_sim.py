"""Replays a 3-axis program on a height map, knowing nothing of how it was planned: what is left of the stock after
each setup, so tests can hold it against the designed part."""

import math
import re

import numpy as np

CELL = 0.25  # mm


class Setup:
    def __init__(self, size):
        self.nx, self.ny = (int(round(s / CELL)) for s in size)
        self.size = size
        self.z = np.zeros((self.nx, self.ny))  # height of what is left above each cell, Z0 the top of the stock
        self.x = (np.arange(self.nx) + 0.5) * CELL - size[0] / 2
        self.y = (np.arange(self.ny) + 0.5) * CELL - size[1] / 2

    def stamp(self, x, y, z, r):
        i0, i1 = np.searchsorted(self.x, (x - r, x + r))
        j0, j1 = np.searchsorted(self.y, (y - r, y + r))
        if i0 >= i1 or j0 >= j1:
            return
        inside = (self.x[i0:i1, None] - x) ** 2 + (self.y[None, j0:j1] - y) ** 2 <= r * r
        part = self.z[i0:i1, j0:j1]
        part[inside & (part > z)] = z

    def at(self, x, y):
        return float(self.z[np.searchsorted(self.x, x), np.searchsorted(self.y, y)])


def run(job):
    """The height map of each setup, and the rapid moves that went through material (there should be none)."""
    tools = {s.tool.number: s.tool.diameter / 2 for s in job.steps if s.tool is not None}
    setups, crashes = [Setup(job.stock.size[:2])], []
    pos, r = [0.0, 0.0, 5.0], None
    for n, raw in enumerate(job.gcode.splitlines(), 1):
        if raw.startswith("M0") and "turn the part over" in raw:
            setups.append(Setup(job.stock.size[:2]))
            continue
        code = raw.split("(")[0].split()
        if not code:
            continue
        if code[0].startswith("T"):
            r = tools[int(code[0][1:])]
        if code[0] not in ("G0", "G1", "G2", "G3"):
            continue
        w = {m[0]: float(m[1:]) for m in code[1:] if re.fullmatch(r"[XYZIJF]-?[\d.]+", m)}
        end = [w.get(k, p) for k, p in zip("XYZ", pos)]
        if code[0] in ("G0", "G1"):
            steps = max(1, math.ceil(math.dist(pos, end) / 0.1))
            path = [[a + (b - a) * k / steps for a, b in zip(pos, end)] for k in range(steps + 1)]
        else:
            cx, cy = pos[0] + w.get("I", 0.0), pos[1] + w.get("J", 0.0)
            rad = math.hypot(pos[0] - cx, pos[1] - cy)
            a0, a1 = math.atan2(pos[1] - cy, pos[0] - cx), math.atan2(end[1] - cy, end[0] - cx)
            turn = (a0 - a1) % (2 * math.pi) if code[0] == "G2" else (a1 - a0) % (2 * math.pi)
            turn = turn if turn > 1e-9 else 2 * math.pi
            steps = max(8, math.ceil(turn * rad / 0.1))
            sign = -1 if code[0] == "G2" else 1
            path = [[cx + rad * math.cos(a0 + sign * turn * k / steps), cy + rad * math.sin(a0 + sign * turn * k / steps),
                     pos[2] + (end[2] - pos[2]) * k / steps] for k in range(steps + 1)]
        now = setups[-1]
        if code[0] == "G0":
            for x, y, z in path:
                i0, i1 = np.searchsorted(now.x, (x - r + CELL, x + r - CELL)) if r else (0, 0)
                j0, j1 = np.searchsorted(now.y, (y - r + CELL, y + r - CELL)) if r else (0, 0)
                if i0 < i1 and j0 < j1 and z < 0:
                    hit = ((now.x[i0:i1, None] - x) ** 2 + (now.y[None, j0:j1] - y) ** 2 <= (r - CELL) ** 2) \
                        & (now.z[i0:i1, j0:j1] > z + 1e-6)
                    if hit.any():
                        crashes.append((n, raw))
                        break
        else:
            for x, y, z in path:
                now.stamp(x, y, z, r)
        pos = end
    return setups, crashes


def designed(setup, part, up=1):
    """The design seen from above as heights below its top, in the setup's cells (nan: nothing there), from a fine
    mesh of the part; and where each cell is in the design."""
    from daponte.std_cad import exact_bbox

    shape = part.shape.val()
    x0, y0, z0, x1, y1, z1 = exact_bbox(shape)
    gx = (setup.x if up == 1 else -setup.x) + (x0 + x1) / 2
    gy = setup.y + (y0 + y1) / 2
    out = np.full((setup.nx, setup.ny), np.nan)
    verts, tris = shape.copy().tessellate(0.005, 0.1)
    v = np.array([[p.x, p.y, p.z] for p in verts])
    for t in tris:
        a, b, c = v[list(t)]
        det = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if abs(det) < 1e-9:
            continue
        i = np.nonzero((gx >= min(a[0], b[0], c[0])) & (gx <= max(a[0], b[0], c[0])))[0]
        j = np.nonzero((gy >= min(a[1], b[1], c[1])) & (gy <= max(a[1], b[1], c[1])))[0]
        if not len(i) or not len(j):
            continue
        px, py = gx[i][:, None] - a[0], gy[j][None, :] - a[1]
        u = (px * (c[1] - a[1]) - py * (c[0] - a[0])) / det
        w = (py * (b[0] - a[0]) - px * (b[1] - a[1])) / det
        z = a[2] + u * (b[2] - a[2]) + w * (c[2] - a[2])
        h = np.where((u >= -1e-9) & (w >= -1e-9) & (u + w <= 1 + 1e-9), z - z1 if up == 1 else z0 - z, np.nan)
        cells = np.ix_(i, j)
        out[cells] = np.fmax(out[cells], h)
    return out, gx, gy, (x0, y0, x1, y1), z1 - z0


def wrong(setup, part, up=1, top=0.0, near=0.4, inside=None):
    """Cells where what is left differs from the design by more than 0.02 mm, away from its walls by `near` mm (where
    the cells, and the tool's radius in a corner, blur the answer): (gouged, left standing), each a list of
    (x, y, height left, height designed). `inside`: only cells there."""
    want, gx, gy, (x0, y0, x1, y1), thick = designed(setup, part, up)
    k = math.ceil(near / CELL)
    solid = np.nan_to_num(want, nan=-1e3)
    flat = np.ones_like(solid, dtype=bool)
    for di in range(-k, k + 1):
        for dj in range(-k, k + 1):
            if di * di + dj * dj <= k * k:
                flat &= np.abs(np.roll(np.roll(solid, di, 0), dj, 1) - solid) < 0.02
    here = (gx > x0)[:, None] & (gx < x1)[:, None] & (gy > y0)[None, :] & (gy < y1)[None, :] & flat
    if inside:
        here &= np.array([[inside(x, y) for y in gy] for x in gx])
    empty = np.isnan(want)
    low = here & ~empty & (setup.z < want + top - 0.02)
    high = here & np.where(empty, setup.z > -(thick + top), setup.z > np.nan_to_num(want) + top + 0.02)
    return tuple([(float(gx[i]), float(gy[j]), float(setup.z[i, j]), float(want[i, j]) + top)
                  for i, j in zip(*np.nonzero(m))] for m in (low, high))
