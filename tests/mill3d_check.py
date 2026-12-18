"""An independent check of 3-axis milling G-code from std.mill3d: replays the program on a height map of the block
(a "z-map": the top of the stock in each 0.1 mm cell, seen from above) with each tool's real shape, and compares
what is left with the part's exact heights.

It reads only the G-code and a function giving the part's height at any (x, y) in program coordinates, never the
planner's plan or cad.drop's triangles, so a mistake in either shows up here: a gouge (the tool below the part), a
rapid move through stock, or stock left where it should not be.

Tool shapes, from the "(Tn: ...)" comment before each tool change: a flat end mill is a cylinder whose bottom is
its tip; a ball-nose is a cylinder on a hemisphere whose bottom point is its tip.
"""

from __future__ import annotations

import math
import re

import numpy as np

TOOL = re.compile(r"\(T(\d+): (flat end mill|ball-nose end mill|bull-nose end mill) ⌀([\d.]+) mm(?: \(corner R([\d.]+) mm\))?")


def moves(text: str):
    """(step number, tool number, rapid?, start (x, y, z), end (x, y, z)) for every motion."""
    tool, step, pos, mode = 0, 0, [0.0, 0.0, None], None
    for line in text.splitlines():
        m = re.match(r"\(STEP (\d+):", line)
        if m:
            step = int(m.group(1))
        code = line.split("(")[0].split()
        if not code or code == ["%"]:
            continue
        new = list(pos)
        for w in code:
            if w[0] == "T" and w[1:].isdigit():
                tool = int(w[1:])
            elif w in ("G0", "G00"):
                mode = "G0"
            elif w in ("G1", "G01"):
                mode = "G1"
            elif w[0] in "XYZ" and mode in ("G0", "G1"):
                new["XYZ".index(w[0])] = float(w[1:])
        if "G28" in code or "G53" in code:
            continue
        if new != pos and pos[2] is not None and mode in ("G0", "G1"):
            yield step, tool, mode == "G0", tuple(pos), tuple(new)
        pos = new


def check(text: str, part_height, block: tuple[float, float, float], cell: float = 0.1, sample: float = 0.1) -> dict:
    """Replay `text` on a block [x, y, z] (X0 Y0 its centre, Z0 its top) over a part whose height at program (x, y)
    is part_height(xs, ys) (arrays in, array out). Returns per step: the deepest gouge measured straight down and
    where, the deepest measured square to the surface ("normal"), the most a rapid move took off, and the least and
    most stock left over the part after the step."""
    # a tool: its radius and its corner radius (0 flat, the radius for a ball-nose, between for a bull-nose)
    tools = {int(n): (float(d) / 2, float(d) / 2 if kind.startswith("ball") else float(c) if c else 0.0) for n, kind, d, c in TOOL.findall(text)}
    w, h, depth = block
    xs = np.arange(-w / 2 + cell / 2, w / 2, cell)
    ys = np.arange(-h / 2 + cell / 2, h / 2, cell)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    part = part_height(gx, gy)
    # how steep the part is in each cell: a gouge measured straight down is this much more than square to the
    # surface (on a wall's edge cell, where the height jumps, it is near nothing)
    gpx, gpy = np.gradient(part, cell)
    cos = 1.0 / np.sqrt(1.0 + gpx * gpx + gpy * gpy)
    top = np.zeros(gx.shape)
    out: dict = {}

    def summary(step):
        left = top - part
        k = int(np.argmax(left))
        return {"left_least": float(left.min()), "left_most": float(left.max()),
                "left_most_at": (float(gx.flat[k]), float(gy.flat[k])), "top": top.copy()}

    last_step = None
    for step, tool, rapid, a, b in moves(text):
        if step != last_step:
            if last_step is not None:
                out[last_step].update(summary(last_step))
            out.setdefault(step, {"gouge": 0.0, "gouge_at": None, "normal": 0.0, "rapid": 0.0, "rapid_at": None})
            last_step = step
        r, cr = tools[tool]
        a, b = np.array(a), np.array(b)
        n = max(int(math.ceil(np.linalg.norm(b[:2] - a[:2]) / sample)), 1)
        if abs(b[2] - a[2]) > 0 and np.linalg.norm(b[:2] - a[:2]) < 1e-9:
            n = 1  # straight up or down: its lowest point is one of its ends
        for k in range(n + 1):
            c = a + (b - a) * k / n
            i0 = max(int((c[0] - r + w / 2) / cell) - 1, 0)
            i1 = min(int((c[0] + r + w / 2) / cell) + 2, len(xs))
            j0 = max(int((c[1] - r + h / 2) / cell) - 1, 0)
            j1 = min(int((c[1] + r + h / 2) / cell) + 2, len(ys))
            if i0 >= i1 or j0 >= j1:
                continue
            X, Y = gx[i0:i1, j0:j1], gy[i0:i1, j0:j1]
            d2 = (X - c[0]) ** 2 + (Y - c[1]) ** 2
            inside = d2 <= r * r
            if not inside.any():
                continue
            # the tool's bottom: flat out to r - cr, then its corner's quarter circle
            k = np.clip(np.sqrt(d2) - (r - cr), 0.0, cr)
            bottom = c[2] + cr - np.sqrt(np.maximum(cr * cr - k * k, 0.0))
            region = top[i0:i1, j0:j1]
            took = np.where(inside, region - bottom, 0.0)
            if rapid and took.max() > 1e-6:
                if took.max() > out[step]["rapid"]:
                    out[step]["rapid"], out[step]["rapid_at"] = float(took.max()), tuple(c)
            into = np.where(inside, part[i0:i1, j0:j1] - bottom, -1e9)
            if into.max() > out[step]["gouge"]:
                out[step]["gouge"], out[step]["gouge_at"] = float(into.max()), tuple(c)
            out[step]["normal"] = max(out[step]["normal"], float((into * cos[i0:i1, j0:j1]).max()))
            top[i0:i1, j0:j1] = np.where(inside, np.minimum(region, bottom), region)
    if last_step is not None:
        out[last_step].update(summary(last_step))
    out["top"], out["part"], out["x"], out["y"] = top, part, gx, gy
    return out
