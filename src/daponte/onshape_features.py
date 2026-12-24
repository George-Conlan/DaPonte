"""Onshape's own feature list as Da Ponte code (roadmap item 191i).

`daponte import <Part Studio URL>` reads the Part Studio's features (GET .../features) and its solved sketches
(GET .../sketches?includeGeometry=true) and writes each feature as Da Ponte code under its Onshape name: a sketch as
outlines and circles, an extrude as `cad.extrude` joined to the part, cut from it or intersected with it, a full
revolve as `cad.revolve`, and a fillet or chamfer on edges that Onshape's query names exactly. Each depth, radius and
dimension Onshape gives as a number or a variable becomes a named const.

The first feature this version cannot write stops the translation. The written code is then built and compared with
the STEP Onshape exports, by volume and by what each solid has that the other has not. Code that fails that check is
never written: the import then reads the part from its shape, as for any STEP file, and says which feature stopped
the translation.
"""

from __future__ import annotations

import base64
import math
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .cad_import import Loop, _mm, _num

TOL = 1e-6  # mm

# Length and angle units Onshape writes in expressions: (Da Ponte unit or None, factor to mm or rad)
_LEN = {"mm": ("mm", 1.0), "millimeter": ("mm", 1.0), "cm": ("cm", 10.0), "centimeter": ("cm", 10.0),
        "m": ("m", 1000.0), "meter": ("m", 1000.0), "in": ("inch", 25.4), "inch": ("inch", 25.4),
        "ft": ("ft", 304.8), "foot": ("ft", 304.8), "yd": (None, 914.4), "yard": (None, 914.4),
        "um": (None, 0.001), "micron": (None, 0.001)}
_ANG = {"deg": ("deg", math.pi / 180), "degree": ("deg", math.pi / 180), "rad": ("rad", 1.0),
        "radian": ("rad", 1.0)}
_KEYWORDS = {"module", "import", "export", "const", "fn", "record", "enum", "as", "return", "true", "false",
             "choose", "var", "if", "else", "for", "match", "none", "in", "to", "tol", "with", "subject",
             "minimizing", "maximizing", "cad"}
# Features that make no geometry of the part: passed over
_PASSIVE = {"cPlane", "mateConnector", "assignVariable", "cAxis", "cPoint", "mateConnectorRelation"}
_NICE = {"loft": "a loft", "sweep": "a sweep", "importDerived": "a derived part", "linearPattern": "a linear pattern",
         "circularPattern": "a circular pattern", "curvePattern": "a curve pattern", "mirror": "a mirror",
         "shell": "a shell", "hole": "a hole feature", "draft": "a draft", "thicken": "a thicken",
         "boolean": "a boolean", "splitPart": "a split", "transform": "a transform", "deleteBodies": "a delete",
         "rib": "a rib", "helix": "a helix", "sheetMetalStart": "sheet metal", "moveFace": "a move face",
         "replaceFace": "a replace face", "deleteFace": "a delete face", "modifyFillet": "a modify fillet",
         "wrap": "a wrap", "enclose": "an enclose", "importForeign": "an imported part"}


class Stop(Exception):
    """A feature this version does not translate: why, in a few words."""


@dataclass
class Studio:
    """What Onshape gave for one Part Studio: its feature list, its solved sketches and (when the features use a
    configuration input) its configuration."""
    features: dict
    sketches: dict
    configuration: dict | None = None


@dataclass
class Result:
    source: str | None  # the code, when every feature was translated (not yet checked against the STEP)
    translated: int  # how many features were written
    total: int  # how many features the studio has
    stopped: str | None = None  # "Loft 1 (a loft isn't translated yet)"


# ---------------------------------------------------------------------------------------------------- queries


def decoded(query_string: str) -> str:
    """A query as Onshape serialized it: qCompressed(1.0, "%..." or "&N$<base64 zlib>") opened up, else as given."""
    m = re.search(r'qCompressed\(1\.0,"([^"]*)"', query_string or "")
    if not m:
        return query_string or ""
    s = m.group(1)
    if s.startswith("&"):
        try:
            return zlib.decompress(base64.b64decode(s[1:].partition("$")[2])).decode("utf-8")
        except (ValueError, zlib.error, UnicodeDecodeError):
            return ""
    return s


class _Cursor:
    """Reads the parts of a serialized query this version knows: literal text and length-prefixed strings."""

    def __init__(self, text: str):
        self.t, self.i = text, 0

    def lit(self, s: str) -> None:
        if not self.t.startswith(s, self.i):
            raise Stop("an edge query of a form not translated yet")
        self.i += len(s)

    def string(self) -> str:
        """An S-string: hex lengths of its dot-separated parts, '$', then the parts (joined with '.')."""
        m = re.compile(r"S([0-9a-f]+(?:\.[0-9a-f]+)*)\$").match(self.t, self.i)
        if not m:
            raise Stop("an edge query of a form not translated yet")
        self.i = m.end()
        parts = []
        for n in m.group(1).split("."):
            k = int(n, 16)
            parts.append(self.t[self.i:self.i + k])
            self.i += k
        return ".".join(parts)

    def end(self) -> bool:
        return self.i == len(self.t)


_ENTITY_HEAD = ("Sa$entityTypeBa$EntityTypeS4$EDGESb$historyTypeS8$CREATIONSb$operationIdB2$IdA1")


def cap_edge(text: str) -> dict:
    """The edge an extrude's cap made from one sketch curve, as Onshape names it in a fillet's or chamfer's query:
    {sketch, entity, extrude, start, kind}. Stop for any other query."""
    c = _Cursor(text)
    c.lit("%B5$QueryM6S12$disambiguationDataA1M2S12$disambiguationTypeS13$ORIGINAL_DEPENDENCYS9$originalsA1C0M5"
          + _ENTITY_HEAD)
    op = c.string()
    if not op.endswith(".wireOp"):
        raise Stop("an edge query of a form not translated yet")
    c.lit("S9$queryTypeSd$SKETCH_ENTITYSe$sketchEntityId")
    entity = c.string()
    c.lit("R4R5R6R7S7$isStart")
    start = c.t[c.i:c.i + 1]
    c.i += 1
    c.lit("R8CbA1")
    ext = c.string()
    if not ext.endswith(".opExtrude"):
        raise Stop("an edge query of a form not translated yet")
    c.lit("RbS8$")
    kind = c.t[c.i:]
    if start not in "TF" or kind not in ("CAP_EDGE",):
        raise Stop("an edge query of a form not translated yet")
    return {"sketch": op[:-len(".wireOp")], "entity": entity, "extrude": ext[:-len(".opExtrude")],
            "start": start == "T", "kind": kind}


def sketch_entity(text: str) -> tuple:
    """(sketch feature id, entity id) of a query for one sketch curve (a revolve's axis); Stop otherwise."""
    c = _Cursor(text)
    c.lit("%B5$QueryM5" + _ENTITY_HEAD)
    op = c.string()
    c.lit("S9$queryTypeSd$SKETCH_ENTITYSe$sketchEntityId")
    entity = c.string()
    if not op.endswith(".wireOp") or not c.end():
        raise Stop("its axis is not a line of the sketch")
    return op[:-len(".wireOp")], entity


# ------------------------------------------------------------------------------------------------ expressions


def ident(name: str, taken: set | None = None) -> str:
    """A Da Ponte name for an Onshape name ("Extrude 1" -> extrude_1), unique among `taken` (which it joins)."""
    s = re.sub(r"[^A-Za-z0-9_]+", "_", name or "").strip("_").lower() or "feature"
    if s[0].isdigit():
        s = "f_" + s
    if s in _KEYWORDS:
        s += "_"
    base, n = s, 2
    while taken is not None and s in taken:
        s, n = f"{base}_{n}", n + 1
    if taken is not None:
        taken.add(s)
    return s


def feature_name(name: str) -> str:
    """An Onshape feature's name as a Da Ponte feature name, which must be a plain name: "Fillet 1" -> Fillet_1."""
    s = re.sub(r"\W+", "_", name or "", flags=re.ASCII).strip("_") or "feature"
    return "f_" + s if s[0].isdigit() else s


@dataclass
class Value:
    """An evaluated Onshape expression: its value (mm, rad or plain), what it is, and how Da Ponte writes it."""
    v: float
    kind: str  # "length", "angle" or "number"
    text: str  # Da Ponte source for it
    plain: bool  # a plain number and unit (or a variable), which earns a named const


def _fmt(x: float) -> str:
    return _num(x)


class _Expr:
    """Onshape's expression language, for the part features use: numbers with units, #variables, + - * / ^ and
    brackets."""

    def __init__(self, text: str, variables: dict):
        self.toks = re.findall(r"\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?|#?[A-Za-z_][A-Za-z0-9_]*|\S",
                               text)
        self.k, self.vars = 0, variables

    def peek(self):
        return self.toks[self.k] if self.k < len(self.toks) else None

    def take(self):
        t = self.peek()
        self.k += 1
        return t

    def parse(self) -> tuple:
        v = self.sum()
        if self.peek() is not None:
            raise Stop(f"an expression this version cannot read ({' '.join(self.toks)})")
        return v

    def sum(self):
        a = self.prod()
        while self.peek() in ("+", "-"):
            op = self.take()
            b = self.prod()
            if a[1] != b[1]:
                raise Stop("an expression that adds a length to something else")
            a = (a[0] + b[0] if op == "+" else a[0] - b[0], a[1])
        return a

    def prod(self):
        a = self.power()
        while True:
            t = self.peek()
            if t in ("*", "/"):
                self.take()
                b = self.power()
                a = self._mul(a, b, t == "/")
            elif t is not None and (t in _LEN or t in _ANG):  # "2 in" after a bracket: (3/4) in
                a = self._mul(a, self.atom(), False)
            else:
                return a

    def _mul(self, a, b, div):
        if div:
            if b[0] == 0:
                raise Stop("an expression that divides by zero")
            return (a[0] / b[0], self._dim(a[1], b[1], -1))
        return (a[0] * b[0], self._dim(a[1], b[1], 1))

    @staticmethod
    def _dim(x, y, s):
        L = x[0] + s * y[0]
        A = x[1] + s * y[1]
        return (L, A)

    def power(self):
        a = self.unary()
        if self.peek() == "^":
            self.take()
            b = self.unary()
            if b[1] != (0, 0) or a[1] != (0, 0):
                raise Stop("an expression that raises a quantity to a power")
            a = (a[0] ** b[0], (0, 0))
        return a

    def unary(self):
        if self.peek() == "-":
            self.take()
            v = self.unary()
            return (-v[0], v[1])
        if self.peek() == "+":
            self.take()
        return self.atom()

    def atom(self):
        t = self.take()
        if t is None:
            raise Stop("an expression that ends too soon")
        if t == "(":
            v = self.sum()
            if self.take() != ")":
                raise Stop("an expression with an unclosed bracket")
            return v
        if t in _LEN:
            return (_LEN[t][1], (1, 0))
        if t in _ANG:
            return (_ANG[t][1], (0, 1))
        if t.startswith("#"):
            if t[1:] not in self.vars:
                raise Stop(f"it uses the variable #{t[1:]}, which this version cannot find")
            var = self.vars[t[1:]]
            return (var.v, {"length": (1, 0), "angle": (0, 1), "number": (0, 0)}[var.kind])
        if t in ("PI", "pi"):
            return (math.pi, (0, 0))
        if re.fullmatch(r"\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?", t):
            return (float(t), (0, 0))
        raise Stop(f"an expression this version cannot read ({' '.join(self.toks)})")


def evaluate(expression: str, variables: dict, want: str) -> Value:
    """An Onshape expression ("12 mm", "(3/4) in", "#Length", "2 * #r") as a Value of the kind wanted."""
    expression = (expression or "").strip()
    v, dim = _Expr(expression, variables).parse()
    kinds = {(1, 0): "length", (0, 1): "angle", (0, 0): "number"}
    kind = kinds.get(dim)
    if kind == "number" and want in ("length", "angle"):  # a bare number: its unit is the document's, not known here
        raise Stop(f"the expression {expression} has no unit")
    if kind != want:
        raise Stop(f"the expression {expression} is not a {want}")
    m = re.fullmatch(r"\(?\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*\)?\s*\*?\s*([A-Za-z]+)", expression)
    m2 = re.fullmatch(r"\(\s*(\d+)\s*/\s*(\d+)\s*\)\s*([A-Za-z]+)", expression)
    var = re.fullmatch(r"#([A-Za-z_][A-Za-z0-9_]*)", expression)
    units = _LEN if want == "length" else _ANG
    if var:
        return Value(v, kind, variables[var.group(1)].text_name, True)
    for mm_, num in ((m, lambda g: g.group(1).lstrip("+")), (m2, lambda g: _fmt(int(g.group(1)) / int(g.group(2))))):
        if mm_ and mm_.groups()[-1] in units and units[mm_.groups()[-1]][0]:
            return Value(v, kind, f"{num(mm_)} {units[mm_.groups()[-1]][0]}", True)
    if want == "length":
        return Value(v, kind, _mm(v), False)
    return Value(v, kind, f"{_fmt(math.degrees(v))} deg", False)


@dataclass
class Variable:
    v: float
    kind: str
    text_name: str  # its Da Ponte name


# ---------------------------------------------------------------------------------------------------- sketches


def _p(d) -> tuple:
    return (d["x"] * 1000.0, d["y"] * 1000.0)


@dataclass
class Curve:
    """One sketch curve in the sketch's own 2D coordinates (mm): a line, an arc through a point, or a circle."""
    kind: str  # "line", "arc", "circle"
    id: str
    a: tuple = (0.0, 0.0)  # start (line, arc) or centre (circle)
    b: tuple = (0.0, 0.0)  # end
    through: tuple = (0.0, 0.0)
    r: float = 0.0
    centre: tuple = (0.0, 0.0)
    construction: bool = False

    def samples(self, n: int = 7) -> list:
        """Points spread along the inside of the curve (not its ends)."""
        if self.kind == "line":
            return [(self.a[0] + (self.b[0] - self.a[0]) * t, self.a[1] + (self.b[1] - self.a[1]) * t)
                    for t in [(k + 1) / (n + 1) for k in range(n)]]
        if self.kind == "circle":
            return [(self.a[0] + self.r * math.cos(2 * math.pi * k / n + 0.3),
                     self.a[1] + self.r * math.sin(2 * math.pi * k / n + 0.3)) for k in range(n)]
        a0, sweep = self.angles()
        c = self.centre
        return [(c[0] + self.r * math.cos(a0 + sweep * (k + 1) / (n + 1)),
                 c[1] + self.r * math.sin(a0 + sweep * (k + 1) / (n + 1))) for k in range(n)]

    def angles(self) -> tuple:
        """An arc's start angle and its signed sweep (through its middle point)."""
        c = self.centre
        ang = lambda p: math.atan2(p[1] - c[1], p[0] - c[0])  # noqa: E731
        a0, am, a1 = ang(self.a), ang(self.through), ang(self.b)
        ccw = (am - a0) % (2 * math.pi)
        full = (a1 - a0) % (2 * math.pi)
        return (a0, full) if ccw < full else (a0, full - 2 * math.pi)


@dataclass
class Sketch:
    fid: str
    name: str
    matrix: list  # 16 numbers, row major, metres
    curves: list  # Curve
    constraints: list = field(default_factory=list)

    def frame(self) -> tuple:
        """(origin mm, x direction, y direction, normal) of the sketch plane in the Part Studio."""
        m = self.matrix
        return ((m[3] * 1000, m[7] * 1000, m[11] * 1000), (m[0], m[4], m[8]), (m[1], m[5], m[9]),
                (m[2], m[6], m[10]))

    def world(self, p, offset=(0.0, 0.0, 0.0)) -> tuple:
        o, x, y, _ = self.frame()
        return tuple(o[i] + p[0] * x[i] + p[1] * y[i] + offset[i] for i in range(3))


def sketches_of(info: dict, features: dict) -> dict:
    """Each sketch feature's id -> Sketch, from GET .../sketches (solved geometry) and its constraints from the
    feature list."""
    cons = {}
    for f in features.get("features", []):
        if f.get("btType", "").startswith("BTMSketch"):
            cons[f.get("featureId")] = f.get("constraints", [])
    out = {}
    for s in info.get("sketches", []):
        pts = {e["sketchEntityId"]: _p(e["position2d"]) for e in s.get("entities", [])
               if e.get("sketchEntityType") == "skPoint"}
        curves = []
        for e in s.get("entities", []):
            t, g = e.get("sketchEntityType"), e.get("geometry") or {}
            cid, con = e.get("sketchEntityId", ""), bool(e.get("isConstruction"))
            if t == "skPoint":
                continue
            if t == "skLineSegment":
                curves.append(Curve("line", cid, pts[e["startPointId"]], pts[e["endPointId"]], construction=con))
            elif t == "skCircle":
                curves.append(Curve("circle", cid, _p(g["center2d"]), r=g["radius"] * 1000.0, construction=con))
            elif t == "skArc":
                c, r = _p(g["center2d"]), g["radius"] * 1000.0
                sweep = e["endParameter"] - e["startParameter"]
                a, b = pts[e["startPointId"]], pts[e["endPointId"]]
                if abs(abs(sweep) - 2 * math.pi) < 1e-9:
                    curves.append(Curve("circle", cid, c, r=r, construction=con))
                    continue
                a0 = math.atan2(a[1] - c[1], a[0] - c[0])
                mid = a0 + (-sweep if g.get("clockWise") else sweep) / 2
                curves.append(Curve("arc", cid, a, b, (c[0] + r * math.cos(mid), c[1] + r * math.sin(mid)), r, c,
                                    construction=con))
            else:
                curves.append(Curve(t or "unknown", cid, construction=con))
        out[s.get("featureId")] = Sketch(s.get("featureId"), s.get("name", ""), s.get("sketchMatrix"), curves,
                                         cons.get(s.get("featureId"), []))
    return out


def _poly(loop: Loop | Curve, n_arc: int = 24) -> list:
    """A closed loop as a polygon (arcs and circles divided finely enough to test crossings and nesting)."""
    if isinstance(loop, Curve):  # a circle
        c, r = loop.a, loop.r
        return [(c[0] + r * math.cos(2 * math.pi * k / 64), c[1] + r * math.sin(2 * math.pi * k / 64))
                for k in range(64)]
    pts, cur = [], loop.start
    for s in loop.segments:
        if s[0] == "line":
            pts.append(cur)
        else:
            c = Curve("arc", "", cur, s[1], s[2])
            c.centre, c.r = _centre(cur, s[2], s[1])
            a0, sweep = c.angles()
            pts += [(c.centre[0] + c.r * math.cos(a0 + sweep * k / n_arc),
                     c.centre[1] + c.r * math.sin(a0 + sweep * k / n_arc))
                    for k in range(n_arc)]
        cur = s[1]
    return pts


def _centre(a, m, b) -> tuple:
    ax, ay = a
    bx, by = m
    cx, cy = b
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    return (ux, uy), math.hypot(ax - ux, ay - uy)


def _inside(pt, poly) -> bool:
    x, y = pt
    ins = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            ins = not ins
    return ins


def _cross(p1, p2) -> bool:
    """Whether two closed polygons' edges cross (or touch)."""
    def seg(a, b, c, d):
        def orient(p, q, r):
            return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
        return (o1 * o2 <= 0) and (o3 * o4 <= 0)

    e1 = list(zip(p1, p1[1:] + p1[:1]))
    e2 = list(zip(p2, p2[1:] + p2[:1]))
    for a, b in e1:
        for c, d in e2:
            if max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0]):
                continue
            if max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1]):
                continue
            if seg(a, b, c, d):
                return True
    return False


@dataclass
class Region:
    outer: object  # Loop or a circle Curve
    holes: list


def regions(sk: Sketch, filter_inner: bool = True) -> list:
    """The sketch's regions as a whole-sketch extrude takes them: each outline with the outlines directly inside it
    as holes (an island in a hole is a region of its own). Stop when the curves do not make separate closed loops."""
    curves = [c for c in sk.curves if not c.construction]
    if any(c.kind not in ("line", "arc", "circle") for c in curves):
        kinds = sorted({c.kind for c in curves if c.kind not in ("line", "arc", "circle")})
        raise Stop(f"{sk.name} has curves of a kind not translated yet ({', '.join(kinds)})")
    loops: list = [c for c in curves if c.kind == "circle"]
    open_ = [c for c in curves if c.kind != "circle"]
    key = lambda p: (round(p[0] / 1e-6), round(p[1] / 1e-6))  # noqa: E731
    ends: dict = {}
    for c in open_:
        for p in (c.a, c.b):
            ends.setdefault(key(p), []).append(c)
    if any(len(v) != 2 for v in ends.values()):
        raise Stop(f"{sk.name} has curves that do not join in closed loops, or that branch")
    used: set = set()
    for c0 in open_:
        if c0.id in used:
            continue
        start, cur, at = c0.a, c0, c0.a
        segs, ids = [], []
        while True:
            used.add(cur.id)
            ids.append(cur.id)
            far = cur.b if key(cur.a) == key(at) else cur.a
            if cur.kind == "line":
                segs.append(("line", far))
            else:
                segs.append(("arc", far, cur.through))
            at = far
            if key(at) == key(start):
                break
            nxt = [c for c in ends[key(at)] if c.id != cur.id]
            cur = nxt[0]
            if cur.id in used:
                raise Stop(f"{sk.name} has curves that do not join in closed loops")
        lp = Loop(start=start, segments=segs)
        lp.ids = ids
        loops.append(lp)
    if not loops:
        raise Stop(f"{sk.name} has no closed outline")
    polys = [_poly(lp) for lp in loops]
    for i in range(len(loops)):
        for j in range(i + 1, len(loops)):
            if _cross(polys[i], polys[j]):
                raise Stop(f"{sk.name} has curves that cross, and its regions are not worked out yet")
    depth = []
    for i in range(len(loops)):
        pt = polys[i][0]
        depth.append(sum(1 for j in range(len(loops)) if j != i and _inside(pt, polys[j])))
    out = []
    for i, lp in enumerate(loops):
        if depth[i] % 2:
            continue
        if not filter_inner and depth[i]:
            continue
        holes = [loops[j] for j in range(len(loops)) if depth[j] == depth[i] + 1 and _inside(polys[j][0], polys[i])]
        out.append(Region(lp, holes if filter_inner else []))
    return out


# ------------------------------------------------------------------------------------------------- translation

_PLANES = {2: ("xy", (0, 1), 1.0), 1: ("xz", (0, 2), -1.0), 0: ("yz", (1, 2), 1.0)}  # normal axis -> plane


def _axis(v) -> tuple | None:
    """(index, sign) when v lies along a coordinate axis."""
    for i in range(3):
        if abs(abs(v[i]) - 1) < 1e-9 and all(abs(v[j]) < 1e-9 for j in range(3) if j != i):
            return i, (1.0 if v[i] > 0 else -1.0)
    return None


def _lin(c: float, terms: list) -> str:
    """c mm plus signed names: `12 mm + depth`, `-depth`."""
    out = _mm(c) if abs(c) > TOL or not terms else ""
    for s, name in terms:
        if not out:
            out = name if s > 0 else f"-{name}"
        else:
            out += f" + {name}" if s > 0 else f" - {name}"
    return out


@dataclass
class Placed:
    """An extrude, kept for the edges its caps make: the sketch, its direction and where each cap is."""
    sketch: Sketch
    d: tuple
    start: float  # mm along d from the sketch plane to the start cap
    end: float


class Translator:
    def __init__(self, studio: Studio, part: str, build=None):
        self.studio = studio
        self.part = part
        self.sketches = sketches_of(studio.sketches, studio.features)
        self.taken: set = {part}
        self.lines: list = []
        self.cur: str | None = None
        self.placed: dict = {}
        self.vars: dict = {}
        self.sketch_names: dict = {}  # sketch fid -> {loop key: const name}
        self.translated = 0
        self.pending: list = []
        self._solid_at = None
        self._build = build  # source, name -> the solid (the part so far)
        self._config()

    # the part so far, built, for the features that ask about its shape
    def solid(self):
        from .cad_import import write_source

        if self._build is None or self.cur is None:
            raise Stop("it needs the part so far, which is not built here")
        from .cad_import import NotConverted

        src = write_source(Path("x"), "probe", self.part, self.lines + [f"export const {self.part} = {self.cur};"], "")
        if self._solid_at and self._solid_at[0] == src:
            return self._solid_at[1]
        try:
            solid = self._build(src, self.part)
        except NotConverted as why:
            raise Stop(f"the part up to here does not build ({why})") from None
        self._solid_at = (src, solid)
        return solid

    def _config(self):
        cfg = self.studio.configuration
        if not cfg:
            return
        for p in cfg.get("configurationParameters", []):
            if p.get("btType", "").startswith("BTMConfigurationParameterQuantity"):
                rd = p.get("rangeAndDefault", {})
                unit = {"inch": "in", "millimeter": "mm", "centimeter": "cm", "meter": "m", "foot": "ft",
                        "degree": "deg", "radian": "rad"}.get(rd.get("units", ""), rd.get("units", ""))
                kind = {"LENGTH": "length", "ANGLE": "angle"}.get(p.get("quantityType"), "number")
                expr = f"{_fmt(rd.get('defaultValue', 0.0))} {unit}".strip()
                self._variable(p.get("parameterId", ""), expr, kind,
                               f'configuration input "{p.get("parameterName", "")}" (its default)')

    def _variable(self, name: str, expr: str, kind: str, why: str):
        val = evaluate(expr, self.vars, kind)
        dp = ident(name, self.taken)
        self.lines.append(f"const {dp} = {val.text};  // Onshape: #{name}, {why}")
        self.vars[name] = Variable(val.v, kind, dp)

    def value(self, f: dict, pid: str, kind: str, const: str | None, what: str) -> Value:
        """A parameter's value; a plain number or a variable becomes the named const `const` (when given)."""
        p = _params(f).get(pid)
        if p is None or "expression" not in p:
            raise Stop(f"it has no {what}")
        val = evaluate(p["expression"], self.vars, kind)
        if const and val.plain and not re.fullmatch(r"[A-Za-z_]\w*", val.text):
            name = ident(const, self.taken)
            self.lines.append(f"const {name} = {val.text};  // {what}")
            return Value(val.v, kind, name, True)
        return val

    # ----- each feature
    def run(self) -> Result:
        feats = [f for f in self.studio.features.get("features", [])]
        states = self.studio.features.get("featureStates", {})
        total = len(feats)
        for f in feats:
            name = f.get("name", "")
            if f.get("suppressed"):
                self.lines.append(f"// {name}: suppressed in Onshape")
                self.translated += 1
                continue
            st = states.get(f.get("featureId"), {}).get("featureStatus", "OK")
            try:
                if st not in ("OK", "INFO"):
                    raise Stop(f"Onshape reports it as {st.lower()}")
                self.feature(f)
            except Stop as why:
                return Result(None, self.translated, total, f"{name} ({why})")
            self.translated += 1
        if self.cur is None:
            return Result(None, self.translated, total, "the end of the list (it makes no solid)")
        self.lines.append(f"export const {self.part} = {self.cur};")
        return Result(self.lines, self.translated, total)

    def feature(self, f: dict):
        kind = f.get("featureType", "")
        bt = f.get("btType", "")
        if bt.startswith("BTMSketch"):
            sk = self.sketches.get(f.get("featureId"))
            if sk is None:
                raise Stop("Onshape gave no solved geometry for it")
            self.sketch_names[sk.fid] = {}
            return
        if kind == "assignVariable":
            ps = _params(f)
            vname = ps.get("name", {}).get("value", "")
            vtype = ps.get("variableType", {}).get("value", "LENGTH")
            pid = {"LENGTH": "lengthValue", "ANGLE": "angleValue", "NUMBER": "numberValue",
                   "ANY": "anyValue"}.get(vtype)
            if not vname or pid not in ps:
                raise Stop("a variable of a kind not translated yet")
            k = {"LENGTH": "length", "ANGLE": "angle", "NUMBER": "number"}.get(vtype)
            if k is None:
                raise Stop("a variable of a kind not translated yet")
            self._variable(vname, ps[pid].get("expression", ""), k, f'the variable feature "{f.get("name")}"')
            return
        if kind in _PASSIVE:
            self.lines.append(f"// {f.get('name')}: {kind} (makes no geometry of the part)")
            return
        if kind == "extrude":
            return self.extrude(f)
        if kind == "revolve":
            return self.revolve(f)
        if kind in ("fillet", "chamfer"):
            return self.edge_feature(f, kind)
        raise Stop(f"{_NICE.get(kind, 'a ' + kind + ' feature')} isn't translated yet")

    def _sketch_of(self, f: dict) -> tuple:
        """The sketch and how its regions are taken, from an extrude's or revolve's `entities` query."""
        qs = _params(f).get("entities", {}).get("queries", [])
        if len(qs) != 1:
            raise Stop("it takes regions picked one by one, which aren't translated yet")
        m = re.fullmatch(r'\s*query\s*=\s*qSketchRegion\(id \+ "([^"]+)", (true|false)\);\s*',
                         qs[0].get("queryString") or "")
        if not m:
            raise Stop("it takes regions picked one by one, or faces, which aren't translated yet")
        sk = self.sketches.get(m.group(1))
        if sk is None or m.group(1) not in self.sketch_names:
            raise Stop("its sketch comes later or is not known")
        return sk, m.group(2) == "true"

    def _loop_text(self, sk: Sketch, loop, coords) -> str:
        """The Da Ponte sketch for a loop, in the plane coordinates `coords` maps the sketch's into."""
        if isinstance(loop, Curve):
            x, y = coords(loop.a)
            r = self._dimension(sk, loop.id, loop.r)
            at = (f", x: {_mm(x)}" if abs(x) > TOL else "") + (f", y: {_mm(y)}" if abs(y) > TOL else "")
            return f"cad.circle(radius: {r}{at})"
        mapped = Loop(start=coords(loop.start),
                      segments=[(s[0],) + tuple(coords(p) for p in s[1:]) for s in loop.segments])
        rect = _rect(mapped)
        if rect:
            w, h, cx, cy, sides = rect
            ids = getattr(loop, "ids", [])
            groups = [{ids[i] for i in g if i < len(ids)} for g in sides]  # a rectangle's opposite sides are equal
            ws = self._side_dimension(sk, groups[0], w, "width", groups)
            hs = self._side_dimension(sk, groups[1], h, "height", groups)
            at = (f", x: {_mm(cx)}" if abs(cx) > TOL else "") + (f", y: {_mm(cy)}" if abs(cy) > TOL else "")
            return f"cad.rect(width: {ws}, height: {hs}{at})"
        return mapped.sketch()

    def _dimension(self, sk: Sketch, cid: str, r: float) -> str:
        """A circle's radius: a named const when the sketch dimensions it (by a plain value or a variable)."""
        for c in sk.constraints:
            ps = _params(c)
            if c.get("constraintType") in ("DIAMETER", "RADIUS") and ps.get("localFirst", {}).get("value") == cid:
                try:
                    val = evaluate(ps.get("length", {}).get("expression", ""), self.vars, "length")
                except Stop:
                    break
                dia = c.get("constraintType") == "DIAMETER"
                if abs((val.v / 2 if dia else val.v) - r) > 1e-6:
                    break
                name = self._sketch_const(sk, c, "diameter" if dia else "radius", val)
                return f"{name} / 2" if dia else name
        return _mm(r)

    def _side_dimension(self, sk: Sketch, sides: set, length: float, what: str, groups: list) -> str:
        """A rectangle's width or height: a named const when a LENGTH dimension on one of those sides (or on a
        side made equal to one) gives it."""
        ids = set(sides)
        for _ in range(4):
            for g in groups:
                if g & ids:
                    ids |= g
            for c in sk.constraints:
                if c.get("constraintType") == "EQUAL":
                    ps = _params(c)
                    a, b = ps.get("localFirst", {}).get("value"), ps.get("localSecond", {}).get("value")
                    if a in ids or b in ids:
                        ids |= {a, b}
        for c in sk.constraints:
            ps = _params(c)
            if c.get("constraintType") == "LENGTH" and ps.get("localFirst", {}).get("value") in ids:
                try:
                    val = evaluate(ps.get("length", {}).get("expression", ""), self.vars, "length")
                except Stop:
                    continue
                if abs(val.v - length) <= 1e-6:
                    return self._sketch_const(sk, c, what, val)
        return _mm(length)

    def _sketch_const(self, sk: Sketch, c: dict, what: str, val: Value) -> str:
        """A sketch dimension as a named const (a variable stays the variable; a formula stays its value)."""
        if not val.plain or re.fullmatch(r"[A-Za-z_]\w*", val.text):
            return val.text
        done = self.sketch_names.setdefault(sk.fid, {})
        key = ("dim", id(c))
        if key not in done:
            done[key] = ident(f"{sk.name} {what}", self.taken)
            self.pending.append(f"const {done[key]} = {val.text};  // a dimension of {sk.name}")
        return done[key]

    def _sketch_consts(self, sk: Sketch, filt: bool, coords, tag: str = "") -> list:
        """The sketch's regions as named Da Ponte sketches, written once before the first feature that uses
        them: [(outline name, [hole names])]."""
        done = self.sketch_names.setdefault(sk.fid, {})
        key = ("regions", filt, tag)
        if key in done:
            return done[key]
        regs = regions(sk, filt)
        self.pending = []
        base = ident(sk.name + (f" {tag}" if tag else ""), self.taken)
        out, body = [], []
        many = len(regs) > 1 or any(r.holes for r in regs)
        for j, reg in enumerate(regs, 1):
            outer = base if not many else (f"{base}_outline" if len(regs) == 1 else f"{base}_outline_{j}")
            body.append(f"const {outer} = {self._loop_text(sk, reg.outer, coords)};")
            holes = []
            for m, h in enumerate(reg.holes, 1):
                hn = f"{base}_hole_{m}" if len(regs) == 1 else f"{base}_{j}_hole_{m}"
                body.append(f"const {hn} = {self._loop_text(sk, h, coords)};")
                holes.append(hn)
            out.append((outer, holes))
        self.taken.update(n for o, hs in out for n in [o, *hs])
        where = "" if tag else f", on {_plane_name(sk)}"
        self.lines.append(f"// {sk.name} (an Onshape sketch{where})")
        self.lines += self.pending + body
        self.pending = []
        done[key] = out
        return out

    def extrude(self, f: dict):
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        flag = lambda k: bool(ps.get(k, {}).get("value", False))  # noqa: E731
        if enum("bodyType", "SOLID") != "SOLID":
            raise Stop(f"a {enum('bodyType').lower()} extrude isn't translated yet")
        for k, what in (("hasDraft", "draft"), ("hasOffset", "an end offset"), ("startOffset", "a start offset"),
                        ("hasExtrudeDirection", "a direction of its own")):
            if flag(k):
                raise Stop(f"an extrude with {what} isn't translated yet")
        op = enum("operationType", "NEW")
        if op not in ("NEW", "ADD", "REMOVE", "INTERSECT"):
            raise Stop(f"an extrude that does {op} isn't translated yet")
        sk, filt = self._sketch_of(f)
        if op != "NEW" and self.cur is None:
            raise Stop("it joins or cuts a part that does not exist yet")
        o, x, y, nrm = sk.frame()
        ax = _axis(nrm)
        if ax is None or _axis(x) is None or _axis(y) is None:
            raise Stop(f"{sk.name} is on a tilted plane, which isn't translated yet")
        k, sn = ax
        plane, (iu, iv), sp = _PLANES[k]
        sd = -sn if flag("oppositeDirection") else sn  # the extrude's direction along axis k
        bound = enum("endBound", "BLIND")
        sym = flag("symmetric") or bound == "SYMMETRIC"
        regs = regions(sk, filt)
        c = o[k]
        coords = lambda p: (lambda w: (w[iu], w[iv]))(sk.world(p))  # noqa: E731
        named = self._sketch_consts(sk, filt, coords)
        if bound in ("UP_TO_NEXT", "THROUGH_ALL") and not sym and not flag("hasSecondDirection"):
            depth_mm = self._measured_depth(sk, regs, k, sd, c, bound)
            name = ident(f"{f.get('name')} depth", self.taken)
            self.lines.append(f"const {name} = {_mm(depth_mm)};  // {f.get('name')} goes "
                              f"{bound.lower().replace('_', ' ')} in Onshape: this is how far that is")
            depth = Value(depth_mm, "length", name, True)
        elif bound in ("BLIND", "SYMMETRIC"):
            depth = self.value(f, "depth", "length", f"{f.get('name')} depth", f"the depth of {f.get('name')}")
        else:
            raise Stop(f"an extrude {bound.lower().replace('_', ' ')} isn't translated yet")
        if depth.v <= 0:
            raise Stop("its depth is not positive")
        terms, total = [depth.text], depth.v
        lo = 0.0  # mm along the direction from the sketch plane to the start
        if flag("hasSecondDirection") and not sym:
            if enum("secondDirectionBound", "BLIND") != "BLIND" or not flag("secondDirectionOppositeDirection"):
                raise Stop("an extrude whose second direction is not blind and opposite isn't translated yet")
            d2 = self.value(f, "secondDirectionDepth", "length", f"{f.get('name')} second depth",
                            f"the second depth of {f.get('name')}")
            terms.append(d2.text)
            total += d2.v
            lo = -d2.v
        height = " + ".join(terms)
        # the Da Ponte plane extrudes along its own normal (sign sp) from `at`
        if sym:
            at = _lin(c, [])
        elif sd == sp:
            at = _lin(c, [(-sd, t) for t in terms[1:]])
        else:
            at = _lin(c, [(sd, terms[0])])
        exprs = []
        for outer, holes in named:
            e = self._extruded(outer, plane, at, height, sym)
            for h in holes:
                e = f"cad.cut({e}, {self._extruded(h, plane, at, height, sym)})"
            exprs.append(e)
        self._join(f, op, exprs, "")
        start, end = (-total / 2, total / 2) if sym else (lo, lo + total)
        dvec = tuple(sd if i == k else 0.0 for i in range(3))
        self.placed[f.get("featureId")] = Placed(sk, dvec, start, end)

    def _join(self, f: dict, op: str, exprs: list, how: str):
        """The feature's solid joined to the part, cut from it or intersected with it, named after the feature."""
        name = ident(f.get("name", "feature"), self.taken)
        if len(exprs) > 1:  # one const for each region, then joined
            parts = []
            for j, e in enumerate(exprs, 1):
                parts.append(ident(f"{f.get('name')} region {j}", self.taken))
                self.lines.append(f"const {parts[-1]} = {e};")
            exprs = parts
        whole = exprs[0]
        for e in exprs[1:]:
            whole = f"cad.union({whole}, {e})"
        what = {"NEW": "a new body", "ADD": "added to the part", "REMOVE": "cut from the part",
                "INTERSECT": "intersected with the part"}[op]
        note = f"  // {f.get('name')}: {what}{how}"
        if self.cur is None:
            self.lines.append(f"const {name} = {whole};{note}")
        else:
            fn = {"NEW": "union", "ADD": "union", "REMOVE": "cut", "INTERSECT": "intersect"}[op]
            tool = ident(f"{f.get('name')} {'cut' if op == 'REMOVE' else 'body'}", self.taken)
            self.lines.append(f"const {tool} = {whole};{note}")
            self.lines.append(f"const {name} = cad.{fn}({self.cur}, {tool});")
        self.cur = name

    @staticmethod
    def _extruded(shape: str, plane: str, at: str, height: str, sym: bool) -> str:
        if plane != "xy" or at not in ("0 mm", ""):
            shape = f"cad.on({shape}, plane: \"{plane}\"" + (f", at: {at}" if at not in ("0 mm", "") else "") + ")"
        return f"cad.extrude({shape}, height: {height}" + (", symmetric: true" if sym else "") + ")"

    def _measured_depth(self, sk: Sketch, regs: list, k: int, sd: float, c: float, bound: str) -> float:
        """How far an up-to-next or through-all extrude reaches, measured on the part so far."""
        solid = self.solid()
        if bound == "THROUGH_ALL":
            bb = solid.BoundingBox()
            far = (bb.xmax, bb.ymax, bb.zmax)[k] if sd > 0 else (bb.xmin, bb.ymin, bb.zmin)[k]
            reach = (far - c) * sd
            if reach <= TOL:
                raise Stop("through all reaches nothing of the part")
            return math.ceil((reach + 1.0) * 1000) / 1000
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt

        hit = IntCurvesFace_ShapeIntersector()
        hit.Load(solid.wrapped, 1e-7)
        dvec = tuple(sd if i == k else 0.0 for i in range(3))
        found = []
        for reg in regs:
            for p in _interior(reg):
                w = sk.world(p)
                hit.Perform(gp_Lin(gp_Pnt(*w), gp_Dir(*dvec)), 1e-6, 1e9)
                ts = sorted(hit.WParameter(i) for i in range(1, hit.NbPnt() + 1))
                if ts:
                    found.append(ts[0])
        if not found or max(found) - min(found) > 1e-6:
            raise Stop("up to next does not end on one flat face here")
        return min(found)

    def revolve(self, f: dict):
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        if enum("bodyType", "SOLID") != "SOLID":
            raise Stop("a thin or surface revolve isn't translated yet")
        rtype = enum("revolveType", "FULL")
        if rtype != "FULL":
            raise Stop("a revolve of less than a full turn isn't translated yet")
        op = enum("operationType", "NEW")
        if op not in ("NEW", "ADD", "REMOVE", "INTERSECT"):
            raise Stop(f"a revolve that does {op} isn't translated yet")
        if op != "NEW" and self.cur is None:
            raise Stop("it joins or cuts a part that does not exist yet")
        sk, filt = self._sketch_of(f)
        aq = ps.get("axis", {}).get("queries", [])
        if len(aq) != 1:
            raise Stop("its axis is not one line of the sketch")
        sfid, eid = sketch_entity(decoded(aq[0].get("queryString", "")))
        line = next((c for c in sk.curves if c.id == eid and c.kind == "line"), None)
        if sfid != sk.fid or line is None:
            raise Stop("its axis is not a line of its own sketch")
        # the profile in (r, h): h along the axis line from its start, r the distance from it
        ux, uy = line.b[0] - line.a[0], line.b[1] - line.a[1]
        n = math.hypot(ux, uy)
        ux, uy = ux / n, uy / n
        regs = regions(sk, filt)
        side = None

        def rh(p):
            nonlocal side
            dx, dy = p[0] - line.a[0], p[1] - line.a[1]
            h = dx * ux + dy * uy
            r = dx * -uy + dy * ux
            if abs(r) > 1e-9:
                s = 1 if r > 0 else -1
                if side is None:
                    side = s
                elif side != s:
                    raise Stop("its profile lies on both sides of the axis")
            return (abs(r), h)

        for reg in regs:
            for lp in [reg.outer] + reg.holes:
                for p in _poly(lp):
                    rh(p)
        side = side or 1
        o, x, y, nrm = sk.frame()
        axis_w = tuple(ux * x[i] + uy * y[i] for i in range(3))
        a = _axis(axis_w)
        if a is None:
            raise Stop("its axis is not along X, Y or Z, which isn't translated yet")
        named = self._sketch_consts(sk, filt, rh, "profile")
        exprs = []
        for outer, holes in named:
            e = f"cad.revolve({outer})"
            for h in holes:
                e = f"cad.cut({e}, cad.revolve({h}))"
            exprs.append(e)
        # each made about Z, then turned onto the axis and moved to the axis line's start
        i, sg = a
        turn = {(2, 1.0): None, (2, -1.0): ("x", 180), (0, 1.0): ("y", 90), (0, -1.0): ("y", -90),
                (1, 1.0): ("x", -90), (1, -1.0): ("x", 90)}[(i, sg)]
        start = sk.world(line.a)
        placed = []
        for e in exprs:
            if turn:
                e = f"cad.rotate({e}, axis: \"{turn[0]}\", angle: {turn[1]} deg)"
            if any(abs(v) > TOL for v in start):
                e = f"cad.translate({e}, x: {_mm(start[0])}, y: {_mm(start[1])}, z: {_mm(start[2])})"
            placed.append(e)
        self._join(f, op, placed, ", a full turn")

    def edge_feature(self, f: dict, kind: str):
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        if self.cur is None:
            raise Stop("there is no part yet")
        if kind == "fillet":
            if enum("filletType", "EDGE") != "EDGE" or enum("crossSection", "CIRCULAR") != "CIRCULAR" \
                    or ps.get("isVariable", {}).get("value") or ps.get("isAsymmetric", {}).get("value") \
                    or ps.get("isPartial", {}).get("value") or enum("blendControlType", "RADIUS") != "RADIUS":
                raise Stop("a fillet other than a plain round of one radius isn't translated yet")
            size = self.value(f, "radius", "length", f"{f.get('name')} radius", f"the radius of {f.get('name')}")
        else:
            ct = enum("chamferType", "EQUAL_OFFSETS")
            if ct == "EQUAL_OFFSETS":
                size = self.value(f, "width", "length", f"{f.get('name')} size", f"the size of {f.get('name')}")
            elif ct == "TWO_OFFSETS":
                w1 = evaluate(ps.get("width1", {}).get("expression", ""), self.vars, "length")
                w2 = evaluate(ps.get("width2", {}).get("expression", ""), self.vars, "length")
                if abs(w1.v - w2.v) > 1e-9:
                    raise Stop("a chamfer with two different distances isn't translated yet")
                size = self.value(f, "width1", "length", f"{f.get('name')} size", f"the size of {f.get('name')}")
            else:
                raise Stop("a chamfer set by a distance and an angle isn't translated yet")
        qs = ps.get("entities", {}).get("queries", [])
        if not qs:
            raise Stop("it names no edges")
        curves = []
        for q in qs:
            e = cap_edge(decoded(q.get("queryString", "")))
            pl = self.placed.get(e["extrude"])
            if pl is None or pl.sketch.fid != e["sketch"]:
                raise Stop("its edges come from a feature that was not translated as an extrude")
            cv = next((c for c in pl.sketch.curves if c.id == e["entity"]), None)
            if cv is None:
                raise Stop("its edges come from a sketch curve this version cannot find")
            off = pl.start if e["start"] else pl.end
            curves.append([pl.sketch.world(p, tuple(off * v for v in pl.d)) for p in cv.samples()])
        points = self._edge_points(curves)
        sel = self._named_edges(points)
        text = sel or ("cad.edges_at(points: [" + ", ".join(f"[{_mm(p[0])}, {_mm(p[1])}, {_mm(p[2])}]"
                                                          for p in points) + "])")
        res = ident(f.get("name", kind), self.taken)
        arg = "radius" if kind == "fillet" else "size"
        fname = feature_name(f.get("name", kind))
        note = f"  // Onshape: {f.get('name')}" if fname != f.get("name") else ""
        self.lines.append(f"const {res} = cad.{kind}({self.cur}, edges: {text}, {arg}: {size.text}, "
                          f"name: \"{fname}\");{note}")
        self.cur = res

    def _edge_points(self, curves: list) -> list:
        """One point on each edge of the part so far that the named curves lie along: every sample of a curve on
        exactly one edge, and every curve on some edge."""
        solid = self.solid()
        import cadquery as cq

        edges = solid.Edges()
        chosen, points = [], []
        for samples in curves:
            hit_any = False
            for p in samples:
                v = cq.Vertex.makeVertex(*p)
                on = [e for e in edges if e.distance(v) < 1e-4]
                if len(on) != 1:
                    continue
                hit_any = True
                if not any(on[0].isSame(c) for c in chosen):
                    chosen.append(on[0])
                    points.append(tuple(round(c, 6) for c in p))
            if not hit_any:
                raise Stop("an edge it names is not an edge of the part as translated")
        self._chosen = chosen
        return points

    def _named_edges(self, points: list) -> str | None:
        """A named edge set (`"top"`, `"vertical"`, ...) that is exactly the chosen edges, when there is one."""
        import cadquery as cq

        from .std_cad import CadError, _select_edges

        solid = self.solid()

        class _P:
            shape = cq.Workplane("XY").newObject([solid])
            features: dict = {}

        for name in ("top", "bottom", "+x", "-x", "+y", "-y", "vertical", "|x", "|y", "circular", "all"):
            try:
                got = _select_edges(_P(), name, cq)
            except CadError:
                continue
            if len(got) == len(self._chosen) and all(any(g.isSame(c) for c in self._chosen) for g in got):
                return f'"{name}"'
        return None


def _plane_name(sk: Sketch) -> str:
    """Where a sketch lies, as Onshape names its planes: "the Top plane", or a plane through a point."""
    o, x, y, n = sk.frame()
    r = lambda v: tuple(round(c, 9) + 0.0 for c in v)  # noqa: E731
    std = {((1, 0, 0), (0, 1, 0)): "Top", ((1, 0, 0), (0, 0, 1)): "Front", ((0, 1, 0), (0, 0, 1)): "Right"}
    name = std.get((r(x), r(y)))
    if name and all(abs(c) < TOL for c in o):
        return f"the {name} plane"
    ax = _axis(n)
    if ax:
        return f"a plane at {'xyz'[ax[0]]} = {_mm(o[ax[0]])}"
    return "a tilted plane"


def _params(f: dict) -> dict:
    out = {}
    for p in f.get("parameters", []):
        p = p.get("message", p) if isinstance(p, dict) else {}
        if "parameterId" in p:
            out[p["parameterId"]] = p
    return out


def _rect(loop: Loop):
    """(width, height, centre x, centre y, (ids of width sides, ids of height sides)) when a loop is a rectangle
    along the axes; the ids are filled by the caller's curve order (kept as indexes here)."""
    if len(loop.segments) != 4 or any(s[0] != "line" for s in loop.segments):
        return None
    pts = [loop.start] + [s[1] for s in loop.segments[:-1]]
    xs = sorted({round(p[0], 6) for p in pts})
    ys = sorted({round(p[1], 6) for p in pts})
    if len(xs) != 2 or len(ys) != 2:
        return None
    for a, b in zip(pts, pts[1:] + pts[:1]):
        if abs(a[0] - b[0]) > 1e-6 and abs(a[1] - b[1]) > 1e-6:
            return None
    across = [i for i, (a, b) in enumerate(zip(pts, pts[1:] + pts[:1])) if abs(a[1] - b[1]) <= 1e-6]
    up = [i for i in range(4) if i not in across]
    return xs[1] - xs[0], ys[1] - ys[0], (xs[0] + xs[1]) / 2, (ys[0] + ys[1]) / 2, (across, up)


def _interior(reg: Region, n: int = 9) -> list:
    """Points inside a region (inside its outline, outside its holes) on a grid over its box."""
    outer = _poly(reg.outer)
    holes = [_poly(h) for h in reg.holes]
    xs = [p[0] for p in outer]
    ys = [p[1] for p in outer]
    out = []
    for i in range(n):
        for j in range(n):
            p = (min(xs) + (max(xs) - min(xs)) * (i + 0.5) / n, min(ys) + (max(ys) - min(ys)) * (j + 0.5) / n)
            if _inside(p, outer) and not any(_inside(p, h) for h in holes):
                out.append(p)
    return out


# -------------------------------------------------------------------------------------------------- the import


def translate(studio: Studio, step: Path, module: str, part: str, title: str = "") -> tuple:
    """The Part Studio's features as Da Ponte source, checked against Onshape's STEP of it: (source, comparison,
    what was done) when the rebuild matches, else (None, None, why it was not used)."""
    from .cad_import import NotConverted, _built, _solid, compare, matches, write_source

    def build(src, name):
        return _built(src, name)

    t = Translator(studio, part, build=build)
    try:
        r = t.run()
    except NotConverted as why:
        return None, None, f"the part so far does not build ({why})"
    if r.source is None:
        return None, None, f"stopped at {r.stopped}"
    note = (f"{part}, translated from Onshape's feature list{(' for ' + title) if title else ''} by `daponte "
            f"import` (roadmap item 191i): each value is named after its Onshape feature.")
    src = write_source(Path(step), module, part, r.source, note)
    try:
        c = compare(_solid(Path(step)), _built(src, part))
    except NotConverted as why:
        return None, None, f"the translated code does not build the part ({why})"
    if not matches(c):
        return None, None, (f"the translated code builds a different part from Onshape's (volume "
                            f"{c['rebuilt_volume']:.6g} against {c['volume']:.6g} mm^3)")
    n = r.translated
    src = src.replace("\nmodule ", f"\n// Checked: rebuilt from this source, volume {c['volume']:.9g} mm^3 as "
                      f"Onshape's STEP, nothing one has that the other has not.\nmodule ", 1)
    return src, c, (f"translated from Onshape's feature list ({n} feature{'s' if n != 1 else ''}); the rebuild "
                    f"matches Onshape's STEP (volume {c['volume']:.6g} mm^3)")


__all__ = ["Result", "Stop", "Studio", "Translator", "cap_edge", "decoded", "evaluate", "ident", "regions",
           "sketch_entity", "sketches_of", "translate"]
