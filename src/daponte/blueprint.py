"""Blueprints: fully dimensioned engineering drawings of a part (roadmap item 177e), for `drw.blueprint`.

What is on the sheet. Four views of the part in third-angle projection (top above front, right beside it), a full
section A-A through its middle with the cut faces hatched, and an isometric view; overall dimensions; every bore and
boss called out by size (``2× ⌀15 THRU``, ``⌀8 ↧ 12``) on a leader from the view where it is seen as a circle, and
located from the part's edges in that view; wall thicknesses and gaps (fork gaps, cavities) dimensioned across the
section; fillet radii in the notes; a title block. Every dimension and label is placed in a lane outside the view
(or, in the section, across the cut) and checked against everything already on the sheet, so no two collide.

Where the numbers come from. The part's own boundary: each cylindrical face is a bore (facing in) or a boss
(facing out) when it goes all the way round, and a fillet when it does not; torus faces are fillets too. A bore is
THRU when the line along its axis leaves the part at both ends. Views are OpenCascade's hidden-line removal, as in
`std.drawing`; the section is the part cut by the plane through its middle, seen from the front.

A sheet is a list of drawing primitives in sheet millimetres, written as SVG for a page or as PDF pages
(matplotlib) for a drawing set.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

VERSION = 14  # of the drawing engine: part of every blueprint's build key, so a change here redraws them
# a sheet's look: (paper, ink). "blue" is a blueprint's: white lines on Prussian blue
STYLES = {"white": ("#ffffff", "#000000"), "blue": ("#1b4a86", "#f4f8ff")}
STD_SCALES = [(5, 1), (2, 1), (1, 1), (1, 2), (1, 5), (1, 10), (1, 20)]
SHEETS = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0)}
MARGIN = 10.0
LANE = 7.0            # distance between dimension lanes, mm on paper
FIRST_LANE = 8.0      # from the view's outline to its first lane
TEXT = 3.5            # the font size (em), mm: capitals about 2.5 mm high, the drawing-standard least
CALLOUT_ROW = 5.0     # mm between the stacked lines of a hole callout
CHAR = 0.62           # average character width / height for the sheet font

# view: (direction toward the viewer, the view's right); its up is direction x right
VIEWS = {
    "front": ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    "top": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    "right": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    "iso": ((1 / math.sqrt(3), -1 / math.sqrt(3), 1 / math.sqrt(3)), (1 / math.sqrt(2), 1 / math.sqrt(2), 0.0)),
}


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def to_view(view: str, p) -> tuple:
    """A model point (mm) in a view's own 2D coordinates (right, up), as the hidden-line removal gives them."""
    d, x = VIEWS[view]
    return _dot(p, x), _dot(p, _cross(d, x))


def fmt(v: float) -> str:
    """A size as a drawing gives it: to 0.01 mm, no trailing zeros."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ---------------------------------------------------------------- what the part is made of


@dataclass
class Round:
    """A bore or boss: a cylinder all the way round. axis is a unit vector, at a point on the axis; lo..hi the
    axial extent from that point."""
    kind: str  # "bore" or "boss"
    d: float
    axis: tuple
    at: tuple
    lo: float
    hi: float
    thru: bool = False
    count: int = 1
    copies: list = field(default_factory=list)  # the axis points of identical rounds, this one first
    circle: tuple | None = None  # (centre, diameter) when the copies are spaced equally round a circle
    cbore: tuple | None = None  # (diameter, depth) of a counterbore at one end of a bore
    csink: tuple | None = None  # (diameter at the face, included angle in degrees) of a countersink
    head: float = 0.0  # how deep the counterbore or countersink goes: a blind hole's depth is read from the face
    head_end: int = 0  # which end of the bore the head is at: +1 at hi, -1 at lo

    @property
    def span(self) -> tuple:
        """The whole hole's extent along its axis, its counterbore or countersink included."""
        return (self.lo - (self.head if self.head_end < 0 else 0.0), self.hi + (self.head if self.head_end > 0 else 0.0))
    thread: tuple | None = None  # a tapped hole's (name, pitch, major diameter, thread depth or None), from its feature

    @property
    def depth(self) -> float:
        return self.hi - self.lo

    def label(self) -> str:
        """The callout on one line, as the table lists it."""
        return ", ".join(self.lines()).replace(", EQ SP", " EQ SP")

    def lines(self) -> list:
        """The callout stacked as a hole callout is on a drawing: the hole, then its head, then where the copies
        are."""
        n = f"{self.count}× " if self.count > 1 else ""
        if self.kind == "boss":
            return [f"{n}⌀{fmt(self.d)}"]  # an outside diameter: a plain size
        out = []
        if self.thread:
            name, pitch, _, tdepth = self.thread
            t = f"{n}{name.split('x')[0]}×{fmt(pitch)} "
            out = [t + "THRU"] if self.thru else [t + f"↧ {fmt(tdepth)}", f"⌀{fmt(self.d)} ↧ {fmt(self.depth + self.head)}"]
        else:
            out = [f"{n}⌀{fmt(self.d)} " + ("THRU" if self.thru else f"↧ {fmt(self.depth + self.head)}")]
        if self.cbore:
            out.append(f"C'BORE ⌀{fmt(self.cbore[0])} ↧ {fmt(self.cbore[1])}")
        elif self.csink:
            out.append(f"CSK ⌀{fmt(self.csink[0])} × {fmt(self.csink[1])}°")
        if self.circle:
            out.append(f"EQ SP ON ⌀{fmt(self.circle[1])} BC")
        return out


def _seg_dist(seg, p) -> float:
    """The distance from a point to a segment (x1, y1, x2, y2)."""
    x1, y1, x2, y2 = seg
    dx, dy = x2 - x1, y2 - y1
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - x1) * dx + (p[1] - y1) * dy) / L))
    return math.hypot(p[0] - (x1 + t * dx), p[1] - (y1 + t * dy))


def _crosses(a, b) -> bool:
    """Whether two segments cross (touching at an end does not count)."""
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    p1, p2, p3, p4 = a[:2], a[2:], b[:2], b[2:]
    d1, d2, d3, d4 = side(p3, p4, p1), side(p3, p4, p2), side(p1, p2, p3), side(p1, p2, p4)
    return d1 * d2 < -1e-9 and d3 * d4 < -1e-9


def _key_axis(d):
    """The axis direction with its sign fixed, so a bore met from either end is one bore."""
    for c in d:
        if abs(c) > 1e-6:
            return tuple(-x for x in d) if c < 0 else tuple(d)
    return tuple(d)


def _sub(a, b):
    return tuple(a[i] - b[i] for i in range(3))


class _Probe:
    """Questions asked of one solid many times: is a point inside it, and where does a line meet its faces. The
    classifier and the intersector are each built once (building them is most of the cost on a heavy part)."""

    def __init__(self, solid):
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

        self.classifier = BRepClass3d_SolidClassifier(solid.wrapped)
        self.lines = IntCurvesFace_ShapeIntersector()
        self.lines.Load(solid.wrapped, 1e-6)

    def inside(self, p, tol: float = 1e-6) -> bool:
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_IN

        self.classifier.Perform(gp_Pnt(*p), tol)
        return self.classifier.State() == TopAbs_IN

    def crossings(self, p, d, length: float) -> list:
        """How far along the line from p in direction d (a unit vector) it meets a face, up to `length`, sorted."""
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt

        self.lines.Perform(gp_Lin(gp_Pnt(*p), gp_Dir(*d)), 0.0, length)
        return sorted(self.lines.WParameter(i) for i in range(1, self.lines.NbPnt() + 1))


def _clear_beyond(solid, rd, end: float, way: int, probe: "_Probe | None" = None) -> bool:
    """Whether the line along a bore's axis, from its end outward (`way` -1 or +1), stays out of the part all the way
    past the part's far side: no material just beyond the end, nor further along (a cross hole it breaks into).

    The line is sampled every `step`, as a bore's callout has always been decided; but only where it can be inside:
    between the first and last place it meets a face. A line that meets no face again (a through hole's) is tried
    at a few points only, as a guard on the intersection."""
    probe = probe or _Probe(solid)
    bb = solid.BoundingBox()
    reach = math.sqrt(bb.xlen ** 2 + bb.ylen ** 2 + bb.zlen ** 2) + 1.0
    step = max(0.2, min(0.5, rd.d / 4))
    # the axis and four lines just inside the wall: a cavity that a smaller hole leads out of is not through
    u, w = _perp(rd.axis)
    r = 0.9 * rd.d / 2
    offsets = [(0.0, 0.0)] + [(r * math.cos(a), r * math.sin(a)) for a in (0, math.pi / 2, math.pi, 1.5 * math.pi)]
    count = int((reach - 0.5) / step) + 1  # samples at 0.5, 0.5 + step, ... up to reach
    d = tuple(way * c for c in rd.axis)
    for ou, ow in offsets:
        def at(v):
            return [rd.at[i] + (end + way * v) * rd.axis[i] + ou * u[i] + ow * w[i] for i in range(3)]

        hits = probe.crossings(at(0.5), d, reach)
        if hits:
            first = max(0, int((hits[0] - step) / step))
            last = min(count - 1, int((hits[-1] + step) / step) + 1)
            ks = [0, *range(first, last + 1)]
        else:
            ks = range(0, count, max(1, count // 12))
        if any(probe.inside(at(0.5 + k * step)) for k in ks):
            return False
    return True


def _perp(axis):
    """Two unit vectors square to an axis and to each other."""
    t = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = _cross(axis, t)
    n = math.sqrt(_dot(u, u))
    u = tuple(x / n for x in u)
    return u, _cross(axis, u)


def analyse(shape) -> dict:
    """{"rounds": [Round], "fillets": {radius: faces}} of a solid (a CadQuery Workplane or Shape)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Torus

    solid = shape.val() if hasattr(shape, "val") else shape
    asked = _Probe(solid)
    groups: dict = {}
    fillets: dict = {}
    cones: list = []
    for f in solid.Faces():
        a = BRepAdaptor_Surface(f.wrapped)
        t = a.GetType()
        if t == GeomAbs_Cone:
            cones.append(_cone(f, a))
            continue
        if t == GeomAbs_Torus:
            r = round(a.Torus().MinorRadius(), 3)
            fillets[r] = fillets.get(r, 0) + 1
            continue
        if t != GeomAbs_Cylinder:
            continue
        cyl = a.Cylinder()
        ax = cyl.Axis()
        d = (ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z())
        o = (ax.Location().X(), ax.Location().Y(), ax.Location().Z())
        umin, umax, vmin, vmax = BRepTools.UVBounds_s(f.wrapped)
        r = cyl.Radius()
        # a bore has no material just inside its surface (toward the axis), a boss does: asked of the solid, since
        # a face's orientation flag is not reliable after booleans and revolves
        um, vm = (umin + umax) / 2, (vmin + vmax) / 2
        pt = a.Value(um, vm)
        p = (pt.X(), pt.Y(), pt.Z())
        foot0 = [o[i] + _dot(_sub(p, o), d) * d[i] for i in range(3)]
        to_axis = _sub(tuple(foot0), p)
        n = math.sqrt(_dot(to_axis, to_axis)) or 1.0
        probe = [p[i] + to_axis[i] / n * min(0.05, r / 4) for i in range(3)]
        inward = not asked.inside(probe, 1e-7)
        kd = _key_axis(d)
        if kd != d:  # the same line, measured the other way
            vmin, vmax = -vmax, -vmin
        # the point on the axis nearest the origin, so both halves of a split bore share a key
        s = _dot(o, kd)
        foot = tuple(o[i] - s * kd[i] for i in range(3))
        vmin, vmax = vmin + s, vmax + s
        key = (round(r, 3), inward, tuple(round(c, 4) for c in kd), tuple(round(c, 2) for c in foot))
        g = groups.setdefault(key, {"span": 0.0, "lo": vmin, "hi": vmax, "axis": kd, "at": foot, "r": r,
                                    "inward": inward})
        g["span"] += umax - umin
        g["lo"], g["hi"] = min(g["lo"], vmin), max(g["hi"], vmax)
    rounds = []
    for g in groups.values():
        if g["span"] < 2 * math.pi * 0.98:  # part of a circle: a rounded edge
            r = round(g["r"], 3)
            fillets[r] = fillets.get(r, 0) + 1
            continue
        rd = Round("bore" if g["inward"] else "boss", 2 * g["r"], g["axis"], g["at"], g["lo"], g["hi"])
        if rd.kind == "bore":
            # THRU: the line along the axis leaves the part at both ends and never comes back into it. A bore that
            # breaks into another hole (a tendon channel ending in a knot hole) meets material again beyond it, so it
            # is called out by its own depth.
            rd.thru = all(_clear_beyond(solid, rd, end, way, asked) for end, way in ((rd.lo, -1), (rd.hi, 1)))
        rounds.append(rd)
    rounds = _heads(rounds, cones)
    # identical rounds (size, direction, depth, kind) are one callout with a count
    merged: list = []
    for rd in sorted(rounds, key=lambda r: (r.kind, -r.d, r.axis, r.at)):
        for m in merged:
            if (m.kind, round(m.d, 3), m.axis, round(m.depth, 2), m.thru, m.cbore, m.csink) == \
                    (rd.kind, round(rd.d, 3), rd.axis, round(rd.depth, 2), rd.thru, rd.cbore, rd.csink):
                m.count += 1
                m.copies.append(rd.at)
                break
        else:
            rd.copies = [rd.at]
            merged.append(rd)
    for rd in merged:  # a bolt circle: three or more copies, equally far from their centre and equally spaced
        if rd.count >= 3:
            c = tuple(sum(p[i] for p in rd.copies) / rd.count for i in range(3))
            rs = [math.dist(p, c) for p in rd.copies]
            if max(rs) - min(rs) < 0.01 and min(rs) > 0.01:
                angles = sorted(math.atan2(_dot(_sub(p, c), _perp(rd.axis)[1]), _dot(_sub(p, c), _perp(rd.axis)[0]))
                                for p in rd.copies)
                steps = [(angles[(i + 1) % rd.count] - angles[i]) % (2 * math.pi) for i in range(rd.count)]
                if max(steps) - min(steps) < 1e-3:
                    rd.circle = (c, 2 * rs[0])
    return {"rounds": merged, "fillets": dict(sorted(fillets.items()))}


def threads(rounds: list, features: dict) -> None:
    """Mark the bores that are tapped holes: the thread is not in the geometry (a part is modelled at its tap drill)
    but on the feature that cut it, found by its drill's axis and size. A callout covers every copy, so it is
    threaded only when each copy is the same thread."""
    tapped = []
    for f in features.values():
        if getattr(f, "thread", None) and f.tool is not None:
            c = f.tool.BoundingBox().center
            tapped.append(((c.x, c.y, c.z), f.thread))
    if not tapped:
        return

    def on_axis(c, p, axis):  # the drill's centre lies on the bore's axis
        w = _sub(c, p)
        along = _dot(w, axis)
        return math.sqrt(max(0.0, _dot(w, w) - along * along)) < 0.01

    for rd in rounds:
        if rd.kind != "bore":
            continue
        found = []
        for p in rd.copies:
            hit = [t for c, t in tapped if on_axis(c, p, rd.axis)]
            found.append(hit[0] if hit else None)
        if found and all(t is not None and t == found[0] for t in found):
            rd.thread = found[0]


def _cone(f, a) -> dict:
    """A conical face's axis (sign fixed), its foot nearest the origin, its widest diameter and included angle, and
    its axial extent from the foot."""
    from OCP.BRepTools import BRepTools

    c = a.Cone()
    ax = c.Axis()
    d = (ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z())
    kd = _key_axis(d)
    umin, umax, vmin, vmax = BRepTools.UVBounds_s(f.wrapped)
    pts = [a.Value((umin + umax) / 2, v) for v in (vmin, vmax)]
    o = (ax.Location().X(), ax.Location().Y(), ax.Location().Z())
    s = _dot(o, kd)
    foot = tuple(o[i] - s * kd[i] for i in range(3))
    along = [_dot((p.X(), p.Y(), p.Z()), kd) for p in pts]
    radii = [math.dist((p.X(), p.Y(), p.Z()), tuple(foot[i] + t * kd[i] for i in range(3))) for p, t in zip(pts, along)]
    return {"axis": kd, "foot": foot, "lo": min(along), "hi": max(along), "d": 2 * max(radii),
            "small": 2 * min(radii), "angle": math.degrees(2 * c.SemiAngle()), "span": umax - umin}


def _coaxial(axis, foot, rd) -> bool:
    return (all(abs(a - b) < 1e-4 for a, b in zip(axis, rd.axis))
            and all(abs(a - b) < 0.01 for a, b in zip(foot, rd.at)))


def _heads(rounds: list, cones: list) -> list:
    """A bore's counterbore (a wider, shallower coaxial bore meeting it at one end) and countersink (a cone widening
    from its diameter at one end) go into its own callout: one hole, called out once."""
    bores = [r for r in rounds if r.kind == "bore"]
    gone = set()
    for rd in sorted(bores, key=lambda r: r.d):
        if id(rd) in gone:
            continue
        for big in bores:
            # a counterbore takes a screw's head or a bearing: at most 3 times the hole (a cap screw's is 1.8 to 1.9
            # times, a bearing seat's up to 2.8); a wider cavity meeting a hole is a cavity of its own
            if (big is rd or id(big) in gone or big.d <= rd.d + 1e-6 or big.d > 3 * rd.d
                    or not _coaxial(big.axis, big.at, rd)):
                continue
            if abs(big.lo - rd.hi) < 0.01 or abs(big.hi - rd.lo) < 0.01:
                rd.cbore = (big.d, big.depth)
                rd.head = big.depth
                rd.head_end = 1 if abs(big.lo - rd.hi) < 0.01 else -1
                gone.add(id(big))
                break
        else:
            for c in cones:
                if c["span"] < 2 * math.pi * 0.98 or not _coaxial(c["axis"], c["foot"], rd):
                    continue
                if abs(c["small"] - rd.d) < 0.01 and (abs(c["lo"] - rd.hi) < 0.01 or abs(c["hi"] - rd.lo) < 0.01):
                    rd.csink = (c["d"], round(c["angle"], 1))
                    rd.head = c["hi"] - c["lo"]
                    rd.head_end = 1 if abs(c["lo"] - rd.hi) < 0.01 else -1
                    break
    return [r for r in rounds if id(r) not in gone]


# ---------------------------------------------------------------- views and the section


def project(solid, view: str):
    """(visible, hidden) polylines in mm in the view's own 2D coordinates: the exact algorithm, run in a worker
    process so that a shape it loops on cannot hang the build (`hlr_worker`); a view it does not finish in time is
    drawn by the polygonal algorithm instead. DAPONTE_HLR_INLINE=1 runs the exact one in this process."""
    import os

    if os.environ.get("DAPONTE_HLR_INLINE"):
        return project_exact(solid, view)
    from . import hlr_worker

    got = hlr_worker.project(solid, view)
    return got if got is not None else project_poly(solid, view)


def _projector(view: str):
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    d, x = VIEWS[view]
    return HLRAlgo_Projector(gp_Ax2(gp_Pnt(), gp_Dir(*d), gp_Dir(*x)))


def _pt_key(p) -> tuple:
    return (round(p[0] * 1e6), round(p[1] * 1e6))


def canonical(polys: list) -> list:
    """A view's lines in an order that does not depend on how the part's faces and edges happen to be ordered or
    turned (the same part built two ways gives the same drawing): each line runs the way whose points, rounded to
    1e-6 mm, come first, and the lines are sorted by their first, last and middle points, then their lengths."""
    out = []
    for pl in polys:
        k = [_pt_key(p) for p in pl]
        out.append(pl[::-1] if k[::-1] < k else pl)
    return sorted(out, key=lambda pl: (_pt_key(pl[0]), _pt_key(pl[-1]), _pt_key(pl[len(pl) // 2]), len(pl)))


def _polylines(compounds) -> list:
    from OCP.BRepLib import BRepLib
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    import cadquery as cq

    polys = []
    for comp in compounds:
        if comp.IsNull():
            continue
        BRepLib.BuildCurves3d_s(comp, 1e-6)
        for e in cq.Shape(comp).Edges():
            c = e._geomAdaptor()
            pts = GCPnts_QuasiUniformDeflection(c, 0.01, c.FirstParameter(), c.LastParameter())
            if pts.IsDone() and pts.NbPoints() >= 2:
                polys.append([(pts.Value(i + 1).X(), pts.Value(i + 1).Y()) for i in range(pts.NbPoints())])
    return canonical(polys)


def project_exact(solid, view: str):
    """Exact hidden-line removal (HLRBRep_Algo): the cleanest lines, but it can loop forever on a few shapes."""
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape

    hlr = HLRBRep_Algo()
    hlr.Add(solid.wrapped)
    hlr.Projector(_projector(view))
    hlr.Update()
    hlr.Hide()
    out = HLRBRep_HLRToShape(hlr)
    vis = _polylines([out.VCompound(), out.Rg1LineVCompound(), out.OutLineVCompound()])
    hid = [] if view == "iso" else _polylines([out.HCompound(), out.OutLineHCompound()])
    return vis, hid


def project_poly(solid, view: str):
    """Hidden-line removal on a mesh fine enough (0.01 mm) to draw from (HLRBRep_PolyAlgo): always finishes."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape

    shape = solid.copy()
    BRepMesh_IncrementalMesh(shape.wrapped, 0.01, False, 0.1, True)
    algo = HLRBRep_PolyAlgo()
    algo.Load(shape.wrapped)
    algo.Projector(_projector(view))
    algo.Update()
    out = HLRBRep_PolyHLRToShape()
    out.Update(algo)
    vis = _polylines([out.VCompound(), out.Rg1LineVCompound(), out.OutLineVCompound()])
    hid = [] if view == "iso" else _polylines([out.HCompound(), out.OutLineHCompound()])
    return vis, hid


def _wire_points(wire, tol: float = 0.01) -> list:
    """A closed wire as one ring of points, in order, each curve within `tol` mm of its chords."""
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopAbs import TopAbs_REVERSED

    ring = []
    ex = BRepTools_WireExplorer(wire)
    while ex.More():
        e = ex.Current()
        c = BRepAdaptor_Curve(e)
        pts = GCPnts_QuasiUniformDeflection(c, tol, c.FirstParameter(), c.LastParameter())
        seg = [pts.Value(i + 1) for i in range(pts.NbPoints())] if pts.IsDone() else []
        seg = [(p.X(), p.Y(), p.Z()) for p in seg]
        if e.Orientation() == TopAbs_REVERSED:
            seg.reverse()
        ring += seg[:-1] if seg else []
        ex.Next()
    return ring


SLOW_VIEW_S = 3.0  # a view slower than this: the drawing's other views are worth a worker process each


def project_all(jobs: list) -> list:
    """Several views, [(solid, view)] -> [(visible, hidden)]: the exact algorithm in a worker process, and the
    polygonal one for any view the exact one fails or does not finish in time. The first view is drawn alone; if it
    was quick the rest follow it in the same worker (an ordinary part: no more memory than one worker), and if it
    was slow the rest are drawn side by side, each in a worker of its own, closed again afterwards (a heavy part:
    the drawing takes about as long as its slowest view). DAPONTE_HLR_INLINE=1 runs the exact one here, in turn."""
    import os
    import time

    if os.environ.get("DAPONTE_HLR_INLINE"):
        return [project_exact(solid, view) for solid, view in jobs]
    from . import hlr_worker

    if not jobs:
        return []
    start = time.time()
    got = [hlr_worker.project(*jobs[0])]
    if time.time() - start < SLOW_VIEW_S or len(jobs) < 3:
        got += [hlr_worker.project(solid, view) for solid, view in jobs[1:]]
    else:
        got += hlr_worker.project_many(jobs[1:])
    return [g if g is not None else project_poly(solid, view) for g, (solid, view) in zip(got, jobs)]


def section_cut(solid, at_y: float, tol: float = 0.01):
    """The part cut at y = at_y: the half behind the cut, and the cut faces as rings of (x, z) points seen from the
    front (outer and inner rings alike: they are filled even-odd), each curve within `tol` mm of its chords."""
    import cadquery as cq

    bb = solid.BoundingBox()
    big = max(bb.xlen, bb.ylen, bb.zlen) * 4 + 10
    front_half = cq.Solid.makeBox(big, at_y - (bb.ymin - big), big,
                                  cq.Vector(bb.center.x - big / 2, bb.ymin - big, bb.center.z - big / 2))
    kept = solid.cut(front_half)
    rings = []
    for f in kept.Faces():
        n = f.normalAt()
        c = f.Center()
        if abs(c.y - at_y) < 1e-4 and abs(abs(n.y) - 1) < 1e-6:
            for w in [f.outerWire()] + f.innerWires():
                ring = _wire_points(w.wrapped, tol)
                if len(ring) >= 3:
                    rings.append([to_view("front", p) for p in ring])
    return kept, canonical_rings(rings)


def canonical_rings(rings: list) -> list:
    """The cut faces' rings in an order that does not depend on how the faces' wires happen to run: each from its
    least point (rounded to 1e-6 mm), the way whose second point is the lesser, sorted by their first two points and
    their lengths (as `canonical` orders a view's lines)."""
    out = []
    for ring in rings:
        k = [_pt_key(p) for p in ring]
        i = k.index(min(k))
        r = ring[i:] + ring[:i]
        if _pt_key(r[-1]) < _pt_key(r[1]):
            r = [r[0]] + r[1:][::-1]
        out.append(r)
    return sorted(out, key=lambda r: (_pt_key(r[0]), _pt_key(r[1]), len(r)))


def section(solid, at_y: float):
    """The part cut at y = at_y, seen from the front: (visible, hidden) of the half behind the cut, and the cut
    faces as rings of (x, z) points (outer and inner rings alike: they are filled even-odd)."""
    kept, rings = section_cut(solid, at_y)
    vis, hid = project(kept, "front")
    return vis, hid, rings


def _thread_lines(rounds: list, blocks: dict, at_y: float) -> None:
    """A tapped hole's thread drawn as ISO 6410 draws it from the side: thin lines at its major diameter as deep as
    the thread goes, solid in the section where the cut runs through its axis, dashed where the hole is hidden."""
    for rd in rounds:
        if not rd.thread or any(abs(c) > 1e-6 for c in rd.axis[:2]):
            continue
        major, tdepth = rd.thread[2], rd.thread[3]
        z1 = rd.at[2] + rd.hi
        z0 = rd.at[2] + (rd.lo if rd.thru or tdepth is None else rd.hi - tdepth)
        for p in rd.copies:
            for side in (-1, 1):
                for view, k in (("front", 0), ("right", 1)):
                    off = [0.0, 0.0]
                    off[k] = side * major / 2
                    ends = [to_view(view, (p[0] + off[0], p[1] + off[1], z)) for z in (z0, z1)]
                    blocks[view].thin.append((ends, "1.2,0.8"))
                if abs(p[1] - at_y) < 1e-3:
                    ends = [to_view("front", (p[0] + side * major / 2, p[1], z)) for z in (z0, z1)]
                    blocks["section"].thin.append((ends, None))


CHAIN = "3,0.8,0.6,0.8"  # a centre line's long dash, gap, dot, gap (mm on the sheet)


def _centre_lines(rounds: list, blocks: dict, at_y: float) -> None:
    """Every bore seen from its side gets a centre line along its axis, 2 mm past each end as drafting does: in the
    section where the cut runs through its axis, and in the front and right views where its outline stands clear of
    every other hole's (hidden holes that overlap there would only add lines no one could tell apart)."""
    bores = [rd for rd in rounds if rd.kind == "bore"]

    def strips(view):
        """(rd, copy, k, across lo, across hi, across) of each bore lying in the view's plane: k 0 for a bore running
        up the view (across is its right coordinate), 1 for one running across it (across is its up coordinate)."""
        out = []
        right = VIEWS[view][1]
        for rd in bores:
            along = abs(_dot(rd.axis, right))
            if abs(along - 1) < 1e-6:
                k = 1
            elif along < 1e-6 and not _seen_as_circle(view, rd.axis):
                k = 0
            else:
                continue  # seen end on, or oblique
            w = max(rd.d, (rd.cbore or rd.csink or (rd.d,))[0]) / 2
            for p in rd.copies:
                c = to_view(view, p)[k]
                out.append((rd, p, k, c - w, c + w, c))
        return out

    for view in ("front", "right"):
        s = strips(view)
        for rd, p, k, a, b, c in s:
            if any(ok == k and a < ob - 0.5 and oa + 0.5 < b and abs(oc - c) > 1e-3 for _, _, ok, oa, ob, oc in s):
                continue
            lo, hi = rd.span
            ends = [tuple(p[i] + t * rd.axis[i] for i in range(3)) for t in (lo - 2, hi + 2)]
            blocks[view].thin.append(([to_view(view, e) for e in ends], CHAIN))
    for rd in bores:
        for p in rd.copies:
            lo, hi = rd.span
            ends = [tuple(p[i] + t * rd.axis[i] for i in range(3)) for t in (lo - 2, hi + 2)]
            if abs(rd.axis[1]) < 1e-6 and abs(p[1] - at_y) < 1e-3:
                blocks["section"].thin.append(([to_view("front", e) for e in ends], CHAIN))


def material_runs(rings: list, x: float) -> list:
    """Where a vertical line at x is inside the cut faces: [(z0, z1)] from the bottom up (even-odd)."""
    zs = []
    for ring in rings:
        n = len(ring)
        for i in range(n):
            (x1, z1), (x2, z2) = ring[i], ring[(i + 1) % n]
            if (x1 <= x < x2) or (x2 <= x < x1):
                zs.append(z1 + (x - x1) * (z2 - z1) / (x2 - x1))
    zs.sort()
    return [(zs[i], zs[i + 1]) for i in range(0, len(zs) - 1, 2) if zs[i + 1] - zs[i] > 1e-6]


def stations(rings: list, xmin: float, xmax: float, most: int = 3, spacing: float = 0.0) -> list:
    """Up to `most` places along the section to dimension across: [(x, runs)], where the thinnest wall, the
    narrowest gap (a fork's) and the widest gap (a cavity's) are; each must show walls with a gap between."""
    cands = []
    n = 48
    for k in range(1, n):
        x = xmin + (xmax - xmin) * k / n
        runs = material_runs(rings, x)
        if len(runs) < 2:  # a solid bar here: the overall size says it already
            continue
        walls = [b - a for a, b in runs]
        gaps = [runs[i + 1][0] - runs[i][1] for i in range(len(runs) - 1)]
        cands.append((x, runs, min(walls), min(gaps), max(gaps)))
    if not cands:
        return []
    picks = [min(cands, key=lambda c: c[2]), min(cands, key=lambda c: c[3]), max(cands, key=lambda c: c[4])]
    chosen: list = []
    gap = max((xmax - xmin) / 10, spacing)

    def sig(c):
        return tuple(round(b - a, 1) for a, b in c[1]) + (round(c[3], 1), round(c[4], 1))

    for c in picks + cands:
        if all(abs(c[0] - o[0]) > gap and sig(c) != sig(o) for o in chosen):
            chosen.append(c)
        if len(chosen) == most:
            break
    return sorted((c[0], c[1]) for c in chosen)


# ---------------------------------------------------------------- the sheet


def _dxf_words(s: str) -> str:
    return s.replace("⌀", "%%c").replace("±", "%%p").replace("°", "%%d")


def write_dxf_sheets(path, pages: list, names: list, geometry: list | None = None) -> None:
    """Several sheets as one DXF, each a paper-space layout its own size and name (a CAD program's sheets), model
    space left empty: what SolidWorks imports as one drawing of several sheets. `geometry` scales each sheet's
    lines (not its texts), for an importer that scales the one and not the other (see `Sheet.dxf_into`)."""
    import ezdxf

    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    for k, (page, name) in enumerate(zip(pages, names)):
        lay = doc.layouts.new(name)
        lay.page_setup(size=(page.W, page.H), margins=(0, 0, 0, 0), units="mm")
        page.dxf_into(lay, geometry[k] if geometry else 1.0)
    doc.layouts.delete("Layout1")  # ezdxf's empty default
    doc.saveas(str(path))


def sheet_names(names: list) -> list:
    """Names a CAD program takes for sheets (no characters DXF forbids in a layout name), each different."""
    import re

    out = []
    for n in names:
        base = re.sub(r'[<>/\\":;?*|=`,]', "_", n).strip() or "Sheet"
        k, name = 2, base
        while name.lower() in {o.lower() for o in out}:
            name, k = f"{base} ({k})", k + 1
        out.append(name)
    return out


class Sheet:
    """Drawing primitives in sheet mm (y down), and the rectangles already taken by text and dimensions."""

    def __init__(self, W: float, H: float):
        self.W, self.H = W, H
        self.scale = (1, 1)  # the views' scale (a, c) for a:c, as in the title block
        self.items: list = []
        self.taken: list = []

    def line(self, x1, y1, x2, y2, w=0.25, dash=None):
        self.items.append(("line", (x1, y1, x2, y2), w, dash))

    def poly(self, pts, w=0.35, dash=None, closed=False):
        self.items.append(("poly", list(pts), w, dash, closed))

    def hatch(self, rings):
        self.items.append(("hatch", rings))

    def stroke(self, pts, w, colour):
        """A polyline in a colour of its own (a wire on a wiring map), round-capped and round-joined."""
        self.items.append(("stroke", list(pts), w, colour))

    def arrow(self, x, y, ux, uy, size=2.2):
        """A filled arrowhead with its tip at (x, y), pointing along (ux, uy)."""
        n = math.hypot(ux, uy) or 1
        ux, uy = ux / n, uy / n
        bx, by = x - ux * size, y - uy * size
        self.items.append(("fill", [(x, y), (bx - uy * size * 0.3, by + ux * size * 0.3),
                                    (bx + uy * size * 0.3, by - ux * size * 0.3)]))

    def text_box(self, x, y, s, size=TEXT, anchor="start", rot=0):
        w, h = len(s) * size * CHAR, size
        if rot:
            # vertical text, reading upward: its box is turned
            if anchor == "middle":
                return (x - h, y - w / 2, x + 0.4, y + w / 2)
            return (x - h, y - w, x + 0.4, y)
        x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
        return (x0, y - h, x0 + w, y + 0.6)

    def free(self, box, pad=0.6, inside_views=False) -> bool:
        """Whether a box is on the sheet and clear of everything taken; inside_views lets it lie over a view's
        geometry (a masked label across a section) while still clear of every other label and dimension."""
        x0, y0, x1, y1 = box
        if x0 < MARGIN + 1 or y0 < MARGIN + 1 or x1 > self.W - MARGIN - 1 or y1 > self.H - MARGIN - 1:
            return False
        return all(x1 + pad <= a or b <= x0 - pad or y1 + pad <= c or d <= y0 - pad
                   for (a, c, b, d), view in self.taken if not (inside_views and view))

    def take(self, box, view=False):
        self.taken.append((box, view))

    def text(self, x, y, s, size=TEXT, anchor="start", rot=0, bold=False, mask=False, take=True):
        if take:
            self.take(self.text_box(x, y, s, size, anchor, rot))
        self.items.append(("text", x, y, s, size, anchor, rot, bold, mask))

    # ---------------------------------------------------------------- output

    def svg(self, style: str = "white") -> str:
        from xml.sax.saxutils import escape

        paper, ink = STYLES[style]

        o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.W:g}mm" height="{self.H:g}mm" '
             f'viewBox="0 0 {self.W:g} {self.H:g}" font-family="DejaVu Sans, Arial, sans-serif" fill="{ink}">',
             '  <defs><pattern id="hatch" patternUnits="userSpaceOnUse" width="2.2" height="2.2" '
             'patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="2.2" stroke="{ink}" '
             'stroke-width="0.18"/></pattern></defs>'.replace("{ink}", ink),
             f'  <rect width="{self.W:g}" height="{self.H:g}" fill="{paper}"/>']
        for it in self.items:
            k = it[0]
            if k == "line":
                (x1, y1, x2, y2), w, dash = it[1], it[2], it[3]
                da = f' stroke-dasharray="{dash}"' if dash else ""
                o.append(f'  <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{ink}" '
                         f'stroke-width="{w}"{da}/>')
            elif k == "poly":
                pts, w, dash, closed = it[1], it[2], it[3], it[4]
                da = f' stroke-dasharray="{dash}"' if dash else ""
                tag = "polygon" if closed else "polyline"
                o.append(f'  <{tag} points="' + " ".join(f"{x:.2f},{y:.2f}" for x, y in pts) +
                         f'" fill="none" stroke="{ink}" stroke-width="{w}" stroke-linejoin="round"{da}/>')
            elif k == "fill":
                o.append('  <polygon points="' + " ".join(f"{x:.2f},{y:.2f}" for x, y in it[1]) +
                         f'" fill="{ink}"/>')
            elif k == "stroke":
                pts, w, colour = it[1], it[2], it[3]
                o.append('  <polyline points="' + " ".join(f"{x:.2f},{y:.2f}" for x, y in pts) +
                         f'" fill="none" stroke="{colour}" stroke-width="{w:.3f}" stroke-linecap="round" '
                         'stroke-linejoin="round"/>')
            elif k == "hatch":
                d = " ".join("M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in ring) + " Z" for ring in it[1])
                o.append(f'  <path class="section" d="{d}" fill="url(#hatch)" fill-rule="evenodd" '
                         f'stroke="{ink}" stroke-width="0.35"/>')
            elif k == "text":
                _, x, y, s, size, anchor, rot, bold, mask = it
                tr = f' transform="rotate(-90 {x:.2f} {y:.2f})"' if rot else ""
                if mask:
                    bx = self.text_box(x, y, s, size, anchor, rot)
                    o.append(f'  <rect x="{bx[0]:.2f}" y="{bx[1]:.2f}" width="{bx[2] - bx[0]:.2f}" '
                             f'height="{bx[3] - bx[1]:.2f}" fill="{paper}"/>')
                fw = ' font-weight="bold"' if bold else ""
                o.append(f'  <text x="{x:.2f}" y="{y:.2f}" font-size="{size}" text-anchor="{anchor}"{fw}{tr}>'
                         f"{escape(s)}</text>")
        o.append("</svg>")
        return "\n".join(o) + "\n"

    def dxf(self, path) -> None:
        """The sheet as a DXF drawing in mm (R12), for any CAD program: see sheet_out.dxf."""
        from . import sheet_out

        Path(path).write_text(sheet_out.dxf(self), encoding="ascii", newline="\n")

    def dxf_texts(self) -> list:
        """(text, x, y) of every text as the DXF places it: mm from the sheet's lower left, ⌀ ± ° in DXF's codes."""
        return [(_dxf_words(it[3]), it[1], self.H - it[2]) for it in self.items if it[0] == "text"]

    def dxf_extent(self) -> tuple:
        """(xmin, ymin, xmax, ymax) of the sheet's lines and outlines as the DXF places them (y up)."""
        xs, ys = [], []
        for it in self.items:
            if it[0] == "line":
                x1, y1, x2, y2 = it[1]
                xs += [x1, x2]
                ys += [self.H - y1, self.H - y2]
            elif it[0] in ("poly", "fill", "hatch"):
                for ring in (it[1] if it[0] == "hatch" else [it[1]]):
                    xs += [p[0] for p in ring]
                    ys += [self.H - p[1] for p in ring]
        return (min(xs), min(ys), max(xs), max(ys)) if xs else (0.0, 0.0, 0.0, 0.0)

    def dxf_into(self, msp, geometry: float = 1.0) -> None:
        """Draw the sheet into a DXF layout (model space, or a paper-space layout the sheet's size). `geometry`
        scales the lines, outlines and hatching (their dashes and hatch spacing with them) but not the texts:
        SolidWorks' import scales the sheet's sketch and not its notes, so a sheet bound for it is written with
        its lines pre-scaled and comes in with both where they belong."""
        import ezdxf

        g = geometry

        def at(x, y):
            return (x, self.H - y)  # the sheet's y runs down, DXF's up

        def gat(x, y):
            return (x * g, (self.H - y) * g)

        def linetype(dash):
            if not dash:
                return "Continuous"
            return "CENTER" if dash.count(",") >= 3 else "DASHED"

        def attribs(w, dash):
            out = {"lineweight": int(round(w * 100)), "linetype": linetype(dash)}
            if dash and g != 1.0:
                out["ltscale"] = g
            return out

        for it in self.items:
            k = it[0]
            if k == "line":
                (x1, y1, x2, y2), w, dash = it[1], it[2], it[3]
                msp.add_line(gat(x1, y1), gat(x2, y2), dxfattribs=attribs(w, dash))
            elif k == "poly":
                pts, w, dash, closed = it[1], it[2], it[3], it[4]
                msp.add_lwpolyline([gat(x, y) for x, y in pts], close=closed, dxfattribs=attribs(w, dash))
            elif k == "fill":
                h = msp.add_hatch(color=7)
                h.paths.add_polyline_path([gat(x, y) for x, y in it[1]], is_closed=True)
            elif k == "stroke":
                pts, w, colour = it[1], it[2], it[3]
                e = msp.add_lwpolyline([gat(x, y) for x, y in pts], dxfattribs={"lineweight": min(211, int(round(w * 100)))})
                e.rgb = tuple(int(colour.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
            elif k == "hatch":
                h = msp.add_hatch(color=7)
                h.set_pattern_fill("ANSI31", scale=0.6 * g)
                for ring in it[1]:
                    h.paths.add_polyline_path([gat(x, y) for x, y in ring], is_closed=True)
                for ring in it[1]:
                    msp.add_lwpolyline([gat(x, y) for x, y in ring], close=True, dxfattribs={"lineweight": 35})
            elif k == "text":
                _, x, y, s, size, anchor, rot, bold, mask = it
                t = msp.add_text(_dxf_words(s), height=size * 0.72, rotation=90 if rot else 0)
                align = {"start": "LEFT", "middle": "CENTER", "end": "RIGHT"}[anchor]
                t.set_placement(at(x, y), align=getattr(ezdxf.enums.TextEntityAlignment, f"BOTTOM_{align}"))

    def draw(self, fig, style: str = "white"):
        """The sheet onto a matplotlib figure the sheet's size (for PDF pages)."""
        from matplotlib.patches import PathPatch, Polygon
        from matplotlib.path import Path as MPath

        paper, ink = STYLES[style]
        fig.patch.set_facecolor(paper)

        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_xlim(0, self.W)
        ax.set_ylim(self.H, 0)
        ax.set_axis_off()
        pt = 72 / 25.4  # points per mm
        for it in self.items:
            k = it[0]
            if k == "line":
                (x1, y1, x2, y2), w, dash = it[1], it[2], it[3]
                ax.plot([x1, x2], [y1, y2], color=ink, lw=w * pt, solid_capstyle="butt",
                        **({"dashes": [float(v) * pt / (w * pt) for v in dash.split(",")]} if dash else {}))
            elif k == "poly":
                pts, w, dash, closed = it[1], it[2], it[3], it[4]
                if closed:
                    pts = pts + pts[:1]
                ax.plot([p[0] for p in pts], [p[1] for p in pts], color=ink, lw=w * pt,
                        solid_joinstyle="round",
                        **({"dashes": [float(v) / w for v in dash.split(",")]} if dash else {}))
            elif k == "stroke":
                pts, w, colour = it[1], it[2], it[3]
                ax.plot([p[0] for p in pts], [p[1] for p in pts], color=colour, lw=w * pt, solid_joinstyle="round",
                        solid_capstyle="round")
            elif k == "fill":
                if len(it[1]) >= 3:  # an empty outline (e.g. a section through an open shell) draws nothing, as in SVG
                    ax.add_patch(Polygon(it[1], closed=True, color=ink, lw=0))
            elif k == "hatch":
                verts, codes = [], []
                for ring in [r for r in it[1] if len(r) >= 3]:
                    verts += ring + ring[:1]
                    codes += [MPath.MOVETO] + [MPath.LINETO] * (len(ring) - 1) + [MPath.CLOSEPOLY]
                if verts:
                    ax.add_patch(PathPatch(MPath(verts, codes), facecolor="none", edgecolor=ink, hatch="////",
                                           lw=0.35 * pt))
            elif k == "text":
                _, x, y, s, size, anchor, rot, bold, mask = it
                kw = {"bbox": {"facecolor": paper, "edgecolor": "none", "pad": 0.3}} if mask else {}
                ax.text(x, y, s, fontsize=size * pt, ha={"start": "left", "end": "right"}.get(anchor, "center"),
                        va="baseline", rotation=90 if rot else 0, rotation_mode="anchor",
                        fontweight="bold" if bold else "normal", family="DejaVu Sans", color=ink, **kw)


def write_pdf(path, sheets: list, styles=None) -> None:
    """Sheets as the pages of one PDF (sheet_out.pdf); styles is one style for all, or one per sheet (default
    white)."""
    from . import sheet_out

    if styles is None or isinstance(styles, str):
        styles = [styles or "white"] * len(sheets)
    Path(path).write_text(sheet_out.pdf(sheets, styles), encoding="ascii", newline="\n")


# ---------------------------------------------------------------- a part's blueprint


@dataclass
class Block:
    """One view on the sheet: its geometry in model mm (view coordinates) and where it lands."""
    name: str
    vis: list
    hid: list
    rings: list = field(default_factory=list)
    thin: list = field(default_factory=list)  # (polyline, dash or None): a tapped hole's thread at its major diameter
    lo: tuple = (0.0, 0.0)
    hi: tuple = (0.0, 0.0)
    s: float = 1.0
    ox: float = 0.0  # sheet position of the view's (lo x, lo y) corner
    oy: float = 0.0
    pad: list = field(default_factory=lambda: [0.0, 0.0, 0.0, 0.0])  # room for dimensions: left, bottom, right, top

    def at(self, u, v):
        return self.ox + (u - self.lo[0]) * self.s, self.oy - (v - self.lo[1]) * self.s

    @property
    def w(self):
        return (self.hi[0] - self.lo[0]) * self.s

    @property
    def h(self):
        return (self.hi[1] - self.lo[1]) * self.s


def _inside_circle(pts: list, c: tuple, r: float) -> list:
    """The parts of a polyline inside a circle, as polylines (each segment cut where it crosses the circle)."""
    def inside(p):
        return (p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 <= r * r

    def cross(p, q):
        """Parameters t in (0, 1) where p + t (q - p) meets the circle."""
        dx, dy = q[0] - p[0], q[1] - p[1]
        fx, fy = p[0] - c[0], p[1] - c[1]
        A, B, C = dx * dx + dy * dy, 2 * (fx * dx + fy * dy), fx * fx + fy * fy - r * r
        disc = B * B - 4 * A * C
        if A == 0 or disc < 0:
            return []
        root = math.sqrt(disc)
        return sorted(t for t in ((-B - root) / (2 * A), (-B + root) / (2 * A)) if 0 < t < 1)

    runs, cur = [], []
    for i in range(len(pts) - 1):
        p, q = pts[i], pts[i + 1]
        cuts = [0.0] + cross(p, q) + [1.0]
        for a, b in zip(cuts, cuts[1:]):
            m = (p[0] + (q[0] - p[0]) * (a + b) / 2, p[1] + (q[1] - p[1]) * (a + b) / 2)  # the piece's middle
            pa = (p[0] + (q[0] - p[0]) * a, p[1] + (q[1] - p[1]) * a)
            pb = (p[0] + (q[0] - p[0]) * b, p[1] + (q[1] - p[1]) * b)
            if inside(m):
                if not cur:
                    cur = [pa]
                cur.append(pb)
            elif cur:
                runs.append(cur)
                cur = []
    if cur:
        runs.append(cur)
    return [run for run in runs if len(run) >= 2]


def _bounds(polys):
    xs = [p[0] for pl in polys for p in pl]
    ys = [p[1] for pl in polys for p in pl]
    return (min(xs), min(ys)), (max(xs), max(ys))


def _seen_as_circle(view: str, axis) -> bool:
    d, _ = VIEWS[view]
    return abs(abs(_dot(d, axis)) - 1) < 1e-3


class Blueprint:
    """A part's drawing: views, section, dimensions, notes and title block, laid out on one sheet."""

    def __init__(self, part, name: str, title: str | None = None, material: str | None = None,
                 general: float | None = None, sheet: str | None = None, drawn_by: str | None = None):
        self.part, self.name, self.title = part, name, title or name
        self.material, self.general, self.sheet_name, self.drawn_by = material, general, sheet, drawn_by
        self._sheet = None
        self.facts = None

    def solid(self):
        """The part's exact geometry, on a copy with no triangulation: an STL or a view exported earlier leaves a
        mesh on the shape, which loosens its bounding box and misleads the hidden-line removal."""
        from OCP.BRepTools import BRepTools

        sh = self.part.shape
        sh = sh.val() if hasattr(sh, "val") else sh
        clean = sh.copy()
        BRepTools.Clean_s(clean.wrapped)
        return clean

    def sheet(self) -> Sheet:
        if self._sheet is None:
            self._sheet = self._build()
            self._sheet.scale = self.scale
        return self._sheet

    # ------------------------------------------------------------ build

    def _build(self) -> Sheet:
        solid = self.solid()
        bb = solid.BoundingBox()
        from .std_cad import exact_bbox

        self.box = tuple(exact_bbox(solid))
        self.facts = analyse(solid)
        threads(self.facts["rounds"], getattr(self.part, "features", {}) or {})
        blocks = {}
        kept, rings = section_cut(solid, (bb.ymin + bb.ymax) / 2)
        views = ("front", "top", "right", "iso")
        drawn = project_all([(solid, v) for v in views] + [(kept, "front")])  # all five side by side
        for v, (vis, hid) in zip(views, drawn):
            blocks[v] = Block(v, vis, hid)
        blocks["section"] = Block("section", drawn[-1][0], [], rings)
        _thread_lines(self.facts["rounds"], blocks, (bb.ymin + bb.ymax) / 2)
        _centre_lines(self.facts["rounds"], blocks, (bb.ymin + bb.ymax) / 2)
        for b in blocks.values():
            b.lo, b.hi = _bounds(b.vis + b.hid + b.rings)
        # the straight-on views' extents from the exact geometry: a projected curve is sampled, and its sampled
        # extreme can fall short of the true one, putting a centred hole at 69.99 from one edge and 70 from the other
        from .std_cad import exact_bbox

        x0, y0, z0, x1, y1, z1 = exact_bbox(solid)
        corners = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
        for name in ("front", "top", "right", "section"):
            pts = [to_view("front" if name == "section" else name, c) for c in corners]
            b = blocks[name]
            b.lo = (min(p[0] for p in pts), min(p[1] for p in pts))
            b.hi = (max(p[0] for p in pts), max(p[1] for p in pts))
        # the section's extent is the front view's, so the two line up
        # the smallest sheet that holds the part at full size or larger; failing that, the largest scale
        names = ["A4", "A3", "A2"] if self.sheet_name is None else [self.sheet_name]
        order = [(sn, a, c) for sn in names for a, c in STD_SCALES if a >= c]
        order += sorted([(sn, a, c) for sn in names for a, c in STD_SCALES if a < c],
                        key=lambda t: (-(t[1] / t[2]), names.index(t[0])))
        last = None
        for sn, a, c in order:
            W, H = SHEETS[sn]
            self.scale, self.sheet_size = (a, c), sn
            sh = self._lay(blocks, a / c, W, H)
            if sh is not None:
                return sh
            last = (sn, a, c)
        raise ValueError(f"{self.name}: the part does not fit an {last[0]} sheet at {last[1]}:{last[2]}")

    def _lay(self, blocks, s, W, H):
        """The sheet at scale s, or None if it does not fit."""
        rounds = self.facts["rounds"]
        for b in blocks.values():
            b.s = s if b.name != "iso" else s * 0.8
        # room for dimensions around each view: a lane per dimension the view carries
        n_h = {"front": 1, "top": 0, "right": 1, "section": 0}
        n_v = {"front": 1, "top": 1, "right": 0, "section": 0}
        for rd in rounds:
            for v in ("front", "top", "right"):
                if _seen_as_circle(v, rd.axis):
                    n_h[v] += 1
                    n_v[v] += 1
                    break
        st = stations(blocks["section"].rings, blocks["section"].lo[0], blocks["section"].hi[0],
                      spacing=16 / s)  # labels side by side need about 16 mm of paper
        # callouts go out to the right of the view that shows the bore as a circle: room only there
        callout_w = {v: max([max(len(s) for s in rd.lines()) * TEXT * CHAR + 10 for rd in rounds
                             if next((k for k in ("front", "top", "right") if _seen_as_circle(k, rd.axis)), None) == v]
                            + [4.0]) for v in ("front", "top", "right", "section")}
        pad = {v: [FIRST_LANE + LANE * n_v.get(v, 0) + 4, FIRST_LANE + LANE * n_h.get(v, 0) + 4,
                   callout_w[v], 8.0] for v in ("front", "top", "right", "section")}
        pad["iso"] = [4.0, 8.0, 4.0, 4.0]
        for v, b in blocks.items():
            b.pad = pad[v]
        F, T_, R, S, I = (blocks[k] for k in ("front", "top", "right", "section", "iso"))
        table_h = 8 + 5.2 * (len(rounds) + 6)
        title_h = 36.0
        bottom_room = max(title_h, table_h) + 4
        # columns: front (with top above), right, section; the isometric view above the right view's column
        col1 = max(F.pad[0] + F.w + F.pad[2], T_.pad[0] + T_.w + T_.pad[2])
        col2 = R.pad[0] + R.w + R.pad[2]
        col3 = S.pad[0] + S.w + S.pad[2]
        row_lo = max(F.pad[3] + F.h + F.pad[1], R.pad[3] + R.h + R.pad[1], S.pad[3] + S.h + S.pad[1])
        row_hi = max(T_.pad[3] + T_.h + T_.pad[1], I.pad[3] + I.h + I.pad[1] + 6)
        if col1 + col2 + col3 > W - 2 * MARGIN - 4 or row_lo + row_hi > H - 2 * MARGIN - bottom_room - 4:
            return None
        if I.pad[0] + I.w + I.pad[2] > col2 + col3:
            return None
        sheet = Sheet(W, H)
        x1 = MARGIN + 2 + (W - 2 * MARGIN - 4 - (col1 + col2 + col3)) / 2
        y_top = MARGIN + 2 + (H - 2 * MARGIN - 4 - bottom_room - (row_lo + row_hi)) / 2
        base = y_top + row_hi + row_lo  # baseline under the lower row
        F.ox = x1 + max(F.pad[0], T_.pad[0])
        F.oy = y_top + row_hi + F.pad[3] + F.h
        T_.ox = F.ox + (T_.lo[0] - F.lo[0]) * s  # the top view lines up above the front view
        T_.oy = y_top + T_.pad[3] + T_.h
        R.ox = x1 + col1 + R.pad[0]
        R.oy = F.oy + (F.lo[1] - R.lo[1]) * s if abs(F.lo[1] - R.lo[1]) > 1e-9 else F.oy
        S.ox = x1 + col1 + col2 + S.pad[0]
        S.oy = F.oy
        I.ox = x1 + col1 + (col2 + col3 - I.w) / 2
        I.oy = y_top + I.pad[3] + I.h
        del base
        self._frame(sheet)
        for b in (F, T_, R, S, I):
            self._view(sheet, b)
        self._cut_line(sheet, T_)  # first, so the dimensions round the top view stand clear of its arrows
        # the bores' locations before the overall sizes: shorter dimensions nearer the view, so no extension line
        # crosses another dimension's figure
        self._rounds(sheet, {"front": F, "top": T_, "right": R})
        self._overall(sheet, F, T_, R)
        self._walls(sheet, S, st)
        if not self._tables(sheet, W, H):
            return None
        self._title(sheet, W, H)
        self._detail(sheet, {"front": F, "top": T_, "right": R})
        return sheet

    # ------------------------------------------------------------ pieces

    def _frame(self, sh: Sheet):
        W, H = sh.W, sh.H
        sh.poly([(MARGIN, MARGIN), (W - MARGIN, MARGIN), (W - MARGIN, H - MARGIN), (MARGIN, H - MARGIN)], w=0.5,
                closed=True)

    def _view(self, sh: Sheet, b: Block):
        if b.name == "section":
            sh.hatch([[b.at(u, v) for u, v in ring] for ring in b.rings])
        for pl in b.hid:
            sh.poly([b.at(u, v) for u, v in pl], w=0.18, dash="1.2,0.8")
        for pl in b.vis:
            sh.poly([b.at(u, v) for u, v in pl], w=0.35)
        for pl, dash in b.thin:
            sh.poly([b.at(u, v) for u, v in pl], w=0.18, dash=dash)
        label = {"section": "SECTION A-A", "iso": "ISOMETRIC"}.get(b.name, b.name.upper())
        x, y = b.ox + b.w / 2, b.oy + b.pad[1] + 1
        if b.name == "iso":
            y = b.oy + 6
        sh.text(x, y, label, size=4.0, anchor="middle", bold=True)
        # the view's own outline is taken, so nothing is written over the part
        sh.take((b.ox - 0.5, b.oy - b.h - 0.5, b.ox + b.w + 0.5, b.oy + 0.5), view=True)

    def _hdim(self, sh: Sheet, x1, x2, y_feat, y_from, side, value, lane0=FIRST_LANE):
        """A horizontal dimension between sheet x1 and x2 of features at height y_feat, in the first free lane
        below (side = 1) or above (side = -1) y_from."""
        if x2 < x1:
            x1, x2 = x2, x1
        label = fmt(value)
        for k in range(12):
            y = y_from + side * (lane0 + LANE * k)
            ty = y - 1.0
            box = sh.text_box((x1 + x2) / 2, ty, label, anchor="middle")
            line_box = (x1 - 0.5, y - 0.4, x2 + 0.5, y + 0.4)
            if sh.free(box) and sh.free(line_box):
                break
        else:
            return False
        for x, yf in ((x1, y_feat[0]), (x2, y_feat[1])):
            sh.line(x, yf + side * 1.0, x, y + side * 1.5, w=0.13)
        sh.line(x1, y, x2, y, w=0.18)
        if x2 - x1 > 6:
            sh.arrow(x1, y, -1, 0)
            sh.arrow(x2, y, 1, 0)
        else:  # too short for arrows inside: arrows outside pointing in
            sh.arrow(x1, y, 1, 0)
            sh.arrow(x2, y, -1, 0)
            sh.line(x1 - 4, y, x1, y, w=0.18)
            sh.line(x2, y, x2 + 4, y, w=0.18)
        sh.text((x1 + x2) / 2, ty, label, anchor="middle")
        sh.take(line_box)
        return True

    def _vdim(self, sh: Sheet, y1, y2, x_feat, x_from, side, value, lane0=FIRST_LANE):
        """A vertical dimension between sheet y1 and y2, in the first free lane left (side = -1) or right (1)."""
        if y2 < y1:
            y1, y2 = y2, y1
            x_feat = (x_feat[1], x_feat[0])
        label = fmt(value)
        for k in range(12):
            x = x_from + side * (lane0 + LANE * k)
            tx = x - 1.0
            box = sh.text_box(tx, (y1 + y2) / 2, label, anchor="middle", rot=1)
            line_box = (x - 0.4, y1 - 0.5, x + 0.4, y2 + 0.5)
            if sh.free(box) and sh.free(line_box):
                break
        else:
            return False
        for y, xf in ((y1, x_feat[0]), (y2, x_feat[1])):
            sh.line(xf + side * 1.0, y, x + side * 1.5, y, w=0.13)
        sh.line(x, y1, x, y2, w=0.18)
        if y2 - y1 > 6:
            sh.arrow(x, y1, 0, -1)
            sh.arrow(x, y2, 0, 1)
        else:
            sh.arrow(x, y1, 0, 1)
            sh.arrow(x, y2, 0, -1)
            sh.line(x, y1 - 4, x, y1, w=0.18)
            sh.line(x, y2, x, y2 + 4, w=0.18)
        sh.text(tx, (y1 + y2) / 2, label, anchor="middle", rot=1)
        sh.take(line_box)
        return True

    def _overall(self, sh, F: Block, T_: Block, R: Block):
        x0, y0, z0, x1, y1, z1 = self.box
        # length under the front view, height left of it, depth left of the top view
        self._hdim(sh, F.ox, F.ox + F.w, (F.oy, F.oy), F.oy, 1, x1 - x0)
        self._vdim(sh, F.oy, F.oy - F.h, (F.ox, F.ox), F.ox, -1, z1 - z0)
        self._vdim(sh, T_.oy, T_.oy - T_.h, (T_.ox, T_.ox), T_.ox, -1, y1 - y0)
        self.overall = (x1 - x0, y1 - y0, z1 - z0)

    def _cut_line(self, sh, T_: Block):
        """Section A-A's cutting plane in the top view: a chain line across it with arrows looking back (+y)."""
        yc = (self.box[1] + self.box[4]) / 2
        _, y = T_.at(0, yc)
        xa, xb = T_.ox - 6, T_.ox + T_.w + 6
        sh.line(xa, y, xb, y, w=0.25, dash="6,1.5,1,1.5")
        for x in (xa, xb):
            sh.line(x, y, x, y - 5, w=0.5)
            sh.arrow(x, y - 7, 0, -1)
            sh.text(x, y - 8.5, "A", size=4.4, anchor="middle", bold=True)
            sh.take((x - 1, y - 7, x + 1, y), view=False)
        # the chain line's ends, from each arrow to the view: no dimension runs between an arrow and its view
        sh.take((xa - 2.5, y - 13, T_.ox, y + 0.5))
        sh.take((T_.ox + T_.w, y - 13, xb + 2.5, y + 0.5))

    def _rounds(self, sh, views: dict):
        """Each bore and boss: a callout on a leader in the view where it is a circle, and its centre located from
        the view's left and bottom edges."""
        self.callouts = []
        placed = set()
        # every hole's circle on the sheet, and the leaders drawn so far: a leader passes through neither
        circles = []
        for rd in self.facts["rounds"]:
            v = next((k for k in ("front", "top", "right") if _seen_as_circle(k, rd.axis)), None)
            if v is not None:
                circles += [(*views[v].at(*to_view(v, p)), rd.d / 2 * views[v].s, (id(rd), k))
                            for k, p in enumerate(rd.copies)]
        leaders = []
        for rd in self.facts["rounds"]:
            v = next((k for k in ("front", "top", "right") if _seen_as_circle(k, rd.axis)), None)
            if v is None:
                self.callouts.append((rd.label() + " (oblique)", None))
                continue
            b = views[v]
            cu, cv = to_view(v, rd.at)
            cx, cy = b.at(cu, cv)
            r = rd.d / 2 * b.s
            # centre marks, and a tapped hole's thread: a thin three-quarter circle at its major diameter (ISO 6410)
            for (pu, pv) in [to_view(v, p) for p in rd.copies]:
                px, py = b.at(pu, pv)
                if rd.thread:
                    rt = rd.thread[2] / 2 * b.s
                    sh.poly([(px + rt * math.cos(math.radians(a)), py + rt * math.sin(math.radians(a)))
                             for a in range(10, 281, 5)], w=0.13)
                sh.line(px - r - 1.5, py, px + r + 1.5, py, w=0.13, dash="3,0.8,0.6,0.8")
                sh.line(px, py - r - 1.5, px, py + r + 1.5, w=0.13, dash="3,0.8,0.6,0.8")
            # location of the first copy (or of a bolt circle's centre) from the view's left and bottom edges,
            # each distance dimensioned once in a view
            lu, lv = cu, cv
            if rd.circle:
                lu, lv = to_view(v, rd.circle[0])
                bx, by = b.at(lu, lv)
                rb = rd.circle[1] / 2 * b.s
                sh.poly([(bx + rb * math.cos(t * math.pi / 36), by + rb * math.sin(t * math.pi / 36))
                         for t in range(73)], w=0.13, dash="3,0.8,0.6,0.8")
            lx, ly = b.at(lu, lv)
            if lx - b.ox > 0.5 and (v, "h", round(lu - b.lo[0], 2)) not in placed:
                placed.add((v, "h", round(lu - b.lo[0], 2)))
                self._hdim(sh, b.ox, lx, (b.oy, ly + r), b.oy, 1, lu - b.lo[0])
            if b.oy - ly > 0.5 and (v, "v", round(lv - b.lo[1], 2)) not in placed:
                placed.add((v, "v", round(lv - b.lo[1], 2)))
                self._vdim(sh, b.oy, ly, (b.ox, lx - r), b.ox, -1, lv - b.lo[1])
            # the callout, out to the right of the view, on a leader from the circle at 45 degrees
            label, rows = rd.label(), rd.lines()
            # the leader comes from the copy nearest the callouts, out to the right of the view
            start = max(range(len(rd.copies)), key=lambda k: (round(b.at(*to_view(v, rd.copies[k]))[0], 3),
                                                              -b.at(*to_view(v, rd.copies[k]))[1]))
            cx, cy = b.at(*to_view(v, rd.copies[start]))
            ex, ey = cx + r * math.cos(math.pi / 4), cy - r * math.sin(math.pi / 4)
            tx = b.ox + b.w + 6

            def leader(ty):
                ang = math.atan2((ty - 1) - cy, (tx - 1) - cx)  # from the circle where it faces the label
                return (cx + r * math.cos(ang), cy + r * math.sin(ang), tx - 1, ty - 1)

            def clean(seg):  # the leader passes through no other hole and crosses no other leader
                return (not any(o != (id(rd), start) and _seg_dist(seg, (px, py)) < pr + 1.5
                                for px, py, pr, o in circles)
                        and not any(_crosses(seg, other) for other in leaders))

            first = None
            for k in range(40):
                for ty in (ey - 2 - 5.0 * k, ey - 2 + 5.0 * k):
                    boxes = [sh.text_box(tx + 1, ty + CALLOUT_ROW * i, s) for i, s in enumerate(rows)]
                    box = (min(bx[0] for bx in boxes), boxes[0][1], max(bx[2] for bx in boxes), boxes[-1][3])
                    # a clear line's gap above and below, so two stacked callouts never read as one
                    if sh.free((box[0], box[1] - 2.0, box[2], box[3] + 2.0)):
                        first = first if first is not None else ty
                        if clean(leader(ty)):
                            break
                else:
                    continue
                break
            else:
                if first is None:
                    self.callouts.append((label, v))
                    continue
                ty = first  # nowhere clean: the nearest free place
            ex, ey, _, _ = leader(ty)
            leaders.append(leader(ty))
            sh.line(ex, ey, tx - 1, ty - 1, w=0.18)
            sh.line(tx - 1, ty - 1, tx + 0.5, ty - 1, w=0.18)
            sh.arrow(ex, ey, ex - (tx - 1), ey - (ty - 1), size=2.0)
            for i, s in enumerate(rows):
                sh.text(tx + 1, ty + CALLOUT_ROW * i, s)
            self.callouts.append((label, v))

    def _detail(self, sh: Sheet, views: dict):
        """Detail B: the smallest bore, when it is drawn under 6 mm across, again at 2, 5 or 10 times the sheet's
        scale, in the first free space on the sheet; a circle and its letter mark where it is on its view."""
        self.detail = None
        best = None
        for rd in self.facts["rounds"]:
            if rd.kind != "bore":
                continue
            v = next((k for k in ("front", "top", "right") if _seen_as_circle(k, rd.axis)), None)
            if v is None:
                continue
            b = views[v]
            if rd.d * b.s < 6 and (best is None or rd.d < best[0].d):
                best = (rd, v, b)
        if best is None:
            return
        rd, v, b = best
        cu, cv = to_view(v, rd.at)
        cx, cy = b.at(cu, cv)
        # the circle round it on the sheet, mm: round its counterbore or countersink too
        head = (rd.cbore or rd.csink or (rd.d,))[0]
        r = max(1.6 * rd.d * b.s, 0.65 * head * b.s, 4.0)
        # magnified until the detail is 28 mm across and the bore wide enough to write its size inside
        tw = len(f"⌀{fmt(rd.d)}") * TEXT * CHAR
        k = next((f for f in (2, 5, 10) if 2 * r * f >= 28 and rd.d * b.s * f >= tw + 6), 10)
        R = r * k
        side = 2 * R + 4
        # the first free square, scanning from the top right, clear of every view, label and table
        spot = None
        for y in [MARGIN + 6 + 4 * i for i in range(int((sh.H - 2 * MARGIN) / 4))]:
            for x in [sh.W - MARGIN - 6 - side - 4 * j for j in range(int((sh.W - 2 * MARGIN) / 4))]:
                box = (x, y, x + side, y + side + 8)
                if sh.free(box, pad=2):
                    spot = (x + side / 2, y + side / 2)
                    break
            if spot:
                break
        if spot is None:
            return
        dx, dy = spot
        a, c = self.scale
        num, den = a * k, c
        g = math.gcd(num, den)
        label = f"DETAIL B ({num // g}:{den // g})"
        # mark it on its view
        sh.poly([(cx + r * math.cos(t * math.pi / 24), cy + r * math.sin(t * math.pi / 24)) for t in range(49)],
                w=0.25, dash="3,0.8,0.6,0.8")
        # the letter round the circle, clear of other labels, where it crosses the fewest of the view's lines
        lines = [[b.at(u, vv) for u, vv in pl] for pl in b.vis + b.hid]

        def crossings(box):
            x0, y0, x1, y1 = box
            n = 0
            for pts in lines:
                for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                    steps = max(1, int(math.hypot(bx - ax, by - ay) / 0.3))
                    if any(x0 - 0.4 <= ax + (bx - ax) * i / steps <= x1 + 0.4 and
                           y0 - 0.4 <= ay + (by - ay) * i / steps <= y1 + 0.4 for i in range(steps + 1)):
                        n += 1
            return n

        spots = [(cx + (r + 3.5) * math.cos(math.radians(a)) - 1.5, cy - (r + 3.5) * math.sin(math.radians(a)) + 1.5)
                 for a in (135, 45, 225, 315, 90, 270, 180, 0)]
        clear = [xy for xy in spots if sh.free(sh.text_box(*xy, "B", size=4.4), pad=0.3, inside_views=True)] or spots
        lx, ly = min(clear, key=lambda xy: crossings(sh.text_box(*xy, "B", size=4.4)))  # first of the best
        sh.text(lx, ly, "B", size=4.4, bold=True)
        # the view's lines inside the circle, magnified
        for polys, w, dash in ((b.hid, 0.18, "1.2,0.8"), (b.vis, 0.35, None)):
            for pl in polys:
                pts = [b.at(u, vv) for u, vv in pl]
                for run in _inside_circle(pts, (cx, cy), r):
                    sh.poly([(dx + (x - cx) * k, dy + (y - cy) * k) for x, y in run], w=w, dash=dash)
        sh.poly([(dx + R * math.cos(t * math.pi / 36), dy + R * math.sin(t * math.pi / 36)) for t in range(73)],
                w=0.35)
        sh.text(dx, dy + R + 6, label, size=4.0, anchor="middle", bold=True)
        # the bore's diameter across it, legible here
        rb = rd.d / 2 * b.s * k
        sh.line(dx - rb, dy, dx + rb, dy, w=0.18)
        sh.arrow(dx - rb, dy, -1, 0)
        sh.arrow(dx + rb, dy, 1, 0)
        sh.text(dx, dy - 1.5, f"⌀{fmt(rd.d)}", size=3.5, anchor="middle", mask=True, take=False)
        sh.take((dx - R - 2, dy - R - 2, dx + R + 2, dy + R + 8))
        self.detail = (rd.label(), v, k)

    def _walls(self, sh, S: Block, st: list):
        """Across the section at each station: every wall and every gap, as chained vertical dimensions. A gap's
        size is written inside it; the outermost walls' sizes outside the part, so no label covers the hatching."""
        self.walls = []
        for x, runs in st:
            sx, _ = S.at(x, 0)
            edges = sorted({z for run in runs for z in run})
            for k in range(len(edges) - 1):
                z0, z1 = edges[k], edges[k + 1]
                is_wall = any(a - 1e-6 <= z0 and z1 <= b + 1e-6 for a, b in runs)
                _, y0 = S.at(x, z0)  # sheet y grows downward: y0 is the lower edge
                _, y1 = S.at(x, z1)
                label = fmt(z1 - z0)
                sh.line(sx, y0, sx, y1, w=0.18)
                sh.take((sx - 0.3, y1, sx + 0.3, y0))
                tw = len(label) * 3.1 * CHAR
                if is_wall and abs(y1 - y0) < 8 and k in (0, len(edges) - 2):
                    # a thin outer wall: arrows pointing in from outside, the size beyond the part
                    out = 1 if k == 0 else -1  # below the bottom wall, above the top one
                    tip = y0 if k == 0 else y1
                    far = y1 if k == 0 else y0
                    sh.arrow(sx, far, 0, out)
                    sh.arrow(sx, tip, 0, -out)
                    sh.line(sx, tip, sx, tip + out * 6, w=0.18)
                    for dx in (1.0, -1.0 - tw):
                        ty = tip + out * 5.5 + (2.5 if out > 0 else 0)
                        box = sh.text_box(sx + dx, ty, label, size=3.1)
                        if sh.free(box, pad=0.2, inside_views=True):  # beyond the wall: over no hatching
                            sh.text(sx + dx, ty, label, size=3.1, mask=True)
                            break
                else:
                    if abs(y1 - y0) > 5:
                        sh.arrow(sx, y0, 0, 1)
                        sh.arrow(sx, y1, 0, -1)
                    ty = (y0 + y1) / 2 + 1
                    for dx in (1.2, -1.2 - tw, 3.5, -3.5 - tw):
                        box = sh.text_box(sx + dx, ty, label, size=3.1)
                        if sh.free(box, pad=0.2, inside_views=True):
                            sh.text(sx + dx, ty, label, size=3.1, mask=not is_wall)
                            break
                self.walls.append((round(x, 2), "wall" if is_wall else "gap", z1 - z0))

    def _tables(self, sh, W, H) -> bool:
        """The bore and boss table and the fillet notes, bottom left."""
        rows = [("CALLOUT", "SEEN IN")] + [(lab, (v or "oblique").upper()) for lab, v in self.callouts]
        fil = self.facts["fillets"]
        notes = ["NOTES"]
        notes.append("1. ALL DIMENSIONS IN MM. THIRD-ANGLE PROJECTION.")
        if fil:
            notes.append("2. RADII: " + ", ".join(f"R{fmt(r)} ({n})" for r, n in fil.items()) + ".")
        g = f"±{fmt(self.general * 1000)}" if self.general else "±0.2"
        notes.append(f"{len(notes)}. UNTOLERANCED DIMENSIONS {g}.")
        y = H - MARGIN - 4 - 5.2 * (len(rows) + len(notes))
        x = MARGIN + 4
        col = max(len(r[0]) for r in rows) * 3.2 * CHAR + 6
        for i, row in enumerate(rows):
            sh.text(x, y + 5.2 * i, row[0], size=3.2, bold=i == 0)
            sh.text(x + col, y + 5.2 * i, row[1], size=3.2, bold=i == 0)
        y += 5.2 * len(rows) + 2
        for i, n in enumerate(notes):
            sh.text(x, y + 5.2 * i, n, size=3.2, bold=i == 0)
        return True

    def _title(self, sh, W, H):
        a, c = self.scale
        rows = [("TITLE", self.title), ("PART", self.name), ("MATERIAL", self.material or "as specified"),
                ("SCALE", f"{a}:{c}"), ("SHEET", self.sheet_size), ("UNITS", "mm"),
                ("DRAWN", (self.drawn_by or "Da Ponte") + ", from the model")]
        x0, y0 = W - MARGIN - 110, H - MARGIN - 34
        sh.poly([(x0, y0), (W - MARGIN, y0), (W - MARGIN, H - MARGIN), (x0, H - MARGIN)], w=0.35, closed=True)
        sh.take((x0, y0, W - MARGIN, H - MARGIN))
        for i, (k, v) in enumerate(rows):
            yy = y0 + 4.8 + 4.4 * i
            sh.text(x0 + 2, yy, k, size=3.0, bold=True, take=False)
            sh.text(x0 + 26, yy, v, size=3.2, take=False)

    # ------------------------------------------------------------ report

    def report(self) -> str:
        sh = self.sheet()
        del sh
        a, c = self.scale
        x, y, z = self.overall
        lines = [f"{self.name}: {self.sheet_size} sheet at {a}:{c}, {fmt(x)} x {fmt(y)} x {fmt(z)} mm"]
        for lab, v in self.callouts:
            lines.append(f"  {lab}" + (f" (in the {v} view)" if v else ""))
        walls = [w for w in self.walls if w[1] == "wall"]
        gaps = [w for w in self.walls if w[1] == "gap"]
        if walls:
            lines.append("  walls in section A-A: " + ", ".join(fmt(w[2]) for w in walls))
        if gaps:
            lines.append("  gaps in section A-A: " + ", ".join(fmt(w[2]) for w in gaps))
        if self.facts["fillets"]:
            lines.append("  fillets: " + ", ".join(f"R{fmt(r)}" for r in self.facts["fillets"]))
        return "\n".join(lines)


__all__ = ["Blueprint", "Sheet", "analyse", "section", "material_runs", "stations", "write_pdf", "to_view", "fmt"]
