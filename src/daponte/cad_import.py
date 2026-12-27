"""CAD files into Da Ponte (roadmap item 191d): `daponte import part.step` reads a part made in any CAD program and writes
it as Da Ponte source, so a part drawn by someone who does not write code joins the same file as its machining, FEA,
wiring and firmware.

A STEP file holds a part's faces, not how it was modelled, so the converter recognises the shape. This first version
reads 2.5D parts, the commonest machined ones: plates, brackets, stepped blocks, with holes, pockets and slots cut
straight down. Every face must be flat and square to Z, or a wall (flat or round) standing along Z. The part is cut
into layers at each height where a flat face is; each layer is the extrusion of its section, its outer outlines
extruded and its inner ones (holes, pockets) cut, and consecutive layers that are the same are one extrusion. A
single-layer part's round through holes are written as `cad.hole`/`cad.holes` features. Outline edges are lines,
arcs (through their middle point) and whole circles.

The written source is then built and compared with the STEP file's solid: their volumes, boxes, and the volume of
what each has that the other has not, which must be zero to a millionth of the part's volume. A part that is not
2.5D, or whose rebuild does not match, is written as `cad.import_step(...)`, which still joins the design (it can
be machined, meshed for FEA and assembled), with a comment saying why it was not converted."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

TOL = 1e-6  # mm: heights and points closer than this are the same

# countersinks found on the part being written: (x, y, hole radius) rounded to TOL -> diameter at the top face
_SINKS: dict = {}


def _sink(x: float, y: float, r: float) -> float | None:
    return _SINKS.get((round(x / TOL), round(y / TOL), round(r / TOL)))


def _hole_lines(cur: str, circles: list, label: str) -> str:
    """cad.hole or cad.holes for round holes of one size (and one countersink) at the circles' centres."""
    x, y, r = circles[0]
    sink = _sink(x, y, r)
    extra = f", countersink: {_mm(sink)}" if sink else ""
    if len(circles) == 1:
        return f"cad.hole({cur}, x: {_mm(x)}, y: {_mm(y)}, diameter: {_mm(2 * r)}{extra}, name: \"{label}\")"
    at = ", ".join(_pt(c[:2]) for c in circles)
    return f"cad.holes({cur}, at: [{at}], diameter: {_mm(2 * r)}{extra}, name: \"{label}\")"


class NotConverted(Exception):
    """Why a part was not written as features (kept as its STEP solid instead)."""


def _num(x: float) -> str:
    """A length in mm as written in the source: up to six decimals, no trailing zeros, no -0."""
    v = round(x, 6)
    if v == 0:
        v = 0.0
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def _mm(x: float) -> str:
    return _num(x) + " mm"



def _pt(p) -> str:
    return f"[{_mm(p[0])}, {_mm(p[1])}]"


def _plain(x: float) -> str:
    """A plain number as written in the source (a knot or a weight): up to twelve decimals, no trailing zeros."""
    v = round(x, 12)
    s = f"{v:.12f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def bspline_text(to, poles, bs) -> str:
    """cad.bspline to `to` through the inner poles, with bs = (degree, knots from 0 to 1, weights or none); the
    degree left out when it is 3 and the knots when they are evenly spaced, as std.cad takes them then."""
    p, ks, ws = bs
    n = len(poles) + 2
    even = [0.0] * (p + 1) + [i / (n - p) for i in range(1, n - p)] + [1.0] * (p + 1)
    out = f"cad.bspline(to: {_pt(to)}" + (", poles: [" + ", ".join(_pt(q) for q in poles) + "]" if poles else "")
    if p != 3:
        out += f", degree: {p}"
    if len(ks) != len(even) or any(abs(a - b) > 1e-12 for a, b in zip(ks, even)):
        out += ", knots: [" + ", ".join(_plain(k) for k in ks) + "]"
    if ws:
        out += ", weights: [" + ", ".join(_plain(w) for w in ws) + "]"
    return out + ")"


def _back_bs(bs) -> tuple:
    """A B-spline's degree, knots and weights when it is run the other way."""
    p, ks, ws = bs
    return (p, tuple(ks[0] + ks[-1] - k for k in reversed(ks)), tuple(reversed(ws)))


@dataclass
class Loop:
    """A closed outline in a section: a circle (centre, radius) or segments from a start point."""
    circle: tuple | None = None
    start: tuple | None = None
    segments: list = field(default_factory=list)  # ("line", to) or ("arc", to, through)

    def key(self):
        r = lambda v: round(v / TOL)  # noqa: E731
        if self.circle:
            return ("c", r(self.circle[0]), r(self.circle[1]), r(self.circle[2]))
        pts = [self.start] + [p for s in self.segments for p in ([s[1], *s[2]] if s[0] == "spline" else s[1:])]
        return ("o",) + tuple(sorted((r(x), r(y)) for x, y in pts))

    def sketch(self) -> str:
        if self.circle:
            x, y, rad = self.circle
            return f"cad.circle(radius: {_mm(rad)}, x: {_mm(x)}, y: {_mm(y)})"
        if self.start is None or any(q is None for s in self.segments for q in s[1:]):
            raise NotConverted("an outline in a section is neither lines nor arcs (an ellipse or a spline)")
        start, segments = self.canonical()
        segs = []
        for s in segments:
            if s[0] == "line":
                segs.append(f"cad.line(to: {_pt(s[1])})")
            elif s[0] == "spline" and len(s) > 4 and s[4]:
                segs.append(bspline_text(s[1], s[2], s[4]))
            elif s[0] == "spline":
                thr = ", through: [" + ", ".join(_pt(q) for q in s[2]) + "]" if s[2] else ""
                ends = (f", start: {_pt(s[3][0])}, end: {_pt(s[3][1])}" if s[3] else "")  # exact derivatives
                segs.append(f"cad.spline(to: {_pt(s[1])}{thr}{ends})")
            else:
                segs.append(f"cad.arc(to: {_pt(s[1])}, through: {_pt(s[2])})")
        body = (",\n" + " " * 4).join(segs)
        return f"cad.outline(start: {_pt(start)}, segments: [\n    {body}])"

    def canonical(self) -> tuple[tuple, list]:
        """The same outline from its lowest corner (least y, then least x), counter-clockwise: the source then
        does not depend on where the CAD program's file happened to start each face's edges, so a part imported
        again after a change differs from the last import only where the part does (item 191f)."""
        verts = [self.start] + [s[1] for s in self.segments]  # verts[i] -> verts[i + 1] is segment i
        pts = []
        for i, s in enumerate(self.segments):
            pts += [verts[i]] + ([s[2]] if s[0] == "arc" else list(s[2]) if s[0] == "spline" else [])
        area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))
        segs = list(self.segments)
        if area < 0:  # clockwise: each segment run the other way, in the reverse order
            back = lambda i, s: ("line", verts[i]) if s[0] == "line" else ("arc", verts[i], s[2]) if s[0] == "arc" \
                else ("spline", verts[i], tuple(s[2])[::-1], tuple((-d[0], -d[1]) for d in s[3][::-1]),
                      _back_bs(s[4]) if len(s) > 4 and s[4] else ())  # noqa: E731
            segs = [back(i, s) for i, s in reversed(list(enumerate(self.segments)))]
            verts = [verts[-1]] + [s[1] for s in segs]
        n = len(segs)
        k = min(range(n), key=lambda i: (round(verts[i][1] / TOL), round(verts[i][0] / TOL)))
        return verts[k], segs[k:] + segs[:k]

    def kind(self) -> str:
        """What a void of this outline is called: a hole, a slot (two lines, two arcs) or a pocket."""
        if self.circle:
            return "hole"
        kinds = sorted(s[0] for s in self.segments)
        return "slot" if kinds == ["arc", "arc", "line", "line"] else "pocket"

    def contains(self, x: float, y: float) -> bool:
        """Whether a point is inside (by crossings of the outline drawn through its arcs' middle points)."""
        if self.circle:
            return math.hypot(x - self.circle[0], y - self.circle[1]) < self.circle[2]
        pts = [self.start]
        for s in self.segments:
            pts += [s[2], s[1]] if s[0] == "arc" else [*s[2], s[1]] if s[0] == "spline" else [s[1]]
        inside = False
        for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
        return inside

    def centre(self) -> tuple:
        if self.circle:
            return self.circle[:2]
        pts = [self.start] + [s[1] for s in self.segments]
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


@dataclass
class Layer:
    z0: float
    z1: float
    faces: list  # [(outer Loop, [inner Loop, ...]), ...]

    def key(self):
        return tuple(sorted((o.key(), tuple(sorted(i.key() for i in inner))) for o, inner in self.faces))


def _solid(path: Path):
    import cadquery as cq

    shape = cq.importers.importStep(str(path)).val()
    solids = shape.Solids()
    if len(solids) != 1:
        raise NotConverted(f"the file holds {len(solids)} solids; this version converts one part at a time")
    return solids[0]


def _check_25d(solid):
    """Every face flat and square to Z, or a wall along Z (a plane or cylinder containing Z's direction)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane

    heights = []
    for f in solid.Faces():
        s = BRepAdaptor_Surface(f.wrapped)
        t = s.GetType()
        if t == GeomAbs_Plane:
            n = s.Plane().Axis().Direction()
            if abs(abs(n.Z()) - 1) < 1e-9:
                heights.append(s.Plane().Location().Z())
            elif abs(n.Z()) > 1e-9:
                raise NotConverted("a flat face is tilted (neither level nor upright): not a 2.5D part")
        elif t == GeomAbs_Cylinder:
            if abs(abs(s.Cylinder().Axis().Direction().Z()) - 1) > 1e-9:
                raise NotConverted("a round face's axis is not along Z: not a 2.5D part")
        else:
            raise NotConverted("a face is curved other than round (a fillet, chamfer cone or freeform surface)")
    zs = []
    for z in sorted(heights):
        if not zs or z - zs[-1] > TOL:
            zs.append(z)
    if len(zs) < 2:
        raise NotConverted("the part has no top and bottom faces")
    return zs


def _loop(wire, proj=None) -> Loop:
    """A wire as a Loop; proj maps a 3D point to the sketch's (x, y) (default: its X and Y)."""
    proj = proj or (lambda q: (q.X(), q.Y()))
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepTools import BRepTools_WireExplorer
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.TopAbs import TopAbs_REVERSED

    edges = []
    ex = BRepTools_WireExplorer(wire.wrapped)
    while ex.More():
        edges.append((ex.Current(), ex.Orientation() == TopAbs_REVERSED))
        ex.Next()
    if len(edges) == 1:
        c = BRepAdaptor_Curve(edges[0][0])
        if c.GetType() == GeomAbs_Circle and abs(c.LastParameter() - c.FirstParameter() - 2 * math.pi) < 1e-9:
            ctr = c.Circle().Location()
            return Loop(circle=(*proj(ctr), c.Circle().Radius()))
    loop = Loop()
    for e, rev in edges:
        c = BRepAdaptor_Curve(e)
        a, b = c.FirstParameter(), c.LastParameter()
        p0, p1 = c.Value(b if rev else a), c.Value(a if rev else b)
        if loop.start is None:
            loop.start = proj(p0)
        if c.GetType() == GeomAbs_Line:
            loop.segments.append(("line", proj(p1)))
        elif c.GetType() == GeomAbs_Circle:
            m = c.Value((a + b) / 2)
            loop.segments.append(("arc", proj(p1), proj(m)))
        else:
            raise NotConverted("an outline has a curve other than a line or an arc (a spline or ellipse)")
    return loop


def _layers(solid, zs) -> list[Layer]:
    import cadquery as cq

    layers = []
    for z0, z1 in zip(zs, zs[1:]):
        mid = (z0 + z1) / 2
        cut = [f for v in cq.Workplane(obj=solid).section(mid).vals() for f in v.Faces()]
        faces = []
        for f in cut:
            faces.append((_loop(f.outerWire()), [_loop(w) for w in f.innerWires()]))
        if faces:
            layers.append(Layer(z0, z1, faces))
    merged: list[Layer] = []
    for L in layers:
        if merged and abs(merged[-1].z1 - L.z0) < TOL and merged[-1].key() == L.key():
            merged[-1].z1 = L.z1
        else:
            merged.append(L)
    return merged


def _ident(stem: str) -> str:
    """A name for the module and part from a file's name: a word of Da Ponte's own (module.step) gets _part."""
    from .lexer import KEYWORDS

    s = re.sub(r"[^A-Za-z0-9_]", "_", stem).strip("_").lower() or "part"
    s = "part_" + s if s[0].isdigit() else s
    return s + "_part" if s in KEYWORDS else s


def _features(layers: list[Layer], name: str) -> list[str]:
    """The constants that make the part, the last one named `name`."""
    lines = []
    single = len(layers) == 1 and len(layers[0].faces) == 1
    solids = []
    for k, L in enumerate(layers, 1):
        h = L.z1 - L.z0
        parts = []
        for j, (outer, inner) in enumerate(L.faces, 1):
            body = f"cad.extrude({outer.sketch()}, height: {_mm(h)})"
            if abs(L.z0) > TOL:
                body = f"cad.translate({body}, z: {_mm(L.z0)})"
            tag = f"layer_{k}" + (f"_{j}" if len(L.faces) > 1 else "")
            holes = [i for i in inner if i.circle] if single else []
            cuts = [i for i in inner if i not in holes]
            lines.append(f"const {tag} = {body};")
            cur = tag
            for m, c in enumerate(cuts, 1):
                tool = f"cad.extrude({c.sketch()}, height: {_mm(h + 2)})"
                tool = f"cad.translate({tool}, z: {_mm(L.z0 - 1)})"
                lines.append(f"const {tag}_cut_{m} = cad.cut({cur}, {tool});")
                cur = f"{tag}_cut_{m}"
            if holes:
                by_size: dict = {}
                for hl in holes:
                    by_size.setdefault((round(hl.circle[2] / TOL), _sink(*hl.circle) or 0), []).append(hl)
                for n, (_, group) in enumerate(sorted(by_size.items()), 1):
                    label = "hole" if len(by_size) == 1 else f"hole_{n}"
                    call = _hole_lines(cur, [g.circle for g in group], label)
                    lines.append(f"const {tag}_{label} = {call};")
                    cur = f"{tag}_{label}"
            parts.append(cur)
        solids.extend(parts)
    whole = solids[0]
    for s in solids[1:]:
        whole = f"cad.union({whole}, {s})"
    if lines and lines[-1].startswith(f"const {whole} = "):
        lines[-1] = "export " + lines[-1].replace(f"const {whole} = ", f"const {name} = ", 1)
    else:
        lines.append(f"export const {name} = {whole};")
    return lines


def _columns(items):
    """Outlines grouped into columns: the same outline in consecutive layers is one, from its lowest to highest z."""
    cols = []  # [loop, z0, z1]
    for loop, z0, z1 in items:
        for c in cols:
            if c[0].key() == loop.key() and abs(c[2] - z0) < TOL:
                c[2] = z1
                break
        else:
            cols.append([loop, z0, z1])
    return cols


def _readable(layers: list[Layer], name: str) -> list[str]:
    """The part as a person would model it: each body an extrusion over its full height, unioned, then each hole,
    slot and pocket cut once over its own depth (round through holes as hole features)."""
    for L in layers:  # an island standing inside another face's void: left to the layered form
        for o, inner in L.faces:
            for o2, _ in L.faces:
                if o2 is not o and any(i.contains(*o2.centre()) for i in inner):
                    raise NotConverted("an island inside a void")
    bodies = _columns([(o, L.z0, L.z1) for L in layers for o, _ in L.faces])
    voids = _columns([(i, L.z0, L.z1) for L in layers for _, inner in L.faces for i in inner])
    lines = []
    names = []
    for k, (o, z0, z1) in enumerate(bodies, 1):
        body = f"cad.extrude({o.sketch()}, height: {_mm(z1 - z0)})"
        if abs(z0) > TOL:
            body = f"cad.translate({body}, z: {_mm(z0)})"
        tag = "blank" if len(bodies) == 1 else f"body_{k}"
        lines.append(f"const {tag} = {body};")
        names.append(tag)
    cur = names[0]
    if len(names) > 1:
        whole = names[0]
        for n in names[1:]:
            whole = f"cad.union({whole}, {n})"
        lines.append(f"const joined = {whole};")
        cur = "joined"
    # a round void is a through hole when it runs the whole height of every body around its centre
    def through(v):
        loop, z0, z1 = v
        x, y = loop.circle[:2]
        around = [b for b in bodies if b[0].contains(x, y)]
        top = max(b[2] for b in bodies)  # cad.hole drills from the part's top face
        return (bool(around) and all(b[1] >= z0 - TOL and b[2] <= z1 + TOL for b in around)
                and abs(max(b[2] for b in around) - top) < TOL)
    holes = [v for v in voids if v[0].circle and through(v)]
    counts: dict = {}
    by_size: dict = {}
    for v in holes:
        by_size.setdefault((round(v[0].circle[2] / TOL), _sink(*v[0].circle) or 0), []).append(v)
    for n, (_, group) in enumerate(sorted(by_size.items()), 1):
        label = "hole" if len(by_size) == 1 else f"hole_{n}"
        call = _hole_lines(cur, [g[0].circle for g in group], label)
        lines.append(f"const with_{label} = {call};")
        cur = f"with_{label}"
    for loop, z0, z1 in [v for v in voids if v not in holes]:
        kind = loop.kind()
        counts[kind] = counts.get(kind, 0) + 1
        tag = f"{kind}_{counts[kind]}"
        around = [b for b in bodies if b[0].contains(*loop.centre())] or bodies
        reach = z1 + 1 if z1 >= max(b[2] for b in around) - TOL else z1  # open at the top: cut from above it
        low = z0 - 1 if z0 <= min(b[1] for b in around) + TOL else z0  # open at the bottom: from below
        tool = f"cad.extrude({loop.sketch()}, height: {_mm(reach - low)})"
        if abs(low) > TOL:
            tool = f"cad.translate({tool}, z: {_mm(low)})"
        lines.append(f"const {tag} = {tool};")
        lines.append(f"const with_{tag} = cad.cut({cur}, {tag});")
        cur = f"with_{tag}"
    last = lines[-1]
    if last.startswith(f"const {cur} = "):
        lines[-1] = "export " + last.replace(f"const {cur} = ", f"const {name} = ", 1)
    else:
        lines.append(f"export const {name} = {cur};")
    return lines


def _turned_axis(solid) -> tuple:
    """(x, y) of the line along Z every round face turns about, when the part is turned (a solid of revolution):
    flat faces square to Z, and cylinders, cones, tori and spheres all on one axis along Z."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    centres = []
    for f in solid.Faces():
        s = BRepAdaptor_Surface(f.wrapped)
        t = s.GetType()
        if t == GeomAbs_Plane:
            if abs(abs(s.Plane().Axis().Direction().Z()) - 1) > 1e-9:
                raise NotConverted("a flat face is not square to the axis: not a turned part")
            continue
        if t == GeomAbs_Sphere:
            c = s.Sphere().Location()
            centres.append((c.X(), c.Y()))
            continue
        ax = {GeomAbs_Cylinder: lambda: s.Cylinder().Axis(), GeomAbs_Cone: lambda: s.Cone().Axis(),
              GeomAbs_Torus: lambda: s.Torus().Axis()}.get(t)
        if ax is None:
            raise NotConverted("a face is not flat, round, conical or toroidal: not a turned part")
        a = ax()
        if abs(abs(a.Direction().Z()) - 1) > 1e-9:
            raise NotConverted("a round face's axis is not along Z: not a turned part")
        centres.append((a.Location().X(), a.Location().Y()))
    if not centres:
        raise NotConverted("no round faces: not a turned part")
    x0, y0 = centres[0]
    if any(math.hypot(x - x0, y - y0) > TOL for x, y in centres):
        raise NotConverted("the round faces are not on one axis: not a turned part")
    return x0, y0


def _join_lines(loop: Loop) -> Loop:
    """Consecutive straight segments on one line made one (a section can split a line where a seam crosses it)."""
    if loop.circle:
        return loop
    segs, prev = [], loop.start
    for s in loop.segments:
        if s[0] == "line" and segs and segs[-1][0] == "line":
            a = segs[-2][1] if len(segs) > 1 else loop.start
            b, c = segs[-1][1], s[1]
            if abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) < TOL * max(1.0, math.dist(a, c)):
                segs[-1] = ("line", c)
                continue
        segs.append(s)
    return Loop(start=loop.start, segments=segs)


def _profile(solid, x0: float, y0: float) -> list:
    """The turned part's half section: its faces on the half plane from the axis toward +X, in (radius, z)."""
    import cadquery as cq
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common

    bb = solid.BoundingBox()
    r = max(abs(bb.xmax - x0), abs(bb.xmin - x0), abs(bb.ymax - y0), abs(bb.ymin - y0)) + 1
    corners = [cq.Vector(x0, y0, bb.zmin - 1), cq.Vector(x0 + r, y0, bb.zmin - 1),
               cq.Vector(x0 + r, y0, bb.zmax + 1), cq.Vector(x0, y0, bb.zmax + 1)]
    half = cq.Face.makeFromWires(cq.Wire.makePolygon(corners, close=True))
    op = BRepAlgoAPI_Common(solid.wrapped, half.wrapped)
    if not op.IsDone():
        raise NotConverted("the half section through the axis failed")
    proj = lambda q: (max(0.0, q.X() - x0), q.Z())  # noqa: E731  (a point on the axis is at radius 0 exactly)
    faces = [(_join_lines(_loop(f.outerWire(), proj)), [_join_lines(_loop(w, proj)) for w in f.innerWires()])
             for f in cq.Shape.cast(op.Shape()).Faces()]
    if not faces:
        raise NotConverted("the half section through the axis is empty")
    return faces


def _turned(faces: list, name: str, x0: float, y0: float) -> list[str]:
    """A turned part as a person would model it: its half profile revolved about Z (a groove cut inside the
    profile revolved and cut), moved onto its axis."""
    lines, names = [], []
    for k, (outer, inner) in enumerate(faces, 1):
        tag = "" if len(faces) == 1 else f"_{k}"
        lines.append(f"const profile{tag} = {outer.sketch()};")
        lines.append(f"const revolved{tag} = cad.revolve(profile{tag});")
        cur = f"revolved{tag}"
        for m, i in enumerate(inner, 1):
            lines.append(f"const ring{tag}_{m} = cad.revolve({i.sketch()});")
            lines.append(f"const {cur}_less_{m} = cad.cut({cur}, ring{tag}_{m});")
            cur = f"{cur}_less_{m}"
        names.append(cur)
    whole = names[0]
    for n in names[1:]:
        whole = f"cad.union({whole}, {n})"
    if abs(x0) > TOL or abs(y0) > TOL:
        whole = f"cad.translate({whole}, x: {_mm(x0)}, y: {_mm(y0)})"
    if lines[-1].startswith(f"const {whole} = "):
        lines[-1] = "export " + lines[-1].replace(f"const {whole} = ", f"const {name} = ", 1)
    else:
        lines.append(f"export const {name} = {whole};")
    return lines


# A part drawn along X or Y is turned onto Z, converted there, and the written source turns it back (axis, angle).
ORIENTATIONS = ((None, 0), ("y", 90), ("x", -90))


def _on_z(solid, axis, angle):
    """The solid turned so that the written rotation (about `axis` by `angle` degrees) gives it back."""
    if axis is None:
        return solid
    d = {"x": (1, 0, 0), "y": (0, 1, 0)}[axis]
    return solid.rotate((0, 0, 0), d, -angle)


def _boolean(a, b, kind: str):
    """a minus b ("cut") with faces within 0.1 um taken as one, as a list of solids."""
    import cadquery as cq
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.TopTools import TopTools_ListOfShape

    op = BRepAlgoAPI_Cut()
    args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(a.wrapped)
    tools.Append(b.wrapped)
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetFuzzyValue(1e-4)
    op.Build()
    if not op.IsDone():
        raise NotConverted("a boolean between the turned body and the part failed")
    return cq.Shape.cast(op.Shape()).Solids()


def _defeatured(solid, x0: float, y0: float):
    """The part with every face that turning about (x0, y0) cannot make removed (holes, flats, keyways), the faces
    around each grown to close it: the turned body the part was made from; the part itself when that fails."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
    import cadquery as cq

    drop = [f for f in solid.Faces() if not _turned_face(f, x0, y0)]
    if not drop:
        return solid
    op = BRepAlgoAPI_Defeaturing()
    op.SetShape(solid.wrapped)
    for f in drop:
        op.AddFaceToRemove(f.wrapped)
    op.SetRunParallel(False)
    op.Build()
    if not op.IsDone():
        return solid
    out = cq.Shape.cast(op.Shape()).Solids()
    return out[0] if len(out) == 1 else solid


def _turned_face(f, x0: float, y0: float) -> bool:
    """Whether turning about the line along Z through (x0, y0) makes this face."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    s = BRepAdaptor_Surface(f.wrapped)
    t = s.GetType()
    if t == GeomAbs_Plane:
        return abs(abs(s.Plane().Axis().Direction().Z()) - 1) < 1e-9
    if t == GeomAbs_Sphere:
        c = s.Sphere().Location()
        return math.hypot(c.X() - x0, c.Y() - y0) < TOL
    a = {GeomAbs_Cylinder: s.Cylinder, GeomAbs_Cone: s.Cone, GeomAbs_Torus: s.Torus}.get(t)
    if a is None:
        return False
    ax = a().Axis()
    return (abs(abs(ax.Direction().Z()) - 1) < 1e-9
            and math.hypot(ax.Location().X() - x0, ax.Location().Y() - y0) < TOL)


def _turned_share(solid, x0: float, y0: float) -> float:
    """The share of the part's surface a lathe makes about the Z axis through (x0, y0): faces of revolution on that
    axis (cylinders, cones, spheres, tori) and flat faces square to it."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    turned = total = 0.0
    for f in solid.Faces():
        area = f.Area()
        total += area
        s = BRepAdaptor_Surface(f.wrapped)
        t = s.GetType()
        if t == GeomAbs_Plane:
            ok = abs(abs(s.Plane().Axis().Direction().Z()) - 1) < 1e-9
        elif t == GeomAbs_Sphere:
            c = s.Sphere().Location()
            ok = math.hypot(c.X() - x0, c.Y() - y0) < 1e-6
        elif t in (GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Torus):
            a = (s.Cylinder() if t == GeomAbs_Cylinder else s.Cone() if t == GeomAbs_Cone else s.Torus()).Axis()
            ok = (abs(abs(a.Direction().Z()) - 1) < 1e-9
                  and math.hypot(a.Location().X() - x0, a.Location().Y() - y0) < 1e-6)
        else:
            ok = False
        turned += area if ok else 0.0
    return turned / total if total > 0 else 0.0


def _main_axis(solid) -> tuple:
    """(x, y) of the axis along Z of the part's largest round face (by area): the axis it was turned about."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder

    best = None
    for f in solid.Faces():
        s = BRepAdaptor_Surface(f.wrapped)
        t = s.GetType()
        if t not in (GeomAbs_Cylinder, GeomAbs_Cone):
            continue
        a = s.Cylinder().Axis() if t == GeomAbs_Cylinder else s.Cone().Axis()
        if abs(abs(a.Direction().Z()) - 1) > 1e-9:
            continue
        if best is None or f.Area() > best[0]:
            best = (f.Area(), a.Location().X(), a.Location().Y())
    if best is None:
        raise NotConverted("no round face along Z to turn about")
    return best[1], best[2]


def _piece(shape, tag: str, own: list | None = None, base_box=None) -> list[str]:
    """A cut or added piece as constants, the last named `tag`: straight along Z, X or Y (turned back when not Z)."""
    if own is not None:  # holes first: a bolt hole is a cylinder, though it break through a shoulder
        try:
            return _hole_tools(shape, own, tag, base_box)
        except NotConverted:
            pass
    for axis, angle in ORIENTATIONS:
        s = _on_z(shape, axis, angle)
        inner = tag if axis is None else f"{tag}_on_z"
        try:
            layers = _layers(s, _check_25d(s))
            try:
                body = _readable(layers, inner)
            except NotConverted:
                body = _features(layers, inner)
        except NotConverted:
            continue
        body = _prefixed([ln.replace(f"export const {inner} = ", f"const {inner} = ", 1) for ln in body], tag, inner)
        if axis is not None:
            body.append(f"const {tag} = cad.rotate({inner}, axis: \"{axis}\", angle: {angle} deg);")
        return body
    if own is not None:
        for way in (_plane_tool, _through_tool, _hole_tools):
            try:
                return way(shape, own, tag, base_box)
            except NotConverted:
                continue
    raise NotConverted("a feature on the turned body is not straight along Z, X or Y")


def _prefixed(lines: list[str], tag: str, keep: str) -> list[str]:
    """Each constant the lines declare, but `keep`, named with `tag` in front: a piece's steps (blank, body_1, ...)
    must not clash with another piece's or the main part's."""
    names = [m.group(1) for ln in lines for m in [re.match(r"(?:export )?const (\w+) = ", ln)] if m and m.group(1) != keep]
    out = []
    for ln in lines:
        for n in names:
            ln = re.sub(rf'(?<![\w"]){n}(?![\w"])', f"{tag}_{n}", ln)
        out.append(ln)
    return out


def _hole_tools(shape, own: list, tag: str, base_box=None) -> list[str]:
    """A cut piece made of holes (a bolt hole, a cross hole, holes that meet): each hole wall a cylinder along Z, X or
    Y over the wall's own length (walls of one hole joined end to end), the piece their union. Flat faces square to
    a hole are its bottom."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane

    walls = []  # [axis, angle, x, y, r, z0, z1]
    for f, mine in zip(shape.Faces(), own):
        if not mine:
            continue
        k = BRepAdaptor_Surface(f.wrapped).GetType()
        if k == GeomAbs_Plane:
            continue
        if k != GeomAbs_Cylinder:
            raise NotConverted("a feature on the turned body is not straight holes")
        for axis, angle in ORIENTATIONS:
            g = _on_z(f, axis, angle)
            c = BRepAdaptor_Surface(g.wrapped).Cylinder()
            if abs(abs(c.Axis().Direction().Z()) - 1) > 1e-9:
                continue
            bb = g.BoundingBox()
            walls.append([axis, angle, c.Location().X(), c.Location().Y(), c.Radius(), bb.zmin, bb.zmax])
            break
        else:
            raise NotConverted("a hole is not along Z, X or Y")
    if not walls:
        raise NotConverted("a feature on the turned body is not straight holes")
    holes: list = []
    for w in sorted(walls, key=lambda w: (str(w[0]), round(w[2] / TOL), round(w[3] / TOL), round(w[4] / TOL), w[5])):
        h = holes[-1] if holes else None
        if (h and h[0] == w[0] and abs(h[2] - w[2]) < TOL and abs(h[3] - w[3]) < TOL and abs(h[4] - w[4]) < TOL
                and w[5] <= h[6] + TOL):
            h[6] = max(h[6], w[6])
        else:
            holes.append(list(w))
    tools = []
    for n, (axis, angle, x, y, r, z0, z1) in enumerate(holes, 1):
        tool = f"cad.extrude(cad.circle(radius: {_mm(r)}, x: {_mm(x)}, y: {_mm(y)}), height: {_mm(z1 - z0)})"
        if abs(z0) > TOL:
            tool = f"cad.translate({tool}, z: {_mm(z0)})"
        if axis is not None:
            tool = f"cad.rotate({tool}, axis: \"{axis}\", angle: {angle} deg)"
        tools.append((f"{tag}_{n}", tool))
    if len(tools) == 1:
        return [f"const {tag} = {tools[0][1]};"]
    whole = tools[0][0]
    for n, _ in tools[1:]:
        whole = f"cad.union({whole}, {n})"
    return [f"const {n} = {tool};" for n, tool in tools] + [f"const {tag} = {whole};"]


def _plane_tool(shape, own: list, tag: str, base_box) -> list[str]:
    """A cut piece whose own faces are all flat (a flat, a keyway, a square slot): the tool is the region on the
    piece's side of each upright face, reaching well past the turned body (so no face of the tool lies on the
    body's), over the piece's length or on past the body where the piece ends on its surface."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane

    for axis, angle in ORIENTATIONS:
        s = _on_z(shape, axis, angle)
        cx, cy, _ = s.Center().toTuple()
        halves, ends, ok = [], [], True
        for f, mine in zip(s.Faces(), own):
            if not mine:
                continue
            a = BRepAdaptor_Surface(f.wrapped)
            if a.GetType() != GeomAbs_Plane:
                ok = False
                break
            pl = a.Plane()
            n, o = pl.Axis().Direction(), pl.Location()
            if abs(abs(n.Z()) - 1) < 1e-9:
                ends.append(o.Z())
                continue
            if abs(n.Z()) > 1e-9:
                ok = False
                break
            nx, ny = n.X(), n.Y()
            if (cx - o.X()) * nx + (cy - o.Y()) * ny < 0:
                nx, ny = -nx, -ny
            halves.append((o.X(), o.Y(), nx, ny))
        if not ok or not halves:
            continue
        box = _on_z(base_box, axis, angle).BoundingBox()
        m = 10 + max(box.xmax - box.xmin, box.ymax - box.ymin)
        poly = [(box.xmin - m, box.ymin - m), (box.xmax + m, box.ymin - m), (box.xmax + m, box.ymax + m),
                (box.xmin - m, box.ymax + m)]
        for px, py, nx, ny in halves:  # clip the big square to each face's side (Sutherland-Hodgman)
            side = lambda q: (q[0] - px) * nx + (q[1] - py) * ny  # noqa: E731
            out = []
            for a_, b_ in zip(poly, poly[1:] + poly[:1]):
                sa, sb = side(a_), side(b_)
                if sa >= 0:
                    out.append(a_)
                if (sa >= 0) != (sb >= 0):
                    u = sa / (sa - sb)
                    out.append((a_[0] + u * (b_[0] - a_[0]), a_[1] + u * (b_[1] - a_[1])))
            poly = out
            if len(poly) < 3:
                break
        if len(poly) < 3:
            continue
        bb = s.BoundingBox()
        low = min(ends) if any(abs(e - bb.zmin) < TOL for e in ends) else box.zmin - 1
        high = max(ends) if any(abs(e - bb.zmax) < TOL for e in ends) else box.zmax + 1
        inner = tag if axis is None else f"{tag}_on_z"
        pts = ", ".join(_pt(q) for q in poly)
        tool = f"cad.extrude(cad.polygon([{pts}]), height: {_mm(high - low)})"
        if abs(low) > TOL:
            tool = f"cad.translate({tool}, z: {_mm(low)})"
        body = [f"const {inner} = {tool};"]
        if axis is not None:
            body.append(f"const {tag} = cad.rotate({inner}, axis: \"{axis}\", angle: {angle} deg);")
        return body
    raise NotConverted("a feature on the turned body is not flat faces along Z, X or Y")


def _through_tool(shape, own: list, tag: str, base_box) -> list[str]:
    """A cut piece written as a straight tool of its own faces' outline that runs on past the turned body where the
    piece ends on the body's surface (a cross hole, a radial hole, a flat): its own faces (those turning does not
    make) must be walls along one of Z, X, Y, or ends square to it."""
    import cadquery as cq
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane

    for axis, angle in ORIENTATIONS:
        s = _on_z(shape, axis, angle)
        faces = s.Faces()
        ends, ok = [], True
        for f, mine in zip(faces, own):
            if not mine:
                continue
            a = BRepAdaptor_Surface(f.wrapped)
            k = a.GetType()
            if k == GeomAbs_Plane:
                nz = a.Plane().Axis().Direction().Z()
                if abs(abs(nz) - 1) < 1e-9:
                    ends.append(a.Plane().Location().Z())
                elif abs(nz) > 1e-9:
                    ok = False
            elif k == GeomAbs_Cylinder:
                ok = ok and abs(abs(a.Cylinder().Axis().Direction().Z()) - 1) < 1e-9
            else:
                ok = False
        if not ok:
            continue
        bb = s.BoundingBox()
        box = _on_z(base_box, axis, angle).BoundingBox()
        low = min(ends) if any(abs(e - bb.zmin) < TOL for e in ends) else box.zmin - 1
        high = max(ends) if any(abs(e - bb.zmax) < TOL for e in ends) else box.zmax + 1
        best = None
        for q in (0.5, 0.3, 0.7, 0.15, 0.85):  # the fullest section of the piece across its axis
            z = bb.zmin + q * (bb.zmax - bb.zmin)
            cut = [f for v in cq.Workplane(obj=s).section(z).vals() for f in v.Faces()]
            if len(cut) != 1 or cut[0].innerWires():
                continue
            if best is None or cut[0].Area() > best[0]:
                best = (cut[0].Area(), cut[0])
        if best is None:
            continue
        try:
            loop = _loop(best[1].outerWire())
        except NotConverted:
            continue
        inner = tag if axis is None else f"{tag}_on_z"
        tool = f"cad.extrude({loop.sketch()}, height: {_mm(high - low)})"
        if abs(low) > TOL:
            tool = f"cad.translate({tool}, z: {_mm(low)})"
        body = [f"const {inner} = {tool};"]
        if axis is not None:
            body.append(f"const {tag} = cad.rotate({inner}, axis: \"{axis}\", angle: {angle} deg);")
        return body
    raise NotConverted("a feature on the turned body is not straight along Z, X or Y")


def _turned_with_features(solid, name: str) -> list[str]:
    """A turned body with features turning cannot make (bolt holes, cross holes, flats, keyways, lugs): the body is
    the fullest half section revolved, and each piece the part lacks or adds is cut or joined, written as a
    straight feature of its own."""

    x0, y0 = _main_axis(solid)
    if _turned_share(solid, x0, y0) < 0.5:  # a milled part with a round boss: not worth 48 sections a turn
        raise NotConverted("most of the part's surface is not turned about one axis")
    body = _defeatured(solid, x0, y0)
    try:
        _turned_axis(body)
        best = (0.0, _profile(body.rotate((x0, y0, 0), (x0, y0, 1), -0.37), x0, y0))
    except NotConverted:
        best = None
        for k in range(48):  # else the fullest half section: one between the holes and flats
            ang = 360.0 * (k + 0.37) / 48
            try:
                faces = _profile(solid.rotate((x0, y0, 0), (x0, y0, 1), -ang), x0, y0)
            except NotConverted:
                continue
            area = sum(_area(o) - sum(_area(i) for i in inner) for o, inner in faces)
            if best is None or area > best[0] + 1e-9:
                best = (area, faces)
    if best is None:
        raise NotConverted("no half section through the axis")
    lines = _turned(best[1], "turned", x0, y0)
    lines = [ln.replace("export const turned = ", "const turned = ", 1) for ln in lines]
    base = _built(write_source(Path("x"), "probe", "turned", _turned(best[1], "turned", x0, y0), ""), "turned")
    vol = solid.Volume()
    removed = [s for s in _boolean(base, solid, "cut") if s.Volume() > 1e-6 * vol]
    added = [s for s in _boolean(solid, base, "cut") if s.Volume() > 1e-6 * vol]
    if not removed and not added:
        raise NotConverted("nothing beyond the turned body (already a turned part)")
    if len(removed) + len(added) > 64:
        raise NotConverted("more than 64 features beyond the turned body")
    cur = "turned"
    for k, s in enumerate(added, 1):
        lines += _piece(s, f"boss_{k}")
        lines.append(f"const with_boss_{k} = cad.union({cur}, boss_{k});")
        cur = f"with_boss_{k}"
    counts: dict = {}
    for k, s in enumerate(removed, 1):
        body = _piece(s, "piece", [not _turned_face(f, x0, y0) for f in s.Faces()], base)
        text = "\n".join(body)
        kind = ("hole" if "cad.circle(" in text and "cad.outline(" not in text and "cad.polygon(" not in text
                else "flat" if "cad.polygon(" in text else "cut")
        counts[kind] = counts.get(kind, 0) + 1
        tag = f"{kind}_{counts[kind]}"
        lines += [re.sub(r"(?<![\w\"])piece(?![A-Za-z0-9])", tag, ln) for ln in body]
        lines.append(f"const less_{tag} = cad.cut({cur}, {tag});")
        cur = f"less_{tag}"
    lines[-1] = "export " + lines[-1].replace(f"const {cur} = ", f"const {name} = ", 1)
    return lines


def _area(loop: Loop) -> float:
    """The area inside a loop (arcs taken as their chords through the middle point: enough to rank sections)."""
    if loop.circle:
        return math.pi * loop.circle[2] ** 2
    pts = [loop.start]
    for s in loop.segments:
        pts += [s[2], s[1]] if s[0] == "arc" else [s[1]]
    pts = [q for q in pts if q is not None]  # a segment with no point of its own (a circle's) adds none
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))) / 2


SELECTORS = ("top", "bottom", "all", "convex", "concave", "+x", "-x", "+y", "-y")


def _blend_groups(solid):
    """The faces a fillet or chamfer on a straight part's level edges makes, grouped as (op, size, faces): a fillet
    rounds with cylinders across Z, tori and spheres; a chamfer bevels with tilted planes and cones (sized by its
    height, at 45 degrees). Raises NotConverted when a face is neither."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    groups: dict = {}
    sinks: dict = {}
    top = solid.BoundingBox().zmax
    cylinders = []  # (x, y, r) of the round faces along Z: holes a cone may countersink
    for f in solid.Faces():
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() == GeomAbs_Cylinder and abs(abs(s.Cylinder().Axis().Direction().Z()) - 1) < 1e-9:
            loc = s.Cylinder().Location()
            cylinders.append((loc.X(), loc.Y(), s.Cylinder().Radius()))
    for f in solid.Faces():
        s = BRepAdaptor_Surface(f.wrapped)
        t = s.GetType()
        bb = f.BoundingBox()
        if t == GeomAbs_Plane:
            nz = s.Plane().Axis().Direction().Z()
            if abs(abs(nz) - 1) < 1e-9 or abs(nz) < 1e-9:
                continue
            if abs(abs(nz) - math.sqrt(0.5)) > 1e-6:
                raise NotConverted("a tilted face is not at 45 degrees (not a chamfer of equal sides)")
            key = ("chamfer", round(bb.zmax - bb.zmin, 6))
        elif t == GeomAbs_Cylinder:
            if abs(abs(s.Cylinder().Axis().Direction().Z()) - 1) < 1e-9:
                continue
            key = ("fillet", round(s.Cylinder().Radius(), 6))
        elif t == GeomAbs_Torus:
            key = ("fillet", round(s.Torus().MinorRadius(), 6))
        elif t == GeomAbs_Sphere:
            key = ("fillet", round(s.Sphere().Radius(), 6))
        elif t == GeomAbs_Cone:
            if abs(abs(s.Cone().Axis().Direction().Z()) - 1) > 1e-9:
                raise NotConverted("a cone is not along Z")
            # a 45 degree cone at the top face around a hole of its small radius: the hole's countersink
            # (from the cone itself: a cone may come as two half faces)
            cone = s.Cone()
            loc, d = cone.Location(), cone.Axis().Direction().Z()
            def radius(z):
                return cone.RefRadius() + (z - loc.Z()) * d * math.tan(cone.SemiAngle())
            big, small = radius(bb.zmax), radius(bb.zmin)
            hole = [c for c in cylinders if math.hypot(c[0] - loc.X(), c[1] - loc.Y()) < 1e-5 and abs(c[2] - small) < 1e-5]
            if abs(cone.SemiAngle() - math.pi / 4) < 1e-6 and abs(bb.zmax - top) < 1e-6 and hole and big > small:
                x, y, r = hole[0]
                sinks.setdefault((round(x / TOL), round(y / TOL), round(r / TOL)), (2 * big, []))[1].append(f)
                continue
            key = ("chamfer", round(bb.zmax - bb.zmin, 6))
        else:
            raise NotConverted("a face is freeform (not a fillet or chamfer of a straight part)")
        groups.setdefault(key, []).append(f)
    # sorted by kind and size, so both compilers write them in one order whatever order the file gives the faces
    return sorted(((op, size, faces) for (op, size), faces in groups.items()), key=lambda g: (g[0], g[1])), sinks


def _blended(solid, name: str):
    """A straight part whose level edges are filleted or chamfered: the part without them (found by defeaturing),
    written straight, then each fillet or chamfer on the edges a selector names. Yields every way to try (the
    comparison with the file picks the one that is right)."""
    import itertools

    from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
    import cadquery as cq

    groups, sinks = _blend_groups(solid)
    if not groups and not sinks:
        raise NotConverted("no fillets or chamfers")
    if len(groups) > 12:
        raise NotConverted("more than twelve sizes of fillet and chamfer")
    op = BRepAlgoAPI_Defeaturing()
    op.SetShape(solid.wrapped)
    for _, _, faces in groups:
        for f in faces:
            op.AddFaceToRemove(f.wrapped)
    for _, faces in sinks.values():
        for f in faces:
            op.AddFaceToRemove(f.wrapped)
    op.SetRunParallel(False)
    op.Build()
    out = cq.Shape.cast(op.Shape()).Solids() if op.IsDone() else []
    if len(out) != 1:
        raise NotConverted("the part without its fillets and chamfers could not be made")
    base = out[0]
    layers = _layers(base, _check_25d(base))
    _SINKS.clear()
    _SINKS.update({k: d for k, (d, _) in sinks.items()})
    try:
        try:
            body = _readable(layers, "plain")
        except NotConverted:
            body = _features(layers, "plain")
    finally:
        _SINKS.clear()
    if not groups:  # countersinks only
        yield [ln.replace("export const plain = ", f"export const {name} = ", 1) for ln in body]
        return
    body = [ln.replace("export const plain = ", "const plain = ", 1) for ln in body]
    for order in (itertools.permutations(groups) if len(groups) <= 2 else []):
        for sels in itertools.product(SELECTORS, repeat=len(order)):
            lines, cur = list(body), "plain"
            for k, ((op_, size, _), sel) in enumerate(zip(order, sels), 1):
                arg = "radius" if op_ == "fillet" else "size"
                nxt = name if k == len(order) else f"{op_}ed_{k}"
                lines.append(f"{'export ' if k == len(order) else ''}const {nxt} = "
                             f"cad.{op_}({cur}, edges: \"{sel}\", {arg}: {_mm(size)}, name: \"{op_}_{k}\");")
                cur = nxt
            yield lines
    # else each fillet and chamfer on the very edges it replaced: the edges of the part without them that are not
    # on the file's part (rounded or bevelled away, or filled in), each found by the point at its middle
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_ON

    on_part = BRepClass3d_SolidClassifier(solid.wrapped)
    edges_of: dict = {}
    for e in base.Edges():
        m = e.positionAt(0.5)
        on_part.Perform(gp_Pnt(m.x, m.y, m.z), 1e-5)
        if on_part.State() == TopAbs_ON:
            continue
        v = cq.Vertex.makeVertex(m.x, m.y, m.z)
        k = min(range(len(groups)), key=lambda g: min(f.distance(v) for f in groups[g][2]))
        edges_of.setdefault(k, []).append((m.x, m.y, m.z))
    if sorted(edges_of) != list(range(len(groups))):
        return  # a group with no edge of its own: not a fillet or chamfer of the part's edges
    for descending in (True, False):
        order = sorted(range(len(groups)), key=lambda g: groups[g][1], reverse=descending)
        lines, cur = list(body), "plain"
        for k, g in enumerate(order, 1):
            op_, size, _ = groups[g]
            arg = "radius" if op_ == "fillet" else "size"
            nxt = name if k == len(order) else f"{op_}ed_{k}"
            pts = ", ".join("[" + ", ".join(_mm(c) for c in q) + "]"
                            for q in sorted(edges_of[g], key=lambda q: tuple(math.floor(c / TOL + 0.5) for c in q)))
            lines.append(f"{'export ' if k == len(order) else ''}const {nxt} = "
                         f"cad.{op_}({cur}, edges: cad.edges_at(points: [{pts}]), {arg}: {_mm(size)}, name: \"{op_}_{k}\");")
            cur = nxt
        yield lines


def _forms(solid, name: str, side: bool = False):
    """Each way to write the solid (on Z), most readable first, as (lines, layer count); a way that does not apply
    is skipped."""
    try:
        x0, y0 = _turned_axis(solid)
        yield _turned(_profile(solid, x0, y0), name, x0, y0), "turned"
    except NotConverted:
        pass
    try:
        zs = _check_25d(solid)
        layers = _layers(solid, zs)
    except NotConverted as err:
        layers, why_25d = None, str(err)
    if layers:
        try:
            yield _readable(layers, name), f"{len(layers)} layer(s)"
        except NotConverted:
            pass
    try:
        yield _turned_with_features(solid, name), "turned, with features"
    except NotConverted:
        pass
    if layers:
        yield _features(layers, name), f"{len(layers)} layer(s)"
        return
    try:
        for lines in _blended(solid, name):
            yield lines, "straight, with fillets and chamfers"
    except NotConverted:
        pass
    if side:  # tried only once no orientation gives the part without them
        try:
            yield from _side_holes(solid, name)
        except NotConverted:
            pass
        try:
            yield from _off_axis(solid, name)
        except NotConverted:
            pass
    raise NotConverted(why_25d)


def _side_holes(solid, name: str):
    """A part with round holes drilled through it from the side (along X or Y): the part without them, written as
    any other, then each hole drilled from the face it runs from (cad.holes(..., face: "+x"))."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
    from OCP.GeomAbs import GeomAbs_Cylinder
    import cadquery as cq

    from .cad_shapes import _FACE_X

    groups: dict = {}
    for f in solid.Faces():
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() != GeomAbs_Cylinder:
            continue
        d = s.Cylinder().Axis().Direction()
        comps = (d.X(), d.Y(), d.Z())
        axis = [i for i in range(3) if abs(abs(comps[i]) - 1) < 1e-9]
        if not axis or axis[0] == 2:
            continue
        i = axis[0]
        loc = s.Cylinder().Location()
        pt = (loc.X(), loc.Y(), loc.Z())
        other = tuple(round(pt[k] / TOL) for k in range(3) if k != i)
        groups.setdefault((i, other, round(s.Cylinder().Radius() / TOL)), []).append((f, pt, s.Cylinder().Radius()))
    if not groups:
        raise NotConverted("no round holes from the side")
    box = solid.BoundingBox()
    lo = (box.xmin, box.ymin, box.zmin)
    hi = (box.xmax, box.ymax, box.zmax)
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_OUT

    inside = BRepClass3d_SolidClassifier(solid.wrapped)

    def open_at(i, pt, a):  # whether just past a hole's end, on its axis, is outside the part
        q = list(pt)
        q[i] = a
        inside.Perform(gp_Pnt(*q), 1e-6)
        return inside.State() == TopAbs_OUT

    holes = []
    # in order of axis, place and size, so both compilers number them alike whatever order the file gives the faces
    for (i, _, _), faces in sorted(groups.items(), key=lambda kv: kv[0]):
        ends = [f.BoundingBox() for f, _, _ in faces]
        a0 = min((b.xmin, b.ymin, b.zmin)[i] for b in ends)
        a1 = max((b.xmax, b.ymax, b.zmax)[i] for b in ends)
        pt = faces[0][1]
        # a hole's axis runs through air; a rounded edge's or a boss's through the part: not a hole
        if not open_at(i, pt, (a0 + a1) / 2):
            continue
        # a cut reaches 0.5 mm past an end that opens to the air, so the tool's end is not on the part's face
        a0 -= 0.5 if open_at(i, pt, a0 - 0.25) else 0.0
        a1 += 0.5 if open_at(i, pt, a1 + 0.25) else 0.0
        through = a0 <= lo[i] + 1e-6 and a1 >= hi[i] - 1e-6
        holes.append((i, pt, faces[0][2], [f for f, _, _ in faces], a0, a1, through))
    if not holes:
        raise NotConverted("no round holes from the side")
    op = BRepAlgoAPI_Defeaturing()
    op.SetShape(solid.wrapped)
    for hole in holes:
        for f in hole[3]:
            op.AddFaceToRemove(f.wrapped)
    op.SetRunParallel(False)
    op.Build()
    out = cq.Shape.cast(op.Shape()).Solids() if op.IsDone() else []
    if len(out) != 1 or out[0].Volume() <= solid.Volume():
        raise NotConverted("the part without its side holes could not be made")
    base = out[0]
    # each hole from the +x or +y face, at its centre in that face's own coordinates (std.cad's face plane: the
    # x direction _FACE_X gives, y the normal crossed with it)
    by_face: dict = {}
    for i, pt, r, _, _, _, through in holes:
        if not through:
            by_face = {}
            break
        face = "+x" if i == 0 else "+y"
        nx = tuple(1.0 if k == i else 0.0 for k in range(3))
        xd = _FACE_X[face]
        yd = (nx[1] * xd[2] - nx[2] * xd[1], nx[2] * xd[0] - nx[0] * xd[2], nx[0] * xd[1] - nx[1] * xd[0])
        u = sum(pt[k] * xd[k] for k in range(3))
        v = sum(pt[k] * yd[k] for k in range(3))
        by_face.setdefault((face, round(r / TOL)), []).append((u, v, r))
    tail = []
    cur = "undrilled"
    for n, ((face, _), pts) in enumerate(sorted(by_face.items()), 1):
        label = "side_hole" if len(by_face) == 1 else f"side_hole_{n}"
        d = _mm(2 * pts[0][2])
        if len(pts) == 1:
            call = f"cad.hole({cur}, x: {_mm(pts[0][0])}, y: {_mm(pts[0][1])}, diameter: {d}, face: \"{face}\", name: \"{label}\")"
        else:
            at = ", ".join(_pt(q[:2]) for q in pts)
            call = f"cad.holes({cur}, at: [{at}], diameter: {d}, face: \"{face}\", name: \"{label}\")"
        nxt = f"with_{label}"
        tail.append(f"const {nxt} = {call};")
        cur = nxt
    if tail:
        tail[-1] = tail[-1].replace(f"const {cur} = ", f"export const {name} = ", 1)
    # or each hole cut with a cylinder through the part: std.cad will not drill a hole that breaks into another,
    # which holes made in other programs may
    cuts = []
    cur = "undrilled"
    for k, (i, pt, r, _, a0, a1, _) in enumerate(holes, 1):
        at = [pt[0], pt[1], pt[2]]
        at[i] = (a0 + a1) / 2
        turn = "y" if i == 0 else "x"
        tool = (f"cad.translate(cad.rotate(cad.cylinder(radius: {_mm(r)}, height: {_mm(a1 - a0)}), "
                f"axis: \"{turn}\", angle: 90 deg), x: {_mm(at[0])}, y: {_mm(at[1])}, z: {_mm(at[2])})")
        cuts.append(f"const side_hole_{k} = {tool};")
        cuts.append(f"const with_side_hole_{k} = cad.cut({cur}, side_hole_{k});")
        cur = f"with_side_hole_{k}"
    cuts[-1] = cuts[-1].replace(f"const {cur} = ", f"export const {name} = ", 1)
    try:
        # the part without its side holes named apart from the "plain" a form of its own may use
        for body, how in _forms(base, "undrilled"):
            body = [ln.replace("export const undrilled = ", "const undrilled = ", 1) for ln in body]
            if tail:
                yield body + tail, how + ", with holes from the side"
            yield body + cuts, how + ", with holes cut from the side"
    except NotConverted:
        return


def write_source(path: Path, module: str, part: str, body: list[str], note: str) -> str:
    head = "\n".join("// " + x if x else "//" for x in note.splitlines())
    inner = "\n".join(" " * 8 + ln.replace("\n", "\n" + " " * 8) for ln in body)
    return (f"{head}\nmodule {module} {{\n    export @cad module parts {{\n        import std.cad as cad;\n\n"
            f"{inner}\n    }}\n}}\n")


def _built(source: str, part: str):
    """The part the written source makes, built by the Python evaluator."""
    from .driver import check_text, evaluate

    r = check_text(source)
    if not r.ok:
        raise NotConverted("the written source does not check: " + r.diags.items[0].render())
    ev = evaluate(r)
    if not ev.ok:
        raise NotConverted("the written source does not build: " + "; ".join(d.render() for d in r.diags.items[:1]))
    got = {s.qualified: v for s, v in ev.values}
    v = next((v for q, v in got.items() if q.endswith("parts." + part)), None)
    if v is None or not hasattr(v, "shape"):
        raise NotConverted("the written source did not make the part")
    return v.shape.val()


def _volume(shape) -> float:
    """A solid's volume by adaptive integration to a relative 1e-9: the default estimate can be off by 1e-5 of the
    part where a CAD program's intersection curves are approximations (a cross hole through a shaft)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, g, 1e-9, False)
    return g.Mass()


def _cut_volume(a, b) -> float:
    """The volume of a minus b, by a boolean that treats faces within 0.1 um as one: the written source rounds every
    dimension to a nanometre, and an exact boolean between faces that close can fail outright (it then gives one
    part whole, which would read as nothing shared)."""
    import cadquery as cq
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.TopTools import TopTools_ListOfShape

    op = BRepAlgoAPI_Cut()
    args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(a.wrapped)
    tools.Append(b.wrapped)
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetFuzzyValue(1e-4)
    op.Build()
    if not op.IsDone():
        return float("inf")  # not measured: never taken for a match
    return _volume(cq.Shape.cast(op.Shape()))


def compare(original, rebuilt) -> dict:
    """Volumes, boxes and the volume each has that the other has not (mm^3, mm)."""
    import cadquery as cq

    a = original if isinstance(original, cq.Shape) else original.val()
    b = rebuilt if isinstance(rebuilt, cq.Shape) else rebuilt.val()
    try:
        b.BoundingBox()
    except Exception as err:  # noqa: BLE001 - Open CASCADE: "Bnd_Box is void", a rebuild that made nothing
        raise NotConverted("this way of writing it builds an empty part") from err
    va, vb = _volume(a), _volume(b)
    extra, missing = _cut_volume(b, a), _cut_volume(a, b)
    ba, bb = a.BoundingBox(), b.BoundingBox()
    box = max(abs(ba.xmin - bb.xmin), abs(ba.ymin - bb.ymin), abs(ba.zmin - bb.zmin),
              abs(ba.xmax - bb.xmax), abs(ba.ymax - bb.ymax), abs(ba.zmax - bb.zmax))
    out = {"volume": va, "rebuilt_volume": vb, "extra": extra, "missing": missing, "box": box}
    if (extra + missing > 0.01 * va or extra == float("inf")) and abs(va - vb) <= 1e-6 * va and box <= 1e-5:
        # equal volumes and boxes, yet the boolean says a large part is not shared: either it failed on faces that
        # nearly coincide (it then gives one part whole) or a feature has moved. A difference that large is one
        # points find, so they decide; a small difference the boolean measured stands.
        out["points_disagree"] = _points_disagree(a, b)
    return out


def _points_disagree(a, b, n: int = 20000, seed: int = 191) -> int:
    """How many of n points spread over the parts' box one solid holds and the other does not (a point within
    1e-4 mm of either surface counts as both): the check when a boolean between near-coincident faces fails."""
    import random
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON

    bb = a.BoundingBox()
    rng = random.Random(seed)
    ca, cb = BRepClass3d_SolidClassifier(a.wrapped), BRepClass3d_SolidClassifier(b.wrapped)
    bad = 0
    for _ in range(n):
        p = gp_Pnt(rng.uniform(bb.xmin, bb.xmax), rng.uniform(bb.ymin, bb.ymax), rng.uniform(bb.zmin, bb.zmax))
        ca.Perform(p, 1e-4)
        cb.Perform(p, 1e-4)
        sa, sb = ca.State(), cb.State()
        if TopAbs_ON in (sa, sb):
            continue
        if (sa == TopAbs_IN) != (sb == TopAbs_IN):
            # the classifier can misjudge a point near a degenerate face (a torus of no major radius, as a
            # fillet over an already rounded edge makes): a disagreement counts only when the crossings of rays
            # from the point say so too
            ra, rb = _inside_by_rays(a, p), _inside_by_rays(b, p)
            bad += ra is None or rb is None or ra != rb
    return bad


def _inside_by_rays(shape, p) -> bool | None:
    """Whether p lies inside the solid by the parity of a ray's crossings, the majority of five rays in fixed
    directions; None when a ray grazes a surface (a crossing within 1e-6 mm of the point, or tangent)."""
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.gp import gp_Dir, gp_Lin

    hit = IntCurvesFace_ShapeIntersector()
    hit.Load(shape.wrapped, 1e-7)
    votes = []
    for d in ((0.5773, 0.5774, 0.5774), (-0.3, 0.8, 0.52), (0.71, -0.2, -0.675), (-0.45, -0.62, 0.643),
              (0.11, 0.33, -0.937)):
        hit.Perform(gp_Lin(p, gp_Dir(*d)), 1e-6, 1e9)
        if not hit.IsDone():
            continue
        votes.append(hit.NbPnt() % 2 == 1)
    if not votes:
        return None
    ins = sum(votes)
    return None if 2 * ins == len(votes) else 2 * ins > len(votes)


def matches(c: dict) -> bool:
    same = (abs(c["volume"] - c["rebuilt_volume"]) <= 1e-6 * c["volume"] and c["box"] <= 1e-5)
    return same and ((c["extra"] <= 1e-6 * c["volume"] and c["missing"] <= 1e-6 * c["volume"])
                     or c.get("points_disagree") == 0)


def _relative(step: Path, out: Path | None) -> str:
    """The STEP file as the written source names it: from the .dp file's folder (beside it by default)."""
    import os

    folder = (Path(out).resolve().parent if out else Path(step).resolve().parent)
    return Path(os.path.relpath(Path(step).resolve(), folder)).as_posix()



def _turn_lines(shape: str, d: tuple) -> str:
    """`shape` (made along +Z about the origin) turned so +Z points along the unit vector d: about x by theta, then
    about z by phi, so (0, 0, 1) goes to (sin theta sin phi, -sin theta cos phi, cos theta)."""
    theta = math.degrees(math.acos(max(-1.0, min(1.0, d[2]))))
    phi = math.degrees(math.atan2(d[0], -d[1])) if abs(theta) > 1e-9 and abs(theta - 180) > 1e-9 else 0.0
    out = shape
    if abs(theta) > 1e-9:
        out = f"cad.rotate({out}, axis: \"x\", angle: {_num(theta)} deg)"
    if abs(phi) > 1e-9:
        out = f"cad.rotate({out}, axis: \"z\", angle: {_num(phi)} deg)"
    return out


def _face_prism(face, nv: tuple, off: float, span: float) -> str:
    """A flat face on the plane n . x = off, as the Da Ponte for the region over it: its outer boundary in the plane's
    own frame (the frame _turn_lines turns +Z to n with), extruded `span` out along n from the plane."""
    theta = math.acos(max(-1.0, min(1.0, nv[2])))
    phi = math.atan2(nv[0], -nv[1]) if abs(theta) > 1e-9 and abs(theta - math.pi) > 1e-9 else 0.0
    ct, st, cp, sp = math.cos(theta), math.sin(theta), math.cos(phi), math.sin(phi)
    # R = Rz(phi) Rx(theta); a point's coordinates in the turned frame are R^T p
    rows = ((cp, sp, 0.0), (-sp * ct, cp * ct, st), (sp * st, -cp * st, ct))
    from OCP.BRepTools import BRepTools_WireExplorer

    def local(q):
        return tuple(sum(rows[i][k] * q[k] for k in range(3)) for i in range(2))
    # the outer boundary, edge by edge in order: a straight edge by its ends, a curved one by 16 points along it
    outline = []
    ex = BRepTools_WireExplorer(face.outerWire().wrapped, face.wrapped)
    while ex.More():
        import cadquery as cq

        e = cq.Edge(ex.Current())
        fwd = ex.Orientation() == 0  # TopAbs_FORWARD
        n = 1 if e.geomType() == "LINE" else 16
        qs = [local(e.positionAt(j / n).toTuple()) for j in range(n + 1)]
        outline += (qs if fwd else qs[::-1])[:-1]
        ex.Next()
    pts = []
    for q in outline:
        if not pts or math.dist(q, pts[-1]) > 1e-7:
            pts.append(q)
    if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= 1e-7:
        pts.pop()
    if len(pts) < 3:
        raise NotConverted("a tilted face's outline could not be read")
    shape = f"cad.translate(cad.extrude(cad.polygon([{', '.join(_pt(q) for q in pts)}]), height: {_mm(span)}), z: {_mm(off)})"
    return _turn_lines(shape, nv)


def _hull(pts: list) -> list:
    """The convex hull of points in the plane, counter-clockwise (Andrew's monotone chain), points closer than a
    micrometre merged."""
    ps = sorted({(round(x, 6), round(y, 6)) for x, y in pts})
    if len(ps) < 3:
        return ps

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for q in ps:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 1e-12:
            lo.pop()
        lo.append(q)
    for q in reversed(ps):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], q) <= 1e-12:
            hi.pop()
        hi.append(q)
    return lo[:-1] + hi[:-1]


def _sharp_edge_point(solid, face):
    """The point, on the line where a round's two flat neighbours meet, nearest the round's middle: a point on the
    sharp edge the round replaced. None when the round does not lie between two flat faces."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape
    from OCP.TopoDS import TopoDS
    import cadquery as cq

    m = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(solid.wrapped, TopAbs_EDGE, TopAbs_FACE, m)
    planes = []
    for e in face.Edges():
        if e.geomType() != "LINE":
            continue  # the round's ends (arcs) meet the walls it runs into, not the faces it blends
        for other in m.FindFromKey(e.wrapped):
            g = cq.Face(TopoDS.Face_s(other))
            if g.isSame(face):
                continue
            s = BRepAdaptor_Surface(g.wrapped)
            if s.GetType() == GeomAbs_Plane and not any(g.isSame(h) for h in planes):
                planes.append(g)
    if len(planes) != 2:
        return None
    (n1, d1), (n2, d2) = [((pl.normalAt().x, pl.normalAt().y, pl.normalAt().z),
                           pl.normalAt().dot(pl.Center())) for pl in planes]
    u = (n1[1] * n2[2] - n1[2] * n2[1], n1[2] * n2[0] - n1[0] * n2[2], n1[0] * n2[1] - n1[1] * n2[0])
    uu = sum(c * c for c in u)
    if uu < 1e-12:
        return None
    # a point on both planes: (d1 (n2 x u) + d2 (u x n1)) / |u|^2
    c1 = (n2[1] * u[2] - n2[2] * u[1], n2[2] * u[0] - n2[0] * u[2], n2[0] * u[1] - n2[1] * u[0])
    c2 = (u[1] * n1[2] - u[2] * n1[1], u[2] * n1[0] - u[0] * n1[2], u[0] * n1[1] - u[1] * n1[0])
    p0 = tuple((d1 * c1[k] + d2 * c2[k]) / uu for k in range(3))
    mid = face.Center().toTuple()
    s = sum((mid[k] - p0[k]) * u[k] for k in range(3)) / uu
    return tuple(p0[k] + s * u[k] for k in range(3))


def _off_axis(solid, name: str):
    """A part whose only faces off its main axis are holes along other directions (any, not just X or Y) and flat
    cuts on tilted planes: the part without them (Open CASCADE's defeaturing) written as any other, then each hole
    cut by a cylinder turned to its axis, reaching 0.5 mm past an end open to the air, and each tilted flat by a
    half-space on its plane (a box beyond it). A guess that does not give the file back exactly is refused by the
    comparison, as every other form is."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.TopAbs import TopAbs_OUT, TopAbs_REVERSED
    from OCP.gp import gp_Pnt
    import cadquery as cq

    holes: dict = {}
    planes: dict = {}
    plane_faces: dict = {}
    rounds: dict = {}  # convex round faces off the axis: a boss when they go all the way round, else a fillet's
    cones: dict = {}
    remove = []

    def hollow(f, s, axis) -> bool:
        """Whether a round face is a hole's (the material outside it, its normal facing the axis) and not the
        rounded outside of a fillet along an edge, which the fillets' own step writes."""
        from OCP.gp import gp_Vec

        u = (s.FirstUParameter() + s.LastUParameter()) / 2
        v = (s.FirstVParameter() + s.LastVParameter()) / 2
        q, du, dv_ = gp_Pnt(), gp_Vec(), gp_Vec()
        s.D1(u, v, q, du, dv_)
        n = du.Crossed(dv_)
        if f.wrapped.Orientation() == TopAbs_REVERSED:
            n.Reverse()
        o, d = axis.Location(), axis.Direction()
        w = (q.X() - o.X(), q.Y() - o.Y(), q.Z() - o.Z())
        along = w[0] * d.X() + w[1] * d.Y() + w[2] * d.Z()
        radial = (w[0] - along * d.X(), w[1] - along * d.Y(), w[2] - along * d.Z())
        return n.X() * radial[0] + n.Y() * radial[1] + n.Z() * radial[2] < 0

    def upward(dv):  # one of each axis's two directions, so a hole's faces group together
        if dv[0] < -1e-12 or (abs(dv[0]) <= 1e-12 and (dv[1] < -1e-12 or (abs(dv[1]) <= 1e-12 and dv[2] < 0))):
            return (-dv[0], -dv[1], -dv[2])
        return dv
    for f in solid.Faces():
        s = BRepAdaptor_Surface(f.wrapped)
        if s.GetType() == GeomAbs_Plane:
            pl = s.Plane()
            n = pl.Axis().Direction()
            nv = (n.X(), n.Y(), n.Z())
            if f.wrapped.Orientation() == TopAbs_REVERSED:
                nv = (-nv[0], -nv[1], -nv[2])
            if abs(abs(nv[2]) - 1) < 1e-9 or abs(nv[2]) < 1e-9:
                continue  # level or upright: the main axis's
            o = pl.Location()
            off = nv[0] * o.X() + nv[1] * o.Y() + nv[2] * o.Z()
            pk = tuple(round(c / 1e-9) for c in nv) + (round(off / TOL),)
            planes.setdefault(pk, (nv, off))
            plane_faces.setdefault(pk, []).append(f)
            remove.append(f)
        elif s.GetType() == GeomAbs_Cylinder:
            cyl = s.Cylinder()
            d = cyl.Axis().Direction()
            dv = (d.X(), d.Y(), d.Z())
            if abs(abs(dv[2]) - 1) < 1e-9:
                continue
            if not hollow(f, s, cyl.Axis()):
                dv = upward(dv)
                loc = cyl.Location()
                p0 = (loc.X(), loc.Y(), loc.Z())
                t0 = sum(p0[k] * dv[k] for k in range(3))
                foot = tuple(p0[k] - t0 * dv[k] for k in range(3))
                key = tuple(round(c / 1e-9) for c in dv) + tuple(round(c / TOL) for c in foot) + (round(cyl.Radius() / TOL),)
                rounds.setdefault(key, (dv, foot, cyl.Radius(), []))[3].append((f, s.LastUParameter() - s.FirstUParameter()))
                continue
            dv = upward(dv)
            loc = cyl.Location()
            p0 = (loc.X(), loc.Y(), loc.Z())
            t0 = sum(p0[k] * dv[k] for k in range(3))
            foot = tuple(p0[k] - t0 * dv[k] for k in range(3))  # the axis's point nearest the origin
            key = tuple(round(c / 1e-9) for c in dv) + tuple(round(c / TOL) for c in foot) + (round(cyl.Radius() / TOL),)
            holes.setdefault(key, (dv, foot, cyl.Radius(), []))[3].append(f)
            remove.append(f)
        elif s.GetType() == GeomAbs_Cone:
            cone = s.Cone()
            d = cone.Axis().Direction()
            raw = (d.X(), d.Y(), d.Z())
            if abs(abs(raw[2]) - 1) < 1e-9 or not hollow(f, s, cone.Axis()):
                continue
            dv = upward(raw)
            loc = cone.Location()
            p0 = (loc.X(), loc.Y(), loc.Z())
            t0 = sum(p0[k] * dv[k] for k in range(3))
            foot = tuple(p0[k] - t0 * dv[k] for k in range(3))
            # the radius grows by tan(semi-angle) along the cone's own direction
            slope = math.tan(cone.SemiAngle()) * (1.0 if sum(raw[k] * dv[k] for k in range(3)) > 0 else -1.0)
            key = (tuple(round(c / 1e-9) for c in dv) + tuple(round(c / TOL) for c in foot)
                   + (round(cone.SemiAngle() / 1e-9), round((cone.RefRadius() - t0 * slope) / TOL)))
            cones.setdefault(key, (dv, foot, cone.RefRadius(), t0, slope, []))[5].append(f)
            remove.append(f)
    # a counterbore's step (or a blind hole's flat floor) across an off-axis hole: a flat face square to the hole
    # whose every edge lies between the radii of the holes on its line. It goes with them, or the part without the
    # holes keeps the step and with it the holes' faces
    lines_r: dict = {}
    for dv, foot, r, _ in holes.values():
        lk = tuple(round(c / 1e-9) for c in dv) + tuple(round(c / TOL) for c in foot)
        lines_r.setdefault(lk, (dv, foot, []))[2].append(r)
    if lines_r:
        taken = {id(f) for f in remove}
        for f in solid.Faces():
            if id(f) in taken:
                continue
            s = BRepAdaptor_Surface(f.wrapped)
            if s.GetType() != GeomAbs_Plane:
                continue
            n = s.Plane().Axis().Direction()
            nv = (n.X(), n.Y(), n.Z())
            pts = [q for e in f.Edges() for q in (e.positionAt(j / 8).toTuple() for j in range(9))]
            for dv, foot, rs in lines_r.values():
                if abs(abs(sum(nv[k] * dv[k] for k in range(3))) - 1) > 1e-9 or len(rs) < 1:
                    continue
                def dist(q):
                    t = sum(q[i] * dv[i] for i in range(3))
                    return math.dist(q, tuple(foot[k] + t * dv[k] for k in range(3)))
                if all(dist(q) <= max(rs) + TOL for q in pts):
                    remove.append(f)
                    for pk in [pk for pk, g in plane_faces.items() if any(h is f or h.isSame(f) for h in g)]:
                        plane_faces[pk] = [h for h in plane_faces[pk] if not h.isSame(f)]
                        if not plane_faces[pk]:
                            del plane_faces[pk]
                            planes.pop(pk, None)
                    break
    bosses = []
    edge_rounds: dict = {}  # radius: the points on the sharp edges that rounds along tilted edges replaced
    for dv, foot, r, faces in rounds.values():
        if sum(span for _, span in faces) < 2 * math.pi - 1e-6:
            # part of the way round: a fillet's. Along X or Y the part without the off-axis faces keeps it (the
            # fillets' own step writes it); along a tilted edge it is taken off and put back last, on the edge
            # where its two flat neighbours meet
            if max(abs(c) for c in dv) > 1 - 1e-9:
                continue
            for f, _ in faces:
                q = _sharp_edge_point(solid, f)
                if q is None:
                    raise NotConverted("a round along a tilted edge does not lie between two flat faces")
                edge_rounds.setdefault(round(r / TOL), (r, []))[1].append(q)
                remove.append(f)
            continue
        bosses.append((dv, foot, r, [f for f, _ in faces]))
        remove.extend(f for f, _ in faces)
        # its end: a flat across the axis within its radius, not a cut of the part
        for pk in list(planes):
            nv, off = planes[pk]
            if abs(abs(sum(nv[k] * dv[k] for k in range(3))) - 1) > 1e-9:
                continue
            ends = [g for g in plane_faces[pk] if all(
                math.dist(q, tuple(foot[k] + sum(q[i] * dv[i] for i in range(3)) * dv[k] for k in range(3))) <= r + 1e-6
                for e in g.Edges() for q in (e.positionAt(j / 8).toTuple() for j in range(9)))]
            if ends and len(ends) == len(plane_faces[pk]):
                del planes[pk]
    if not holes and not planes and not cones and not bosses and not edge_rounds:
        raise NotConverted("nothing off the main axis")
    op = BRepAlgoAPI_Defeaturing()
    op.SetShape(solid.wrapped)
    for f in remove:
        op.AddFaceToRemove(f.wrapped)
    op.SetRunParallel(False)
    op.Build()
    out = cq.Shape.cast(op.Shape()).Solids() if op.IsDone() else []
    if len(out) != 1 or (not bosses and out[0].Volume() <= solid.Volume() + 1e-9):
        raise NotConverted("the part without its off-axis features could not be made")
    base = out[0]

    def hole_key(g):
        """The key of the off-axis hole a round face of the part without them still belongs to, or None."""
        if g.geomType() != "CYLINDER":
            return None
        cyl = BRepAdaptor_Surface(g.wrapped).Cylinder()
        d = cyl.Axis().Direction()
        dv = (d.X(), d.Y(), d.Z())
        if abs(abs(dv[2]) - 1) < 1e-9:
            return None
        dv = upward(dv)
        loc = cyl.Location()
        p0 = (loc.X(), loc.Y(), loc.Z())
        t0 = sum(p0[k] * dv[k] for k in range(3))
        foot = tuple(p0[k] - t0 * dv[k] for k in range(3))
        key = tuple(round(c / 1e-9) for c in dv) + tuple(round(c / TOL) for c in foot) + (round(cyl.Radius() / TOL),)
        return key if key in holes else None
    def strip_holes(base):
        for _ in range(2):
            # a hole the defeaturing closed round instead of taking off (its other faces went with it): again, alone
            left = [g for g in base.Faces() if hole_key(g) is not None]
            if not left:
                return base
            again = BRepAlgoAPI_Defeaturing()
            again.SetShape(base.wrapped)
            for g in left:
                again.AddFaceToRemove(g.wrapped)
            ends = []  # each one's floor or step: a flat face square to it, within its radius
            for g in left:
                key = hole_key(g)
                dv, foot, r, _ = holes[key]
                for h in base.Faces():
                    if h.geomType() != "PLANE":
                        continue
                    n = BRepAdaptor_Surface(h.wrapped).Plane().Axis().Direction()
                    if abs(abs(n.X() * dv[0] + n.Y() * dv[1] + n.Z() * dv[2]) - 1) > 1e-9:
                        continue
                    pts = [q for e in h.Edges() for q in (e.positionAt(j / 8).toTuple() for j in range(9))]
                    def dist(q):
                        t = sum(q[i] * dv[i] for i in range(3))
                        return math.dist(q, tuple(foot[k] + t * dv[k] for k in range(3)))
                    if all(dist(q) <= r + TOL for q in pts) and not any(h.isSame(x) for x in ends):
                        ends.append(h)
            for h in ends:
                again.AddFaceToRemove(h.wrapped)
            again.SetRunParallel(False)
            again.Build()
            more = cq.Shape.cast(again.Shape()).Solids() if again.IsDone() else []
            if len(more) != 1 or more[0].Volume() <= base.Volume() + 1e-9:
                return base
            base = more[0]
        return base
    base = strip_holes(base)

    def sloped(g):
        if g.geomType() != "PLANE":
            return False
        n = BRepAdaptor_Surface(g.wrapped).Plane().Axis().Direction()
        return not (abs(abs(n.Z()) - 1) < 1e-9 or abs(n.Z()) < 1e-9)
    for _ in range(2):
        # a pocket's sloped walls stay while its floor holds them: take them off again with the floor they
        # enclose (a level face whose every edge is a sloped wall's)
        walls = [g for g in base.Faces() if sloped(g)]
        if not walls:
            break
        keys = {e.hashCode() for g in walls for e in g.Edges()}
        floors = [g for g in base.Faces() if g.geomType() == "PLANE" and not sloped(g)
                  and all(e.hashCode() in keys for e in g.Edges())]
        again = BRepAlgoAPI_Defeaturing()
        again.SetShape(base.wrapped)
        for g in walls + floors:
            again.AddFaceToRemove(g.wrapped)
        again.SetRunParallel(False)
        again.Build()
        more = cq.Shape.cast(again.Shape()).Solids() if again.IsDone() else []
        if len(more) != 1 or more[0].Volume() <= base.Volume() + 1e-9:
            break
        base = more[0]
    base = strip_holes(base)
    inside = BRepClass3d_SolidClassifier(solid.wrapped)

    def open_at(q):
        inside.Perform(gp_Pnt(*q), 1e-6)
        return inside.State() == TopAbs_OUT

    def ring_open(dv, foot, r, tt):
        """Whether past a hole's end is air across its whole width, not just on its axis: past a counterbore's
        step the narrower hole leaves the axis open while the step's ring is solid."""
        u = (0.0, -dv[2], dv[1]) if abs(dv[0]) < 0.9 else (-dv[1], dv[0], 0.0)
        nu = math.sqrt(sum(c * c for c in u))
        u = tuple(c / nu for c in u)
        w = (dv[1] * u[2] - dv[2] * u[1], dv[2] * u[0] - dv[0] * u[2], dv[0] * u[1] - dv[1] * u[0])
        c0 = tuple(foot[i] + tt * dv[i] for i in range(3))
        pts = [c0] + [tuple(c0[i] + 0.9 * r * (math.cos(a) * u[i] + math.sin(a) * w[i]) for i in range(3))
                      for a in (2 * math.pi * j / 8 for j in range(8))]
        return all(open_at(q) for q in pts)

    box = solid.BoundingBox()
    span = 4 * math.dist((box.xmin, box.ymin, box.zmin), (box.xmax, box.ymax, box.zmax)) + 10
    tools = []
    for k, (dv, foot, r, faces) in enumerate(sorted(bosses, key=lambda h: (h[0], h[1], h[2])), 1):
        # the boss's extent along its axis, from its edges; the end where it meets the part runs 0.5 mm into it
        ts = []
        for f in faces:
            for e in f.Edges():
                for j in range(65):
                    q = e.positionAt(j / 64).toTuple()
                    ts.append(sum(q[i] * dv[i] for i in range(3)))
        a0, a1 = min(ts), max(ts)
        at = lambda tt: tuple(foot[i] + tt * dv[i] for i in range(3))  # noqa: E731
        a0 -= 0.5 if not open_at(at(a0 - 0.25)) else 0.0
        a1 += 0.5 if not open_at(at(a1 + 0.25)) else 0.0
        mid = at((a0 + a1) / 2)
        tool = _turn_lines(f"cad.cylinder(radius: {_mm(r)}, height: {_mm(a1 - a0)})", dv)
        tools.append((f"boss_{k}", f"cad.translate({tool}, x: {_mm(mid[0])}, y: {_mm(mid[1])}, z: {_mm(mid[2])})"))
    for k, (dv, foot, r, faces) in enumerate(sorted(holes.values(), key=lambda h: (h[0], h[1], h[2])), 1):
        # the hole's extent along its axis: its edges, sampled (a hole leaving through a slanted face ends in an
        # ellipse whose far point is no vertex)
        ts = []
        for f in faces:
            for e in f.Edges():
                for j in range(65):
                    q = e.positionAt(j / 64).toTuple()
                    ts.append(sum(q[i] * dv[i] for i in range(3)))
        a0, a1 = min(ts), max(ts)
        at = lambda tt: tuple(foot[i] + tt * dv[i] for i in range(3))  # noqa: E731
        a0 -= 0.5 if ring_open(dv, foot, r, a0 - 0.25) else 0.0
        a1 += 0.5 if ring_open(dv, foot, r, a1 + 0.25) else 0.0
        mid = at((a0 + a1) / 2)
        tool = _turn_lines(f"cad.cylinder(radius: {_mm(r)}, height: {_mm(a1 - a0)})", dv)
        tools.append((f"hole_{k}", f"cad.translate({tool}, x: {_mm(mid[0])}, y: {_mm(mid[1])}, z: {_mm(mid[2])})"))
    for k, (dv, foot, r0, t0, slope, faces) in enumerate(sorted(cones.values(), key=lambda c: (c[0], c[1], c[3])), 1):
        ts = []
        for f in faces:
            for e in f.Edges():
                for j in range(65):
                    q = e.positionAt(j / 64).toTuple()
                    ts.append(sum(q[i] * dv[i] for i in range(3)))
        a0, a1 = min(ts), max(ts)
        at = lambda tt: tuple(foot[i] + tt * dv[i] for i in range(3))  # noqa: E731
        a0 -= 0.5 if open_at(at(a0 - 0.25)) else 0.0
        a1 += 0.5 if open_at(at(a1 + 0.25)) else 0.0
        rad = lambda tt: max(0.0, r0 + (tt - t0) * slope)  # noqa: E731
        profile = (f"cad.polygon([[0 mm, {_mm(a0)}], [{_mm(rad(a0))}, {_mm(a0)}], [{_mm(rad(a1))}, {_mm(a1)}], "
                   f"[0 mm, {_mm(a1)}]])")
        tool = _turn_lines(f"cad.revolve({profile})", dv)
        tools.append((f"cone_{k}", f"cad.translate({tool}, x: {_mm(foot[0])}, y: {_mm(foot[1])}, z: {_mm(foot[2])})"))
    notes = {}
    for k in range(1, len(cones) + 1):
        notes[f"cone_{k}"] = "// a countersink or cone off the main axis: its profile revolved and turned to its axis"
    # the part's edges, sampled: whether anything of it lies beyond a tilted plane
    samples = [e.positionAt(j / 8).toTuple() for e in solid.Edges() for j in range(9)]

    def beyond_box(nv, off):  # the region past the plane n . x = off, as a box beyond it
        c = tuple(nv[i] * (off + span / 2) for i in range(3))
        tool = _turn_lines(f"cad.box(size: [{_mm(span)}, {_mm(span)}, {_mm(span)}])", nv)
        return f"cad.translate({tool}, x: {_mm(c[0])}, y: {_mm(c[1])}, z: {_mm(c[2])})"
    local_faces = []
    k = 0
    for pk in sorted(planes, key=lambda q: planes[q]):
        nv, off = planes[pk]
        on = tuple(nv[i] * off for i in range(3))
        if max(sum(q[i] * nv[i] for i in range(3)) for q in samples) <= off + TOL:
            # nothing of the part beyond the plane: the cut takes everything past it
            k += 1
            tools.append((f"cut_{k}", beyond_box(nv, off)))
            notes[f"cut_{k}"] = (f"// a flat cut: everything past the plane through {_pt(on)} facing "
                                 f"[{', '.join(_num(x) for x in nv)}] (a box beyond it)")
        else:
            local_faces += [(f, nv, off) for f in plane_faces[pk]]
    # the rest are walls of hollows and bevels: what the part without them has that the part has not, piece by
    # piece; a piece whose faces are all flat and which is convex is exactly where its faces' inner sides overlap
    if local_faces:
        try:
            left = base.cut(solid).Solids()
        except Exception:  # noqa: BLE001 - Open CASCADE: a boolean that fails
            left = []
        covered = []
        for piece in sorted(left, key=lambda s: s.Center().toTuple()):
            fs = piece.Faces()
            if piece.Volume() < 1e-9 or any(g.geomType() != "PLANE" for g in fs):
                continue
            pv = [e.positionAt(j / 8).toTuple() for e in piece.Edges() for j in range(9)]
            sides = []
            for g in fs:
                a = BRepAdaptor_Surface(g.wrapped)
                n = a.Plane().Axis().Direction()
                mv = (n.X(), n.Y(), n.Z())
                if g.wrapped.Orientation() == TopAbs_REVERSED:
                    mv = (-mv[0], -mv[1], -mv[2])
                o = a.Plane().Location()
                c0 = mv[0] * o.X() + mv[1] * o.Y() + mv[2] * o.Z()
                key = tuple(round(x / 1e-9) for x in mv) + (round(c0 / TOL),)
                if key not in {s[2] for s in sides}:
                    sides.append(((-mv[0], -mv[1], -mv[2]), -c0, key))
            if not all(sum(q[i] * nv[i] for i in range(3)) >= off - TOL for nv, off, _ in sides for q in pv):
                continue  # not convex
            mine = [f for f, nv, off in local_faces
                    if any(abs(sum(f.Center().toTuple()[i] * s[0][i] for i in range(3)) - s[1]) <= TOL
                           and abs(abs(sum(nv[i] * s[0][i] for i in range(3))) - 1) < 1e-9 for s in sides)]
            if not mine:
                continue
            covered += mine
            k += 1
            tool = beyond_box(sides[0][0], sides[0][1])
            for nv, off, _ in sides[1:]:
                tool = f"cad.intersect({tool}, {beyond_box(nv, off)})"
            tools.append((f"cut_{k}", tool))
            notes[f"cut_{k}"] = (f"// what {'a sloped face takes' if len(mine) == 1 else f'{len(mine)} sloped faces take'} "
                                 f"off: where the inner sides of its {len(sides)} flat faces overlap")
        local_faces = [x for x in local_faces if not any(x[0].isSame(f) for f in covered)]
    # any left: the walls that meet are one hollow, and a convex one is where the open sides of its walls, and of
    # the faces closing it (its floor, its ends), overlap
    def edge_keys(f):
        return {e.hashCode() for e in f.Edges()}
    groups = []
    for item in local_faces:
        keys = edge_keys(item[0])
        joined = [g for g in groups if g[1] & keys]
        merged = ([item], set(keys))
        for g in joined:
            merged[0].extend(g[0])
            merged[1].update(g[1])
            groups.remove(g)
        groups.append(merged)
    for members, keys in groups:
        verts = [e.positionAt(j / 8).toTuple() for f, _, _ in members for e in f.Edges() for j in range(9)]
        sides = [(nv, off) for _, nv, off in members]
        convex = all(sum(q[i] * nv[i] for i in range(3)) >= off - TOL for nv, off in sides for q in verts)
        if convex:
            own = {id(f) for f, _, _ in members}
            for g in solid.Faces():
                if g.geomType() != "PLANE" or not (edge_keys(g) & keys) or any(g.isSame(f) for f, _, _ in members):
                    continue
                a = BRepAdaptor_Surface(g.wrapped)
                n = a.Plane().Axis().Direction()
                mv = (n.X(), n.Y(), n.Z())
                if g.wrapped.Orientation() == TopAbs_REVERSED:
                    mv = (-mv[0], -mv[1], -mv[2])
                o = a.Plane().Location()
                c0 = mv[0] * o.X() + mv[1] * o.Y() + mv[2] * o.Z()
                if all(sum(q[i] * mv[i] for i in range(3)) >= c0 - TOL for q in verts):
                    sides.append((mv, c0))  # its open side holds the whole hollow: it closes it
            del own
        k += 1
        if convex:
            # a convex hollow lies within its faces' extent: their box bounds it where nothing closes it (a groove
            # running out to a hole)
            lo = [min(q[i] for q in verts) for i in range(3)]
            hi = [max(q[i] for q in verts) for i in range(3)]
            size = [max(hi[i] - lo[i], 2 * TOL) for i in range(3)]
            mid = [(hi[i] + lo[i]) / 2 for i in range(3)]
            tool = (f"cad.translate(cad.box(size: [{_mm(size[0])}, {_mm(size[1])}, {_mm(size[2])}]), "
                    f"x: {_mm(mid[0])}, y: {_mm(mid[1])}, z: {_mm(mid[2])})")
            for nv, off in sides:
                tool = f"cad.intersect({tool}, {beyond_box(nv, off)})"
            notes[f"cut_{k}"] = (f"// a hollow with {len(members)} sloped wall(s): where the open sides of its "
                                 f"{len(sides)} faces overlap")
        else:
            prisms = [_face_prism(f, nv, off, span) for f, nv, off in members]
            tool = prisms[0]
            for more in prisms[1:]:
                tool = f"cad.union({tool}, {more})"
            notes[f"cut_{k}"] = (f"// {len(members)} sloped face(s): each face's outline pushed out along its "
                                 f"normal")
        tools.append((f"cut_{k}", tool))
    for k in range(1, len(holes) + 1):
        notes[f"hole_{k}"] = f"// a round hole off the main axis: a cylinder turned to its axis"
    for k in range(1, len(bosses) + 1):
        notes[f"boss_{k}"] = "// a round boss off the main axis: a cylinder turned to its axis, added"
    tail = []
    cur = "without"
    for label, tool in tools:
        tail.append(notes[label])
        tail.append(f"const {label} = {tool};")
        tail.append(f"const with_{label} = cad.{'union' if label.startswith('boss_') else 'cut'}({cur}, {label});")
        cur = f"with_{label}"
    for k, (r, pts) in enumerate(sorted(edge_rounds.values()), 1):
        tail.append("// rounds along tilted edges: on the edges they replaced, each found by a point on it")
        at = ", ".join("[" + ", ".join(_mm(c) for c in q) + "]" for q in pts)
        tail.append(f"const rounded_{k} = cad.fillet({cur}, edges: cad.edges_at(points: [{at}]), radius: {_mm(r)}, name: \"round_{k}\");")
        cur = f"rounded_{k}"
    tail[-1] = tail[-1].replace(f"const {cur} = ", f"export const {name} = ", 1)
    rounds_n = sum(len(pts) for _, pts in edge_rounds.values())
    what = ", ".join(x for x in (f"{len(bosses)} boss(es)" if bosses else "", f"{rounds_n} round(s)" if rounds_n else "", f"{len(holes)} hole(s)" if holes else "", f"{len(cones)} cone(s)" if cones else "",
                                 f"{len(planes)} tilted cut(s)" if planes else "") if x)
    try:
        for body, how in _forms(base, "without"):
            body = [ln.replace("export const without = ", "const without = ", 1) for ln in body]
            yield body + tail, f"{how}, with {what} off its axis"
    except NotConverted:
        return


def convert(step: Path, module: str | None = None, part: str | None = None,
            out: Path | None = None, budget: float = 300.0, isolate: bool = False) -> tuple[str, dict | None, str]:
    """The Da Ponte source for a STEP file, the comparison of its rebuild with the file (None when kept whole), and
    what was done, in a sentence. The search for an exact form stops after `budget` seconds; with `isolate` it runs
    in a child process that is ended at the budget, since one Open CASCADE operation on a large part can itself
    run for many minutes (daponte import does this; tests search in-process)."""
    if isolate:
        import multiprocessing as mp

        ctx = mp.get_context("spawn")
        q = ctx.Queue()
        child = ctx.Process(target=_convert_child, args=(q, str(step), module, part, str(out) if out else None, budget),
                            daemon=True)
        child.start()
        import queue
        import time

        # wait for the answer while the child lives: one that crashed (Open CASCADE can end the process) is
        # reported at once, not after the whole budget
        got, end = None, time.monotonic() + budget + 5
        while got is None and time.monotonic() < end:
            try:
                got = q.get(timeout=0.5)
            except queue.Empty:
                if not child.is_alive():
                    try:
                        got = q.get(timeout=1)
                    except queue.Empty:
                        break
        crashed = got is None and not child.is_alive() and child.exitcode not in (None, 0)
        if child.is_alive():
            child.terminate()
        child.join(5)
        if got is not None:
            return got
        step = Path(step)
        module = module or _ident(step.stem)
        part = part or _ident(step.stem)
        why = (f"Open CASCADE ended the search (exit code {child.exitcode}) while trying a way of writing it" if crashed
               else f"no exact way of writing it found in {budget:g} s (give --time for longer)")
        body = [f"// not converted to features: {why}",
                f"export const {part} = cad.import_step(\"{_relative(step, out)}\");"]
        note = (f"{part}, read from {step.name} by `daponte import` (roadmap item 191) as the file's solid: it can "
                f"be machined, meshed for FEA and assembled, but not edited as code.")
        return write_source(step, module, part, body, note), None, f"kept as the STEP file's solid: {why}"
    step = Path(step)
    module = module or _ident(step.stem)
    part = part or _ident(step.stem)
    original = _solid(step)
    note = (f"{part}, converted from {step.name} by `daponte import` (roadmap item 191); every dimension in mm as the "
            f"file gives it.")
    c, why = None, None
    import time

    deadline = time.monotonic() + budget
    try:
        free = _freeform_faces(original)
        if free:
            # no form writes a spline surface exactly, so no search can succeed: said at once, not after the budget
            raise NotConverted(f"a face is curved other than round ({free} freeform spline surface(s), which no "
                               f"way of writing it makes exactly)")
        for side, (axis, angle) in [(s, o) for s in (False, True) for o in ORIENTATIONS]:
            if time.monotonic() > deadline:
                why = NotConverted(f"no exact way of writing it found in {budget:g} s (give --time for longer)")
                c = None
                break
            solid = _on_z(original, axis, angle)
            inner = part if axis is None else f"{part}_on_z"
            try:
                for body, how in _forms(solid, inner, side):
                    if time.monotonic() > deadline:
                        break
                    if axis is not None:
                        body = [ln.replace(f"export const {inner} = ", f"const {inner} = ", 1) for ln in body]
                        body.append(f"export const {part} = cad.rotate({inner}, axis: \"{axis}\", angle: {angle} deg);")
                    try:
                        src = write_source(step, module, part, body, note)
                        c = compare(original, _built(src, part))
                    except NotConverted:
                        continue
                    if matches(c):
                        raise _Done(src, c, how)
            except NotConverted as err:
                why = why or err
        if c is None:
            raise why or NotConverted("no way of writing the part applies")
        shared = (f"{c['extra'] + c['missing']:.3g} mm^3 not shared" if c["extra"] + c["missing"] < 0.5 * c["volume"]
                  else "the boolean between them failed, so how much they share was not measured")
        raise NotConverted(f"the rebuilt part differs from the file (volume {c['volume']:.6g} vs "
                           f"{c['rebuilt_volume']:.6g} mm^3, {shared})")
    except _Done as ok:
        src, c, how = ok.args
        shared = (f"{c['extra'] + c['missing']:.2g} mm^3 not shared" if "points_disagree" not in c else
                  "every one of 20,000 points inside both or outside both")
        done = f"converted ({how}); the rebuild matches the file (volume {c['volume']:.6g} mm^3, {shared})"
        src = src.replace("\nmodule ", f"\n// Checked: rebuilt from this source, volume {c['volume']:.9g} mm^3 as the "
                          f"file's, nothing one has that the other has not.\nmodule ", 1)
        return src, c, done
    except NotConverted as why:
        body = [f"// not converted to features: {why}",
                f"export const {part} = cad.import_step(\"{_relative(step, out)}\");"]
        note = (f"{part}, read from {step.name} by `daponte import` (roadmap item 191) as the file's solid: it can "
                f"be machined, meshed for FEA and assembled, but not edited as code.")
        return write_source(step, module, part, body, note), None, f"kept as the STEP file's solid: {why}"


def _freeform_faces(solid) -> int:
    """How many faces are spline (or Bezier, offset or other freeform) surfaces."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BezierSurface, GeomAbs_BSplineSurface, GeomAbs_OffsetSurface, GeomAbs_OtherSurface

    free = (GeomAbs_BSplineSurface, GeomAbs_BezierSurface, GeomAbs_OffsetSurface, GeomAbs_OtherSurface)
    return sum(BRepAdaptor_Surface(f.wrapped).GetType() in free for f in solid.Faces())


def _convert_child(q, step: str, module, part, out, budget: float) -> None:
    q.put(convert(Path(step), module, part, Path(out) if out else None, budget=budget))


class _Done(Exception):
    """A written source that rebuilds the file's part (source, comparison, how it was written)."""
