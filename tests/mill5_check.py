"""An independent check of tilted ("3+2") milling G-code from std.mill3d: replays the program on the block with each
tool's real shape, whichever way each step tilts it, and compares what is left with the part's exact distance field.

It reads only the G-code and a signed distance function for the part (negative inside, the true distance outside,
in work coordinates: X0 Y0 the block's top centre, Z0 its top face), never the planner's plan or cad.drop's
triangles, so a mistake in either shows up here: a gouge (the tool inside the part), a holder striking the part or
the stock, a rapid move through stock, or stock left where it should not be.

Tilted work planes: `G68.2 X Y Z I J K` (Fanuc's Euler form, Z-X-Z: the plane's axes are the columns of
Rz(I) Rx(J) Rz(K), its origin X Y Z in work coordinates), made the tool's direction by `G53.1`, cancelled by `G69`.
After any of these, and after `G28`, where the tool is in the new frame is unknown until a move names each axis.
Simultaneous 5-axis (std.mill3d's flank steps): `G43.5` turns on tool centre point control, under which a move's
X Y Z is the tool's tip in work coordinates and I J K its axis (from the tip toward the spindle), both interpolated
along the move (the axis along the great circle between its ends); `G49` turns it off, and the tool's position is
then unknown until a move names each axis.
A rotary axis (std.mill3d's bars): `G0 A<a>` turns the bar about its axis (Y0, Z = -r, from the program's
"(Origin: ... A turns about Y0 Z-r)" line) by -a, so a point p of the program is Rx(a)(p - c) + c of the bar at A0,
c the axis's point (0, 0, -r); the bar is round (bar=True), its square's corners empty from the start.

How. Against the part: every move is sampled, and at each sample the tool's inscribed balls up its axis (and a
flat end mill's bottom and the foot of its side) are measured with the distance field, all in large batches. The
stock: a voxel model of the block carries it from step to step; within a step, whose tool keeps one direction, the
stock is a height map seen along that direction (its top in each 0.1 mm column, from the voxels), cut by each
move like std.mill3d's own 3-axis check, and a rapid or a holder meeting it is caught there. After the step the
voxels above the map are taken away.

Tool shapes, from the "(Tn: ...)" comment before each tool change: a flat end mill is a cylinder whose bottom is
its tip; a ball-nose is a cylinder on a hemisphere whose bottom point is its tip; each reaches its `reach` up its
axis, and above that its holder (a cylinder of the holder's diameter) goes on up.
"""

from __future__ import annotations

import math
import re

import numpy as np

TOOL = re.compile(r"\(T(\d+): (flat end mill|ball-nose end mill|bull-nose end mill) ⌀([\d.]+) mm(?: \(corner R([\d.]+) mm\))?, \d+ flutes, reach ([\d.]+) mm, holder ⌀([\d.]+) mm")
WORD = re.compile(r"([A-Z])(-?[\d.]+)")


def rot_x(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def rot_z(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def euler(i: float, j: float, k: float) -> np.ndarray:
    """Fanuc's G68.2 Euler angles (degrees), Z-X-Z: the tilted plane's axes as columns."""
    return rot_z(math.radians(i)) @ rot_x(math.radians(j)) @ rot_z(math.radians(k))


def moves(text: str):
    """(step, tool, rapid?, start, end, origin, frame) for every motion: the points in the frame's own coordinates,
    the frame's origin and axes (columns) in work coordinates. A turn of the bar with the tool where it is (`G0 A`
    after a move named every axis) comes as (step, tool, "turn", position, position, origin, frame, (the turn's
    starting angle, its end, degrees)), in the frame it ends in."""
    tool, step, mode = 0, 0, None
    tcp, vec = False, np.array([0.0, 0.0, 1.0])
    origin, frame = np.zeros(3), np.eye(3)
    pos: list = [None, None, None]
    about = re.search(r"A turns about Y0 Z(-?[\d.]+)", text)
    axis = np.array([0.0, 0.0, float(about.group(1))]) if about else np.zeros(3)
    angle = 0.0
    for line in text.splitlines():
        m = re.match(r"\(STEP (\d+):", line)
        if m:
            step = int(m.group(1))
        code = line.split("(")[0].strip()
        if not code or code == "%":
            continue
        words = code.split()
        if "G68.2" in words:
            got = {w: float(v) for w, v in WORD.findall(code.replace("G68.2", ""))}
            origin = np.array([got.get("X", 0.0), got.get("Y", 0.0), got.get("Z", 0.0)])
            frame = euler(got.get("I", 0.0), got.get("J", 0.0), got.get("K", 0.0))
            pos = [None, None, None]
            continue
        if "G69" in words:
            origin, frame = np.zeros(3), np.eye(3)
            pos = [None, None, None]
            continue
        if "G43.5" in words:
            tcp, pos = True, list(pos)
            continue
        if "G49" in words and tcp:
            tcp, pos = False, [None, None, None]
            continue
        if tcp:
            new = list(pos)
            got = {w[0]: float(w[1:]) for w in words if w[0] in "XYZIJK"}
            for w in words:
                if w in ("G0", "G00"):
                    mode = "G0"
                elif w in ("G1", "G01"):
                    mode = "G1"
            for q, axis_name in enumerate("XYZ"):
                if axis_name in got:
                    new[q] = got[axis_name]
            nvec = np.array([got.get("I", vec[0]), got.get("J", vec[1]), got.get("K", vec[2])])
            nvec = nvec / np.linalg.norm(nvec)
            if None not in pos and None not in new and mode in ("G0", "G1") and (new != pos or not np.allclose(nvec, vec)):
                yield step, tool, mode == "G0", np.array(pos, dtype=float), np.array(new, dtype=float), np.zeros(3), np.eye(3), ("five", vec.copy(), nvec.copy())
            pos, vec = new, nvec
            continue
        if "G28" in words or "G53" in words:
            pos = [None, None, None]
            continue
        if "G53.1" in words:
            continue
        turned = [w for w in words if w[0] == "A"]
        if turned and any(w[0] == "C" for w in words):  # a trunnion's table levelled after G69: the frame is G68.2's
            pos = [None, None, None]
            continue
        if turned:
            if len(words) != 2 or words[0] not in ("G0", "G00"):
                raise ValueError(f"an A move with anything else on its line: {code}")
            was, angle = angle, float(turned[0][1:])
            frame = rot_x(math.radians(angle))
            origin = axis - frame @ axis
            if None not in pos and abs(angle - was) > 1e-9:  # the tool stays where it is (G28 before forgets it)
                yield step, tool, "turn", np.array(pos, dtype=float), np.array(pos, dtype=float), origin, frame, (was, angle)
            continue
        new = list(pos)
        for w in words:
            if w[0] == "T" and w[1:].isdigit():
                tool = int(w[1:])
            elif w in ("G0", "G00"):
                mode = "G0"
            elif w in ("G1", "G01"):
                mode = "G1"
            elif w[0] in "XYZ" and mode in ("G0", "G1"):
                new["XYZ".index(w[0])] = float(w[1:])
        if None not in pos and None not in new and new != pos and mode in ("G0", "G1"):
            yield step, tool, mode == "G0", np.array(pos, dtype=float), np.array(new, dtype=float), origin, frame, None
        pos = new


def check(text: str, sdf, block: tuple[float, float, float], voxel: float = 0.2, cell: float = 0.1, sample: float = 0.2,
          holder_length: float = 40.0, batch: int = 400_000, bar: bool = False) -> dict:
    """Replay `text` on a block [x, y, z] (X0 Y0 its centre, Z0 its top) over a part with signed distance sdf (an
    (N, 3) array in, N distances out). Per step: the deepest the tool went into the part ("gouge", and where), the
    nearest the holder came to the part ("holder", negative when it struck), the most stock a rapid move took off
    ("rapid"), and how far the holder went into stock ("holder_stock"). At the end, "left": the distance from the
    part of each voxel of stock still standing outside it (more than a voxel away), and "left_at" where."""
    # a tool: (ball-nose?, radius, reach, holder radius, corner radius: 0 flat, the radius for a ball-nose)
    tools = {int(n): (kind.startswith("ball"), float(d) / 2, float(reach), float(h) / 2,
                      float(d) / 2 if kind.startswith("ball") else float(c) if c else 0.0) for n, kind, d, c, reach, h in TOOL.findall(text)}
    w, h, depth = block
    xs = np.arange(-w / 2 + voxel / 2, w / 2, voxel)
    ys = np.arange(-h / 2 + voxel / 2, h / 2, voxel)
    zs = np.arange(-depth + voxel / 2, 0.0, voxel)
    gx, gy, gz = np.meshgrid(xs, ys, zs, indexing="ij")
    centres = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], axis=1)
    dist = sdf(centres)
    solid = np.ones(len(centres), dtype=bool)  # material still there (stock or part)
    if bar:  # a bar along x, its axis at Y0, Z = -depth / 2
        solid = centres[:, 1] ** 2 + (centres[:, 2] + depth / 2) ** 2 <= (depth / 2) ** 2
    out: dict = {}

    # every move sampled, in runs that keep one step, tool and frame, with the turns of the bar between them
    runs: list = []
    for step, tool, rapid, a, b, origin, frame, turn in moves(text):
        if rapid == "turn":
            runs.append({"turn": turn, "step": step, "tool": tool, "at": a})
            continue
        if turn is not None and turn[0] == "five":
            # the tip along the move, the axis along the great circle between its ends, every sample length and
            # every quarter of a degree
            u0, u1 = turn[1], turn[2]
            ang = math.acos(float(np.clip(u0 @ u1, -1.0, 1.0)))
            n = max(int(math.ceil(np.linalg.norm(b - a) / sample)), int(math.ceil(math.degrees(ang) / 0.25)), 1)
            f = np.arange(n + 1) / n
            pts = a + (b - a) * f[:, None]
            us = (np.repeat(u0[None, :], n + 1, axis=0) if ang < 1e-9
                  else (np.sin((1.0 - f) * ang)[:, None] * u0 + np.sin(f * ang)[:, None] * u1) / math.sin(ang))
            last = runs[-1] if runs else None
            if not last or last.get("kind") != "five" or last["step"] != step or last["tool"] != tool:
                last = {"kind": "five", "step": step, "tool": tool, "pts": [], "axes": [], "rapid": []}
                runs.append(last)
            last["pts"].append(pts)
            last["axes"].append(us)
            last["rapid"].append(np.full(len(pts), rapid))
            continue
        n = max(int(math.ceil(np.linalg.norm(b - a) / sample)), 1)
        pts = a + (b - a) * (np.arange(n + 1) / n)[:, None]
        last = runs[-1] if runs else None
        if (not last or "turn" in last or last.get("kind") == "five" or last["step"] != step or last["tool"] != tool or not np.allclose(last["frame"], frame)
                or not np.allclose(last["origin"], origin)):
            last = {"step": step, "tool": tool, "origin": origin, "frame": frame, "pts": [], "rapid": []}
            runs.append(last)
        last["pts"].append(pts)
        last["rapid"].append(np.full(len(pts), rapid))

    vx = np.array([xs[0], ys[0], zs[0]])
    shape = (len(xs), len(ys), len(zs))
    about = re.search(r"A turns about Y0 Z(-?[\d.]+)", text)
    axis_c = np.array([0.0, 0.0, float(about.group(1))]) if about else np.zeros(3)
    for st in runs:
        step = st["step"]
        got = out.setdefault(step, {"gouge": 0.0, "gouge_at": None, "holder": 1e9, "holder_at": None, "rapid": 0.0, "rapid_at": None,
                                    "holder_stock": 0.0, "holder_stock_at": None})
        ball, r, reach, hr, cr = tools[st["tool"]]
        if "turn" in st:
            # the bar turning under the tool, every quarter of a degree: the tool's axis balls and its holder against
            # the part, and the stock in reach of its cutting end (the ball and the shank up to the ball's diameter),
            # which a move that cuts nothing must not meet
            a0, a1 = st["turn"]
            for ang in np.linspace(a0, a1, max(int(math.ceil(abs(a1 - a0) / 0.25)), 1) + 1):
                F = rot_x(math.radians(ang))
                tip = axis_c - F @ axis_c + F @ st["at"]
                u = F[:, 2]
                ups = np.arange(r, reach + 1e-9, 0.2)
                into = float((r - sdf(tip + ups[:, None] * u)).max())
                if into > got["gouge"]:
                    got["gouge"], got["gouge_at"] = into, tuple(tip)
                lift = np.arange(reach + hr, reach + holder_length, 1.0)
                if len(lift):
                    room = float(sdf(tip + lift[:, None] * u).min() - hr)
                    if room < got["holder"]:
                        got["holder"], got["holder_at"] = room, tuple(tip)
                lo_i = np.maximum(np.floor((tip - 3.0 * r - vx) / voxel).astype(int), 0)
                hi_i = np.minimum(np.ceil((tip + 3.0 * r - vx) / voxel).astype(int) + 1, np.array(shape))
                if (hi_i <= lo_i).any():
                    continue
                gi = np.stack(np.meshgrid(*[np.arange(lo_i[q], hi_i[q]) for q in range(3)], indexing="ij"), axis=-1).reshape(-1, 3)
                flat = np.ravel_multi_index(gi.T, shape)
                live = flat[solid[flat]]
                if not len(live):
                    continue
                rel = centres[live] - tip
                along = rel @ u
                side = np.linalg.norm(rel - along[:, None] * u, axis=1)
                ballc = np.linalg.norm(rel - r * u, axis=1)
                inside = np.maximum(r - ballc, np.where((along >= r) & (along <= 2.0 * r), r - side, -1e9)) - voxel * 0.87
                took = float(inside.max())
                if took > got["rapid"]:
                    got["rapid"], got["rapid_at"] = took, tuple(tip)
            continue
        if st.get("kind") == "five":
            if 0.0 < cr < r:
                raise ValueError("the replay models a bull-nose only on 3-axis and tilted runs")
            five_run(st, got, sdf, centres, solid, r, reach, hr, ball, voxel, holder_length, batch)
            continue
        R, o = st["frame"], st["origin"]
        u = R[:, 2]
        local = np.concatenate(st["pts"])
        rapid = np.concatenate(st["rapid"])
        tips = o + local @ R.T  # work coordinates

        # ---- against the part, in batches: inscribed balls up the axis, a flat tool's bottom and foot, the holder
        axis = np.arange(r, reach + 1e-9, 0.2)
        e1 = R[:, 0]
        e2 = R[:, 1]
        # a flat end mill's bottom and the foot of its side: small balls (radius rho) inside it, their bottoms on its
        # bottom face, in rings out to its rim, 0.4 mm apart (a ball's depth into a face is exact, and between balls
        # at most rho - sqrt(rho^2 - 0.2^2) is missed)
        rho = min(0.5, r / 3.0)
        small = np.zeros((0, 3))
        if 0.0 < cr < r:
            # a bull-nose: balls of its corner radius on a disc of radius r - cr, their bottoms on its tip's plane,
            # and up its rim to where the side balls take over (the tool is exactly the disc swept by that ball)
            rho = cr
            small = np.array([rr * math.cos(a) * e1 + rr * math.sin(a) * e2 + z * u
                              for rr in sorted({0.0, (r - cr) / 2.0, r - cr})
                              for a in np.linspace(0, 2 * math.pi, max(int(2 * math.pi * rr / 0.4), 1), endpoint=False)
                              for z in (np.arange(cr, r + 1e-9, 0.2) if rr == r - cr else [cr])])
        elif not ball:
            small = np.array([rr * math.cos(a) * e1 + rr * math.sin(a) * e2 + rho * u
                              for rr in sorted({0.0, (r - rho) / 2.0, r - rho})
                              for a in np.linspace(0, 2 * math.pi, max(int(2 * math.pi * rr / 0.4), 1), endpoint=False)])
        # the holder: its flat end (rings 1 mm apart) and its side as far up as its radius, then balls of its
        # radius up its axis
        lift = np.arange(reach + hr, reach + holder_length, 1.0)
        face = np.array([reach * u] + [rho * math.cos(a) * e1 + rho * math.sin(a) * e2 + (reach + z) * u
                                       for rho in np.arange(1.0, hr + 1e-9, 1.0) if rho <= hr
                                       for a in np.linspace(0, 2 * math.pi, max(int(2 * math.pi * rho), 6), endpoint=False)
                                       for z in ([0.0] if rho < hr - 1e-9 else np.arange(0.0, hr + 1e-9, 1.0))]
                        + [hr * math.cos(a) * e1 + hr * math.sin(a) * e2 + reach * u for a in np.linspace(0, 2 * math.pi, max(int(2 * math.pi * hr), 6), endpoint=False)])
        per = len(axis) + len(small) + len(lift) + len(face)
        chunk = max(batch // per, 1)
        for k0 in range(0, len(tips), chunk):
            t = tips[k0:k0 + chunk]
            near = sdf(t + r * u) < r + 2.0 * reach + hr  # the rest are too far for anything to touch
            if not near.any():
                continue
            t = t[near]
            idx = np.nonzero(near)[0] + k0
            deep = r - sdf((t[:, None, :] + axis[None, :, None] * u).reshape(-1, 3)).reshape(len(t), len(axis))
            into = deep.max(axis=1)
            if len(small):
                close = sdf(t) < 1.5 * r
                if close.any():
                    flat = rho - sdf((t[close][:, None, :] + small[None, :, :]).reshape(-1, 3)).reshape(int(close.sum()), len(small))
                    into[close] = np.maximum(into[close], flat.max(axis=1))
            q = int(np.argmax(into))
            if into[q] > got["gouge"]:
                got["gouge"], got["gouge_at"] = float(into[q]), tuple(tips[idx[q]])
            room = sdf((t[:, None, :] + lift[None, :, None] * u).reshape(-1, 3)).reshape(len(t), len(lift)).min(axis=1) - hr
            # the end and the foot of the side lie within sqrt(2) times the radius of the end's centre
            end = sdf(t + reach * u) < 1.5 * hr
            if end.any():
                room[end] = np.minimum(room[end], sdf((t[end][:, None, :] + face[None, :, :]).reshape(-1, 3)).reshape(int(end.sum()), len(face)).min(axis=1))
            q = int(np.argmin(room))
            if room[q] < got["holder"]:
                got["holder"], got["holder_at"] = float(room[q]), tuple(tips[idx[q]])

        # ---- the stock, seen along the step's tool: a height map from the voxels, cut move by move
        # the voxels whose columns this run's tool or holder can reach (a pass along a bar reaches a narrow band)
        pad = max(r, hr) + 2.0 * voxel + 1.0
        near = np.nonzero(solid)[0]
        vn = (centres[near] - o) @ R
        keep = np.all((vn[:, :2] >= local[:, :2].min(axis=0) - pad) & (vn[:, :2] <= local[:, :2].max(axis=0) + pad), axis=1)
        near, vl = near[keep], vn[keep]  # voxel centres in the run's frame
        if not len(near):
            continue
        lo = vl[:, :2].min(axis=0) - r - 1.0
        hi = vl[:, :2].max(axis=0) + r + 1.0
        nx, ny = int(math.ceil((hi[0] - lo[0]) / cell)), int(math.ceil((hi[1] - lo[1]) / cell))
        cx = lo[0] + cell * (np.arange(nx) + 0.5)
        cy = lo[1] + cell * (np.arange(ny) + 0.5)
        top = np.full((nx, ny), -1e9)
        # each voxel stands over the columns its footprint covers (a voxel seen tilted covers more than one)
        reachv = voxel * 0.5 * np.array([np.abs(R[:, 0]).sum(), np.abs(R[:, 1]).sum()])
        live = np.arange(len(near))
        for di in np.arange(-reachv[0], reachv[0] + 1e-9, cell):
            for dj in np.arange(-reachv[1], reachv[1] + 1e-9, cell):
                ii = np.clip(((vl[live, 0] + di - lo[0]) / cell).astype(int), 0, nx - 1)
                jj = np.clip(((vl[live, 1] + dj - lo[1]) / cell).astype(int), 0, ny - 1)
                np.maximum.at(top, (ii, jj), vl[live, 2] + voxel * 0.5 * np.abs(R[:, 2]).sum())
        X, Y = np.meshgrid(cx, cy, indexing="ij")
        bot_rad = math.ceil(r / cell) + 1
        hol_rad = math.ceil(hr / cell) + 1
        every = max(int(round(0.5 / sample)), 1)  # the holder is checked every half millimetre, on a 0.5 mm grid
        stride = max(int(round(0.5 / cell)), 1)
        for q, (c, fast) in enumerate(zip(local, rapid)):
            i = int((c[0] - lo[0]) / cell)
            j = int((c[1] - lo[1]) / cell)
            # the holder over the stock first (where it stands at this point, before the tool takes anything)
            i0, i1, j0, j1 = max(i - hol_rad, 0), min(i + hol_rad + 1, nx), max(j - hol_rad, 0), min(j + hol_rad + 1, ny)
            if q % every == 0 and i0 < i1 and j0 < j1:
                d2 = (X[i0:i1:stride, j0:j1:stride] - c[0]) ** 2 + (Y[i0:i1:stride, j0:j1:stride] - c[1]) ** 2
                over = np.where(d2 <= hr * hr, top[i0:i1:stride, j0:j1:stride] - (c[2] + reach), -1e9)
                above = over.max()
                if above > got["holder_stock"]:
                    m = np.unravel_index(int(np.argmax(over)), over.shape)
                    col = np.array([X[i0:i1:stride, j0:j1:stride][m], Y[i0:i1:stride, j0:j1:stride][m], top[i0:i1:stride, j0:j1:stride][m]])
                    got["holder_stock"], got["holder_stock_at"] = float(above), (tuple(o + R @ c), tuple(o + R @ col))
            i0, i1, j0, j1 = max(i - bot_rad, 0), min(i + bot_rad + 1, nx), max(j - bot_rad, 0), min(j + bot_rad + 1, ny)
            if i0 >= i1 or j0 >= j1:
                continue
            d2 = (X[i0:i1, j0:j1] - c[0]) ** 2 + (Y[i0:i1, j0:j1] - c[1]) ** 2
            inside = d2 <= r * r
            if 0.0 < cr < r:  # a bull-nose's bottom: flat out to r - cr, then its corner's quarter circle
                k = np.clip(np.sqrt(d2) - (r - cr), 0.0, cr)
                bottom = c[2] + cr - np.sqrt(np.maximum(cr * cr - k * k, 0.0))
            else:
                bottom = c[2] + (r - np.sqrt(np.maximum(r * r - d2, 0.0)) if ball else 0.0)
            region = top[i0:i1, j0:j1]
            if fast:
                took = np.where(inside, region - bottom, 0.0).max()
                if took > got["rapid"]:
                    got["rapid"], got["rapid_at"] = float(took), tuple(o + R @ c)
            top[i0:i1, j0:j1] = np.where(inside, np.minimum(region, bottom), region)
        # the voxels now above the map are gone (their centres above the top of their column)
        ii = np.clip(((vl[:, 0] - lo[0]) / cell).astype(int), 0, nx - 1)
        jj = np.clip(((vl[:, 1] - lo[1]) / cell).astype(int), 0, ny - 1)
        solid[near] &= vl[:, 2] <= top[ii, jj]

    left = solid & (dist > voxel)
    out["left"] = dist[left]
    out["left_at"] = centres[left]
    return out


def five_run(st: dict, got: dict, sdf, centres: np.ndarray, solid: np.ndarray, r: float, reach: float, hr: float, ball: bool,
             voxel: float, holder_length: float, batch: int) -> None:
    """A run of simultaneous 5-axis moves, every sample with its own axis: against the part as in a tilted run
    (inscribed balls up the axis, a flat end mill's bottom as small balls, the holder), and against the stock
    voxel by voxel: what lies inside the tool's cutting length is cut away, a rapid must find none, and the holder
    (from the reach up) none either."""
    tips = np.concatenate(st["pts"])
    us = np.concatenate(st["axes"])
    rapid = np.concatenate(st["rapid"])
    helper = np.where(np.abs(us[:, 2:3]) < 0.9, np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0]))
    e1 = np.cross(us, helper)
    e1 /= np.linalg.norm(e1, axis=1)[:, None]
    e2 = np.cross(us, e1)
    axis = np.arange(r, reach + 1e-9, 0.2)
    rho = min(0.5, r / 3.0)
    rings = [(rr, a) for rr in sorted({0.0, (r - rho) / 2.0, r - rho}) for a in np.linspace(0, 2 * math.pi, max(int(2 * math.pi * rr / 0.4), 1), endpoint=False)]
    lift = np.arange(reach + hr, reach + holder_length, 1.0)
    face = [(rr, a) for rr in np.arange(1.0, hr + 1e-9, 1.0) for a in np.linspace(0, 2 * math.pi, max(int(2 * math.pi * rr), 6), endpoint=False)]
    per = len(axis) + len(rings) + len(lift) + len(face) + 1
    chunk = max(batch // per, 1)
    for k0 in range(0, len(tips), chunk):
        T, U, E1, E2 = tips[k0:k0 + chunk], us[k0:k0 + chunk], e1[k0:k0 + chunk], e2[k0:k0 + chunk]
        deep = r - sdf((T[:, None, :] + axis[None, :, None] * U[:, None, :]).reshape(-1, 3)).reshape(len(T), len(axis))
        into = deep.max(axis=1)
        if not ball:
            rr = np.array([q[0] for q in rings])
            aa = np.array([q[1] for q in rings])
            pts = (T[:, None, :] + (rr * np.cos(aa))[None, :, None] * E1[:, None, :] + (rr * np.sin(aa))[None, :, None] * E2[:, None, :] + rho * U[:, None, :])
            into = np.maximum(into, (rho - sdf(pts.reshape(-1, 3))).reshape(len(T), len(rings)).max(axis=1))
        q = int(np.argmax(into))
        if into[q] > got["gouge"]:
            got["gouge"], got["gouge_at"] = float(into[q]), tuple(T[q])
        room = sdf((T[:, None, :] + lift[None, :, None] * U[:, None, :]).reshape(-1, 3)).reshape(len(T), len(lift)).min(axis=1) - hr
        if face:
            rr = np.array([f[0] for f in face])
            aa = np.array([f[1] for f in face])
            pts = (T[:, None, :] + reach * U[:, None, :] + (rr * np.cos(aa))[None, :, None] * E1[:, None, :] + (rr * np.sin(aa))[None, :, None] * E2[:, None, :])
            room = np.minimum(room, sdf(pts.reshape(-1, 3)).reshape(len(T), len(face)).min(axis=1))
        q = int(np.argmin(room))
        if room[q] < got["holder"]:
            got["holder"], got["holder_at"] = float(room[q]), tuple(T[q])
    # the stock: the voxels still standing near the run, taken in order, a few samples at a time
    top = tips + (reach + holder_length) * us
    pad = max(r, hr) + voxel
    lo = np.minimum(tips.min(axis=0), top.min(axis=0)) - pad
    hi = np.maximum(tips.max(axis=0), top.max(axis=0)) + pad
    live = np.nonzero(solid & np.all((centres >= lo) & (centres <= hi), axis=1))[0]
    step = 32
    for k0 in range(0, len(tips), step):
        T, U, F = tips[k0:k0 + step], us[k0:k0 + step], rapid[k0:k0 + step]
        cut_lo = np.minimum(T.min(axis=0), (T + (reach + holder_length) * U).min(axis=0)) - pad
        cut_hi = np.maximum(T.max(axis=0), (T + (reach + holder_length) * U).max(axis=0)) + pad
        cand = live[solid[live]]
        cand = cand[np.all((centres[cand] >= cut_lo) & (centres[cand] <= cut_hi), axis=1)]
        if not len(cand):
            continue
        w = centres[cand][None, :, :] - T[:, None, :]
        along = np.einsum("ijk,ik->ij", w, U)
        side = np.linalg.norm(w - along[:, :, None] * U[:, None, :], axis=2)
        if ball:
            # a ball-nose: below its ball's middle only the ball cuts
            to_mid = np.sqrt(np.maximum(side * side + (r - along) ** 2, 0.0))
            inside = (along >= 0.0) & (along <= reach) & (side <= r) & ((along >= r) | (to_mid <= r))
            depth = np.where(inside, np.where(along >= r, r - side, r - to_mid), -1e9) - voxel * 0.87
        else:
            inside = (along >= 0.0) & (along <= reach) & (side <= r)
            depth = np.where(inside, np.minimum(r - side, along), -1e9) - voxel * 0.87
        if F.any():
            took = depth[F].max(initial=-1e9)
            if took > got["rapid"]:
                i, jv = np.unravel_index(int(np.argmax(np.where(F[:, None], depth, -1e9))), depth.shape)
                got["rapid"], got["rapid_at"] = float(took), tuple(T[i])
        held = (along > reach) & (along <= reach + holder_length) & (side <= hr)
        hdepth = np.where(held, np.minimum(hr - side, along - reach), -1e9) - voxel * 0.87
        took = float(hdepth.max(initial=-1e9))
        if took > got["holder_stock"]:
            i, jv = np.unravel_index(int(np.argmax(hdepth)), hdepth.shape)
            got["holder_stock"], got["holder_stock_at"] = (took, (tuple(T[i]), tuple(centres[cand][jv])))
        solid[cand[inside.any(axis=0)]] = False


def plant(text: str, sdf, radius: float, depth: float = 0.1) -> str:
    """`text` with one finishing move pushed `depth` into the part: the first 5-axis cut, two thirds of the way
    through, whose ball (of `radius`) touches the part, moved along the surface's normal at its contact. A replay
    that misses it is not looking."""
    lines = text.split("\n")
    on = next(i for i, l in enumerate(lines) if l.startswith("G43.5"))
    cuts = [i for i, l in enumerate(lines) if i > on and l.startswith("G1") and " I" in l]
    word = lambda l, w: float(re.search(w + r"(-?[\d.]+)", l).group(1))
    for i in cuts[-len(cuts) // 3:]:
        tip = np.array([word(lines[i], w) for w in "XYZ"])
        centre = tip + radius * np.array([word(lines[i], w) for w in "IJK"])
        if abs(float(sdf(centre[None])[0]) - radius) > 0.01:
            continue  # not in contact here
        e = 1e-4
        grad = np.array([float(sdf((centre + e * d)[None])[0] - sdf((centre - e * d)[None])[0]) / (2 * e) for d in np.eye(3)])
        grad /= np.linalg.norm(grad)
        x, y, z = tip - depth * grad
        lines[i] = re.sub(r"X-?[\d.]+ Y-?[\d.]+ Z-?[\d.]+", f"X{x:.4f} Y{y:.4f} Z{z:.4f}", lines[i])
        return "\n".join(lines)
    raise AssertionError("no finishing move touches the part")

