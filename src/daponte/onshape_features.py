"""Onshape's own feature list as Da Ponte code (roadmap item 191i).

`daponte import <Part Studio URL>` reads the Part Studio's features (GET .../features) and its solved sketches
(GET .../sketches?includeGeometry=true) and writes each feature as Da Ponte code under its Onshape name. A sketch
becomes outlines and circles. Its curves may cross: they are split into regions (sketch_regions.py), and an extrude
takes the whole sketch or the regions picked in Onshape, which its query names by the curves round them. An extrude
may also start from a flat face an earlier extrude's cap made. Extrudes and revolves (whole turns or part of one)
are joined to the part, cut from it or intersected with it. Fillets and chamfers (of one distance, two, or a
distance and an angle) go on edges an extrude's cap made from a sketch curve, or swept from a sketch point. Shells,
hole features, and linear and circular patterns and mirrors of features or of parts are written with std.cad's
own calls. A studio of several parts writes each part as its own const. Each depth, radius and dimension Onshape
gives as a number or a variable becomes a named const.

The first feature this version cannot write stops the translation. The written code is then built and compared with
the STEP Onshape exports, by volume and by what each solid has that the other has not. Where Onshape's answers do
not say which way a convention goes (the face an uneven chamfer's first distance is on, which way a part of a turn
or a pattern runs), the code is written one way, and if it does not match, the other ways are tried. Code that
fails that check is never written: the import then reads the part from its shape, as for any STEP file, and says
which feature stopped the translation.
"""

from __future__ import annotations

import base64
import math
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .cad_import import Loop, NotConverted, _mm, _num

TOL = 1e-6  # mm

# Length and angle units Onshape writes in expressions: (Da Ponte unit or None, factor to mm or rad)
_LEN = {"mm": ("mm", 1.0), "millimeter": ("mm", 1.0), "cm": ("cm", 10.0), "centimeter": ("cm", 10.0),
        "m": ("m", 1000.0), "meter": ("m", 1000.0), "in": ("inch", 25.4), "inch": ("inch", 25.4),
        "ft": ("ft", 304.8), "foot": ("ft", 304.8), "yd": (None, 914.4), "yard": (None, 914.4),
        "um": (None, 0.001), "micron": (None, 0.001)}
_ANG = {"deg": ("deg", math.pi / 180), "degree": ("deg", math.pi / 180), "rad": ("rad", 1.0),
        "radian": ("rad", 1.0)}
_KEYWORDS = {"module", "import", "export", "const", "fn", "record", "enum", "as", "return", "true", "false",
             "choose", "var", "if", "else", "for", "while", "break", "continue", "match", "none", "in", "to", "tol", "with", "subject",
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
    derived: dict = field(default_factory=dict)  # a derived feature's id -> (the path the code names, the STEP file)
    derived_sketches: dict = field(default_factory=dict)  # a derived feature's id -> the other studio's sketches


def sketch_points(info: dict) -> dict:
    """Every named point of a studio's solved sketches, in the Part Studio (mm): {sketch feature id: {point id:
    (x, y, z)}}. Onshape answers in one of two shapes (entities with position2d, or geomEntities with point)."""
    out = {}
    for s in info.get("sketches", []):
        m = s.get("sketchMatrix") or s.get("transformMatrix")
        if not m:
            continue
        pts = {}
        for e in s.get("entities", []):
            if e.get("sketchEntityType") == "skPoint" and e.get("position2d"):
                pts[e["sketchEntityId"]] = (e["position2d"]["x"], e["position2d"]["y"])
        for e in s.get("geomEntities", []):
            if e.get("entityType") == "point" and e.get("point"):
                pts[e["id"]] = tuple(e["point"])
        out[s.get("featureId")] = {k: tuple(1000 * (m[3 + 4 * i] + u * m[4 * i] + v * m[1 + 4 * i])
                                            for i in range(3)) for k, (u, v) in pts.items()}
    return out


@dataclass
class Result:
    source: str | None  # the code, when every feature was translated (not yet checked against the STEP)
    translated: int  # how many features were written
    total: int  # how many features the studio has
    stopped: str | None = None  # "Loft 1 (a loft isn't translated yet)"
    parts: int = 1  # how many parts the code makes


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


class _Between(Exception):
    """An edge query names its edge by the faces that meet there, which only the part as built can answer."""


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


def query_tokens(text: str) -> list:
    """A serialized query as tokens, in order: ("S", text) for each string (its parts looked up where it repeats
    parts of earlier ones), ("T", None) and ("F", None) for flags, and the rest (maps, arrays, repeats of earlier
    strings, numbers) as their letter and number. Strings and their parts are numbered as they come, type names
    included, each dotted string's parts before the whole."""
    t = text[1:] if text.startswith("%") else text
    table: list = []
    out: list = []
    i = 0
    head = re.compile(r"([SB])(-?[0-9a-f]+(?:\.-?[0-9a-f]+)*)\$")
    other = re.compile(r"([RCMAD])(-?[0-9a-f.]+(?:[eE][-+]?\d+)?)")
    while i < len(t):
        m = head.match(t, i)
        if m:
            i = m.end()
            parts = []
            dotted = "." in m.group(2)
            for n in m.group(2).split("."):
                if n.startswith("-"):
                    k = int(n[1:], 16)
                    if k >= len(table):
                        raise Stop("a query of a form not translated yet")
                    parts.append(table[k])
                else:
                    k = int(n, 16)
                    parts.append(t[i:i + k])
                    i += k
                    if dotted:  # a dotted string's new parts are numbered as they come; a repeated part is not again
                        table.append(parts[-1])
            whole = ".".join(parts)
            table.append(whole)
            out.append((m.group(1), whole))
            continue
        m = other.match(t, i)
        if m:
            i = m.end()
            out.append((m.group(1), m.group(2)))
            continue
        out.append((t[i], None))
        i += 1
    return out


def query_strings(text: str) -> list:
    """The strings a serialized query writes out (type names left out), in order."""
    return [v for k, v in query_tokens(decoded(text)) if k == "S"]


def _flag(text: str, key: str):
    """The first flag written after the string `key` (True, False, or None when there is none)."""
    toks = query_tokens(decoded(text))
    for j, (k, v) in enumerate(toks[:-1]):
        if k == "S" and v == key and toks[j + 1][0] in "TF":
            return toks[j + 1][0] == "T"
    return None


# words a sketch region's query may use, and nothing else
_REGION_WORDS = {"TOPOLOGY", "ORDER", "IMPRINT", "INTERSECT", "SKETCH_ENTITY", "FACE", "EDGE", "VERTEX", "CREATION",
                 "ORIGINAL_DEPENDENCY"}


def _frame_of(sk) -> str:
    """cad.on's arguments for a sketch's own plane: its origin, x direction and normal."""
    o, x, _y, n = sk.frame()
    return (f"origin: [{', '.join(_mm(v) for v in o)}], x: [{', '.join(_num(v) for v in x)}], "
            f"normal: [{', '.join(_num(v) for v in n)}]")


def _is_region(text: str) -> bool:
    """Whether a query names sketch regions (whole sketches or picked regions), as an extrude's profile does."""
    if re.fullmatch(r'\s*query\s*=\s*qSketchRegion\(id \+ "([^"]+)", (true|false)\);\s*', text or ""):
        return True
    try:
        region_query(text)
        return True
    except Stop:
        return False


def region_query(text: str) -> tuple:
    """(sketch feature id, the ids of the sketch curves it names) of a query for a sketch region picked by
    clicking it: Onshape names the region by the curves round it. Stop for any other query."""
    strings = query_strings(text)
    if "FACE" not in strings or "SKETCH_ENTITY" not in strings:
        raise Stop("it takes faces, which aren't translated yet")
    ops = {s.rsplit(".", 1)[0] for s in strings if s.endswith((".wireOp", ".imprint"))}
    words = {s for s in strings if re.fullmatch(r"[A-Z][A-Z_]+", s)}
    if len(ops) != 1 or words - _REGION_WORDS or any(s.endswith("Op") and not s.endswith(".wireOp")
                                                     for s in strings):
        raise Stop("it takes faces, which aren't translated yet")
    (fid,) = ops
    return fid, strings


def cap_face(text: str) -> dict:
    """The face an extrude's start or end cap made, as a query names it: {extrude, start, sketch, entities}. Stop
    for any other query."""
    strings = query_strings(text)
    words = {s for s in strings if re.fullmatch(r"[A-Z][A-Z_]+", s)}
    exts = [s for s in strings if s.endswith(".opExtrude")]
    sketches = {s[:-len(".wireOp")] for s in strings if s.endswith(".wireOp")}
    start = _flag(text, "isStart")
    if "CAP_FACE" not in words or len(exts) != 1 or len(sketches) > 1 or start is None \
            or words - {"CAP_FACE", "FACE", "EDGE", "CREATION", "SKETCH_ENTITY", "ORIGINAL_DEPENDENCY"} \
            or any(s.endswith("Op") and not s.endswith(".wireOp") for s in strings):
        raise Stop("it takes a face of a form not translated yet")
    return {"extrude": exts[0][:-len(".opExtrude")], "start": start, "sketch": next(iter(sketches), None),
            "strings": strings}


def derived_cap(text: str) -> dict:
    """The extrude's start or end cap a face query names first when the face has since been changed by a boolean
    (merged with another part's face, or cut): {extrude, start}. Its plane is the cap's. Stop for any other query."""
    ss = query_strings(text)
    if not ss or ss[0] != "derivedFrom" or "CAP_FACE" not in ss:
        raise Stop("it takes a face of a form not translated yet")
    head = ss[:ss.index("CAP_FACE")]
    exts = [s for s in head if s.endswith(".opExtrude")]
    start = _flag(text, "isStart")
    if len(exts) != 1 or start is None or "SWEPT_FACE" in head or any(s.endswith(".opBoolean") for s in head):
        raise Stop("it takes a face of a form not translated yet")
    return {"extrude": exts[0][:-len(".opExtrude")], "start": start}


def sketch_point(text: str) -> tuple:
    """(sketch feature id, point id) of a query for one sketch point (a hole's location); Stop otherwise."""
    strings = query_strings(text)
    sketches = [x for x in strings if x.endswith(".wireOp")]
    words = {x for x in strings if re.fullmatch(r"[A-Z][A-Z_]+", x)}
    named = [x for x in strings if x not in sketches and x not in _QUERY_KEYS and not re.fullmatch(r"[A-Z][A-Z_]+", x)]
    if len(sketches) != 1 or len(named) != 1 or words - {"VERTEX", "CREATION", "SKETCH_ENTITY"}:
        raise Stop("a point query of a form not translated yet")
    return sketches[0][:-len(".wireOp")], named[0]


# the names of the fields of a serialized query
_QUERY_KEYS = {"disambiguationData", "disambiguationType", "originals", "entityType", "historyType", "operationId",
               "queryType", "sketchEntityId", "isStart", "derivedFrom", "entities", "order", "instanceName",
               "derivedFromFaces"}


def swept_edge(text: str) -> dict:
    """The edge an extrude swept from one sketch point (a corner of its outline), as a fillet's or chamfer's query
    names it: {sketch, entity, extrude}. Stop for any other query."""
    strings = query_strings(text)
    words = {s for s in strings if re.fullmatch(r"[A-Z][A-Z_]+", s)}
    exts = [s for s in strings if s.endswith(".opExtrude")]
    sketches = [s for s in strings if s.endswith(".wireOp")]
    named = [s for s in strings if not re.fullmatch(r"[A-Z][A-Z_]+", s) and s not in exts + sketches
             and s not in _QUERY_KEYS]
    if "SWEPT_EDGE" not in words or len(exts) != 1 or len(sketches) != 1 or len(named) != 1 \
            or words - {"SWEPT_EDGE", "EDGE", "VERTEX", "CREATION", "SKETCH_ENTITY", "ORIGINAL_DEPENDENCY"}:
        raise Stop("an edge query of a form not translated yet")
    return {"sketch": sketches[0][:-len(".wireOp")], "entity": named[0], "extrude": exts[0][:-len(".opExtrude")]}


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
    pts: tuple = ()  # a spline: the points it passes through, its ends included (mm); a B-spline: its poles
    dirs: tuple = ()  # a spline: its start and end directions, or none
    bs: tuple = ()  # a B-spline: (degree, whole knot vector from 0 to 1, weights or none)

    def samples(self, n: int = 7) -> list:
        """Points spread along the inside of the curve (not its ends)."""
        if self.kind == "spline":
            from .sketch_regions import _along, spline_points

            poly = spline_points(self.pts, self.dirs, bs=self.bs)
            return [_along(poly, (k + 1) / (n + 1)) for k in range(n)]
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
    points: dict = field(default_factory=dict)  # sketch point id -> its (x, y): points and the ends of curves

    def frame(self) -> tuple:
        """(origin mm, x direction, y direction, normal) of the sketch plane in the Part Studio."""
        m = self.matrix
        return ((m[3] * 1000, m[7] * 1000, m[11] * 1000), (m[0], m[4], m[8]), (m[1], m[5], m[9]),
                (m[2], m[6], m[10]))

    def world(self, p, offset=(0.0, 0.0, 0.0)) -> tuple:
        o, x, y, _ = self.frame()
        return tuple(o[i] + p[0] * x[i] + p[1] * y[i] + offset[i] for i in range(3))


SPLINE_ENDS = 1e-4  # mm: how far a B-spline's ends in the feature list may lie from the solved sketch's points


def _bspline_curve(e: dict, g: dict, pts: dict, cid: str, con: bool) -> Curve:
    """A sketch curve Onshape's sketch answer gives no shape for (an offset of a spline) from the B-spline the
    feature list keeps for it: trimmed to the part the sketch uses, its ends put on the solved sketch's points.
    The feature list keeps the shape the sketch last had when it was edited, so a sketch solved again since (its
    dimensions driven by variables) no longer lies there, and is not translated."""
    from .sketch_regions import bspline_piece

    p, n = int(g.get("degree", 0)), int(g.get("controlPointCount", 0))
    cp, ks = g.get("controlPoints") or [], [float(k) for k in g.get("knots") or []]
    if g.get("isRational"):
        return Curve("rational spline", cid, construction=con)
    if g.get("isPeriodic") or int(g.get("dimension", 2)) != 2 or p < 1 or len(cp) != 2 * n or len(ks) != n + p + 1 \
            or any(ks[i] != ks[0] for i in range(p + 1)) or any(ks[-1 - i] != ks[-1] for i in range(p + 1)):
        return Curve("closed or unclamped spline", cid, construction=con)
    a, b = pts.get(e.get("startPointId", "")), pts.get(e.get("endPointId", ""))
    if a is None or b is None:
        return Curve("spline without end points", cid, construction=con)
    poles = [(cp[2 * i] * 1000.0, cp[2 * i + 1] * 1000.0) for i in range(n)]
    t0, t1 = float(e.get("startParam", ks[0])), float(e.get("endParam", ks[-1]))
    poles, bs = bspline_piece(poles, (p, tuple(ks), ()), max(t0, ks[0]), min(t1, ks[-1]))
    if math.dist(poles[0], a) > SPLINE_ENDS or math.dist(poles[-1], b) > SPLINE_ENDS:
        return Curve("moved spline", cid, construction=con)
    poles[0], poles[-1] = a, b
    return Curve("spline", cid, a, b, construction=con, pts=tuple(poles), bs=bs)


def sketches_of(info: dict, features: dict) -> dict:
    """Each sketch feature's id -> Sketch, from GET .../sketches (solved geometry) and its constraints from the
    feature list; a spline the sketch answer gives no shape for, from the B-spline the feature list keeps."""
    cons, kept = {}, {}
    for f in features.get("features", []):
        if f.get("btType", "").startswith("BTMSketch"):
            cons[f.get("featureId")] = f.get("constraints", [])
            kept[f.get("featureId")] = {e.get("entityId"): e for e in f.get("entities", [])
                                        if (e.get("geometry") or {}).get("btType", "").startswith("BTCurveGeometrySpline")}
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
            elif t == "skInterpolatedSplineSegment" and g.get("interpolationPoints2d") and not g.get("isPeriodic") \
                    and g.get("startDerivative2d") and g.get("endDerivative2d"):
                # Onshape gives a spline's end derivatives; one without them is left for the shape import
                ps_ = [_p(q) for q in g["interpolationPoints2d"]]
                dirs = tuple((q["x"] * 1000.0, q["y"] * 1000.0) for q in (g["startDerivative2d"], g["endDerivative2d"]))
                if abs(e.get("startParameter", 0.0)) > 1e-9 or abs(e.get("endParameter", 1.0) - 1.0) > 1e-9:
                    curves.append(Curve("trimmed spline", cid, construction=con))  # a piece of a longer spline
                else:
                    curves.append(Curve("spline", cid, ps_[0], ps_[-1], construction=con, pts=tuple(ps_),
                                        dirs=dirs))
            elif t == "skSplineSegment" and cid in kept.get(s.get("featureId"), {}):
                k = kept[s.get("featureId")][cid]
                curves.append(_bspline_curve(k, k["geometry"], pts, cid, con))
            else:
                curves.append(Curve(t or "unknown", cid, construction=con))
        out[s.get("featureId")] = Sketch(s.get("featureId"), s.get("name", ""), s.get("sketchMatrix"), curves,
                                         cons.get(s.get("featureId"), []), pts)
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


@dataclass
class Region:
    outer: object  # Loop or a circle Curve
    holes: list


def _arrangement(sk: Sketch):
    """The sketch's curves split where they meet, and the regions they bound (worked out once per sketch)."""
    from . import sketch_regions as sr

    if getattr(sk, "_arr", None) is not None:
        return sk._arr
    curves = [c for c in sk.curves if not c.construction]
    moved = [c.id for c in curves if c.kind == "moved spline"]
    if moved:
        raise Stop(f"{sk.name} was solved again since its spline {moved[0]} was drawn (the feature list keeps the old "
                   "shape, and the sketch answer gives none)")
    if any(c.kind not in ("line", "arc", "circle", "spline") for c in curves):
        kinds = sorted({c.kind for c in curves if c.kind not in ("line", "arc", "circle", "spline")})
        raise Stop(f"{sk.name} has curves of a kind not translated yet ({', '.join(kinds)})")
    try:
        arr = sr.arrange(curves)
    except sr.RegionError as why:
        raise Stop(f"{sk.name}: {why}") from None
    if not arr.faces:
        raise Stop(f"{sk.name} has no closed outline")
    sk._arr = arr
    return arr


def _as_loop(ring):
    """A region's boundary as the Loop (or circle Curve) the code is written from, each piece with its curve's id."""
    from . import sketch_regions as sr

    runs = sr.simplified(ring)
    if len(runs) == 1 and runs[0][0] == "circle":
        kind, centre, r, _, src, _ = runs[0]
        return Curve("circle", src, centre, r=r)
    lp = Loop(start=runs[0][1], segments=[("line", e) if k == "line" else ("spline", e, *m) if k == "spline" else
                                          ("arc", e, m) for k, _, e, m, _, _ in runs])
    lp.ids = [src for *_, src, _ in runs]
    return lp


def _regions_of(faces: list) -> list:
    """Regions taken together, joined where they meet, as Regions."""
    from . import sketch_regions as sr

    try:
        whole = sr.merged(faces)
    except sr.RegionError as why:
        raise Stop(str(why)) from None
    return [Region(_as_loop(f.outer), [_as_loop(h) for h in f.holes]) for f in whole]


def regions(sk: Sketch, filter_inner: bool = True) -> list:
    """The sketch's regions as a whole-sketch extrude takes them: each outline with the outlines directly inside it
    as holes (an island in a hole is a region of its own; regions that touch are one). Curves may cross: they are
    split where they meet. With filter_inner false, the holes are filled too."""
    arr = _arrangement(sk)
    faces = [f for f, d in zip(arr.faces, arr.depth) if d % 2 == 0] if filter_inner else list(arr.faces)
    return _regions_of(faces)


def picked_regions(sk: Sketch, named: list, choose=None) -> list:
    """The regions of the sketch picked one by one: for each pick, the ids its query names. A pick names the curves
    round its region; the region is the one that has every named curve on its boundary. Where several regions have
    them all (circles that overlap), the picks are a choice among the sets of different regions they could be:
    `choose(n)` says which of the n (tried each way against Onshape's STEP), or the import stops."""
    import itertools

    arr = _arrangement(sk)
    ids = {c.id for c in sk.curves if not c.construction}
    options = []
    for strings in named:
        want = {x for x in strings if x in ids}
        if not want:
            raise Stop(f"a region it picks names no curve of {sk.name}")
        hits = [i for i, f in enumerate(arr.faces) if want <= f.ids()]
        if not hits:
            raise Stop(f"a region it picks is not a region of {sk.name} as solved")
        options.append(hits)
    sets = []
    for combo in itertools.product(*options):
        s = tuple(sorted(set(combo)))
        if len(set(combo)) == len(combo) or all(len(o) == 1 for o in options):
            if s not in sets:
                sets.append(s)
    if not sets:
        raise Stop(f"the regions it picks in {sk.name} cannot be told apart")
    if len(sets) > 1 and choose is None:
        raise Stop(f"a region it picks in {sk.name} cannot be told from the others")
    which = sets[choose(len(sets)) if len(sets) > 1 else 0]
    return _regions_of([arr.faces[i] for i in which]), which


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
    drafted: bool = False  # its sides lean in or out


@dataclass(eq=False)
class Body:
    """One part of the Part Studio as translated: the const that holds it now, and the features that made it."""
    name: str
    made_by: set = field(default_factory=set)  # feature ids
    last_cut: tuple = ()  # (its const after a cut, its const before, the cut's tool) while the cut is the last change


class Translator:
    def __init__(self, studio: Studio, part: str, build=None, flips: frozenset = frozenset()):
        self.studio = studio
        self.part = part
        self.sketches = sketches_of(studio.sketches, studio.features)
        self.taken: set = {part}
        self.lines: list = []
        self.bodies: list = []  # Body, in the order Onshape made them
        self.tools: dict = {}  # feature id -> (the const of the solid it added or cut, its operation)
        self.placed: dict = {}
        self.loft_caps: dict = {}  # a loft profile's sketch id -> (axis, level, sketch, region)
        self.surfaces: dict = {}  # a surface extrude's feature id -> (its path's const, its height, how many curves)
        self.walls = False  # a thicken made a wall: its faces are offsets, which Onshape approximates
        self.near = False  # a shell or a thin or scaled sweep: faces Onshape approximates more loosely (near_matches)
        self.vars: dict = {}
        self.sketch_names: dict = {}  # sketch fid -> {loop key: const name}
        self.translated = 0
        self.pending: list = []
        self._solid_at = None
        self._build = build  # source, name -> the solid (the part so far)
        self.flips = flips  # the conventions to take the other way round ("chamfer", "revolve", "pattern")
        self.flippable: set = set()  # the conventions this translation used, which the check may ask to flip
        self._config()

    @property
    def cur(self) -> str | None:
        """The part so far, when there is one part (else None)."""
        return self.bodies[0].name if len(self.bodies) == 1 else None

    def _all(self) -> str:
        whole = self.bodies[0].name
        for b in self.bodies[1:]:
            whole = f"cad.union({whole}, {b.name})"
        return whole

    # the part so far, built, for the features that ask about its shape
    def solid(self, expr: str | None = None):
        """The part so far built (every part together), or the solid `expr` makes."""
        from .cad_import import write_source

        if self._build is None or not self.bodies:
            raise Stop("it needs the part so far, which is not built here")
        src = write_source(Path("x"), "probe", self.part,
                           self.lines + [f"export const {self.part} = {expr or self._all()};"], "")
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
        if not self.bodies:
            return Result(None, self.translated, total, "the end of the list (it makes no solid)")
        if len(self.bodies) == 1:
            self.lines.append(f"export const {self.part} = {self.bodies[0].name};")
        else:
            self.lines.append(f"// The Part Studio makes {len(self.bodies)} parts, each its own const")
            for j, b in enumerate(self.bodies, 1):
                self.lines.append(f"export const {self.part}_{j} = {b.name};")
            self.lines.append(f"export const {self.part} = {self._all()};  // every part together")
        return Result(self.lines, self.translated, total, parts=len(self.bodies))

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
        if kind == "shell":
            return self.shell(f)
        if kind in ("linearPattern", "circularPattern", "mirror"):
            return self.pattern(f, kind)
        if kind == "hole":
            return self.hole(f)
        if kind == "loft":
            return self.loft(f)
        if kind == "sweep":
            return self.sweep(f)
        if kind == "thicken":
            return self.thicken(f)
        if kind == "importDerived":
            return self.derived(f)
        if kind == "booleanBodies":
            return self.boolean(f)
        raise Stop(f"{_NICE.get(kind, 'a ' + kind + ' feature')} isn't translated yet")

    def _profile(self, f: dict) -> tuple:
        """The sketch (or the face, as a sketch on its plane) and the regions an extrude's or revolve's `entities`
        query takes: (sketch, regions, a key naming that choice)."""
        qs = _params(f).get("entities", {}).get("queries", [])
        if not qs:
            raise Stop("it takes nothing to extrude")
        whole = [re.fullmatch(r'\s*query\s*=\s*qSketchRegion\(id \+ "([^"]+)", (true|false)\);\s*',
                              q.get("queryString") or "") for q in qs]
        if len(qs) == 1 and whole[0]:
            sk = self._known_sketch(whole[0].group(1))
            filt = whole[0].group(2) == "true"
            return sk, regions(sk, filt), ("all", filt)
        if any(whole):
            raise Stop("it takes a whole sketch and more, which isn't translated yet")
        texts = [q.get("queryString", "") for q in qs]
        try:
            picks = [region_query(t) for t in texts]
        except Stop:
            if len(texts) == 1:
                return self._face_profile(f, texts[0])
            raise
        fids = {fid for fid, _ in picks}
        if len(fids) != 1:
            raise Stop("it picks regions of more than one sketch, which isn't translated yet")
        sk = self._known_sketch(fids.pop())
        key = f"{f.get('featureId')}:{sk.fid}"
        regs, which = picked_regions(sk, [strings for _, strings in picks], lambda n, key=key: self._choose(key, n))
        return sk, regs, ("picked",) + which

    def _choose(self, key: str, n: int) -> int:
        """Which of n readings Onshape's answers leave open: a number in bits the rebuild check flips, each reading
        tried until one rebuilds Onshape's part."""
        if n > 8:
            raise Stop("it picks regions that could be read too many ways")
        bits = (n - 1).bit_length()
        names = [f"pick:{key}:{b}" for b in range(bits)]
        self.flippable.update(names)
        k = sum(1 << b for b, nm in enumerate(names) if nm in self.flips)
        if k >= n:
            raise Stop("that reading of its regions does not exist")
        return k

    def _known_sketch(self, fid: str) -> Sketch:
        sk = self.sketches.get(fid)
        if sk is None or fid not in self.sketch_names:
            raise Stop("its sketch comes later or is not known")
        return sk

    def _cap_face_on(self, text: str, solid=None) -> tuple:
        """The flat face of the part so far that an extrude's cap made, as a face query names it: (the face, the
        axis it is square to, where it lies along that axis)."""
        cap = cap_face(text)
        pl = self.placed.get(cap["extrude"])
        if pl is None:
            raise Stop("it extrudes a face of a feature that was not translated as an extrude")
        off = pl.start if cap["start"] else pl.end
        k = next(i for i in range(3) if abs(pl.d[i]) > 0.5)
        level = pl.sketch.world((0.0, 0.0), tuple(off * v for v in pl.d))[k]
        curves = [c for c in pl.sketch.curves if c.id in set(cap["strings"]) and not c.construction]
        points = [pl.sketch.world(p, tuple(off * v for v in pl.d)) for c in curves for p in c.samples(3)]
        solid = solid or self.solid()
        import cadquery as cq

        found, most = [], []
        for face in solid.Faces():
            if face.geomType() != "PLANE":
                continue
            n = face.normalAt()
            if abs(abs((n.x, n.y, n.z)[k]) - 1) > 1e-9:
                continue
            if abs((face.Center().x, face.Center().y, face.Center().z)[k] - level) > 1e-6:
                continue
            on = sum(face.distance(cq.Vertex.makeVertex(*p)) < 1e-4 for p in points)
            if on == len(points):
                found.append(face)
            most.append((on, face))
        if not found and most:
            # a later fillet or chamfer took the cap's edges back: the face that keeps most of its curves' points,
            # when one face keeps more than half of them and the others keep fewer
            most.sort(key=lambda x: -x[0])
            if 2 * most[0][0] > len(points) and (len(most) == 1 or most[1][0] < most[0][0]):
                found = [most[0][1]]
        if len(found) != 1:
            raise Stop("the face it extrudes cannot be found on the part as translated" if not found else
                       "the face it extrudes cannot be told from another on the part as translated")
        return found[0], k, level

    def _end_face_on(self, text: str, solid) -> tuple:
        """The flat face a face query names: an extrude's cap, or the end of a loft lying in one of its profiles'
        sketches (the query names that sketch's region)."""
        try:
            return self._cap_face_on(text, solid)
        except Stop as why:
            ends = [fid for fid in self.loft_caps if fid in decoded(text)]
            if len(ends) != 1:
                raise why from None
        k, level, sk, reg = self.loft_caps[ends[0]]
        import cadquery as cq

        pts = [sk.world(p) for c in ([reg.outer] if isinstance(reg.outer, Curve) else []) for p in c.samples(5)]
        found = []
        for face in solid.Faces():
            if face.geomType() != "PLANE":
                continue
            n = face.normalAt()
            c = face.Center()
            if abs(abs((n.x, n.y, n.z)[k]) - 1) > 1e-9 or abs((c.x, c.y, c.z)[k] - level) > 1e-6:
                continue
            if all(face.distance(cq.Vertex.makeVertex(*p)) < 1e-4 for p in pts):
                found.append(face)
        if len(found) != 1:
            raise Stop("the loft's end face it names cannot be found on the part as translated")
        return found[0], k, level

    def _face_profile(self, f: dict, text: str) -> tuple:
        """A flat face of the part so far, as a sketch on its plane: the face an extrude's cap made."""
        face, k, level = self._cap_face_on(text)
        n = face.normalAt()
        sign = 1.0 if (n.x, n.y, n.z)[k] > 0 else -1.0
        plane, (iu, iv), _ = _PLANES[k]
        proj = lambda q: ((q.X(), q.Y(), q.Z())[iu], (q.X(), q.Y(), q.Z())[iv])  # noqa: E731
        from .cad_import import _loop as wire_loop

        try:
            outer = wire_loop(face.outerWire(), proj)
            holes = [wire_loop(w, proj) for w in face.innerWires()]
        except NotConverted as why:
            raise Stop(str(why)) from None
        as_curve = lambda lp: Curve("circle", "", lp.circle[:2], r=lp.circle[2]) if lp.circle else lp  # noqa: E731
        m = [0.0] * 16
        m[15] = 1.0
        for r, (i_, val) in enumerate(((iu, 1.0), (iv, 1.0))):
            m[i_ * 4 + r] = val
        m[k * 4 + 2] = sign
        m[k * 4 + 3] = level / 1000.0
        sk = Sketch("face:" + f.get("featureId", ""), f"{f.get('name')} face", m, [])
        self.sketch_names[sk.fid] = {}
        return sk, [Region(as_curve(outer), [as_curve(h) for h in holes])], ("face",)

    def _loop_text(self, sk: Sketch, loop, coords) -> str:
        """The Da Ponte sketch for a loop, in the plane coordinates `coords` maps the sketch's into."""
        if isinstance(loop, Curve):
            x, y = coords(loop.a)
            r = self._dimension(sk, loop.id, loop.r)
            at = (f", x: {_mm(x)}" if abs(x) > TOL else "") + (f", y: {_mm(y)}" if abs(y) > TOL else "")
            return f"cad.circle(radius: {r}{at})"
        o0 = coords((0.0, 0.0))
        way = lambda d: (lambda q: (q[0] - o0[0], q[1] - o0[1]))(coords(d))  # noqa: E731  a direction, mapped
        mapped = Loop(start=coords(loop.start),
                      segments=[("spline", coords(s[1]), tuple(coords(p) for p in s[2]), tuple(way(d) for d in s[3]),
                                 s[4] if len(s) > 4 else ())
                                if s[0] == "spline" else (s[0],) + tuple(coords(p) for p in s[1:])
                                for s in loop.segments])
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

    def _sketch_consts(self, sk: Sketch, regs: list, which: tuple, coords, tag: str = "", user: str = "") -> list:
        """The sketch's regions as named Da Ponte sketches, written once before the first feature that uses
        them: [(outline name, [hole names])]."""
        done = self.sketch_names.setdefault(sk.fid, {})
        key = ("regions", which, tag)
        if key in done:
            return done[key]
        self.pending = []
        again = len([k for k in done if k[0] == "regions"]) > 0
        picked = which[0] == "picked" and again
        base = ident(sk.name + (f" {tag}" if tag else "") + (" region" if picked else ""), self.taken)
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
        if which[0] == "face":
            self.lines.append(f"// {sk.name}: {sk.name[:-5]} extrudes a face of the part, on {_plane_name(sk)}")
        elif again:
            self.lines.append(f"// {sk.name} again: the regions {user} picks" if user and picked else
                              f"// {sk.name} again")
        else:
            self.lines.append(f"// {sk.name} (an Onshape sketch{where})")
        self.lines += self.pending + body
        self.pending = []
        done[key] = out
        return out

    def _cap_level(self, f: dict, pid: str, k: int) -> float:
        """Where along axis k lies the flat face a face query of the feature names: the start or end cap of an
        extrude translated before it, square to that axis."""
        qs = _params(f).get(pid, {}).get("queries", [])
        if len(qs) != 1:
            raise Stop("it goes up to more or less than one face")
        try:
            cap = cap_face(qs[0].get("queryString", ""))
        except Stop:
            try:  # an extrude's cap that a boolean has changed since: still on the cap's plane
                cap = derived_cap(qs[0].get("queryString", ""))
            except Stop:
                return self._side_level(qs[0].get("queryString", ""), k)
        pl = self.placed.get(cap["extrude"])
        if pl is None:
            raise Stop("it goes up to a face of a feature that was not translated as an extrude")
        if abs(abs(pl.d[k]) - 1) > 1e-9:
            raise Stop("it goes up to a face that is not square to its direction")
        off = pl.start if cap["start"] else pl.end
        return pl.sketch.world((0.0, 0.0), tuple(off * v for v in pl.d))[k]

    def _side_level(self, text: str, k: int) -> float:
        """Where along axis k lies a flat side face: the face an extrude translated before swept from a straight
        sketch line, when that face is square to the axis."""
        ss = query_strings(text)
        if "SWEPT_FACE" not in ss or "sketchEntityId" not in ss:
            raise Stop("it goes up to a face that is not an extrude's cap or side, which isn't translated yet")
        exts = [s[:-len(".opExtrude")] for s in ss if s.endswith(".opExtrude")]
        if len(exts) != 1 or ss.count("sketchEntityId") != 1 or any(s.endswith(".opBoolean") for s in ss):
            raise Stop("it goes up to a face that is not an extrude's cap or plain side, which isn't translated yet")
        cid, ext = ss[ss.index("sketchEntityId") + 1], exts[0]
        pl = self.placed.get(ext)
        if pl is None:
            raise Stop("it goes up to a face of a feature that was not translated as an extrude")
        cv = next((c for c in pl.sketch.curves if c.id == cid), None)
        if cv is None or cv.kind != "line" or pl.drafted:
            raise Stop("it goes up to a side face that is not flat, which isn't translated yet")
        a, b = (pl.sketch.world(cv.a, (0.0, 0.0, 0.0)), pl.sketch.world(cv.b, (0.0, 0.0, 0.0)))
        u = tuple(b[i] - a[i] for i in range(3))
        d = pl.d
        n = (u[1] * d[2] - u[2] * d[1], u[2] * d[0] - u[0] * d[2], u[0] * d[1] - u[1] * d[0])
        size = math.sqrt(sum(v * v for v in n))
        if size == 0 or abs(abs(n[k]) / size - 1) > 1e-9:
            raise Stop("it goes up to a face that is not square to its direction")
        return a[k]

    def _vertex(self, f: dict, pid: str) -> tuple:
        """The point (mm, in the Part Studio) a vertex query of the feature names: a point of a sketch, in this
        studio or in a studio of sketches a derived feature takes."""
        qs = _params(f).get(pid, {}).get("queries", [])
        if len(qs) != 1:
            raise Stop("it is bounded by more or less than one point")
        ss = query_strings(qs[0].get("queryString", ""))
        if "VERTEX" not in ss or "sketchEntityId" not in ss:
            raise Stop("it is bounded by a point that is not a sketch point, which isn't translated yet")
        point = ss[ss.index("sketchEntityId") + 1]
        ops = [s for s in ss if s.endswith(".wireOp") or s.endswith(".pointOp")]
        if not ops:
            raise Stop("it is bounded by a point whose sketch is not named")
        m = re.fullmatch(r"(\w+)\.derived\.\*\.merge\.(\w+)\.(?:wireOp|pointOp)", ops[0])
        if m:
            got = self.studio.derived_sketches.get(m.group(1))
            if got is None:
                raise Stop("it is bounded by a point of a derived studio's sketch that was not read")
            where = sketch_points(got).get(m.group(2), {})
        else:
            fid = ops[0].rsplit(".", 1)[0]
            sk = self._known_sketch(fid)
            where = {k: sk.world(v) for k, v in sk.points.items()}
        if point not in where:
            raise Stop("it is bounded by a point its sketch does not have")
        return where[point]

    def extrude(self, f: dict):
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        flag = lambda k: bool(ps.get(k, {}).get("value", False))  # noqa: E731
        if enum("bodyType", "SOLID") == "SURFACE":
            return self.surface_extrude(f)
        if enum("bodyType", "SOLID") != "SOLID":
            raise Stop(f"a {enum('bodyType').lower()} extrude isn't translated yet")
        for k, what in (("hasExtrudeDirection", "a direction of its own"),):
            if flag(k):
                raise Stop(f"an extrude with {what} isn't translated yet")
        op = enum("operationType", "NEW")
        if op not in ("NEW", "ADD", "REMOVE", "INTERSECT"):
            raise Stop(f"an extrude that does {op} isn't translated yet")
        if op in ("REMOVE", "INTERSECT") and not self.bodies:
            raise Stop("it cuts a part that does not exist yet")
        sk, regs, which = self._profile(f)
        o, x, y, nrm = sk.frame()
        ax = _axis(nrm)
        if ax is None or _axis(x) is None or _axis(y) is None:
            return self._extrude_tilted(f, op, sk, regs, which)
        k, sn = ax
        plane, (iu, iv), sp = _PLANES[k]
        sd = -sn if flag("oppositeDirection") else sn  # the extrude's direction along axis k
        bound = enum("endBound", "BLIND")
        sym = flag("symmetric") or bound == "SYMMETRIC"
        c = o[k]
        coords = lambda p: (lambda w: (w[iu], w[iv]))(sk.world(p))  # noqa: E731
        named = self._sketch_consts(sk, regs, which, coords, user=f.get("name", ""))
        shift, moved = [], 0.0  # a start offset: the whole extrude moved along its direction from the sketch plane
        if flag("startOffset"):
            sb = enum("startOffsetBound", "BLIND")
            if sb == "BLIND":
                off = self.value(f, "startOffsetDistance", "length", f"{f.get('name')} start offset",
                                 f"how far from its sketch {f.get('name')} starts")
                sgn = -1.0 if flag("startOffsetOppositeDirection") else 1.0
                shift, moved = [(sd * sgn, off.text)], sgn * off.v
            elif sb == "ENTITY" and _params(f).get("startOffsetEntity", {}).get("queries"):
                q = self._vertex(f, "startOffsetEntity")
                moved = (q[k] - c) * sd
                name = ident(f"{f.get('name')} start offset", self.taken)
                self.lines.append(f"const {name} = {_mm(abs(moved))};  // {f.get('name')} starts at a sketch point "
                                  f"in Onshape: this is how far that is from its sketch")
                shift = [(sd * (1.0 if moved >= 0 else -1.0), name)]
            else:
                raise Stop("an extrude that starts at a face or plane isn't translated yet")
        if bound in ("UP_TO_VERTEX", "UP_TO_FACE", "UP_TO_SURFACE") and not sym and not flag("hasSecondDirection"):
            if bound == "UP_TO_VERTEX":
                at_k = self._vertex(f, "endBoundEntityVertex")[k]
            else:
                at_k = self._cap_level(f, "endBoundEntityFace", k)
            depth_mm = (at_k - c) * sd - moved
            if flag("hasOffset"):  # stopped short of the face or point (or carried past it)
                off = self.value(f, "offsetDistance", "length", f"{f.get('name')} end offset",
                                 f"how far from the bound {f.get('name')} stops")
                past = flag("offsetOppositeDirection") != ("end_offset" in self.flips)
                self.flippable.add("end_offset")
                depth_mm += off.v if past else -off.v
            if depth_mm <= 0:
                raise Stop("the point it goes up to is behind its start")
            name = ident(f"{f.get('name')} depth", self.taken)
            what = "a sketch point" if bound == "UP_TO_VERTEX" else "a face"
            self.lines.append(f"const {name} = {_mm(depth_mm)};  // {f.get('name')} goes up to {what} in "
                              f"Onshape: this is how far that is")
            depth = Value(depth_mm, "length", name, True)
        elif flag("hasOffset"):
            raise Stop("an extrude with an end offset that is not up to a face or point isn't translated yet")
        elif bound in ("UP_TO_NEXT", "THROUGH_ALL") and not sym and not flag("hasSecondDirection"):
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
        lo += moved
        draft = None
        if flag("hasDraft") or flag("hasSecondDirectionDraft"):
            if sym or flag("hasSecondDirection") or flag("hasSecondDirectionDraft"):
                raise Stop("a drafted extrude in two directions isn't translated yet")
            if any(h for _, h in named):
                raise Stop("a drafted extrude of an outline with holes isn't translated yet")
            ang = self.value(f, "draftAngle", "angle", f"{f.get('name')} draft", f"the draft of {f.get('name')}")
            # Onshape's pull direction says which way the sides lean; cad.extrude's draft narrows the outline for
            # a positive angle. Which of Onshape's two settings narrows is the convention tried both ways.
            narrows = flag("draftPullDirection") != ("draft" in self.flips)
            self.flippable.add("draft")
            draft = ang.text if narrows else f"-{ang.text}" if ang.plain or re.fullmatch(r"\w+", ang.text) else \
                f"-({ang.text})"
        if draft is not None:
            exprs = []
            for outer, _ in named:
                if sd == sp:  # along the plane's normal: the sketch where it is
                    at = _lin(c, shift)
                    exprs.append(self._extruded(outer, plane, at, height, False, draft))
                else:  # against it: extruded from the mirror image of the plane and mirrored back
                    at = _lin(-c, [(-s, n) for s, n in shift])
                    exprs.append(f"cad.mirror({self._extruded(outer, plane, at, height, False, draft, True)}, "
                                 f"plane: \"{plane}\", keep: false)")
            self._join(f, op, exprs, "")
            dvec = tuple(sd if i == k else 0.0 for i in range(3))
            self.placed[f.get("featureId")] = Placed(sk, dvec, lo, lo + total, draft is not None)
            return
        # the Da Ponte plane extrudes along its own normal (sign sp) from `at`
        if sym:
            at = _lin(c, shift)
        elif sd == sp:
            at = _lin(c, [(-sd, t) for t in terms[1:]] + shift)
        else:
            at = _lin(c, [(sd, terms[0])] + shift)
        exprs = []
        for outer, holes in named:
            e = self._extruded(outer, plane, at, height, sym)
            for h in holes:
                e = f"cad.cut({e}, {self._extruded(h, plane, at, height, sym)})"
            exprs.append(e)
        self._join(f, op, exprs, "")
        start, end = (moved - total / 2, moved + total / 2) if sym else (lo, lo + total)
        dvec = tuple(sd if i == k else 0.0 for i in range(3))
        self.placed[f.get("featureId")] = Placed(sk, dvec, start, end)

    def surface_extrude(self, f: dict):
        """A surface extruded from sketch curves, a blind distance: kept as the path those curves make, for the
        thicken that makes a solid of it (cad.extrude of the path with left: and right:, a wall)."""
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        flag = lambda k: bool(ps.get(k, {}).get("value", False))  # noqa: E731
        if enum("endBound", "BLIND") != "BLIND" or any(flag(k) for k in (
                "symmetric", "hasSecondDirection", "hasDraft", "startOffset", "hasOffset", "hasExtrudeDirection")):
            raise Stop("a surface extrude other than a blind one from sketch curves isn't translated yet")
        texts = [q.get("queryString", "") for q in ps.get("surfaceEntities", {}).get("queries", [])]
        if not texts or any("SKETCH_ENTITY" not in query_strings(t) or "FACE" in query_strings(t) for t in texts):
            raise Stop("a surface extrude of anything but sketch curves isn't translated yet")
        fids = {x.split(".wireOp")[0] for t in texts for x in query_strings(t) if x.endswith(".wireOp")}
        if len(fids) != 1:
            raise Stop("its curves come from more than one sketch, which isn't translated yet")
        sk = self._known_sketch(fids.pop())
        ax = _axis(sk.frame()[3])
        depth = self.value(f, "depth", "length", f"{f.get('name')} depth", f"the depth of {f.get('name')}")
        if depth.v <= 0:
            raise Stop("its depth is not positive")
        if ax is None:
            if flag("oppositeDirection"):
                raise Stop("a surface extruded the other way from a tilted sketch isn't translated yet")
            shift = []
        else:
            k, sn = ax
            sd = -sn if flag("oppositeDirection") else sn
            shift = [] if sd == _PLANES[k][2] else [(sd, depth.text)]
        path, _start, _first = self._path(f, texts, shift)
        self.surfaces[f.get("featureId", "")] = (path, depth.text, len(texts))
        self.lines.append(f"// {f.get('name')}: a surface, made a solid by the thicken that takes it")

    def thicken(self, f: dict):
        """A thicken of a surface extruded from sketch curves: a wall along the curves' path (cad.extrude of the
        path with left: and right:), joined to the part, cut from it or intersected with it."""
        ps = _params(f)
        flag = lambda k: bool(ps.get(k, {}).get("value", False))  # noqa: E731
        qs = [q.get("queryString", "") for q in ps.get("entities", {}).get("queries", [])]
        if not qs:
            raise Stop("it takes nothing to thicken")
        made = set()
        for t in qs:
            ss = query_strings(t)
            exts = [x[:-len(".opExtrude")] for x in ss if x.endswith(".opExtrude")]
            if len(exts) != 1 or exts[0] not in self.surfaces or not ({"SWEPT_BODY", "SWEPT_FACE"} & set(ss)) \
                    or any(x.endswith(".opBoolean") for x in ss):
                raise Stop("a thicken of anything but a surface extruded from sketch curves isn't translated yet")
            if "SWEPT_BODY" not in ss and self.surfaces[exts[0]][2] != 1:
                raise Stop("a thicken of some faces of a surface isn't translated yet")
            made.add(exts[0])
        if len(made) != 1:
            raise Stop("a thicken of more than one surface isn't translated yet")
        if flag("midplane"):
            raise Stop("a thicken about its surface's middle isn't translated yet")
        op = ps.get("operationType", {}).get("value", "NEW")
        if op not in ("NEW", "ADD", "REMOVE", "INTERSECT"):
            raise Stop(f"a thicken that does {op} isn't translated yet")
        if op in ("REMOVE", "INTERSECT") and not self.bodies:
            raise Stop("it cuts a part that does not exist yet")
        name = f.get("name", "Thicken")
        one = self.value(f, "thickness1", "length", f"{name} thickness", f"the thickness of {name}")
        two = evaluate(ps.get("thickness2", {}).get("expression", "0 mm"), self.vars, "length")
        if two.v > 0:
            two = self.value(f, "thickness2", "length", f"{name} other side", f"how far {name} reaches the other way")
        # Onshape thickens along the surface's normal (the other way when its flip is set); which side of the path
        # that is, is the convention the check against Onshape's STEP tries both ways
        flip = flag("oppositeDirection") != ("thicken" in self.flips)
        self.flippable.add("thicken")
        left, right = (two, one) if flip else (one, two)
        sides = ", ".join(f"{k}: {v.text}" for k, v in (("left", left), ("right", right)) if v.v > 0)
        path, height, _n = self.surfaces[made.pop()]
        self.walls = True
        self._join(f, op, [f"cad.extrude({path}, height: {height}, {sides})"], "")

    def _join(self, f: dict, op: str, exprs: list, how: str):
        """The feature's solid joined to the part, cut from it or intersected with it, named after the feature. A
        new body is a part of its own; added, it joins every part it meets (a part of its own when it meets none);
        a cut or an intersection changes the parts it reaches."""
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
        fid = f.get("featureId", "")
        scope = self._scope(f, op)
        reached = self._reached(whole, scope, op) if op != "NEW" else []
        if op == "NEW" or (op == "ADD" and not reached):
            what = "a new part" if self.bodies else "a new body"
            if op == "ADD":
                what += " (there is nothing yet to add it to)" if not self.bodies else " (it meets no part)"
            self.lines.append(f"const {name} = {whole};  // {f.get('name')}: {what}{how}")
            self.bodies.append(Body(name, {fid}))
            self.tools[fid] = (name, op)
            return
        if op in ("REMOVE", "INTERSECT") and not reached:
            raise Stop("it cuts nothing" if op == "REMOVE" else "it meets no part to intersect with")
        what = {"ADD": "added to the part", "REMOVE": "cut from the part",
                "INTERSECT": "intersected with the part"}[op]
        if len(self.bodies) > 1:
            what = what.replace("the part", "the parts it meets" if op == "ADD" else "the parts it reaches")
        tool = ident(f"{f.get('name')} {'cut' if op == 'REMOVE' else 'body'}", self.taken)
        self.lines.append(f"const {tool} = {whole};  // {f.get('name')}: {what}{how}")
        self.tools[fid] = (tool, op)
        self._apply(name, op, tool, reached, fid)

    def _apply(self, name: str, op: str, tool: str, reached: list, fid: str):
        """`tool` added to, cut from or intersected with the parts reached: one const for each part changed, the
        first named `name`."""
        fn = {"NEW": "union", "ADD": "union", "REMOVE": "cut", "INTERSECT": "intersect"}[op]
        if op in ("NEW", "ADD"):
            first = reached[0]
            whole = first.name
            for b in reached[1:]:
                whole = f"cad.union({whole}, {b.name})"
                self.bodies.remove(b)
                first.made_by |= b.made_by
            self.lines.append(f"const {name} = cad.{fn}({whole}, {tool});")
            first.name = name
            first.made_by.add(fid)
            return
        for j, b in enumerate(reached):
            nm = name if j == 0 else ident(f"{name} {j + 1}", self.taken)
            self.lines.append(f"const {nm} = cad.{fn}({b.name}, {tool});")
            b.last_cut = (nm, b.name, tool) if op == "REMOVE" else ()
            b.name = nm
            b.made_by.add(fid)

    def _scope(self, f: dict, op: str) -> list:
        """The parts a feature's boolean may change: every part, or those its merge scope names."""
        ps = _params(f)
        if ps.get("defaultScope", {}).get("value", True) or op == "NEW":
            return list(self.bodies)
        qs = ps.get("booleanScope", {}).get("queries", [])
        found = []
        try:
            for q in qs:
                b = self._body_of(q.get("queryString", ""))
                if b not in found:
                    found.append(b)
        except Stop:
            if len(self.bodies) == 1:  # the scope names a body not translated (a derived part): the one there is
                return list(self.bodies)
            raise Stop("its merge scope names parts this version cannot find") from None
        return found

    def _body_of(self, text: str) -> Body:
        """The part a body query names: the part a feature made (or that a feature joined)."""
        strings = query_strings(text)
        words = {x for x in strings if re.fullmatch(r"[A-Z][A-Z_]+", x)}
        ops = [x.rsplit(".", 1)[0] for x in strings if re.search(r"\.op[A-Z]\w*$", x)]
        if "BODY" not in words or len(set(ops)) != 1 or any("." in o for o in ops):
            raise Stop("a part query of a form not translated yet")
        hits = [b for b in self.bodies if ops[0] in b.made_by]
        if len(hits) != 1:
            raise Stop("a part it names is not a part as translated")
        return hits[0]

    def _reached(self, tool: str, scope: list, op: str) -> list:
        """The parts of `scope` the tool meets (touching counts), found by building them; every part of the scope
        when nothing is built here."""
        if self._build is None or not scope or (op == "REMOVE" and len(scope) == 1):
            return list(scope)
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape

        t = self.solid(tool)
        out = []
        for b in scope:
            d = BRepExtrema_DistShapeShape(t.wrapped, self.solid(b.name).wrapped)
            if d.IsDone() and d.Value() <= 1e-6:
                out.append(b)
        return out

    def _extrude_tilted(self, f: dict, op: str, sk: Sketch, regs: list, which: tuple):
        """An extrude of a sketch on a plane square to no axis: the sketch placed with cad.on(origin:, x:, normal:)
        at the start of the extrude, its own coordinates kept, extruded along the plane's normal (or the other
        way, from a start moved back by the depth). Blind or symmetric, one or two directions, a blind start
        offset."""
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        flag = lambda k: bool(ps.get(k, {}).get("value", False))  # noqa: E731
        o, x, y, nrm = sk.frame()
        bound = enum("endBound", "BLIND")
        sym = flag("symmetric") or bound == "SYMMETRIC"
        if bound not in ("BLIND", "SYMMETRIC"):
            raise Stop(f"an extrude {bound.lower().replace('_', ' ')} from a tilted plane isn't translated yet")
        if flag("hasDraft") or flag("hasSecondDirectionDraft"):
            raise Stop("a drafted extrude from a tilted plane isn't translated yet")
        named = self._sketch_consts(sk, regs, which, lambda p: p, user=f.get("name", ""))
        depth = self.value(f, "depth", "length", f"{f.get('name')} depth", f"the depth of {f.get('name')}")
        if depth.v <= 0:
            raise Stop("its depth is not positive")
        sd = -1.0 if flag("oppositeDirection") else 1.0
        terms, total, lo = [depth.text], depth.v, 0.0
        if flag("hasSecondDirection") and not sym:
            if enum("secondDirectionBound", "BLIND") != "BLIND" or not flag("secondDirectionOppositeDirection"):
                raise Stop("an extrude whose second direction is not blind and opposite isn't translated yet")
            d2 = self.value(f, "secondDirectionDepth", "length", f"{f.get('name')} second depth",
                            f"the second depth of {f.get('name')}")
            terms.append(d2.text)
            total += d2.v
            lo = -d2.v
        moved = 0.0
        if flag("startOffset"):
            if enum("startOffsetBound", "BLIND") != "BLIND":
                raise Stop("an extrude from a tilted plane that starts at a face or point isn't translated yet")
            off = self.value(f, "startOffsetDistance", "length", f"{f.get('name')} start offset",
                             f"how far from its sketch {f.get('name')} starts")
            moved = -off.v if flag("startOffsetOppositeDirection") else off.v
        lo += moved
        # where the solid starts, along the plane's normal (the extrude runs the other way when sd < 0)
        start = moved * sd if sym else lo if sd > 0 else -(lo + total)
        origin = tuple(o[i] + start * nrm[i] for i in range(3))
        frame = (f"origin: [{', '.join(_mm(v) for v in origin)}], x: [{', '.join(_num(v) for v in x)}], "
                 f"normal: [{', '.join(_num(v) for v in nrm)}]")
        height = " + ".join(terms)
        exprs = []
        for outer, holes in named:
            e = f"cad.extrude(cad.on({outer}, {frame}), height: {height}" + (", symmetric: true" if sym else "") + ")"
            for h in holes:
                e = (f"cad.cut({e}, cad.extrude(cad.on({h}, {frame}), height: {height}"
                     + (", symmetric: true" if sym else "") + "))")
            exprs.append(e)
        self._join(f, op, exprs, f" (on {sk.name}, a tilted plane)")
        s0, s1 = (moved - total / 2, moved + total / 2) if sym else (lo, lo + total)
        self.placed[f.get("featureId")] = Placed(sk, tuple(sd * v for v in nrm), s0, s1)

    @staticmethod
    def _extruded(shape: str, plane: str, at: str, height: str, sym: bool, draft: str | None = None,
                  placed: bool = False) -> str:
        if plane != "xy" or at not in ("0 mm", "") or placed:
            shape = f"cad.on({shape}, plane: \"{plane}\"" + (f", at: {at}" if at not in ("0 mm", "") else "") + ")"
        return (f"cad.extrude({shape}, height: {height}" + (", symmetric: true" if sym else "")
                + (f", draft: {draft}, closes: true" if draft else "") + ")")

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
        if rtype not in ("FULL", "ONE_DIRECTION", "SYMMETRIC", "TWO_DIRECTIONS"):
            raise Stop(f"a revolve of the kind {rtype.lower()} isn't translated yet")
        op = enum("operationType", "NEW")
        if op not in ("NEW", "ADD", "REMOVE", "INTERSECT"):
            raise Stop(f"a revolve that does {op} isn't translated yet")
        if op in ("REMOVE", "INTERSECT") and not self.bodies:
            raise Stop("it cuts a part that does not exist yet")
        sk, regs, which = self._profile(f)
        if which[0] == "face":
            raise Stop("it turns a face, which isn't translated yet")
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
        i, sg = a
        turn = {(2, 1.0): None, (2, -1.0): ("x", 180), (0, 1.0): ("y", 90), (0, -1.0): ("y", -90),
                (1, 1.0): ("x", -90), (1, -1.0): ("x", 90)}[(i, sg)]
        # a part of a turn: the angle, and where it starts round the axis (the profile's own half plane is at phi)
        how, angle, begin = ", a full turn", "", None
        if rtype != "FULL":
            th = self.value(f, "angle", "angle", f"{f.get('name')} angle", f"the angle of {f.get('name')}")
            back = None
            if rtype == "TWO_DIRECTIONS":
                back = self.value(f, "angleBack", "angle", f"{f.get('name')} angle back",
                                  f"the second angle of {f.get('name')}")
            total = th.v + (back.v if back else 0.0)
            if not 0 < total <= 2 * math.pi + 1e-9:
                raise Stop("its angle is not between 0 and a full turn")
            w_s = (-uy * side, ux * side)
            w = tuple(w_s[0] * x[k] + w_s[1] * y[k] for k in range(3))
            rx = _turned((1.0, 0.0, 0.0), turn)
            u = axis_w
            cr = (rx[1] * w[2] - rx[2] * w[1], rx[2] * w[0] - rx[0] * w[2], rx[0] * w[1] - rx[1] * w[0])
            phi = math.degrees(math.atan2(sum(cr[k] * u[k] for k in range(3)), sum(rx[k] * w[k] for k in range(3))))
            forward = bool(ps.get("oppositeDirection", {}).get("value")) == ("revolve" in self.flips)
            self.flippable.add("revolve")
            if rtype == "SYMMETRIC":
                begin = _angle_text(phi, [(-0.5, th.text)])
                angle = th.text
                how = ", turned both ways about its sketch"
            elif rtype == "ONE_DIRECTION":
                begin = _angle_text(phi, [] if forward else [(-1, th.text)])
                angle = th.text
                how = ", part of a turn"
            else:
                begin = _angle_text(phi, [(-1, back.text)] if forward else [(-1, th.text)])
                angle = f"{th.text} + {back.text}"
                how = ", part of a turn each way"
        named = self._sketch_consts(sk, regs, which, rh, "profile")
        exprs = []
        arg = f", angle: {angle}" if angle else ""
        for outer, holes in named:
            e = f"cad.revolve({outer}{arg})"
            for h in holes:
                e = f"cad.cut({e}, cad.revolve({h}{arg}))"
            if begin not in (None, "0 deg"):
                e = f"cad.rotate({e}, axis: \"z\", angle: {begin})"
            exprs.append(e)
        # each made about Z, then turned onto the axis and moved to the axis line's start
        start = sk.world(line.a)
        placed = []
        for e in exprs:
            if turn:
                e = f"cad.rotate({e}, axis: \"{turn[0]}\", angle: {turn[1]} deg)"
            if any(abs(v) > TOL for v in start):
                e = f"cad.translate({e}, x: {_mm(start[0])}, y: {_mm(start[1])}, z: {_mm(start[2])})"
            placed.append(e)
        self._join(f, op, placed, how)

    # ----- patterns and mirrors
    def _plane_of(self, text: str) -> tuple:
        """(axis index, where along it) of a plane a query names: Onshape's Top, Front or Right plane, or a flat face
        an extrude's cap made."""
        strings = query_strings(text)
        std = [x[:-len(".planeOp")] for x in strings if x.endswith(".planeOp")]
        if std:
            k = {"Top": 2, "Front": 1, "Right": 0}.get(std[0])
            if k is None or len(std) != 1:
                raise Stop("its plane is not one this version knows")
            return k, 0.0
        face, k, level = self._cap_face_on(text)
        return k, level

    def _line_of(self, text: str) -> tuple:
        """(a point, a unit direction) of the line a direction or axis query names: a line of a sketch, an edge an
        extrude's cap made from a sketch line or circle (a circle gives its axis), or the normal of Onshape's Top,
        Front or Right plane through the origin."""
        strings = query_strings(text)
        std = [x[:-len(".planeOp")] for x in strings if x.endswith(".planeOp")]
        if std:
            d = {"Top": (0.0, 0.0, 1.0), "Front": (0.0, -1.0, 0.0), "Right": (1.0, 0.0, 0.0)}.get(std[0])
            if d is None:
                raise Stop("its direction is not one this version knows")
            return (0.0, 0.0, 0.0), d
        try:
            sfid, eid = sketch_entity(decoded(text))
            sk = self._known_sketch(sfid)
            cv = next((c for c in sk.curves if c.id == eid), None)
            off = (0.0, 0.0, 0.0)
        except Stop:
            e = cap_edge(decoded(text))
            pl = self.placed.get(e["extrude"])
            if pl is None or pl.sketch.fid != e["sketch"]:
                raise Stop("its direction comes from a feature that was not translated as an extrude") from None
            sk = pl.sketch
            cv = next((c for c in sk.curves if c.id == e["entity"]), None)
            off = tuple((pl.start if e["start"] else pl.end) * v for v in pl.d)
        if cv is None or cv.kind not in ("line", "circle", "arc"):
            raise Stop("its direction or axis is not a line or a circle this version can find")
        if cv.kind == "line":
            a, b = sk.world(cv.a, off), sk.world(cv.b, off)
            n = math.dist(a, b)
            return a, tuple((b[i] - a[i]) / n for i in range(3))
        return sk.world(cv.centre if cv.kind == "arc" else cv.a, off), sk.frame()[3]

    def pattern(self, f: dict, kind: str):
        """A linear or circular pattern, or a mirror, of features (the solids they added or cut, copied and joined
        or cut the same way) or of parts."""
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        what = {"linearPattern": "linear pattern", "circularPattern": "circular pattern", "mirror": "mirror"}[kind]
        ptype = enum("patternType", "PART")
        if ptype not in ("PART", "FEATURE"):
            raise Stop(f"a {what} of faces isn't translated yet")
        if not self.bodies:
            raise Stop("there is no part yet")
        self._whole = None  # set by _moves: the pattern as one std.cad call (every instance, the original too)
        moves = self._moves(f, kind, ps)  # each copy's move: a function of the expression it moves
        name = f.get("name", what)
        if ptype == "FEATURE":
            fl = ps.get("instanceFunction", {})
            fids = fl.get("featureIds") or [x.get("featureId") for x in fl.get("features", [])]
            if not fids:
                raise Stop(f"the {what} names no features")
            for j, fid in enumerate(fids):
                if fid not in self.tools:
                    orig = next((x.get("name") for x in self.studio.features.get("features", [])
                                 if x.get("featureId") == fid), fid)
                    raise Stop(f"it repeats {orig}, which was not translated as an extrude or a revolve")
                tool, op = self.tools[fid]
                copies = [mv(tool) for mv in moves]
                whole = copies[0]
                for c in copies[1:]:
                    whole = f"cad.union({whole}, {c})"
                if self._whole:
                    whole = self._whole(tool)
                orig = next((x.get("name") for x in self.studio.features.get("features", [])
                             if x.get("featureId") == fid), fid)
                tag = name if len(fids) == 1 else f"{name} {orig}"
                sub = {"name": tag, "featureId": f.get("featureId", ""), "parameters": []}
                n = len(copies)
                self._join(sub, op, [whole], f", {n} cop{'y' if n == 1 else 'ies'} of {orig}")
            return
        op = enum("operationType", "NEW")
        if op not in ("NEW", "ADD"):
            raise Stop(f"a {what} of parts that does {op.lower()} isn't translated yet")
        qs = ps.get("entities", {}).get("queries", [])
        try:
            targets = [self._body_of(q.get("queryString", "")) for q in qs]
        except Stop:
            if len(self.bodies) != 1 or not qs:
                raise
            targets = list(self.bodies)
        for b in dict.fromkeys(targets):
            copies = [mv(b.name) for mv in moves]
            if op == "NEW":
                for j, c in enumerate(copies, 1):
                    nm = ident(f"{name} {j}", self.taken)
                    self.lines.append(f"const {nm} = {c};  // {name}: a new part, a copy of {b.name}")
                    self.bodies.append(Body(nm, {f.get("featureId", "")}))
                continue
            whole = copies[0]
            for c in copies[1:]:
                whole = f"cad.union({whole}, {c})"
            if self._whole:
                whole = self._whole(b.name)
            tool = ident(f"{name} copies", self.taken)
            self.lines.append(f"const {tool} = {whole};  // {name}: copies of the part, joined to it")
            self._apply(ident(name, self.taken), "ADD", tool, [b], f.get("featureId", ""))

    def _moves(self, f: dict, kind: str, ps: dict) -> list:
        """How each copy is placed: [a function from an expression to the same moved], the original left out."""
        name = f.get("name", kind)
        if kind == "mirror":
            q = ps.get("mirrorPlane", {}).get("queries", [])
            if len(q) != 1:
                raise Stop("its mirror plane is not one plane")
            k, c = self._plane_of(q[0].get("queryString", ""))
            plane = {2: "xy", 1: "xz", 0: "yz"}[k]
            move = f", {'xyz'[k]}: {_mm(2 * c)}" if abs(c) > TOL else ""

            def mirrored(e):
                m = f"cad.mirror({e}, plane: \"{plane}\", keep: false)"
                return f"cad.translate({m}{move})" if move else m
            return [mirrored]
        if ps.get("isCentered", {}).get("value") or ps.get("isCenteredTwo", {}).get("value"):
            raise Stop("a centred pattern isn't translated yet")
        flip = "pattern" in self.flips
        if kind == "linearPattern":
            dirs = []
            for dq, dist, count, opp, label in (("directionOne", "distance", "instanceCount", "oppositeDirection", ""),
                                                ("directionTwo", "distanceTwo", "instanceCountTwo",
                                                 "oppositeDirectionTwo", " second")):
                if label and not ps.get("hasSecondDir", {}).get("value"):
                    continue
                q = ps.get(dq, {}).get("queries", [])
                if len(q) != 1:
                    raise Stop("its direction is not one edge or plane")
                _, d = self._line_of(q[0].get("queryString", ""))
                if bool(ps.get(opp, {}).get("value")) != flip:
                    d = tuple(-v for v in d)
                self.flippable.add("pattern")
                step = self.value(f, dist, "length", f"{name}{label} distance", f"the{label} spacing of {name}")
                n = self._count(f, count, f"{name}{label} count", f"how many{label} copies {name} makes")
                dirs.append((d, step, n))
            grid = [(0, 0)]
            if len(dirs) == 2:
                grid = [(i, j) for i in range(dirs[0][2][0]) for j in range(dirs[1][2][0])]
            else:
                grid = [(i, 0) for i in range(dirs[0][2][0])]
            grid = [g for g in grid if g != (0, 0)]

            def step_text(d, stp):
                if _axis(d) is not None:
                    i, sg = _axis(d)
                    return "[" + ", ".join((stp.text if sg > 0 else f"-{stp.text}") if j == i else "0 mm"
                                           for j in range(3)) + "]"
                return "[" + ", ".join(_mm(d[j] * stp.v) for j in range(3)) + "]"

            def whole(e):
                for d, stp, (cnt, _) in dirs:
                    if cnt > 1:
                        e = f"cad.linear({e}, count: {cnt}, step: {step_text(d, stp)})"
                return e
            if any(n[0] > 1 for _, _, n in dirs):
                self._whole = whole

            def mover(g):
                def moved(e):
                    parts = []
                    for i in range(3):
                        terms = [(g[m] * dirs[m][0][i], m) for m in range(len(dirs))
                                 if abs(g[m] * dirs[m][0][i]) > 1e-12]
                        if not terms:
                            continue
                        txt = []
                        for coef, m in terms:
                            stp = dirs[m][1]
                            if abs(abs(dirs[m][0][i]) - 1) < 1e-12:
                                cnt = g[m]
                                t = stp.text if cnt == 1 else f"{cnt} * {stp.text}"
                                txt.append(("-" if coef < 0 else "+", t))
                            else:
                                txt.append(("-" if coef * stp.v < 0 else "+", _mm(abs(coef * stp.v))))
                        out = ("-" if txt[0][0] == "-" else "") + txt[0][1]
                        for sg, t in txt[1:]:
                            out += f" {sg} {t}"
                        parts.append(f"{'xyz'[i]}: {out}")
                    return f"cad.translate({e}, {', '.join(parts)})"
                return moved
            return [mover(g) for g in grid]
        # circular
        q = ps.get("axis", {}).get("queries", [])
        if len(q) != 1:
            raise Stop("its axis is not one edge")
        at, d = self._line_of(q[0].get("queryString", ""))
        ax = _axis(d)
        if ax is None:
            raise Stop("its axis is not along X, Y or Z, which isn't translated yet")
        sgn = ax[1] * (-1 if bool(ps.get("oppositeDirection", {}).get("value")) != flip else 1)
        self.flippable.add("pattern")
        n = self._count(f, "instanceCount", f"{name} count", f"how many copies {name} makes")[0]
        full = evaluate(ps.get("angle", {}).get("expression", ""), self.vars, "angle")
        whole = not about_needed(at, ax) and ps.get("equalSpace", {}).get("value", True) \
            and abs(full.v - 2 * math.pi) < 1e-9 and n > 1
        ang = full if whole else self.value(f, "angle", "angle", f"{name} angle", f"the angle of {name}")
        if ps.get("equalSpace", {}).get("value", True):
            full = abs(ang.v - 2 * math.pi) < 1e-9
            parts = n if full else n - 1
            step = ang.text if parts == 1 else f"{ang.text} / {parts}"
        else:
            step = ang.text
        about = ""
        if any(abs(at[i]) > TOL for i in range(3) if i != ax[0]):
            about = ", about: [" + ", ".join(_mm(v if i != ax[0] else 0.0) for i, v in enumerate(at)) + "]"
        axis = "xyz"[ax[0]]
        if whole:
            self._whole = lambda e: f"cad.circular({e}, count: {n}, axis: \"{axis}\")"  # noqa: E731

        def turner(k):
            def turned(e):
                a = step if k == 1 else f"{k} * ({step})" if " " in step else f"{k} * {step}"
                a = a if sgn > 0 else f"-{a}" if " " not in a else f"-({a})"
                return f"cad.rotate({e}, axis: \"{axis}\", angle: {a}{about})"
            return turned
        return [turner(k) for k in range(1, n)]

    def _count(self, f: dict, pid: str, const: str, what: str) -> tuple:
        """A pattern's count (the original included), as (count, its text)."""
        p = _params(f).get(pid)
        if p is None:
            raise Stop(f"it has no {what}")
        if "expression" in p:
            val = evaluate(p["expression"], self.vars, "number")
            n = val.v
        else:
            n = p.get("value", 0)
        if abs(n - round(n)) > 1e-9 or round(n) < 1:
            raise Stop(f"{what} is not a whole number")
        return int(round(n)), str(int(round(n)))

    def hole(self, f: dict):
        """A hole feature as cad.hole (or cad.holes, one for each point): plain, counterbored or countersunk,
        through or blind, drilled square into the part's outermost face from sketch points on that face."""
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        if len(self.bodies) != 1:
            raise Stop("a hole in a studio of several parts isn't translated yet" if self.bodies else
                       "there is no part yet")
        style = enum("style", "SIMPLE")
        end = enum("endStyle", "THROUGH")
        if style not in ("SIMPLE", "C_BORE", "C_SINK"):
            raise Stop(f"a hole of the style {style.lower()} isn't translated yet")
        if end not in ("THROUGH", "BLIND"):
            raise Stop(f"a hole that ends {end.lower().replace('_', ' ')} isn't translated yet")
        if enum("isTappedHole", False) or enum("tapped", False):
            raise Stop("a tapped hole isn't translated yet")
        name = f.get("name", "hole")
        extra = []
        dia = self.value(f, "holeDiameter", "length", f"{name} diameter", f"the diameter of {name}")
        if end == "BLIND":
            tip = evaluate(ps.get("tipAngle", {}).get("expression", "118 deg"), self.vars, "angle")
            if abs(math.degrees(tip.v) - 118) > 1e-6:
                raise Stop("a blind hole whose drill point is not 118 deg isn't translated yet")
            extra.append(f"depth: {self.value(f, 'holeDepth', 'length', f'{name} depth', f'the depth of {name}').text}")
        if style == "C_BORE":
            cb = self.value(f, "cBoreDiameter", "length", f"{name} counterbore", f"the counterbore of {name}")
            cbd = self.value(f, "cBoreDepth", "length", f"{name} counterbore depth",
                             f"the counterbore depth of {name}")
            extra += [f"counterbore: {cb.text}", f"counterbore_depth: {cbd.text}"]
        elif style == "C_SINK":
            ang = evaluate(ps.get("cSinkAngle", {}).get("expression", "90 deg"), self.vars, "angle")
            if abs(math.degrees(ang.v) - 90) > 1e-6:
                raise Stop("a countersink of other than 90 deg isn't translated yet")
            cs = self.value(f, "cSinkDiameter", "length", f"{name} countersink", f"the countersink of {name}")
            extra.append(f"countersink: {cs.text}")
        qs = ps.get("locations", {}).get("queries", [])
        if not qs:
            raise Stop("it has no points to drill at")
        pts, normal = [], None
        for q in qs:
            sfid, pid = sketch_point(q.get("queryString", ""))
            sk = self._known_sketch(sfid)
            if pid not in sk.points:
                raise Stop(f"a point it drills at is not a point of {sk.name}")
            n = sk.frame()[3]
            if normal is not None and any(abs(n[i] - normal[i]) > 1e-9 for i in range(3)):
                raise Stop("its points lie on sketches facing different ways")
            normal = n
            pts.append(sk.world(sk.points[pid]))
        ax = _axis(normal)
        if ax is None:
            self._tilted_holes(f, pts, normal, dia, extra)
            return
        k, sg = ax
        if enum("oppositeDirection", False):
            sg = -sg
        face = ("+" if sg > 0 else "-") + "xyz"[k]
        bb = self.solid().BoundingBox()
        top = (bb.xmax, bb.ymax, bb.zmax)[k] if sg > 0 else (bb.xmin, bb.ymin, bb.zmin)[k]
        if any(abs(p[k] - top) > 1e-6 for p in pts):
            raise Stop("a hole that does not start on the part's outermost face that way isn't translated yet")
        from .cad_shapes import _FACE_X

        xd = _FACE_X[face]
        nv = tuple(sg if i == k else 0.0 for i in range(3))
        yd = (nv[1] * xd[2] - nv[2] * xd[1], nv[2] * xd[0] - nv[0] * xd[2], nv[0] * xd[1] - nv[1] * xd[0])
        local = [(sum(p[i] * xd[i] for i in range(3)), sum(p[i] * yd[i] for i in range(3))) for p in pts]
        body = self.bodies[0]
        res = ident(name, self.taken)
        fname = feature_name(name)
        where = "" if face == "+z" else f', face: "{face}"'
        args = ", ".join([f"diameter: {dia.text}"] + extra)
        if len(local) == 1:
            x, y = local[0]
            self.lines.append(f"const {res} = cad.hole({body.name}, x: {_mm(x)}, y: {_mm(y)}, {args}, "
                              f"name: \"{fname}\"{where});  // Onshape: {name}")
        else:
            at = ", ".join(f"[{_mm(x)}, {_mm(y)}]" for x, y in local)
            self.lines.append(f"const {res} = cad.holes({body.name}, at: [{at}], {args}, name: \"{fname}\"{where});"
                              f"  // Onshape: {name}, one hole at each point ({fname}_1 on)")
        body.name = res
        body.made_by.add(f.get("featureId", ""))

    def _tilted_holes(self, f: dict, pts: list, normal: tuple, dia, extra: list):
        """A hole feature on a tilted sketch plane: cad.hole drilled along the plane's normal from each point, which
        std.cad checks lies on the part's outermost face that way (one call for each point, named as cad.holes
        names its holes when there are several)."""
        from .cad_import import _plain

        name = f.get("name", "hole")
        sg = -1.0 if _params(f).get("oppositeDirection", {}).get("value", False) else 1.0
        along = ", ".join(_plain(-sg * c) for c in normal)
        body = self.bodies[0]
        fname = feature_name(name)
        args = ", ".join([f"diameter: {dia.text}"] + extra)
        for i, p in enumerate(pts, 1):
            res = ident(name if i == 1 else f"{name} {i}", self.taken)
            each = fname if len(pts) == 1 else f"{fname}_{i}"
            how = "drilled square into its tilted sketch plane" if len(pts) == 1 else \
                f"drilled square into its tilted sketch plane, one hole at each point ({fname}_1 on)" if i == 1 else \
                f"its hole {i}"
            self.lines.append(f"const {res} = cad.hole({body.name}, x: {_mm(p[0])}, y: {_mm(p[1])}, z: {_mm(p[2])}, "
                              f"along: [{along}], {args}, name: \"{each}\");  // Onshape: {name}, {how}")
            body.name = res
        body.made_by.add(f.get("featureId", ""))

    def boolean(self, f: dict):
        """A boolean of whole parts: tools joined, cut from the targets, or intersected. Each query names its part
        by an edge of it, which names the feature that made the part."""
        ps = _params(f)
        op = ps.get("operationType", {}).get("value", "UNION")
        if ps.get("offset", {}).get("value"):
            raise Stop("a boolean with an offset isn't translated yet")
        keep = bool(ps.get("keepTools", {}).get("value"))

        def parts(key: str) -> list:
            out = []
            for q in ps.get(key, {}).get("queries", []):
                said = set()
                for s in query_strings(q.get("queryString", "")):
                    said |= {s, s.rsplit(".", 1)[0]}
                found = [b for b in self.bodies if b.made_by & said]
                if len(found) != 1:
                    raise Stop("a part it names cannot be told from the others" if found else
                               "a part it names was not made by a feature translated here")
                if found[0] not in out:
                    out.append(found[0])
            return out

        tools = parts("tools")
        if not tools:
            raise Stop("it names no part")
        name = ident(f.get("name", "boolean"), self.taken)
        fid = f.get("featureId", "")
        if op == "UNION" or op == "INTERSECTION":
            fn = "union" if op == "UNION" else "intersect"
            whole = tools[0].name
            for b in tools[1:]:
                whole = f"cad.{fn}({whole}, {b.name})"
            self.lines.append(f"const {name} = {whole};  // {f.get('name')}: the parts {'joined' if fn == 'union' else 'intersected'}")
            first = tools[0]
            for b in tools[1:]:
                if not keep:
                    self.bodies.remove(b)
                first.made_by |= b.made_by
            first.name = name
            first.made_by.add(fid)
            return
        if op != "SUBTRACTION":
            raise Stop(f"a boolean that does {op.lower()} isn't translated yet")
        targets = [b for b in parts("targets") if b not in tools]
        if not targets:
            raise Stop("it names no part to cut from")
        tool = tools[0].name
        for b in tools[1:]:
            tool = f"cad.union({tool}, {b.name})"
        for j, b in enumerate(targets):
            nm = name if j == 0 else ident(f"{name} {j + 1}", self.taken)
            self.lines.append(f"const {nm} = cad.cut({b.name}, {tool});  // {f.get('name')}: "
                              + ("the tools cut from it" if j == 0 else "cut from this part too"))
            b.name = nm
            b.made_by.add(fid)
        if not keep:
            for b in tools:
                self.bodies.remove(b)

    def derived(self, f: dict):
        """A derived part: every part of another Part Studio, placed at the origin. Its STEP, exported from that
        studio, is saved next to the code and read with cad.import_step."""
        ps = {p_.get("parameterId"): p_ for p_ in f.get("parameters", [])}
        if f.get("featureId") in self.studio.derived and self.studio.derived[f.get("featureId")] is None:
            self.lines.append(f"// {f.get('name')}: sketches from a Part Studio of sketches only (no solid)")
            return
        got = self.studio.derived.get(f.get("featureId"))
        if got is None:
            raise Stop("the Part Studio it derives from was not exported")
        if ps.get("placement", {}).get("value", "AT_ORIGIN") != "AT_ORIGIN":
            raise Stop("a derived part placed at a mate connector isn't translated yet")
        ref = ps.get("partStudio", {})
        if ref.get("configuration"):
            raise Stop("a derived part from a configured Part Studio isn't translated yet")
        qs = [q.get("queryString", "") for q in ref.get("partQuery", {}).get("queries", [])]
        if not qs or any("qEverything(EntityType.BODY)" not in q for q in qs):
            raise Stop("a derived part that takes only some of the other studio's parts isn't translated yet")
        path, _ = got
        name = ident(f.get("name", "derived"), self.taken)
        op = "NEW"
        what = "a new part" if self.bodies else "a new body"
        self.lines.append(f'const {name} = cad.import_step("{path}");  // {f.get("name")}: {what}, the parts of the '
                          f"Part Studio it derives from, as Onshape exported them")
        self.bodies.append(Body(name, {f.get("featureId", "")}))
        self.tools[f.get("featureId", "")] = (name, op)

    def loft(self, f: dict):
        """A loft through whole sketch outlines, each on a plane square to an axis: cad.loft of the sketches, each
        placed with cad.on, in Onshape's order."""
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        if enum("bodyType", "SOLID") != "SOLID":
            raise Stop(f"a {enum('bodyType').lower()} loft isn't translated yet")
        for k, what in (("addGuides", "guides"), ("matchConnections", "matched connections"),
                        ("makePeriodic", "a closed loop")):
            if ps.get(k, {}).get("value"):
                raise Stop(f"a loft with {what} isn't translated yet")
        if ps.get("addSections", {}).get("value") and ps.get("spine", {}).get("queries"):
            raise Stop("a loft with sections along a spine isn't translated yet")  # without a spine it adds nothing
        for k in ("startCondition", "endCondition"):
            if enum(k, "DEFAULT") != "DEFAULT":
                raise Stop(f"a loft with an end condition ({enum(k).lower().replace('_', ' ')}) isn't translated yet")
        if any(it.get("parameters") for it in ps.get("wireProfilesArray", {}).get("items", [])):
            raise Stop("a loft through points or wires isn't translated yet")
        op = enum("operationType", "NEW")
        if op not in ("NEW", "ADD", "REMOVE", "INTERSECT"):
            raise Stop(f"a loft that does {op} isn't translated yet")
        if op in ("REMOVE", "INTERSECT") and not self.bodies:
            raise Stop("it cuts a part that does not exist yet")
        items = ps.get("sheetProfilesArray", {}).get("items", [])
        if len(items) < 2:
            raise Stop("a loft needs two profiles or more")
        profiles = []
        for j, it in enumerate(items, 1):
            qs = [q for p_ in it.get("parameters", []) for q in p_.get("queries", [])]
            fake = {"name": f.get("name"), "featureId": f.get("featureId"),
                    "parameters": [{"parameterId": "entities", "queries": qs}]}
            sk, regs, which = self._profile(fake)
            if len(regs) != 1 or regs[0].holes:
                raise Stop(f"profile {j} is not one outline without holes, which a loft needs")
            o, x, y, nrm = sk.frame()
            ax = _axis(nrm)
            if ax is None or _axis(x) is None or _axis(y) is None:  # a tilted plane: the sketch's own coordinates
                ((outer, _holes),) = self._sketch_consts(sk, regs, which, lambda p: p, user=f.get("name", ""))
                profiles.append((outer, None, None, None, sk, regs[0], lambda p: p))
                continue
            k, _ = ax
            plane, (iu, iv), _ = _PLANES[k]
            coords = lambda p, sk=sk, iu=iu, iv=iv: (lambda w: (w[iu], w[iv]))(sk.world(p))  # noqa: E731
            ((outer, _holes),) = self._sketch_consts(sk, regs, which, coords, user=f.get("name", ""))
            profiles.append((outer, plane, k, o[k], sk, regs[0], coords))
            self.loft_caps[sk.fid] = (k, o[k], sk, regs[0])
        aligned = all(pl is not None for _, pl, *_ in profiles)
        if aligned and len({k for _, _, k, *_ in profiles}) != 1:
            raise Stop("its profiles are not on parallel planes, which isn't translated yet")
        corners = [self._corners(reg.outer, coords) for *_, reg, coords in profiles]
        placed = []
        for j, (outer, plane, k, level, sk, reg, coords) in enumerate(profiles):
            if plane is None:
                placed.append(f"cad.on({outer}, {_frame_of(sk)})")
                continue
            others = [c for i, c in enumerate(corners) if i != j and c] if aligned else []
            if isinstance(reg.outer, Curve) and reg.outer.kind == "circle" and others:
                # Onshape meets each corner of the other outline with the point of the circle straight out from its
                # centre towards it: the circle is written as arcs between those points, so the loft does the same
                outer = self._split_circle(outer, reg.outer, coords, others[0], f.get("name", ""))
            at = _lin(level, [])
            placed.append(f"cad.on({outer}, plane: \"{plane}\"" + (f", at: {at}" if at not in ("0 mm", "") else "")
                          + ")")
        expr = "cad.loft([" + ", ".join(placed) + "])"
        self._join(f, op, [expr], "")

    def sweep(self, f: dict):
        """A sweep of one sketch outline along a chain of curves in another sketch: cad.sweep of the profile, placed
        with cad.on, along a cad.path placed the same way. A scaled sweep is written with scale: and a thin one with
        inside: and outside:, the path then drawn from the profile's end."""
        ps = _params(f)
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        body_type = enum("bodyType", "SOLID")
        if body_type not in ("SOLID", "THIN"):
            raise Stop(f"a {body_type.lower()} sweep isn't translated yet")
        thin = body_type == "THIN"
        if enum("profileControl", "NONE") != "NONE":
            raise Stop("a sweep that keeps its profile square to a direction or face isn't translated yet")
        for k, what in (("hasTwist", "a twist"), ("pathOppositeDirection", "a reversed path")):
            if ps.get(k, {}).get("value"):
                raise Stop(f"a sweep with {what} isn't translated yet")
        op = enum("operationType", "NEW")
        if op not in ("NEW", "ADD", "REMOVE", "INTERSECT"):
            raise Stop(f"a sweep that does {op} isn't translated yet")
        if op in ("REMOVE", "INTERSECT") and not self.bodies:
            raise Stop("it cuts a part that does not exist yet")
        key = "surfaceProfiles" if thin else "profiles"
        prof_q = [q.get("queryString", "") for q in ps.get(key, {}).get("queries", [])]
        if len(prof_q) != 1:
            raise Stop("a sweep of more or less than one profile isn't translated yet")
        if _is_region(prof_q[0]):
            fake = {"name": f.get("name"), "featureId": f.get("featureId"),
                    "parameters": [{"parameterId": "entities", "queries": ps[key]["queries"]}]}
            sk, regs, which = self._profile(fake)
        else:  # a face of the profile sketch, or a thin sweep's curves, named by the sketch that made them
            fids = {s.split(".wireOp")[0] for s in query_strings(prof_q[0]) if s.endswith(".wireOp")}
            if len(fids) != 1:
                raise Stop("its profile is not a sketch region")
            sk = self._known_sketch(fids.pop())
            regs, which = regions(sk, True), ("all", True)
        if len(regs) != 1 or regs[0].holes:
            raise Stop("its profile is not one outline without holes, which a sweep needs")
        extra = []
        if ps.get("hasScale", {}).get("value"):
            p = ps.get("scaleFactor", {})
            val = evaluate(p.get("expression", ""), self.vars, "number")
            if val.v <= 0:
                raise Stop(f"its scale {p.get('expression')} is not more than 0")
            text = val.text if re.fullmatch(r"[A-Za-z_]\w*", val.text) else None
            if text is None:
                text = ident(f"{f.get('name')} scale", self.taken)
                self.lines.append(f"const {text} = {_fmt(val.v)};  // the scale of {f.get('name')} at the path's end")
            extra.append(f"scale: {text}")
            self.near = True  # Onshape's scaled sweep is an approximation of a few micrometres
        if thin:
            if enum("midplane", False):
                t = self.value(f, "thickness", "length", f"{f.get('name')} thickness", f"the wall of {f.get('name')}")
                half = ident(f"{f.get('name')} half wall", self.taken)
                self.lines.append(f"const {half} = {t.text} / 2;  // a wall on both sides of the profile")
                sides = (half, half)
            else:
                t1 = self.value(f, "thickness1", "length", f"{f.get('name')} thickness 1",
                                f"the wall of {f.get('name')} one way")
                t2 = self.value(f, "thickness2", "length", f"{f.get('name')} thickness 2",
                                f"the wall of {f.get('name')} the other way")
                # Onshape's answers do not say which way is in: found by the rebuild when the two differ
                sides = (t1.text, t2.text)
                if t1.v != t2.v:
                    self.flippable.add("thin_flipped")
                if bool(enum("flipWall", False)) != ("thin_flipped" in self.flips):
                    sides = sides[::-1]
            extra += [f"inside: {sides[0]}", f"outside: {sides[1]}"]
            self.near = True  # its faces are offsets of the swept outline
        plane, coords, at = self._axis_plane(sk)
        ((outer, _h),) = self._sketch_consts(sk, regs, which, coords, user=f.get("name", ""))
        o, _x, _y, nrm = sk.frame()
        on_plane = (o, nrm) if extra else None  # a scaled or thin sweep starts at the profile's end of the path
        path, start, first = self._path(f, [q.get("queryString", "") for q in ps.get("path", {}).get("queries", [])],
                                        from_plane=on_plane)
        prof = self._placed(sk, outer, plane, at)
        self._join(f, op, [f"cad.sweep({prof}, along: {path}" + "".join(", " + x for x in extra) + ")"], "")

    def _placed(self, sk: Sketch, text: str, plane: str | None, at: str) -> str:
        """The sketch's code put where its plane is: on a main plane with plane: and at:, else by its frame."""
        if plane is None:
            return f"cad.on({text}, {_frame_of(sk)})"
        return f"cad.on({text}, plane: \"{plane}\"" + (f", at: {at}" if at not in ("0 mm", "") else "") + ")"

    def _axis_plane(self, sk: Sketch) -> tuple:
        """The plane (\"xy\", \"xz\" or \"yz\") a sketch square to an axis lies on, the map from its coordinates to
        that plane's, and its offset along the axis as code."""
        o, x, y, nrm = sk.frame()
        ax = _axis(nrm)
        if ax is None or _axis(x) is None or _axis(y) is None:  # a tilted plane: placed by its frame
            return None, (lambda p: p), ""
        k, _ = ax
        plane, (iu, iv), _ = _PLANES[k]
        coords = lambda p, sk=sk, iu=iu, iv=iv: (lambda w: (w[iu], w[iv]))(sk.world(p))  # noqa: E731
        return plane, coords, _lin(o[k], [])

    def _path(self, f: dict, texts: list, shift: list = (), from_plane=None) -> str:
        """The sketch curves a sweep's path query names, chained end to end, as a placed cad.path (moved along its
        plane's axis by the terms `shift`)."""
        if not texts:
            raise Stop("its path is empty")
        fids, ids = set(), []
        for t in texts:
            ss = query_strings(t)
            if "SKETCH_ENTITY" not in ss:
                raise Stop("its path is not made of sketch curves, which isn't translated yet")
            fids |= {s.split(".wireOp")[0] for s in ss if s.endswith(".wireOp")}
            ids.append(ss[ss.index("sketchEntityId") + 1])
        if len(fids) != 1:
            raise Stop("its path runs through more than one sketch, which isn't translated yet")
        sk = self._known_sketch(fids.pop())
        byid = {c.id: c for c in sk.curves}
        curves = [byid.get(i) for i in ids]
        if any(c is None for c in curves):
            raise Stop("its path names a curve its sketch does not have")
        if any(c.kind == "circle" for c in curves):
            raise Stop("a sweep along a whole circle isn't translated yet")
        if any(c.kind == "moved spline" for c in curves):
            raise Stop(f"{sk.name} was solved again since its spline "
                       f"{next(c.id for c in curves if c.kind == 'moved spline')} was drawn (the feature list keeps the "
                       "old shape, and the sketch answer gives none)")
        if any(c.kind not in ("line", "arc", "spline") for c in curves):
            raise Stop(f"its path has curves of a kind not translated yet "
                       f"({', '.join(sorted({c.kind for c in curves if c.kind not in ('line', 'arc', 'spline')}))})")
        ends = lambda c: (c.a, c.pts[-1] if c.kind == "spline" else c.b)  # noqa: E731
        near = lambda p, q: math.dist(p, q) < 1e-6  # noqa: E731
        chain = [(curves[0], False)]
        left = curves[1:]
        while left:  # grow the chain from either end
            head = ends(chain[0][0])[1 if chain[0][1] else 0]
            tail = ends(chain[-1][0])[0 if chain[-1][1] else 1]
            for c in left:
                a, b = ends(c)
                if near(a, tail) or near(b, tail):
                    chain.append((c, near(b, tail)))
                elif near(b, head) or near(a, head):
                    chain.insert(0, (c, near(a, head)))
                else:
                    continue
                left.remove(c)
                break
            else:
                raise Stop("its path is not one chain of curves end to end")
        start = ends(chain[0][0])[1 if chain[0][1] else 0]
        if near(start, ends(chain[-1][0])[0 if chain[-1][1] else 1]):
            raise Stop("a sweep along a closed path isn't translated yet")
        if not (curves[0] is chain[0][0] and not chain[0][1]):
            pass  # Onshape starts the path at the end of the chain the profile sits on: found by the rebuild check
        if from_plane is not None:  # drawn from the end on the plane (origin, normal) of the profile
            o_, n_ = from_plane
            off = lambda q: abs(sum((w - c) * d for w, c, d in zip(sk.world(q), o_, n_)))  # noqa: E731
            if off(ends(chain[-1][0])[0 if chain[-1][1] else 1]) < off(start):
                chain = [(c, not r) for c, r in reversed(chain)]
                start = ends(chain[0][0])[1 if chain[0][1] else 0]
        else:
            if "path_reversed" in self.flips:
                chain = [(c, not r) for c, r in reversed(chain)]
                start = ends(chain[0][0])[1 if chain[0][1] else 0]
            self.flippable.add("path_reversed")
        plane, coords, at = self._axis_plane(sk)
        if shift:
            o, _x, _y, nrm = sk.frame()
            at = _lin(o[_axis(nrm)[0]], list(shift))
        o0 = coords((0.0, 0.0))
        way = lambda d: (lambda q: (q[0] - o0[0], q[1] - o0[1]))(coords(d))  # noqa: E731
        from .cad_import import _pt, bspline_text
        from .sketch_regions import bspline_reversed

        segs = []
        for c, rev in chain:
            a, b = ends(c)
            to = a if rev else b
            if c.kind == "line":
                segs.append(f"cad.line(to: {_pt(coords(to))})")
            elif c.kind == "arc":
                segs.append(f"cad.arc(to: {_pt(coords(to))}, through: {_pt(coords(c.through))})")
            elif c.bs:
                pts, bs = bspline_reversed(c.pts, c.bs) if rev else (list(c.pts), c.bs)
                segs.append(bspline_text(coords(to), [coords(q) for q in pts[1:-1]], bs))
            else:
                pts = list(reversed(c.pts)) if rev else list(c.pts)
                thr = pts[1:-1]
                body = f"cad.spline(to: {_pt(coords(to))}" + (
                    ", through: [" + ", ".join(_pt(coords(q)) for q in thr) + "]" if thr else "")
                if c.dirs:
                    d0, d1 = c.dirs
                    if rev:
                        d0, d1 = tuple(-v for v in d1), tuple(-v for v in d0)
                    body += f", start: {_pt(way(d0))}, end: {_pt(way(d1))}"
                segs.append(body + ")")
        c0, r0 = chain[0]
        first = None
        if c0.kind == "line":
            a, b = ends(c0)
            if r0:
                a, b = b, a
            wa, wb = sk.world(a), sk.world(b)
            n_ = math.dist(wa, wb)
            first = tuple((wb[i] - wa[i]) / n_ for i in range(3)) if n_ > 0 else None
        name = ident(f"{f.get('name')} path", self.taken)
        body = (",\n" + " " * 4).join(segs)
        path_text = f"cad.path(start: {_pt(coords(start))}, segments: [\n    {body}])"
        self.lines.append(f"const {name} = {self._placed(sk, path_text, plane, at)};"
                          f"  // {f.get('name')}: the path, from {sk.name}")
        return name, sk.world(start), first

    @staticmethod
    def _corners(loop, coords) -> list:
        """The points where an outline's segments meet, in plane coordinates; none for a circle."""
        if isinstance(loop, Curve):
            return []
        return [coords(s[1]) for s in loop.segments]

    def _split_circle(self, name: str, c: Curve, coords, corners: list, user: str) -> str:
        """A circle as an outline of arcs that start where the rays from its centre to `corners` cross it."""
        cx, cy = coords(c.a)
        ang = [math.atan2(y - cy, x - cx) for x, y in corners]
        un = [ang[0]]
        for a in ang[1:]:
            while a < un[-1]:
                a += 2 * math.pi
            un.append(a)
        if un[-1] - un[0] >= 2 * math.pi:  # the corners run clockwise: take them the other way
            un = [ang[0]]
            for a in ang[1:]:
                while a > un[-1]:
                    a -= 2 * math.pi
                un.append(a)
            un = un[::-1]
        pt = lambda a: f"[{_mm(cx + c.r * math.cos(a))}, {_mm(cy + c.r * math.sin(a))}]"  # noqa: E731
        ends = un[1:] + [un[0] + 2 * math.pi]
        segs = ",\n    ".join(f"cad.arc(to: {pt(b)}, through: {pt((a + b) / 2)})" for a, b in zip(un, ends))
        split = ident(f"{name} split", self.taken)
        self.lines.append(f"// {name} as arcs that end across from the other profile's corners: {user} in Onshape "
                          f"matches the two outlines that way")
        self.lines.append(f"const {split} = cad.outline(start: {pt(un[0])}, segments: [\n    {segs}]);")
        return split

    def shell(self, f: dict):
        """A shell: the part hollowed to a wall thickness, open on the face it removes (one outermost flat face, as
        cad.shell opens one) or closed."""
        ps = _params(f)
        if len(self.bodies) != 1:
            raise Stop("a shell of a studio of several parts isn't translated yet" if self.bodies else
                       "there is no part yet")
        if ps.get("oppositeDirection", {}).get("value"):
            raise Stop("a shell that grows outward isn't translated yet")
        th = self.value(f, "thickness", "length", f"{f.get('name')} thickness", f"the wall of {f.get('name')}")
        qs = ps.get("entities", {}).get("queries", [])
        if len(qs) > 1:
            raise Stop("a shell open on more than one face isn't translated yet")
        body = self.bodies[0]
        open_ = ""
        if qs:
            import cadquery as cq

            solid = self.solid(body.name)
            face, k, level = self._end_face_on(qs[0].get("queryString", ""), solid)
            n = face.normalAt()
            side = ("+" if (n.x, n.y, n.z)[k] > 0 else "-") + "xyz"[k]
            sel = {"+x": ">X", "-x": "<X", "+y": ">Y", "-y": "<Y", "+z": ">Z", "-z": "<Z"}[side]
            got = cq.Workplane("XY").newObject([solid]).faces(sel).vals()
            if len(got) != 1 or not got[0].isSame(face):
                raise Stop("the face it opens is not the part's outermost face that way, as cad.shell opens")
            open_ = f', open: "{side}"'
        self.near = True  # the inside of a curved wall is an offset, which Onshape approximates
        res = ident(f.get("name", "shell"), self.taken)
        self.lines.append(f"const {res} = cad.shell({body.name}, thickness: {th.text}{open_});  // {f.get('name')}"
                          + (f": open on its {open_[9:-1]} face" if open_ else ": closed inside"))
        body.name = res
        body.made_by.add(f.get("featureId", ""))

    def _edge_samples(self, text: str) -> tuple:
        """Points along the edge an edge query names, on the part as translated, and the outward normal of the cap
        it lies on (None for a side edge): an edge an extrude's cap made from a sketch curve, or the edge an
        extrude swept from a sketch point."""
        try:
            e = cap_edge(decoded(text))
            swept = False
        except Stop:
            try:
                e = swept_edge(text)
                swept = True
            except Stop:
                raise _Between() from None
        pl = self.placed.get(e["extrude"])
        if pl is None or pl.sketch.fid != e["sketch"]:
            raise Stop("its edges come from a feature that was not translated as an extrude")
        if swept:
            at = pl.sketch.points.get(e["entity"])
            if at is None:
                raise Stop("its edges come from a sketch point this version cannot find")
            ts = [pl.start + (pl.end - pl.start) * (j + 1) / 8 for j in range(7)]
            return [pl.sketch.world(at, tuple(t * v for v in pl.d)) for t in ts], None
        cv = next((c for c in pl.sketch.curves if c.id == e["entity"]), None)
        if cv is None:
            raise Stop("its edges come from a sketch curve this version cannot find")
        off = pl.start if e["start"] else pl.end
        nrm = tuple((-v if e["start"] else v) for v in pl.d)
        return [pl.sketch.world(p, tuple(off * v for v in pl.d)) for p in cv.samples()], nrm

    def _faces_named(self, text: str) -> list:
        """The faces an edge query names first, before its disambiguation: [(sketch curve, the extrude that swept
        it)], read from the query's strings (the curves after `sketchEntityId`, each group closed by the extrude
        that swept it)."""
        ss = query_strings(text)
        if "sketchEntityId" not in ss:
            raise Stop("an edge query of a form not translated yet")
        known = {c.id: pl for pl in self.placed.values() for c in pl.sketch.curves}
        out, pending = [], []
        rest = ss[ss.index("sketchEntityId") + 1:]
        for j, s in enumerate(rest):
            if s.endswith(".opExtrude"):
                pl = self.placed.get(s[:-len(".opExtrude")])
                if pl is None:
                    raise Stop("its edges come from a feature that was not translated as an extrude")
                if j + 1 < len(rest) and rest[j + 1] == "CAP_FACE":
                    out.append((None, pl))  # one of the extrude's caps
                else:
                    for cid in pending:
                        cv = next((c for c in pl.sketch.curves if c.id == cid), None)
                        if cv is not None:
                            out.append((cv, pl))
                pending = []
            elif s in ("TOPOLOGY", "CAP_EDGE") or s.endswith(".opBoolean"):
                break
            elif s in known:
                pending.append(s)
        if len(out) < 2:
            raise Stop("an edge query of a form not translated yet")
        return out

    @staticmethod
    def _on_swept(p, cv: Curve, pl) -> bool:
        """Whether the point lies on the face the extrude swept from the sketch curve (with no curve: on the plane
        of one of its caps)."""
        o, x, y, n = pl.sketch.frame()
        r = tuple(p[i] - o[i] for i in range(3))
        dot = lambda a, b: sum(a[i] * b[i] for i in range(3))  # noqa: E731
        u, v, w = dot(r, x), dot(r, y), dot(r, pl.d)
        if cv is None:
            return min(abs(w - pl.start), abs(w - pl.end)) < 1e-4
        lo, hi = sorted((pl.start, pl.end))
        if w < lo - 1e-4 or w > hi + 1e-4:
            return False
        tol = 1e-4
        if cv.kind == "line":
            ax, ay, bx, by = *cv.a, *cv.b
            L2 = (bx - ax) ** 2 + (by - ay) ** 2
            s = ((u - ax) * (bx - ax) + (v - ay) * (by - ay)) / L2 if L2 else 0.0
            if s < -1e-6 or s > 1 + 1e-6:
                return False
            return math.hypot(ax + s * (bx - ax) - u, ay + s * (by - ay) - v) < tol
        if cv.kind in ("arc", "circle"):
            c = cv.a if cv.kind == "circle" else cv.centre
            if abs(math.hypot(u - c[0], v - c[1]) - cv.r) > tol:
                return False
            if cv.kind == "circle":
                return True
            a0, sw = cv.angles()
            ang = (math.atan2(v - c[1], u - c[0]) - a0) % (2 * math.pi)
            return (ang <= sw + 1e-6) if sw > 0 else (ang >= 2 * math.pi + sw - 1e-6 or ang < 1e-9)
        return False

    def _edge_between(self, text: str) -> list:
        """Points along each edge where the faces a query names meet, found on the part as translated: the edge an
        extrude swept from the corner of two curves, or where faces of two extrudes cross (in pieces where a later
        feature split it)."""
        faces = self._faces_named(text)
        solid = self.solid()
        hits = []
        for e in solid.Edges():
            pts = [e.positionAt(s).toTuple() for s in (0.15, 0.5, 0.85)]
            if all(self._on_swept(q, cv, pl) for q in pts for cv, pl in faces):
                hits.append(e)
        if not hits:
            raise Stop("the edge it names cannot be found on the part as translated")
        # more than one: an edge a later feature split into pieces. A fillet runs on along edges that carry on
        # smoothly (Onshape's tangent propagation), so every piece is taken
        return [[pt] for pt in sorted((_edge_point(e) for e in hits), key=_point_key)]

    def edge_feature(self, f: dict, kind: str):
        ps = _params(f)
        uneven = None
        enum = lambda k, d="": ps.get(k, {}).get("value", d)  # noqa: E731
        if not self.bodies:
            raise Stop("there is no part yet")
        if kind == "fillet":
            if enum("crossSection", "CIRCULAR") == "CURVATURE":
                raise Stop("a curvature-continuous fillet can't be translated: Open CASCADE makes round fillets only")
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
                size = self.value(f, "width1", "length", f"{f.get('name')} size", f"the first distance of "
                                  f"{f.get('name')}")
                if abs(w1.v - w2.v) > 1e-9:
                    uneven = ("size2", self.value(f, "width2", "length", f"{f.get('name')} size2",
                                                  f"the second distance of {f.get('name')}"))
            elif ct == "OFFSET_ANGLE":
                size = self.value(f, "width", "length", f"{f.get('name')} size", f"the distance of {f.get('name')}")
                uneven = ("angle", self.value(f, "angle", "angle", f"{f.get('name')} angle",
                                              f"the angle of {f.get('name')}"))
            else:
                raise Stop(f"a chamfer of the kind {ct.lower()} isn't translated yet")
        qs = ps.get("entities", {}).get("queries", [])
        if not qs:
            raise Stop("it names no edges")
        curves, caps = [], set()
        for q in qs:
            text = q.get("queryString", "")
            try:  # a whole cap face: every edge round it
                face, k_, _ = self._cap_face_on(text)
            except Stop:
                try:
                    samples, cap = self._edge_samples(text)
                    curves.append(samples)
                except _Between:  # found where the faces it names meet: maybe one edge in several pieces
                    curves += self._edge_between(text)
                    cap = None
                caps.add(cap)
                continue
            curves += [[pt] for pt in sorted((_edge_point(e) for e in face.Edges()), key=_point_key)]
            caps.add(tuple(float(v) for v in face.normalAt().toTuple()))
        on = ""
        if uneven:
            # the first distance is measured on the extrude's cap face (the other way when Onshape's flip is set,
            # and the other way again when the check against Onshape's STEP asked for it)
            if len(caps) != 1 or None in caps:
                raise Stop("a chamfer of two distances or a distance and an angle on edges of more than one cap "
                           "isn't translated yet")
            nrm = caps.pop()
            flip = bool(ps.get("oppositeDirection", {}).get("value")) != ("chamfer" in self.flips)
            k = next(i for i in range(3) if abs(nrm[i]) > 0.5)
            sign = nrm[k]
            if flip and uneven[0] == "angle":
                raise Stop("a flipped chamfer of a distance and an angle isn't translated yet")
            if flip:  # the distances change places
                size, uneven = uneven[1], (uneven[0], size)
            on = f", {uneven[0]}: {uneven[1].text}, on: \"{'+' if sign > 0 else '-'}{'xyz'[k]}\""
            self.flippable.add("chamfer")
        body, points = self._edge_body(curves)
        sel = self._named_edges(points, body)
        text = sel or ("cad.edges_at(points: [" + ", ".join(f"[{_mm(p[0])}, {_mm(p[1])}, {_mm(p[2])}]"
                                                          for p in points) + "])")
        res = ident(f.get("name", kind), self.taken)
        arg = "radius" if kind == "fillet" else "size"
        fname = feature_name(f.get("name", kind))
        note = f"  // Onshape: {f.get('name')}" if fname != f.get("name") else ""
        self.lines.append(f"const {res} = cad.{kind}({body.name}, edges: {text}, {arg}: {size.text}{on}, "
                          f"name: \"{fname}\");{note}")
        if kind == "fillet" and body.last_cut and body.last_cut[0] == body.name:
            self._fillet_before_cut(f, body, res, points, size, fname, note)
        body.name = res
        body.made_by.add(f.get("featureId", ""))

    def _fillet_before_cut(self, f: dict, body: Body, res: str, points: list, size, fname: str, note: str):
        """A fillet on edges the cut just before it split, which Open CASCADE cannot round when the cut's faces
        come within the radius (Parasolid can): written instead on the whole edges before the cut, and the cut
        made again after it. The rounded faces then run on through the cut's opening as Onshape's do; the check
        against Onshape's STEP says whether that is the same part."""
        if self._build is None:
            return
        try:
            self.solid(res)
            return
        except Stop:
            pass
        after, before, tool = body.last_cut
        written = self.lines.pop()
        was = Body(before)
        try:
            pts = self._edge_points([[p] for p in points], was)
        except Stop:  # a piece that is not on an edge of the part before the cut: left as written
            self.lines.append(written)
            return
        sel = self._named_edges(pts, was) or ("cad.edges_at(points: [" + ", ".join(
            f"[{_mm(p[0])}, {_mm(p[1])}, {_mm(p[2])}]" for p in pts) + "])")
        first = ident(f"{f.get('name', 'fillet')} before cut", self.taken)
        self.lines.append(f"// {f.get('name')} is rounded before the cut that split its edges, which the kernel cannot "
                          f"round in pieces, and the cut is made again after it")
        self.lines.append(f"const {first} = cad.fillet({before}, edges: {sel}, radius: {size.text}, "
                          f"name: \"{fname}\");{note}")
        self.lines.append(f"const {res} = cad.cut({first}, {tool});")

    def _edge_body(self, curves: list) -> tuple:
        """The part whose edges the named curves lie along, and a point on each of those edges."""
        if len(self.bodies) == 1:
            return self.bodies[0], self._edge_points(curves, self.bodies[0])
        for b in self.bodies:
            try:
                return b, self._edge_points(curves, b)
            except Stop:
                continue
        raise Stop("an edge it names is not an edge of a part as translated")

    def _edge_points(self, curves: list, body: Body) -> list:
        """One point on each edge of the part that the named curves lie along: every sample of a curve on exactly
        one edge, and every curve on some edge."""
        solid = self.solid(body.name)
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

    def _named_edges(self, points: list, body: Body) -> str | None:
        """A named edge set (`"top"`, `"vertical"`, ...) that is exactly the chosen edges, when there is one."""
        import cadquery as cq

        from .std_cad import CadError, _select_edges

        solid = self.solid(body.name)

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


def _edge_point(e) -> tuple:
    """The point a feature names an edge by, which does not depend on where the kernel starts the edge: the middle
    of its length, or on a whole circle the point straight out from the centre along X (along Y when X is its
    axis)."""
    if e.geomType() == "CIRCLE" and e.startPoint().sub(e.endPoint()).Length < 1e-7:
        circ = e._geomAdaptor().Circle()
        n = circ.Axis().Direction()
        n = (n.X(), n.Y(), n.Z())
        d = (0.0, 1.0, 0.0) if abs(n[0]) > 1 - 1e-9 else (1.0, 0.0, 0.0)
        dn = sum(d[i] * n[i] for i in range(3))
        v = [d[i] - dn * n[i] for i in range(3)]
        m = math.sqrt(sum(c * c for c in v))
        o = circ.Location()
        r = circ.Radius()
        return (o.X() + r * v[0] / m, o.Y() + r * v[1] / m, o.Z() + r * v[2] / m)
    return e.positionAt(0.5).toTuple()


def _point_key(p: tuple) -> tuple:
    return tuple(round(c * 1e6) for c in p)


def about_needed(at: tuple, ax: tuple) -> bool:
    """Whether an axis through `at` along coordinate axis ax[0] misses the origin."""
    return any(abs(at[i]) > TOL for i in range(3) if i != ax[0])


def _turned(v: tuple, turn) -> tuple:
    """v turned as cad.rotate turns it: about X or Y by the angle (right-handed), or not at all."""
    if not turn:
        return v
    a = math.radians(turn[1])
    c, s_ = math.cos(a), math.sin(a)
    x, y, z = v
    if turn[0] == "x":
        return (x, y * c - z * s_, y * s_ + z * c)
    return (x * c + z * s_, y, -x * s_ + z * c)


def _angle_text(c_deg: float, terms: list) -> str:
    """c degrees plus scaled names: `90 deg - revolve_1_angle`, `-0.5 * angle`."""
    out = f"{_fmt(c_deg)} deg" if abs(c_deg) > 1e-9 or not terms else ""
    for k, name in terms:
        t = name if abs(abs(k) - 1) < 1e-12 else f"{_fmt(abs(k))} * {name}"
        if not out:
            out = t if k > 0 else f"-{t}"
        else:
            out += f" + {t}" if k > 0 else f" - {t}"
    return out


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


def _solids(step: Path) -> list:
    """The solids of Onshape's STEP file, as CadQuery reads them; a face on an offset of a surface with a kink (a
    scaled sweep's wall) is read as its offset made a B-spline (offset_faces_read), where the reader would drop it."""
    import cadquery as cq

    if b"OFFSET_SURFACE" in Path(step).read_bytes():
        shape = offset_faces_read(Path(step))
        if shape is not None:
            return cq.Shape.cast(shape).Solids()
    return cq.importers.importStep(str(step)).solids().vals()


def offset_faces_read(step: Path):
    """The STEP file's shape, each face that lies on an offset of a surface that is only continuous (not smooth)
    across a knot first given that offset as a B-spline within 1e-7 mm. Open CASCADE's reader turns such a surface
    into a shell and then leaves the face out (Onshape's thin sweep of a circle, whose surface has a knot where the
    circle's two halves meet), so the part reads as two loose faces. None when no face needs it."""
    from OCP.Geom import Geom_OffsetSurface
    from OCP.GeomAbs import GeomAbs_C0, GeomAbs_C1
    from OCP.GeomConvert import GeomConvert_ApproxSurface
    from OCP.GeomToStep import GeomToStep_MakeBSplineSurfaceWithKnots
    from OCP.STEPControl import STEPControl_Reader
    from OCP.StepData import StepData_Factors
    from OCP.StepToGeom import StepToGeom

    r = STEPControl_Reader()
    r.ReadFile(str(step))
    model = r.WS().Model()
    fixed = 0
    for i in range(1, model.NbEntities() + 1):
        e = model.Value(i)
        if e.DynamicType().Name() != "StepShape_AdvancedFace":
            continue
        g = e.FaceGeometry()
        if g.DynamicType().Name() != "StepGeom_OffsetSurface":
            continue
        base = StepToGeom.MakeSurface_s(g.BasisSurface(), StepData_Factors())
        if base is None or base.Continuity() != GeomAbs_C0:
            continue
        approx = GeomConvert_ApproxSurface(Geom_OffsetSurface(base, g.Distance(), True), 1.0e-7, GeomAbs_C1,
                                           GeomAbs_C1, 9, 9, 200, 0)
        if not approx.HasResult():
            return None
        e.SetFaceGeometry(GeomToStep_MakeBSplineSurfaceWithKnots(approx.Surface(), StepData_Factors()).Value())
        fixed += 1
    if not fixed:
        return None
    r.TransferRoots()
    return r.OneShape()


NEAR = 5.0e-3  # mm: how close a rebuild's faces and Onshape's must lie where Onshape approximates them (near_matches)


def boundary_gap(a, b, n: int = 8) -> float:
    """How far from b's faces the farthest of a's sample points lies: n by n points across each face's parameters,
    those on the face (mm)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_IN
    from OCP.gp import gp_Pnt2d

    worst = 0.0
    for f in a.Faces():
        surf = BRep_Tool.Surface_s(f.wrapped)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f.wrapped)
        for i in range(n):
            for j in range(n):
                u, v = u0 + (u1 - u0) * (i + 0.5) / n, v0 + (v1 - v0) * (j + 0.5) / n
                if BRepClass_FaceClassifier(f.wrapped, gp_Pnt2d(u, v), 1.0e-9).State() != TopAbs_IN:
                    continue
                d = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(surf.Value(u, v)).Vertex(), b.wrapped)
                worst = max(worst, d.Value() if d.IsDone() else float("inf"))
    return worst


def near_matches(c: dict) -> bool:
    """matches() for a part with faces Onshape approximates more loosely than a thicken's: the inside of a shelled
    loft (a few tenths of a micrometre off the exact offset) and the faces of a thin or scaled sweep (a few
    micrometres off the exact sweep). Their volumes then measure differently by a few parts in 1e5, and a boolean
    between faces that close can fail, so the two are compared by their faces: every point sampled on either lies
    within NEAR of the other's, and the volumes agree to 1e-4."""
    v = c["volume"]
    return abs(v - c["rebuilt_volume"]) <= 1e-4 * v and c.get("near", float("inf")) <= NEAR


def _with_gap(c: dict, original, rebuilt, near: bool) -> dict:
    """The comparison with the gap between the two parts' faces (boundary_gap both ways) when `near` and the
    volumes alone do not settle it."""
    from .cad_import import matches

    if near and not matches(c) and abs(c["volume"] - c["rebuilt_volume"]) <= 1e-4 * c["volume"]:
        c = dict(c, near=max(boundary_gap(original, rebuilt), boundary_gap(rebuilt, original)))
    return c


def _compared(originals: list, src: str, part: str, n: int, build=None, ok=None, prep=None, near=False) -> dict:
    """The rebuilt parts against Onshape's: one part as compare() does; several, each matched with the STEP solid
    nearest it in volume and compared, their volumes and differences added up. One part that a cut split into
    pieces (Onshape then makes a part of each) is compared piece by piece in the same way."""
    from .cad_import import NotConverted, _built, compare, matches

    _built = build or _built  # noqa: F811
    matches = ok or matches  # noqa: F811
    prep = prep or (lambda x: x)
    pieces = None
    if n == 1:
        mine = _built(src, part)
        if len(originals) == 1:
            return _with_gap(compare(originals[0], prep(mine)), originals[0], prep(mine), near)
        pieces = list(mine.Solids())
        if len(pieces) != len(originals):
            raise NotConverted(f"Onshape's STEP holds {len(originals)} solids and the code makes one")
        n = len(pieces)
    elif len(originals) != n:
        raise NotConverted(f"Onshape's STEP holds {len(originals)} solids and the code makes {n} parts")
    left = list(originals)
    total = {"volume": 0.0, "rebuilt_volume": 0.0, "extra": 0.0, "missing": 0.0, "box": 0.0}
    for j in range(1, n + 1):
        mine = prep(pieces[j - 1] if pieces is not None else _built(src, f"{part}_{j}"))
        best = None
        for o in left:
            c = _with_gap(compare(o, mine), o, mine, near)
            if best is None or (matches(c), -abs(c["volume"] - c["rebuilt_volume"])) > \
                    (matches(best[1]), -abs(best[1]["volume"] - best[1]["rebuilt_volume"])):
                best = (o, c)
        left.remove(best[0])
        c = best[1]
        if not matches(c):
            return c
        for k in ("volume", "rebuilt_volume", "extra", "missing"):
            total[k] += c[k]
        total["box"] = max(total["box"], c["box"])
        if "near" in c:
            total["near"] = max(total.get("near", 0.0), c["near"])
    return total


def _nurbs(solid):
    """The solid with its faces made B-spline surfaces, for measuring: Open CASCADE can get the volume of a solid
    bounded by offset surfaces (a thickened face) or a spline's extrusion a few percent out, and measures B-spline
    surfaces well."""
    import cadquery as cq
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert

    return cq.Shape.cast(BRepBuilderAPI_NurbsConvert(solid.wrapped, True).Shape())


def offset_matches(c: dict) -> bool:
    """matches() for a part with walls made by offsetting a surface (a thicken): Onshape's offset surfaces are
    approximations, a few hundred-thousandths of a millimetre from the exact offset Open CASCADE makes, so the
    volumes must agree to 1e-5 and the boxes to 0.1 um, and nothing one has that the other has not, as before."""
    v = c["volume"]
    return (abs(v - c["rebuilt_volume"]) <= 1e-5 * v and c["box"] <= 1e-4
            and c["extra"] <= 1e-6 * v and c["missing"] <= 1e-6 * v)


def translate(studio: Studio, step: Path, module: str, part: str, title: str = "") -> tuple:
    """The Part Studio's features as Da Ponte source, checked against Onshape's STEP of it: (source, comparison,
    what was done) when the rebuild matches, else (None, None, why it was not used)."""
    from .cad_import import NotConverted, _built, matches, write_source

    def build(src, name):
        for path, step_file in studio.derived.values():  # the code names the STEP next to it: built from here
            src = src.replace(f'cad.import_step("{path}")', f'cad.import_step("{Path(step_file).as_posix()}")')
        return _built(src, name)

    note = (f"{part}, translated from Onshape's feature list{(' for ' + title) if title else ''} by `daponte "
            f"import` (roadmap item 191i): each value is named after its Onshape feature.")
    originals = _solids(Path(step))
    tried: list = [frozenset()]
    first = None  # why the first translation was not used
    while tried:
        flips = tried.pop(0)
        t = Translator(studio, part, build=build, flips=flips)
        try:
            r = t.run()
        except NotConverted as why:
            if first is None:
                return None, None, f"the part so far does not build ({why})"
            continue
        if r.source is None:
            if first is None:
                return None, None, f"stopped at {r.stopped}"
            continue  # that convention the other way round is not one this version writes
        src = write_source(Path(step), module, part, r.source, note)
        ok = (lambda c: matches(c) or (t.walls and offset_matches(c)) or (t.near and near_matches(c)))
        try:
            c = (_compared([_nurbs(o) for o in originals], src, part, r.parts, build, ok, _nurbs, t.near) if t.walls
                 else _compared(originals, src, part, r.parts, build, ok, near=t.near))
        except NotConverted as why:
            if first is None and not t.flippable:
                return None, None, f"the translated code does not build the part ({why})"
            if first is None:  # another reading may build it, or make as many parts as Onshape's STEP holds
                first = f"the translated code does not build the part ({why})"
                used = sorted(t.flippable)
                tried = [frozenset(x for k, x in enumerate(used) if m >> k & 1) for m in range(1, 1 << len(used))]
            continue
        if ok(c):
            break
        if first is None:  # the conventions Onshape's answers leave open, each tried the other way round
            first = (f"the translated code builds a different part from Onshape's (volume "
                     f"{c['rebuilt_volume']:.6g} against {c['volume']:.6g} mm^3)")
            used = sorted(t.flippable)
            tried = [frozenset(x for k, x in enumerate(used) if m >> k & 1) for m in range(1, 1 << len(used))]
    else:
        return None, None, first
    n = r.translated
    if matches(c) or offset_matches(c):
        near = "" if matches(c) else " (to 1e-5: Onshape's offset surfaces are approximations)"
        checked = (f"volume {c['volume']:.9g} mm^3 as Onshape's STEP{near}, nothing one has that the other has "
                   "not.")
    else:
        checked = (f"every face within {NEAR * 1000:g} um of Onshape's STEP and the volume ({c['volume']:.9g} mm^3) "
                   "to 1e-4. Onshape's swept and offset faces are approximations.")
    src = src.replace("\nmodule ", f"\n// Checked: rebuilt from this source, {checked}\nmodule ", 1)
    return src, c, (f"translated from Onshape's feature list ({n} feature{'s' if n != 1 else ''}); the rebuild "
                    f"matches Onshape's STEP (volume {c['volume']:.6g} mm^3)")


__all__ = ["Result", "Stop", "Studio", "Translator", "cap_edge", "cap_face", "decoded", "evaluate", "ident",
           "picked_regions", "query_strings", "query_tokens", "region_query", "regions", "sketch_entity",
           "sketch_point", "sketches_of", "swept_edge", "translate"]
