"""std.cad: parametric parts with named features (spec 9.2, milestone M2).

Backed by CadQuery / Open CASCADE. Geometry is built from *nominal* values;
tolerances stay attached to feature dimensions as metadata (spec 6.8), so
downstream checks can still use them. Internally CadQuery works in
millimetres; Da Ponte values are SI.

Each operation has a static signature (used by the checker) and an
implementation (used by the evaluator).
"""

from __future__ import annotations

from pathlib import Path

import importlib.util
import math
from dataclasses import dataclass, field, replace

from . import units

M_TO_MM = 1000.0


def volume_props(shape):
    """Open CASCADE's volume properties of a shape (a CadQuery shape or a TopoDS_Shape). Open CASCADE's default Gauss rule, over a whole spline, can be tens of percent out (a lofted blade 19% low,
    a thin spline outline 16%); its adaptive rule fixes the loft but can be far out the other way (the outline
    93% high); splitting the shape at every knot first fixes both but can spoil a face (a filleted wheel 6%
    light). Each fails on different shapes, so all three are measured and the middle volume's properties kept.
    The CAD worker measures the same way (runtime/vy_occt.h, vy_occt_props)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GeomAbs import GeomAbs_C3
    from OCP.GProp import GProp_GProps
    from OCP.ShapeUpgrade import ShapeUpgrade_ShapeDivideContinuity

    s = getattr(shape, "wrapped", shape)
    plain, adaptive, split = GProp_GProps(), GProp_GProps(), GProp_GProps()
    BRepGProp.VolumeProperties_s(s, plain)
    BRepGProp.VolumeProperties_s(s, adaptive, 1.0e-7, False, False)
    divide = ShapeUpgrade_ShapeDivideContinuity(s)
    divide.SetBoundaryCriterion(GeomAbs_C3)
    divide.SetPCurveCriterion(GeomAbs_C3)
    divide.SetSurfaceCriterion(GeomAbs_C3)
    divide.Perform()
    pieces = divide.Result()
    BRepGProp.VolumeProperties_s(s if pieces.IsNull() else pieces, split)
    return middle(plain, adaptive, split)


def middle(a, b, c):
    """Of three measurements, the one whose volume lies between the others'; the first (the plain rule, which both
    compilers compute alike to the last digit) when it agrees with another to 1e-9, so rounding does not choose."""
    va, vb, vc = a.Mass(), b.Mass(), c.Mass()
    near = lambda x, y: abs(x - y) <= 1e-9 * max(abs(x), abs(y))  # noqa: E731
    if near(va, vb) or near(va, vc) or min(vb, vc) <= va <= max(vb, vc):
        return a
    if near(vb, vc) or min(va, vc) <= vb <= max(va, vc):
        return b
    return c


def available() -> bool:
    return importlib.util.find_spec("cadquery") is not None


# ------------------------------------------------------------------ signatures
# kinds: length, length3 (array of 3 lengths), part, density, name (text literal),
#        sketch, points2 (list of [x, y] lengths), angle, edges (a feature of the part or "top"/"bottom"/"vertical"/"all")

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "box": (("size", "length3", True),),
    "cylinder": (("radius", "length", True), ("height", "length", True)),
    "sphere": (("radius", "length", True),),
    "sphere_cap": (("radius", "length", True), ("height", "length", True)),
    # a ring about Z centred on the origin: major from the axis to the middle of the tube, minor the tube's radius
    "torus": (("major", "length", True), ("minor", "length", True)),
    "translate": (("part", "part", True), ("x", "length", False), ("y", "length", False),
                  ("z", "length", False)),
    "union": (("a", "part", True), ("b", "part", True)),
    # thin walls (blades, ribs, fins) joined to a base with a built root fillet on both sides of each wall
    "root_fillet": (("base", "part", True), ("walls", "part", True), ("radius", "length", True)),
    "cut": (("a", "part", True), ("b", "part", True)),
    # only what both parts share (a blade row trimmed to its shroud); features are dropped
    "intersect": (("a", "part", True), ("b", "part", True)),
    "fillet_edges": (("part", "part", True), ("radius", "length", True)),
    # down from the top face: through, or `depth` deep to the full diameter with a 118 degree drill point; with a
    # counterbore (its diameter and depth) or a 90 degree countersink (its diameter at the face) for a screw's head;
    # or tapped (`thread: "M3"`, in place of the diameter): the tap drill, `depth` the thread's. On another face
    # (face:) x and y are on that face; with z: and along: (a direction) the hole is drilled along it from the point
    # (x, y, z), which lies on the part's outermost face square to it (a tilted face)
    "hole": (("part", "part", True), ("x", "length", True), ("y", "length", True),
             ("diameter", "length", False), ("name", "name", True), ("depth", "length", False),
             ("counterbore", "length", False), ("counterbore_depth", "length", False),
             ("countersink", "length", False), ("thread", "text_literal", False), ("face", "face_name", False),
             ("z", "length", False), ("along", "vec3", False)),
    # the same hole at several places, each a feature: `name: "mount"` makes mount_1, mount_2, ... in order
    "holes": (("part", "part", True), ("at", "points2", True), ("name", "name", True), ("diameter", "length", False),
              ("depth", "length", False), ("counterbore", "length", False), ("counterbore_depth", "length", False),
              ("countersink", "length", False), ("thread", "text_literal", False), ("face", "face_name", False)),
    "volume": (("part", "part", True),),
    # the part cut by the plane y = Y, seen from the front: each cut face's rings as [x, z] points
    "section": (("part", "part", True), ("y", "length", False), ("tolerance", "length", False)),
    "bounds": (("part", "part", True),),
    "drop": (("part", "part", True), ("from", "points2", True), ("to", "points2", True), ("radius", "length", True),
             ("ball", "bool", False), ("tolerance", "length", False), ("step", "length", False), ("floor", "length", False),
             ("spin", "angles", False), ("corner", "length", False)),
    # the part's surface as triangles, each three [x, y, z] corners anticlockwise seen from outside
    "triangles": (("part", "part", True), ("tolerance", "length", False)),
    # surface queries for toolpath planning (surface_query.py), sizes as plain numbers in mm: an index of a surface
    # (points sampled over it, its triangles), the nearest point of it to a point, and how far sampled points come
    # into a cylinder, into a tool or near its holder
    "surface": (("points", "numbers2", True), ("triangles", "numbers3", True), ("cell", "number", True)),
    "nearest": (("surface", "surface", True), ("at", "numbers", True), ("reach", "number", True)),
    "in_shank": (("surface", "surface", True), ("at", "numbers", True), ("axis", "numbers", True),
                 ("radius", "number", True), ("length", "number", True)),
    "in_tool": (("surface", "surface", True), ("tip", "numbers", True), ("axis", "numbers", True),
                ("radius", "number", True), ("reach", "number", True)),
    "holder_room": (("surface", "surface", True), ("tip", "numbers", True), ("axis", "numbers", True),
                    ("radius", "number", True), ("reach", "number", True)),
    # geometry made elsewhere: a STEP file (a path next to the source, or under the package's asset roots), and a
    # named bore found in it by pointing near its axis
    "import_step": (("path", "text_literal", True),),
    "bore": (("part", "part", True), ("near", "length3", True), ("name", "name", True)),
    # the edges through the given points (a fillet or chamfer on edges no named set picks, as daponte import writes
    # a part from another CAD program): each point must lie on exactly one edge of the part it is used on
    "edges_at": (("points", "points3", True),),
    "mass": (("part", "part", True), ("density", "density", False)),
    # sketches: closed 2D outlines on the XY plane, centered on (x, y)
    "rect": (("width", "length", True), ("height", "length", True), ("x", "length", False), ("y", "length", False)),
    "circle": (("radius", "length", True), ("x", "length", False), ("y", "length", False)),
    "polygon": (("points", "points2", True),),
    # solids from sketches
    # a cad.path with left: or right: makes a wall of even thickness along it (a thin extrude)
    "extrude": (("sketch", "sketch", True), ("height", "length", True), ("symmetric", "bool", False),
                ("draft", "angle", False), ("left", "length", False), ("right", "length", False),
                ("closes", "bool", False)),
    "revolve": (("sketch", "sketch", True), ("angle", "angle", False)),
    # named cut features, from the top face (+Z) down
    "pocket": (("part", "part", True), ("sketch", "sketch", True), ("name", "name", True),
               ("depth", "length", False)),
    "slot": (("part", "part", True), ("x", "length", True), ("y", "length", True), ("length", "length", True),
             ("width", "length", True), ("name", "name", True), ("depth", "length", False), ("angle", "angle", False)),
    # edge treatments on chosen edges
    "fillet": (("part", "part", True), ("edges", "edges", True), ("radius", "length", True), ("name", "name", False)),
    # a chamfer of two distances (size on the face `on` faces, size2 on the other) or of a distance and an angle
    # (size on the face `on` faces, the cut at angle to that face)
    "chamfer": (("part", "part", True), ("edges", "edges", True), ("size", "length", True), ("name", "name", False),
                ("size2", "length", False), ("angle", "angle", False), ("on", "face_name", False)),
    # model views (spec 7.4): derived, labelled, never a substitute for the design part
    # a board from a PCB snapshot (std.pcb): outline, cutouts and named mounting holes
    "board": (("snapshot", "snapshot", True),),
    # an enclosure opening for a board connector: an authored profile at the connector's pose (10.8.9)
    "opening": (("snapshot", "snapshot", True), ("component", "text_literal", True), ("facing", "facing", True),
                ("width", "length", True), ("height", "length", True), ("depth", "length", True),
                ("offset", "length", False)),
    "collision": (("part", "part", True), ("method", "view_method", False), ("tolerance", "length", False)),
    "as_built": (("part", "part_or_measured", True), ("feature", "feature", True), ("source", "text", True),
                 ("x", "length", False), ("y", "length", False), ("diameter", "length", False),
                 ("width", "length", False), ("length", "length", False), ("depth", "length", False)),
}
from . import cad_shapes as _shapes  # noqa: E402

SIGNATURES.update(_shapes.SIGNATURES)
VIEW_METHODS = ("mesh", "box")
RETURNS = {"volume": "volume", "mass": "mass"}  # everything else returns a part or a sketch
SKETCHES = ("rect", "circle", "polygon")
EDGE_SETS = _shapes.EDGE_SETS
FEATURE_DIMENSIONS = {"bore": ("x", "y", "diameter"), "pocket": ("x", "y", "width", "length", "depth"),
                      "slot": ("x", "y", "width", "length", "depth"), "fillet": ("radius",), "chamfer": ("size",)}


# ------------------------------------------------------------------ values


@dataclass
class FeatureVal:
    """A named feature. Dimensions are Q values and keep their tolerances."""

    name: str
    kind: str  # "bore", "pocket", "slot"
    x: object  # Q
    y: object  # Q
    diameter: object = None  # Q (bores)
    radius: object = None  # Q (named fillets)
    size: object = None  # Q (named chamfers)
    width: object = None  # Q (pockets: extent along x; slots: across the slot)
    length: object = None  # Q (pockets: extent along y; slots: end to end)
    depth: object = None  # Q (pockets, slots)
    tool: object = field(default=None, repr=False, compare=False)  # the cut volume (mm), to find its edges
    outline: str = ""  # pockets: the sketch ("rect", "circle", "polygon"); slots: "slot"
    angle: float = 0.0  # slots: direction of the slot's length, radians from +X
    axis: tuple = (0.0, 0.0, 1.0)  # the direction the feature was cut from (out of its face); turned by asm.place
    thread: tuple | None = None  # tapped bores: (name "M3", pitch mm, major diameter mm, thread depth mm or None)


@dataclass
class EdgesAt:
    """Edges chosen by a point on each (mm), resolved on the part a fillet or chamfer is given."""

    points: tuple

    def daponte_fmt(self) -> str:
        return f"Edges(at {len(self.points)} point{'s' if len(self.points) != 1 else ''})"

    def daponte_key(self):
        return ("edges_at", self.points)


@dataclass
class SketchVal:
    """A closed outline on the XY plane. `draw` adds it to a CadQuery workplane; sizes are Q values."""

    kind: str
    draw: object  # callable(workplane) -> workplane
    x: object  # Q, center
    y: object
    width: object  # Q, extent along x
    height: object  # Q, extent along y
    xmin_mm: float = 0.0
    plane: tuple = ("xy", 0.0)  # the plane it is drawn on (cad.on), and where along its normal axis (mm)


@dataclass
class PartVal:
    shape: object  # cadquery.Workplane
    features: dict[str, FeatureVal] = field(default_factory=dict)
    material: object = None  # MaterialVal from std.material, once assigned
    title: str = ""  # the part's own name (cad.named), for exports: SolidWorks names the part file by it
    _bbox: tuple[float, float, float] | None = field(default=None, repr=False)
    # a part that is another part only moved or turned (cad.translate, cad.rotate): (that part, the 3x4 transform
    # in mm, this part's shape). Exports define the other part once and place it by the transform. The shape is
    # kept to tell when an edit has since given the part a new shape.
    placed_from: tuple | None = field(default=None, repr=False, compare=False)

    def volume_m3(self) -> float:
        return volume_props(self.shape.val()).Mass() / M_TO_MM**3

    def bbox_mm(self) -> tuple[float, float, float]:
        # Measured once, before any meshing: exporting an STL attaches a triangulation that
        # makes later bounding boxes slightly loose.
        if self._bbox is None:
            bb = exact_box(self.shape.val())  # type: ignore[attr-defined]
            self._bbox = (bb.xlen, bb.ylen, bb.zlen)
        return self._bbox


@dataclass
class ViewVal:
    """A derived view of a part (spec 7.4): what it is, where it came from, and how far it may be off."""

    view: str  # "collision" | "measured"
    source_rev: str  # content revision of the design part it was derived from
    rev: str  # this view's own revision
    approximation: str  # how it was derived
    error_bound: object  # Q length, or None when there is no bound (e.g. a containing box)
    shape: object  # cadquery Workplane (collision) or the nominal shape (measured)
    features: dict = field(default_factory=dict)
    measured_from: str = ""  # measured views: the measurement source


class _Box:
    def __init__(self, xmin, ymin, zmin, xmax, ymax, zmax):
        self.xmin, self.ymin, self.zmin, self.xmax, self.ymax, self.zmax = xmin, ymin, zmin, xmax, ymax, zmax
        self.xlen, self.ylen, self.zlen = xmax - xmin, ymax - ymin, zmax - zmin
        import cadquery as cq
        self.center = cq.Vector((xmin + xmax) / 2, (ymin + ymax) / 2, (zmin + zmax) / 2)


def exact_box(solid) -> _Box:
    """BoundingBox() from the exact geometry (item 179c-10): CadQuery's uses a triangulation when the shape has one,
    so a sphere of radius 90 mm printed 180 mm across before anything meshed it and 181.6 mm after."""
    return _Box(*exact_bbox(solid))


def exact_bbox(solid):
    """(xmin, ymin, zmin, xmax, ymax, zmax) in mm from the exact geometry, ignoring any mesh that an STL export
    attached (a meshed shape's ordinary bounding box can be loose by a few micrometres)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(solid.wrapped, box, False, False)
    return box.Get()


IDENTITY = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))


def compose(a, b) -> tuple:
    """3x4 transforms (rows, mm): a after b."""
    rows = []
    for i in range(3):
        r = [0.0 + a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j] for j in range(3)]
        t = 0.0 + a[i][0] * b[0][3] + a[i][1] * b[1][3] + a[i][2] * b[2][3] + a[i][3]
        rows.append(tuple(r) + (t,))
    return tuple(rows)


def turned_feature(f: "FeatureVal", m, move) -> "FeatureVal":
    """A feature turned with its part by m (a 3x4 transform, mm): its centre (with its tolerances), the volume it cut
    (moved by `move`), the direction it was cut from and the way a slot runs. A pocket turned a quarter turn swaps
    its width and length; one left askew, or not facing up, has a polygon's outline."""
    from .evaluator import Q, qadd, qmul

    L = units.dim(L=1)

    def along(row):
        q = qadd(qmul(f.x, Q(row[0], units.DIMLESS)), qmul(f.y, Q(row[1], units.DIMLESS)))
        return qadd(q, Q(row[3] / M_TO_MM, L))

    out = replace(f, x=along(m[0]), y=along(m[1]), tool=move(f.tool) if f.tool is not None else None,
                  axis=tuple(sum(m[i][k] * f.axis[k] for k in range(3)) + 0.0 for i in range(3)))
    if f.kind not in ("pocket", "slot"):
        return out
    if abs(m[2][2] - 1.0) > 1e-9:
        return replace(out, outline="polygon")
    if f.kind == "slot" or f.outline == "slot":
        return replace(out, angle=f.angle + math.atan2(m[1][0], m[0][0]))
    if f.outline == "rect" and abs(m[0][0]) < 1e-9:
        return replace(out, width=f.length, length=f.width)
    if f.outline == "rect" and abs(m[1][0]) > 1e-9:
        return replace(out, outline="polygon")
    return out


def round12(x: float) -> float:
    return math.floor(x * 1.0e12 + 0.5) / 1.0e12


def turn_matrix(o, axis, rad: float) -> tuple:
    """The 3x4 transform (mm) that turns by rad about the axis through o (Rodrigues; cos and sin to 12 places, so
    quarter turns are exact)."""
    n = math.sqrt(sum(c * c for c in axis))
    k = [c / n for c in axis]
    c, s = round12(math.cos(rad)), round12(math.sin(rad))
    R = [[c + (1 - c) * k[0] * k[0], (1 - c) * k[0] * k[1] - s * k[2], (1 - c) * k[0] * k[2] + s * k[1]],
         [(1 - c) * k[1] * k[0] + s * k[2], c + (1 - c) * k[1] * k[1], (1 - c) * k[1] * k[2] - s * k[0]],
         [(1 - c) * k[2] * k[0] - s * k[1], (1 - c) * k[2] * k[1] + s * k[0], c + (1 - c) * k[2] * k[2]]]
    return tuple(tuple(R[i]) + (o[i] - (R[i][0] * o[0] + R[i][1] * o[1] + R[i][2] * o[2]),) for i in range(3))


def placed_base(part) -> tuple:
    """The part a moved or turned part was made from, and the transform (3x4, mm) that puts it here; the part
    itself and no transform when it was made some other way, or edited since."""
    pl = getattr(part, "placed_from", None)
    if pl is not None and pl[2] is part.shape:
        return pl[0], pl[1]
    return part, IDENTITY


def moved_from(part, m, shape) -> tuple:
    """What a part moved by m from `part` records: the part `part` was itself moved from, and the two moves as one."""
    base, before = placed_base(part)
    return (base, compose(m, before), shape)


def revision(value) -> str:
    """A short content revision of a part or view (derived geometry hash; not its identity, spec 7.2)."""
    import hashlib

    from .evaluator import value_key

    return hashlib.sha256(repr(value_key(value)).encode()).hexdigest()[:12]


class CadError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


def _mm(q) -> float:
    """Nominal value of a length Q in millimetres."""
    return q.n * M_TO_MM


# ------------------------------------------------------------------ implementations


LINEAGE_OPS = ("cut", "union", "pocket", "slot", "hole", "holes", "fillet", "chamfer", "fillet_edges")


# where an open path (cad.path) may go: placed on a plane or a face, and swept along
PATH_TAKERS = {"on": ("sketch",), "on_face": ("sketch",), "sweep": ("along",), "extrude": ("sketch",)}


def _no_open_path(op: str, a: dict) -> None:
    """A cad.path is open: it bounds no face, so only cad.on, cad.on_face, cad.sweep's along: and cad.extrude (a
    wall, given left: or right:) take it."""
    for k, v in a.items():
        for x in (v if isinstance(v, (list, tuple)) else (v,)):
            if isinstance(x, SketchVal) and x.kind == "path" and k not in PATH_TAKERS.get(op, ()):
                raise CadError("CAD_INVALID", f"cad.{op} needs a closed sketch, and a cad.path is open",
                               help="a path is what a sweep follows: cad.sweep(profile, along: path); for a closed "
                                    "shape use cad.outline(...)")


def run(op: str, a: dict, q_add, zero_length) -> object:
    _no_open_path(op, a)
    out = _run(op, a, q_add, zero_length)
    if isinstance(out, PartVal) and out.material is None:  # the material stays with the part through edits
        src = a.get("part") or a.get("a")
        mats = [p.material for p in (a.get("part"), a.get("a"), a.get("b"), a.get("base"), a.get("walls"))
                if isinstance(p, PartVal)]
        if op in ("union", "root_fillet"):
            if mats and all(m is mats[0] for m in mats):
                out.material = mats[0]
        elif isinstance(src, PartVal):
            out.material = src.material
    if op in LINEAGE_OPS:
        inputs = [a["a"], a["b"]] if op in ("cut", "union") else [a["part"]]
        for before in inputs[:1] if op == "cut" else inputs:
            _check_lineage(op, before, out)
    return out


def _sphere_cap(r: float, h: float):
    """The part of a sphere of radius r cut off by a plane, `h` tall: its flat base on z = 0 (a circle of radius
    sqrt(h (2r - h))) and its dome rising to z = h. Revolved from the exact profile, the base edge to the pole along
    the sphere's arc, so a cap is one smooth face on one flat face. A cap as tall as the sphere is the whole sphere
    standing on z = 0."""
    import cadquery as cq

    if r <= 0 or h <= 0:
        raise CadError("CAD_INVALID", "sphere_cap radius and height must be positive")
    if h > 2 * r * (1 + 1e-12):
        raise CadError("CAD_INVALID", f"a cap of a sphere of radius {r:g} mm is at most {2 * r:g} mm tall (the "
                       f"whole sphere), not {h:g} mm")
    if h >= 2 * r * (1 - 1e-12):
        return cq.Workplane("XY").sphere(r).translate((0, 0, r))
    base = math.sqrt(h * (2 * r - h))
    centre = h - r  # the sphere's centre on the axis (below the base when the cap is less than half)
    start = math.atan2(-centre, base)
    mid = (start + math.pi / 2) / 2
    # the profile in the XZ plane (local x is X, local y is Z), turned about Z
    return (cq.Workplane("XZ").moveTo(0, 0).lineTo(base, 0)
            .threePointArc((r * math.cos(mid), centre + r * math.sin(mid)), (0, h))
            .close().revolve(360, (0, 0, 0), (0, 1, 0)))


def _run(op: str, a: dict, q_add, zero_length) -> object:
    import cadquery as cq

    try:
        if op == "box":
            x, y, z = (_mm(v) for v in a["size"])
            if min(x, y, z) <= 0:
                raise CadError("CAD_INVALID", "box dimensions must be positive")
            return PartVal(cq.Workplane("XY").box(x, y, z))
        if op == "cylinder":
            r, h = _mm(a["radius"]), _mm(a["height"])
            if r <= 0 or h <= 0:
                raise CadError("CAD_INVALID", "cylinder radius and height must be positive")
            return PartVal(cq.Workplane("XY").cylinder(h, r))
        if op == "sphere":
            r = _mm(a["radius"])
            if r <= 0:
                raise CadError("CAD_INVALID", "sphere radius must be positive")
            return PartVal(cq.Workplane("XY").sphere(r))
        if op == "torus":
            big, r = _mm(a["major"]), _mm(a["minor"])
            if big <= 0 or r <= 0:
                raise CadError("CAD_INVALID", "a torus's major and minor radii must be positive")
            if r >= big:
                raise CadError("CAD_INVALID", f"a torus's tube (minor {r:.6g} mm) must be thinner than its major radius "
                               f"({big:.6g} mm), or the ring closes up on itself",
                               help="make the minor radius less than the major")
            return PartVal(cq.Workplane("XY").newObject([cq.Solid.makeTorus(big, r)]))
        if op == "sphere_cap":
            return PartVal(_sphere_cap(_mm(a["radius"]), _mm(a["height"])))
        if op == "translate":
            p: PartVal = a["part"]
            dx, dy, dz = (a.get(k) or zero_length for k in ("x", "y", "z"))
            move = (_mm(dx), _mm(dy), _mm(dz))
            shape = p.shape.translate(move)
            feats = {n: replace(f, x=q_add(f.x, dx), y=q_add(f.y, dy),
                                tool=f.tool.translate(cq.Vector(*move)) if f.tool is not None else None)
                     for n, f in p.features.items()}
            out = PartVal(shape, feats)
            out.placed_from = moved_from(p, ((1.0, 0.0, 0.0, move[0]), (0.0, 1.0, 0.0, move[1]),
                                             (0.0, 0.0, 1.0, move[2])), shape)
            return out
        if op in SKETCHES:
            return _sketch(op, a, zero_length)
        if op in _shapes.SIGNATURES:
            return _shapes.run(op, a, SketchVal, PartVal, CadError)
        if op == "extrude":
            s: SketchVal = a["sketch"]
            h = _mm(a["height"])
            if h <= 0:
                raise CadError("CAD_INVALID", "extrude height must be positive")
            walled = a.get("left") is not None or a.get("right") is not None
            if (s.kind == "path") != walled:
                raise CadError("CAD_INVALID", "cad.extrude makes a wall along a cad.path, given left: or right:, and a "
                               "solid from a closed sketch, given neither" if walled else
                               "cad.extrude needs a closed sketch, or a cad.path with left: or right: (a wall)",
                               help="cad.extrude(cad.on(cad.path(...), plane: \"xy\"), height: 20 mm, left: 2 mm)")
            if walled:
                if a.get("symmetric") or a.get("draft") is not None:
                    raise CadError("CAD_INVALID", "a wall along a path takes neither symmetric: nor draft:")
                solid = _shapes.thin_wall(s, h, _mm(a["left"]) if a.get("left") is not None else 0.0,
                                          _mm(a["right"]) if a.get("right") is not None else 0.0, CadError, cq)
                return PartVal(cq.Workplane("XY").newObject([solid]))
            wp = cq.Workplane(_shapes.plane(*s.plane))
            draft = math.degrees(a["draft"].n) if a.get("draft") is not None else 0.0
            if a.get("symmetric"):
                if draft:
                    raise CadError("CAD_INVALID", "a symmetric extrude cannot also have draft",
                                   help="extrude each side on its own, or drop the draft")
                return PartVal(s.draw(wp).extrude(h / 2, both=True))
            if abs(draft) >= 90:
                raise CadError("CAD_INVALID", f"a draft must be less than 90 deg either way, found {draft:g} deg",
                               help="draft tilts each side away from square to the sketch: at 90 deg the sides would lie flat")
            if draft > 0 and not a.get("closes"):
                inset = h * math.tan(math.radians(draft))
                if not _shapes.inset_fits(s, inset, cq):
                    limit = _shapes.inset_limit(s, inset, cq)
                    reach = limit / math.tan(math.radians(draft))
                    most = math.degrees(math.atan(limit / h))
                    raise CadError("CAD_INVALID", f"a {draft:g} deg draft closes this outline up {reach:.3g} mm from the "
                                   f"sketch, before the {h:g} mm height",
                                   help=f"make the extrude less than {reach:.3g} mm tall, use less than {most:.3g} deg of draft, "
                                        "or add closes: true to let the sides meet")
            try:
                out = s.draw(wp).extrude(h, taper=draft) if draft else s.draw(wp).extrude(h)
                out.val()
            except Exception as err:
                raise CadError("CAD_OPERATION_FAILED", f"extrude with {draft:g} deg of draft failed ({err})",
                               help="draft that narrows the outline to nothing before the end cannot work")
            return PartVal(out)
        if op == "revolve":
            s = a["sketch"]
            ang = 360.0 if a.get("angle") is None else a["angle"].n * 180 / math.pi
            if not 0 < ang <= 360 + 1e-9:
                raise CadError("CAD_INVALID", f"revolve angle must be more than 0 deg and at most 360 deg, found {ang:g} deg")
            if s.xmin_mm < -1e-9:
                raise CadError("CAD_INVALID", f"the profile crosses the axis (it reaches x = {s.xmin_mm:g} mm)",
                               help="cad.revolve spins the sketch around the Z axis: x is the radius, y the height; "
                                    "keep every point at x >= 0")
            # XZ workplane: sketch x is the radius (global X), sketch y the height (global Z); axis = global Z. On a
            # plane given by its frame (cad.on origin:, x:, normal:) the axis is the sketch's own y through its origin.
            wp = cq.Workplane(_shapes.plane(*s.plane)) if s.plane[0] == "frame" else cq.Workplane("XZ")
            return PartVal(s.draw(wp).revolve(min(ang, 360.0), (0, 0, 0), (0, 1, 0)))
        if op in ("pocket", "slot"):
            return _cut_feature(op, a, cq)
        if op == "collision":
            return _collision_view(a, cq)
        if op == "board":
            from .std_pcb import board_part
            return board_part(a["snapshot"])
        if op == "opening":
            from .std_pcb import PcbError
            snap = a["snapshot"]
            try:
                x, y, z, _, side = snap.component_pose(a["component"])
            except PcbError as err:
                raise CadError(err.code, str(err)) from None
            w, h, d = _mm(a["width"]), _mm(a["height"]), _mm(a["depth"])
            off = _mm(a["offset"]) if a.get("offset") is not None else 0.0
            dx, dy = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}[a["facing"]]
            sx, sy = (d, w) if dx else (w, d)
            zc = z + h / 2 if side == "top" else z - h / 2
            cx, cy = x + dx * (off + d / 2), y + dy * (off + d / 2)
            return PartVal(cq.Workplane("XY").box(sx, sy, h).translate((cx, cy, zc)))
        if op == "as_built":
            return _as_built(a)
        if op in ("fillet", "chamfer"):
            p = a["part"]
            size = _mm(a["radius" if op == "fillet" else "size"])
            if size <= 0:
                raise CadError("CAD_INVALID", f"{op} size must be positive")
            solid = p.shape.val()
            chosen = _select_edges(p, a["edges"], cq)
            uneven = op == "chamfer" and (a.get("size2") is not None or a.get("angle") is not None)
            if op == "chamfer" and a.get("size2") is not None and a.get("angle") is not None:
                raise CadError("CAD_INVALID", "a chamfer takes size2: or angle:, not both")
            if uneven and a.get("on") in (None, "none"):
                raise CadError("CAD_INVALID", "a chamfer of two distances or of a distance and an angle needs on:",
                               help='on: names the face size is measured on, by the way it faces: on: "-z" for the '
                                    "face of each edge that faces down")
            if op == "chamfer" and a.get("size2") is not None and _mm(a["size2"]) <= 0:
                raise CadError("CAD_INVALID", "chamfer size2 must be positive")
            if op == "chamfer" and a.get("angle") is not None and not 0 < a["angle"].n < math.pi / 2:
                raise CadError("CAD_INVALID", f"a chamfer's angle must be between 0 and 90 deg, found "
                               f"{math.degrees(a['angle'].n):g} deg")
            try:
                if uneven:
                    new = _uneven_chamfer(solid, chosen, size, a, cq)
                else:
                    new = solid.fillet(size, chosen) if op == "fillet" else solid.chamfer(size, None, chosen)
                if not new.isValid():
                    raise ValueError("invalid result")
            except Exception as err:  # OCC raises various errors for impossible fillets and chamfers
                walls = (" For thin walls standing on a base (blades on a hub, ribs, fins), build the fillet with "
                         "cad.root_fillet(base:, walls:, radius:) before joining them.") if a["edges"] == "concave" else ""
                raise CadError("CAD_OPERATION_FAILED", f"{op} of {size:g} mm failed on {len(chosen)} edge(s) ({err})",
                               help=f"a {op} must be smaller than the faces next to the edges it changes.{walls}")
            feats = dict(p.features)
            if a.get("name"):  # a named fillet or chamfer is a feature that later steps can refer to
                from .evaluator import Q
                nm = a["name"]
                if nm in feats:
                    raise CadError("FEATURE_DUPLICATE", f"the part already has a feature named '{nm}'")
                zero = Q(0.0, units.dim(L=1))
                dim = a["radius" if op == "fillet" else "size"]
                feats[nm] = FeatureVal(nm, op, zero, zero, radius=dim if op == "fillet" else None,
                                       size=dim if op == "chamfer" else None)
            return PartVal(cq.Workplane("XY").newObject([new]), feats)
        if op == "root_fillet":
            from .cad_shapes import root_fillet

            r = _mm(a["radius"])
            if r <= 0:
                raise CadError("CAD_INVALID", "root_fillet radius must be positive")
            try:
                shape, _ = root_fillet(a["base"].shape.val(), a["walls"].shape.val(), r, cq)
            except ValueError as err:
                raise CadError("CAD_OPERATION_FAILED", f"root_fillet: {err}",
                               help="each wall must have two parallel flat sides and stand on the base") from None
            feats = dict(a["base"].features)
            feats.update(a["walls"].features)
            return PartVal(cq.Workplane("XY").newObject([shape]), feats)
        if op in ("union", "cut"):
            pa: PartVal = a["a"]
            pb: PartVal = a["b"]
            from .cad_shapes import boolean

            shape = boolean(pa.shape, pb.shape, op)
            feats = dict(pa.features)
            if op == "union":
                feats.update(pb.features)
            return PartVal(shape, feats)
        if op == "intersect":
            from .cad_shapes import boolean

            shape = boolean(a["a"].shape, a["b"].shape, "common")
            solids = shape.val().Solids() if shape.vals() else []
            if not solids or sum(s.Volume() for s in solids) <= 1e-9:
                raise CadError("CAD_OPERATION_FAILED", "the two parts do not overlap, so they share nothing",
                               help="cad.intersect keeps only the space inside both parts")
            return PartVal(shape, {})
        if op == "fillet_edges":
            p = a["part"]
            r = _mm(a["radius"])
            try:
                shape = p.shape.edges("|Z").fillet(r)
                shape.val()
            except Exception as err:  # OCC raises various errors for impossible fillets
                raise CadError("CAD_OPERATION_FAILED", f"fillet of {r:g} mm failed on this part ({err})",
                               help="a fillet radius must be smaller than half the thinnest wall it rounds")
            return PartVal(shape, dict(p.features))
        if op == "holes":
            p = a["part"]
            for i, (x, y) in enumerate(a["at"], 1):
                b = {k: v for k, v in a.items() if k != "at"}
                p = _run("hole", dict(b, part=p, x=x, y=y, name=f"{a['name']}_{i}"), q_add, zero_length)
            return p
        if op == "hole" and (a.get("along") is not None or a.get("z") is not None):
            return _hole_along(a, lambda b: _run("hole", b, q_add, zero_length), zero_length)
        if op == "hole" and a.get("face") not in (None, "+z"):
            # on another face: the part turned so that face is on top, the hole made there, and turned back
            from .cad_shapes import _face_plane

            p = a["part"]
            _, origin, x_dir, normal = _face_plane(p, a["face"], CadError)
            loc = cq.Location(cq.Plane(origin=origin, xDir=x_dir, normal=normal))
            local = PartVal(cq.Workplane("XY").newObject([p.shape.val().moved(loc.inverse)]))
            got = _run("hole", dict(a, part=local, face=None), q_add, zero_length)
            f = got.features[a["name"]]
            feats = dict(p.features)
            feats[a["name"]] = replace(f, tool=f.tool.moved(loc), axis=tuple(float(c) for c in normal))
            return PartVal(cq.Workplane("XY").newObject([got.shape.val().moved(loc)]), feats)
        if op == "hole":
            p = a["part"]
            thread = None
            if (a.get("diameter") is None) == (a.get("thread") is None):
                raise CadError("CAD_INVALID", f"hole '{a['name']}' needs a diameter: or a thread:, one of them",
                               help='a plain hole is `diameter: 3.4 mm`; a tapped one `thread: "M3"`, drilled for it')
            if a.get("thread") is not None:
                thread, a = _tapped(a)
            x, y, d = _mm(a["x"]), _mm(a["y"]), _mm(a["diameter"])
            if d <= 0:
                raise CadError("CAD_INVALID", "hole diameter must be positive")
            plain = all(a.get(k) is None for k in ("depth", "counterbore", "counterbore_depth", "countersink"))
            tool = None
            meets = None if plain else _drill_meets(p, x, y)
            if not plain:
                tool, head = _hole_tool(p, a, x, y, d, meets, cq)
            _check_hole_inside(p, a["name"], x, y, d if plain else max(d, head), meets)
            before = p.shape.val().Volume()
            if plain:
                shape = (p.shape.faces(">Z").workplane(centerOption="ProjectedOrigin", origin=(0, 0, 0))
                         .pushPoints([(x, y)]).hole(d))
            else:
                shape = p.shape.cut(cq.Workplane("XY").newObject([tool]))
            if shape.val().Volume() >= before - 1e-9:
                raise CadError("FEATURE_INVALID",
                               f"hole '{a['name']}' at ({x:g} mm, {y:g} mm) does not cut the part",
                               help=_extent_hint(p))
            feats = dict(p.features)
            bb = exact_box(p.shape.val())  # type: ignore[attr-defined]
            if tool is None:
                tool = cq.Solid.makeCylinder(d / 2, bb.zlen + 2, cq.Vector(x, y, bb.zmin - 1))
            feats[a["name"]] = FeatureVal(a["name"], "bore", a["x"], a["y"], a["diameter"], tool=tool,
                                          depth=a.get("depth"), thread=thread)
            return PartVal(shape, feats)
        if op == "import_step":
            try:
                w = cq.importers.importStep(a["path"])
                solids = w.solids().vals()
            except Exception as err:  # OCC reports unreadable files in several ways
                raise CadError("CAD_IMPORT_FAILED", f"could not read {Path(a['path']).name}: {err}")
            if not solids:
                raise CadError("CAD_IMPORT_FAILED", f"{Path(a['path']).name} holds no solid",
                               help="export the part as a solid body, not surfaces or a sketch")
            shape = solids[0] if len(solids) == 1 else cq.Compound.makeCompound(solids)
            return PartVal(cq.Workplane("XY").newObject([shape]))
        if op == "bore":
            return _find_bore(a["part"], [_mm(v) for v in a["near"]], a["name"], a["near"], cq)
        if op == "volume":
            return a["part"].volume_m3()
        if op == "bounds":
            return part_bounds(a["part"])
        if op == "drop":
            return drop_lines(a["part"], [(_mm(x), _mm(y)) for x, y in a["from"]], [(_mm(x), _mm(y)) for x, y in a["to"]],
                              _mm(a["radius"]), bool(a.get("ball", True)), _mm(a["tolerance"]) if "tolerance" in a else 0.005,
                              _mm(a["step"]) if "step" in a else 0.5, _mm(a["floor"]) if "floor" in a else None,
                              [float(x.n) for x in a["spin"]] if "spin" in a else None,
                              _mm(a["corner"]) if "corner" in a else None)
        if op == "triangles":
            tol = _mm(a["tolerance"]) if "tolerance" in a else 0.05
            if tol <= 0:
                raise CadError("CAD_INVALID", "cad.triangles' tolerance must be positive")
            return [[[round(float(c), 6) for c in pt] for pt in tri] for tri in triangles(a["part"], tol)]
        if op == "section":
            return section_rings(a["part"], _mm(a["y"]) if "y" in a else 0.0,
                                 _mm(a["tolerance"]) if "tolerance" in a else 0.001)
        if op == "mass":
            return a["part"].volume_m3()  # multiplied by density by the caller (keeps units/tolerance)
    except CadError:
        raise
    except Exception as err:  # pragma: no cover - unexpected kernel failure
        raise CadError("CAD_OPERATION_FAILED", f"cad.{op} failed: {err}") from err
    raise AssertionError(op)


def section_rings(p: "PartVal", at_y: float, tol: float) -> list:
    """The part cut by the plane y = at_y (mm), seen from the front: the cut faces' rings of (x, z) points (outer
    and inner alike, filled even-odd), each curve within `tol` mm of its chords, in blueprint.canonical_rings' order.
    The points are rounded to 1e-9 mm, so the two compilers' sums of them agree."""
    from . import blueprint

    if tol <= 0:
        raise CadError("CAD_INVALID", "a section's tolerance must be positive")
    _, rings = blueprint.section_cut(p.shape.val(), at_y, tol)
    if not rings:
        raise CadError("CAD_INVALID", f"the plane y = {at_y:g} mm does not cut the part",
                       help="cut it where it has material, e.g. through its middle")
    return [[(round(x, 9), round(z, 9)) for x, z in ring] for ring in rings]


def part_bounds(p: "PartVal") -> list:
    """The part's exact box (mm): [[x, y, z] lowest, [x, y, z] highest], from its curves and surfaces themselves
    rather than the loose box Open CASCADE keeps. Rounded to 1e-6 mm."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(p.shape.val().wrapped, box, False, False)
    x0, y0, z0, x1, y1, z1 = box.Get()
    return [[round(x0, 6), round(y0, 6), round(z0, 6)], [round(x1, 6), round(y1, 6), round(z1, 6)]]


def triangles(p: "PartVal", deflection: float):
    """The part's surface as triangles (n, 3, 3) in mm, no point of a face further than `deflection` mm from them.
    A copy of the shape is meshed afresh with an absolute deflection: CadQuery's tessellate() takes its tolerance
    as relative to each edge, and keeps whatever coarser mesh the shape already carries."""
    import numpy as np
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    shape = BRepBuilderAPI_Copy(p.shape.val().wrapped, True, False).Shape()
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.5, False)
    out = []
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        face = TopoDS.Face_s(ex.Current())
        loc = TopLoc_Location()
        poly = BRep_Tool.Triangulation_s(face, loc)
        if poly is not None:
            trsf = loc.Transformation()
            nodes = [poly.Node(i).Transformed(trsf) for i in range(1, poly.NbNodes() + 1)]
            xyz = [None] + [(n.X(), n.Y(), n.Z()) for n in nodes]
            reverse = face.Orientation() == TopAbs_REVERSED
            tris = []
            for i in range(1, poly.NbTriangles() + 1):
                n1, n2, n3 = poly.Triangle(i).Get()
                tris.append([n1, n3, n2] if reverse else [n1, n2, n3])
            if poly.HasUVNodes():
                # every tied diagonal settled as the STL writer settles it, so a toolpath that follows the mesh
                # (cad.drop, std.mill3d) is the same whichever Open CASCADE meshed it
                uv = [None] + [(poly.UVNode(i).X(), poly.UVNode(i).Y()) for i in range(1, poly.NbNodes() + 1)]
                tris = _ties_settled(xyz, uv, tris)
            pts = np.array([(0.0, 0.0, 0.0)] + xyz[1:])
            out.append(pts[np.array(tris, dtype=np.int64)])
        ex.Next()
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def drop_lines(p: "PartVal", starts: list, ends: list, radius: float, ball: bool, tol: float, step: float, floor, spins=None,
               corner=None) -> list:
    """Drop-cutter along lines (cad_drop): for each line from starts[i] to ends[i] (mm, seen from above), the tip of
    a ball-nose (or flat) end mill of the radius where it first touches the part, as [x, y, z] points no further
    than `tol` from the true heights between them. Where nothing is under the tool its tip is at `floor` (the
    part's bottom by default). The part is triangulated to a quarter of `tol`. Rounded to 1e-6 mm.

    spins[i] (radians, one per line): the part turned that far about the x axis first, as a rotary A axis along x
    turns it (anticlockwise seen from +x), the tool still lowered straight down; the floor by default is then the
    lowest corner of the turned triangles. The turned corners are rounded to 1e-9 mm, so both compilers turn them
    alike.

    corner (mm): a bull-nose, its corner rounded to that radius (no more than the radius; equal to it is the ball)."""
    import numpy as np

    from . import cad_drop

    if len(starts) != len(ends):
        raise CadError("CAD_INVALID", f"cad.drop needs as many ends as starts ({len(starts)} and {len(ends)})")
    if spins is not None and len(spins) != len(starts):
        raise CadError("CAD_INVALID", f"cad.drop needs a spin for each line ({len(starts)} lines and {len(spins)} spins)")
    if radius <= 0 or tol <= 0 or step <= 0:
        raise CadError("CAD_INVALID", "cad.drop's radius, tolerance and step must be positive")
    if corner is not None:
        if corner <= 0 or corner > radius:
            raise CadError("CAD_INVALID", "cad.drop's corner must be more than 0 and no more than the radius",
                           help="a corner equal to the radius is a ball-nose; leave it out for a flat or ball end mill")
        ball, corner = (True, None) if corner == radius else (False, corner)
    tris = triangles(p, tol / 4.0)
    indexes: dict = {}

    def index_for(spin):
        if spin not in indexes:
            here = spun(tris, spin) if spin != 0.0 else tris
            low = (part_bounds(p)[0][2] if spin == 0.0 else (round(float(here[:, :, 2].min()), 6) if len(here) else 0.0)) if floor is None else floor
            indexes[spin] = (cad_drop.Index(here, radius) if len(here) else None, low)
        return indexes[spin]

    out = []
    for k, ((x0, y0), (x1, y1)) in enumerate(zip(starts, ends)):
        index, low = index_for(float(spins[k]) if spins is not None else 0.0)
        if index is None:
            pts = [[x0, y0, low], [x1, y1, low]]
        else:
            pts = cad_drop.along(index, (x0, y0, x1, y1), radius, ball, step, tol, low, corner)
        out.append([[round(x, 6), round(y, 6), round(z, 6)] for x, y, z in pts])
    return out


def spun(tris, a: float):
    """Triangles (n, 3, 3) turned a radians about the x axis (anticlockwise seen from +x), each coordinate rounded
    to 1e-9 mm as floor(v * 1e9 + 0.5) / 1e9 (as compiler/src/cad.dp turns them)."""
    import numpy as np

    c, s = math.cos(a), math.sin(a)
    y, z = tris[:, :, 1], tris[:, :, 2]
    out = tris.copy()
    out[:, :, 1] = np.floor((y * c - z * s) * 1e9 + 0.5) / 1e9
    out[:, :, 2] = np.floor((y * s + z * c) * 1e9 + 0.5) / 1e9
    return out


def _find_bore(p: PartVal, near: list, name: str, near_q: list, cq) -> PartVal:
    """The bore at `near` (mm): of the cylindrical hole surfaces whose axis passes near the point, the one whose
    surface is nearest it (a point on the bore's wall, or on its axis). An axis is a line through the whole part, so
    the axis alone would pick a hole that only points this way, e.g. a cylinder bore aimed at a crank's line bore.
    Its feature records the point on the axis nearest `near`, the diameter and the axis."""
    from .evaluator import Q

    if name in p.features:
        raise CadError("FEATURE_DUPLICATE", f"the part already has a feature named '{name}'")
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    found = []  # (distance from near to the axis, radius, point on the axis, axis direction, distance to the face)
    point = cq.Vertex.makeVertex(*near)
    solid = p.shape.val()
    for f in solid.Faces():
        if f.geomType() != "CYLINDER":
            continue
        # Through the face adaptor: a cut at an angle can leave the cylinder as a trimmed surface, whose own
        # geometry has no .Cylinder(); the adaptor reads the cylinder underneath either way.
        cyl = BRepAdaptor_Surface(f.wrapped).Cylinder()
        loc, d = cyl.Location(), cyl.Axis().Direction()
        o = (loc.X(), loc.Y(), loc.Z())
        u = (d.X(), d.Y(), d.Z())
        c = f.Center()
        foot = _on_axis(o, u, (c.x, c.y, c.z))
        if solid.isInside(cq.Vector(*foot)):
            continue  # material on its axis: a boss or a rounded edge, not a hole
        at = _on_axis(o, u, near)
        dist = math.dist(at, near)
        found.append((dist, cyl.Radius(), at, u, f.distance(point)))
    holes = [h for h in found if h[0] <= h[1] * 1.5 + 1.0]
    if not holes:
        where = "; ".join(f"diameter {2 * r:.4g} mm through ({a[0]:.4g}, {a[1]:.4g}, {a[2]:.4g})"
                          for _, r, a, _, _ in sorted(found)[:6]) or "none"
        raise CadError("FEATURE_INVALID", f"bore '{name}': no hole's axis passes near ({near[0]:g}, {near[1]:g}, "
                       f"{near[2]:g}) mm", help=f"holes in this part: {where}")
    dist, r, at, u, _ = min(holes, key=lambda h: (round(h[4], 6), h[0], h[1]))
    L = units.dim(L=1)
    mm = units.lookup("mm")
    bb = exact_box(p.shape.val())
    span = math.dist((bb.xmin, bb.ymin, bb.zmin), (bb.xmax, bb.ymax, bb.zmax)) + 2
    start = cq.Vector(*(a - k * span / 2 for a, k in zip(at, u)))
    tool = cq.Solid.makeCylinder(r, span, start, cq.Vector(*u))
    axis = tuple(round(k, 12) + 0.0 for k in u)
    if axis[2] < 0 or (axis[2] == 0 and (axis[1] < 0 or (axis[1] == 0 and axis[0] < 0))):
        axis = tuple(-k + 0.0 for k in axis)  # a bore has no direction: report it the same way every time
    feats = dict(p.features)
    feats[name] = FeatureVal(name, "bore", Q(at[0] / 1000, L, None, mm), Q(at[1] / 1000, L, None, mm),
                             Q(2 * r / 1000, L, None, mm), tool=tool, axis=axis)
    return PartVal(p.shape, feats, p.material)


def _on_axis(o, u, q) -> tuple:
    t = sum((a - b) * k for a, b, k in zip(q, o, u))
    return tuple(b + t * k for b, k in zip(o, u))


def _collision_view(a: dict, cq) -> ViewVal:
    from .evaluator import Q

    p: PartVal = a["part"]
    method = a.get("method") or "mesh"
    tol_mm = _mm(a["tolerance"]) if a.get("tolerance") is not None else 0.5
    if tol_mm <= 0:
        raise CadError("CAD_INVALID", "a collision view's tolerance must be positive")
    if method == "box":
        # the exact box: BoundingBox() takes a triangulation when the shape has one, so a part already written
        # to STL (meshed in place) would give a box larger by the mesh's deflection
        x0, y0, z0, x1, y1, z1 = exact_bbox(p.shape.val())
        shape = cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0).translate(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
        approx, bound = "axis-aligned bounding box: contains the part; no distance bound", None
    else:
        verts, tris = p.shape.val().copy().tessellate(tol_mm, 0.2)  # a copy: never touch the design shape
        faces = [cq.Face.makeFromWires(cq.Wire.makePolygon([verts[i] for i in t], close=True)) for t in tris]
        shape = cq.Workplane("XY").newObject([cq.Solid.makeSolid(cq.Shell.makeShell(faces))])
        approx = f"triangle mesh, {len(tris)} triangles, chordal deviation at most {tol_mm:g} mm"
        bound = Q(tol_mm / M_TO_MM, units.dim(L=1), None, units.lookup("mm"))
    rev_src = revision(p)
    tag = "box" if method == "box" else f"mesh-{tol_mm:g}"
    return ViewVal("collision", rev_src, f"{rev_src}-collision-{tag}", approx, bound, shape)


def _as_built(a: dict) -> ViewVal:
    base = a["part"]
    f: FeatureVal = a["feature"]
    if isinstance(base, PartVal):
        nominal, feats, rev_src, sources = base, dict(base.features), revision(base), []
    else:
        nominal, feats, rev_src, sources = base, dict(base.features), base.source_rev, [base.measured_from]
    if f.name not in feats:
        raise CadError("FEATURE_REFERENCE_INVALID", f"feature '{f.name}' is not on this part")
    allowed = FEATURE_DIMENSIONS.get(f.kind, ())
    changes = {k: a[k] for k in ("x", "y", "diameter", "width", "length", "depth") if a.get(k) is not None}
    wrong = [k for k in changes if k not in allowed]
    if wrong:
        raise CadError("CAD_INVALID", f"a {f.kind} has {', '.join(allowed)}; it has no {', '.join(wrong)}")
    if not changes:
        raise CadError("CAD_INVALID", f"as_built: give at least one measured dimension of '{f.name}'")
    feats[f.name] = replace(feats[f.name], **changes)
    shape = nominal.shape
    src = ", ".join(s for s in sources + [a["source"]] if s)
    view = ViewVal("measured", rev_src, "", f"design geometry with measured {f.name} " + ", ".join(changes),
                   None, shape, feats, src)
    view.rev = f"{rev_src}-measured-{revision_of_features(feats)}"
    return view


def revision_of_features(feats: dict) -> str:
    import hashlib

    from .evaluator import value_key

    return hashlib.sha256(repr(sorted((n, value_key(f)) for n, f in feats.items())).encode()).hexdigest()[:8]


def _sketch(op: str, a: dict, zero) -> SketchVal:
    from .evaluator import Q, qmul

    x, y = a.get("x") or zero, a.get("y") or zero
    cx, cy = _mm(x), _mm(y)
    if op == "rect":
        w, h = _mm(a["width"]), _mm(a["height"])
        if w <= 0 or h <= 0:
            raise CadError("CAD_INVALID", "rectangle width and height must be positive")
        return SketchVal("rect", lambda wp: wp.pushPoints([(cx, cy)]).rect(w, h), x, y, a["width"], a["height"], cx - w / 2)
    if op == "circle":
        r = _mm(a["radius"])
        if r <= 0:
            raise CadError("CAD_INVALID", "circle radius must be positive")
        d = qmul(a["radius"], Q(2.0, units.DIMLESS))
        return SketchVal("circle", lambda wp: wp.pushPoints([(cx, cy)]).circle(r), x, y, d, d, cx - r)
    pts = [(_mm(px), _mm(py)) for px, py in a["points"]]
    if len(pts) < 3:
        raise CadError("CAD_INVALID", f"a polygon needs at least 3 points, found {len(pts)}")
    if len(set(pts)) != len(pts):
        raise CadError("CAD_INVALID", "a polygon repeats a point; list each corner once (it closes itself)")
    why = _shapes.edges_cross(pts, "the polygon")
    if why:
        raise CadError("CAD_INVALID", why, help=_shapes.CROSS_HELP)
    area2 = sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts)))
    if abs(area2) < 1e-9:
        raise CadError("CAD_INVALID", "the polygon's points are in a line, so it has no area")
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    L = units.dim(L=1)

    def mm(v):
        return Q(v / M_TO_MM, L)

    return SketchVal("polygon", lambda wp: wp.polyline(pts).close(), mm((min(xs) + max(xs)) / 2),
                     mm((min(ys) + max(ys)) / 2), mm(max(xs) - min(xs)), mm(max(ys) - min(ys)), min(xs))


def _cut_feature(op: str, a: dict, cq) -> PartVal:
    """pocket / slot: cut down from the part's top face, `depth` deep (through the part when omitted)."""
    from .evaluator import Q

    p: PartVal = a["part"]
    name = a["name"]
    bb = exact_box(p.shape.val())  # type: ignore[attr-defined]
    through = a.get("depth") is None
    depth = bb.zlen if through else _mm(a["depth"])
    if depth <= 0:
        raise CadError("CAD_INVALID", f"{op} '{name}': depth must be positive")
    if depth > bb.zlen + 1e-9:
        raise CadError("FEATURE_INVALID", f"{op} '{name}' is {depth:g} mm deep but the part is only "
                       f"{bb.zlen:g} mm thick", help="leave out depth: to cut all the way through")
    z0 = bb.zmin - 1 if through else bb.zmax - depth
    height = bb.zmax + 1 - z0
    wp = cq.Workplane("XY").workplane(offset=z0)
    if op == "pocket":
        s: SketchVal = a["sketch"]
        tool = s.draw(wp).extrude(height).val()
        x, y, w, ln = s.x, s.y, s.width, s.height
    else:
        length, width = _mm(a["length"]), _mm(a["width"])
        if width <= 0 or length < width:
            raise CadError("CAD_INVALID", f"slot '{name}': width must be positive and length (end to end) "
                           "at least the width")
        ang = 0.0 if a.get("angle") is None else a["angle"].n * 180 / math.pi
        tool = wp.center(_mm(a["x"]), _mm(a["y"])).slot2D(length, width, ang).extrude(height).val()
        x, y, w, ln = a["x"], a["y"], a["width"], a["length"]
    before = p.shape.val().Volume()
    shape = p.shape.cut(cq.Workplane("XY").newObject([tool]))
    if shape.val().Volume() >= before - 1e-9:
        raise CadError("FEATURE_INVALID", f"{op} '{name}' does not cut the part", help=_extent_hint(p))
    d = Q(depth / M_TO_MM, units.dim(L=1)) if through else a["depth"]
    feats = dict(p.features)
    outline = a["sketch"].kind if op == "pocket" else "slot"
    ang_rad = 0.0 if op == "pocket" or a.get("angle") is None else a["angle"].n
    feats[name] = FeatureVal(name, op, x, y, width=w, length=ln, depth=d, tool=tool, outline=outline, angle=ang_rad)
    return PartVal(shape, feats)


def _surface(tool):
    """The boundary of a feature's cut volume (distance to a solid is 0 everywhere inside it)."""
    import cadquery as cq

    return cq.Compound.makeCompound(tool.Faces())


def _on(surface, point) -> bool:
    import cadquery as cq

    return surface.distance(cq.Vertex.makeVertex(*point.toTuple())) < 1e-4


def _feature_faces(solid, f: FeatureVal) -> tuple[float, int]:
    """(area, connected pieces) of the part's faces that lie on the feature's cut surface."""
    surf = _surface(f.tool)
    faces = [fc for fc in solid.Faces()
             if all(_on(surf, fc.positionAt(u, v)) for u, v in ((0.5, 0.5), (0.25, 0.25), (0.75, 0.75)))]
    if not faces:
        return 0.0, 0
    parent = list(range(len(faces)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    edges = [[e for e in fc.Edges()] for fc in faces]
    for i in range(len(faces)):
        for j in range(i + 1, len(faces)):
            if any(ei.isSame(ej) for ei in edges[i] for ej in edges[j]):
                parent[find(i)] = find(j)
    return sum(fc.Area() for fc in faces), len({find(i) for i in range(len(faces))})


def _check_lineage(op: str, before: PartVal, after: PartVal) -> None:
    """Spec 7.3: an edit that removes or splits a named feature invalidates it, and says so;
    no nearby face is ever substituted."""
    old, new = before.shape.val(), after.shape.val()
    for name, f in before.features.items():
        if f.tool is None or name not in after.features:
            continue
        area0, pieces0 = _feature_faces(old, f)
        if area0 <= 0:
            continue
        area1, pieces1 = _feature_faces(new, after.features[name])
        if area1 <= 1e-9:
            raise CadError("FEATURE_REMOVED", f"cad.{op} removes feature '{name}' entirely",
                           help="references to it would have nothing to point to; change the operation so it "
                                "leaves the feature, or build the feature after it")
        if pieces1 > pieces0:
            raise CadError("FEATURE_SPLIT", f"cad.{op} splits feature '{name}' into {pieces1} separate pieces",
                           help="a split feature has no single meaning (which piece is the bore?); "
                                "move one of the cuts so they do not cross")


def own_feature(part: PartVal, f: FeatureVal, what: str) -> None:
    """A feature passed with a part must be that part's own feature, not one of another part that happens
    to share its name (names are checked before running; this checks the actual feature)."""
    from .evaluator import value_key

    mine = part.features.get(f.name)
    if mine is f:
        return
    if mine is None or value_key(mine) != value_key(f):
        raise CadError("FEATURE_REFERENCE_INVALID",
                       f"{what}: feature '{f.name}' belongs to a different part than the one given",
                       help=f"use this part's own feature: part.features.{f.name}")


def _select_edges(p: PartVal, sel, cq) -> list:
    solid = p.shape.val()
    edges = solid.Edges()
    bb = exact_box(solid)
    if isinstance(sel, FeatureVal):
        own_feature(p, sel, "edges")
        if sel.tool is None:
            raise CadError("CAD_INVALID", f"feature '{sel.name}' has no recorded geometry to select edges from")
        surf = _surface(sel.tool)
        chosen = [e for e in edges if _on(surf, e.positionAt(0.5))]
        what = f"feature '{sel.name}'"
    elif isinstance(sel, EdgesAt):
        chosen = []
        for pt in sel.points:
            v = cq.Vertex.makeVertex(*pt)
            on = [e for e in edges if e.distance(v) < 1e-4]
            if len(on) != 1:
                where = ", ".join(f"{c:g}" for c in pt)
                raise CadError("EDGE_SELECTION_INVALID",
                               (f"the point [{where}] mm is on no edge of the part" if not on else
                                f"the point [{where}] mm is on {len(on)} edges of the part, not one"),
                               help="each point of cad.edges_at must lie on exactly one edge of the part it is used "
                                    "on: a point off every edge usually means a dimension changed since the points "
                                    "were written")
            chosen += [e for e in on if e not in chosen]
        what = "the given points"
    elif sel == "all":
        chosen, what = list(edges), "the part"
    elif sel in ("top", "bottom"):
        z = bb.zmax if sel == "top" else bb.zmin
        chosen = [e for e in edges
                  if all(abs(v.z - z) < 1e-6 for v in (e.startPoint(), e.endPoint(), e.positionAt(0.5)))]
        what = f"the {sel} face"
    elif sel in ("vertical", "|x", "|y", "|z"):
        k = {"vertical": 2, "|x": 0, "|y": 1, "|z": 2}[sel]
        chosen = [e for e in edges if e.geomType() == "LINE" and _along(e, k)]
        what = f"the part (edges along {'xyz'[k]})"
    elif sel in ("+x", "-x", "+y", "-y", "+z", "-z"):
        k = "xyz".index(sel[1])
        lim = (bb.xmax, bb.ymax, bb.zmax)[k] if sel[0] == "+" else (bb.xmin, bb.ymin, bb.zmin)[k]
        chosen = [e for e in edges if all(abs((v.x, v.y, v.z)[k] - lim) < 1e-6
                                          for v in (e.startPoint(), e.endPoint(), e.positionAt(0.5)))]
        what = f"the {sel} side"
    elif sel in ("convex", "concave"):
        from .cad_shapes import convexity

        kinds = convexity(solid, edges, cq)
        chosen = [e for e in edges if kinds.get(id(e)) == sel]
        what = f"the part ({sel} edges)"
    elif sel == "circular":
        chosen, what = [e for e in edges if e.geomType() == "CIRCLE"], "the part (round edges)"
    else:  # straight
        chosen, what = [e for e in edges if e.geomType() == "LINE"], "the part (straight edges)"
    if not chosen:
        raise CadError("CAD_INVALID", f"no edges found on {what}")
    return chosen


def _uneven_chamfer(solid, edges: list, size: float, a: dict, cq):
    """A chamfer of two distances or of a distance and an angle: at each edge `size` is measured on the face whose
    outward normal at the edge's middle is nearest the direction `on` names."""
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

    want = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1),
            "-z": (0, 0, -1)}[a["on"]]
    faces_of = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(solid.wrapped, TopAbs_EDGE, TopAbs_FACE, faces_of)
    mk = BRepFilletAPI_MakeChamfer(solid.wrapped)
    for e in edges:
        mid = e.positionAt(0.5)
        best, score = None, -2.0
        for f in faces_of.FindFromKey(e.wrapped):
            face = cq.Face(f)
            n = face.normalAt(mid)
            s = n.x * want[0] + n.y * want[1] + n.z * want[2]
            if s > score + 1e-9:
                best, score = face, s
        if a.get("size2") is not None:
            mk.Add(size, _mm(a["size2"]), e.wrapped, best.wrapped)
        else:
            mk.AddDA(size, a["angle"].n, e.wrapped, best.wrapped)
    mk.Build()
    if not mk.IsDone():
        raise ValueError("the chamfer could not be made")
    return cq.Shape.cast(mk.Shape())


def _along(e, k: int) -> bool:
    a, b = e.startPoint(), e.endPoint()
    d = [b.x - a.x, b.y - a.y, b.z - a.z]
    return abs(d[k]) > 1e-6 and all(abs(d[i]) < 1e-6 for i in range(3) if i != k)


def _extent_hint(p: PartVal) -> str:
    bb = exact_box(p.shape.val())  # type: ignore[attr-defined]
    return (f"this part spans x {bb.xmin:g} to {bb.xmax:g} mm and y {bb.ymin:g} to {bb.ymax:g} mm. "
            "cad.box is centered on the origin; to measure from a corner, translate it "
            "(e.g. cad.translate(box, x: length / 2, y: width / 2))")


# ISO 261 coarse pitches and ISO 2306 tap drills (6H), mm: (pitch, tap drill)
METRIC_COARSE = {"M1.6": (0.35, 1.25), "M2": (0.4, 1.6), "M2.5": (0.45, 2.05), "M3": (0.5, 2.5), "M4": (0.7, 3.3),
                 "M5": (0.8, 4.2), "M6": (1.0, 5.0), "M8": (1.25, 6.8), "M10": (1.5, 8.5), "M12": (1.75, 10.2),
                 "M16": (2.0, 14.0), "M20": (2.5, 17.5)}


def _tapped(a: dict) -> tuple:
    """A tapped hole's thread (name, pitch, major diameter, thread depth) and its arguments with the tap drill's
    diameter and the drilled depth: a blind hole is drilled 3 pitches deeper than its thread, so the tap's lead
    and the chips have room below the last full thread."""
    import re

    from .evaluator import Q

    text = a["thread"].strip().replace("×", "x")
    m = re.fullmatch(r"M(\d+(?:\.\d+)?)(?:\s*x\s*(\d+(?:\.\d+)?))?", text)
    if not m:
        raise CadError("CAD_INVALID", f"hole '{a['name']}': {a['thread']!r} is not a metric thread",
                       help='write it as "M3" (ISO coarse pitch) or "M8x1" (a fine pitch)')
    major = float(m.group(1))
    name = f"M{m.group(1)}"
    if m.group(2):
        pitch = float(m.group(2))
        drill = round(major - pitch, 2)
    elif name in METRIC_COARSE:
        pitch, drill = METRIC_COARSE[name]
    else:
        raise CadError("CAD_INVALID", f"hole '{a['name']}': no ISO coarse pitch for {name}",
                       help=f"give the pitch: \"{name}x1\"; coarse pitches are known for "
                            + ", ".join(METRIC_COARSE))
    if drill <= 0 or pitch >= major / 2:
        raise CadError("CAD_INVALID", f"hole '{a['name']}': {a['thread']} is not a thread that can be tapped")
    b = dict(a)
    b["pitch"] = pitch
    b["diameter"] = Q(drill / M_TO_MM, units.dim(L=1))
    tdepth = None
    if a.get("depth") is not None:
        tdepth = _mm(a["depth"])
        b["depth"] = Q((tdepth + 3 * pitch) / M_TO_MM, units.dim(L=1))
    return (name + (f"x{fmt_mm(pitch)}" if m.group(2) else ""), pitch, major, tdepth), b


def fmt_mm(v: float) -> str:
    return f"{v:g}"


DRILL_POINT = 118.0  # degrees, a twist drill's: the cone at the bottom of a blind hole
COUNTERSINK = 90.0  # degrees, ISO metric flat heads (ISO 10642, ISO 7046)


def _drill_meets(p: PartVal, x: float, y: float) -> tuple | None:
    """The heights (mm) where a drill coming down at (x, y) first meets the part and where it leaves it for good,
    or None when nothing is under it. The part's own top or bottom when that is where it is."""
    import cadquery as cq

    bb = exact_box(p.shape.val())  # type: ignore[attr-defined]
    needle = cq.Solid.makeCylinder(NEEDLE, bb.zlen + 2, cq.Vector(x, y, bb.zmin - 1))
    met = p.shape.intersect(cq.Workplane("XY").newObject([needle]))
    if not met.vals() or not met.solids().vals() or met.val().Volume() < 1e-9:  # type: ignore[attr-defined]
        return None
    box = exact_box(met.val())
    return (box.zmax if bb.zmax - box.zmax > NEAR_FACE else bb.zmax,
            box.zmin if box.zmin - bb.zmin > NEAR_FACE else bb.zmin)


NEEDLE = 0.005  # mm: the radius of the line of material looked at along a drill's axis
NEAR_FACE = 1e-5  # mm: closer than this, a drill meets the part at its very top


def _hole_tool(p: PartVal, a: dict, x: float, y: float, d: float, meets: tuple | None, cq) -> tuple:
    """The volume a blind, counterbored or countersunk hole cuts, down from where the drill meets the part (`meets`,
    from _drill_meets), and the widest diameter it has at the face."""
    name = a["name"]
    bb = exact_box(p.shape.val())  # type: ignore[attr-defined]
    top, low = meets if meets is not None else (bb.zmax, bb.zmin)
    thick = top - low
    clear = bb.zmax - top  # how much of the part stands higher than the face the drill meets
    depth = None if a.get("depth") is None else _mm(a["depth"])
    if depth is not None:
        if depth <= 0:
            raise CadError("CAD_INVALID", f"hole '{name}': depth must be positive")
        if depth >= thick - 1e-9:
            raise CadError("FEATURE_INVALID", f"hole '{name}' is {depth:g} mm deep but the part is only "
                           f"{thick:g} mm thick", help="leave out depth: for a hole all the way through")
    cb, cbd, cs = (None if a.get(k) is None else _mm(a[k]) for k in ("counterbore", "counterbore_depth",
                                                                    "countersink"))
    if (cb is None) != (cbd is None):
        raise CadError("CAD_INVALID", f"hole '{name}': a counterbore needs both counterbore: (its diameter) and "
                       "counterbore_depth:")
    if cb is not None and cs is not None:
        raise CadError("CAD_INVALID", f"hole '{name}' has both a counterbore and a countersink",
                       help="a screw's head sits in one or the other: a counterbore for a cap screw, a countersink "
                            "for a flat head")
    head = d
    if cb is not None:
        if cb <= d or cbd <= 0:
            raise CadError("CAD_INVALID", f"hole '{name}': the counterbore (⌀{cb:g} mm) must be wider than the "
                           f"hole (⌀{d:g} mm) and its depth positive")
        if cbd >= (depth if depth is not None else thick) - 1e-9:
            raise CadError("FEATURE_INVALID", f"hole '{name}': the counterbore ({cbd:g} mm deep) leaves nothing of "
                           "the hole below it", help="make the counterbore shallower than the hole")
        head = cb
    if cs is not None:
        if cs <= d:
            raise CadError("CAD_INVALID", f"hole '{name}': the countersink (⌀{cs:g} mm at the face) must be wider "
                           f"than the hole (⌀{d:g} mm)")
        sink = (cs - d) / 2 / math.tan(math.radians(COUNTERSINK / 2))
        if sink >= (depth if depth is not None else thick) - 1e-9:
            raise CadError("FEATURE_INVALID", f"hole '{name}': the countersink is deeper than the hole")
        head = cs
    if depth is None:
        tool = cq.Solid.makeCylinder(d / 2, bb.zlen + 2, cq.Vector(x, y, bb.zmin - 1))
    else:
        tip = d / 2 / math.tan(math.radians(DRILL_POINT / 2))
        if depth + tip >= thick - 1e-6:
            what = (f"tapped {a['thread']} {_mm(a['depth']) - 3 * a['pitch']:g} mm deep, drilled {depth:g} mm"
                    if a.get("thread") else f"{depth:g} mm deep")
            raise CadError("FEATURE_INVALID", f"hole '{name}' ({what}) breaks through the bottom of the "
                           f"{thick:g} mm part with its drill's point ({tip:.2f} mm more)",
                           help="make it shallower, or leave out depth: for a hole all the way through")
        tool = cq.Solid.makeCylinder(d / 2, depth + clear + 1, cq.Vector(x, y, top - depth))
        tool = tool.fuse(cq.Solid.makeCone(0, d / 2, tip, cq.Vector(x, y, top - depth - tip)))
    if cb is not None:
        tool = tool.fuse(cq.Solid.makeCylinder(cb / 2, cbd + clear + 1, cq.Vector(x, y, top - cbd)))
    if cs is not None:
        sink = (cs - d) / 2 / math.tan(math.radians(COUNTERSINK / 2))
        tool = tool.fuse(cq.Solid.makeCone(d / 2, cs / 2 + 1, sink + 1, cq.Vector(x, y, top - sink)))
        if clear > 0:
            tool = tool.fuse(cq.Solid.makeCylinder(cs / 2, clear + 1, cq.Vector(x, y, top)))
    return tool.clean(), head


def hole_frame(along) -> tuple:
    """The plane a hole drilled along `along` starts on: its x direction and its normal (against the drill), unit
    vectors. Its x is the global x (or y, when the hole runs near x) made square to the normal."""
    n = tuple(-c for c in along)
    ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    dot = sum(r * c for r, c in zip(ref, n))
    x = tuple(r - dot * c for r, c in zip(ref, n))
    size = math.sqrt(sum(c * c for c in x))
    return tuple(c / size for c in x), n


def _hole_along(a: dict, hole, zero_length) -> PartVal:
    """cad.hole with z: and along:: the part turned so the hole's start is the origin and the drill points down Z,
    the hole made there, and turned back. The feature keeps its x and y and takes the plane's normal as its axis."""
    import cadquery as cq

    name = a["name"]
    if a.get("along") is None or a.get("z") is None:
        raise CadError("CAD_INVALID", f"hole '{name}': z: and along: go together, the point the hole starts at and "
                       "the way it is drilled", help="e.g. x: 10 mm, y: 0 mm, z: 20 mm, along: [0, 0.5, -0.866]")
    if a.get("face") is not None:
        raise CadError("CAD_INVALID", f"hole '{name}' takes face: or along:, not both",
                       help="face: drills square into a face facing +x ... -z; along: drills from a point any way")
    d = [float(getattr(c, "n", c)) for c in a["along"]]
    size = math.sqrt(sum(c * c for c in d))
    if size == 0.0:
        raise CadError("CAD_INVALID", f"hole '{name}': along: is [0, 0, 0], which has no direction",
                       help="give the way the drill goes, e.g. [0, 0, -1] straight down")
    x_dir, normal = hole_frame(tuple(c / size for c in d))
    origin = tuple(_mm(a[k]) for k in ("x", "y", "z"))
    p = a["part"]
    loc = cq.Location(cq.Plane(origin=origin, xDir=x_dir, normal=normal))
    local = PartVal(cq.Workplane("XY").newObject([p.shape.val().moved(loc.inverse)]))
    meets = _drill_meets(local, 0.0, 0.0)
    top = exact_box(local.shape.val()).zmax if meets is None else meets[0]  # type: ignore[attr-defined]
    at = ", ".join(f"{c:g}" for c in origin)
    if top > 1e-6:
        raise CadError("FEATURE_INVALID", f"hole '{name}' starts at ({at}) mm, but the part reaches {top:g} mm past "
                       "that point against along:", help="start the hole on the part's outermost face square to "
                                                         "along:, the face the drill meets first")
    if top < -1e-6:
        raise CadError("FEATURE_INVALID", f"hole '{name}' starts at ({at}) mm, {-top:g} mm off the part",
                       help="start the hole on the part's outermost face square to along:, the face the drill meets "
                            "first")
    got = hole(dict(a, part=local, x=zero_length, y=zero_length, z=None, along=None, face=None))
    f = got.features[name]
    feats = dict(p.features)
    feats[name] = replace(f, x=a["x"], y=a["y"], tool=f.tool.moved(loc), axis=tuple(float(c) for c in normal))
    return PartVal(cq.Workplane("XY").newObject([got.shape.val().moved(loc)]), feats)


def _check_hole_inside(p: PartVal, name: str, x: float, y: float, d: float, meets: tuple | None = None) -> None:
    """A named bore must be surrounded by material: reject holes outside the part or breaking its edge. Looked at
    half way up the part; where there is only air there (the foot of an angle bracket), where the drill meets it."""
    import cadquery as cq

    solid = p.shape.val()
    bb = exact_box(solid)  # type: ignore[attr-defined]
    r = d / 2 + 0.05  # just outside the hole wall
    around = [(x, y)] + [(x + r * math.cos(2 * math.pi * k / 24), y + r * math.sin(2 * math.pi * k / 24))
                         for k in range(24)]

    def marks(z: float) -> list:
        return [bool(solid.isInside(cq.Vector(u, v, z))) for u, v in around]  # type: ignore[attr-defined]

    broken = CadError("FEATURE_INVALID", f"hole '{name}' (⌀{d:g} mm at {x:g}, {y:g} mm) breaks out through the edge "
                      "of the part or into another hole", help=_extent_hint(p))
    half_way = marks((bb.zmin + bb.zmax) / 2)
    if all(half_way):
        return
    if half_way[0]:
        raise broken
    meets = meets or _drill_meets(p, x, y)
    if meets is None:
        raise CadError("FEATURE_INVALID", f"hole '{name}' at ({x:g} mm, {y:g} mm) is not inside the part",
                       help=_extent_hint(p))
    top, low = meets
    skin = min(0.05, (top - low) / 4)
    if any(half_way) or (bb.zmax - top > skin and any(marks(top + skin))):
        raise CadError("FEATURE_INVALID", f"hole '{name}' (⌀{d:g} mm at {x:g}, {y:g} mm) would cut into the part "
                       f"beside it, above the face it is drilled in (z = {_near(top)} mm)",
                       help="move it further from the wall beside it, or make it smaller")
    if not any(all(marks(z)) for z in (top - skin, low + skin, (top + low) / 2)):
        raise broken


def _near(v: float) -> str:
    """A height as a message gives it, to the micrometre."""
    return f"{round(v, 3) + 0.0:g}"


FORMATS = ("stl", "step", "3mf", "solidworks")


def export(part: PartVal, stem, formats=("stl", "step"), title: str = "") -> list:
    """Write part files atomically (temp file, then rename). Returns written paths."""
    import os

    import cadquery as cq

    written = []
    for fmt in formats:
        final = stem.with_suffix("." + fmt)
        tmp = stem.with_suffix(f".{fmt}.tmp")
        if fmt == "stl":
            write_stl(part.shape, tmp, 0.01, 0.1)
        elif fmt == "3mf":
            cq.exporters.export(part.shape, str(tmp), exportType="3MF", tolerance=0.01, angularTolerance=0.1)
            _finish_3mf(tmp, part, title or stem.name)
        else:
            write_step(part.shape, tmp, stem.name)
        os.replace(tmp, final)
        written.append(final)
    return written


def step_product_name(was: str, name: str) -> str:
    """What a product Open CASCADE named "Open CASCADE STEP translator 7.8 1.2" is called in a part's STEP: the part's
    own name for the part ("... 1"), and the part's name and the body's number for each of its bodies ("... 1.2" is
    NAME_body2; a body inside a body, "1.2.3", NAME_body2_3). The native compiler's mesh worker names them the same
    (runtime/vy_occt.h, vy_occt_product_name)."""
    tail = was.rsplit(" ", 1)[-1]
    if "." not in tail:
        return name
    return name + "_body" + tail.split(".", 1)[1].replace(".", "_")


def write_step(shape, path, name: str = "") -> None:
    """The shape written as STEP as CadQuery's exporter writes it (pcurves on, precision mode 0, millimetres), with
    every product named after the part (step_product_name) before it is written, so two parts' files opened together
    in SolidWorks do not both hold parts called "Open CASCADE STEP translator 7.8 1.1". The native compiler's mesh
    worker writes it the same way (runtime/vy_occt.h, vy_occt_write_step)."""
    import cadquery as cq
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.StepBasic import StepBasic_Product
    from OCP.TCollection import TCollection_HAsciiString

    one = shape if isinstance(shape, cq.Shape) else cq.occ_impl.shapes.compound(*shape)
    writer = STEPControl_Writer()
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 1)
    Interface_Static.SetIVal_s("write.precision.mode", 0)
    Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    writer.Transfer(one.wrapped, STEPControl_AsIs)
    if name:
        model = writer.Model()
        for i in range(1, model.NbEntities() + 1):
            e = model.Value(i)
            if not isinstance(e, StepBasic_Product) or e.Name() is None:
                continue
            was = e.Name().ToCString()
            if was.startswith("Open CASCADE STEP translator"):
                n = TCollection_HAsciiString(step_product_name(was, name))
                e.SetName(n)
                e.SetId(n)
    if writer.Write(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise OSError(f"could not write {path}")


def _uv_angle(p, q, r):
    """The smallest angle of a triangle in a face's parameters (u, v)."""
    import math

    def at(a, b, c):
        ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
        d = math.sqrt((ux * ux + uy * uy) * (vx * vx + vy * vy))
        return math.acos(max(-1.0, min(1.0, (ux * vx + uy * vy) / d))) if d > 1e-300 else 0.0
    return min(at(p, q, r), at(q, r, p), at(r, p, q))


def _tie_candidates(uv, tris) -> list:
    """The shared edges of a face's triangles whose two diagonals tie in (u, v): (a, b, k1, k2, c, d) for each, the
    edge's ends, its two triangles and their other corners, in the order the edges are first met. They depend on
    the parameters alone, not on where the face stands, so a part placed many times works them out once."""
    edges = {}
    for k, t in enumerate(tris):
        for e in range(3):
            a, b = t[e], t[(e + 1) % 3]
            edges.setdefault((min(a, b), max(a, b)), []).append(k)
    out = []
    for (a, b), ks in edges.items():
        if len(ks) != 2:
            continue
        k1, k2 = ks
        c = [x for x in tris[k1] if x != a and x != b][0]
        d = [x for x in tris[k2] if x != a and x != b][0]
        if c == d:
            continue
        now = min(_uv_angle(uv[a], uv[b], uv[c]), _uv_angle(uv[a], uv[b], uv[d]))
        other = min(_uv_angle(uv[c], uv[d], uv[a]), _uv_angle(uv[c], uv[d], uv[b]))
        if abs(other - now) <= 1e-9:
            out.append((a, b, k1, k2, c, d))
    return out


def _ties_settled(xyz, uv, tris, candidates=None):
    """A face's triangles with every tied diagonal settled the same way, whichever the mesher took. On a face whose
    points form a regular grid in its parameters (a revolved or swept face) each cell is a rectangle there, both of
    its diagonals are as good, and Open CASCADE's mesher takes one by its own last bits: the native compiler's (the
    Open CASCADE inside Gmsh) and CadQuery's take different ones on a third of a torus's cells. Here each pair of
    triangles whose diagonal ties in (u, v) (their smallest angles within 1e-9 rad) gets the diagonal whose lower end
    (its corners compared by x, y, z rounded to 1e-6 mm) comes first; the native compiler's STL writer does the
    same (runtime/vy_occt.h, vy_occt_ties_settled). The winding is kept; each triangle is turned at most once.
    `candidates` are the face's tied edges (_tie_candidates), when already known."""
    def key(i):
        return (round(xyz[i][0] * 1e6), round(xyz[i][1] * 1e6), round(xyz[i][2] * 1e6))
    tris = [list(t) for t in tris]
    if candidates is None:
        candidates = _tie_candidates(uv, tris)
    # only a tied edge can be turned, and which are turned depends only on the tied edges before it in this order
    order = sorted(candidates, key=lambda e: (min(key(e[0]), key(e[1])), max(key(e[0]), key(e[1]))))
    turned = set()
    for a, b, k1, k2, c, d in order:
        if k1 in turned or k2 in turned or min(key(c), key(d)) >= min(key(a), key(b)):
            continue
        t1 = tris[k1]
        i = t1.index(c)
        x, y = t1[(i + 1) % 3], t1[(i + 2) % 3]  # t1 reads c, x, y: (x, y) the edge it shares with the other
        tris[k1] = [c, x, d]
        tris[k2] = [d, y, c]
        turned.update((k1, k2))
    return tris


def _in_order(corners):
    """Triangles in one order whichever mesher made them (the two list a face's triangles differently): each turned
    to start at its lowest corner (by x, y, z rounded half to even to 1e-6 mm; the winding kept), then all sorted
    by their corners so (runtime/vy_occt.h does the same)."""
    def key(p):
        return (round(p[0] * 1e6), round(p[1] * 1e6), round(p[2] * 1e6))
    turned = []
    for t in corners:
        ks = [key(p) for p in t]
        i = min(range(3), key=lambda j: ks[j])
        turned.append(((ks[i], ks[(i + 1) % 3], ks[(i + 2) % 3]), [t[i], t[(i + 1) % 3], t[(i + 2) % 3]]))
    turned.sort(key=lambda kt: kt[0])
    return [t for _, t in turned]


def write_stl(shape, path, tolerance: float, angular: float) -> int:
    """A binary STL as CadQuery's exporter writes it (the shape meshed by BRepMesh_IncrementalMesh, relative and in
    parallel, then each face's triangles in the order StlAPI_Writer takes them, each normal the unit cross product of
    the corners, all in 32-bit floats), every tied diagonal settled (_ties_settled), so the native compiler writes the
    same file. Returns the number of triangles."""
    import struct

    import cadquery as cq
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    whole = shape if isinstance(shape, cq.Shape) else cq.occ_impl.exporters.compound(*shape)  # as the exporter takes it
    occ = whole.wrapped
    BRepMesh_IncrementalMesh(occ, tolerance, True, angular, True)
    corners = []
    ties: dict = {}
    ex = TopExp_Explorer(occ, TopAbs_FACE)
    while ex.More():
        face = TopoDS.Face_s(ex.Current())
        loc = TopLoc_Location()
        poly = BRep_Tool.Triangulation_s(face, loc)
        if poly is not None:
            trsf = loc.Transformation()
            xyz = [None] + [poly.Node(i).Transformed(trsf) for i in range(1, poly.NbNodes() + 1)]
            xyz = [None] + [(p.X(), p.Y(), p.Z()) for p in xyz[1:]]
            uv = [None] + ([(poly.UVNode(i).X(), poly.UVNode(i).Y()) for i in range(1, poly.NbNodes() + 1)]
                           if poly.HasUVNodes() else [(0.0, 0.0)] * poly.NbNodes())
            reverse = face.Orientation() == TopAbs_REVERSED
            tris = []
            for i in range(1, poly.NbTriangles() + 1):
                n1, n2, n3 = poly.Triangle(i).Get()
                tris.append([n1, n3, n2] if reverse else [n1, n2, n3])
            if poly.HasUVNodes():
                # a part placed many times shares its faces' meshes: their tied edges are found once
                bare = face.Located(TopLoc_Location())
                tied = next((t for f, r, t in ties.get(hash(bare), ()) if r == reverse and f.IsSame(bare)), None)
                if tied is None:
                    tied = _tie_candidates(uv, tris)
                    ties.setdefault(hash(bare), []).append((bare, reverse, tied))
                tris = _ties_settled(xyz, uv, tris, tied)
            corners += [[xyz[k] for k in t] for t in tris]
        ex.Next()
    # each coordinate to 1e-9 mm (half to even), so a point the two math libraries put a few 1e-13 mm off zero, or
    # off each other, is written the same
    corners = _in_order([[tuple(round(x * 1e9) / 1e9 for x in p) for p in t] for t in corners])
    out = bytearray(b"STL Exported by Open CASCADE Technology [dev.opencascade.org]".ljust(80, b"\0"))
    out += struct.pack("<I", len(corners))
    # each normal from the corners as written (32-bit), so a point the two Open CASCADEs put a few 1e-9 mm apart,
    # the same once written, gives the same normal too
    as32 = struct.Struct("<3f")
    for a, b, c in corners:
        a, b, c = (as32.unpack(as32.pack(*q)) for q in (a, b, c))
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
        m = (n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) ** 0.5
        n = (n[0] / m, n[1] / m, n[2] / m) if m > 2.2250738585072014e-308 else (0.0, 0.0, 0.0)
        out += struct.pack("<12fH", *n, *a, *b, *c, 0)
    with open(path, "wb") as f:
        f.write(out)
    return len(corners)


def _finish_3mf(path, part: PartVal, title: str) -> None:
    """Give a 3MF file Da Ponte's metadata and make it reproducible: no creation time, fixed zip dates."""
    import re
    import zipfile
    from xml.sax.saxutils import escape

    from . import __version__

    with zipfile.ZipFile(path) as z:
        entries = [(i.filename, z.read(i.filename)) for i in z.infolist()]
    material = getattr(part.material, "name", None)
    desc = f"Da Ponte part revision {revision(part)}" + (f"; material {material}" if material else "")
    if part.features:
        desc += "; features " + ", ".join(sorted(part.features))
    meta = (f'<metadata name="Title">{escape(title)}</metadata>'
            f'<metadata name="Application">Da Ponte {__version__}</metadata>'
            f'<metadata name="Description">{escape(desc)}</metadata>')
    out = []
    for name, data in entries:
        if name == "3D/3dmodel.model":
            text = data.decode("utf-8")
            text = re.sub(r"<metadata name=\"(Application|CreationDate)\">[^<]*</metadata>", "", text)
            text = text.replace("<resources>", meta + "<resources>", 1)
            data = text.encode("utf-8")
        out.append((name, data))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in sorted(out):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)


LENGTH = units.dim(L=1)


# ------------------------------------------------------------------ checker and evaluator hooks
# (registered in domains.py; the checker and evaluator dispatch here)

from . import typesys as T

T.NAMEABLE_OPAQUE.add("Surface")  # cad.surface(...): std.mill3d keeps one in a record (item 188g)
from . import units as _units


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    """Static result type of a std.cad call (feature names and the assigned material tracked through
    every operation)."""
    t = _ret_type(ck, fn, bound, e)
    if isinstance(t, T.PartType) and not t.material:
        parts = [bound[k][1] for k in ("part", "a", "b", "base", "walls")
                 if k in bound and isinstance(bound[k][1], T.PartType)]
        mats = {p.material for p in parts}
        if parts and len(mats) == 1 and (fn not in ("union", "root_fillet") or len(parts) == 2):
            t = replace(t, material=mats.pop())
    return t


def written_count(x) -> int | None:
    """How many items the list expression x holds, worked out from the source alone: a list written out, a
    comprehension with no `if` over ranges with whole-number ends (nested ones too), or such lists joined with +;
    None for any other."""
    from .syntax import ArrayLit, Binary, Comprehension, NumberLit, Unary

    def whole(v) -> int | None:
        if isinstance(v, NumberLit) and isinstance(v.value, int) and getattr(v, "unit", None) is None:
            return v.value
        if isinstance(v, Unary) and v.op == "-":
            k = whole(v.operand)
            return None if k is None else -k
        return None

    if isinstance(x, ArrayLit):
        return len(x.items)
    if isinstance(x, Binary) and x.op == "+":
        a, b = written_count(x.left), written_count(x.right)
        return None if a is None or b is None else a + b
    if isinstance(x, Comprehension) and x.cond is None:
        if x.items is not None:
            outer = written_count(x.items)
        else:
            lo, hi = whole(x.low), whole(x.high)
            outer = None if lo is None or hi is None else max(0, hi - lo)
        if outer is None:
            return None
        if x.flat:
            inner = written_count(x.elem)
            return None if inner is None else outer * inner
        return outer
    return None


def _ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "import_step":
        from .std_replay import resolve

        p = resolve(ck, e, bound["path"][0].value.value)
        if p is None:
            return T.ERROR
        if p.suffix.lower() not in (".step", ".stp"):
            ck.diags.error("CAD_IMPORT_FAILED", f"'{p.name}' is not a STEP file (.step or .stp)", bound["path"][0].span)
            return T.ERROR
        owner = getattr(ck, "std_owner", None)
        if owner is not None:  # the file's content is an input: editing it rebuilds what depends on it
            ck.file_inputs.setdefault(owner, set()).add(str(p))
        return T.PartType(frozenset())
    if fn == "volume":
        return T.QType(_units.dim(L=3))
    if fn == "bounds":
        return T.ArrayType(T.ArrayType(T.QType(_units.dim(L=1))))
    if fn in ("section", "drop", "triangles"):
        return T.ArrayType(T.ArrayType(T.ArrayType(T.QType(_units.dim(L=1)))))
    if fn == "surface":
        return T.OpaqueType("Surface")
    if fn == "edges_at":
        return T.OpaqueType("Edges")
    if fn in QUERIES:
        return T.ArrayType(T.SCALAR)
    if fn == "mass":
        if "density" not in bound and not getattr(bound["part"][1], "material", None):
            ck.diags.error("MATERIAL_MISSING", "this part has no material, so cad.mass needs a density", e.span,
                           help="give one: cad.mass(part, density: 2700 [kg/m^3]), or assign a material first with mat.assign")
            return T.ERROR
        return T.QType(_units.dim(M=1))
    if fn in ("box", "cylinder", "sphere", "sphere_cap", "torus", "extrude", "revolve"):
        return T.PartType(frozenset())
    if fn in SKETCHES:
        return T.OpaqueType("Sketch")
    if fn in _shapes.SIGNATURES:
        t = _shapes.ret_type(fn)
        keeps = fn in ("shell", "circular", "linear", "rotate") or (fn == "mirror" and (
            "keep" not in bound or getattr(bound["keep"][0].value, "value", True) is not False))
        if keeps and isinstance(bound["part"][1], T.PartType):
            return T.PartType(bound["part"][1].features, bound["part"][1].kinds)
        return t
    if fn == "collision":
        return T.ViewType("collision", bound["part"][1])
    if fn == "opening":
        snap_t = bound["snapshot"][1]
        ref = bound["component"][0].value.value
        if ref not in snap_t.components:  # type: ignore[attr-defined]
            ck.diags.error("PCB_FEATURE_REFERENCE_INVALID", f"board {snap_t.board} has no component {ref}",  # type: ignore[attr-defined]
                           bound["component"][0].span, notes=["the opening's connector was renamed or removed; "
                                                              "no other component is substituted"])
            return T.ERROR
        return T.PartType(frozenset())
    if fn == "board":
        snap_t = bound["snapshot"][1]
        return T.PartType(snap_t.mounting, frozenset((h, "bore") for h in snap_t.mounting))  # type: ignore[attr-defined]
    if fn == "as_built":
        base_t = bound["part"][1]
        part_t = base_t.part if isinstance(base_t, T.ViewType) else base_t
        feat_t = bound["feature"][1]
        if feat_t.feature not in part_t.features:  # type: ignore[attr-defined]
            ck.diags.error("FEATURE_REFERENCE_INVALID", f"as_built: '{feat_t.feature}' is not a feature of this part",
                           bound["feature"][0].span)
            return T.ERROR
        allowed = FEATURE_DIMENSIONS.get(feat_t.kind or "bore", ())
        for k in ("x", "y", "diameter", "width", "length", "depth"):
            if k in bound and k not in allowed:
                ck.diags.error("MEMBER_UNDEFINED", f"as_built: a {feat_t.kind or 'bore'} has {', '.join(allowed)}; "
                               f"no '{k}'", bound[k][0].span)
                return T.ERROR
        return T.ViewType("measured", part_t)
    if fn in ("translate", "fillet_edges"):
        return bound["part"][1]
    if fn in ("fillet", "chamfer"):
        part_t = bound["part"][1]
        sel, sel_t = bound["edges"]
        if isinstance(sel_t, T.FeatureType) and sel_t.feature not in part_t.features:  # type: ignore[attr-defined]
            ck.diags.error("FEATURE_REFERENCE_INVALID",
                           f"{fn}: feature '{sel_t.feature}' is not a feature of this part", sel.span,
                           notes=[f"features of this part: {', '.join(sorted(part_t.features)) or 'none'}"])  # type: ignore[attr-defined]
            return T.ERROR
        if "name" in bound:
            nm = bound["name"][0].value.value  # type: ignore[attr-defined]
            if nm in part_t.features:  # type: ignore[attr-defined]
                ck.diags.error("FEATURE_DUPLICATE", f"the part already has a feature named '{nm}'", bound["name"][0].span)
                return T.ERROR
            return T.PartType(part_t.features | {nm}, part_t.kinds | {(nm, fn)})  # type: ignore[attr-defined]
        return part_t
    if fn == "cut":
        return bound["a"][1]
    if fn == "intersect":
        return T.PartType(frozenset())
    if fn in ("union", "root_fillet"):
        ka, kb = ("a", "b") if fn == "union" else ("base", "walls")
        fa, fb = bound[ka][1].features, bound[kb][1].features  # type: ignore[attr-defined]
        clash = sorted(fa & fb)
        if clash:
            ck.diags.error("FEATURE_DUPLICATE", f"both parts have a feature named {', '.join(clash)}",
                             e.span, help="rename one of them; feature names must be unique within a part")
            return T.ERROR
        return T.PartType(fa | fb, bound[ka][1].kinds | bound[kb][1].kinds)  # type: ignore[attr-defined]
    part_t: T.PartType = bound["part"][1]  # type: ignore[assignment]
    if fn == "holes":
        at = bound["at"][0]
        count = written_count(at.value)
        if count is None:
            ck.diags.error("TYPE_MISMATCH", "holes: how many points 'at' holds must be known before anything runs, "
                           "so the holes can be named", at.span,
                           help="write the list out, or build it with a comprehension over fixed ranges: "
                                "at: [[i * 20 mm, j * 15 mm] for i in 0..5 for j in 0..4]")
            return T.ERROR
        base = bound["name"][0].value.value
        names = {f"{base}_{i}" for i in range(1, count + 1)}
        clash = sorted(names & part_t.features)
        if clash:
            ck.diags.error("FEATURE_DUPLICATE", f"the part already has a feature named {', '.join(clash)}",
                           bound["name"][0].span)
            return T.ERROR
        return T.PartType(part_t.features | names, part_t.kinds | {(n, "bore") for n in names})
    hole_name = bound["name"][0].value.value  # type: ignore[attr-defined]
    if hole_name in part_t.features:
        ck.diags.error("FEATURE_DUPLICATE", f"the part already has a feature named '{hole_name}'",
                         bound["name"][0].span)
        return T.ERROR
    kind = {"hole": "bore"}.get(fn, fn)
    return T.PartType(part_t.features | {hole_name}, part_t.kinds | {(hole_name, kind)})


QUERIES = ("nearest", "in_shank", "in_tool", "holder_room")


def _query(fn: str, a: dict, Q, units):
    """The surface queries (surface_query.py): plain numbers in, plain numbers out, no CAD kernel needed."""
    from . import surface_query as sq

    def num(x) -> float:
        return float(x.n) if isinstance(x, Q) else float(x)

    if fn == "surface":
        return sq.surface([[num(c) for c in p] for p in a["points"]],
                          [[[num(c) for c in pt] for pt in tri] for tri in a["triangles"]], num(a["cell"]))
    s = a["surface"]
    if fn == "nearest":
        out = sq.nearest(s, [num(c) for c in a["at"]], num(a["reach"]))
    elif fn == "in_shank":
        out = sq.shank(s, [num(c) for c in a["at"]], [num(c) for c in a["axis"]], num(a["radius"]), num(a["length"]))
    elif fn == "in_tool":
        out = sq.tool(s, [num(c) for c in a["tip"]], [num(c) for c in a["axis"]], num(a["radius"]), num(a["reach"]))
    else:
        out = sq.holder(s, [num(c) for c in a["tip"]], [num(c) for c in a["axis"]], num(a["radius"]), num(a["reach"]))
    return [Q(x, units.dim()) for x in out]


class _NotKept(Exception):
    """An argument a part made from it cannot be told apart by (a toleranced number)."""


def _made_key(v):
    """What a cad operation is made from, as a key: the same operation of the same parts and numbers gives the same
    part, so a part a function makes for every copy of it (fn coil() -> Part) is built once and every copy shares
    it. Numbers by value and unit; parts, sketches and other values by identity (they never change once made)."""
    from .evaluator import Q

    if v is None or isinstance(v, (str, bool, int, float)):
        return (type(v).__name__, v)
    if isinstance(v, Q):
        if v.c:
            raise _NotKept()
        return ("Q", v.n, v.dim, v.kind)
    if isinstance(v, (list, tuple)):
        return ("list", tuple(_made_key(x) for x in v))
    if isinstance(v, dict):
        return ("dict", tuple((k, _made_key(x)) for k, x in v.items()))
    return ("id", id(v))


def call(ev, fn: str, e, env, owner):
    from .evaluator import (MECH_OPS, Q, Vec3, _fail, qadd, qmul)  # noqa: F401
    from dataclasses import replace  # noqa: F401
    from . import units  # noqa: F401
    sig = SIGNATURES[fn]
    names = [p[0] for p in sig]
    args: dict[str, Value] = {}
    pos = 0
    for a in e.args:
        key = a.name or names[pos]
        if a.name is None:
            pos += 1
        args[key] = ev.eval(a.value, env, owner)
    if fn == "surface" or fn in QUERIES:  # plain numbers in mm, no CAD kernel: asked hundreds of thousands of times
        return _query(fn, args, Q, units)
    if fn == "edges_at":
        return EdgesAt(tuple(tuple(_mm(c) for c in p) for p in args["points"]))
    from .evaluator import std_extremes
    std_extremes(args, e.span, cad=True)
    zero = Q(0.0, units.dim(L=1))
    if fn == "import_step":
        args["path"] = str((Path(e.span.source.name).resolve().parent / args["path"]).resolve())  # type: ignore[operator]
    memo = ev.__dict__.setdefault("_cad_made", {})
    try:
        known = (fn, _made_key(args)) if fn != "import_step" else None
    except _NotKept:
        known = None
    try:
        if known is not None and known in memo:
            out = memo[known][0]
        else:
            out = run(fn, args, qadd, zero)
            if known is not None:
                memo[known] = (out, args)  # the arguments kept too, so the parts named by id stay alive
    except CadError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
    if fn == "volume":
        return Q(out, units.dim(L=3))  # type: ignore[arg-type]
    if fn == "section":
        return [[[Q(x / 1000.0, units.dim(L=1)), Q(z / 1000.0, units.dim(L=1))] for x, z in ring]
                for ring in out]  # type: ignore[union-attr]
    if fn == "bounds":
        return [[Q(c / 1000.0, units.dim(L=1)) for c in corner] for corner in out]  # type: ignore[union-attr]
    if fn in ("drop", "triangles"):
        return [[[Q(c / 1000.0, units.dim(L=1)) for c in pt] for pt in line] for line in out]  # type: ignore[union-attr]
    if fn == "mass":
        rho = args["density"] if args.get("density") is not None else args["part"].material.density
        return qmul(Q(out, units.dim(L=3)), rho)  # type: ignore[arg-type]
    return out  # type: ignore[return-value]
