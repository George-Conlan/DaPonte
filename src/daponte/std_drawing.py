"""std.drawing: engineering drawings of @cad parts, with GD&T (roadmap item 164c).

    import std.drawing as drw;
    export const sheet = drw.drawing(plate, name: "motor_plate", title: "Motor plate",
        datums: [drw.datum("A", face: "bottom"), drw.datum("B", face: "left"), drw.datum("C", face: "front")],
        controls: [drw.flatness(face: "bottom", tolerance: 0.05 mm),
                   drw.position(plate.features.m3_a, tolerance: 0.2 mm, at: "mmc", datums: ["A", "B", "C"]),
                   drw.perpendicularity(plate.features.bore, tolerance: 0.05 mm, datums: ["A"])]);
    export const rules = drw.check(sheet);
    export const m3 = drw.fastener_check(sheet, plate.features.m3_a, fastener: 3 mm, mount: "floating");

The sheet. `daponte build` writes an SVG drawing: three orthographic views in third-angle projection (the top view
above the front view, the right view to its right) at one standard scale chosen to fit an A4 or A3 sheet (A2 to A0 for a part whose views and table fit no smaller), with
hidden edges dashed; overall dimensions; datum feature symbols on their faces; a hole table giving each feature's
basic location from the datum faces, its size with its tolerance, and its feature control frame; and a title block
(units mm, third-angle projection, ASME Y14.5-2018). Views come from OpenCascade's hidden-line removal.

The rules (check), after ASME Y14.5-2018. Datum letters are single capitals, each used once, never I, O or Q.
Form controls (flatness, straightness) refer to no datum; orientation controls (perpendicularity, parallelism)
and position need at least one, each declared on the sheet and named once, and a feature may not be its own datum.
A material condition (MMC, LMC) applies only to a feature of size (a bore or a slot). A feature located by
position must have a basic location (written without a tolerance): a ± on it as well would control it twice. An
orientation tolerance on a feature that also has a position tolerance refines it, so it must be smaller.

Fasteners (fastener_check), from Y14.5's appendix: with H the hole's smallest size (its MMC) and F the fastener's
largest, a floating fastener (through clearance holes in both parts) allows a position tolerance at MMC of
T = H - F; a fixed fastener (threaded or pressed into the other part) T = (H - F) / 2 when both parts take an equal
share. The hole's virtual condition is H - T.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units

MM = 1e-3
L_ = units.dim(L=1)
FACES = ("bottom", "top", "left", "right", "front", "back")
FORM = ("flatness", "straightness")
ORIENT = ("perpendicularity", "parallelism")
SYMBOL = {"flatness": "⏥", "straightness": "⏤", "perpendicularity": "⟂", "parallelism": "∥", "position": "⌖"}
SCALES = [(5, 1), (2, 1), (1, 1), (1, 2), (1, 5), (1, 10), (1, 20)]
SHEETS = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0),
          "A0": (1189.0, 841.0)}

for _k in ("Datum", "Control"):
    T.OPAQUE_MEMBERS[_k] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["Drawing"] = {"report": T.TEXT, "scale": T.TEXT}
T.OPAQUE_MEMBERS["Blueprint"] = {"report": T.TEXT, "scale": T.TEXT, "sheet": T.TEXT,
                                 "thinnest_wall": T.QType(L_), "narrowest_gap": T.QType(L_)}
T.OPAQUE_MEMBERS["DrawingSet"] = {"report": T.TEXT, "pages": T.SCALAR}
T.OPAQUE_MEMBERS["AssemblyDrawing"] = {"report": T.TEXT, "items": T.SCALAR, "parts": T.SCALAR}
T.OPAQUE_MEMBERS["WiringMap"] = {"report": T.TEXT}
T.NAMEABLE_OPAQUE.update({"Datum", "Control", "Drawing", "Blueprint", "DrawingSet", "AssemblyDrawing", "WiringMap"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "datum": (("letter", "text", True), ("face", "text_literal", False), ("feature", "feature", False)),
    "flatness": (("face", "text_literal", True), ("tolerance", "length", True)),
    "straightness": (("feature", "feature", True), ("tolerance", "length", True)),
    "perpendicularity": (("target", "any", True), ("tolerance", "length", True), ("datums", "textlist", False),
                         ("at", "text_literal", False)),
    "parallelism": (("target", "any", True), ("tolerance", "length", True), ("datums", "textlist", False)),
    "position": (("feature", "feature", True), ("tolerance", "length", True), ("datums", "textlist", False),
                 ("at", "text_literal", False)),
    "drawing": (("part", "part", True), ("name", "text_literal", True), ("title", "text", False),
                ("datums", "any", False), ("controls", "any", False), ("material", "text", False),
                ("general", "length", False)),
    "blueprint": (("part", "part", True), ("name", "text_literal", True), ("title", "text", False),
                  ("material", "text", False), ("general", "length", False), ("sheet", "text_literal", False),
                  ("style", "text_literal", False)),
    "drawing_set": (("sheets", "any", True), ("name", "text_literal", True), ("title", "text", False),
                    ("style", "text_literal", False), ("assemblies", "any", False)),
    "assembly_drawing": (("assembly", "assembly", True), ("name", "text_literal", True), ("title", "text", False),
                         ("explode", "scalar", False), ("sheet", "text_literal", False),
                         ("style", "text_literal", False)),
    "wiring_map": (("assembly", "assembly", True), ("wiring", "any", True), ("name", "text_literal", True),
                   ("title", "text", False), ("sheet", "text_literal", False), ("style", "text_literal", False)),
    "check": (("drawing", "any", True),),
    "fastener_check": (("drawing", "any", True), ("feature", "feature", True), ("fastener", "length", True),
                       ("mount", "text_literal", False)),
}


class DrawingError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = "DRAWING_INVALID", help


def _tol(q):
    """(nominal, lowest, highest) of a Q in m: its worst-case limits."""
    from . import tolerance as tl

    if not getattr(q, "c", None):
        return q.n, q.n, q.n
    r = tl.analyze(q.n, q.c)
    return q.n, q.n + r.wc_lower, q.n + r.wc_upper


def _f(x: float) -> str:
    return f"{x / MM:.3f}".rstrip("0").rstrip(".")


class DatumVal:
    def __init__(self, letter, face=None, feature=None):
        self.letter, self.face, self.feature = letter, face, feature

    @property
    def on(self) -> str:
        return f"the {self.face} face" if self.face else f"feature {self.feature.name}"

    def daponte_fmt(self):
        return f"Datum({self.letter} on {self.on})"

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_key(self):
        return ("datum", self.letter, self.face, self.feature.name if self.feature else None)


class ControlVal:
    def __init__(self, kind, target, tolerance, datums, at):
        self.kind, self.target, self.tolerance, self.datums, self.at = kind, target, tolerance, datums, at

    @property
    def target_name(self) -> str:
        return self.target if isinstance(self.target, str) else self.target.name

    @property
    def of_size(self) -> bool:
        return not isinstance(self.target, str) and self.target.kind in ("bore", "slot")

    def frame(self) -> str:
        """The feature control frame as text: | ⌖ | ⌀0.2 Ⓜ | A | B | C |"""
        dia = "⌀" if self.kind == "position" and self.of_size and self.target.kind == "bore" else ""
        mod = {"mmc": " Ⓜ", "lmc": " Ⓛ"}.get(self.at or "", "")
        return " | ".join([SYMBOL[self.kind], f"{dia}{_f(self.tolerance)}{mod}"] + list(self.datums))

    def daponte_fmt(self):
        return f"Control({self.kind} of {self.target_name}: {self.frame()})"

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_key(self):
        return ("control", self.kind, self.target_name, self.tolerance, tuple(self.datums), self.at)


class DrawingVal:
    def __init__(self, part, name, title, datums, controls, material, general):
        self.part, self.name, self.title = part, name, title
        self.datums, self.controls, self.material, self.general = datums, controls, material, general
        self._layout = None

    def features(self):
        return [f for f in self.part.features.values() if f.kind in ("bore", "slot", "pocket")]

    def layout(self):
        if self._layout is None:
            self._layout = layout(self)
        return self._layout

    @property
    def scale_text(self) -> str:
        a, b = self.layout()["scale"]
        return f"{a}:{b}"

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        if name == "scale":
            return self.scale_text
        raise AttributeError(name)

    def daponte_fmt(self):
        x, y, z = self.part.bbox_mm()
        return (f"Drawing({self.name}: {x:g} x {y:g} x {z:g} mm part, {len(self.datums)} datums, "
                f"{len(self.controls)} controls)")

    def daponte_key(self):
        from .std_cad import revision

        return ("drawing", self.name, self.title, revision(self.part), tuple(d.daponte_key() for d in self.datums),
                tuple(c.daponte_key() for c in self.controls), self.material, self.general)


class BlueprintVal:
    """A part's fully dimensioned drawing (roadmap item 177e): see blueprint.py. Laid out when first asked."""

    def __init__(self, part, name, title, material, general, sheet, style=None):
        from .blueprint import Blueprint

        self.part, self.name, self.style = part, name, style or "white"
        self.bp = Blueprint(part, name, title=title, material=material, general=general, sheet=sheet)

    def sheet(self):
        try:
            return self.bp.sheet()
        except ValueError as err:
            raise DrawingError(str(err)) from None

    def _length(self, kind):
        from .evaluator import Q

        self.sheet()
        sizes = [w[2] for w in self.bp.walls if w[1] == kind]
        if not sizes:
            sizes = [min(self.bp.overall)] if kind == "wall" else [0.0]
        return Q(min(sizes) * MM, L_, None, units.parse("mm"))

    def daponte_member(self, name):
        if name == "report":
            self.sheet()
            return self.bp.report()
        if name == "scale":
            self.sheet()
            return f"{self.bp.scale[0]}:{self.bp.scale[1]}"
        if name == "sheet":
            self.sheet()
            return self.bp.sheet_size
        if name == "thinnest_wall":
            return self._length("wall")
        if name == "narrowest_gap":
            return self._length("gap")
        raise AttributeError(name)

    def daponte_fmt(self):
        x, y, z = self.part.bbox_mm()
        return f"Blueprint({self.name}: {x:.4g} x {y:.4g} x {z:.4g} mm part)"

    def daponte_key(self):
        from .std_cad import revision

        b = self.bp
        from .blueprint import VERSION

        return ("blueprint", VERSION, self.name, b.title, revision(self.part), b.material, b.general, b.sheet_name,
                self.style)


class AssemblyDrawingVal:
    """An assembly's drawing (roadmap item 177e): ballooned with a parts list, and exploded. See
    assembly_drawing.py."""

    def __init__(self, assembly, name, title, explode, sheet, style):
        from .assembly_drawing import AssemblyDrawing

        self.assembly, self.name, self.style = assembly, name, style or "white"
        self.ad = AssemblyDrawing(assembly, name, title=title, explode=explode, sheet=sheet)

    def page_names(self) -> list:
        return [self.name, f"{self.name} exploded"]

    def pages(self) -> list:
        try:
            return self.ad.sheets()
        except ValueError as err:
            raise DrawingError(str(err)) from None

    def daponte_member(self, name):
        if name == "report":
            self.pages()
            return self.ad.report()
        if name == "items":
            return float(len(self.ad.items))
        if name == "parts":
            return float(sum(len(i) for _, _, i, _ in self.ad.items))
        raise AttributeError(name)

    def daponte_fmt(self):
        return f"AssemblyDrawing({self.name}: {len(self.ad.items)} items)"

    def daponte_key(self):
        from .blueprint import VERSION
        from .std_cad import revision

        return ("assembly_drawing", VERSION, self.name, self.ad.title, self.ad.explode, self.ad.sheet_name,
                self.style, tuple((i.id, revision(i.placed)) for i in self.assembly.instances))


class WiringMapVal(AssemblyDrawingVal):
    """A wiring map (roadmap item 177i): the robot with its harness drawn over it and the cut list. See
    wiring_map.py. One page, written as an assembly drawing's are."""

    def __init__(self, assembly, drawn: dict, name, title, sheet, style):
        from .wiring_map import WiringMap

        self.assembly, self.name, self.style = assembly, name, style or "white"
        self.drawn = drawn
        self.ad = WiringMap(assembly, drawn, name, title=title, sheet=sheet)

    def page_names(self) -> list:
        return [self.name]

    def daponte_member(self, name):
        if name == "report":
            self.pages()
            return self.ad.report()
        raise AttributeError(name)

    def daponte_fmt(self):
        return f"WiringMap({self.name}: {len(self.drawn['rows'])} wires)"

    def daponte_key(self):
        from .std_cad import revision

        return ("wiring_map", self.name, self.ad.title, self.ad.sheet_name, self.style,
                tuple((i.id, revision(i.placed)) for i in self.assembly.instances),
                tuple(tuple(p) for path in self.drawn["paths"] for p in path), tuple(self.drawn["colours"]),
                tuple(tuple(r) for r in self.drawn["rows"]))


class DrawingSetVal:
    """Blueprints and assembly drawings as the pages of one PDF."""

    def __init__(self, sheets, name, title, style=None):
        self.sheets, self.name, self.title, self.style = sheets, name, title or name, style

    def pages(self) -> list:
        """Every page in order: a blueprint is one, an assembly drawing two."""
        out = []
        for b in self.sheets:
            out += b.pages() if isinstance(b, AssemblyDrawingVal) else [b.sheet()]
        return out

    @property
    def styles(self) -> list:
        """The set's style for every page when it has one, else each drawing's own."""
        out = []
        for b in self.sheets:
            out += [self.style or b.style] * (len(b.page_names()) if isinstance(b, AssemblyDrawingVal) else 1)
        return out

    def daponte_member(self, name):
        if name == "report":
            return self.report()
        if name == "pages":
            return float(sum(len(b.page_names()) if isinstance(b, AssemblyDrawingVal) else 1 for b in self.sheets))
        raise AttributeError(name)

    def report(self):
        self.pages()
        return "\n".join([f"{self.title}: {len(self.sheets)} drawing{'s' if len(self.sheets) != 1 else ''} on "
                          f"{int(self.daponte_member('pages'))} page{'s' if self.daponte_member('pages') != 1 else ''}"] +
                         [f"  {i + 1}. {(b.ad if isinstance(b, AssemblyDrawingVal) else b.bp).report().splitlines()[0]}"
                          for i, b in enumerate(self.sheets)])

    def daponte_fmt(self):
        return f"DrawingSet({self.name}: {len(self.sheets)} sheets)"

    def page_names(self) -> list:
        """A name for each page, as a CAD program's sheets (the drawing's name; an assembly's second is exploded)."""
        out = []
        for b in self.sheets:
            out += b.page_names() if isinstance(b, AssemblyDrawingVal) else [b.name]
        return out

    def daponte_key(self):
        return ("drawing_set", self.name, self.title, self.style, tuple(b.daponte_key() for b in self.sheets))


# ---------------------------------------------------------------- the rules

def check(d: DrawingVal):
    """(ok, lines)."""
    lines, ok = [], True
    letters = {x.letter: x for x in d.datums}
    fails = []
    for c in d.controls:
        who = f"{c.kind} of {c.target_name}"
        if c.kind in FORM and c.datums:
            fails.append(f"{who} refers to datums {', '.join(c.datums)}: a form control has none (Y14.5 5.4)")
        if c.kind in ORIENT + ("position",) and not c.datums:
            fails.append(f"{who} needs at least one datum to be measured from")
        for x in c.datums:
            if x not in letters:
                fails.append(f"{who} refers to datum {x}, which is not on the sheet")
            elif letters[x].feature is not None and not isinstance(c.target, str) and \
                    letters[x].feature.name == c.target_name:
                fails.append(f"{who} names its own feature as datum {x}")
        if len(set(c.datums)) != len(c.datums):
            fails.append(f"{who} names a datum twice")
        if c.at and not c.of_size:
            fails.append(f"{who} at {c.at.upper()}: a material condition needs a feature of size (a bore or slot)")
        if c.kind == "position" and not isinstance(c.target, str):
            f = c.target
            toleranced = [k for k in ("x", "y") if getattr(getattr(f, k), "c", None)]
            if toleranced:
                fails.append(f"{c.target_name}'s location ({', '.join(toleranced)}) has a ± as well as a position "
                             "tolerance: make the location basic (write it without ±)")
            if c.at == "mmc" and not getattr(f.diameter if f.kind == "bore" else f.width, "c", None):
                lines.append(f"- {c.target_name} has no size tolerance, so its MMC is its nominal size and there "
                             "is no bonus tolerance")
    by_target: dict = {}
    for c in d.controls:
        by_target.setdefault(c.target_name, []).append(c)
    for name, cs in by_target.items():
        pos = [c for c in cs if c.kind == "position"]
        for c in cs:
            if c.kind in ORIENT and pos and c.tolerance >= pos[0].tolerance:
                fails.append(f"{c.kind} of {name} ({_f(c.tolerance)} mm) must be tighter than its position "
                             f"tolerance ({_f(pos[0].tolerance)} mm), which already holds its orientation")
    if fails:
        ok = False
        lines = [f"✗ {x}" for x in fails] + lines
    else:
        lines.insert(0, f"✓ {len(d.controls)} controls follow Y14.5's rules for datums, modifiers and basic "
                        "locations")
    for c in d.controls:
        if c.kind == "position" and c.of_size and c.at in ("mmc", "lmc"):
            q = c.target.diameter if c.target.kind == "bore" else c.target.width
            n, lo, hi = _tol(q)
            mmc, lmc = (lo, hi) if c.at == "mmc" else (hi, lo)
            lines.append(f"- {c.target_name}: {_f(c.tolerance)} mm at {c.at.upper()} ({_f(mmc)} mm), up to "
                         f"{_f(c.tolerance + abs(lmc - mmc))} mm at {'LMC' if c.at == 'mmc' else 'MMC'} "
                         f"({_f(lmc)} mm); virtual condition {_f(mmc - c.tolerance if c.at == 'mmc' else mmc)} mm")
    return ok, lines


def fastener(d: DrawingVal, f, F: float, mount: str):
    """(status, text): Y14.5's floating and fixed fastener formulas."""
    pos = [c for c in d.controls if c.kind == "position" and c.target_name == f.name]
    if f.kind != "bore":
        raise DrawingError(f"{f.name} is a {f.kind}: the fastener formulas are for round holes")
    n, H, _ = _tol(f.diameter)
    allowed = H - F if mount == "floating" else (H - F) / 2
    formula = "T = H - F" if mount == "floating" else "T = (H - F) / 2"
    head = (f"{f.name}: hole at least {_f(H)} mm (its MMC), {mount} fastener up to {_f(F)} mm: {formula} = "
            f"{_f(allowed)} mm")
    if allowed <= 0:
        return "fail", head + "; the fastener does not fit the smallest hole"
    if not pos:
        return "unknown", head + "; the sheet gives the hole no position tolerance to compare"
    t = pos[0].tolerance
    if pos[0].at != "mmc":
        head += " (the formula assumes the tolerance applies at MMC; this one does not, which is tighter)"
    ok = t <= allowed + 1e-12
    return ("pass" if ok else "fail"), (head + f"; the sheet gives {_f(t)} mm: " +
                                        ("it assembles" if ok else "a part made to the limits may not assemble")
                                        + f" (virtual condition {_f(H - t)} mm)")


# ---------------------------------------------------------------- the views

VIEWS = {"top": ((0, 0, 1), (1, 0, 0)), "front": ((0, -1, 0), (1, 0, 0)), "right": ((1, 0, 0), (0, 1, 0))}


def project(shape, view: str):
    """(visible, hidden) polylines in mm, in the view's own x (right) and y (up), by hidden-line removal."""
    from OCP.BRepLib import BRepLib
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    import cadquery as cq

    from .blueprint import canonical

    d, x = VIEWS[view]
    hlr = HLRBRep_Algo()
    hlr.Add(shape.val().wrapped)
    hlr.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(), gp_Dir(*d), gp_Dir(*x))))
    hlr.Update()
    hlr.Hide()
    out = HLRBRep_HLRToShape(hlr)

    def lines(compounds):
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

    return (lines([out.VCompound(), out.Rg1LineVCompound(), out.OutLineVCompound()]),
            lines([out.HCompound(), out.OutLineHCompound()]))


def _bounds(polys):
    xs = [p[0] for pl in polys for p in pl]
    ys = [p[1] for pl in polys for p in pl]
    return min(xs), min(ys), max(xs), max(ys)


def layout(d: DrawingVal) -> dict:
    """Views, scale and sheet: the largest standard scale at which the three views and the tables fit."""
    views = {v: project(d.part.shape, v) for v in VIEWS}
    b = {v: _bounds(vis + hid) for v, (vis, hid) in views.items()}
    w = {v: b[v][2] - b[v][0] for v in b}
    h = {v: b[v][3] - b[v][1] for v in b}
    gap = 25.0
    rows = 1 + len(d.features()) + len(d.controls)
    table_h, table_w = 6.0 * rows + 12, _table_width(d)

    def best(sheet):
        """(scale, where the table goes): the largest scale at which the views fit with the table along the
        bottom, or beside them at the right, above the title block (a long table: a part with many features)."""
        W, H = SHEETS[sheet]
        side_fits = table_h + 34 + 16 <= H - 20
        for a, c in SCALES:
            s = a / c
            vw, vh = (w["front"] + w["right"]) * s + 3 * gap, (h["top"] + h["front"]) * s + 3 * gap
            if vw <= W - 40 and vh <= H - 40 - max(40.0, table_h):
                return (a, c), "bottom"
            if side_fits and vw <= W - 40 - table_w and vh <= H - 40:
                return (a, c), "side"
        return None

    # A4, or A3 for a larger scale when A4's is under 1:1; a larger sheet only when the views and the table fit
    # no smaller one (a part with many features has a long table)
    pick = best("A4")
    sheet = "A4"
    if pick is None or pick[0][0] / pick[0][1] < 1:
        a3 = best("A3")
        if a3 is not None and (pick is None or a3[0][0] / a3[0][1] > pick[0][0] / pick[0][1]):
            pick, sheet = a3, "A3"
    for larger in ("A2", "A1", "A0"):
        if pick is not None:
            break
        pick, sheet = best(larger), larger
    if pick is None:
        raise DrawingError(f"{d.name}: the part and its table of {rows - 1} rows do not fit an A0 sheet at 1:20")
    (a, c), table = pick
    W, H = SHEETS[sheet]
    return {"views": views, "bounds": b, "scale": (a, c), "s": a / c, "sheet": sheet, "W": W, "H": H,
            "gap": gap, "rows": rows, "table": table, "table_w": table_w}


def _table_width(d: DrawingVal) -> float:
    """The hole table's width on the paper, mm: the four columns, then the widest control frame (or the words
    'general tolerance')."""
    widest = 24.0
    for c in d.controls:
        widest = max(widest, sum(max(5.0, 1.7 * len(cell) + 2.4) for cell in _frame_cells(c)))
    return 105.0 + widest + 4.0


def svg(d: DrawingVal) -> str:
    from xml.sax.saxutils import escape

    L = d.layout()
    s, W, H, gap, b = L["s"], L["W"], L["H"], L["gap"], L["bounds"]
    fw, fh = (b["front"][2] - b["front"][0]) * s, (b["front"][3] - b["front"][1]) * s
    th = (b["top"][3] - b["top"][1]) * s
    # sheet positions (mm, y down) of each view's lower left corner
    rw = (b["right"][2] - b["right"][0]) * s
    side = L["table"] == "side"
    room = W - (L["table_w"] if side else 0)  # with the table beside them, the views share the sheet's left part
    x0 = max(20 + gap, (room - (fw + gap + rw)) / 2)  # the views centred across it
    y_front = 20 + gap + th + gap + fh
    origin = {"front": (x0, y_front), "top": (x0, y_front - fh - gap),
              "right": (x0 + fw + gap, y_front)}
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:g}mm" height="{H:g}mm" viewBox="0 0 {W:g} {H:g}" '
         'font-family="DejaVu Sans, Arial, sans-serif">',
         f"  <!-- Generated by Da Ponte: {escape(d.name)}. Units: mm. Third-angle projection, ASME Y14.5-2018. -->",
         f'  <rect x="0" y="0" width="{W:g}" height="{H:g}" fill="white"/>',
         f'  <rect x="10" y="10" width="{W - 20:g}" height="{H - 20:g}" fill="none" stroke="black" '
         'stroke-width="0.5"/>']

    def to_sheet(view, x, y):
        ox, oy = origin[view]
        return ox + (x - b[view][0]) * s, oy - (y - b[view][1]) * s

    for view, (vis, hid) in L["views"].items():
        o.append(f'  <g id="{view}">')
        for polys, style in ((hid, 'stroke="black" stroke-width="0.18" stroke-dasharray="1.2,0.8"'),
                             (vis, 'stroke="black" stroke-width="0.35"')):
            for pl in polys:
                pts = " ".join(f"{px:.3f},{py:.3f}" for px, py in (to_sheet(view, x, y) for x, y in pl))
                o.append(f'    <polyline class="{"hidden" if polys is hid else "visible"}" points="{pts}" '
                         f'fill="none" {style}/>')
        lx, ly = to_sheet(view, b[view][2], b[view][1])
        o.append(f'    <text class="view-title" x="{lx:.2f}" y="{ly + 5:.2f}" font-size="3" '
                 f'text-anchor="end">{view.upper()}</text>')
        o.append("  </g>")

    # overall dimensions: width and height on the front view, depth on the right view
    def dim(x1, y1, x2, y2, off, label, vertical=False):
        """A linear dimension: below the points (off > 0) or above them (off < 0); vertical ones to the right."""
        if vertical:
            xa = max(x1, x2) + off
            o.append(f'  <line x1="{x1 + 1:.2f}" y1="{y1:.2f}" x2="{xa + 1.5:.2f}" y2="{y1:.2f}" stroke="black" '
                     'stroke-width="0.13"/>')
            o.append(f'  <line x1="{x2 + 1:.2f}" y1="{y2:.2f}" x2="{xa + 1.5:.2f}" y2="{y2:.2f}" stroke="black" '
                     'stroke-width="0.13"/>')
            o.append(f'  <line class="dimension" x1="{xa:.2f}" y1="{y1:.2f}" x2="{xa:.2f}" y2="{y2:.2f}" '
                     'stroke="black" stroke-width="0.18" marker-start="url(#arrow)" marker-end="url(#arrow)"/>')
            o.append(f'  <text x="{xa + 1.5:.2f}" y="{(y1 + y2) / 2 + 1:.2f}" font-size="3">{label}</text>')
        else:
            ya = (max(y1, y2) if off > 0 else min(y1, y2)) + off
            sg = 1 if off > 0 else -1
            o.append(f'  <line x1="{x1:.2f}" y1="{y1 + sg:.2f}" x2="{x1:.2f}" y2="{ya + 1.5 * sg:.2f}" stroke="black" '
                     'stroke-width="0.13"/>')
            o.append(f'  <line x1="{x2:.2f}" y1="{y2 + sg:.2f}" x2="{x2:.2f}" y2="{ya + 1.5 * sg:.2f}" stroke="black" '
                     'stroke-width="0.13"/>')
            o.append(f'  <line class="dimension" x1="{x1:.2f}" y1="{ya:.2f}" x2="{x2:.2f}" y2="{ya:.2f}" '
                     'stroke="black" stroke-width="0.18" marker-start="url(#arrow)" marker-end="url(#arrow)"/>')
            o.append(f'  <text x="{(x1 + x2) / 2:.2f}" y="{ya - 1:.2f}" font-size="3" '
                     f'text-anchor="middle">{label}</text>')

    o.insert(4, '  <defs><marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="4" '
                'markerHeight="4" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"/></marker></defs>')
    bx, by, bz = d.part.bbox_mm()
    tx0, ty0 = to_sheet("top", b["top"][0], b["top"][3])
    tx1, _ = to_sheet("top", b["top"][2], b["top"][3])
    dim(tx0, ty0, tx1, ty0, -7, f"{bx:g}")
    rx0, ry0 = to_sheet("right", b["right"][0], b["right"][1])
    rx1, ry1 = to_sheet("right", b["right"][2], b["right"][3])
    dim(rx0, ry1, rx1, ry1, -7, f"{by:g}")
    dim(rx1, ry0, rx1, ry1, 7, f"{bz:g}", vertical=True)

    # datum feature symbols: a boxed letter on a leader to its face (front view for top/bottom/left/right, the
    # top view's lower or upper edge for front/back)
    where = {"bottom": ("front", 0.3, 0.0, 0, 1), "top": ("front", 0.3, 1.0, 0, -1),
             "left": ("front", 0.0, 0.5, -1, 0), "right": ("front", 1.0, 0.5, 1, 0),
             "front": ("top", 0.3, 0.0, 0, 1), "back": ("top", 0.3, 1.0, 0, -1)}
    feats = {f.name: f for f in d.features()}
    for k, dt in enumerate(d.datums):
        if dt.face:
            view, u, v, dx, dy = where[dt.face]
            x = b[view][0] + u * (b[view][2] - b[view][0]) + 4 * k / s * (1 if dt.face in ("bottom", "top") else 0)
            y = b[view][1] + v * (b[view][3] - b[view][1])
            px, py = to_sheet(view, x, y)
        else:
            f = dt.feature
            px, py = to_sheet("top", f.x.n / MM, f.y.n / MM)
            dx, dy = 1, -1
        tx, ty = px + dx * 9, py + dy * 9
        o.append(f'  <g class="datum" id="datum-{dt.letter}">')
        # the filled triangle's base lies on the face; its apex points along the leader to the letter
        n = math.hypot(dx, dy)
        ux, uy = dx / n, dy / n
        o.append(f'    <path d="M{px - 1.2 * uy:.2f},{py + 1.2 * ux:.2f} L{px + 1.2 * uy:.2f},{py - 1.2 * ux:.2f} '
                 f'L{px + 1.6 * ux:.2f},{py + 1.6 * uy:.2f} z" fill="black"/>')
        o.append(f'    <line x1="{px:.2f}" y1="{py:.2f}" x2="{tx:.2f}" y2="{ty:.2f}" stroke="black" '
                 'stroke-width="0.18"/>')
        o.append(f'    <rect x="{tx - 2.5:.2f}" y="{ty - 2.5:.2f}" width="5" height="5" fill="white" stroke="black" '
                 'stroke-width="0.25"/>')
        o.append(f'    <text x="{tx:.2f}" y="{ty + 1.2:.2f}" font-size="3.5" text-anchor="middle">{dt.letter}</text>')
        o.append("  </g>")

    # feature labels in the top view
    for f in d.features():
        px, py = to_sheet("top", f.x.n / MM, f.y.n / MM)
        o.append(f'  <text class="feature-label" x="{px + 2:.2f}" y="{py - 2:.2f}" font-size="2.5">'
                 f"{escape(f.name)}</text>")

    # the hole table and face controls, then the title block, along the bottom
    ty = H - 20 - 50
    xmin, ymin = -bx / 2, -by / 2
    bb = d.part.shape.val().BoundingBox()
    xmin, ymin = bb.xmin, bb.ymin
    controls = {}
    for c in d.controls:
        controls.setdefault(c.target_name, []).append(c)
    rows = [("FEATURE", "X (BASIC)", "Y (BASIC)", "SIZE", None)]
    for f in d.features():
        size = f.diameter if f.kind == "bore" else f.width
        n, lo, hi = _tol(size)
        sz = ("⌀" if f.kind == "bore" else "") + _f(n) + (f" +{_f(hi - n)}/-{_f(n - lo)}" if hi > lo else "")
        cs = controls.get(f.name, []) or [None]
        for k, c in enumerate(cs):
            first = k == 0
            rows.append((f.name if first else "", _f(f.x.n - xmin * MM) if first else "",
                         _f(f.y.n - ymin * MM) if first else "", sz if first else "", c))
    for face in FACES:
        for c in controls.get(face, []):
            rows.append((f"{face} face", "", "", "", c))
    cols = [0, 30, 50, 70, 105]
    # along the bottom at the left, or at the top right above the title block
    tx = W - 10 - L["table_w"] if side else 14
    ty = 10 + 12 if side else H - 10 - 6 * len(rows) - 12
    o.append('  <g class="hole-table">')
    if side:
        o.append(f'    <line x1="{tx - 4:.2f}" y1="10" x2="{tx - 4:.2f}" y2="{H - 10:.2f}" stroke="black" '
                 'stroke-width="0.25"/>')
    for i, row in enumerate(rows):
        y = ty + 6 * i
        weight = ' font-weight="bold"' if i == 0 else ""
        for cx, cell in zip(cols[:4], row[:4]):
            o.append(f'    <text x="{tx + cx:.2f}" y="{y:.2f}" font-size="2.6"{weight}>{escape(str(cell))}</text>')
        c = row[4]
        if i == 0:
            o.append(f'    <text x="{tx + cols[4]:.2f}" y="{y:.2f}" font-size="2.6" font-weight="bold">CONTROL</text>')
        elif c is None:
            o.append(f'    <text x="{tx + cols[4]:.2f}" y="{y:.2f}" font-size="2.6">general tolerance</text>')
        else:
            o += _frame_svg(tx + cols[4], y - 3.6, c)
    o.append("  </g>")
    o.append(f'  <text x="{tx:.2f}" y="{ty + 6 * len(rows) + 1:.2f}" font-size="2.4">X from datum face '
             f'{_face_letter(d, "left")}, Y from datum face {_face_letter(d, "front")} (the part\'s left and front '
             "faces).</text>")
    a, c = L["scale"]
    general = f"±{_f(d.general)}" if d.general else "as noted"
    title = [("TITLE", d.title or d.name), ("PART", d.name), ("MATERIAL", d.material or "as specified"),
             ("SCALE", f"{a}:{c}"), ("UNITS", "mm"), ("GENERAL TOLERANCE", general),
             ("STANDARD", "ASME Y14.5-2018, third-angle projection"), ("SHEET", L["sheet"])]
    tx0 = W - 10 - 120
    o.append(f'  <g class="title-block"><rect x="{tx0:.2f}" y="{H - 10 - 34:.2f}" width="120" height="34" '
             'fill="none" stroke="black" stroke-width="0.35"/>')
    for i, (k, v) in enumerate(title):
        y = H - 10 - 34 + 4 + 4 * i
        o.append(f'    <text x="{tx0 + 2:.2f}" y="{y:.2f}" font-size="2.4" font-weight="bold">{k}</text>')
        o.append(f'    <text x="{tx0 + 38:.2f}" y="{y:.2f}" font-size="2.6">{escape(v)}</text>')
    o.append("  </g>")
    o.append("</svg>")
    return "\n".join(o) + "\n"


def _frame_svg(x: float, y: float, c: ControlVal) -> list:
    """A feature control frame: one box per compartment (symbol, tolerance and modifier, each datum)."""
    from xml.sax.saxutils import escape

    cells = _frame_cells(c)
    out = [f'    <g class="fcf" data-frame="{escape(c.frame())}">']
    for cell in cells:
        w = max(5.0, 1.7 * len(cell) + 2.4)
        out.append(f'      <rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="5" fill="none" stroke="black" '
                   'stroke-width="0.25"/>')
        out.append(f'      <text x="{x + w / 2:.2f}" y="{y + 3.6:.2f}" font-size="2.8" '
                   f'text-anchor="middle">{escape(cell)}</text>')
        x += w
    out.append("    </g>")
    return out


def _frame_cells(c: ControlVal) -> list:
    """A feature control frame's compartments: the symbol, the tolerance with its modifier, each datum."""
    dia = "⌀" if c.kind == "position" and c.of_size and c.target.kind == "bore" else ""
    mod = {"mmc": " Ⓜ", "lmc": " Ⓛ"}.get(c.at or "", "")
    return [SYMBOL[c.kind], f"{dia}{_f(c.tolerance)}{mod}"] + list(c.datums)


def _face_letter(d: DrawingVal, face: str) -> str:
    for x in d.datums:
        if x.face == face:
            return x.letter
    return "(none)"


# ---------------------------------------------------------------- checker and evaluator

def blueprint_sheets():
    from .blueprint import SHEETS as BS

    return list(BS)


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def lit(key, allowed, what):
        if key in bound and bound[key][0].value.value not in allowed:
            ck.diags.error("TYPE_MISMATCH", f"{key} is {what}", bound[key][0].span)
            return False
        return True

    if fn == "datum":
        if ("face" in bound) == ("feature" in bound):
            ck.diags.error("TYPE_MISMATCH", "a datum is on a face (face: \"bottom\") or a feature (feature: ...), "
                           "one of the two", e.span)
            return T.ERROR
        return T.OpaqueType("Datum") if lit("face", FACES, "one of " + ", ".join(f'"{x}"' for x in FACES)) \
            else T.ERROR
    if fn in ("flatness", "straightness", "perpendicularity", "parallelism", "position"):
        if not lit("face", FACES, "one of " + ", ".join(f'"{x}"' for x in FACES)):
            return T.ERROR
        if not lit("at", ("mmc", "lmc", "rfs"), '"mmc", "lmc" or "rfs"'):
            return T.ERROR
        if "target" in bound:
            arg, t = bound["target"]
            if not isinstance(t, (T.FeatureType, T.TextType)):
                ck.diags.error("TYPE_MISMATCH", f"{fn}: 'target' is a feature (part.features.bore) or a face "
                               '("bottom")', arg.span)
                return T.ERROR
        return T.OpaqueType("Control")
    if fn in ("blueprint", "drawing_set", "assembly_drawing", "wiring_map") and \
            not lit("style", ("white", "blue"), '"white" or "blue"'):
        return T.ERROR
    if fn == "wiring_map":
        if not lit("sheet", tuple(blueprint_sheets()), "one of " + ", ".join(f'"{x}"' for x in blueprint_sheets())):
            return T.ERROR
        return T.OpaqueType("WiringMap")
    if fn == "assembly_drawing":
        if not lit("sheet", tuple(blueprint_sheets()), "one of " + ", ".join(f'"{x}"' for x in blueprint_sheets())):
            return T.ERROR
        return T.OpaqueType("AssemblyDrawing")
    if fn == "blueprint":
        if not lit("sheet", tuple(blueprint_sheets()), "one of " + ", ".join(f'"{x}"' for x in blueprint_sheets())):
            return T.ERROR
        return T.OpaqueType("Blueprint")
    if fn == "drawing_set":
        arg, t = bound["sheets"]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "Blueprint"):
            ck.diags.error("TYPE_MISMATCH", f"std.drawing: 'sheets' must be a list of drw.blueprint(...) values "
                           f"(assembly drawings go in 'assemblies'), found {t}", arg.span)
            return T.ERROR
        if "assemblies" in bound:
            arg, t = bound["assemblies"]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType)
                    and t.elem.kind in ("AssemblyDrawing", "WiringMap")):
                ck.diags.error("TYPE_MISMATCH", f"std.drawing: 'assemblies' must be a list of "
                               f"drw.assembly_drawing(...) or drw.wiring_map(...) values, found {t}", arg.span)
                return T.ERROR
        return T.OpaqueType("DrawingSet")
    if fn == "drawing":
        for key, kind in (("datums", "Datum"), ("controls", "Control")):
            if key in bound:
                t = bound[key][1]
                el = t.elem if isinstance(t, T.ArrayType) else None
                if not (isinstance(t, T.ArrayType) and (not isinstance(el, (T.OpaqueType, T.QType, T.TextType))
                                                        or (isinstance(el, T.OpaqueType) and el.kind == kind))):
                    ck.diags.error("TYPE_MISMATCH", f"std.drawing: '{key}' must be a list of drw."
                                   f"{'datum' if kind == 'Datum' else 'position'}(...) values", bound[key][0].span)
                    return T.ERROR
        return T.OpaqueType("Drawing")
    arg, t = bound["drawing"]
    if not (isinstance(t, T.OpaqueType) and t.kind == "Drawing"):
        ck.diags.error("TYPE_MISMATCH", f"std.drawing: 'drawing' must be a drawing from drw.drawing(...), found {t}",
                       arg.span)
        return T.ERROR
    if fn == "fastener_check" and not lit("mount", ("floating", "fixed"), '"floating" or "fixed"'):
        return T.ERROR
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "datum":
            letter = a["letter"]
            if len(letter) != 1 or not letter.isupper() or letter in "IOQ":
                raise DrawingError(f"datum '{letter}': a datum is one capital letter, not I, O or Q (Y14.5 3.3.2)")
            return DatumVal(letter, a.get("face"), a.get("feature"))
        if fn in ("flatness", "straightness", "perpendicularity", "parallelism", "position"):
            t = a["tolerance"].n
            if t <= 0:
                raise DrawingError(f"{fn}: the tolerance must be positive")
            target = a.get("face") or a.get("feature") or a.get("target")
            return ControlVal(fn, target, t, list(a.get("datums", [])),
                              None if a.get("at") in (None, "rfs") else a.get("at"))
        if fn == "wiring_map":
            from .wiring_map import read_drawn

            name = a["name"]
            if not name or any(ch in name for ch in '/\\:*?"<>| '):
                raise DrawingError(f"'{name}' cannot be a file name: use letters, digits, - and _")
            asm = a["assembly"]
            if not asm.instances:
                raise DrawingError("a wiring map needs the robot's assembly, with parts in it")
            try:
                drawn = read_drawn(a["wiring"])
            except ValueError as err:
                raise DrawingError(str(err)) from None
            if not drawn["paths"]:
                raise DrawingError("a wiring map needs at least one wire")
            return WiringMapVal(asm, drawn, name, a.get("title"), a.get("sheet"), a.get("style"))
        if fn in ("blueprint", "drawing_set", "assembly_drawing"):
            name = a["name"]
            if not name or any(ch in name for ch in '/\\:*?"<>| '):
                raise DrawingError(f"'{name}' cannot be a file name: use letters, digits, - and _")
            if fn == "drawing_set":
                drawings = list(a.get("assemblies", [])) + list(a["sheets"])  # the assemblies first
                if not drawings:
                    raise DrawingError("a drawing set needs at least one drawing")
                names = [b.name for b in drawings]
                if len(set(names)) != len(names):
                    raise DrawingError("each blueprint in a set needs its own name")
                return DrawingSetVal(drawings, name, a.get("title"), a.get("style"))
            if fn == "assembly_drawing":
                asm = a["assembly"]
                if not asm.instances:
                    raise DrawingError("an assembly drawing needs an assembly with parts in it")
                ex = a.get("explode")
                ex = float(ex.n) if ex is not None else 1.0
                if not 0 <= ex <= 10:
                    raise DrawingError(f"explode: {ex:g} times each part's distance from the centre is out of "
                                       "range (0 to 10)")
                return AssemblyDrawingVal(asm, name, a.get("title"), ex, a.get("sheet"), a.get("style"))
            part = a["part"]
            material = a.get("material") or (part.material.name if part.material is not None else None)
            g = a.get("general")
            return BlueprintVal(part, name, a.get("title"), material, g.n if g is not None else None,
                                a.get("sheet"), a.get("style"))
        if fn == "drawing":
            part = a["part"]
            datums, controls = list(a.get("datums", [])), list(a.get("controls", []))
            letters = [x.letter for x in datums]
            if len(set(letters)) != len(letters):
                raise DrawingError("each datum letter is used once on a sheet")
            names = set(part.features) | set(FACES)
            for c in controls:
                if not isinstance(c.target, str) and c.target.name not in part.features:
                    raise DrawingError(f"{c.kind} is on feature {c.target.name}, which is not a feature of this part")
            for x in datums:
                if x.feature is not None and x.feature.name not in names:
                    raise DrawingError(f"datum {x.letter} is on feature {x.feature.name}, which is not on this part")
            name = a["name"]
            if not name or any(ch in name for ch in '/\\:*?"<>| '):
                raise DrawingError(f"'{name}' cannot be a file name: use letters, digits, - and _")
            g = a.get("general")
            return DrawingVal(part, name, a.get("title"), datums, controls, a.get("material"),
                              g.n if g is not None else None)
        d: DrawingVal = a["drawing"]
        if fn == "check":
            ok, lines = check(d)
            st = "pass" if ok else "fail"
            return TestVal(st, "\n".join([f"{d.name}: {st} (ASME Y14.5-2018 rules)"] + ["  " + x for x in lines]))
        f = a["feature"]
        if f.name not in d.part.features:
            raise DrawingError(f"{f.name} is not a feature of the drawing's part")
        st, text = fastener(d, f, a["fastener"].n, a.get("mount", "floating"))
        return TestVal(st, text)
    except DrawingError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
