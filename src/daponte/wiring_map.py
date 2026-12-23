"""A wiring map (roadmap item 177i), for `drw.wiring_map`: the robot in isometric as thin grey lines, every wire of
its harness drawn over it in its own colour where it runs (as if the robot were glass), each wire numbered by a
balloon on a leader, and the cut list as a table along the sheet's foot: what each wire is cut from, its length, and how it is
finished. One sheet: the smallest sheet and the largest scale on which the view and the table fit.

The wires come from std.wiring (`wiring.drawn(wires)`): each conductor's centre line, thickness and colour, its
label, and the table's rows. A wire is drawn as its colour over a dark edge a little wider, at its thickness to scale
(never thinner than 0.35 mm on the paper), the farthest first so that nearer ones lie over them.
"""

from __future__ import annotations

import math

from .blueprint import CHAR, MARGIN, SHEETS, STD_SCALES, Sheet, _bounds, project, to_view, VIEWS

SCALES = sorted(set(STD_SCALES) | {(1, 3), (1, 4)}, key=lambda t: -t[0] / t[1])
BALLOON_R = 3.2
ROBOT_GREY = "#9AA0A8"
EDGE = "#202124"
HEADERS = ("NO.", "WIRE", "FROM", "TO", "CUT FROM", "LENGTH", "NOTES")


def _mm(q) -> float:
    return q.n * 1000.0


def read_drawn(drawn) -> dict:
    """The fields of a wiring.Drawn record as plain Python: paths in mm, widths in mm, colours, labels, rows."""
    f = getattr(drawn, "fields", None)
    need = ("paths", "widths", "colours", "labels", "rows")
    if not isinstance(f, dict) or any(k not in f for k in need):
        raise ValueError("wiring: give what wiring.drawn(wires) returns")
    paths = [[tuple(_mm(c) for c in p) for p in path] for path in f["paths"]]
    return {"paths": paths, "widths": [_mm(w) for w in f["widths"]], "colours": list(f["colours"]),
            "labels": list(f["labels"]), "rows": [list(r) for r in f["rows"]]}


class WiringMap:
    """One sheet: the robot and its harness, ballooned, with the cut list."""

    def __init__(self, assembly, drawn: dict, name: str, title: str | None = None, sheet: str | None = None):
        self.assembly, self.drawn, self.name, self.title = assembly, drawn, name, title or name
        self.sheet_name = sheet
        self._sheets = None
        if not drawn["paths"]:
            raise ValueError("a wiring map needs at least one wire")

    def sheets(self) -> list:
        if self._sheets is None:
            self._sheets = [self._draw()]
        return self._sheets

    # ------------------------------------------------------------ the table's columns

    def _columns(self) -> list:
        rows = [list(HEADERS)] + [[str(i + 1)] + r for i, r in enumerate(self.drawn["rows"])]
        widths = []
        for c in range(len(HEADERS)):
            longest = max(len(r[c]) if c < len(r) else 0 for r in rows)
            widths.append(max(10.0, longest * 3.0 * CHAR + 4))
        return widths

    # ------------------------------------------------------------ the sheet

    def _draw(self) -> Sheet:
        import cadquery as cq

        solids = [i.placed.shape.val() if hasattr(i.placed.shape, "val") else i.placed.shape
                  for i in self.assembly.instances]
        vis, _ = project(cq.Compound.makeCompound(solids), "iso")
        wires2d = [[to_view("iso", p) for p in path] for path in self.drawn["paths"]]
        lo, hi = _bounds(vis + wires2d)
        cols = self._columns()
        table_w = sum(cols)
        rows = len(self.drawn["rows"]) + 1
        names = [self.sheet_name] if self.sheet_name else list(SHEETS)
        for a, c in SCALES:
            for sn in names:
                W, H = SHEETS[sn]
                s = a / c
                # the cut list along the sheet's foot, beside the title block; the view over the rest
                row_h = 4.8
                room_w = W - 2 * MARGIN - 2 * 22
                room_h = H - 2 * MARGIN - rows * row_h - 10 - 2 * 18 - 8
                if (hi[0] - lo[0]) * s <= room_w and (hi[1] - lo[1]) * s <= room_h and table_w <= W - 2 * MARGIN - 116:
                    self.scale, self.sheet_size, self.row_h = (a, c), sn, row_h
                    return self._lay(vis, wires2d, lo, hi, s, W, H, cols)
        raise ValueError(f"{self.name}: the robot and its cut list do not fit an A2 sheet at 1:20")

    def _lay(self, vis, wires2d, lo, hi, s, W, H, cols) -> Sheet:
        sh = Sheet(W, H)
        sh.scale = self.scale
        sh.poly([(MARGIN, MARGIN), (W - MARGIN, MARGIN), (W - MARGIN, H - MARGIN), (MARGIN, H - MARGIN)], w=0.5,
                closed=True)
        area_w = W - 2 * MARGIN
        area_h = H - 2 * MARGIN - (len(self.drawn["rows"]) + 1) * self.row_h - 10
        vw, vh = (hi[0] - lo[0]) * s, (hi[1] - lo[1]) * s
        ox = MARGIN + (area_w - vw) / 2
        oy = MARGIN + (area_h - vh) / 2 + vh

        def at(u, v):
            return ox + (u - lo[0]) * s, oy - (v - lo[1]) * s

        for pl in vis:
            sh.stroke([at(u, v) for u, v in pl], 0.18, ROBOT_GREY)
        # the wires, farthest first: the depth of a path is its middle's along the view's direction
        d, _ = VIEWS["iso"]
        depth = [sum(p[0] * d[0] + p[1] * d[1] + p[2] * d[2] for p in path) / len(path) for path in self.drawn["paths"]]
        order = sorted(range(len(wires2d)), key=lambda k: depth[k])
        for k in order:
            pts = [at(u, v) for u, v in wires2d[k]]
            w = max(0.35, self.drawn["widths"][k] * s)
            sh.stroke(pts, w + 0.3, EDGE)
            sh.stroke(pts, w, self.drawn["colours"][k])
        sh.take((ox, oy - vh, ox + vw, oy), view=True)
        self._balloons(sh, wires2d, at)
        sh.text(ox + vw / 2, oy + 16, "WIRING MAP", size=4.0, anchor="middle", bold=True)
        self._table(sh, H, cols)
        self._title_block(sh, W, H)
        return sh

    def _balloons(self, sh, wires2d, at):
        """A numbered balloon for each wire, on a leader from a point along it to a free place beside it."""
        number = {r[0]: i + 1 for i, r in enumerate(self.drawn["rows"])}
        self.balloons = []
        for k, label in enumerate(self.drawn["labels"]):
            if not label or label not in number:
                continue
            pts = [at(u, v) for u, v in wires2d[k]]
            # the points along the path at fractions of its length, the middle first
            lens = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
            total = sum(lens) or 1.0
            placed = False
            for frac in (0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.1, 0.9):
                goal, i = frac * total, 0
                while i < len(lens) - 1 and goal > lens[i]:
                    goal -= lens[i]
                    i += 1
                t = goal / lens[i] if lens[i] else 0.0
                px = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t
                py = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t
                dx, dy = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
                n = math.hypot(dx, dy) or 1.0
                for side in (1, -1):
                    for reach in (9.0, 14.0, 20.0):
                        bx, by = px - dy / n * reach * side, py + dx / n * reach * side
                        box = (bx - BALLOON_R, by - BALLOON_R, bx + BALLOON_R, by + BALLOON_R)
                        if sh.free(box, pad=1.0, inside_views=True):
                            self._balloon(sh, px, py, bx, by, number[label])
                            placed = True
                            break
                    if placed:
                        break
                if placed:
                    break
            if not placed:  # crowded: on the path itself
                px, py = pts[len(pts) // 2]
                self._balloon(sh, px, py, px, py - 9, number[label])

    def _balloon(self, sh, px, py, bx, by, num):
        dist = math.hypot(bx - px, by - py) or 1.0
        ex, ey = bx - (bx - px) / dist * BALLOON_R, by - (by - py) / dist * BALLOON_R
        sh.line(px, py, ex, ey, w=0.18)
        sh.items.append(("fill", [(px + 0.5 * math.cos(t * math.pi / 4), py + 0.5 * math.sin(t * math.pi / 4))
                                  for t in range(8)]))
        sh.poly([(bx + BALLOON_R * math.cos(t * math.pi / 18), by + BALLOON_R * math.sin(t * math.pi / 18))
                 for t in range(36)], w=0.3, closed=True)
        sh.text(bx, by + 1.1, str(num), size=3.0, anchor="middle", bold=True, mask=True, take=False)
        sh.take((bx - BALLOON_R, by - BALLOON_R, bx + BALLOON_R, by + BALLOON_R))
        self.balloons.append((num, bx, by))

    def _table(self, sh, H, cols):
        """The cut list, along the sheet's foot at the left: number, wire, from, to, what it is cut from, length, notes."""
        rows = [list(HEADERS)] + [[str(i + 1)] + r for i, r in enumerate(self.drawn["rows"])]
        x0 = MARGIN
        y = H - MARGIN - self.row_h * len(rows)
        rh = self.row_h
        edges = [0.0]
        for c in cols:
            edges.append(edges[-1] + c)
        for r, row in enumerate(rows):
            yy = y + rh * r
            for c, cell in enumerate(row[:len(cols)]):
                sh.text(x0 + edges[c] + 1.5, yy + rh / 2 + 1.1, cell, size=3.0, bold=r == 0, take=False)
            sh.line(x0, yy + rh, x0 + edges[-1], yy + rh, w=0.18 if r else 0.35)
        bottom = y + rh * len(rows)
        sh.poly([(x0, y), (x0 + edges[-1], y), (x0 + edges[-1], bottom), (x0, bottom)], w=0.35, closed=True)
        for e in edges[1:-1]:
            sh.line(x0 + e, y, x0 + e, bottom, w=0.18)
        sh.take((x0, y, x0 + edges[-1], bottom))

    def _title_block(self, sh, W, H):
        a, c = self.scale
        rows = [("TITLE", self.title), ("DRAWING", self.name), ("WIRES", str(len(self.drawn["rows"]))),
                ("SCALE", f"{a}:{c}"), ("SHEET", f"{self.sheet_size}, 1 of 1"), ("UNITS", "mm"),
                ("DRAWN", "Da Ponte, from the model")]
        x0, y0 = W - MARGIN - 110, H - MARGIN - 34
        sh.poly([(x0, y0), (W - MARGIN, y0), (W - MARGIN, H - MARGIN), (x0, H - MARGIN)], w=0.35, closed=True)
        sh.take((x0, y0, W - MARGIN, H - MARGIN))
        for i, (k, v) in enumerate(rows):
            yy = y0 + 4.8 + 4.4 * i
            sh.text(x0 + 2, yy, k, size=3.0, bold=True, take=False)
            sh.text(x0 + 26, yy, v, size=3.2, take=False)

    def report(self) -> str:
        self.sheets()
        a, c = self.scale
        lines = [f"{self.name}: {len(self.drawn['rows'])} wires on the robot, {self.sheet_size} at {a}:{c}, 1 sheet "
                 "(wiring map with its cut list)"]
        for i, r in enumerate(self.drawn["rows"]):
            lines.append(f"  {i + 1}. {r[0]}: {r[4]} of {r[3]}, {r[1]} to {r[2]}")
        return "\n".join(lines)


__all__ = ["WiringMap", "read_drawn"]
