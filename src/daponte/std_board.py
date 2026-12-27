"""std.board: printed circuit boards that Da Ponte writes (roadmap item 164a). A board is its outline, the parts placed
on it, the nets that join their pads, and the copper tracks, vias and mounting holes; Da Ponte checks it, writes it as a
KiCad board (so it opens in KiCad for anything more), and KiCad turns it into Gerber and drill files for a fab house.

    import std.board as brd;
    export const breakout = brd.board(name: "breakout",
        outline: [[0 mm, 0 mm], [50 mm, 0 mm], [50 mm, 30 mm], [0 mm, 30 mm]],
        nets: [brd.net("VBAT", current: 3 A), brd.net("GND", current: 3 A), brd.net("SIG")],
        parts: [brd.place("J1", brd.terminal(pins: 2), at: [8 mm, 15 mm], nets: ["VBAT", "GND"]),
                brd.place("J2", brd.header(pins: 3), at: [44 mm, 18 mm], nets: ["VBAT", "GND", "SIG"])],
        tracks: [brd.track("VBAT", points: [[8 mm, 15 mm], [44 mm, 15 mm]], width: 2 mm)],
        holes: [brd.hole(at: [3.5 mm, 3.5 mm], diameter: 3.2 mm)]);
    export const rules = brd.check(breakout);   // Da Ponte's own rule check
    export const kicad = brd.drc(breakout);     // KiCad's, when kicad-cli is installed

Coordinates. The board's x runs right and y up (Da Ponte's convention, as in a drawing), in its own frame with the
origin where the outline puts it. A part's `at` places its pad 1 (its footprint's origin) and `rotation` turns it
anticlockwise. KiCad's y points down, so the file has y negated; Gerber files are y-up again, so a pad's Gerber
position is its Da Ponte position.

Footprints. header (2.54 mm pitch, 1 mm drill, 1.7 mm pads; pins down the column, two rows numbered across),
jst_xh (2.5 mm, along x), terminal (5.08 mm screw terminals, 1.3 mm drill), soic (1.27 mm pitch, 1.95 x 0.6 mm pads,
pin 1 top left, numbered down the left and up the right) and chip ("0402" to "1206" resistors and capacitors, IPC-7351
nominal lands as in KiCad's library). footprint(name, pads: [pad(...)]) makes any other. Pad 1 of a through-hole part
is square, as on silkscreen-less boards it is the only way to tell pin 1.

The rule check (check). All copper is shapes with a radius: a round pad is its centre, an oval pad a segment, a
track its centre line, each grown by half its width; a square pad is its polygon. Gaps are exact distances between
those shapes, so they agree with KiCad's. It checks, for every pair of copper items on different nets sharing a
layer, the clearance (0.2 mm by default; 0.25 mm from a hole, and no hole under a part); each track's width against IPC-2221 for its net's current (external
layers: I = 0.048 dT^0.44 A^0.725, A in mil^2, dT the allowed rise, 10 K by default) and against the board's minimum
width (a track may state a smaller current of its own: a branch to a capacitor carries less than the net's
feed); every net's pads joined by its copper; copper and holes inside the outline by the edge clearance (0.3 mm);
part courtyards (pads plus 0.25 mm) not overlapping; and each through-hole pad's annular ring (0.15 mm). Vias carry
current too, but IPC-2221 does not cover their barrels: a high-current net through a via is listed, not checked.

Layers. A board has 2, 4, 6 or 8 copper layers (layers:, default 2): top, in1 ... in6, bottom (KiCad's F.Cu,
In1.Cu ..., B.Cu), with a stackup of the board's copper and FR4 between. A track is on one layer; a through-hole pad,
a hole and a through via are on all of them, and a via given from: and to: (blind or buried) on those between. A track
on an inner layer is sized with IPC-2221's internal k (0.024 rather than 0.048).

Pours. brd.pour(net, layer, outline (the board's), clearance (the board's), thermal (true)) is written as a KiCad zone;
Da Ponte does not fill it, KiCad does (drc runs kicad-cli with --refill-zones, and the Gerbers are plotted with the
zones refilled), and the fill stops at the board edge, so an outline may reach it or run past it. In the rule check a
pour joins the pads and vias of its net on its layer whose centres lie inside its outline, and copper of other nets
is not measured against it (the fill keeps its clearance from them). A cut-off island of fill, or a pad the thermal
spokes cannot reach, only KiCad's check finds.

Sides. place(..., side: "bottom") puts a part on the bottom: turned by its rotation as on the top, then flipped over
(x mirrored), as KiCad flips a footprint. Its surface-mount pads are on the bottom layer, and courtyards only collide
with parts on the same side. In the KiCad file the footprint is on B.Cu at 180 minus its turn, its items' y negated in
the footprint's own frame and their layers moved to the back.

KiCad's check (drc) writes the board and its rules (clearance, minimum width, edge clearance) to a KiCad project and
runs `kicad-cli pcb drc` on it: its errors and unconnected items fail it, and without KiCad the result is unknown,
never pass.
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from pathlib import Path

from . import typesys as T
from . import units

MM = 1e-3
L_ = units.dim(L=1)

for _k in ("BoardNet", "Footprint", "Pad", "Placement", "Track", "Via", "BoardHole", "Pour"):
    T.OPAQUE_MEMBERS[_k] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["Board"] = {"report": T.TEXT, "area": T.QType(units.dim(L=2)), "width": T.QType(L_),
                             "height": T.QType(L_)}
T.NAMEABLE_OPAQUE.update({"BoardNet", "Footprint", "Pad", "Placement", "Track", "Via", "BoardHole", "Pour", "Board"})

# KiCad's chip lands (R_xxxx_Metric): pad centre from the middle, pad width (x) and height (y), in mm
CHIPS = {"0402": (0.485, 0.59, 0.64), "0603": (0.825, 0.8, 0.95), "0805": (0.9125, 1.025, 1.4),
         "1206": (1.4625, 1.125, 1.75)}
SHAPES = ("rect", "circle", "oval")
LAYER_COUNTS = (2, 4, 6, 8)
LAYER_NAMES = ("top", "bottom", "in1", "in2", "in3", "in4", "in5", "in6")  # the most an 8-layer board has
SIDES = ("top", "bottom")


def stack(n: int) -> list:
    """The copper layers of an n-layer board, top to bottom: top, in1, in2, ..., bottom."""
    return ["top"] + [f"in{k}" for k in range(1, n - 1)] + ["bottom"]


def kicad_layer(name: str) -> str:
    return "F.Cu" if name == "top" else "B.Cu" if name == "bottom" else f"In{name[2:]}.Cu"

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "net": (("name", "text", True), ("current", "current", False)),
    "pad": (("name", "text", True), ("at", "length2", True), ("size", "length2", True),
            ("shape", "text_literal", False), ("drill", "length", False)),
    "footprint": (("name", "text", True), ("pads", "any", True)),
    "header": (("pins", "count", True), ("rows", "count", False), ("pitch", "length", False)),
    "jst_xh": (("pins", "count", True),),
    "terminal": (("pins", "count", True), ("pitch", "length", False)),
    "soic": (("pins", "count", True),),
    "chip": (("size", "text_literal", True),),
    "place": (("ref", "text", True), ("footprint", "any", True), ("at", "length2", True),
              ("rotation", "angle", False), ("nets", "textlist", False), ("side", "text_literal", False)),
    "track": (("net", "text", True), ("points", "points2", False), ("width", "length", True),
              ("layer", "text_literal", False), ("current", "current", False), ("from", "text", False),
              ("to", "text", False), ("via", "points2", False)),
    "via": (("net", "text", True), ("at", "length2", True), ("diameter", "length", False),
            ("drill", "length", False), ("from", "text_literal", False), ("to", "text_literal", False)),
    "pour": (("net", "text", True), ("layer", "text_literal", True), ("outline", "points2", False),
             ("clearance", "length", False), ("thermal", "bool", False)),
    "hole": (("at", "length2", True), ("diameter", "length", True)),
    "at": (("ref", "text", True), ("at", "length2", True), ("rotation", "angle", False), ("side", "text_literal", False)),
    "board": (("name", "text_literal", True), ("outline", "points2", True), ("parts", "any", False),
              ("schematic", "any", False), ("places", "any", False),
              ("nets", "any", False), ("tracks", "any", False), ("vias", "any", False), ("holes", "any", False),
              ("thickness", "length", False), ("copper", "length", False), ("clearance", "length", False),
              ("edge_clearance", "length", False), ("hole_clearance", "length", False),
              ("min_width", "length", False), ("temp_rise", "any", False), ("layers", "count", False),
              ("pours", "any", False)),
    "check": (("board", "any", True),),
    "drc": (("board", "any", True),),
}


class BoardError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = "BOARD_INVALID", help


# ---------------------------------------------------------------- values

class _Simple:
    KEY: tuple = ()

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_key(self):
        return (type(self).__name__,) + tuple(_key(getattr(self, k)) for k in self.KEY)


def _key(v):
    if isinstance(v, (list, tuple)):
        return tuple(_key(x) for x in v)
    if hasattr(v, "daponte_key"):
        return v.daponte_key()
    return v


class NetVal(_Simple):
    KEY = ("name", "current")

    def __init__(self, name, current):
        self.name, self.current = name, current

    def daponte_fmt(self):
        return f"Net({self.name}" + (f", {self.current:g} A)" if self.current else ")")


class PadVal(_Simple):
    KEY = ("name", "x", "y", "w", "h", "shape", "drill", "rot")

    def __init__(self, name, x, y, w, h, shape, drill, rot=0.0):
        self.name, self.x, self.y, self.w, self.h, self.shape, self.drill = name, x, y, w, h, shape, drill
        self.rot = rot  # radians, the pad's own turn within its footprint

    def daponte_fmt(self):
        return (f"Pad({self.name}: {self.shape} {self.w / MM:g} x {self.h / MM:g} mm"
                + (f", {self.drill / MM:g} mm drill)" if self.drill else ", surface mount)"))


class FootprintVal(_Simple):
    KEY = ("name", "pads")

    def __init__(self, name, pads, kicad=None, crtyd=None):
        self.name, self.pads = name, pads
        self.kicad = kicad    # "Library:Name" of a real KiCad footprint, embedded as it is
        self.crtyd = crtyd    # its own courtyard (local rectangle), when it draws one

    def courtyard(self):
        """The local rectangle around the pads, 0.25 mm out (IPC-7351 nominal), or the footprint's own."""
        if self.crtyd is not None:
            return self.crtyd
        xs = [x for p in self.pads for x in (p.x - p.w / 2, p.x + p.w / 2)]
        ys = [y for p in self.pads for y in (p.y - p.h / 2, p.y + p.h / 2)]
        return min(xs) - 0.25 * MM, min(ys) - 0.25 * MM, max(xs) + 0.25 * MM, max(ys) + 0.25 * MM

    def daponte_fmt(self):
        kind = "through-hole" if any(p.drill for p in self.pads) else "surface mount"
        return f"Footprint({self.name}: {len(self.pads)} pads, {kind})"


class PlacementVal(_Simple):
    KEY = ("ref", "fp", "x", "y", "rot", "nets", "side")

    def __init__(self, ref, fp, x, y, rot, nets, side="top"):
        self.ref, self.fp, self.x, self.y, self.rot, self.nets, self.side = ref, fp, x, y, rot, nets, side
        self.symbol, self.value, self.pad_nets = None, fp.name, {}  # from a schematic: its symbol, value, nets

    @property
    def mirror(self) -> float:
        """-1 for a part on the bottom: turned as on the top, then flipped over (its x mirrored), as KiCad flips it."""
        return -1.0 if self.side == "bottom" else 1.0

    def to_board(self, lx, ly):
        c, s = math.cos(self.rot), math.sin(self.rot)
        if self.side == "bottom":
            return self.x - (c * lx - s * ly), self.y + s * lx + c * ly
        return self.x + c * lx - s * ly, self.y + s * lx + c * ly

    def daponte_fmt(self):
        return (f"Placement({self.ref}: {self.fp.name} at ({self.x / MM:g}, {self.y / MM:g}) mm"
                + (f", turned {math.degrees(self.rot):g} deg" if self.rot else "")
                + (", on the bottom)" if self.side == "bottom" else ")"))


class TrackVal(_Simple):
    KEY = ("net", "points", "width", "layer", "current")

    def __init__(self, net, points, width, layer, current=None):
        self.net, self.points, self.width, self.layer, self.current = net, points, width, layer, current
        self.ends = (None, None)  # from a pad to a pad ("J1.1", "U1.3"): resolved on the board

    def length(self):
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))

    def daponte_fmt(self):
        on = f"the {self.layer}" if self.layer in SIDES else self.layer
        return f"Track({self.net}, {self.width / MM:g} mm wide, {self.length() / MM:.4g} mm long on {on})"


class ViaVal(_Simple):
    KEY = ("net", "x", "y", "d", "drill", "start", "end")

    def __init__(self, net, x, y, d, drill, start="top", end="bottom"):
        self.net, self.x, self.y, self.d, self.drill = net, x, y, d, drill
        self.start, self.end = start, end  # the layers it joins: top to bottom, or a blind or buried span

    @property
    def through(self) -> bool:
        return (self.start, self.end) in (("top", "bottom"), ("bottom", "top"))

    def layers(self, n: int) -> list:
        """The copper layers it passes through on an n-layer board, in stack order."""
        st = stack(n)
        i, j = sorted((st.index(self.start), st.index(self.end)))
        return st[i:j + 1]

    def daponte_fmt(self):
        span = "" if self.through else f", {self.start} to {self.end}"
        return f"Via({self.net} at ({self.x / MM:g}, {self.y / MM:g}) mm, {self.d / MM:g}/{self.drill / MM:g} mm{span})"


class PourVal(_Simple):
    KEY = ("net", "layer", "outline", "clearance", "thermal")

    def __init__(self, net, layer, outline, clearance, thermal):
        self.net, self.layer, self.thermal = net, layer, thermal
        self.outline, self.clearance = outline, clearance  # None: the board's outline, the board's clearance

    def daponte_fmt(self):
        on = f"the {self.layer}" if self.layer in SIDES else self.layer
        return f"Pour({self.net} on {on}" + ("" if self.thermal else ", pads joined solid") + ")"


class HoleVal(_Simple):
    KEY = ("x", "y", "d")

    def __init__(self, x, y, d):
        self.x, self.y, self.d = x, y, d

    def daponte_fmt(self):
        return f"Hole({self.d / MM:g} mm at ({self.x / MM:g}, {self.y / MM:g}) mm)"


class BoardVal(_Simple):
    KEY = ("name", "outline", "parts", "nets", "tracks", "vias", "holes", "thickness", "copper", "clearance",
           "edge", "hole_clearance", "min_width", "rise", "layers", "pours")

    def __init__(self, **kw):
        self.schematic, self.layers, self.pours = None, 2, []
        for k, v in kw.items():
            setattr(self, k, v)

    @property
    def net_names(self):
        return [n.name for n in self.nets]

    def area(self):
        pts = self.outline
        return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2

    def extent(self):
        xs, ys = [p[0] for p in self.outline], [p[1] for p in self.outline]
        return max(xs) - min(xs), max(ys) - min(ys)

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "area":
            return Q(self.area(), units.dim(L=2))
        if name in ("width", "height"):
            return Q(self.extent()[name == "height"], L_)
        return super().daponte_member(name)

    def daponte_fmt(self):
        w, h = self.extent()
        layers = f", {self.layers} layers" if self.layers != 2 else ""
        pours = f", {len(self.pours)} pour{'s' if len(self.pours) != 1 else ''}" if self.pours else ""
        return (f"Board({self.name}: {w / MM:g} x {h / MM:g} mm{layers}, {len(self.parts)} parts, {len(self.nets)} nets, "
                f"{len(self.tracks)} tracks, {len(self.vias)} vias, {len(self.holes)} holes{pours})")


# ---------------------------------------------------------------- footprints

def _through(name, x, y, size, drill, square):
    return PadVal(name, x, y, size, size, "rect" if square else "circle", drill)


def header(pins: int, rows: int = 1, pitch: float = 2.54 * MM) -> FootprintVal:
    pads = []
    for k in range(pins):
        col, row = (k % rows, k // rows)
        pads.append(_through(str(k + 1), col * pitch, -row * pitch, 1.7 * MM, 1.0 * MM, k == 0))
    return FootprintVal(f"PinHeader_{rows}x{pins // rows}_P{pitch / MM:g}mm", pads)


def jst_xh(pins: int) -> FootprintVal:
    pads = [PadVal(str(k + 1), k * 2.5 * MM, 0.0, 1.7 * MM, 2.0 * MM, "rect" if k == 0 else "oval", 0.95 * MM)
            for k in range(pins)]
    return FootprintVal(f"JST_XH_B{pins}B-XH-A_1x{pins:02d}_P2.50mm", pads)


def terminal(pins: int, pitch: float = 5.08 * MM) -> FootprintVal:
    pads = [_through(str(k + 1), k * pitch, 0.0, 2.6 * MM, 1.3 * MM, k == 0) for k in range(pins)]
    return FootprintVal(f"TerminalBlock_1x{pins:02d}_P{pitch / MM:g}mm", pads)


def soic(pins: int) -> FootprintVal:
    half = pins // 2
    top = (half - 1) / 2 * 1.27 * MM
    pads = []
    for k in range(half):
        pads.append(PadVal(str(k + 1), -2.475 * MM, top - k * 1.27 * MM, 1.95 * MM, 0.6 * MM, "rect", None))
    for k in range(half):
        pads.append(PadVal(str(half + k + 1), 2.475 * MM, -top + k * 1.27 * MM, 1.95 * MM, 0.6 * MM, "rect", None))
    return FootprintVal(f"SOIC-{pins}_3.9x{half * 1.27:.3g}mm_P1.27mm", pads)


def chip(size: str) -> FootprintVal:
    c, w, h = CHIPS[size]
    return FootprintVal(f"Chip_{size}", [PadVal("1", -c * MM, 0.0, w * MM, h * MM, "rect", None),
                                          PadVal("2", c * MM, 0.0, w * MM, h * MM, "rect", None)])


# ---------------------------------------------------------------- geometry

def _pt_seg(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _seg_seg(a, b, c, d):
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and 0 not in (d1, d2, d3, d4):
        return 0.0
    return min(_pt_seg(a, c, d), _pt_seg(b, c, d), _pt_seg(c, a, b), _pt_seg(d, a, b))


def _inside(p, poly):
    x, y = p
    inside = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


class Cu:
    """A piece of copper (or a hole): segments (a point is a segment of no length) or a polygon, grown by r."""

    def __init__(self, what, net, layers, segs, r=0.0, poly=None, centre=None):
        self.what, self.net, self.layers, self.segs, self.r, self.poly = what, net, layers, segs, r, poly
        self.centre = centre  # a pad's or a via's centre (what a pour joins); None for a track

    def points(self):
        return [p for s in self.segs for p in s]


def gap(A: Cu, B: Cu) -> float:
    """The clearance between two shapes: negative when they overlap."""
    if (A.poly and any(_inside(p, A.poly) for p in B.points())) or \
            (B.poly and any(_inside(p, B.poly) for p in A.points())):
        return -(A.r + B.r) - 1e-9  # one inside the other: they overlap
    d = min(_seg_seg(a, b, c, e) for a, b in A.segs for c, e in B.segs)
    return d - A.r - B.r


def _pad_shape(pl: PlacementVal, p: PadVal, net, layers_n: int = 2):
    cx, cy = pl.to_board(p.x, p.y)
    c, s = math.cos(pl.rot + p.rot), math.sin(pl.rot + p.rot)
    m = pl.mirror  # a part on the bottom is flipped over: each offset's x mirrored
    # a through-hole pad is on every copper layer; a surface-mount pad on its part's side
    layers = frozenset(stack(layers_n)) if p.drill else frozenset((pl.side,))
    what = f"{pl.ref} pad {p.name}"
    if p.shape == "circle":
        return Cu(what, net, layers, [((cx, cy), (cx, cy))], p.w / 2, centre=(cx, cy))
    if p.shape == "oval":
        along = (p.w - p.h) / 2 if p.w >= p.h else (p.h - p.w) / 2
        ux, uy = (c, s) if p.w >= p.h else (-s, c)
        ux = -ux if m < 0 else ux
        a, b = (cx - ux * along, cy - uy * along), (cx + ux * along, cy + uy * along)
        return Cu(what, net, layers, [(a, b)], min(p.w, p.h) / 2, centre=(cx, cy))
    box = ((-p.w / 2, -p.h / 2), (p.w / 2, -p.h / 2), (p.w / 2, p.h / 2), (-p.w / 2, p.h / 2))
    if m < 0:
        corners = [(cx - (c * x - s * y), cy + s * x + c * y) for x, y in box]
    else:
        corners = [(cx + c * x - s * y, cy + s * x + c * y) for x, y in box]
    return Cu(what, net, layers, list(zip(corners, corners[1:] + corners[:1])), 0.0, corners, centre=(cx, cy))


def copper(b: BoardVal) -> list:
    out = []
    for pl in b.parts:
        for k, p in enumerate(pl.fp.pads):
            out.append(_pad_shape(pl, p, pl.nets[k] or None, b.layers))
    for t in b.tracks:
        for k, (a, c) in enumerate(zip(t.points, t.points[1:])):
            out.append(Cu(f"track {t.net} ({k + 1})", t.net, frozenset((t.layer,)), [(a, c)], t.width / 2))
    for v in b.vias:
        out.append(Cu(f"via {v.net} at ({v.x / MM:g}, {v.y / MM:g}) mm", v.net, frozenset(v.layers(b.layers)),
                      [((v.x, v.y), (v.x, v.y))], v.d / 2, centre=(v.x, v.y)))
    return out


def holes(b: BoardVal) -> list:
    return [Cu(f"hole at ({h.x / MM:g}, {h.y / MM:g}) mm", None, frozenset(stack(b.layers)),
               [((h.x, h.y), (h.x, h.y))], h.d / 2) for h in b.holes]


def courtyard(pl: PlacementVal) -> Cu:
    x0, y0, x1, y1 = pl.fp.courtyard()
    pts = [pl.to_board(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    return Cu(f"{pl.ref}'s courtyard", None, frozenset((pl.side,)), list(zip(pts, pts[1:] + pts[:1])), 0.0, pts)


# ---------------------------------------------------------------- the rule check

def ipc_width(current: float, copper_t: float, rise: float, internal: bool = False) -> float:
    from .electronics import width_for_current
    return width_for_current(current, copper_t, rise, internal=internal) if current > 0 else 0.0


def check(b: BoardVal):
    """(ok, lines): Da Ponte's own rule check."""
    lines, ok = [], True
    cu = copper(b)
    hs = holes(b)
    # clearance between nets
    worst = []
    items = cu + hs
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            A, B = items[i], items[j]
            if A.net is not None and A.net == B.net:
                continue
            if A.net is None and B.net is None:
                continue  # two holes
            if not (A.layers & B.layers):
                continue
            g = gap(A, B)
            need = b.hole_clearance if j >= len(cu) else b.clearance  # an unused pad is copper like any other
            if g < need - 1e-9:
                worst.append((g, A.what, B.what, A.net, B.net, need))
    worst.sort()
    if worst:
        ok = False
        for g, a, c, na, nb, need in worst[:8]:
            kind = "short" if g < 0 else f"{g / MM:.4g} mm apart"
            lines.append(f"✗ {a} ({na or 'no net'}) and {c} ({nb or 'no net'}): {kind}, at least {need / MM:g} mm")
        if len(worst) > 8:
            lines.append(f"✗ ... and {len(worst) - 8} more clearance violations")
    else:
        lines.append(f"✓ clearance: every pair of nets at least {b.clearance / MM:g} mm apart, copper at least "
                     f"{b.hole_clearance / MM:g} mm from holes")
    # widths
    cur = {n.name: n.current for n in b.nets}
    for name in b.net_names:
        ts = [t for t in b.tracks if t.net == name]
        if not ts:
            continue
        def need(t, name=name):
            i = cur[name] if t.current is None else t.current
            return max(ipc_width(i, b.copper, b.rise, t.layer not in SIDES), b.min_width), i

        t = min(ts, key=lambda t: t.width - need(t)[0])  # the track with the least margin speaks for the net
        w, i = need(t)
        good = t.width >= w - 1e-12
        ok = ok and good
        if i:
            why = f"IPC-2221 for {i:g} A at {b.rise:g} K rise in {b.copper / 1e-6:g} um copper"
            if t.layer not in SIDES:
                why += " on an inner layer"
            if t.current is not None:
                why += ", the current given for this track"
        else:
            why = "the board's minimum"
        lines.append(f"{'✓' if good else '✗'} {name}: {t.width / MM:g} mm track{'' if good else ' too narrow'}, "
                     f"needs {w / MM:.3g} mm ({why})")
    for v in b.vias:
        # a via carries what the tracks it joins carry, at most
        at = Cu("", v.net, frozenset(("top", "bottom")), [((v.x, v.y), (v.x, v.y))], v.d / 2)
        touching = [t for t in b.tracks if t.net == v.net and any(
            gap(at, Cu("", t.net, frozenset((t.layer,)), [(a, c)], t.width / 2)) <= 1e-9
            for a, c in zip(t.points, t.points[1:]))]
        i = max([cur[v.net] if t.current is None else t.current for t in touching] or [cur.get(v.net, 0.0)])
        if i > 1.0:
            lines.append(f"- a via on {v.net} carries up to {i:g} A: IPC-2221 does not size via barrels; use "
                         "several, or check the fab's rating")
    # connectivity
    parent = list(range(len(cu)))
    jumpers = {pl.ref for pl in b.parts if getattr(pl.fp, "jumpers", False)}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(cu)):
        for j in range(i + 1, len(cu)):
            A, B = cu[i], cu[j]
            if A.net is not None and A.net == B.net and A.layers & B.layers and gap(A, B) <= 1e-9:
                parent[find(i)] = find(j)
            elif A.net is not None and A.net == B.net and " pad " in A.what and A.what == B.what                     and A.what.split(" pad ")[0] in jumpers:
                parent[find(i)] = find(j)  # pads of one number its footprint declares joined inside the part
    # a pour joins the pads and vias of its net on its layer whose centres it covers (as KiCad will fill it)
    poured = []
    for pour in b.pours:
        members = [i for i, c in enumerate(cu) if c.net == pour.net and c.centre is not None
                   and pour.layer in c.layers and _inside(c.centre, pour.outline)]
        for i in members[1:]:
            parent[find(i)] = find(members[0])
        on = f"the {pour.layer}" if pour.layer in SIDES else pour.layer
        poured.append(f"- the {pour.net} pour on {on} joins the {len(members)} pads and vias of {pour.net} inside it. "
                      "KiCad fills it; only brd.drc finds a pad the fill cannot reach")
    for name in b.net_names:
        pads = [i for i, c in enumerate(cu) if c.net == name and " pad " in c.what]
        groups: dict = {}
        for i in pads:
            groups.setdefault(find(i), []).append(cu[i].what)
        if len(groups) > 1:
            ok = False
            parts = sorted(groups.values(), key=len, reverse=True)
            lines.append(f"✗ {name} is not routed: {', '.join(parts[0])} is not joined to "
                         f"{', '.join(w for g in parts[1:] for w in g)}")
    if all(len({find(i) for i, c in enumerate(cu) if c.net == n and " pad " in c.what}) <= 1 for n in b.net_names):
        lines.append(f"✓ every net's pads are joined ({len(b.nets)} nets)")
    lines += poured
    # the outline
    edges = [(a, c) for a, c in zip(b.outline, b.outline[1:] + b.outline[:1])]
    edge = Cu("the board edge", None, frozenset(("top", "bottom")), edges)
    bad = []
    for c in cu + hs:
        inside = _inside(c.segs[0][0], b.outline)
        g = gap(Cu("", None, c.layers, c.segs, c.r), edge)
        if not inside or g < b.edge - 1e-9:
            bad.append(f"{c.what} is " + ("outside the board" if not inside else f"{g / MM:.3g} mm from the edge"))
    if bad:
        ok = False
        lines += [f"✗ {x} (at least {b.edge / MM:g} mm)" for x in bad[:6]]
    else:
        lines.append(f"✓ all copper and holes at least {b.edge / MM:g} mm inside the edge")
    # courtyards
    cys = [courtyard(pl) for pl in b.parts]
    clash = [(cys[i].what, cys[j].what) for i in range(len(cys)) for j in range(i + 1, len(cys))
             if cys[i].layers & cys[j].layers and (gap(cys[i], cys[j]) < 0 or _seg_overlap(cys[i], cys[j]))]
    clash += [(h.what, cy.what) for h in hs for cy in cys if gap(h, cy) < 0]
    if clash:
        ok = False
        lines += [f"✗ {a.split(chr(39))[0]} and {c.split(chr(39))[0]} overlap (courtyards: pads plus 0.25 mm)"
                  for a, c in clash]
    else:
        lines.append("✓ no parts overlap, and no hole is under a part")
    # annular rings
    rings = [(pl.ref, p.name, (min(p.w, p.h) - p.drill) / 2) for pl in b.parts for p in pl.fp.pads if p.drill]
    rings += [(f"via {v.net}", "", (v.d - v.drill) / 2) for v in b.vias]
    thin = [r for r in rings if r[2] < 0.15 * MM - 1e-12]
    if thin:
        ok = False
        lines += [f"✗ {r} {n} annular ring {w / MM:.3g} mm (at least 0.15 mm)".replace("  ", " ") for r, n, w in thin]
    elif rings:
        lines.append(f"✓ annular rings at least 0.15 mm (narrowest {min(r[2] for r in rings) / MM:.3g} mm)")
    return ok, lines


def _seg_overlap(A: Cu, B: Cu) -> bool:
    return min(_seg_seg(a, b, c, d) for a, b in A.segs for c, d in B.segs) == 0.0


# ---------------------------------------------------------------- KiCad files

def _n(x: float) -> str:
    return f"{x / MM:.6f}".rstrip("0").rstrip(".") or "0"


def _xy(x, y) -> str:
    return f"{_n(x)} {_n(-y)}"  # KiCad's y points down


def _local(pl, x, y) -> str:
    """A point of a placed footprint in the file's footprint frame: KiCad keeps a flipped footprint's items flipped
    (their y negated), so on the bottom a point is written as it is in Da Ponte's y-up frame."""
    return _xy(x, y) if pl.side == "top" else _xy(x, -y)


def _deg(a: float) -> float:
    """An angle in degrees in KiCad's range, above -180 and up to 180."""
    return a - 360.0 * math.ceil((a - 180.0) / 360.0)


def _fp_angle(pl) -> float:
    """The angle KiCad writes for a placed footprint: its turn on the top; flipped to the bottom, KiCad's flip makes
    it 180 minus the turn."""
    rot = math.degrees(pl.rot)
    return rot if pl.side == "top" else _deg(180.0 - rot)


def _layer_table(n: int) -> list:
    inner = "".join(f' ({k} "In{k}.Cu" signal)' for k in range(1, n - 1))
    return [f'  (layers (0 "F.Cu" signal){inner} (31 "B.Cu" signal) (34 "B.Paste" user) (35 "F.Paste" user)',
            '          (36 "B.SilkS" user) (37 "F.SilkS" user) (38 "B.Mask" user) (39 "F.Mask" user)',
            '          (44 "Edge.Cuts" user) (45 "Margin" user) (46 "B.CrtYd" user) (47 "F.CrtYd" user)',
            '          (48 "B.Fab" user) (49 "F.Fab" user))']


MASK = 0.01 * MM  # solder mask thickness in the stackup


def _setup(b) -> list:
    """The board's setup; with more than two layers, its stackup: copper layers of the board's copper weight with
    FR4 between them (prepreg and core in turn), together as thick as the board."""
    if b.layers == 2:
        return ["  (setup (pad_to_mask_clearance 0))"]
    gap = (b.thickness - b.layers * b.copper - 2 * MASK) / (b.layers - 1)
    o = ["  (setup", "    (stackup", '      (layer "F.SilkS" (type "Top Silk Screen"))',
         '      (layer "F.Paste" (type "Top Solder Paste"))',
         f'      (layer "F.Mask" (type "Top Solder Mask") (thickness {_n(MASK)}))']
    for k, name in enumerate(stack(b.layers)):
        o.append(f'      (layer "{kicad_layer(name)}" (type "copper") (thickness {_n(b.copper)}))')
        if k < b.layers - 1:
            kind = "prepreg" if k % 2 == 0 else "core"
            o.append(f'      (layer "dielectric {k + 1}" (type "{kind}") (thickness {_n(gap)}) (material "FR4") '
                     '(epsilon_r 4.5) (loss_tangent 0.02))')
    o += [f'      (layer "B.Mask" (type "Bottom Solder Mask") (thickness {_n(MASK)}))',
          '      (layer "B.Paste" (type "Bottom Solder Paste"))', '      (layer "B.SilkS" (type "Bottom Silk Screen"))',
          '      (copper_finish "None")', "      (dielectric_constraints no))", "    (pad_to_mask_clearance 0))"]
    return o


def kicad_pcb(b: BoardVal, names: dict | None = None) -> str:
    """The board as KiCad's file. `names` (from KiCad's netlist of the schematic) gives each net KiCad's own name
    and each unused pad its "unconnected" net, so the board matches the schematic exactly."""
    names = names or {}
    pad_net = names.get("pads", {})
    rename = names.get("nets", {})
    all_names = list(dict.fromkeys([rename.get(n, n) for n in b.net_names] + sorted(set(pad_net.values()))))
    nets = {name: k + 1 for k, name in enumerate(all_names)}
    for n in b.net_names:
        nets.setdefault(n, nets[rename.get(n, n)])
    o = ['(kicad_pcb (version 20240108) (generator "daponte") (generator_version "1")',
         f"  (general (thickness {_n(b.thickness)}))",
         '  (paper "A4")'] + _layer_table(b.layers) + _setup(b) + ['  (net 0 "")']
    o += [f'  (net {nets[name]} "{name}")' for name in all_names]  # each net once, by KiCad's name
    pts = " ".join(f"(xy {_xy(x, y)})" for x, y in b.outline)
    o.append(f'  (gr_poly (pts {pts}) (stroke (width 0.05) (type solid)) (fill none) (layer "Edge.Cuts"))')
    font = "(effects (font (size 1 1) (thickness 0.15)))"
    for pl in b.parts:
        rot = _fp_angle(pl)
        if pl.fp.kicad:
            o.append("  " + _real_footprint(b, pl, nets, pad_net, rename))
            continue
        x0, y0, x1, y1 = pl.fp.courtyard()
        f = "F" if pl.side == "top" else "B"
        text = font if pl.side == "top" else font[:-1] + " (justify mirror))"  # text on the bottom reads mirrored
        o.append(f'  (footprint "{pl.fp.name}" (layer "{f}.Cu") (at {_xy(pl.x, pl.y)} {rot:g})')
        o.append(f'    (property "Reference" "{pl.ref}" (at {_local(pl, 0, y1 + 1.0 * MM)} {rot:g}) (layer "{f}.SilkS") '
                 f'{text})')
        o.append(f'    (property "Value" "{pl.fp.name}" (at {_local(pl, 0, y0 - 1.0 * MM)} {rot:g}) (layer "{f}.Fab") '
                 f'{text})')
        o.append(f'    (fp_rect (start {_local(pl, x0, y0)}) (end {_local(pl, x1, y1)}) (stroke (width 0.05) '
                 f'(type solid)) (fill none) (layer "{f}.CrtYd"))')
        for k, p in enumerate(pl.fp.pads):
            net = pl.nets[k]
            kind = "thru_hole" if p.drill else "smd"
            layers = '"*.Cu" "*.Mask"' if p.drill else f'"{f}.Cu" "{f}.Paste" "{f}.Mask"'
            drill = f" (drill {_n(p.drill)})" if p.drill else ""
            netp = f' (net {nets[net]} "{net}")' if net else ""
            o.append(f'    (pad "{p.name}" {kind} {p.shape} (at {_local(pl, p.x, p.y)} {rot:g}) '
                     f"(size {_n(p.w)} {_n(p.h)}){drill} (layers {layers}){netp})")
        o.append("  )")
    for k, h in enumerate(b.holes):
        o.append(f'  (footprint "MountingHole_{_n(h.d)}mm" (layer "F.Cu") (at {_xy(h.x, h.y)})')
        o.append(f'    (property "Reference" "H{k + 1}" (at 0 {_n(-h.d / 2 - 1.5 * MM)}) (layer "F.Fab") {font})')
        o.append(f'    (property "Value" "MountingHole_{_n(h.d)}mm" (at 0 {_n(h.d / 2 + 1.5 * MM)}) (layer "F.Fab") '
                 f'(hide yes) {font})')
        # a hole is the board's, not the schematic's: no part to buy or place, and KiCad's schematic parity
        # check must not look for it there
        o.append("    (attr exclude_from_pos_files exclude_from_bom board_only)")
        o.append(f'    (fp_circle (center 0 0) (end {_n(h.d / 2 + 0.25 * MM)} 0) (stroke (width 0.05) (type solid)) '
                 '(fill none) (layer "F.CrtYd"))')
        o.append(f'    (pad "" np_thru_hole circle (at 0 0) (size {_n(h.d)} {_n(h.d)}) (drill {_n(h.d)}) '
                 '(layers "*.Cu" "*.Mask"))')
        o.append("  )")
    for t in b.tracks:
        layer = kicad_layer(t.layer)
        for a, c in zip(t.points, t.points[1:]):
            o.append(f'  (segment (start {_xy(*a)}) (end {_xy(*c)}) (width {_n(t.width)}) (layer "{layer}") '
                     f"(net {nets[rename.get(t.net, t.net)]}))")
    for v in b.vias:
        span = v.layers(b.layers)
        kind = "" if v.through else "blind "  # KiCad's word for a blind or a buried via
        o.append(f'  (via {kind}(at {_xy(v.x, v.y)}) (size {_n(v.d)}) (drill {_n(v.drill)}) '
                 f'(layers "{kicad_layer(span[0])}" "{kicad_layer(span[-1])}") (net {nets[rename.get(v.net, v.net)]}))')
    for z in b.pours:
        name = rename.get(z.net, z.net)
        pts = " ".join(f"(xy {_xy(x, y)})" for x, y in z.outline)
        joined = "" if z.thermal else "yes "  # thermal reliefs, or pads joined solid
        bridge = max(0.5 * MM, b.min_width)
        o.append(f'  (zone (net {nets[name]}) (net_name "{name}") (layer "{kicad_layer(z.layer)}") (hatch edge 0.5)')
        o.append(f"    (connect_pads {joined}(clearance {_n(z.clearance)}))")
        o.append(f"    (min_thickness {_n(b.min_width)}) (filled_areas_thickness no)")
        o.append(f"    (fill (thermal_gap {_n(max(0.5 * MM, z.clearance))}) (thermal_bridge_width {_n(bridge)}))")
        o.append(f"    (polygon (pts {pts})))")
    o.append(")")
    return "\n".join(o) + "\n"


def _turned(at: list, rot: float, flipped: bool = False) -> list:
    """A footprint item's (at x y [angle] [unlocked]) turned by the footprint's rotation (on a flipped footprint, the
    footprint's angle less the item's own, as KiCad's flip leaves it). The angle is optional, and KiCad may follow it
    (or the coordinates) with flags such as `unlocked`, which are kept as they are."""
    rest = list(at[3:])
    angle = 0.0
    if rest:
        try:
            angle = float(rest[0])
            rest = rest[1:]
        except (TypeError, ValueError):
            pass  # no angle: the first word is a flag
    return ["at", at[1], at[2], f"{rot - angle if flipped else angle + rot:g}", *rest]


def _other_side(name: str) -> str:
    return "B." + name[2:] if name.startswith("F.") else "F." + name[2:] if name.startswith("B.") else name


def _negated(word: str) -> str:
    """A number as KiCad wrote it, negated without rewriting it (0 stays 0)."""
    if float(word) == 0:
        return word
    return word[1:] if word.startswith("-") else "-" + word


POINTS = ("at", "start", "end", "center", "mid", "xy", "offset")


def _flipped(x):
    """A footprint item flipped to the bottom as KiCad flips it: every point's y negated (the footprint's own frame),
    each front layer the back one and back the front, and its texts mirrored. A 3D model stays as it is: KiCad
    turns it over with the footprint."""
    from . import kicad_lib as K

    if not isinstance(x, list) or not x or x[0] == "model":
        return x
    x = [_flipped(c) for c in x]
    if x[0] in POINTS and len(x) > 2:
        x[2] = _negated(str(x[2]))
    elif x[0] == "layer" and len(x) > 1:
        x[1] = K.Str(_other_side(str(x[1])))
    elif x[0] == "layers":
        x = [x[0]] + [K.Str(_other_side(str(c))) for c in x[1:]]
    elif x[0] == "effects":
        j = K.kid(x, "justify")
        if j is None:
            x.append(["justify", "mirror"])
        elif "mirror" in j[1:]:
            x[x.index(j)] = [w for w in j if w != "mirror"]
        else:
            x[x.index(j)] = j + ["mirror"]
    return x


def _modern(k: list) -> list:
    """A footprint item from an older KiCad file (version 6 and before) in the form this board's version reads:
    (fp_text reference|value ...) becomes the Reference or Value property, a bare `hide` becomes (hide yes), and
    every (tstamp ...) inside it a (uuid ...)."""
    from . import kicad_lib as K

    def walk(x):
        if not isinstance(x, list):
            return x
        x = [walk(c) for c in x]
        if x and x[0] == "tstamp":
            x[0] = "uuid"
        return x

    k = walk(k)
    if k[0] == "fp_text" and str(k[1]) in ("reference", "value"):
        k = ["property", K.Str(str(k[1]).capitalize()), *k[2:]]
        k = [["hide", "yes"] if c == "hide" else c for c in k]
    return k


def _real_footprint(b, pl, nets, pad_net, rename) -> str:
    """A KiCad library footprint embedded in the board: placed, its fields from the symbol, each pad on its net, and
    linked to its schematic symbol (path, sheet) so KiCad's schematic parity check can pair them."""
    from . import kicad_lib as K
    from .schematic import _u

    lib, name = pl.fp.kicad.split(":", 1)
    tree = K.parse(K.Libraries().footprint_path(f"{lib}:{name}").read_text(encoding="utf-8"))
    rot = _fp_angle(pl)
    bottom = pl.side == "bottom"
    sch_name = b.schematic.circuit.name
    sym = pl.symbol
    fields = {"Reference": pl.ref, "Value": pl.value, "Datasheet": sym.properties.get("Datasheet", ""),
              "Description": sym.properties.get("Description", "")}
    out = ["footprint", K.Str(pl.fp.kicad), ["layer", K.Str("B.Cu" if bottom else "F.Cu")],
           ["uuid", K.Str(_u(sch_name, f"fp:{pl.ref}"))],
           ["at", _n(pl.x), _n(-pl.y), f"{rot:g}"]]
    have = set()
    for k in tree[2:]:
        if not isinstance(k, list) or k[0] in ("version", "generator", "generator_version", "layer"):
            continue
        k = _modern(list(k))
        if bottom:
            k = _flipped(k)
        if k[0] == "property" and str(k[1]) in fields:
            k[2] = K.Str(fields[str(k[1])])
            have.add(str(k[1]))
        if k[0] in ("property", "fp_text", "pad"):  # angles in a placed footprint include the footprint's
            at = K.kid(k, "at")
            if at is not None:
                i = k.index(at)
                k[i] = _turned(at, rot, bottom)
        if k[0] == "pad":
            n = pad_net.get((pl.ref, str(k[1])))
            if n is None:
                own = pl.pad_nets.get(str(k[1]))
                n = rename.get(own, own) if own else None
            if n:
                k.append(["net", str(nets[n]), K.Str(n)])
        out.append(k)
    for f in ("Datasheet", "Description"):
        if f not in have:  # a footprint file without the field carries the symbol's
            out.insert(5, ["property", K.Str(f), K.Str(fields[f]), ["at", "0", "0", "0"],
                           ["layer", K.Str("B.Fab" if bottom else "F.Fab")], ["hide", "yes"]])
    out += [["path", K.Str(f"/{_u(sch_name, f'sym:{pl.ref}:1')}")], ["sheetname", K.Str("Root")],
            ["sheetfile", K.Str(f"{sch_name}.kicad_sch")]]
    return K.dump(out, 1)


def kicad_names(b: BoardVal) -> dict:
    """KiCad's own names for the schematic's nets and each pad's net, from KiCad's netlist of the schematic."""
    from . import std_schematic
    from .pcb_refresh import kicad_cli
    from .schematic import read_netlist, write

    exe = kicad_cli()
    if exe is None or b.schematic is None:
        return {}
    c = b.schematic.circuit
    with tempfile.TemporaryDirectory() as tmp:
        sch = Path(tmp) / f"{c.name}.kicad_sch"
        sch.write_text(write(c, std_schematic.libs()), encoding="utf-8", newline="\n")
        subprocess.run([exe, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(Path(tmp) / "n.net"),
                        str(sch)], capture_output=True, check=True)
        nets = read_netlist((Path(tmp) / "n.net").read_text(encoding="utf-8"))
    pads, rename = {}, {}
    for name, nodes in nets.items():
        for r, p in nodes:
            pads[(r, p)] = name
        rename.setdefault(name.split("/")[-1], name)
    return {"pads": pads, "nets": rename}


def kicad_pro(b: BoardVal) -> str:
    """The project file KiCad reads its design rules from, so its check uses the board's own."""
    pro = {"board": {"design_settings": {"rules": {
        "min_clearance": round(b.clearance / MM, 6), "min_track_width": round(b.min_width / MM, 6),
        "min_copper_edge_clearance": round(b.edge / MM, 6), "min_through_hole_diameter": 0.3,
        "min_via_annular_width": 0.15, "min_hole_clearance": round(b.hole_clearance / MM, 6)}}},
        "net_settings": {"classes": [{"name": "Default", "clearance": round(b.clearance / MM, 6),
                                      "track_width": round(max(b.min_width, 0.25 * MM) / MM, 6),
                                      "via_diameter": 0.8, "via_drill": 0.4}]},
        "meta": {"filename": f"{b.name}.kicad_pro", "version": 1}}
    return json.dumps(pro, indent=2) + "\n"


def write_project(b: BoardVal, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    pcb = folder / f"{b.name}.kicad_pcb"
    names = {}
    if b.schematic is not None:  # the schematic beside the board, one project, so KiCad pairs them
        from . import std_schematic
        from .schematic import write

        (folder / f"{b.name}.kicad_sch").write_text(write(b.schematic.circuit, std_schematic.libs()),
                                                    encoding="utf-8", newline="\n")
        names = kicad_names(b)
    pcb.write_text(kicad_pcb(b, names), encoding="utf-8", newline="\n")
    (folder / f"{b.name}.kicad_pro").write_text(kicad_pro(b), encoding="utf-8", newline="\n")
    return pcb


IGNORED = {"lib_footprint_issues", "lib_footprint_mismatch"}  # Da Ponte's footprints are in no KiCad library


def _unconnected_net(u: dict) -> str:
    """The net of a missing connection. KiCad names one pair of items it would join, but which pair, among equally
    near ones, changes from run to run (even for the same file), so only their net is reported."""
    for i in u.get("items", []):
        d = i.get("description", "")
        if "[" in d and "]" in d.split("[", 1)[1]:
            return d.split("[", 1)[1].split("]", 1)[0]
    return "?"


def _where(v: dict) -> str:
    """What a violation is between, in order of name: KiCad gives the two in either order from run to run."""
    return "; ".join(sorted(i.get("description", "") for i in v.get("items", [])))


def run_drc(b: BoardVal):
    """(status, lines) from KiCad's own rule check; unknown without kicad-cli."""
    from .pcb_refresh import kicad_cli

    exe = kicad_cli()
    if exe is None:
        return "unknown", ["KiCad's rule check did not run: kicad-cli was not found (install KiCad, or set "
                           "DAPONTE_KICAD_CLI)"]
    with tempfile.TemporaryDirectory() as tmp:
        pcb = write_project(b, Path(tmp))
        report = Path(tmp) / "drc.json"
        parity = ["--schematic-parity"] if b.schematic is not None else []
        parity += ["--refill-zones"] if b.pours else []  # Da Ponte does not fill its pours: KiCad fills them first
        proc = subprocess.run([exe, "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", *parity,
                               "--output", str(report), str(pcb)], capture_output=True, text=True, timeout=600)
        version = subprocess.run([exe, "version"], capture_output=True, text=True).stdout.strip()
        if not report.exists():
            return "unknown", [f"kicad-cli {version} exited {proc.returncode} without a report"]
        data = json.loads(report.read_text(encoding="utf-8"))
    errs, warns = [], []
    for v in data.get("violations", []):
        if v.get("type") in IGNORED:
            continue
        where = _where(v)
        line = f"{v.get('type')}: {v.get('description')}" + (f" ({where})" if where else "")
        (errs if v.get("severity") == "error" else warns).append(line)
    for v in data.get("schematic_parity", []):
        where = _where(v)
        errs.append(f"schematic parity, {v.get('type')}: {v.get('description')}" + (f" ({where})" if where else ""))
    unconnected = [u for u in data.get("unconnected_items", [])]
    missing = sorted(f"✗ unconnected: a missing connection on net {_unconnected_net(u)}" for u in unconnected)
    lines = [f"✗ {x}" for x in sorted(errs)] + missing + [f"- {x}" for x in sorted(warns)]
    ok = not errs and not unconnected
    head = (f"KiCad's rule check (kicad-cli {version}): {len(errs)} errors, {len(unconnected)} unconnected, "
            f"{len(warns)} warnings")
    return ("pass" if ok else "fail"), [head] + lines


def _strip_dates(path: Path) -> None:
    """Take KiCad's creation times out of its fab files, so the same board builds to the same bytes (spec 20.3).
    Both are optional in their formats: the X2 attribute TF.CreationDate, and the date in a comment."""
    import re

    text = path.read_text(encoding="utf-8")
    if path.suffix == ".gbrjob":  # KiCad writes it two spaces to a level: the line goes, and the comma before it if last
        lines = text.split("\n")
        at = next((k for k, ln in enumerate(lines) if ln.strip().startswith('"CreationDate"')), None)
        if at is not None:
            if not lines[at].rstrip().endswith(",") and at > 0:
                lines[at - 1] = lines[at - 1].rstrip().removesuffix(",")
            del lines[at]
        out = "\n".join(lines)
    else:
        lines = [ln for ln in text.split("\n") if "TF.CreationDate" not in ln]
        out = "\n".join(re.sub(r" date \d{4}-\d\d-\d\d[T ][\d:]+", "", ln) for ln in lines)
    path.write_text(out, encoding="utf-8", newline="")


def gerber_layers(b: BoardVal) -> str:
    """The layers a fab house needs, as kicad-cli names them: the copper top to bottom, then paste, silk, mask and
    the outline."""
    return ",".join([kicad_layer(x) for x in stack(b.layers)]
                    + ["F.Paste", "B.Paste", "F.SilkS", "B.SilkS", "F.Mask", "B.Mask", "Edge.Cuts"])


def build(b: BoardVal, folder: Path) -> list:
    """Write the KiCad project and, with KiCad, Gerbers, a drill file and a zip of both. Returns the files."""
    import shutil
    import zipfile

    from .pcb_refresh import kicad_cli

    pcb = write_project(b, folder)
    written = [pcb, folder / f"{b.name}.kicad_pro"]
    exe = kicad_cli()
    if exe is None:
        return written
    fab = folder / "gerbers"
    if fab.exists():
        shutil.rmtree(fab)
    fab.mkdir()
    for cmd in (["pcb", "export", "gerbers", "-l", gerber_layers(b), "--no-protel-ext"]
                + (["--check-zones"] if b.pours else []) + ["-o", str(fab) + "/", str(pcb)],
                ["pcb", "export", "drill", "--format", "excellon", "--excellon-separate-th", "-o", str(fab) + "/",
                 str(pcb)]):
        proc = subprocess.run([exe] + cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            from .diagnostics import Diagnostic, Severity, DaPonteError
            raise DaPonteError(Diagnostic("BOARD_INVALID", Severity.ERROR, f"{b.name}: kicad-cli {' '.join(cmd[:3])} "
                                        f"failed: {(proc.stderr or proc.stdout).strip()[:300]}", None))
    (folder / f"{b.name}.kicad_prl").unlink(missing_ok=True)
    files = sorted((p for p in fab.iterdir() if p.is_file()), key=lambda p: p.name)  # by name, the same everywhere
    for f in files:
        _strip_dates(f)
    z = folder / f"{b.name}-gerbers.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            info = zipfile.ZipInfo(p.name, date_time=(1980, 1, 1, 0, 0, 0))  # no timestamps: the same bytes each time
            info.create_system = 0  # and the same on every system; stored, not compressed (std.io writes it alike)
            zf.writestr(info, p.read_bytes())
    return written + files + [z]


# ---------------------------------------------------------------- a board from a schematic

class PlaceAt(_Simple):
    KEY = ("ref", "x", "y", "rot", "side")

    def __init__(self, ref, x, y, rot, side="top"):
        self.ref, self.x, self.y, self.rot, self.side = ref, x, y, rot, side

    def daponte_fmt(self):
        return (f"PlaceAt({self.ref} at ({self.x / MM:g}, {self.y / MM:g}) mm, {math.degrees(self.rot):g} deg"
                + (", on the bottom)" if self.side == "bottom" else ")"))


T.OPAQUE_MEMBERS["PlaceAt"] = {"report": T.TEXT}
T.NAMEABLE_OPAQUE.add("PlaceAt")

SHAPES_FROM_KICAD = {"circle": "circle", "oval": "oval"}  # rect, roundrect, trapezoid, custom: their rectangle


def _resolve_track(t: TrackVal, parts: list) -> TrackVal:
    """A track given from a pad to a pad: its ends at the pads' centres, both pads on the track's own net."""
    if t.ends == (None, None):
        return t
    ends = []
    for side, ref_pin in enumerate(t.ends):
        if "." not in ref_pin:
            raise BoardError(f"'{ref_pin}' is not a pad: write PART.PAD, e.g. U1.3")
        ref, pad = ref_pin.split(".", 1)
        pl = next((p for p in parts if p.ref == ref), None)
        if pl is None:
            raise BoardError(f"the track on {t.net} starts or ends at {ref}, which is not on the board")
        idx = [k for k, p in enumerate(pl.fp.pads) if p.name == pad]
        if not idx:
            raise BoardError(f"{ref} ({pl.fp.name}) has no pad {pad}")
        # pads sharing a number (a regulator's tab and its pin): the one nearest where the track goes next
        toward = (t.points[0] if side == 0 else t.points[-1]) if t.points else None
        centres = {k: pl.to_board(pl.fp.pads[k].x, pl.fp.pads[k].y) for k in idx}
        k = min(idx, key=lambda k: math.dist(centres[k], toward)) if toward is not None else idx[0]
        on = pl.nets[k]
        if on != t.net:
            raise BoardError(f"the track on {t.net} ends at {ref}.{pad}, which is on {on or 'no net'}",
                             help="route it on its own net, or check the pad")
        ends.append(centres[k])
    r = TrackVal(t.net, [ends[0]] + list(t.points) + [ends[1]], t.width, t.layer, t.current)
    return r


def real_footprint(fp_id: str) -> FootprintVal:
    """KiCad's footprint as Da Ponte's pads (y up, each pad's own turn) and its drawn courtyard."""
    from . import kicad_lib as K

    lib, name = fp_id.split(":", 1)
    tree = K.parse(K.Libraries().footprint_path(f"{lib}:{name}").read_text(encoding="utf-8"))
    pads = []
    for p in K.kids(tree, "pad"):
        if str(p[2]) == "np_thru_hole":
            continue  # a bare hole, no copper: KiCad's own check covers it
        on = K.kid(p, "layers")
        if on is not None and not any(str(x).endswith(".Cu") for x in on[1:]):
            continue  # an opening in the paste or the mask alone, as under a chip's ground pad: no copper
        at, size, drill = K.kid(p, "at"), K.kid(p, "size"), K.kid(p, "drill")
        d = None
        if drill is not None:
            nums = [x for x in drill[1:] if not isinstance(x, list) and x != "oval"]
            d = float(nums[0]) * MM if nums else None
        shape = SHAPES_FROM_KICAD.get(str(p[3]), "rect")
        pads.append(PadVal(str(p[1]), float(at[1]) * MM, -float(at[2]) * MM, float(size[1]) * MM,
                           float(size[2]) * MM, shape, d, math.radians(float(at[3]) if len(at) > 3 else 0.0)))
    xs, ys = [], []
    for g in [k for k in tree if isinstance(k, list) and k and k[0] in ("fp_line", "fp_rect", "fp_poly", "fp_circle")]:
        layer = K.kid(g, "layer")
        if layer is None or str(layer[1]) != "F.CrtYd":
            continue
        pts = [K.kid(g, n) for n in ("start", "end", "center")]
        pts = [(float(q[1]), float(q[2])) for q in pts if q is not None]
        if K.kid(g, "pts") is not None:
            pts += [(float(xy[1]), float(xy[2])) for xy in K.kids(K.kid(g, "pts"), "xy")]
        for x, y in pts:
            xs.append(x * MM)
            ys.append(-y * MM)
    crtyd = (min(xs), min(ys), max(xs), max(ys)) if xs else None
    fp = FootprintVal(name, pads, kicad=fp_id, crtyd=crtyd)
    flag = K.kid(tree, "duplicate_pad_numbers_are_jumpers")
    fp.jumpers = flag is not None and str(flag[1]) == "yes"  # as KiCad: joined inside only when it says so
    return fp


def from_schematic(sv, places: list, board_name: str):
    """(placements, nets) for a board drawn from a schematic: every part placed once, its pads on the schematic's
    nets (by pin number), unused and mechanical pads on none."""
    from .schematic import connectivity

    c = sv.circuit
    if board_name != c.name:
        raise BoardError(f"a board from schematic {c.name} is named {c.name} too (KiCad pairs them by name)",
                         help=f'write name: "{c.name}"')
    at = {}
    for p in places:
        if p.ref in at:
            raise BoardError(f"{p.ref} is placed twice")
        at[p.ref] = p
    refs = [p.ref for p in c.parts if p.on_board]  # parts wired from off the board are not placed on it
    missing = [r for r in refs if r not in at]
    if missing:
        raise BoardError(f"every part of the schematic needs a place; not placed: {', '.join(missing)}",
                         help=f'add brd.at("{missing[0]}", [x, y]) to places:')
    stray = [r for r in at if r not in refs]
    if stray:
        raise BoardError(f"places names parts the schematic does not have: {', '.join(stray)}")
    nets, _unused = connectivity(c)
    owner = {k: n for n, ks in nets.items() for k in ks}
    out = []
    for part in [p for p in c.parts if p.on_board]:
        fp = real_footprint(part.footprint)
        pin_nets = [owner.get((part.ref, p.name), "") for p in fp.pads]
        pl = PlacementVal(part.ref, fp, at[part.ref].x, at[part.ref].y, at[part.ref].rot, pin_nets, at[part.ref].side)
        pl.symbol, pl.value = part.symbol, part.value
        pl.pad_nets = {p.name: owner.get((part.ref, p.name)) for p in fp.pads}
        out.append(pl)
    return out, [NetVal(n, 0.0) for n in nets]


# ---------------------------------------------------------------- the checker and evaluator

def _is_list_of(t, kind) -> bool:
    if not isinstance(t, T.ArrayType):
        return False
    el = t.elem
    if isinstance(el, T.OpaqueType):
        return el.kind == kind
    return not isinstance(el, (T.QType, T.TextType, T.ArrayType))  # an empty list


LISTS = {"parts": ("Placement", "place"), "nets": ("BoardNet", "net"), "tracks": ("Track", "track"),
         "vias": ("Via", "via"), "holes": ("BoardHole", "hole"), "places": ("PlaceAt", "at"), "pours": ("Pour", "pour")}
LAYER_HELP = 'layer is "top", "bottom" or an inner layer "in1" to "in6"'


def _one_of(ck, bound, key, allowed, message) -> bool:
    if key in bound and bound[key][0].value.value not in allowed:
        ck.diags.error("TYPE_MISMATCH", message, bound[key][0].span)
        return False
    return True


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def need(key, kind, what):
        arg, t = bound[key]
        if not (isinstance(t, T.OpaqueType) and t.kind == kind):
            ck.diags.error("TYPE_MISMATCH", f"std.board: '{key}' must be {what}, found {t}", arg.span)
            return False
        return True

    if fn == "net":
        return T.OpaqueType("BoardNet")
    if fn == "pad":
        if "shape" in bound and bound["shape"][0].value.value not in SHAPES:
            ck.diags.error("TYPE_MISMATCH", f'shape is one of "{SHAPES[0]}", "{SHAPES[1]}" or "{SHAPES[2]}"',
                           bound["shape"][0].span)
            return T.ERROR
        return T.OpaqueType("Pad")
    if fn == "footprint":
        arg, t = bound["pads"]
        if not _is_list_of(t, "Pad"):
            ck.diags.error("TYPE_MISMATCH", "std.board: 'pads' must be a list of brd.pad(...)", arg.span)
            return T.ERROR
        return T.OpaqueType("Footprint")
    if fn in ("header", "jst_xh", "terminal", "soic"):
        return T.OpaqueType("Footprint")
    if fn == "chip":
        if bound["size"][0].value.value not in CHIPS:
            ck.diags.error("TYPE_MISMATCH", f"size is one of: {', '.join(CHIPS)}", bound["size"][0].span)
            return T.ERROR
        return T.OpaqueType("Footprint")
    if fn == "place":
        if not _one_of(ck, bound, "side", SIDES, 'side is "top" or "bottom"'):
            return T.ERROR
        return T.OpaqueType("Placement") if need("footprint", "Footprint", "a footprint, e.g. brd.header(pins: 3)") \
            else T.ERROR
    if fn == "track":
        return T.OpaqueType("Track") if _one_of(ck, bound, "layer", LAYER_NAMES, LAYER_HELP) else T.ERROR
    if fn == "via":
        ok = _one_of(ck, bound, "from", LAYER_NAMES, LAYER_HELP.replace("layer is", "from is")) and \
            _one_of(ck, bound, "to", LAYER_NAMES, LAYER_HELP.replace("layer is", "to is"))
        return T.OpaqueType("Via") if ok else T.ERROR
    if fn == "pour":
        return T.OpaqueType("Pour") if _one_of(ck, bound, "layer", LAYER_NAMES, LAYER_HELP) else T.ERROR
    if fn == "hole":
        return T.OpaqueType("BoardHole")
    if fn == "at":
        return T.OpaqueType("PlaceAt") if _one_of(ck, bound, "side", SIDES, 'side is "top" or "bottom"') else T.ERROR
    if fn == "board":
        if "schematic" in bound and not (isinstance(bound["schematic"][1], T.OpaqueType)
                                         and bound["schematic"][1].kind == "Schematic"):
            ck.diags.error("TYPE_MISMATCH", "std.board: 'schematic' must be sch.schematic(...)", bound["schematic"][0].span)
            return T.ERROR
        for key, (kind, maker) in LISTS.items():
            if key in bound and not _is_list_of(bound[key][1], kind):
                ck.diags.error("TYPE_MISMATCH", f"std.board: '{key}' must be a list of brd.{maker}(...)",
                               bound[key][0].span)
                return T.ERROR
        if "temp_rise" in bound:
            t = bound["temp_rise"][1]
            if not (isinstance(t, T.QType) and t.dim == units.dim(Th=1) and t.kind == units.TEMP_DIFF):
                ck.diags.error("TYPE_MISMATCH", "temp_rise is a temperature difference, e.g. 10 delta_K", bound["temp_rise"][0].span)
                return T.ERROR
        return T.OpaqueType("Board")
    if not need("board", "Board", "a board from brd.board(...)"):
        return T.ERROR
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def n(v):
        return v.n if hasattr(v, "n") else v

    def xy(v):
        return (n(v[0]), n(v[1]))

    def count(v):
        x = n(v)
        if x != int(x) or x < 1:
            raise BoardError(f"a count must be a whole number of at least 1, found {x:g}")
        return int(x)

    try:
        if fn == "net":
            cur = n(a["current"]) if "current" in a else 0.0
            if not a["name"] or cur < 0:
                raise BoardError("a net needs a name, and its current cannot be negative")
            return NetVal(a["name"], cur)
        if fn == "pad":
            (x, y), (w, h) = xy(a["at"]), xy(a["size"])
            drill = n(a["drill"]) if "drill" in a else None
            if w <= 0 or h <= 0 or (drill is not None and not 0 < drill < min(w, h)):
                raise BoardError(f"pad {a['name']}: its size must be positive, and a drill smaller than the pad")
            return PadVal(a["name"], x, y, w, h, a.get("shape", "rect"), drill)
        if fn == "footprint":
            names = [p.name for p in a["pads"]]
            if not names or len(set(names)) != len(names):
                raise BoardError(f"footprint {a['name']}: needs pads, each with its own name")
            return FootprintVal(a["name"], list(a["pads"]))
        if fn == "header":
            pins, rows = count(a["pins"]), count(a.get("rows", 1))
            if rows not in (1, 2) or pins % rows:
                raise BoardError("a header has 1 or 2 rows, and its pins fill them")
            return header(pins, rows, n(a["pitch"]) if "pitch" in a else 2.54 * MM)
        if fn == "jst_xh":
            return jst_xh(count(a["pins"]))
        if fn == "terminal":
            return terminal(count(a["pins"]), n(a["pitch"]) if "pitch" in a else 5.08 * MM)
        if fn == "soic":
            pins = count(a["pins"])
            if pins % 2 or pins < 4:
                raise BoardError("an SOIC has an even number of pins, at least 4")
            return soic(pins)
        if fn == "chip":
            return chip(a["size"])
        if fn == "place":
            fp: FootprintVal = a["footprint"]
            nets = list(a.get("nets", []))
            if len(nets) > len(fp.pads):
                raise BoardError(f"{a['ref']}: {len(nets)} nets for {len(fp.pads)} pads")
            nets += [""] * (len(fp.pads) - len(nets))
            x, y = xy(a["at"])
            return PlacementVal(a["ref"], fp, x, y, n(a["rotation"]) if "rotation" in a else 0.0, nets,
                                a.get("side", "top"))
        if fn == "track":
            if ("points" in a) == ("from" in a or "to" in a) or ("from" in a) != ("to" in a):
                raise BoardError("a track is points: [[x, y], ...], or from: \"J1.1\" to: \"U1.3\" (with via: "
                                 "[[x, y], ...] between), one of the two")
            pts = [xy(p) for p in a["points"]] if "points" in a else [xy(p) for p in a.get("via", [])]
            if ("points" in a and len(pts) < 2) or n(a["width"]) <= 0:
                raise BoardError("a track needs at least two points and a positive width")
            cur = n(a["current"]) if "current" in a else None
            if cur is not None and cur < 0:
                raise BoardError("a track's current cannot be negative")
            t = TrackVal(a["net"], pts, n(a["width"]), a.get("layer", "top"), cur)
            t.ends = (a.get("from"), a.get("to"))
            return t
        if fn == "via":
            d, dr = n(a.get("diameter", 0.8 * MM)), n(a.get("drill", 0.4 * MM))
            if not 0 < dr < d:
                raise BoardError("a via's drill must be positive and smaller than its diameter")
            start, end = a.get("from", "top"), a.get("to", "bottom")
            if start == end:
                raise BoardError(f"a via joins two layers: from: and to: are both {start}",
                                 help='a through via needs neither; a blind via is e.g. from: "top", to: "in1"')
            x, y = xy(a["at"])
            return ViaVal(a["net"], x, y, d, dr, start, end)
        if fn == "pour":
            outline = [xy(p) for p in a["outline"]] if "outline" in a else None
            if outline is not None and len(outline) < 3:
                raise BoardError("a pour's outline needs at least three corners")
            clearance = n(a["clearance"]) if "clearance" in a else None
            if clearance is not None and clearance <= 0:
                raise BoardError("a pour's clearance must be positive")
            return PourVal(a["net"], a["layer"], outline, clearance, bool(a.get("thermal", True)))
        if fn == "hole":
            x, y = xy(a["at"])
            if n(a["diameter"]) <= 0:
                raise BoardError("a hole's diameter must be positive")
            return HoleVal(x, y, n(a["diameter"]))
        if fn == "at":
            x, y = xy(a["at"])
            return PlaceAt(a["ref"], x, y, n(a["rotation"]) if "rotation" in a else 0.0, a.get("side", "top"))
        if fn == "board":
            name = a["name"]
            if ("schematic" in a) == ("parts" in a):
                raise BoardError("a board takes its parts from a schematic (schematic: ..., places: [...]) or lists "
                                 "them (parts: [...]), one of the two")
            if "schematic" in a:
                a = dict(a)
                a["parts"], extra_nets = from_schematic(a["schematic"], list(a.get("places", [])), name)
                given = {x.name for x in a.get("nets", [])}
                a["nets"] = list(a.get("nets", [])) + [x for x in extra_nets if x.name not in given]
            if not name or any(c in name for c in '/\\:*?"<>| '):
                raise BoardError(f"'{name}' cannot be a file name: use letters, digits, - and _")
            outline = [xy(p) for p in a["outline"]]
            if len(outline) < 3:
                raise BoardError("an outline needs at least three corners")
            nets = list(a.get("nets", []))
            names = [x.name for x in nets]
            if len(set(names)) != len(names):
                raise BoardError("each net is declared once")
            parts = list(a["parts"])
            refs = [p.ref for p in parts]
            if len(set(refs)) != len(refs):
                dup = sorted({r for r in refs if refs.count(r) > 1})
                raise BoardError(f"each part has its own reference; {', '.join(dup)} is used twice")
            used = [(p.ref, x) for p in parts for x in p.nets if x] + \
                   [("a track", t.net) for t in a.get("tracks", [])] + [("a via", v.net) for v in a.get("vias", [])] + \
                   [("a pour", z.net) for z in a.get("pours", [])]
            for who, x in used:
                if x not in names:
                    raise BoardError(f"{who} is on net '{x}', which is not in the board's nets",
                                     help=f'add brd.net("{x}") to nets:')
            layers = count(a.get("layers", 2))
            if layers not in LAYER_COUNTS:
                raise BoardError(f"a board has 2, 4, 6 or 8 copper layers, not {layers}",
                                 help="a 4-layer board has two inner layers, in1 and in2")
            st = stack(layers)
            on = [(f"a track on {t.net}", t.layer) for t in a.get("tracks", [])] + \
                 [(f"a via on {v.net}", x) for v in a.get("vias", []) for x in (v.start, v.end)] + \
                 [(f"the pour on {z.net}", z.layer) for z in a.get("pours", [])]
            for who, x in on:
                if x not in st:
                    raise BoardError(f"{who} is on {x}, which a {layers}-layer board does not have "
                                     f"(its layers: {', '.join(st)})",
                                     help=f"use one of its layers, or give the board layers: {int(x[2:]) + 2 + int(x[2:]) % 2}")
            tracks = [_resolve_track(t, parts) for t in a.get("tracks", [])]
            a = dict(a)
            a["tracks"] = tracks
            rise = a.get("temp_rise")
            if rise is not None and getattr(rise, "kind", None) != units.TEMP_DIFF:
                raise BoardError("temp_rise is a temperature difference, e.g. 10 delta_K")
            clearance = n(a.get("clearance", 0.2 * MM))
            pours = [PourVal(z.net, z.layer, z.outline or outline, z.clearance or clearance, z.thermal)
                     for z in a.get("pours", [])]
            return BoardVal(name=name, outline=outline, parts=parts, nets=nets, tracks=list(a.get("tracks", [])),
                            schematic=a.get("schematic"), layers=layers, pours=pours,
                            vias=list(a.get("vias", [])), holes=list(a.get("holes", [])),
                            thickness=n(a.get("thickness", 1.6 * MM)), copper=n(a.get("copper", 35e-6)),
                            clearance=clearance, edge=n(a.get("edge_clearance", 0.3 * MM)),
                            hole_clearance=n(a.get("hole_clearance", 0.25 * MM)),
                            min_width=n(a.get("min_width", 0.2 * MM)), rise=n(rise) if rise is not None else 10.0)
        b: BoardVal = a["board"]
        if fn == "check":
            ok, lines = check(b)
            st = "pass" if ok else "fail"
            widths = "external-layer widths" if b.layers == 2 else "external- and internal-layer widths"
            return TestVal(st, "\n".join([f"{b.name}: {st} (Da Ponte's rule check: exact copper geometry, IPC-2221 "
                                          f"{widths})"] + ["  " + x for x in lines]))
        st, lines = run_drc(b)
        return TestVal(st, "\n".join([f"{b.name}: {st}"] + ["  " + x for x in lines]))
    except BoardError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
