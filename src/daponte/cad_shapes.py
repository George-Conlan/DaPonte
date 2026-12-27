"""std.cad's shaping operations (roadmap item 177c): the operations real parts are made with.

Sketches beyond rectangles and circles: an outline of lines, arcs through a point, arcs tangent to the last
segment and splines (`cad.outline(start:, segments: [cad.line(...), cad.arc(...), cad.tangent(...),
cad.spline(...)])`), rounded rectangles, offsets, every sharp corner of a sketch rounded
(`cad.round_corners(sketch, radius:)`, a sketch fillet), and any sketch placed on another plane (`cad.on(sketch, plane:
"xz", at: 10 mm)`: on "xz" the sketch's x is X and its y is Z, at Y = at; on "yz" its x is Y and its y is Z, at X =
at; on "xy" at Z = at), or on a part's face (`cad.on_face(sketch, part, face: "+z")`: the outermost flat face of the
part that faces that way, the global origin's foot on it the sketch's origin; seen from outside the face the sketch's
x runs to the right and its y up (Z on a side face, so the -y face is "xz"; Y on +z, -Y on -z), and its extrusion
grows out of the face; a pocket is a symmetric extrusion cut from the part).

Solids: extrude along the sketch plane's normal (+Z for "xy", -Y for "xz", +X for "yz"), symmetric about the plane
if asked and with draft, or up to a part (`cad.extrude_to(sketch, part)`: on until it meets the part's first face,
flat or curved, and joined to it: a boss or rib up to a round housing); loft through sketches on parallel or tilted planes; sweep a sketch along a smooth path
through 3D points (the sketch is carried to the path's start, square to it); a tube, a round section along
straight runs from point to point joined by bends of one radius (`cad.tube(path:, diameter:, bend:)`: a wire, a hose,
a bent rod; the bend is the radius of the tube's centre line, twice its diameter unless given, or `bends:` one
radius for each corner, in order: the conductors of a flat cable, each bent round the same centre); shell a part to a wall thickness, open
on one side or closed; rotate, mirror (keeping the original unless told not to), circular and linear patterns;
an involute spur gear from its module and tooth count (a pressure angle and a profile shift if given), and an
internal (ring) gear; their flanks are splines through the involute, their tips and roots arcs.

A part made by these keeps its material; features (named bores, pockets, slots) carry through operations that do
not move them (shell, union with a pattern's copies) and are dropped by those that do (rotate, mirror), which say
so: place a part with asm.place to move it with its features.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T

T.NAMEABLE_OPAQUE.update({"Sketch", "Segment"})  # so functions can take and return them

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    # segments of an outline
    "line": (("to", "length2", True),),
    "arc": (("to", "length2", True), ("through", "length2", True)),
    "tangent": (("to", "length2", True),),
    # start and end: the directions the spline leaves its start and arrives at its end (plain numbers: only the
    # direction counts), or its exact derivatives along a centripetal parameter from 0 to 1 (lengths)
    "spline": (("to", "length2", True), ("through", "points2", False), ("start", "tangent2", False),
               ("end", "tangent2", False)),
    # a B-spline from the outline's last point to `to` by its poles (control points) between them, its degree (3
    # unless given), its whole knot vector (evenly spaced unless given; clamped, so it starts and ends at its end
    # poles) and its weights (a rational B-spline, one weight for each pole, its start and to: included)
    "bspline": (("to", "length2", True), ("poles", "points2", False), ("degree", "count", False),
                ("knots", "numbers", False), ("weights", "numbers", False)),
    # sketches
    "outline": (("start", "length2", True), ("segments", "segments", True)),
    # an open chain of the same segments, not closed back to its start: the path a sweep follows (cad.sweep along:)
    "path": (("start", "length2", True), ("segments", "segments", True)),
    "rounded_rect": (("width", "length", True), ("height", "length", True), ("radius", "length", True),
                     ("x", "length", False), ("y", "length", False)),
    "offset": (("sketch", "sketch", True), ("distance", "length", True)),
    "round_corners": (("sketch", "sketch", True), ("radius", "length", True)),
    # on a main plane (plane:, at:), or on any plane by its origin, the direction of the sketch's x and its normal
    "on": (("sketch", "sketch", True), ("plane", "plane_name", False), ("at", "length", False),
           ("origin", "length3", False), ("x", "vec3", False), ("normal", "vec3", False)),
    "on_face": (("sketch", "sketch", True), ("part", "part", True), ("face", "face_name", True)),
    # wing and blade sections: a NACA 4-digit airfoil (its leading edge at (x, y), chord along +x, turned
    # anticlockwise by angle about the leading edge), and a turbomachine blade section from its inlet and outlet
    # angles (measured from +x, the flow's direction; a circular-arc camber line with NACA thickness, its centroid at
    # (x, y), so sections stacked at one point make a blade the spin does not bend; edge thickens the trailing edge to that, the thickness growing along the chord)
    "airfoil": (("naca", "text", True), ("chord", "length", True), ("x", "length", False), ("y", "length", False),
                ("angle", "angle", False)),
    "blade_section": (("chord", "length", True), ("inlet", "angle", True), ("outlet", "angle", True),
                      ("thickness", "scalar", True), ("edge", "length", False), ("x", "length", False),
                      ("y", "length", False)),
    # solids
    "extrude_to": (("sketch", "sketch", True), ("part", "part", True)),
    "loft": (("sketches", "sketches", True), ("ruled", "bool", False)),
    # along a smooth spline through points (path:), or along a cad.path placed with cad.on (along:), the profile
    # swept from where it is drawn
    # scale: the profile's size at the far end of an along: path (1 at the profile); inside: and outside: make it a
    # thin sweep, a wall that thick on each side of the swept outline
    "sweep": (("sketch", "sketch", True), ("path", "points3", False), ("along", "sketch", False),
              ("scale", "scalar", False), ("inside", "length", False), ("outside", "length", False)),
    # a round section along straight runs joined by bends of one radius: a wire, a hose, a bent rod
    "tube": (("path", "points3", True), ("diameter", "length", True), ("bend", "length", False), ("bends", "any", False)),
    "shell": (("part", "part", True), ("thickness", "length", True), ("open", "face_name", False)),
    # about "x", "y", "z" or any direction ([1, 1, 0]), through the origin or the point `about`
    "rotate": (("part", "part", True), ("axis", "axis_any", True), ("angle", "angle", True),
               ("about", "length3", False)),
    "mirror": (("part", "part", True), ("plane", "plane_name", True), ("keep", "bool", False)),
    "circular": (("part", "part", True), ("count", "count", True), ("axis", "axis_any", False)),
    "linear": (("part", "part", True), ("count", "count", True), ("step", "length3", True)),
    "named": (("part", "part", True), ("name", "text", True)),
    "spur_gear": (("gear_module", "length", True), ("teeth", "count", True), ("width", "length", True),
                  ("bore", "length", False), ("pressure_angle", "angle", False), ("shift", "number", False),
                  ("helix", "angle", False)),
    "ring_gear": (("gear_module", "length", True), ("teeth", "count", True), ("width", "length", True),
                  ("outer", "length", True), ("pressure_angle", "angle", False), ("helix", "angle", False)),
    "cycloid_disc": (("pins", "count", True), ("pin_circle", "length", True), ("pin", "length", True),
                     ("eccentricity", "length", True), ("width", "length", True), ("bore", "length", False)),
}
SEGMENTS = ("line", "arc", "tangent", "spline", "bspline")
SKETCH_OPS = ("outline", "path", "rounded_rect", "offset", "on", "on_face", "round_corners", "airfoil", "blade_section")
PLANES = ("xy", "xz", "yz")
FACES = ("+x", "-x", "+y", "-y", "+z", "-z", "none")
EDGE_SETS = ("top", "bottom", "vertical", "all", "|x", "|y", "|z", "+x", "-x", "+y", "-y", "+z", "-z", "circular",
             "straight", "convex", "concave")


@dataclass
class Segment:
    kind: str
    to: tuple  # mm
    through: tuple = ()  # mm points
    tangents: tuple = ()  # a spline's start and end directions, or none
    exact: bool = False  # the tangents are derivatives (mm) along a centripetal parameter from 0 to 1
    degree: int = 0  # a B-spline: its degree, its whole knot vector and its weights (none: not rational)
    knots: tuple = ()
    weights: tuple = ()

    def daponte_fmt(self) -> str:
        return f"Segment({self.kind} to ({self.to[0]:g} mm, {self.to[1]:g} mm))"

    def daponte_key(self):
        return ("segment", self.kind, self.to, self.through, self.tangents, self.exact, self.degree, self.knots,
                self.weights)


BSPLINE_HELP = "list the whole knot vector, its first degree + 1 knots equal and its last degree + 1 equal, or leave " \
               "knots: out for evenly spaced ones"



# ---------------------------------------------------------------- joins and cuts, checked
#
# Open CASCADE can lose a whole solid from a join, or take two parts that overlap for two that do not, and report
# nothing: a wheel of seven twin spokes came back with three (roadmap item 200). compiler/src/cadwork.dp checks its
# joins in the same way (`checked`): the volumes of the operands, of what they share and of the result are tied, and
# a face of one inside the other means they overlap. A result that fails is worked out again with the kernel's
# tolerance raised, up to a hundredth of a millimetre, and refused when that does not help.


def _solids(wp) -> list:
    return [s for v in wp.vals() if hasattr(v, "Solids") for s in v.Solids()]


def _mass(solids, closely: bool = False) -> float:
    """The solids' volume, by Open CASCADE's plain rule, which is quick and can read a thin spline blade 40% low, or
    closely, as cad.volume measures it (std_cad.volume_props)."""
    from .std_cad import volume_props

    return sum(abs(volume_props(s).Mass() if closely else s.Volume()) for s in solids)


def _box_meets(a, b) -> bool:
    ba, bb = [s.BoundingBox() for s in a], [s.BoundingBox() for s in b]
    return all(min(getattr(x, c + "min") for x in ba) <= max(getattr(x, c + "max") for x in bb) + 1e-6
               and min(getattr(x, c + "min") for x in bb) <= max(getattr(x, c + "max") for x in ba) + 1e-6 for c in "xyz")


def _bool_solids(a: list, b: list, how: str, tol: float) -> list:
    import cadquery as cq
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.TopTools import TopTools_ListOfShape

    op = {"union": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "common": BRepAlgoAPI_Common}[how]()
    args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    for s in a:
        args.Append(s.wrapped)
    for s in b:
        tools.Append(s.wrapped)
    op.SetArguments(args)
    op.SetTools(tools)
    if tol:
        op.SetFuzzyValue(tol)
    op.SetNonDestructive(True)
    op.SetRunParallel(True)
    op.Build()
    return cq.Shape.cast(op.Shape()).Solids() if op.IsDone() else []


def _goes_inside(a: list, b: list) -> bool:
    """Whether a face of `a` has a point inside `b`, more than 0.01 mm in."""
    import cadquery as cq
    from OCP.BRep import BRep_Tool
    from OCP.BRepClass import BRepClass_FaceExplorer, BRepClass_FClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN

    boxes = [s.BoundingBox() for s in b]
    faces = [f for s in a for f in s.Faces()]
    for f in faces[:: max(1, len(faces) // 200)]:
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f.wrapped)
        surface = BRep_Tool.Surface_s(f.wrapped)
        for t in (0.5, 0.25, 0.75):
            u, v = u0 + t * (u1 - u0), v0 + t * (v1 - v0)
            q = surface.Value(u, v)
            p = (q.X(), q.Y(), q.Z())
            near = [s for s, bb in zip(b, boxes) if bb.xmin < p[0] < bb.xmax and bb.ymin < p[1] < bb.ymax and bb.zmin < p[2] < bb.zmax]
            if not near or BRepClass_FClassifier(BRepClass_FaceExplorer(f.wrapped), gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:
                continue
            if any(s.isInside(cq.Vector(*p)) and cq.Vertex.makeVertex(*p).distance(cq.Shell.makeShell(s.Faces())) > 0.01 for s in near):
                return True
    return False


def _off_by(a: list, b: list, how: str, out: list, tol: float) -> float:
    """How far (as a share of the smaller operand) the result is from what the volumes say it should be; 1 when the
    shapes overlap and the kernel says they do not. Volumes that do not add up are measured again closely, so that a
    good join is not blamed for the plain rule's error."""
    other = _bool_solids(a, b, "cut" if how == "common" else "common", tol)
    for closely in (False, True):
        va, vb, vo, v2 = (_mass(s, closely) for s in (a, b, out, other))
        should = va + vb - v2 if how == "union" else va - v2
        small = max(min(va, vb), 1e-12)
        off = max(0.0, abs(vo - should) - 1e-6 * max(va, vb)) / small
        if off <= 1e-3:
            break
    shared = vo if how == "common" else v2
    return off if off > 1e-3 else 1.0 if shared <= 1e-6 * small and (_goes_inside(a, b) or _goes_inside(b, a)) else off


def boolean(wa, wb, how: str, tol: list | None = None):
    """`wa` joined with, cut by or intersected with `wb` (Workplanes; how: union, cut, common), its result checked.
    `tol`, a one-item list, holds the tolerance to start from and is given the one that worked."""
    import cadquery as cq

    from .std_cad import CadError

    a, b = _solids(wa), _solids(wb)
    start = tol[0] if tol else 0.0
    va, vb = _mass(a), _mass(b)

    def made(t: float):
        if t:
            return cq.Workplane("XY").newObject([cq.Compound.makeCompound(_bool_solids(a, b, how, t)).clean()])
        return wa.union(wb) if how == "union" else wa.cut(wb) if how == "cut" else wa.intersect(wb)

    if not a or not b or not _box_meets(a, b):
        return made(start)
    try:
        out = made(start)
        vo = _mass(_solids(out))
        e = 1e-6 * (va + vb)
        doubt = (len(a) + len(b) > 2 or vo <= max(va, vb) + e or vo >= va + vb - e) if how == "union" else \
            (vo >= va - e or vo < va - vb - e or vo <= e) if how == "cut" else (vo <= e or vo > min(va, vb) + e)
        off = _off_by(a, b, how, _solids(out), start) if doubt else 0.0
    except CadError:
        raise
    except Exception:
        out, vo, off = None, 0.0, 1.0
    if off <= 1e-3:
        return out
    for t in (1e-4, 1e-3, 1e-2):
        again = made(t)
        if _off_by(a, b, how, _solids(again), t) <= 1e-3:
            if tol is not None:
                tol[0] = t
            return again
    if off <= 0.01 and out is not None:
        return out
    va, vb, vo = _mass(a, True), _mass(b, True), _mass(_solids(out), True) if out is not None else 0.0
    what = {"union": "joining these shapes", "cut": "cutting one shape from the other", "common": "finding what the shapes share"}[how]
    raise CadError("CAD_OPERATION_FAILED", f"{what} went wrong in the CAD kernel: shapes of {va:g} and {vb:g} mm^3 gave {vo:g} mm^3",
                   help=LOST_HELP)


LOST_HELP = "move or turn one of them a little, or let them overlap more: faces that only just touch are what the kernel gets wrong"


def _pattern(shape, copies: list, axis=None):
    """The shape and its copies joined. When none touches another there is nothing to join. Copies placed evenly about
    an axis balance on it, so a ring that does not has lost some of them."""
    import cadquery as cq

    from .std_cad import CadError, volume_props

    first = _solids(shape)

    def apart(wp) -> bool:
        return all(not _box_meets([x], [y]) or x.distance(y) > 1e-3 for x in first for y in _solids(wp))

    near = copies[: (len(copies) + 1) // 2] if axis is not None else copies
    if first and all(apart(c) for c in near):
        solids = first + [s for c in copies for s in _solids(c)]
        return cq.Workplane("XY").newObject([cq.Compound.makeCompound(solids)])

    def joined(t: float):
        tol, out = [t], shape
        for c in copies:
            out = boolean(out, c, "union", tol)
        return out

    def balanced(wp) -> bool:
        got = cq.Compound.makeCompound(_solids(wp))
        ax = cq.Vector(*axis).normalized()
        near = 2e-4 * max(got.BoundingBox().DiagonalLength, 1e-12)

        def off(c) -> float:
            return (c - ax * c.dot(ax)).Length

        return off(cq.Shape.centerOfMass(got)) <= near or off(cq.Vector(volume_props(got).CentreOfMass())) <= near

    out = joined(0.0)
    if axis is None or balanced(out):
        return out
    for t in (1e-3, 1e-2):
        out = joined(t)
        if balanced(out):
            return out
    raise CadError("CAD_OPERATION_FAILED", f"joining the {len(copies) + 1} copies went wrong in the CAD kernel: the result is not the same all the way round",
                   help=LOST_HELP)


def bspline_knots(n: int, degree: int, knots, weights, cad_error) -> tuple:
    """A B-spline's whole knot vector (evenly spaced and clamped when `knots` is None) for n poles, its start and
    end included, after checking the degree, knots and weights fit them."""
    d = degree
    if d < 1:
        raise cad_error("CAD_INVALID", f"a B-spline's degree must be 1 or more, found {d}",
                        help="degree: 3 makes a cubic, the usual choice; degree: 1 joins the poles with lines")
    if n < d + 1:
        raise cad_error("CAD_INVALID", f"a B-spline of degree {d} needs at least {d + 1} poles, its start and to: "
                        f"included; it has {n}", help="give more poles:, or a lower degree:")
    if knots is None:
        ks = tuple([0.0] * (d + 1) + [1.0 * i / (n - d) for i in range(1, n - d)] + [1.0] * (d + 1))
    else:
        ks = tuple(float(k) for k in knots)
    if len(ks) != n + d + 1:
        raise cad_error("CAD_INVALID", f"a B-spline of degree {d} with {n} poles (its start and to: included) takes "
                        f"{n + d + 1} knots; found {len(ks)}", help=BSPLINE_HELP)
    if any(ks[i + 1] < ks[i] for i in range(len(ks) - 1)):
        raise cad_error("CAD_INVALID", "a B-spline's knots must never decrease", help=BSPLINE_HELP)
    if ks[-1] <= ks[0]:
        raise cad_error("CAD_INVALID", "a B-spline's last knot must be greater than its first", help=BSPLINE_HELP)
    if any(ks[i] != ks[0] for i in range(d + 1)) or any(ks[len(ks) - 1 - i] != ks[-1] for i in range(d + 1)):
        raise cad_error("CAD_INVALID", f"a B-spline's first {d + 1} knots must be equal, and so must its last "
                        f"{d + 1}, so that it starts at the outline's last point and ends at to:", help=BSPLINE_HELP)
    inner = ks[d + 1:n]
    i = 0
    while i < len(inner):
        j = i
        while j + 1 < len(inner) and inner[j + 1] == inner[i]:
            j += 1
        if j - i + 1 > d:
            raise cad_error("CAD_INVALID", f"a B-spline's inner knot {inner[i]:g} is repeated {j - i + 1} times, more "
                            f"than its degree ({d})", help="repeat an inner knot at most degree times (that many make "
                                                           "a corner)")
        i = j + 1
    if weights is not None:
        if len(weights) != n:
            raise cad_error("CAD_INVALID", f"a B-spline with {n} poles (its start and to: included) takes {n} weights; "
                            f"found {len(weights)}", help="give one weight for each pole, or leave weights: out")
        if any(w <= 0 for w in weights):
            raise cad_error("CAD_INVALID", "a B-spline's weights must all be more than 0")
    return ks


def bspline_edge(points: list, degree: int, knots: tuple, weights: tuple):
    """The Open CASCADE B-spline curve through `points` (3D, mm) as its poles: an edge."""
    import cadquery as cq
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.Geom import Geom_BSplineCurve
    from OCP.gp import gp_Pnt
    from OCP.TColgp import TColgp_Array1OfPnt
    from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal

    distinct, mults = [], []
    for k in knots:
        if distinct and k == distinct[-1]:
            mults[-1] += 1
        else:
            distinct.append(k)
            mults.append(1)
    poles = TColgp_Array1OfPnt(1, len(points))
    for i, p in enumerate(points, 1):
        poles.SetValue(i, gp_Pnt(*p))
    ks = TColStd_Array1OfReal(1, len(distinct))
    ms = TColStd_Array1OfInteger(1, len(mults))
    for i, (k, m) in enumerate(zip(distinct, mults), 1):
        ks.SetValue(i, k)
        ms.SetValue(i, m)
    if weights:
        ws = TColStd_Array1OfReal(1, len(weights))
        for i, w in enumerate(weights, 1):
            ws.SetValue(i, w)
        curve = Geom_BSplineCurve(poles, ws, ks, ms, degree)
    else:
        curve = Geom_BSplineCurve(poles, ks, ms, degree)
    return cq.Edge(BRepBuilderAPI_MakeEdge(curve).Edge())


def inset_limit(s, hi: float, cq) -> float:
    """The most the outline can be inset (mm), found by halving between 0 and hi, as cad.offset finds it."""
    lo = 0.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _inset_fits(s, mid, cq) else (lo, mid)
    return hi


def fresh_circle(w):
    """The wire, made again already placed when it is one whole circle with a placement of its own: Open CASCADE 7.9
    applies that placement twice when it offsets such a wire, so a circle at x = 15 mm came back at x = 30 mm."""
    import cadquery as cq
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire

    edges = w.Edges()
    if len(edges) != 1 or edges[0].geomType() != "CIRCLE" or edges[0].wrapped.Location().IsIdentity():
        return w
    e = edges[0].wrapped
    first, last = BRep_Tool.Range_s(e)
    curve = BRep_Tool.Curve_s(e, first, last)  # the curve with the edge's placement applied
    fresh = BRepBuilderAPI_MakeEdge(curve, first, last).Edge()
    fresh.Orientation(e.Orientation())
    return cq.Wire(BRepBuilderAPI_MakeWire(fresh).Wire())


def offset_drawn(wp, d: float):
    """A drawn outline offset by d mm with arc joins, where it was drawn (fresh_circle)."""
    wp.ctx.pendingWires = [fresh_circle(w) for w in wp.ctx.pendingWires]
    return wp.offset2D(d, "arc")


def inset_fits(s, d: float, cq) -> bool:
    return _inset_fits(s, d, cq)


def _inset_fits(s, d: float, cq) -> bool:
    """Whether the outline inset by d (mm, d > 0) is still an outline: something is left, and all of it lies at least
    d inside the outline's box (an inset that closes an outline up gives nothing, or a turned-out outline that
    reaches past it)."""
    try:
        drawn = s.draw(cq.Workplane("XY"))
        box = cq.Compound.makeCompound(drawn.vals()).BoundingBox()
        got = offset_drawn(drawn, -d).vals()
    except Exception:
        return False
    if not got:
        return False
    b = cq.Compound.makeCompound(got).BoundingBox()
    tol = 1e-6 * max(1.0, box.xlen, box.ylen)
    return (b.xmin >= box.xmin + d - tol and b.xmax <= box.xmax - d + tol and b.ymin >= box.ymin + d - tol
            and b.ymax <= box.ymax - d + tol and b.xlen > tol and b.ylen > tol)


def edges_cross(pts, what: str) -> str:
    """Why the closed outline through the corners pts (mm) is not a simple outline: two edges that cross or touch,
    and where, or a corner where it turns straight back; "" when it is simple."""
    n = len(pts)
    scale = max([1.0] + [abs(c) for p in pts for c in p])
    eps = 1e-9 * scale * scale
    near = 1e-9 * scale

    def cr(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def on(p, a, b):
        return (min(a[0], b[0]) - near <= p[0] <= max(a[0], b[0]) + near
                and min(a[1], b[1]) - near <= p[1] <= max(a[1], b[1]) + near)

    def pt(p):
        return f"({p[0]:g}, {p[1]:g})"

    for k in range(n):
        a, b, c = pts[k - 1], pts[k], pts[(k + 1) % n]
        if abs(cr(a, b, c)) <= eps and (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]) < 0:
            return f"{what} turns straight back on itself at {pt(b)} mm (corner {k + 1})"
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # the last edge ends where the first starts
            c, d = pts[j], pts[(j + 1) % n]
            d1, d2, d3, d4 = cr(c, d, a), cr(c, d, b), cr(a, b, c), cr(a, b, d)
            hit = None
            if (d1 > eps and d2 < -eps or d1 < -eps and d2 > eps) and (d3 > eps and d4 < -eps or d3 < -eps and d4 > eps):
                t = d1 / (d1 - d2)
                hit = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            elif abs(d1) <= eps and on(a, c, d):
                hit = a
            elif abs(d2) <= eps and on(b, c, d):
                hit = b
            elif abs(d3) <= eps and on(c, a, b):
                hit = c
            elif abs(d4) <= eps and on(d, a, b):
                hit = d
            if hit is not None:
                return (f"{what}'s edges cross: edge {i + 1} ({pt(a)} to {pt(b)} mm) meets edge {j + 1} ({pt(c)} to "
                        f"{pt(d)} mm) at {pt(hit)} mm")
    return ""


CROSS_HELP = "list the corners in order around the outline, so that no two edges cross"


def axis_of(v, cad_error) -> tuple:
    """An axis given as "x", "y" or "z", or as three numbers: its direction (not made unit length)."""
    if isinstance(v, str):
        return {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}[v]
    ax = tuple(float(getattr(c, "n", c)) for c in v)
    if len(ax) != 3 or math.sqrt(sum(c * c for c in ax)) < 1e-12:
        raise cad_error("CAD_INVALID", "the axis has no direction: its three numbers are all zero",
                        help='give a direction such as [1, 1, 0], or "x", "y" or "z"')
    return ax


def ret_type(fn: str) -> T.Type:
    if fn in SEGMENTS:
        return T.OpaqueType("Segment")
    if fn in SKETCH_OPS:
        return T.OpaqueType("Sketch")
    return T.PartType(frozenset())


def plane(name: str, at_mm: float = 0.0, *face):
    """The CadQuery plane for a sketch plane: the sketch's (x, y) mapped as the module says. A face's plane is
    ("face", origin, x direction, normal), each a 3-tuple in mm; a plane given by its frame (cad.on origin:, x:,
    normal:) is ("frame", origin, x, normal), the directions unit vectors."""
    import cadquery as cq

    if name in ("face", "frame"):
        origin, x_dir, normal = at_mm, *face
        return cq.Plane(origin=origin, xDir=x_dir, normal=normal)
    if name == "xy":
        return cq.Plane(origin=(0, 0, at_mm), xDir=(1, 0, 0), normal=(0, 0, 1))
    if name == "xz":
        return cq.Plane(origin=(0, at_mm, 0), xDir=(1, 0, 0), normal=(0, -1, 0))  # y up: Z
    return cq.Plane(origin=(at_mm, 0, 0), xDir=(0, 1, 0), normal=(1, 0, 0))     # x: Y, y: Z


def _mm(q) -> float:
    return q.n * 1000.0


def _dir2(v) -> tuple:
    return (float(getattr(v[0], "n", v[0])), float(getattr(v[1], "n", v[1])))


def _is_length(v) -> bool:
    from . import units
    return getattr(v, "dim", None) == units.dim(L=1)


def _centripetal(pts: list) -> list:
    """Each point's parameter from 0 to 1, spaced by the square root of the distance between points (Onshape's
    interpolated splines)."""
    steps = [math.sqrt(math.dist(p, q)) for p, q in zip(pts, pts[1:])]
    out, run = [0.0], 0.0
    for d in steps:
        run = run + d
        out.append(run / sum(steps))
    out[-1] = 1.0
    return out


def _int(v) -> int:
    return int(round(getattr(v, "n", v)))


def _pt(v) -> tuple:
    return (_mm(v[0]), _mm(v[1]))


def tube_path(pts: list, r, cad_error):
    """The centre line of a tube through `pts` (mm) with bends of radius r: ([("line" | "arc", start, middle, end)],
    its length in mm). Each corner is rounded by an arc tangent to both runs; a straight-through point adds nothing.
    r is one radius, or a list of one per corner (per point but the first and last)."""
    def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
    def add(a, b, k=1.0): return (a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k)
    def norm(a): return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])
    def unit(a): return (a[0] / norm(a), a[1] / norm(a), a[2] / norm(a))

    if len(pts) < 2:
        raise cad_error("CAD_INVALID", "a tube's path needs at least two points")
    for k in range(1, len(pts)):
        if norm(sub(pts[k], pts[k - 1])) < 1e-9:
            raise cad_error("CAD_INVALID", f"points {k} and {k + 1} of the tube's path are the same point")
    radii = list(r) if isinstance(r, (list, tuple)) else [r] * max(0, len(pts) - 2)
    if len(radii) != max(0, len(pts) - 2):
        raise cad_error("CAD_INVALID", f"a tube through {len(pts)} points has {max(0, len(pts) - 2)} corners, but "
                        f"{len(radii)} bends were given", help="give one radius for each point but the first and last")
    # a point the path runs straight through is not a corner: the runs either side are one run
    kept, kept_r = [pts[0]], [0.0]
    for k in range(1, len(pts) - 1):
        d1, d2 = unit(sub(pts[k], kept[-1])), unit(sub(pts[k + 1], pts[k]))
        if d1[0] * d2[0] + d1[1] * d2[1] + d1[2] * d2[2] < 1.0 - 1e-12:
            kept.append(pts[k])
            kept_r.append(radii[k - 1])
    pts = kept + [pts[-1]]
    rs = kept_r + [0.0]
    # how much of each run a corner's bend takes: the tangent length r tan(turn / 2), from the corner along both runs
    turns, takes = [0.0] * len(pts), [0.0] * len(pts)
    for k in range(1, len(pts) - 1):
        d1, d2 = unit(sub(pts[k], pts[k - 1])), unit(sub(pts[k + 1], pts[k]))
        turn = math.acos(max(-1.0, min(1.0, d1[0] * d2[0] + d1[1] * d2[1] + d1[2] * d2[2])))
        if turn > math.pi - 1e-6:
            raise cad_error("CAD_INVALID", f"the tube's path doubles back at point {k + 1}",
                            help="a tube cannot turn straight back on itself: add a point to the side for it to go round")
        turns[k] = turn
        takes[k] = rs[k] * math.tan(turn / 2) if turn > 1e-9 else 0.0
    for k in range(1, len(pts)):
        run_len = norm(sub(pts[k], pts[k - 1]))
        need = takes[k - 1] + takes[k]
        if need > run_len + 1e-9:
            raise cad_error("CAD_INVALID", f"the run from point {k} to point {k + 1} is {run_len:g} mm long, too short "
                            f"for its bends of radius {max(rs[k - 1], rs[k]):g} mm (they need {need:g} mm)",
                            help="move the points apart, or give a smaller bend:")
    edges, length, cur = [], 0.0, pts[0]
    for k in range(1, len(pts)):
        d1 = unit(sub(pts[k], pts[k - 1]))
        if k == len(pts) - 1 or takes[k] == 0.0:
            if k == len(pts) - 1:
                edges.append(("line", cur, None, pts[k]))
                length += norm(sub(pts[k], cur))
            continue  # a point the path runs straight through: the line goes on to the next corner
        d2 = unit(sub(pts[k + 1], pts[k]))
        a, b = add(pts[k], d1, -takes[k]), add(pts[k], d2, takes[k])
        inward = unit(sub(d2, d1))  # from the corner toward the bend's centre
        mid = add(pts[k], inward, rs[k] / math.cos(turns[k] / 2) - rs[k])
        if norm(sub(a, cur)) > 1e-9:
            edges.append(("line", cur, None, a))
            length += norm(sub(a, cur))
        edges.append(("arc", a, mid, b))
        length += rs[k] * turns[k]
        cur = b
    return edges, length


FOIL_STEPS = 40  # points along each side of an airfoil or blade section, cosine-spaced (closer at the edges)


def _half_thickness(t: float, x: float) -> float:
    """NACA 4-digit half-thickness per chord at x (the original equation, with its thin open trailing edge)."""
    return 5.0 * t * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x * x + 0.2843 * x * x * x - 0.1015 * x * x * x * x)


def _naca_camber(m: float, p: float, x: float) -> tuple:
    if m == 0.0:
        return 0.0, 0.0
    if x < p:
        return m / (p * p) * (2.0 * p * x - x * x), 2.0 * m / (p * p) * (p - x)
    return m / ((1.0 - p) * (1.0 - p)) * (1.0 - 2.0 * p + 2.0 * p * x - x * x), 2.0 * m / ((1.0 - p) * (1.0 - p)) * (p - x)


def _arc_camber(h: float, x: float) -> tuple:
    """A circular-arc camber line turning 2h from leading to trailing edge (per chord): its height and slope."""
    if abs(h) < 1e-12:
        return 0.0, 0.0
    r = 1.0 / (2.0 * abs(math.sin(h)))
    s = 1.0 if h > 0 else -1.0
    root = math.sqrt(r * r - (x - 0.5) * (x - 0.5))
    return s * (root - math.sqrt(r * r - 0.25)), -s * (x - 0.5) / root


def foil_unit(t: float, camber, edge: float = 0.0) -> list:
    """The outline round a camber line (per chord): from the trailing edge along the upper side to the leading
    edge and back along the lower side, the thickness laid square to the camber line."""
    n = FOIL_STEPS
    xs = [(1.0 - math.cos(math.pi * float(i) / float(n))) / 2.0 for i in range(n + 1)]
    up, low = [], []
    for x in xs:
        yc, d = camber(x)
        yt = _half_thickness(t, x) + x * edge / 2.0
        k = math.sqrt(1.0 + d * d)
        si, co = d / k, 1.0 / k
        up.append((x - yt * si, yc + yt * co))
        low.append((x + yt * si, yc - yt * co))
    return list(reversed(up)) + low[1:]


def _foil_sketch(kind, pts, sketch_val):
    start, through, to = pts[0], pts[1:-1], pts[-1]

    def draw(wp, start=start, through=through, to=to):
        w = wp.moveTo(*start).spline(list(through) + [to], includeCurrent=True)
        if math.dist(to, start) > 1e-9:
            w = w.lineTo(*start)
        return w.close()

    return _sketch_of(kind, draw, pts, sketch_val)


def airfoil_points(code: str, chord: float, x0: float, y0: float, angle: float, cad_error) -> list:
    if len(code) != 4 or not code.isdigit():
        raise cad_error("CAD_INVALID", f"a NACA airfoil here has four digits, such as \"2412\" or \"0012\"; found \"{code}\"")
    m, p, t = int(code[0]) / 100.0, int(code[1]) / 10.0, int(code[2:]) / 100.0
    if t <= 0.0:
        raise cad_error("CAD_INVALID", f"NACA \"{code}\" has no thickness: its last two digits are the thickness in "
                        "percent of the chord")
    if m > 0.0 and p == 0.0:
        raise cad_error("CAD_INVALID", f"NACA \"{code}\" is cambered but puts the camber's peak at the leading edge",
                        help="the second digit is where the camber peaks, in tenths of the chord: 1 to 9 when the "
                             "first digit is not 0")
    if chord <= 0.0:
        raise cad_error("CAD_INVALID", "an airfoil's chord must be positive")
    c, s = math.cos(angle), math.sin(angle)
    return [(x0 + chord * (u * c - v * s), y0 + chord * (u * s + v * c))
            for u, v in foil_unit(t, lambda x: _naca_camber(m, p, x))]


def blade_points(chord: float, inlet: float, outlet: float, t: float, x0: float, y0: float, cad_error,
                 edge: float = 0.0) -> list:
    if chord <= 0.0:
        raise cad_error("CAD_INVALID", "a blade section's chord must be positive")
    if not (0.0 < t <= 0.4):
        raise cad_error("CAD_INVALID", f"a blade section's thickness is its greatest thickness per chord, more than 0 "
                        f"and at most 0.4; found {t:g}")
    lim = math.radians(89.0) + 1e-12
    if abs(inlet) > lim or abs(outlet) > lim:
        raise cad_error("CAD_INVALID", "a blade section's inlet and outlet angles are measured from +x (the flow's "
                        "direction) and must be within 89 deg of it")
    if edge < 0.0 or edge > t * chord:
        raise cad_error("CAD_INVALID", f"a blade section's trailing edge ({edge:g} mm) must be from 0 to its greatest "
                        f"thickness ({t * chord:g} mm)")
    h = (inlet - outlet) / 2.0
    stagger = (inlet + outlet) / 2.0
    c, s = math.cos(stagger), math.sin(stagger)
    pts = [(chord * ((u - 0.5) * c - v * s), chord * ((u - 0.5) * s + v * c))
           for u, v in foil_unit(t, lambda x: _arc_camber(h, x), edge / chord)]
    cx, cy = polygon_centroid(pts)
    return [(x0 + (px - cx), y0 + (py - cy)) for px, py in pts]


def polygon_centroid(pts: list) -> tuple:
    """The centroid of the polygon through the points (summed in order, as the CAD worker's evaluator sums)."""
    a = sx = sy = 0.0
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
        cross = x1 * y2 - x2 * y1
        a = a + cross
        sx = sx + (x1 + x2) * cross
        sy = sy + (y1 + y2) * cross
    return sx / (3.0 * a), sy / (3.0 * a)


def run(op: str, a: dict, sketch_val, part_val, cad_error):
    import cadquery as cq

    if op == "airfoil":
        pts = airfoil_points(a["naca"], _mm(a["chord"]), _mm(a["x"]) if a.get("x") is not None else 0.0,
                             _mm(a["y"]) if a.get("y") is not None else 0.0,
                             a["angle"].n if a.get("angle") is not None else 0.0, cad_error)
        return _foil_sketch("airfoil", pts, sketch_val)
    if op == "blade_section":
        pts = blade_points(_mm(a["chord"]), a["inlet"].n, a["outlet"].n, float(a["thickness"].n),
                           _mm(a["x"]) if a.get("x") is not None else 0.0,
                           _mm(a["y"]) if a.get("y") is not None else 0.0, cad_error,
                           _mm(a["edge"]) if a.get("edge") is not None else 0.0)
        return _foil_sketch("blade_section", pts, sketch_val)

    if op in SEGMENTS:
        thr = ()
        if op == "arc":
            thr = (_pt(a["through"]),)
        elif op == "spline" and a.get("through"):
            thr = tuple(_pt(p) for p in a["through"])
        tans, exact = (), False
        if op == "spline" and (a.get("start") is not None or a.get("end") is not None):
            if a.get("start") is None or a.get("end") is None:
                raise cad_error("CAD_INVALID", "a spline takes both end directions or neither",
                                help="give start: and end:, e.g. cad.spline([40 mm, 0 mm], start: [0, 1], end: [1, 0])")
            lengths = [_is_length(a[k][0]) for k in ("start", "end")]
            if lengths[0] != lengths[1]:
                raise cad_error("CAD_INVALID", "a spline's start and end are both directions (plain numbers) or both "
                                "derivatives (lengths)", help="e.g. start: [1, 0], end: [0, 1], or start: [40 mm, 0 mm], "
                                "end: [0 mm, 40 mm]")
            exact = lengths[0]
            tans = tuple((_pt if exact else _dir2)(a[k]) for k in ("start", "end"))
            if any(math.hypot(*t) == 0.0 for t in tans):
                raise cad_error("CAD_INVALID", "a spline's start and end directions must not be [0, 0]")
        if op == "bspline":
            poles = tuple(_pt(p) for p in a.get("poles") or [])
            degree = _int(a["degree"]) if a.get("degree") is not None else 3
            plain = lambda v: [float(getattr(x, "n", x)) for x in v]  # noqa: E731
            weights = plain(a["weights"]) if a.get("weights") is not None else None
            knots = bspline_knots(len(poles) + 2, degree, plain(a["knots"]) if a.get("knots") is not None else None,
                                  weights, cad_error)
            return Segment(op, _pt(a["to"]), poles, degree=degree, knots=knots, weights=tuple(weights or ()))
        return Segment(op, _pt(a["to"]), thr, tans, exact)
    if op in ("outline", "path"):
        start = _pt(a["start"])
        segs: list = list(a["segments"])
        what = "an outline" if op == "outline" else "a path"
        if not segs:
            raise cad_error("CAD_INVALID", f"{what} needs at least one segment after its start")
        pts = [start] + [p for s in segs for p in (*s.through, s.to)]
        if segs[0].kind == "tangent":
            raise cad_error("CAD_INVALID", f"{what} cannot start with a tangent arc: there is nothing to be "
                            "tangent to", help="start with cad.line(...) or cad.arc(...)")
        cur = start
        for k, s in enumerate(segs):
            if s.kind == "arc":
                m, e = s.through[0], s.to
                scale = max([1.0] + [abs(c) for q in (cur, m, e) for c in q])
                if abs((m[0] - cur[0]) * (e[1] - cur[1]) - (m[1] - cur[1]) * (e[0] - cur[0])) <= 1e-9 * scale * scale:
                    raise cad_error("CAD_INVALID", f"{what}'s arc {k + 1} from ({cur[0]:g}, {cur[1]:g}) through "
                                    f"({m[0]:g}, {m[1]:g}) to ({e[0]:g}, {e[1]:g}) mm is a straight line, so no circle "
                                    "passes through its points",
                                    help="move through: off the line from the arc's start to to:, or use cad.line")
            cur = s.to
        cur = start
        for s in segs:
            if s.exact and any(math.dist(p, q) == 0.0 for p, q in zip([cur, *s.through], [*s.through, s.to])):
                raise cad_error("CAD_INVALID", "a spline with derivatives at its ends cannot pass a point twice in a row")
            cur = s.to

        def chain(wp, segs=segs, start=start):
            w = wp.moveTo(*start)
            cur = start
            for s in segs:
                if s.kind == "line":
                    w = w.lineTo(*s.to)
                elif s.kind == "arc":
                    w = w.threePointArc(s.through[0], s.to)
                elif s.kind == "tangent":
                    w = w.tangentArcPoint(s.to, relative=False)
                elif s.kind == "bspline":
                    pts3 = [w.plane.toWorldCoords(p).toTuple() for p in [cur, *s.through, s.to]]
                    e = bspline_edge(pts3, s.degree, s.knots, s.weights)
                    w._addPendingEdge(e)
                    w = w.newObject([e])
                else:
                    w = w.spline(list(s.through) + [s.to], tangents=list(s.tangents) or None, includeCurrent=True,
                                 parameters=_centripetal([cur, *s.through, s.to]) if s.exact else None,
                                 scale=not s.exact)
                cur = s.to
            return w

        if op == "path":
            return _sketch_of("path", lambda wp: chain(wp).wire(), pts, sketch_val)

        if all(sg.kind == "line" for sg in segs):
            corners = [start] + [sg.to for sg in segs]
            if math.dist(corners[-1], start) <= 1e-9:
                corners.pop()
            why = edges_cross(corners, "the outline") if len(corners) >= 3 else ""
            if why:
                raise cad_error("CAD_INVALID", why, help=CROSS_HELP)

        def draw(wp, segs=segs, start=start):
            w = chain(wp)
            if math.dist(segs[-1].to, start) > 1e-9:
                w = w.lineTo(*start)
            return w.close()

        return _sketch_of("outline", draw, pts, sketch_val)
    if op == "rounded_rect":
        w, h, r = _mm(a["width"]), _mm(a["height"]), _mm(a["radius"])
        cx = _mm(a["x"]) if a.get("x") is not None else 0.0
        cy = _mm(a["y"]) if a.get("y") is not None else 0.0
        if w <= 0 or h <= 0 or r <= 0:
            raise cad_error("CAD_INVALID", "a rounded rectangle's width, height and radius must be positive")
        if 2 * r >= min(w, h):
            raise cad_error("CAD_INVALID", f"a corner radius of {r:g} mm does not fit a {w:g} x {h:g} mm rectangle",
                            help="the radius must be less than half the shorter side")
        x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
        k = r * (1 - math.sqrt(0.5))

        def draw(wp):
            return (wp.moveTo(x0 + r, y0).lineTo(x1 - r, y0).threePointArc((x1 - k, y0 + k), (x1, y0 + r))
                    .lineTo(x1, y1 - r).threePointArc((x1 - k, y1 - k), (x1 - r, y1))
                    .lineTo(x0 + r, y1).threePointArc((x0 + k, y1 - k), (x0, y1 - r))
                    .lineTo(x0, y0 + r).threePointArc((x0 + k, y0 + k), (x0 + r, y0)).close())

        return _sketch_of("rounded_rect", draw, [(x0, y0), (x1, y1)], sketch_val)
    if op == "offset":
        s = a["sketch"]
        d = _mm(a["distance"])
        if d < 0 and not _inset_fits(s, -d, cq):
            lo, hi = 0.0, -d  # the most it can be inset lies between: found by halving
            for _ in range(40):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if _inset_fits(s, mid, cq) else (lo, mid)
            raise cad_error("CAD_INVALID", f"an inset of {-d:g} mm closes this outline up. It can be inset by less "
                            f"than {hi:.3g} mm", help="an inset that large leaves nothing of the outline: inset it "
                            "less, or draw the smaller outline itself")
        out = sketch_val(s.kind, lambda wp, s=s, d=d: _plain_curves(offset_drawn(s.draw(wp), d), cq), s.x, s.y,
                         s.width, s.height, s.xmin_mm - max(d, 0.0))
        out.plane = getattr(s, "plane", ("xy", 0.0))
        return out
    if op == "round_corners":
        return _round_corners(a["sketch"], _mm(a["radius"]), sketch_val, cad_error, cq)
    if op == "on":
        s = a["sketch"]
        out = sketch_val(s.kind, s.draw, s.x, s.y, s.width, s.height, s.xmin_mm)
        out.plane = _on_plane(a, cad_error)
        return out
    if op == "on_face":
        s = a["sketch"]
        out = sketch_val(s.kind, s.draw, s.x, s.y, s.width, s.height, s.xmin_mm)
        out.plane = _face_plane(a["part"], a["face"], cad_error)
        return out
    if op == "extrude_to":
        s, p = a["sketch"], a["part"]
        try:
            out = p.shape.copyWorkplane(cq.Workplane(plane(*getattr(s, "plane", ("xy", 0.0)))))
            out = s.draw(out).extrude("next")
            solid = out.val()
            if not solid.isValid() or len(solid.Solids()) != 1:
                raise ValueError("the result is not one solid")
        except Exception as err:  # CadQuery: "Couldn't find a face to extrude/cut to"
            raise cad_error("CAD_OPERATION_FAILED", f"extruding up to the part failed ({err})",
                            help="the sketch must face the part: extruded along its plane's normal (+Z for xy, -Y for "
                                 "xz, +X for yz) it has to run into the part") from None
        return part_val(cq.Workplane("XY").newObject([solid]), dict(p.features))
    if op == "loft":
        sks = list(a["sketches"])
        if len(sks) < 2:
            raise cad_error("CAD_INVALID", f"a loft needs at least two sketches, found {len(sks)}")
        wires = [_wire(s, cq) for s in sks]
        try:
            solid = cq.Solid.makeLoft(wires, bool(a.get("ruled", False)))
            if not solid.isValid():
                raise ValueError("invalid solid")
        except Exception as err:  # OCC reports a failed loft in several ways
            raise cad_error("CAD_OPERATION_FAILED", f"the loft through {len(sks)} sketches failed ({err})",
                            help="each sketch must be one closed outline, on its own plane, in order along the loft")
        return part_val(cq.Workplane("XY").newObject([solid]))
    if op == "sweep":
        if (a.get("path") is None) == (a.get("along") is None):
            raise cad_error("CAD_INVALID", "a sweep follows either path: (points a spline runs through) or along: "
                            "(a cad.path), and needs one of them",
                            help="cad.sweep(profile, along: cad.on(cad.path(...), plane: \"xy\"))")
        scale = a["scale"].n if a.get("scale") is not None else None
        inside = _mm(a["inside"]) if a.get("inside") is not None else None
        outside = _mm(a["outside"]) if a.get("outside") is not None else None
        if a.get("along") is not None:
            return _swept_along(a["sketch"], a["along"], part_val, cad_error, cq, scale, inside, outside)
        if scale is not None or inside is not None or outside is not None:
            raise cad_error("CAD_INVALID", "scale:, inside: and outside: go with a sweep along: a cad.path",
                            help="cad.sweep(profile, along: cad.on(cad.path(...), plane: \"xy\"), scale: 0.5)")
        pts = [tuple(_mm(c) for c in p) for p in a["path"]]
        if len(pts) < 2:
            raise cad_error("CAD_INVALID", "a sweep's path needs at least two points")
        vs = [cq.Vector(*p) for p in pts]
        edge = cq.Edge.makeLine(vs[0], vs[1]) if len(vs) == 2 else cq.Edge.makeSpline(vs)
        path = cq.Wire.assembleEdges([edge])
        t = edge.tangentAt(0)
        ref = cq.Vector(0, 0, 1) if abs(t.z) < 0.9 else cq.Vector(1, 0, 0)
        xdir = ref.cross(t).normalized()
        start = cq.Plane(origin=vs[0], xDir=xdir, normal=t)
        prof = a["sketch"].draw(cq.Workplane(start)).val()
        try:
            solid = cq.Solid.sweep(prof, [], path, makeSolid=True, isFrenet=True)
            if not solid.isValid():
                raise ValueError("invalid solid")
        except Exception as err:
            raise cad_error("CAD_OPERATION_FAILED", f"the sweep failed ({err})",
                            help="the path must bend more gently than the sketch is wide")
        return part_val(cq.Workplane("XY").newObject([solid]))
    if op == "tube":
        pts = [tuple(_mm(c) for c in p) for p in a["path"]]
        d = _mm(a["diameter"])
        r = _mm(a["bend"]) if a.get("bend") is not None else 2.0 * d
        if d <= 0:
            raise cad_error("CAD_INVALID", "a tube's diameter must be positive")
        if a.get("bends") is not None:
            try:
                r = [_mm(v) for v in a["bends"]]
            except Exception:
                raise cad_error("CAD_INVALID", "a tube's bends: are lengths, one for each corner, e.g. [6 mm, 7.2 mm]")
        for rr in (r if isinstance(r, list) else [r]):
            if rr < d / 2:
                raise cad_error("CAD_INVALID", f"a bend of radius {rr:g} mm is tighter than the tube allows: a tube "
                                f"{d:g} mm across cannot bend more tightly than {d / 2:g} mm at its centre line",
                                help="give a larger bend:, or a thinner tube")
        edges, _ = tube_path(pts, r, cad_error)
        import cadquery as cq

        made = []
        for kind, pa, pm, pb in edges:
            va, vb = cq.Vector(*pa), cq.Vector(*pb)
            made.append(cq.Edge.makeLine(va, vb) if kind == "line" else cq.Edge.makeThreePointArc(va, cq.Vector(*pm), vb))
        path = cq.Wire.assembleEdges(made)
        t = made[0].tangentAt(0)
        ref = cq.Vector(0, 0, 1) if abs(t.z) < 0.9 else cq.Vector(1, 0, 0)
        start = cq.Plane(origin=cq.Vector(*pts[0]), xDir=ref.cross(t).normalized(), normal=t)
        prof = cq.Workplane(start).circle(d / 2).val()
        try:
            solid = cq.Solid.sweep(prof, [], path, makeSolid=True, isFrenet=True)
            if not solid.isValid():
                raise ValueError("invalid solid")
        except Exception as err:
            raise cad_error("CAD_OPERATION_FAILED", f"the tube could not be made ({err})",
                            help="a path that crosses itself, or runs closer to itself than the tube is wide, has no solid")
        return part_val(cq.Workplane("XY").newObject([solid]))
    if op == "shell":
        p = a["part"]
        th = _mm(a["thickness"])
        if th <= 0:
            raise cad_error("CAD_INVALID", "a shell's wall thickness must be positive")
        side = a.get("open") or "none"
        solid = p.shape.val()
        try:
            if side == "none":
                new = p.shape.shell(-th).val()  # the solid itself on the stack: a closed shell
            else:
                sel = {"+x": ">X", "-x": "<X", "+y": ">Y", "-y": "<Y", "+z": ">Z", "-z": "<Z"}[side]
                new = p.shape.faces(sel).shell(-th).val()
            if not new.isValid() or new.Volume() <= 0:
                raise ValueError("invalid solid")
        except Exception as err:
            # Open CASCADE's shell gives up on some blends (a fillet on a loft): hollow the part instead by
            # cutting out its inward offset, carried out through the open side
            new = _hollow(solid, th, side, cq)
            if new is None:  # nor can it offset the part whole (a loft from a circle to an octagon): face by face
                new = hollow_by_faces(solid, th, side, cq)
            if new is None:
                raise cad_error("CAD_OPERATION_FAILED", f"shelling to a {th:g} mm wall failed ({err})",
                                help="the wall must be thinner than half the part's thinnest section") from None
        if new.Volume() >= solid.Volume() * (1 - 1e-9):
            raise cad_error("CAD_INVALID", f"a {th:g} mm wall leaves no hollow in this part",
                            help="the wall must be thinner than half the part's thinnest section")
        return part_val(cq.Workplane("XY").newObject([new]), dict(p.features))
    if op == "rotate":
        from .std_cad import moved_from, turn_matrix, turned_feature

        p = a["part"]
        ax = axis_of(a["axis"], cad_error)
        o = tuple(_mm(c) for c in a["about"]) if a.get("about") is not None else (0.0, 0.0, 0.0)
        deg = math.degrees(a["angle"].n)
        shape = p.shape.rotate(o, (o[0] + ax[0], o[1] + ax[1], o[2] + ax[2]), deg)
        m = turn_matrix(o, ax, a["angle"].n)

        def turn(tool):
            return tool.rotate(cq.Vector(*o), cq.Vector(o[0] + ax[0], o[1] + ax[1], o[2] + ax[2]), deg)

        out = part_val(shape, {n: turned_feature(f, m, turn) for n, f in p.features.items()})
        out.placed_from = moved_from(p, m, shape)
        return out
    if op == "mirror":
        p = a["part"]
        m = p.shape.mirror(a["plane"].upper())
        keep = a.get("keep")
        if keep is None or keep:
            return part_val(boolean(p.shape, m, "union"), dict(p.features))
        return part_val(m)
    if op == "circular":
        p = a["part"]
        n = _int(a["count"])
        if n < 1:
            raise cad_error("CAD_INVALID", f"a circular pattern needs at least 1 copy, found {n}")
        ax = axis_of(a.get("axis") or "z", cad_error)
        shape = _pattern(p.shape, [p.shape.rotate((0, 0, 0), ax, 360.0 * k / n) for k in range(1, n)], ax) if n > 1 else p.shape
        return part_val(shape, dict(p.features))
    if op == "linear":
        p = a["part"]
        n = _int(a["count"])
        if n < 1:
            raise cad_error("CAD_INVALID", f"a linear pattern needs at least 1 copy, found {n}")
        step = tuple(_mm(c) for c in a["step"])
        shape = _pattern(p.shape, [p.shape.translate((step[0] * k, step[1] * k, step[2] * k)) for k in range(1, n)]) if n > 1 else p.shape
        return part_val(shape, dict(p.features))
    if op == "named":
        import re

        name = a["name"].strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.+-]*", name or "-"):
            raise cad_error("CAD_INVALID", f"'{name}' cannot name a part: use letters, digits, spaces, . _ + -",
                            help="it becomes a file name in SolidWorks and other CAD tools")
        p = a["part"]
        out = part_val(p.shape, dict(p.features), p.material)
        out.title = name
        out.placed_from = p.placed_from
        return out
    if op == "cycloid_disc":
        n, pc, pd, e, w = _int(a["pins"]), _mm(a["pin_circle"]), _mm(a["pin"]), _mm(a["eccentricity"]), _mm(a["width"])
        start, segs, why = cycloid_outline(n, pc / 2, pd / 2, e)
        if why:
            raise cad_error("CAD_INVALID", f"a cycloid disc for {n} pins: {why}")
        shape = _gear_extrude(start, segs, w, cq)
        if a.get("bore") is not None:
            b = _mm(a["bore"])
            if b >= 2 * (pc / 2 - e - pd / 2):
                raise cad_error("CAD_INVALID", f"a {b:g} mm bore is larger than the disc between its lobes")
            shape = shape.cut(cq.Workplane("XY").circle(b / 2).extrude(w + 2).translate((0, 0, -w / 2 - 1)))
        return part_val(shape)
    if op in ("spur_gear", "ring_gear"):
        m, z, w = _mm(a["gear_module"]), _int(a["teeth"]), _mm(a["width"])
        alpha = math.degrees(a["pressure_angle"].n) if a.get("pressure_angle") is not None else 20.0
        x = float(getattr(a["shift"], "n", a["shift"])) if a.get("shift") is not None else 0.0
        what = "a spur gear" if op == "spur_gear" else "a ring gear"
        if z < 6 or m <= 0 or w <= 0:
            raise cad_error("CAD_INVALID", f"{what} needs at least 6 teeth and a positive module and width")
        if not 14.0 <= alpha <= 30.0:
            raise cad_error("CAD_INVALID", f"{what}'s pressure angle is from 14 to 30 deg, not {alpha:g} deg")
        beta = a["helix"].n if a.get("helix") is not None else 0.0
        if not abs(beta) < math.radians(45):
            raise cad_error("CAD_INVALID", f"a helical gear's helix angle is under 45 deg, not {math.degrees(beta):g} deg")
        # ISO 21771's normal system: a helical gear's transverse section is a gear of module m / cos(beta), its
        # pressure angle atan(tan(alpha) / cos(beta)), its shift and tip and root heights the same lengths as the
        # normal module's (cos(beta) = 1 for a spur gear, and the section is the gear's own)
        cb = math.cos(beta)
        mt = m / cb
        at = math.degrees(math.atan(math.tan(math.radians(alpha)) / cb)) if beta != 0 else alpha
        if op == "spur_gear" and beta != 0:
            start, segs, why = gear_outline(mt, z, at, x * cb, (1.0 + x) * cb, (1.25 - x) * cb)
        elif op == "spur_gear":
            start, segs, why = gear_outline(m, z, alpha, x, 1.0 + x, 1.25 - x)
        elif beta != 0:  # a helical ring: its tooth spaces are the external teeth of a helical gear of the same hand
            start, segs, why = gear_outline(mt, z, at, 0.0, 1.25 * cb, 1.0 * cb)
        else:  # the ring's tooth spaces are shaped as an external gear's teeth reaching 1.25 m out and 1 m in
            start, segs, why = gear_outline(m, z, alpha, 0.0, 1.25, 1.0)
        if why:
            raise cad_error("CAD_INVALID", f"{what} of {z} teeth, module {m:g} mm{f', shift {x:g}' if x else ''}: {why}")
        shape = _gear_extrude(start, segs, w, cq) if beta == 0 else _gear_twisted(start, segs, w, mt * z / 2, beta, cq)
        if op == "ring_gear":
            outer = _mm(a["outer"])
            if outer / 2 <= mt * z / 2 + 1.25 * m + 0.5 * m:
                raise cad_error("CAD_INVALID", f"a ring gear's outside ({outer:g} mm) must be beyond its tooth roots "
                                f"({mt * z + 2.5 * m:g} mm) by a wall of at least half a module")
            body = cq.Workplane("XY").circle(outer / 2).extrude(w).translate((0, 0, -w / 2))
            return part_val(body.cut(shape))
        if a.get("bore") is not None:
            b = _mm(a["bore"])
            if b >= 2 * (mt * z / 2 - 1.25 * m):
                raise cad_error("CAD_INVALID", f"a {b:g} mm bore is larger than the gear's root circle")
            shape = shape.cut(cq.Workplane("XY").circle(b / 2).extrude(w + 2).translate((0, 0, -w / 2 - 1)))
        return part_val(shape)
    raise AssertionError(op)


def _hollow(solid, th: float, side: str, cq):
    """The solid less its inward offset by `th` (every wall `th` thick), opened through `side` by carrying the
    offset out past that face; None if the offset cannot be made."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape

    try:
        mk = BRepOffsetAPI_MakeOffsetShape()
        mk.PerformBySimple(solid.wrapped, -th)
        shell = cq.Shape.cast(mk.Shape())
        shells = shell.Shells() if hasattr(shell, "Shells") else []
        inner = cq.Solid.makeSolid(shells[0]) if shells else shell
        if inner.Volume() < 0:
            inner = cq.Solid(inner.wrapped.Reversed())
        taken = inner.Volume()
        if side != "none":
            k = "xyz".index(side[1])
            bb = solid.BoundingBox()
            span = (bb.xlen, bb.ylen, bb.zlen)[k] + 2 * th
            d = [0.0, 0.0, 0.0]
            d[k] = span if side[0] == "+" else -span
            inner = inner.fuse(inner.translate(cq.Vector(*d)))
        out = solid.cut(inner)
        # the cut must take the inner offset out: one solid, no more than the part less it (Open CASCADE's cut can
        # come back valid but in pieces that keep most of the part, as on a loft with a filleted top)
        kept = out.isValid() and len(out.Solids()) == 1 and 0 < out.Volume() <= solid.Volume() - taken + 1e-6 * solid.Volume()
        return out if kept else None
    except Exception:  # OCC's offset fails on shapes it cannot offset; the caller reports it
        return None


def hollow_by_faces(solid, th: float, side: str, cq):
    """The solid less its inside, where Open CASCADE can offset neither the part's walls nor the part whole: each
    face but the open ones is offset inward by th on its own, carried on past its edges until it meets the faces
    next to it; the open faces are carried on as they are. Of the regions all those faces close, the inside is each
    whose points lie inside the part and further than th from every face but the open ones. None when that leaves
    no valid solid."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN

    try:
        sel = {"+x": ">X", "-x": "<X", "+y": ">Y", "-y": "<Y", "+z": ">Z", "-z": "<Z"}.get(side)
        open_faces = cq.Workplane("XY").add(solid).faces(sel).vals() if sel else []
        walls = [f for f in solid.Faces() if not any(f.isSame(o) for o in open_faces)]
        faces = [_offset_carried(f.wrapped, -th) for f in walls] + [_carried_face(o.wrapped) for o in open_faces]
        walls_shape = cq.Compound.makeCompound(walls).wrapped
        part = BRepClass3d_SolidClassifier(solid.wrapped)
        hollow = []
        for c in _cells(faces):
            q = _point_in(c)
            if q is None:
                continue
            part.Perform(q, 1.0e-9)
            if part.State() == TopAbs_IN and _distance(q, walls_shape) > th:
                hollow.append(c)
        if not hollow:
            return None
        taken = sum(cq.Shape.cast(c).Volume() for c in hollow)
        out = solid.cut(_fused(hollow, cq))
        kept = out.isValid() and len(out.Solids()) == 1 and \
            0 < out.Volume() <= solid.Volume() - taken + 1e-6 * solid.Volume()
        return out if kept else None
    except Exception:  # OCC fails on faces it cannot offset or meet; the caller reports it
        return None


def _sharp_vertices(wire, cq, degrees: float = 1.0) -> list:
    """The corners of a closed wire where the outline turns (not where a tangent arc joins smoothly)."""
    edges = wire.Edges()
    out = []
    for v in wire.Vertices():
        p = cq.Vector(v.toTuple())
        ts = []
        for e in edges:
            for u in (0.0, 1.0):
                if (e.positionAt(u) - p).Length < 1e-6:
                    ts.append(e.tangentAt(u).normalized())
        if len(ts) != 2:
            continue
        # smooth where the two edges' tangent lines agree (whichever way each edge runs)
        cos = min(1.0, abs(ts[0].dot(ts[1])))
        if math.degrees(math.acos(cos)) > degrees:
            out.append(v)
    return out


def _plain_curves(wp, cq):
    """An offset outline with each offset curve (the offset of a spline) made a B-spline, its lines and arcs kept.

    Open CASCADE offsets a spline as an offset curve, and a solid with a face swept from one (a revolve of it) is
    valid but does not come back from STEP: the reader gives an open shell. Converted, the solid is the same to the
    last cubic millimetre and reads back whole."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire, BRepBuilderAPI_NurbsConvert
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.GeomAbs import GeomAbs_OffsetCurve
    from OCP.TopoDS import TopoDS

    out = []
    changed = False
    for w in wp.ctx.pendingWires:
        mw = BRepBuilderAPI_MakeWire()
        ex = BRepTools_WireExplorer(w.wrapped)
        while ex.More():
            e = ex.Current()
            if BRepAdaptor_Curve(e).GetType() == GeomAbs_OffsetCurve:
                e = TopoDS.Edge_s(BRepBuilderAPI_NurbsConvert(e, True).Shape())
                changed = True
            mw.Add(e)
            ex.Next()
        out.append(cq.Wire(mw.Wire()) if mw.IsDone() else w)
    if not changed:
        return wp
    wp.ctx.pendingWires = out
    return wp.newObject(out)


def _round_corners(s, r: float, sketch_val, cad_error, cq):
    """A sketch with every sharp corner rounded to radius r (a sketch fillet), drawn in the sketch's own plane."""
    if r <= 0:
        raise cad_error("CAD_INVALID", "a corner radius must be positive")
    base = s.draw(cq.Workplane("XY")).val()
    if not isinstance(base, cq.Wire):
        raise cad_error("CAD_INVALID", "only a single closed outline can have its corners rounded")
    corners = _sharp_vertices(base, cq)
    if not corners:
        raise cad_error("CAD_INVALID", f"this {s.kind} has no sharp corners to round",
                        help="a circle or an outline already smooth all round needs no corner radius")
    try:
        face = cq.Face.makeFromWires(base).fillet2D(r, corners)
        wire = face.outerWire()
        if not face.isValid() or face.Area() <= 0:
            raise ValueError("invalid face")
    except Exception as err:  # OCC refuses a radius bigger than the sides next to a corner
        raise cad_error("CAD_OPERATION_FAILED", f"rounding {len(corners)} corner(s) to {r:g} mm failed ({err})",
                        help="the radius must be smaller than the sides on either side of every corner")

    def draw(wp, wire=wire):
        return wp.newObject([wire.transformShape(wp.plane.rG)]).toPending()

    out = sketch_val(s.kind, draw, s.x, s.y, s.width, s.height, s.xmin_mm)
    out.plane = getattr(s, "plane", ("xy", 0.0))
    return out


def _on_plane(a: dict, cad_error) -> tuple:
    """cad.on's plane: (name, at mm) for a main plane, or ("frame", origin, x, normal) for one given by its frame."""
    frame = [k for k in ("origin", "x", "normal") if a.get(k) is not None]
    named = a.get("plane") is not None
    if named and frame:
        raise cad_error("CAD_INVALID", "cad.on takes either plane: or origin:, x: and normal:, not both",
                        help='plane: "xy" with at: for a main plane; origin:, x: and normal: for any other plane')
    if named:
        return (a["plane"], _mm(a["at"]) if a.get("at") is not None else 0.0)
    if len(frame) != 3:
        missing = ", ".join(k + ":" for k in ("origin", "x", "normal") if k not in frame)
        raise cad_error("CAD_INVALID", "cad.on needs plane:, or all of origin:, x: and normal: (missing " + missing + ")",
                        help='e.g. cad.on(s, plane: "xy", at: 5 mm), or cad.on(s, origin: [0 mm, 0 mm, 5 mm], '
                             "x: [1, 0, 0], normal: [0, 0, 1])")
    if a.get("at") is not None:
        raise cad_error("CAD_INVALID", "at: goes with plane:; a plane given by origin: is already in place",
                        help="move the origin along the normal instead")
    origin = tuple(_mm(c) for c in a["origin"])
    x_dir, normal = (frame_direction(a[k], k, cad_error) for k in ("x", "normal"))
    dot = sum(p * q for p, q in zip(x_dir, normal))
    if abs(dot) > 1e-9:
        raise cad_error("CAD_INVALID", "cad.on's x: must lie in the plane, square to its normal:",
                        help="e.g. normal: [0, 0, 1] with x: [1, 0, 0]; for a plane tilted about x, normal: [0, -sin a, "
                             "cos a] with x: [1, 0, 0]")
    return ("frame", origin, x_dir, normal)


def frame_direction(v, name: str, cad_error) -> tuple:
    """A direction of cad.on's frame as a unit vector; a zero vector has none."""
    d = [float(getattr(c, "n", c)) for c in v]
    size = math.sqrt(sum(c * c for c in d))
    if size == 0.0:
        raise cad_error("CAD_INVALID", f"cad.on's {name}: is [0, 0, 0], which has no direction",
                        help="give a direction, e.g. [0, 0, 1]")
    return tuple(c / size for c in d)


def _wire(s, cq):
    return s.draw(cq.Workplane(plane(*getattr(s, "plane", ("xy", 0.0))))).val()


def thin_wall(path_s, h: float, left: float, right: float, cad_error, cq):
    """cad.extrude(path, height:, left:, right:): a wall of even thickness along an open path, as Onshape's thin
    extrude and its thicken of an extruded surface make one. The path's wire is swept up its plane's normal by h
    into a surface; the surface is moved `right` towards the path's right (seen from the side the normal points
    to) and thickened by left + right towards its left, its faces offset exactly (Open CASCADE's offset)."""
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Skin
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.GeomAbs import GeomAbs_Intersection
    from OCP.gp import gp_Vec

    if left < 0 or right < 0 or left + right <= 0:
        raise cad_error("CAD_INVALID", "a wall's left: and right: are not negative, and one of them is more than 0",
                        help="cad.extrude(path, height: 20 mm, left: 2 mm)")
    pl = plane(*getattr(path_s, "plane", ("xy", 0.0)))
    wire = _wire(path_s, cq)
    n = pl.zDir
    sheet = BRepPrimAPI_MakePrism(wire.wrapped, gp_Vec(n.x * h, n.y * h, n.z * h)).Shape()
    e0 = wire.Edges()[0]
    at = e0.positionAt(0.0) + n * (h / 2)
    probe = cq.Vertex.makeVertex(at.x, at.y, at.z)
    face = min(cq.Shape.cast(sheet).Faces(), key=lambda f: f.distance(probe))
    # +1 when the surface's faces face the path's left (n x the path's direction), else -1
    sign = 1.0 if face.normalAt(at).dot(n.cross(e0.tangentAt(0.0))) > 0 else -1.0
    why = "the offset failed"
    try:  # the kernel signals an offset it cannot make with an exception, or by not being done
        if right > 0:
            moved = BRepOffsetAPI_MakeOffsetShape()
            moved.PerformByJoin(sheet, -sign * right, 1.0e-7, BRepOffset_Skin, False, False, GeomAbs_Intersection)
            sheet = moved.Shape() if moved.IsDone() else None
        if sheet is not None:
            mk = BRepOffset_MakeOffset()
            mk.Initialize(sheet, sign * (left + right), 1.0e-7, BRepOffset_Skin, False, False, GeomAbs_Intersection, True)
            mk.MakeOffsetShape()
            solids = cq.Shape.cast(mk.Shape()).Solids() if mk.IsDone() else None
            if solids is not None:
                if len(solids) == 1 and solids[0].isValid() and solids[0].Volume() > 0:
                    return solids[0]
                why = "the result is not one solid"
    except Exception:
        pass
    raise cad_error("CAD_OPERATION_FAILED", f"the wall along the path failed ({why})",
                    help="the path must bend more gently than the wall is thick")


def _swept_along(prof_s, path_s, part_val, cad_error, cq, scale=None, inside=None, outside=None):
    """cad.sweep(profile, along: path): the profile, where cad.on put it, swept along the path's wire as Onshape and
    SolidWorks sweep a sketch along a sketched path: the profile kept where it is (not moved to the path's start), its
    turn following the path (corrected Frenet), each sharp corner of the path mitred (or, where a mitre fails, rounded,
    as Onshape does, or else the profile carried round as it is), and the ends capped: one solid. With scale: the
    profile grows or shrinks evenly along the path's parameter to that size at its end (1 at the profile). With
    inside: or outside: it is a thin sweep (sweep_wall)."""
    if path_s.kind != "path":
        raise cad_error("CAD_INVALID", "a sweep's along: is a cad.path (an open chain of lines, arcs and splines)",
                        help="cad.sweep(profile, along: cad.on(cad.path(start: [0 mm, 0 mm], segments: [...]), "
                             "plane: \"xy\"))")
    if scale is not None and scale <= 0:
        raise cad_error("CAD_INVALID", f"a sweep's scale: is more than 0, not {scale:g}",
                        help="scale: 0.5 makes the profile half its size at the path's end")
    thin = inside is not None or outside is not None
    t_in, t_out = inside or 0.0, outside or 0.0
    if thin and (t_in < 0 or t_out < 0 or t_in + t_out <= 0):
        raise cad_error("CAD_INVALID", "a thin sweep's inside: and outside: are not negative, and one of them is more "
                        "than 0", help="cad.sweep(profile, along: path, inside: 1 mm, outside: 1 mm)")
    ring, path = _wire(prof_s, cq), _wire(path_s, cq)
    if scale is not None and len(path.Edges()) != 1:
        raise cad_error("CAD_INVALID", f"a sweep with scale: follows a path of one segment, not {len(path.Edges())}",
                        help="draw the path as one cad.spline, or sweep each segment on its own")
    last = None
    for corner in ("right", "round", "transformed"):
        try:
            if thin:
                solid = sweep_wall(ring, path, corner, scale, t_in, t_out, cq)
            elif scale is None:
                solid = cq.Solid.sweep(ring, [], path, True, False, None, corner)
            else:
                solid = cq.Shape.cast(_pipe(ring, path, corner, scale, True))
            if solid is not None and solid.isValid() and solid.Volume() > 0:
                return part_val(cq.Workplane("XY").newObject([solid]))
            last = "the result is not a valid solid"
        except Exception as err:  # the kernel signals a sweep it cannot make with an exception
            last = str(err) or type(err).__name__
    raise cad_error("CAD_OPERATION_FAILED", f"the sweep along the path failed ({last})",
                    help="the path must bend more gently than the profile is wide, and the profile should cross the "
                         "path's start")


_CORNERS = {"right": "BRepBuilderAPI_RightCorner", "round": "BRepBuilderAPI_RoundCorner",
            "transformed": "BRepBuilderAPI_Transformed"}


def _pipe(ring, path, corner: str, scale, solid: bool):
    """Open CASCADE's pipe shell of the profile's wire along the path's (corrected Frenet, the profile kept where
    it is), scaled evenly along the path's one edge from 1 at its start to `scale` at its end when scale is given:
    the solid with its ends capped, or the swept faces alone."""
    import OCP.BRepBuilderAPI as bb
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell
    from OCP.Law import Law_Linear

    mk = BRepOffsetAPI_MakePipeShell(path.wrapped)
    mk.SetMode(False)
    mk.SetTransitionMode(getattr(bb.BRepBuilderAPI_TransitionMode, _CORNERS[corner]))
    if scale is None:
        mk.Add(ring.wrapped, False, False)
    else:
        e = path.Edges()[0]
        law = Law_Linear()
        law.Set(e._bounds()[0], 1.0, e._bounds()[1], float(scale))
        mk.SetLaw(ring.wrapped, law, False, False)
    mk.Build()
    if not mk.IsDone():
        raise ValueError("the pipe could not be made")
    if solid:
        mk.MakeSolid()
    return mk.Shape()


def continued_bspline(s, d0: float, d1: float, along_u: bool = False):
    """The B-spline surface s carried on past its v ends (its u ends when along_u) by d0 before its first parameter
    and d1 after its last: each end span is continued as the same polynomial (rational) patch, by de Casteljau's
    construction in homogeneous coordinates, so the surface is unchanged where it was and stays as smooth (and as
    closed round a seam) as it was. Open CASCADE's own extension sets each row's length on its own and so opens a
    seam; an offset of the surface then has a gap."""
    from OCP.Geom import Geom_BSplineSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal, TColStd_Array2OfReal
    from OCP.gp import gp_Pnt

    w = s.Copy()  # OCP hands the copy back as the B-spline it is
    if along_u:
        w.ExchangeUV()
    q, nk = w.VDegree(), w.NbVKnots()
    keep = [w.VMultiplicity(j) for j in range(1, nk + 1)]
    if nk > 2:  # each end span a Bezier patch of its own
        w.IncreaseVMultiplicity(2, q)
        w.IncreaseVMultiplicity(w.NbVKnots() - 1, q)
    nu, nv = w.NbUPoles(), w.NbVPoles()
    vk = [w.VKnot(j) for j in range(1, w.NbVKnots() + 1)]
    vm = [w.VMultiplicity(j) for j in range(1, w.NbVKnots() + 1)]

    def left(pts, t):  # the first polygon of de Casteljau's at t (past the patch when t > 1)
        cur, out = list(pts), [pts[0]]
        while len(cur) > 1:
            cur = [tuple(x + t * (y - x) for x, y in zip(a, b)) for a, b in zip(cur, cur[1:])]
            out.append(cur[0])
        return out

    rows = []
    for i in range(1, nu + 1):
        h = []
        for j in range(1, nv + 1):
            p, wt = w.Pole(i, j), w.Weight(i, j)
            h.append((p.X() * wt, p.Y() * wt, p.Z() * wt, wt))
        if d1 > 0:
            h[nv - q - 1:] = left(h[nv - q - 1:], (vk[-1] + d1 - vk[-2]) / (vk[-1] - vk[-2]))
        if d0 > 0:  # one span only: it already runs on by d1
            span = vk[1] - vk[0] + (d1 if len(vk) == 2 else 0.0)
            h[:q + 1] = list(reversed(left(list(reversed(h[:q + 1])), (span + d0) / span)))
        rows.append(h)
    vk[0] -= d0
    vk[-1] += d1
    poles, wts = TColgp_Array2OfPnt(1, nu, 1, nv), TColStd_Array2OfReal(1, nu, 1, nv)
    for i, h in enumerate(rows, 1):
        for j, (x, y, z, wt) in enumerate(h, 1):
            poles.SetValue(i, j, gp_Pnt(x / wt, y / wt, z / wt))
            wts.SetValue(i, j, wt)
    uk, um = TColStd_Array1OfReal(1, w.NbUKnots()), TColStd_Array1OfInteger(1, w.NbUKnots())
    for i in range(1, w.NbUKnots() + 1):
        uk.SetValue(i, w.UKnot(i))
        um.SetValue(i, w.UMultiplicity(i))
    vka, vma = TColStd_Array1OfReal(1, len(vk)), TColStd_Array1OfInteger(1, len(vk))
    for j in range(len(vk)):
        vka.SetValue(j + 1, vk[j])
        vma.SetValue(j + 1, vm[j])
    out = Geom_BSplineSurface(poles, wts, uk, vka, um, vma, w.UDegree(), q, w.IsUPeriodic(), False)
    if nk > 2:  # the end knots back to what they were: exact, as the surface did not change
        out.RemoveVKnot(out.NbVKnots() - 1, keep[-2], 1.0e-9)
        out.RemoveVKnot(2, keep[1], 1.0e-9)
    if along_u:
        out.ExchangeUV()
    return out


EXTEND = 0.1  # how far a face is carried on past its edges to meet the faces next to it, of its parameters' range


def _carried_face(f):
    """The face's surface as a face carried on past its edges by EXTEND of each parameter's range (not round a
    closed direction), for offsetting and meeting the faces next to it; a flat face as a square plane face, and a
    cylinder or cone as itself (Open CASCADE measures those exactly, and their offsets, where it measures an offset
    of a B-spline a few parts in 1e4 out)."""
    import math

    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepTools import BRepTools
    from OCP.GeomAdaptor import GeomAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.GeomConvert import GeomConvert

    surf = BRep_Tool.Surface_s(f)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
    kind = GeomAdaptor_Surface(surf).GetType()
    if kind == GeomAbs_Plane:
        du, dv = (u1 - u0) * EXTEND + (v1 - v0) * EXTEND, (u1 - u0) * EXTEND + (v1 - v0) * EXTEND
        face = BRepBuilderAPI_MakeFace(surf, u0 - du, u1 + du, v0 - dv, v1 + dv, 1.0e-7).Face()
    elif kind in (GeomAbs_Cylinder, GeomAbs_Cone):  # round the axis whole when the face goes all the way round
        du, dv = (u1 - u0) * EXTEND, (v1 - v0) * EXTEND
        whole = (u1 - u0) * (1 + 2 * EXTEND) >= 2 * math.pi - 1.0e-9
        ua, ub = (u0, u0 + 2 * math.pi) if whole else (u0 - du, u1 + du)
        face = BRepBuilderAPI_MakeFace(surf, ua, ub, v0 - dv, v1 + dv, 1.0e-7).Face()
    else:
        bs = GeomConvert.SurfaceToBSplineSurface_s(surf)
        if not bs.IsUPeriodic() and not bs.IsUClosed():
            r = bs.UKnot(bs.NbUKnots()) - bs.UKnot(1)
            bs = continued_bspline(bs, r * EXTEND, r * EXTEND, along_u=True)
        if not bs.IsVPeriodic() and not bs.IsVClosed():
            r = bs.VKnot(bs.NbVKnots()) - bs.VKnot(1)
            bs = continued_bspline(bs, r * EXTEND, r * EXTEND)
        face = BRepBuilderAPI_MakeFace(bs, 1.0e-7).Face()
    if f.Orientation() != face.Orientation():
        face.Reverse()
    return face


def _offset_carried(f, d: float):
    """The face carried on past its edges (_carried_face) and offset by d along its outward normal."""
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    face = _carried_face(f)
    if d == 0:
        return face
    mk = BRepOffsetAPI_MakeOffsetShape()
    mk.PerformBySimple(face, d)
    if not mk.IsDone():
        raise ValueError("a face could not be offset")
    ex = TopExp_Explorer(mk.Shape(), TopAbs_FACE)
    return TopoDS.Face_s(ex.Current())


def _cells(faces: list) -> list:
    """The closed regions the faces divide space into, as solids: the faces split where they meet (Open CASCADE's
    general fuse), then every closed shell of the pieces, each piece taken both ways round, made a solid (its solid
    builder, as its volume maker runs it). A region with no end (the space outside) has a negative volume and is
    left out."""
    from OCP.BOPAlgo import BOPAlgo_BuilderSolid
    from OCP.BRepAlgoAPI import BRepAlgoAPI_BuilderAlgo
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE, TopAbs_FORWARD, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopTools import TopTools_ListOfShape

    args = TopTools_ListOfShape()
    for f in faces:
        args.Append(f)
    gf = BRepAlgoAPI_BuilderAlgo()
    gf.SetArguments(args)
    gf.Build()
    if not gf.IsDone():
        return []
    pieces = TopTools_ListOfShape()
    ex = TopExp_Explorer(gf.Shape(), TopAbs_FACE)
    while ex.More():
        for way in (TopAbs_FORWARD, TopAbs_REVERSED):
            pieces.Append(ex.Current().Oriented(way))
        ex.Next()
    bs = BOPAlgo_BuilderSolid()
    bs.SetShapes(pieces)
    bs.Perform()
    out = []
    for c in bs.Areas():
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(c, props)
        if props.Mass() > 0:
            out.append(c)
    return out


def _point_in(solid):
    """A point inside the solid: a little way in from the middle of one of its faces."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_FACE, TopAbs_IN
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt, gp_Vec

    ex = TopExp_Explorer(solid, TopAbs_FACE)
    cl = BRepClass3d_SolidClassifier(solid)
    while ex.More():
        f = TopoDS.Face_s(ex.Current())
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
        g = BRepGProp_Face(f)
        p, n = gp_Pnt(), gp_Vec()
        g.Normal((u0 + u1) / 2, (v0 + v1) / 2, p, n)  # outward for the solid
        if n.Magnitude() > 0:
            n.Normalize()
            for step in (1.0e-2, 1.0e-3, 1.0e-4):
                q = gp_Pnt(p.X() - n.X() * step, p.Y() - n.Y() * step, p.Z() - n.Z() * step)
                cl.Perform(q, 1.0e-9)
                if cl.State() == TopAbs_IN:
                    return q
        ex.Next()
    return None


def _distance(p, shape) -> float:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    d = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(p).Vertex(), shape)
    return d.Value() if d.IsDone() else float("inf")


def _fused(solids: list, cq):
    out = cq.Shape.cast(solids[0])
    for s in solids[1:]:
        out = out.fuse(cq.Shape.cast(s))
    return out


def sweep_wall(ring, path, corner: str, scale, t_in: float, t_out: float, cq):
    """A thin sweep, as Onshape makes one: the profile's outline swept along the path into faces (scaled when scale
    is given), each face offset square to itself by t_out outward and t_in inward, carried on past its edges until
    the offsets meet, and cut off flat on the planes of the sweep's two end outlines. Of the regions those faces close,
    the wall is each whose points lie no further from the swept faces than the side they are on allows."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.BRep import BRep_Tool
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepTools import BRepTools
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt, gp_Vec

    mid = _pipe(ring, path, corner, scale, False)
    full = cq.Shape.cast(_pipe(ring, path, corner, scale, True))  # tells the inside of the swept outline
    inside = BRepClass3d_SolidClassifier(full.wrapped)
    size = full.BoundingBox().DiagonalLength
    faces = []
    ex = TopExp_Explorer(mid, TopAbs_FACE)
    while ex.More():
        f = TopoDS.Face_s(ex.Current())
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
        p, n = gp_Pnt(), gp_Vec()
        BRepGProp_Face(f).Normal((u0 + u1) / 2, (v0 + v1) / 2, p, n)
        n.Normalize()
        step = 1.0e-3 * size
        inside.Perform(gp_Pnt(p.X() + n.X() * step, p.Y() + n.Y() * step, p.Z() + n.Z() * step), 1.0e-9)
        out = inside.State() != TopAbs_IN  # the face's normal points out of the swept outline
        for d in sorted({t_out if out else t_in, -(t_in if out else t_out)}):
            faces.append(_offset_carried(f, d))
        ex.Next()
    bounds = ShapeAnalysis_FreeBounds(mid, False, True, False).GetClosedWires()
    wx = TopExp_Explorer(bounds, TopAbs_WIRE)
    while wx.More():  # each end of the sweep: the plane its outline lies on
        mk = BRepBuilderAPI_MakeFace(TopoDS.Wire_s(wx.Current()), True)
        if not mk.IsDone():
            raise ValueError("an end of the sweep is not flat")
        pl = BRep_Tool.Surface_s(mk.Face())
        faces.append(BRepBuilderAPI_MakeFace(pl, -2 * size, 2 * size, -2 * size, 2 * size, 1.0e-7).Face())
        wx.Next()
    wall = []
    for c in _cells(faces):
        q = _point_in(c)
        if q is None:
            continue
        inside.Perform(q, 1.0e-9)
        if _distance(q, mid) <= (t_in if inside.State() == TopAbs_IN else t_out):
            wall.append(c)
    if not wall:
        raise ValueError("the offset faces close no wall")
    return _fused(wall, cq)


# the sketch's x direction on a face facing each way, so that seen from outside the face x runs to the right and y
# up: on a side face y is Z (the -y face is cad.on's "xz"); on +z, x is X and y is Y; on -z, x is X and y is -Y
_FACE_X = {"+x": (0, 1, 0), "-x": (0, -1, 0), "+y": (-1, 0, 0), "-y": (1, 0, 0), "+z": (1, 0, 0), "-z": (1, 0, 0)}


def _face_plane(part, face: str, cad_error) -> tuple:
    """("face", origin, x, normal) for the part's outermost flat face facing `face`: its plane, the origin the global
    origin's foot on it, so the sketch keeps the global coordinates of that plane."""
    if face not in _FACE_X:
        raise cad_error("CAD_INVALID", f"a sketch goes on a face facing +x, -x, +y, -y, +z or -z, not {face!r}")
    axis = "xyz".index(face[1])
    sign = 1.0 if face[0] == "+" else -1.0
    normal = tuple(sign if i == axis else 0.0 for i in range(3))
    best = None
    for f in part.shape.val().Faces():
        if f.geomType() != "PLANE":
            continue
        n = f.normalAt(f.Center()).toTuple()
        if sum(a * b for a, b in zip(n, normal)) < 1 - 1e-9:
            continue
        d = f.Center().toTuple()[axis] * sign
        if best is None or d > best:
            best = d
    if best is None:
        raise cad_error("CAD_INVALID", f"the part has no flat face facing {face}",
                        help="a sketch goes on a flat face square to an axis; for another plane use cad.on")
    origin = tuple(best * sign if i == axis else 0.0 for i in range(3))
    return ("face", origin, _FACE_X[face], normal)


def _sketch_of(kind, draw, pts, sketch_val):
    from .evaluator import Q
    from . import units

    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    L = units.dim(L=1)

    def q(v):
        return Q(v / 1000.0, L)

    return sketch_val(kind, draw, q((min(xs) + max(xs)) / 2), q((min(ys) + max(ys)) / 2), q(max(xs) - min(xs)),
                      q(max(ys) - min(ys)), min(xs))


GEAR_FLANK_POINTS = 12  # spline points a flank above the start: the involute followed to about 1e-5 of a module


def gear_outline(m: float, z: int, alpha_deg: float, x: float, add: float, ded: float) -> tuple:
    """An involute gear's outline as (start, segments, why-not): segments ("line", to), ("arc", to, through) and
    ("spline", [points..., to]), counter-clockwise, each tooth a radial line from the root up to the base circle
    (where the root is inside it), the involute flank as a spline, the tip arc, the other flank, and the root arc to
    the next tooth. add and ded: the tip's and root's distance from the pitch circle, in modules. The tooth's half
    angle at radius rr is pi / (2 z) + 2 x tan(alpha) / z + inv(alpha) - inv(acos(rb / rr)) (ISO 21771). The
    compiler written in Da Ponte draws it the same way (cad.dp gear_outline)."""
    a = math.radians(alpha_deg)
    inv = lambda t: math.tan(t) - t  # noqa: E731
    r = m * z / 2
    rb = r * math.cos(a)
    ra = r + add * m
    rf = r - ded * m
    r0 = max(rb, rf)
    half = math.pi / (2 * z) + 2 * x * math.tan(a) / z + inv(a)

    def psi(rr):
        return half - inv(math.acos(min(1.0, rb / rr)))

    if psi(ra) <= 0:
        return None, None, "the teeth come to a point before the tip circle: shift it less"
    if psi(r0) >= math.pi / z:
        return None, None, "the teeth meet at the root: shift it less"
    if rf <= 0:
        return None, None, "the root circle is at the centre: give it more teeth"
    radii = [r0 + (ra - r0) * i / GEAR_FLANK_POINTS for i in range(GEAR_FLANK_POINTS + 1)]
    step = 2 * math.pi / z
    start = _polar(rf, -psi(r0))
    segs = []
    for k in range(z):
        c = step * k
        if rf < r0:
            segs.append(("line", _polar(r0, c - psi(r0))))
        segs.append(("spline", [_polar(rr, c - psi(rr)) for rr in radii[1:]]))
        segs.append(("arc", _polar(ra, c + psi(ra)), _polar(ra, c)))
        segs.append(("spline", [_polar(rr, c + psi(rr)) for rr in reversed(radii[:-1])]))
        if rf < r0:
            segs.append(("line", _polar(rf, c + psi(r0))))
        to = start if k == z - 1 else _polar(rf, c + step - psi(r0))
        segs.append(("arc", to, _polar(rf, c + step / 2)))
    return start, segs, None


CYCLOID_LOBE_POINTS = 48  # spline points a lobe


def cycloid_point(r: float, rr: float, e: float, n: int, f: float) -> tuple:
    """A cycloidal drive's disc profile at parameter f (Shin and Kwon), in the disc's own frame (mm); n pins on a
    circle of radius r, of radius rr, the eccentricity e. std.gear's cycloidal() draws the same curve."""
    s = (1 - n) * f
    psi = math.atan2(math.sin(s), r / (e * n) - math.cos(s))
    return (r * math.cos(f) - rr * math.cos(f + psi) - e * math.cos(n * f),
            -r * math.sin(f) + rr * math.sin(f + psi) + e * math.sin(n * f))


def cycloid_outline(n: int, r: float, rr: float, e: float) -> tuple:
    """The disc's outline as (start, segments, why-not): one spline a lobe, from lobe tip to lobe tip (where the
    profile curves gently), each through CYCLOID_LOBE_POINTS points. The compiler written in Da Ponte draws the same."""
    if n < 6 or r <= 0 or rr <= 0 or e <= 0:
        return None, None, "it needs at least 6 pins, and a positive pin circle, pin and eccentricity"
    if e * n / r >= 1:
        return None, None, (f"the eccentricity is too large: e pins / R = {e * n / r:.3g}, 1 or more, so the lobes "
                            "come to cusps")
    lobes = n - 1
    total = lobes * CYCLOID_LOBE_POINTS
    tip = math.pi / lobes  # the lobe tips are where (n - 1) f is an odd multiple of pi
    pts = [cycloid_point(r, rr, e, n, tip + 2 * math.pi * i / total) for i in range(total)]
    h = 1e-5
    for i in range(total):  # undercut: the profile running back against the pin centres' path
        f = tip + 2 * math.pi * i / total
        a, b = cycloid_point(r, rr, e, n, f - h), cycloid_point(r, rr, e, n, f + h)
        tx, ty = -r * math.sin(f) + e * n * math.sin(n * f), -r * math.cos(f) + e * n * math.cos(n * f)
        if (b[0] - a[0]) * tx + (b[1] - a[1]) * ty <= 0:
            return None, None, (f"the profile loops back on itself (undercut): {2 * rr:g} mm pins are too large for "
                                "this eccentricity")
    start = pts[0]
    segs = []
    for k in range(lobes):
        chunk = pts[k * CYCLOID_LOBE_POINTS + 1:(k + 1) * CYCLOID_LOBE_POINTS] + [pts[((k + 1) * CYCLOID_LOBE_POINTS) % total]]
        segs.append(("spline", chunk))
    return start, segs, None


def helix_sections(w: float, r: float, beta: float) -> list:
    """The heights and turns of a helical gear's sections, w wide with its pitch circle of radius r: the turn at
    height z is z tan(beta) / r (the pitch helix), at most HELIX_STEP between sections, so a loft through them
    follows the helicoid within a micrometre."""
    twist = abs(w * math.tan(beta) / r)
    n = max(2, math.ceil(twist / HELIX_STEP) + 1)
    return [(-w / 2 + w * k / (n - 1), (-w / 2 + w * k / (n - 1)) * math.tan(beta) / r) for k in range(n)]


HELIX_STEP = 0.05  # rad between a helical gear's sections


def _gear_twisted(start, segs, w: float, r: float, beta: float, cq):
    """A helical gear: a smooth loft through the transverse outline at each section's height, turned with the
    helix (as cad.loft lofts)."""
    wires = []
    for z, turn in helix_sections(w, r, beta):
        pl = cq.Plane(origin=(0, 0, z), xDir=(math.cos(turn), math.sin(turn), 0), normal=(0, 0, 1))
        wp = cq.Workplane(pl).moveTo(*start)
        for s in segs:
            if s[0] == "line":
                wp = wp.lineTo(*s[1])
            elif s[0] == "arc":
                wp = wp.threePointArc(s[2], s[1])
            else:
                wp = wp.spline(list(s[1]), includeCurrent=True)
        wires.append(wp.close().val())
    return cq.Workplane("XY").newObject([cq.Solid.makeLoft(wires, False)])


def _gear_extrude(start, segs, w: float, cq):
    """The outline extruded w, centred on z = 0, drawn as cad.outline draws (the same CadQuery calls)."""
    wp = cq.Workplane("XY").moveTo(*start)
    for s in segs:
        if s[0] == "line":
            wp = wp.lineTo(*s[1])
        elif s[0] == "arc":
            wp = wp.threePointArc(s[2], s[1])
        else:
            wp = wp.spline(list(s[1]), includeCurrent=True)
    return wp.close().extrude(w).translate((0, 0, -w / 2))


def gear_profile(m: float, z: int, pressure_deg: float = 20.0, steps: int = 10) -> list:
    """An involute spur gear's outline (mm), tooth by tooth: the root circle, each flank's involute from the base
    circle (or the root, if that is larger) to the tip, and the tip land."""
    a = math.radians(pressure_deg)
    r = m * z / 2
    rb = r * math.cos(a)
    ra = r + m
    rf = r - 1.25 * m
    inv = lambda t: math.tan(t) - t  # noqa: E731
    # half the tooth's angular thickness at the pitch circle is pi / (2 z); at radius rr it is that plus
    # inv(a) - inv(acos(rb / rr))
    half_pitch = math.pi / (2 * z) + inv(a)
    r0 = max(rb, rf)
    pts = []
    for k in range(z):
        c = 2 * math.pi * k / z
        flank = []
        for i in range(steps + 1):
            rr = r0 + (ra - r0) * i / steps
            phi = math.acos(min(1.0, rb / rr))
            flank.append((rr, half_pitch - inv(phi)))
        # the root before this tooth, the rising flank, the tip, the falling flank
        if rf < r0:
            pts.append(_polar(rf, c - flank[0][1]))
        pts += [_polar(rr, c - th) for rr, th in flank]
        pts += [_polar(rr, c + th) for rr, th in reversed(flank)]
        if rf < r0:
            pts.append(_polar(rf, c + flank[0][1]))
    return pts


def _polar(r, t):
    return (r * math.cos(t), r * math.sin(t))


def convexity(solid, edges, cq, eps: float = 0.02) -> dict:
    """Each sharp edge of a solid as "convex" (an outside edge: the material's corner is less than 180 degrees,
    as on a box) or "concave" (an inside corner, as where a pocket's wall meets its floor); edges where the two
    faces meet smoothly (a fillet's boundary) are neither. Step eps mm from the edge's middle along one face's
    outward normal and against the other's: outside the solid for a convex edge, inside it for a concave one."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

    m = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(solid.wrapped, TopAbs_EDGE, TopAbs_FACE, m)
    out = {}
    for e in edges:
        if not m.Contains(e.wrapped):
            continue
        faces = []
        for f in m.FindFromKey(e.wrapped):
            if not any(f.IsSame(g) for g in faces):
                faces.append(f)
        if len(faces) != 2:
            continue  # a seam, or an edge of one face only
        p = e.positionAt(0.5)
        n1, n2 = (cq.Face(f).normalAt(p) for f in faces)
        if n1.getAngle(n2) < math.radians(5):
            continue  # tangent faces: no corner
        q = p + (n1 - n2).normalized() * eps
        out[id(e)] = "concave" if solid.isInside(q, 1e-6) else "convex"
    return out


def _slab(wall):
    """A wall's mid-plane (a point on it and its unit normal) and its thickness: from two flat sides that face
    opposite ways and make up most of its surface, as a blade's, a rib's or a fin's do. None for anything else (a
    post's two flat ends are not its sides)."""
    flats = sorted([f for f in wall.Faces() if f.geomType() == "PLANE"], key=lambda f: -f.Area())
    total = sum(f.Area() for f in wall.Faces())
    for i, a in enumerate(flats):
        na = a.normalAt()
        for b in flats[i + 1:]:
            if na.dot(b.normalAt()) < -0.9999 and a.Area() + b.Area() >= 0.5 * total:
                gap = (b.Center() - a.Center()).dot(na)
                if abs(gap) > 1e-6:
                    return a.Center() + na * (gap / 2), na, abs(gap)
    return None


def _section(shape, origin, normal, cq):
    """Where a plane cuts a shape: its edges."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

    sec = BRepAlgoAPI_Section(shape.wrapped, gp_Pln(gp_Pnt(*origin.toTuple()), gp_Dir(*normal.toTuple())), False)
    sec.Approximation(True)
    sec.Build()
    return cq.Shape.cast(sec.Shape())


def _common(a, b, cq):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common

    c = BRepAlgoAPI_Common(a.wrapped, b.wrapped)
    c.Build()
    return cq.Shape.cast(c.Shape())


def _ball(b: float, r: float, fall: float):
    """The rolling ball on one side of a wall's root, in the section across the wall (u from the wall's middle, v up
    from the base's tangent plane under it). The base is taken as a circle across the wall, falling `fall` below
    its tangent plane at u = b + r (flat when it does not fall). Returns the ball's centre and the points where it
    touches the wall and the base."""
    if fall <= 1e-9:
        return (b + r, r), (b, r), (b + r, 0.0)
    rho = (b + r) ** 2 / (2 * fall)  # the base's radius across the wall
    if rho <= b + 1e-9:
        rho = b + 1e-9
    vc = math.sqrt((rho + r) ** 2 - (b + r) ** 2) - rho
    k = rho / (rho + r)
    return (b + r, vc), (b, vc), ((b + r) * k, -rho + (vc + rho) * k)


def _section_ring(at, b: float, r: float, falls: tuple, cq):
    """A root fillet's section across a wall of thickness 2b: the rolling ball's round on each side, from where it
    touches the base up to where it touches the wall, the top across the wall, and the bottom a little below the
    base so the two overlap. `at(u, v)` places a section point; falls are the base's fall on the left and right."""
    (cl, wl, tl), (cr, wr, tr) = _ball(b, r, falls[0]), _ball(b, r, falls[1])
    left = lambda p: (-p[0], p[1])  # noqa: E731
    cl, wl, tl = left(cl), left(wl), left(tl)
    sink = max(0.0, -tl[1], -tr[1]) + 0.1 * r

    def mid(c, p, q):  # the point of the ball's circle half-way between p and q
        dx, dy = (p[0] - c[0]) + (q[0] - c[0]), (p[1] - c[1]) + (q[1] - c[1])
        d = math.hypot(dx, dy)
        return c[0] + r * dx / d, c[1] + r * dy / d

    edges = [cq.Edge.makeLine(at(tl[0], -sink), at(tr[0], -sink)),
             cq.Edge.makeLine(at(tr[0], -sink), at(*tr)),
             cq.Edge.makeThreePointArc(at(*tr), at(*mid(cr, tr, wr)), at(*wr)),
             cq.Edge.makeLine(at(*wr), at(*wl)),
             cq.Edge.makeThreePointArc(at(*wl), at(*mid(cl, wl, tl)), at(*tl)),
             cq.Edge.makeLine(at(*tl), at(tl[0], -sink))]
    return cq.Wire.assembleEdges(edges)


class _Inside:
    """Whether points lie inside a solid, with the solid's classifier built once (asking the solid each time
    builds it again for every point)."""

    def __init__(self, solid):
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier

        self.c = BRepClass3d_SolidClassifier(solid.wrapped)

    def __call__(self, p) -> bool:
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_IN, TopAbs_ON

        self.c.Perform(gp_Pnt(p.x, p.y, p.z), 1e-6)
        return self.c.State() in (TopAbs_IN, TopAbs_ON)


def _fall(inside, q, n, up, dist: float, r: float) -> float:
    """How far the base lies below its tangent plane at q, `dist` across the wall (along n): 0 where it does not fall
    away (a flat base, or one rising across the wall, which buries the round's end instead)."""
    corner = q + n * dist
    if inside(corner) or not inside(corner - up * (2 * r)):
        return 0.0
    lo, hi = 0.0, 2 * r  # outside at lo, inside at hi: halved to well under a micron, so neighbouring sections
    for _ in range(32):   # along the root agree and the swept surface is smooth
        m = (lo + hi) / 2
        if inside(corner - up * m):
            hi = m
        else:
            lo = m
    return (lo + hi) / 2


def root_fillet(base, walls, r: float, cq):
    """Thin walls (blades, ribs, fins: each with two parallel flat sides) joined to a base with a fillet of radius r
    on both sides of each wall's root, and the whole made one solid. The fillet is built, not rolled by the kernel
    (which fails where thin walls stand on a curved hub): along the line where each wall's mid-plane cuts the base,
    one section across the wall is swept, square to the wall, mitred where the line turns a corner, and trimmed
    flush with the wall's ends. The section is the rolling ball's round, touching the wall and the base, with the
    base taken as a circle across the wall of the greatest curvature measured along that root (each side on its
    own): exact on a flat base; where the base is flatter than that, the round stands slightly low and its foot
    runs into the base instead of touching it. Returns the solid and the most the base falls below its tangent
    plane across a fillet's width (0 on a flat base). Raises ValueError naming what is wrong."""
    strips, most = [], 0.0
    inside = _Inside(base)
    for k, wall in enumerate(walls.Solids(), start=1):
        sl = _slab(wall)
        if sl is None:
            raise ValueError(f"wall {k} has no two parallel flat sides (a blade, rib or fin of even thickness)")
        mid, n, t = sl
        b = t / 2
        edges = _common(_section(base, mid, n, cq), wall, cq).Edges()
        if not edges:
            raise ValueError(f"wall {k} does not meet the base")
        outline = cq.Wire.combine(_section(wall, mid, n, cq).Edges())
        foot = max((cq.Face.makeFromWires(w) for w in outline if w.IsClosed()), key=lambda f: f.Area())
        prism = cq.Solid.extrudeLinear(foot.translate(-n * (b + r + 1.0)), n * (t + 2 * r + 2.0))
        for path in cq.Wire.combine(edges):
            p0 = path.startPoint()
            up0 = n.cross(path.tangentAt(0)).normalized()
            if inside(p0 + up0 * (r * 0.5)):
                up0 = -up0
            # the base's fall across the wall on each side, the greatest of it along the root
            falls = [0.0, 0.0]
            count = max(3, min(24, int(math.ceil(path.Length() / max(r, 0.5))) + 1))
            for j in range(count):
                q, tq = path.positionAt(j / (count - 1)), path.tangentAt(j / (count - 1))
                up = n.cross(tq).normalized()
                up = up if up.dot(up0) >= 0 else -up
                falls[0] = max(falls[0], _fall(inside, q, n, up, -(b + r), r))
                falls[1] = max(falls[1], _fall(inside, q, n, up, b + r, r))
            most = max(most, *falls)
            ring = _section_ring(lambda u, v: p0 + n * u + up0 * v, b, r, tuple(falls), cq)
            strip = None
            for corner in ("right", "transformed", "round"):  # how the sweep turns a corner of the root
                try:
                    strip = cq.Solid.sweep(ring, [], path, True, False, None, corner)
                except Exception:  # the kernel signals a sweep it cannot make with an exception
                    strip = None
                if strip is not None and strip.isValid() and strip.Volume() > 0:
                    break
                strip = None
            if strip is None:
                raise ValueError(f"the fillet along wall {k}'s root could not be swept")
            strips.append(_common(strip, prism, cq))
    out = _fuse_all([base, *walls.Solids(), *strips], cq)
    if not out.isValid():
        raise ValueError("joining the fillets to the walls and the base gave an invalid solid")
    return out, most


def _fuse_all(shapes: list, cq):
    """One solid from many. The kernel's fuse is not reliable on these shapes either way: fused one at a time or in
    one operation, either can come back invalid or in pieces on a given model (in one operation, a hub with eight
    blades comes back in pieces from Open CASCADE 7.9, and as one valid solid that has lost material from 7.8). So
    both are tried, one at a time first, each repaired if slightly invalid, and the first that is one valid solid
    whose volume is at least the base's and at most the parts' total is kept. Raises ValueError when neither is."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeFix import ShapeFix_Shape
    from OCP.TopTools import TopTools_ListOfShape

    def at_once():
        first, rest = TopTools_ListOfShape(), TopTools_ListOfShape()
        first.Append(shapes[0].wrapped)
        for x in shapes[1:]:
            rest.Append(x.wrapped)
        fuse = BRepAlgoAPI_Fuse()
        fuse.SetArguments(first)
        fuse.SetTools(rest)
        fuse.Build()
        return cq.Shape.cast(fuse.Shape()) if fuse.IsDone() else None

    def one_by_one():
        out = shapes[0]
        for x in shapes[1:]:
            out = out.fuse(x)
        return out

    lo, hi = shapes[0].Volume(), sum(x.Volume() for x in shapes)
    for way in (one_by_one, at_once):
        try:
            out = way()
        except Exception:  # the kernel signals a failed boolean with an exception
            continue
        if out is None:
            continue
        out = out.clean()
        if not BRepCheck_Analyzer(out.wrapped).IsValid():
            fx = ShapeFix_Shape(out.wrapped)
            fx.Perform()
            out = cq.Shape.cast(fx.Shape())
        solids = out.Solids()
        if len(solids) == 1 and solids[0].isValid() and lo * (1 - 1e-9) <= solids[0].Volume() <= hi * (1 + 1e-9):
            return solids[0]
    raise ValueError("the fillets could not be joined to the walls and the base as one solid")


__all__ = ["SIGNATURES", "Segment", "run", "ret_type", "gear_profile", "EDGE_SETS", "PLANES", "FACES", "convexity",
           "root_fillet"]
