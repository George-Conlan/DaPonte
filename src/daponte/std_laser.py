"""std.laser: flat parts cut from sheet, with kerf compensation and nesting (spec 10.7; roadmap item 60).

Inside `@fabricate(process: laser)`:

    import std.laser as laser;
    const k40 = laser.cutter(name: "K40", bed: [300 mm, 200 mm], kerf: 0.15 mm);
    const ply = laser.sheet(size: [300 mm, 200 mm], thickness: 3 mm, material: "birch plywood");
    export const cuts = laser.job(parts: [parts.bracket, parts.bracket, parts.cover], sheet: ply, cutter: k40);

A part must be a flat slab exactly as thick as the sheet: only a top face, a bottom face and vertical
walls. A pocket, a step, a chamfer or a fillet on a top edge cannot be cut by a laser and is refused
(LASER_NOT_PLANAR). Outlines come from the top face: the outer contour is offset outward and every hole
inward by half the kerf, so the parts come out at their design size. Parts are nested with a simple
shelf packing (left to right, rows bottom to top, each part tried both ways round, with `spacing:`
between them); it is not an optimal layout. `daponte build` writes the cut paths as SVG and DXF in mm.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "cutter": (("name", "text", True), ("bed", "length2", True), ("kerf", "length", True)),
    "sheet": (("size", "length2", True), ("thickness", "length", True), ("material", "text", True)),
    "job": (("parts", "parts", True), ("sheet", "laser_sheet", True), ("cutter", "laser_cutter", True),
            ("spacing", "length", False)),
}


@dataclass
class CutterVal:
    name: str
    bed: tuple  # mm
    kerf: float  # mm


@dataclass
class SheetVal:
    size: tuple  # mm
    thickness: float  # mm
    material: str


@dataclass
class LaserJobVal:
    sheet: SheetVal
    cutter: CutterVal
    placed: list = field(default_factory=list)  # (label, [paths as point lists, mm, sheet coordinates])
    used_area: float = 0.0  # mm² of parts
    report: str = ""

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "utilization":
            return Q(self.used_area / (self.sheet.size[0] * self.sheet.size[1]), units.DIMLESS)
        if name == "parts":
            return Q(len(self.placed), units.DIMLESS)
        if name == "report":
            return self.report
        raise AttributeError(name)


def _register_members() -> None:
    T.OPAQUE_MEMBERS["LaserJob"] = {"utilization": T.SCALAR, "parts": T.INT, "report": T.TEXT}


_register_members()


def outlines(part, thickness: float, kerf: float, label: str):
    """Kerf-compensated cut paths of a flat part (point lists in the part's XY, mm), and its area."""
    import cadquery as cq
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.TopAbs import TopAbs_REVERSED

    from .std_mechanics import MechError

    from .std_cad import exact_bbox

    solid = part.shape.val()
    x0, y0, z0, x1, y1, z1 = exact_bbox(solid)
    if abs((z1 - z0) - thickness) > 0.05:
        raise MechError("LASER_THICKNESS_MISMATCH", f"{label} is {z1 - z0:.4g} mm thick but the sheet is "
                        f"{thickness:.4g} mm", help="cut it from a sheet of the part's thickness, or change the part")
    tops = []
    for f in solid.Faces():
        n = f.normalAt()
        c = f.Center()
        if abs(n.z) < 1e-6:
            continue  # a vertical wall
        if f.geomType() == "PLANE" and abs(abs(n.z) - 1) < 1e-6 and (abs(c.z - z1) < 1e-6 or abs(c.z - z0) < 1e-6):
            if n.z > 0:
                tops.append(f)
            continue
        where = f"at z = {c.z - z0:.3g} mm" if f.geomType() == "PLANE" else f"({f.geomType().lower()} face)"
        raise MechError("LASER_NOT_PLANAR", f"{label} is not a flat part: it has a face {where} that is neither "
                        "its top, its bottom nor a vertical wall", help="a laser cuts straight through the sheet; "
                        "pockets, steps, chamfers and fillets on top edges cannot be cut")
    paths, area = [], 0.0
    for top in tops:
        area += top.Area()
        wires = [(top.outerWire(), kerf / 2)] + [(w, -kerf / 2) for w in top.innerWires()]
        for w, off in wires:
            ow = _offset(w, off) if off else w
            pts = []
            # the edges in the order the wire runs, each the way it runs (an edge may be stored reversed), so the
            # path follows the outline without jumping between edges
            walk = BRepTools_WireExplorer(ow.wrapped)
            while walk.More():
                e = cq.Edge(walk.Current())
                n = 1 if e.geomType() == "LINE" else max(8, int(math.ceil(e.Length() / 0.5)))
                ps = e.positions([k / n for k in range(n + 1)])
                if walk.Orientation() == TopAbs_REVERSED:
                    ps = ps[::-1]
                pts += [(p.x, p.y) for p in (ps if not pts else ps[1:])]
                walk.Next()
            paths.append(pts)
    return paths, area, (x0 - kerf / 2, y0 - kerf / 2, x1 - x0 + kerf, y1 - y0 + kerf)


def _offset(w, off: float):
    """A wire offset in its plane with sharp corners. Open CASCADE 7.9 offsets a wire that is one whole circle
    away from the origin to twice its place (a 10 mm hole at x = 20 mm came back at x = 40 mm, and up by the
    sheet's thickness): the edge's own placement is applied twice. Such a wire is made again from its circle
    already placed, with the same parameters and direction, and that is offset. Where the sharp corners do not
    close the outline up again (Open CASCADE's intersection join along a spline can give back a single open edge),
    the wire is offset with arc joins instead, as the beam's own round end rounds a corner."""
    import cadquery as cq
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire

    edges = w.Edges()
    if len(edges) == 1 and edges[0].geomType() == "CIRCLE" and not edges[0].wrapped.Location().IsIdentity():
        e = edges[0].wrapped
        first, last = BRep_Tool.Range_s(e)
        curve = BRep_Tool.Curve_s(e, first, last)  # the curve with the edge's placement applied
        fresh = BRepBuilderAPI_MakeEdge(curve, first, last).Edge()
        fresh.Orientation(e.Orientation())
        w = cq.Wire(BRepBuilderAPI_MakeWire(fresh).Wire())
    out = w.offset2D(off, "intersection")
    if len(out) == 1 and out[0].IsClosed():
        return out[0]
    return w.offset2D(off, "arc")[0]


def nest(items, sheet: SheetVal, spacing: float):
    """Shelf packing: [(label, paths, area, bbox)] -> [(label, placed paths)], or the labels that did not fit."""
    from .std_mechanics import MechError

    W, H = sheet.size
    x = y = shelf = spacing
    placed, missing = [], []
    for label, paths, area, (bx, by, bw, bh) in items:
        options = [(bw, bh, False), (bh, bw, True)]
        done = False
        for _attempt in range(2):
            for w, h, rot in options:
                if x + w + spacing <= W + 1e-9 and y + h + spacing <= H + 1e-9:
                    out = []
                    for path in paths:
                        q = []
                        for px, py in path:
                            u, v = px - bx, py - by
                            if rot:
                                u, v = bh - (py - by), px - bx
                            q.append((x + u, y + v))
                        out.append(q)
                    placed.append((label, out, area))
                    x += w + spacing
                    shelf = max(shelf, y + h + spacing)
                    done = True
                    break
            if done:
                break
            x, y = spacing, shelf  # start a new row
        if not done:
            missing.append(label)
    if missing:
        raise MechError("LASER_SHEET_FULL", f"{len(missing)} part(s) do not fit on the {W:g} × {H:g} mm sheet: "
                        f"{', '.join(missing)}", help="use a larger sheet, fewer parts, or a second job")
    return placed


def make_job(parts: list, labels: list, sheet: SheetVal, cutter: CutterVal, spacing: float) -> LaserJobVal:
    from .std_mechanics import MechError

    if sheet.size[0] > cutter.bed[0] + 1e-6 or sheet.size[1] > cutter.bed[1] + 1e-6:
        raise MechError("LASER_SHEET_FULL", f"the {sheet.size[0]:g} × {sheet.size[1]:g} mm sheet is larger than "
                        f"{cutter.name}'s {cutter.bed[0]:g} × {cutter.bed[1]:g} mm bed")
    items = []
    for p, lb in zip(parts, labels):
        paths, area, bbox = outlines(p, sheet.thickness, cutter.kerf, lb)
        items.append((lb, paths, area, bbox))
    items.sort(key=lambda it: -it[3][3])  # tallest first packs shelves better
    placed = nest(items, sheet, spacing)
    used = sum(a for _, _, a in placed)
    cut_len = sum(math.dist(a, b) for _, paths, _ in placed for path in paths for a, b in zip(path, path[1:]))
    report = (f"{len(placed)} part(s) on a {sheet.size[0]:g} × {sheet.size[1]:g} mm {sheet.material} sheet "
              f"({sheet.thickness:g} mm), {used / (sheet.size[0] * sheet.size[1]) * 100:.1f}% used; "
              f"{cut_len / 1000:.3g} m of cut; kerf {cutter.kerf:g} mm compensated; shelf packing, not optimal")
    return LaserJobVal(sheet, cutter, placed, used, report)


def svg(job: LaserJobVal) -> str:
    W, H = job.sheet.size
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:g}mm" height="{H:g}mm" viewBox="0 0 {W:g} {H:g}">',
           f"<!-- Da Ponte laser job: {job.report} -->",
           f'<rect x="0" y="0" width="{W:g}" height="{H:g}" fill="none" stroke="#0000ff" stroke-width="0.1"/>']
    for label, paths, _ in job.placed:
        out.append(f"<g><title>{label}</title>")
        for path in paths:
            d = "M " + " L ".join(f"{x:.4f} {H - y:.4f}" for x, y in path) + " Z"  # SVG y grows downward
            out.append(f'<path d="{d}" fill="none" stroke="#ff0000" stroke-width="0.1"/>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


def dxf(job: LaserJobVal) -> str:
    """Minimal ASCII DXF (R12): one closed POLYLINE per cut path, in millimetres."""
    lines = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for _, paths, _ in job.placed:
        for path in paths:
            lines += ["0", "POLYLINE", "8", "CUT", "66", "1", "70", "1"]
            for x, y in path:
                lines += ["0", "VERTEX", "8", "CUT", "10", f"{x:.4f}", "20", f"{y:.4f}"]
            lines += ["0", "SEQEND"]
    lines += ["0", "ENDSEC", "0", "EOF"]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    return {"cutter": T.OpaqueType("LaserCutter"), "sheet": T.OpaqueType("LaserSheet"),
            "job": T.OpaqueType("LaserJob")}[fn]


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_mechanics import MechError
    from .syntax import ArrayLit, Member, Name

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "cutter":
            bed = tuple(v.n * 1000 for v in a["bed"])
            kerf = a["kerf"].n * 1000
            if min(bed) <= 0 or not 0 <= kerf < 2:
                raise MechError("LASER_SETUP_INVALID", "the bed must be positive and the kerf between 0 and 2 mm")
            return CutterVal(a["name"], bed, kerf)
        if fn == "sheet":
            size = tuple(v.n * 1000 for v in a["size"])
            t = a["thickness"].n * 1000
            if min(size) <= 0 or t <= 0:
                raise MechError("LASER_SETUP_INVALID", "sheet size and thickness must be positive")
            return SheetVal(size, t, a["material"])
        parts_arg = next(x for x in e.args if x.name == "parts" or x.name is None).value
        labels = []
        if isinstance(parts_arg, ArrayLit):
            for k, item in enumerate(parts_arg.items):
                text = item.span.source.text[item.span.start:item.span.end] if isinstance(item, (Name, Member)) else ""
                labels.append(f"{text or 'part'} #{k + 1}")
        else:
            labels = [f"part #{k + 1}" for k in range(len(a["parts"]))]
        spacing = a["spacing"].n * 1000 if "spacing" in a else 3.0
        return make_job(list(a["parts"]), labels, a["sheet"], a["cutter"], spacing)
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
