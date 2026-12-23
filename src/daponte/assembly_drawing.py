"""Assembly drawings (roadmap item 177e), for `drw.assembly_drawing`: the assembly in isometric with a numbered
balloon on a leader to each different part, a parts list (item, part, quantity, material), and a second sheet with
the assembly exploded and ballooned the same way.

Items. Instances of the same part (the same definition, by its content revision) are one item, counted; items are
numbered in the order the assembly first places them. A part's name is its own (`cad.named`), else its instance
id less any trailing number.

Balloons. Each item's balloon points at one of its instances: a dot at the instance's centre as the view sees it,
a leader out to a ring round the view, the balloons spread along the ring in the order of their directions from
the view's centre so no two leaders cross near the ring and no two balloons touch.

Exploded. Every instance moves away from the assembly's centre by `explode` times its own distance from it (1 by
default: twice as far out), so parts that sat inside others come out where they can be seen and ballooned.
"""

from __future__ import annotations

import math

from .blueprint import CHAR, MARGIN, SHEETS, STD_SCALES, TEXT, Sheet, _bounds, fmt, project, to_view

BALLOON_R = 4.0
RING_GAP = 14.0  # from the view's outline to the balloons' centres
# an assembly drawing may use the in-between scales CAD programs offer for assemblies (1:3, 1:4) as well
SCALES = sorted(set(STD_SCALES) | {(1, 3), (1, 4)}, key=lambda t: -t[0] / t[1])


def _clean(shape):
    from OCP.BRepTools import BRepTools

    s = shape.val() if hasattr(shape, "val") else shape
    c = s.copy()
    BRepTools.Clean_s(c.wrapped)
    return c


def part_name(insts) -> str:
    """An item's name: its part's own (`cad.named`), else what its instances' ids share ("yoke" for yoke_left
    and yoke_right), else the first id."""
    title = getattr(insts[0].definition, "title", "") or ""
    if title:
        return title
    ids = [i.id for i in insts]
    if len(ids) == 1:
        return ids[0]
    # the words every id has, in the first id's order: yoke_left, yoke_right, left_yoke_left -> yoke
    words = [w for w in ids[0].split("_") if all(w in i.split("_") for i in ids[1:])]
    return "_".join(words) or ids[0]


def items(assembly) -> list:
    """[(number, name, [instances], material)] in the order the assembly first places each part: instances of one
    part are one item. A part with a name of its own (every bought part has its maker's) is the same part wherever
    it is named so; one without is known by its content revision."""
    from .std_cad import revision

    out: dict = {}
    for inst in assembly.instances:
        title = getattr(inst.definition, "title", "") or ""
        key = ("named", title) if title else ("revision", revision(inst.definition))
        if key not in out:
            mat = getattr(inst.definition, "material", None)
            out[key] = [len(out) + 1, "", [], mat.name if mat is not None else ""]
        out[key][2].append(inst)
    for v in out.values():
        v[1] = part_name(v[2])
    return [tuple(v) for v in out.values()]


class AssemblyDrawing:
    """Two sheets: the assembly with balloons and its parts list, and the assembly exploded."""

    def __init__(self, assembly, name: str, title: str | None = None, explode: float = 1.0,
                 sheet: str | None = None):
        self.assembly, self.name, self.title = assembly, name, title or name
        self.explode, self.sheet_name = explode, sheet
        self._sheets = None
        self.items = items(assembly)

    def sheets(self) -> list:
        if self._sheets is None:
            first = self._draw(False)
            first.scale = self.scale
            second = self._draw(True, self.sheet_size)  # both on one size of sheet
            second.scale = self.scale
            self._sheets = [first, second]
        return self._sheets

    # ------------------------------------------------------------ geometry

    def _shapes(self, exploded: bool):
        """[(instance, solid)] placed, moved out when exploded."""
        import cadquery as cq

        placed = [(i, _clean(i.placed.shape)) for i in self.assembly.instances]
        if not exploded:
            return placed
        centres = [s.BoundingBox().center for _, s in placed]
        mid = cq.Vector(sum(c.x for c in centres) / len(centres), sum(c.y for c in centres) / len(centres),
                        sum(c.z for c in centres) / len(centres))
        out = []
        for (inst, s), c in zip(placed, centres):
            d = (c - mid) * self.explode
            out.append((inst, s.translate(d)))
        return out

    # ------------------------------------------------------------ the sheet

    def _draw(self, exploded: bool, sheet: str | None = None) -> Sheet:
        import cadquery as cq

        shapes = self._shapes(exploded)
        whole = cq.Compound.makeCompound([s for _, s in shapes])
        vis, _ = project(whole, "iso")
        lo, hi = _bounds(vis)
        anchors = {}
        for num, _, insts, _ in self.items:
            inst = insts[0]
            s = next(sh for i, sh in shapes if i is inst)
            c = s.BoundingBox().center
            anchors[num] = to_view("iso", (c.x, c.y, c.z))
        rows = len(self.items) + 1
        table_w = 12 + max(40, max(len(n) for _, n, _, _ in self.items) * 3.2 * CHAR + 6) + 12 + \
            max(30, max(len(m) for _, _, _, m in self.items) * 3.2 * CHAR + 6)
        names = [sheet] if sheet else (list(SHEETS) if self.sheet_name is None else [self.sheet_name])
        # the largest scale that fits, on the smallest sheet that gives it
        order = [(sn, a, c) for a, c in SCALES for sn in names]
        for sn, a, c in order:
            W, H = SHEETS[sn]
            s = a / c
            room_w = W - 2 * MARGIN - (table_w + 8 if not exploded else 0) - 2 * 22
            room_h = H - 2 * MARGIN - 40 - 22 - 32  # balloons above; balloons and the view's name below
            # the parts list above the title block: rows 6.5 mm apart, closer (to 4.6) for a long list
            if not exploded:
                self.row_h = min(6.5, (H - 2 * MARGIN - 6 - 38) / rows)
            list_fits = exploded or self.row_h >= 4.6
            if (hi[0] - lo[0]) * s <= room_w and (hi[1] - lo[1]) * s <= room_h and list_fits:
                self.scale, self.sheet_size = (a, c), sn
                return self._lay(vis, lo, hi, anchors, s, W, H, table_w, exploded)
        raise ValueError(f"{self.name}: the assembly does not fit an A2 sheet at 1:20")

    def _lay(self, vis, lo, hi, anchors, s, W, H, table_w, exploded) -> Sheet:
        sh = Sheet(W, H)
        sh.poly([(MARGIN, MARGIN), (W - MARGIN, MARGIN), (W - MARGIN, H - MARGIN), (MARGIN, H - MARGIN)], w=0.5,
                closed=True)
        area_w = W - 2 * MARGIN - (table_w + 8 if not exploded else 0)
        area_h = H - 2 * MARGIN - 40
        vw, vh = (hi[0] - lo[0]) * s, (hi[1] - lo[1]) * s
        ox = MARGIN + (area_w - vw) / 2
        oy = MARGIN + (area_h - vh) / 2 + vh  # sheet y of the view's lowest point

        def at(u, v):
            return ox + (u - lo[0]) * s, oy - (v - lo[1]) * s

        for pl in vis:
            sh.poly([at(u, v) for u, v in pl], w=0.3)
        sh.take((ox, oy - vh, ox + vw, oy), view=True)
        label = "EXPLODED VIEW" if exploded else "ASSEMBLY"
        self._balloons(sh, anchors, at, (ox, oy - vh, ox + vw, oy))
        # below the ring of balloons
        sh.text(ox + vw / 2, oy + RING_GAP + BALLOON_R + 8, label, size=4.0, anchor="middle", bold=True)
        if not exploded:
            self._parts_list(sh, W, H, table_w)
        self._title(sh, W, H, exploded)
        return sh

    def _balloons(self, sh, anchors, at, box):
        """Balloons on a ring 14 mm outside the view, in the order of their directions from its centre."""
        x0, y0, x1, y1 = box
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        gap = RING_GAP
        rx0, ry0, rx1, ry1 = x0 - gap, y0 - gap, x1 + gap, y1 + gap
        perim = 2 * ((rx1 - rx0) + (ry1 - ry0))

        def ring_param(ax, ay):
            """Where the ray from the centre through (ax, ay) meets the ring, as a distance along it (clockwise
            from the top-left corner)."""
            dx, dy = ax - cx, ay - cy
            if abs(dx) < 1e-9 and abs(dy) < 1e-9:
                dy = -1.0
            ts = []
            for t in ((rx0 - cx) / dx if dx else math.inf, (rx1 - cx) / dx if dx else math.inf,
                      (ry0 - cy) / dy if dy else math.inf, (ry1 - cy) / dy if dy else math.inf):
                if t > 0:
                    ts.append(t)
            t = min(ts)
            px, py = cx + dx * t, cy + dy * t
            if abs(py - ry0) < 1e-6:
                return px - rx0
            if abs(px - rx1) < 1e-6:
                return (rx1 - rx0) + (py - ry0)
            if abs(py - ry1) < 1e-6:
                return (rx1 - rx0) + (ry1 - ry0) + (rx1 - px)
            return 2 * (rx1 - rx0) + (ry1 - ry0) + (ry1 - py)

        def ring_point(p):
            p %= perim
            w, h = rx1 - rx0, ry1 - ry0
            if p < w:
                return rx0 + p, ry0
            p -= w
            if p < h:
                return rx1, ry0 + p
            p -= h
            if p < w:
                return rx1 - p, ry1
            p -= w
            return rx0, ry1 - p

        pts = []
        for num, (u, v) in anchors.items():
            ax, ay = at(u, v)
            pts.append([ring_param(ax, ay), num, ax, ay])
        pts.sort()
        # spread along the ring: start after the widest gap between neighbours, then merge into clusters any
        # balloons closer than `need`, each cluster centred on where its balloons would be
        n = len(pts)
        need = 2 * BALLOON_R + 2.0
        if n * need > perim:
            need = perim / n
        if n > 1:
            gaps = [((pts[(i + 1) % n][0] - pts[i][0]) % perim, i) for i in range(n)]
            start = (max(gaps)[1] + 1) % n
            pts = pts[start:] + pts[:start]
            base = pts[0][0]
            want = [(p[0] - base) % perim for p in pts]
            # a cluster's balloons sit `need` apart from its start; S is the sum over its members of (wanted
            # position - need * place in the cluster), so its best start (least squares) is S / count
            clusters = []  # [first index, count, S]
            for i, w in enumerate(want):
                clusters.append([i, 1, w])
                while len(clusters) > 1:
                    a, b = clusters[-2], clusters[-1]
                    end_a = a[2] / a[1] + need * (a[1] - 1)
                    if b[2] / b[1] - end_a >= need:
                        break
                    clusters[-2:] = [[a[0], a[1] + b[1], a[2] + b[2] - need * a[1] * b[1]]]
            for first, count, total in clusters:
                for k in range(count):
                    pts[first + k][0] = base + total / count + need * k
        self.balloons = []
        for p, num, ax, ay in pts:
            bx, by = ring_point(p)
            d = math.hypot(bx - ax, by - ay) or 1.0
            ex, ey = bx - (bx - ax) / d * BALLOON_R, by - (by - ay) / d * BALLOON_R
            sh.line(ax, ay, ex, ey, w=0.18)
            sh.items.append(("fill", [(ax + 0.6 * math.cos(t * math.pi / 4), ay + 0.6 * math.sin(t * math.pi / 4))
                                      for t in range(8)]))
            sh.poly([(bx + BALLOON_R * math.cos(t * math.pi / 18), by + BALLOON_R * math.sin(t * math.pi / 18))
                     for t in range(36)], w=0.3, closed=True)
            sh.text(bx, by + 1.3, str(num), size=3.6, anchor="middle", bold=True, take=False)
            sh.take((bx - BALLOON_R, by - BALLOON_R, bx + BALLOON_R, by + BALLOON_R))
            self.balloons.append((num, bx, by))

    def _parts_list(self, sh, W, H, table_w):
        """The parts list, top right, above the title block: ITEM, PART, QTY, MATERIAL."""
        name_w = max(40, max(len(n) for _, n, _, _ in self.items) * 3.2 * CHAR + 6)
        cols = [0, 12, 12 + name_w, 24 + name_w]
        x0 = W - MARGIN - table_w
        y = MARGIN + 6
        rows = [("ITEM", "PART", "QTY", "MATERIAL")] + [(str(k), n, str(len(i)), m or "-") for k, n, i, m in self.items]
        rh = self.row_h
        for r, row in enumerate(rows):
            yy = y + rh * r
            for c, cell in zip(cols, row):
                sh.text(x0 + c + 1.5, yy + rh / 2 + 1.2, cell, size=3.2, bold=r == 0, take=False)
            sh.line(x0, yy + rh, x0 + table_w, yy + rh, w=0.18 if r else 0.35)
        bottom = y + rh * len(rows)
        sh.poly([(x0, y), (x0 + table_w, y), (x0 + table_w, bottom), (x0, bottom)], w=0.35, closed=True)
        for c in cols[1:]:
            sh.line(x0 + c, y, x0 + c, bottom, w=0.18)
        sh.take((x0, y, x0 + table_w, bottom))

    def _title(self, sh, W, H, exploded):
        a, c = self.scale
        rows = [("TITLE", self.title + (" (exploded)" if exploded else "")), ("ASSEMBLY", self.name),
                ("PARTS", f"{sum(len(i) for _, _, i, _ in self.items)} in {len(self.items)} items"),
                ("SCALE", f"{a}:{c}"), ("SHEET", f"{self.sheet_size}, {2 if exploded else 1} of 2"),
                ("UNITS", "mm"), ("DRAWN", "Da Ponte, from the model")]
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
        lines = [f"{self.name}: {len(self.items)} items, {sum(len(i) for _, _, i, _ in self.items)} parts, "
                 f"{self.sheet_size} at {a}:{c}, 2 sheets (assembly with parts list, exploded)"]
        for num, name, insts, mat in self.items:
            lines.append(f"  {num}. {name} x{len(insts)}" + (f" ({mat})" if mat else ""))
        return "\n".join(lines)


__all__ = ["AssemblyDrawing", "items", "part_name"]
