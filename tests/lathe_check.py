"""An independent check of lathe G-code from std.lathe: replays the program with each tool's real cutting shape on a
fine grid of the bar's half-section (z along the spindle, r out from the axis) and compares what is left with the part.

It reads only the G-code and the part's own polygon, never std.lathe's plan, so a mistake in the planner shows up
here as a gouge, a rapid move through metal or stock left behind.

Tool shapes, from the "(Tn: ...)" comment before each tool change:
  turning tool  nose circle; the program point is its imaginary tip, so the centre is at (Z + rho, X/2 + rho)
  boring bar    nose circle, centre at (Z + rho, X/2 - rho)
  grooving / parting blade   a rectangle from Z - width to Z, from X/2 outward
  drill         r <= d/2 above a 118 degree point at Z
  threading     a 60 degree point at (Z, X/2); it cuts the thread, so the threaded band is left out of the comparison
"""

from __future__ import annotations

import math
import re

import numpy as np

TOOL = re.compile(r"\(T(\d+): (.*)\)")


def _tools(text: str) -> dict[int, dict]:
    tools = {}
    for m in TOOL.finditer(text):
        n, desc = int(m.group(1)), m.group(2)
        num = lambda pat: float(re.search(pat, desc).group(1))
        if desc.startswith("turning tool"):
            tools[n] = {"kind": "od", "rho": num(r"nose radius ([\d.]+) mm"), "descent": {"C": 2, "T": 24, "D": 29, "V": 49}[desc.split()[2]]}
        elif desc.startswith("boring bar"):
            tools[n] = {"kind": "id", "rho": num(r"nose radius ([\d.]+) mm"), "descent": {"C": 2, "T": 24, "D": 29, "V": 49}[desc.split()[2]]}
        elif desc.startswith("grooving tool") or desc.startswith("parting blade"):
            tools[n] = {"kind": "blade", "w": num(r"([\d.]+) mm wide")}
        elif desc.startswith("drill"):
            tools[n] = {"kind": "drill", "d": num(r"⌀([\d.]+) mm")}
        elif desc.startswith("threading tool"):
            tools[n] = {"kind": "thread"}
        else:
            raise ValueError(f"unknown tool: {desc}")
    return tools


def moves(text: str):
    """(tool number, rapid?, threading?, z0, x0, z1, x1) for every motion, X as a diameter."""
    tool, x, z, mode = 0, None, None, None
    for line in text.splitlines():
        code = line.split("(")[0].split()
        if not code or code == ["%"]:
            continue
        nx, nz = x, z
        for w in code:
            if w[0] == "T":  # Fanuc's T0101 (tool 1, offset 1) or LinuxCNC's T1
                tool = int(w[1:3]) if len(w) == 5 else int(w[1:])
            elif w in ("G0", "G00"):
                mode = "G0"
            elif w in ("G1", "G01"):
                mode = "G1"
            elif w in ("G32", "G33"):
                mode = "G32"
            elif w[0] == "X":
                nx = float(w[1:])
            elif w[0] == "Z":
                nz = float(w[1:])
        if (nx, nz) != (x, z) and x is not None and z is not None and mode is not None:
            yield tool, mode == "G0", mode == "G32", z, x, nz, nx
        x, z = nx, nz


def _inside(poly: np.ndarray, zz: np.ndarray, rr: np.ndarray) -> np.ndarray:
    """Even-odd point-in-polygon for (z, r) grids; poly rows are (z, r)."""
    out = np.zeros(zz.shape, dtype=bool)
    n = len(poly)
    for i in range(n):
        z1, r1 = poly[i]
        z2, r2 = poly[(i + 1) % n]
        if r1 == r2:
            continue
        crosses = (rr >= min(r1, r2)) & (rr < max(r1, r2))
        zc = z1 + (rr - r1) * (z2 - z1) / (r2 - r1)
        out ^= crosses & (zz < zc)
    return out


def _distance(poly: np.ndarray, zz: np.ndarray, rr: np.ndarray) -> np.ndarray:
    """Distance from each point to the polygon's boundary."""
    best = np.full(zz.shape, np.inf)
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        d = b - a
        l2 = float(d @ d)
        u = np.clip(((zz - a[0]) * d[0] + (rr - a[1]) * d[1]) / l2, 0.0, 1.0) if l2 > 0 else 0.0
        best = np.minimum(best, np.hypot(zz - (a[0] + u * d[0]), rr - (a[1] + u * d[1])))
    return best


def _band(zc: np.ndarray, a, b, lo: float, hi: float, outward: bool) -> np.ndarray:
    """A tool whose body spans z from c_z + lo to c_z + hi and runs from c_r outward (or inward), moved from a to b:
    for each column z, the radius it reaches (inf / -inf where it never passes over the column)."""
    best = np.full(zc.shape, np.inf if outward else -np.inf)
    pick = np.minimum if outward else np.maximum
    dz, dr = b[0] - a[0], b[1] - a[1]
    if abs(dz) < 1e-12:
        over = (zc >= a[0] + lo) & (zc <= a[0] + hi)
        return np.where(over, pick(a[1], b[1]), best)
    # the stretch of the move whose body covers the column: c_z(u) in [z - hi, z - lo]
    u1 = (zc - hi - a[0]) / dz
    u2 = (zc - lo - a[0]) / dz
    ua, ub = np.clip(np.minimum(u1, u2), 0, 1), np.clip(np.maximum(u1, u2), 0, 1)
    over = ub > ua - 1e-12
    r = pick(a[1] + ua * dr, a[1] + ub * dr)
    return np.where(over, r, best)


def check(text: str, part: list[tuple[float, float]], bar_radius: float, bar_face: float, stickout: float,
          thread: tuple[float, float, float, float] | None = None, cell: float = 0.01) -> dict:
    """Replay `text` on the bar and compare with `part`, a polygon of (z, r) points in program coordinates
    (Z0 on the faced end, negative toward the chuck). `thread` is (z_hi, z_lo, minor radius, major radius) of a
    threaded band to leave out. Returns the deepest gouge, the most stock left, rapids through metal, insert
    flanks dragged down too steep a slope, and where each happened. The grid's cell is the resolution: a gouge or
    a rapid through metal no bigger than one cell is the grid, not the program."""
    tools = _tools(text)
    poly = np.array(part, dtype=float)
    z_lo, z_hi = -stickout, bar_face
    zs = np.arange(z_lo + cell / 2, z_hi, cell)
    rs = np.arange(cell / 2, bar_radius, cell)
    zz, rr = np.meshgrid(zs, rs, indexing="ij")
    metal = np.ones(zz.shape, dtype=bool)
    part_in = _inside(poly, zz, rr)
    worst = {"gouge": 0.0, "gouge_at": None, "rapid": 0.0, "rapid_at": None, "steep": [], "unknown": []}

    def index_box(z_a, z_b, r_a, r_b):
        i0 = max(int((min(z_a, z_b) - z_lo) / cell) - 1, 0)
        i1 = min(int((max(z_a, z_b) - z_lo) / cell) + 2, len(zs))
        j0 = max(int(min(r_a, r_b) / cell) - 1, 0)
        j1 = min(int(max(r_a, r_b) / cell) + 2, len(rs))
        return slice(i0, i1), slice(j0, j1)

    for tool, rapid, threading, z0, x0, z1, x1 in moves(text):
        t = tools.get(tool)
        if t is None or threading or t["kind"] == "thread":
            continue
        if t["kind"] in ("od", "id"):
            rho = t["rho"]
            sign = 1.0 if t["kind"] == "od" else -1.0
            a = np.array([z0 + rho, x0 / 2 + sign * rho])
            b = np.array([z1 + rho, x1 / 2 + sign * rho])
            # the box reaches the bar's outside (the axis, in a bore): the insert's body is there too
            box = index_box(min(a[0], b[0]) - rho, max(a[0], b[0]) + rho, min(a[1], b[1]) - rho if sign > 0 else 0.0,
                            bar_radius if sign > 0 else max(a[1], b[1]) + rho)
            Z, R = zz[box], rr[box]
            if Z.size == 0:
                continue
            d = b - a
            l2 = float(d @ d)
            u = np.clip(((Z - a[0]) * d[0] + (R - a[1]) * d[1]) / l2, 0.0, 1.0) if l2 > 0 else 0.0
            hit = np.hypot(Z - (a[0] + u * d[0]), R - (a[1] + u * d[1])) <= rho
            # the insert above the nose (below it, in a bore) takes everything beyond the nose's centre
            reach = _band(Z[:, 0], a, b, -rho, rho, outward=sign > 0)[:, None]
            hit |= (R >= reach) if sign > 0 else (R <= reach)
            # the insert's trailing flank: moving toward the chuck while moving in (outside) or out (bore)
            # faster than the insert's clearance allows drags the flank through the cut. The program's three
            # decimals allow 0.0005 mm either way on each radius.
            if not rapid and z1 < z0 - 1e-9:
                inward = (x0 - x1) / 2 * sign - 0.0005
                if inward > 0 and math.degrees(math.atan2(inward, z0 - z1 + 0.001)) > t["descent"] + 0.5:
                    worst["steep"].append((tool, z0, x0, z1, x1))
        elif t["kind"] == "blade":
            w = t["w"]
            a, b = np.array([z0, x0 / 2]), np.array([z1, x1 / 2])
            box = index_box(min(z0, z1) - w, max(z0, z1), min(x0, x1) / 2, bar_radius)
            Z, R = zz[box], rr[box]
            if Z.size == 0:
                continue
            hit = R >= _band(Z[:, 0], a, b, -w, 0.0, outward=True)[:, None]
        elif t["kind"] == "drill":
            rad = t["d"] / 2
            tip = min(z0, z1)
            box = index_box(tip, z_hi, 0.0, rad)  # the drill's full diameter runs on up its flutes
            Z, R = zz[box], rr[box]
            hit = (R <= rad) & (Z >= tip + R / math.tan(math.radians(59)))
        else:
            continue
        removed = hit & metal[box]
        if rapid and removed.any():
            # how thick the metal a rapid passes through is (a sliver one cell thick is the grid, not the program)
            thick = min(int(removed.any(axis=1).sum()), int(removed.any(axis=0).sum())) * cell
            if thick > worst["rapid"]:
                worst["rapid"], worst["rapid_at"] = thick, (tool, z0, x0, z1, x1)
        cut_part = hit & part_in[box]
        if cut_part.any():
            depth = float(_distance(poly, Z[cut_part], R[cut_part]).max())
            if depth > worst["gouge"]:
                worst["gouge"], worst["gouge_at"] = depth, (tool, z0, x0, z1, x1)
        metal[box] &= ~hit

    # what is left that is not the part, within the part's length, away from the threaded band
    left = metal & ~part_in & (zz <= 0.0) & (zz >= poly[:, 0].min())
    if thread is not None:
        th_hi, th_lo, minor, major = thread
        left &= ~((zz <= th_hi) & (zz >= th_lo) & (rr >= minor) & (rr <= major))
    worst["left"], worst["left_at"] = 0.0, None
    if left.any():
        d = _distance(poly, zz[left], rr[left])
        k = int(d.argmax())
        worst["left"], worst["left_at"] = float(d[k]), (float(zz[left][k]), float(rr[left][k]))
    return worst
