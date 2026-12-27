"""std.cnc: readable CNC machining plans compiled to G-code (spec 10, milestone M4).

Design goal: a person should be able to read the Da Ponte source, the setup
sheet and the G-code and see the same plan in all three.

    Da Ponte source   ->  ManufacturingPlan  ->  ResolvedToolpath  ->  MachineProgram
    (named steps)      (checked intent)       (moves, mm)            (commented G-code)

Conventions, stated in every output:
- Units: millimetres (G21), absolute positioning (G90), XY plane (G17), work offset G54.
- Work origin: X0 Y0 at the middle of the part's bounding box, wherever the design put its own origin, Z0 on the
  top of the stock.
- Parts are machined from the top; cnc.flip() starts another setup with the part turned
  over (one axis mirrored, Z0 re-set on the new top). Through-features cut 0.5 mm below the stock.
- Tool length has one owner: the machine's tool table (G43) or a hand re-zero (M0 pause).

Supported operations (first profile, spec 10.4): drilling with explicit pecks,
helical boring of round features and their counterbores, pockets of any outline,
facing, and an outside profile cut with tabs and an optional finishing lap. What
the plan leaves uncut is listed on the setup sheet. Toolpath geometry uses nominal dimensions;
tolerances are carried to the setup sheet.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

M_TO_MM = 1000.0
BREAKTHROUGH_MM = 0.5
SAFE_Z_MM = 5.0
TIGHT_TOLERANCE_MM = 0.05  # bands tighter than this need a finishing op (ream/bore) to hold

# Rules of thumb used when a value is left out. Every default that is used is printed on the
# setup sheet next to the step, so nothing is hidden (spec 1.2).
DEFAULT_PITCH = 0.10  # helical bore: 10% of the tool diameter per turn
DEFAULT_PECK = 1.00  # drilling: one tool diameter per peck
DEFAULT_PASS = 0.50  # profile: half a tool diameter per pass
DEFAULT_STEPOVER = 0.40  # facing: 40% of the tool diameter between rows
DEFAULT_TAB_WIDTH_MM = 5.0  # profile tabs: width along the edge
DEFAULT_TAB_HEIGHT_MM = 1.0  # profile tabs: material left standing above the bottom of the stock
MIN_TAB_MM = 0.5  # tabs thinner than this (after the other side is faced) no longer hold the part
RING_STEP = 0.40  # clearing the middle of a wide hole: 40% of the tool diameter from ring to ring
RING_PITCH = 0.50  # and half a diameter per turn, on the rings that only widen it
TAB_EDGE_CLEAR_MM = 0.5  # tabs keep this far from the ends of the straight edge they sit on

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "machine": (("name", "text", True), ("travel", "length3", True), ("max_spindle", "angvel", True),
                ("max_feed", "speed", True), ("tool_length_offsets", "bool", False), ("dialect", "dialect", False)),
    "stock": (("size", "length3", True), ("material", "text", True)),
    "stock_for": (("part", "part", True), ("margin", "length", True), ("material", "text", True),
                  ("extra_top", "length", False), ("extra_bottom", "length", False)),
    "end_mill": (("number", "count", True), ("diameter", "length", True), ("flutes", "count", True),
                 ("spindle", "angvel", False), ("feed", "speed", False)),
    "drill_bit": (("number", "count", True), ("diameter", "length", True),
                  ("spindle", "angvel", False), ("feed", "speed", False)),
    "holes": (("tool", "tool", True), ("spindle", "angvel", False), ("feed", "speed", False), ("named", "text", False)),
    "drill": (("hole", "feature", True), ("tool", "tool", True), ("spindle", "angvel", False),
              ("feed", "speed", False), ("peck", "length", False)),
    "helical_bore": (("hole", "feature", True), ("tool", "tool", True), ("spindle", "angvel", False),
                     ("feed", "speed", False), ("pitch", "length", False)),
    # only the wide, shallow part of a counterbored hole (a drill cannot cut it; helical_bore cuts both)
    "counterbore": (("hole", "feature", True), ("tool", "tool", True), ("spindle", "angvel", False),
                    ("feed", "speed", False), ("pitch", "length", False)),
    "profile": (("tool", "tool", True), ("spindle", "angvel", False), ("feed", "speed", False),
                ("depth_per_pass", "length", False), ("finish", "length", False), ("tabs", "count", False),
                ("tab_width", "length", False), ("tab_height", "length", False)),
    "flip": (("about", "axis", False),),
    # clear a CAD pocket or slot feature of any outline, with an optional finishing pass
    "pocket": (("feature", "feature", True), ("tool", "tool", True), ("spindle", "angvel", False),
               ("feed", "speed", False), ("depth_per_pass", "length", False), ("stepover", "length", False),
               ("finish", "length", False)),
    "face": (("tool", "tool", True), ("spindle", "angvel", False), ("feed", "speed", False),
             ("stepover", "length", False)),
    "job": (("part", "part", True), ("stock", "stock", True), ("machine", "machine", True),
            ("steps", "steps", True)),
    "estimated_time": (("job", "job", True),),
    # a program worked out in Da Ponte (std.lathe, or your own): its G-code after the title line, its setup sheet after
    # the title line, its run time and its number of steps; `daponte build` writes it as a job's .nc and .setup.md
    "program": (("gcode", "text", True), ("sheet", "text", True), ("minutes", "time", True), ("steps", "count", True)),
}


class CncError(Exception):
    def __init__(self, code: str, message: str, notes: list[str] | None = None, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.notes = notes or []
        self.help = help


# ------------------------------------------------------------------ plan values (intent)


@dataclass
class Machine:
    name: str
    travel: tuple[float, float, float]  # mm
    max_rpm: float
    max_feed: float  # mm/min
    tool_table: bool = False  # True: tool lengths are stored in the machine (G43); False: re-zero Z by hand (M0)
    dialect: str = "generic"  # "generic" (also fine for GRBL) or "linuxcnc"


@dataclass
class Stock:
    size: tuple[float, float, float]  # mm
    material: str
    extra_bottom: float = 0.0  # mm of stock below the part (removed after cnc.flip())


@dataclass
class Tool:
    kind: str  # "end mill" | "drill"
    number: int
    diameter: float  # mm
    flutes: int = 2
    rpm: float | None = None  # default spindle speed for steps using this tool
    feed: float | None = None  # default feed, mm/min

    def label(self) -> str:
        return f"T{self.number} ⌀{self.diameter:g} mm {self.kind}"


@dataclass
class Step:
    op: str  # "drill" | "helical_bore" | "counterbore" | "pocket" | "profile" | "face" | "holes" | "flip"
    tool: Tool | None  # None only for "flip"
    rpm: float
    feed: float  # mm/min
    feature: object = None  # FeatureVal for hole ops
    peck: float = 0.0  # mm
    pitch: float = 0.0  # mm per revolution of the helix
    depth_per_pass: float = 0.0  # mm
    stepover: float = 0.0  # mm
    finish: float = 0.0  # mm left on the wall by the roughing passes, removed by one finishing lap
    tabs: int = 0
    tab_width: float = 0.0  # mm
    tab_height: float = 0.0  # mm
    about: str = ""  # flip: the axis the part is turned over about; holes: the name of the holes to make ("" for all)
    defaults: list = field(default_factory=list)  # human-readable notes about defaults used


# ------------------------------------------------------------------ resolved program


@dataclass
class Block:
    """One step of the program: a comment header plus G-code lines, with time and extent bookkeeping."""

    title: str
    lines: list[str] = field(default_factory=list)
    cut_mm: float = 0.0  # length of cutting moves
    rapid_mm: float = 0.0
    step: object = None  # the Step this block came from


@dataclass
class Job:
    name: str
    part: object  # PartVal
    stock: Stock
    machine: Machine
    steps: list[Step]
    blocks: list[Block] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    minutes: float = 0.0
    gcode: str = ""
    sheet: str = ""
    loaded: tuple | None = None  # (tool number, rpm or None when stopped) in the spindle while planning
    # Planning state, reset by plan(): material left, where Z0 was set, and how the part lies.
    thickness: float = 0.0  # mm of material now
    setup_thickness: float = 0.0  # mm of material when Z0 was set for this setup (the stock bottom is at -this)
    top_extra: float = 0.0  # mm above the part still to face off
    bottom_extra: float = 0.0  # mm below the part
    mirror: tuple = (1, 1)  # (x, y) signs: a flip about Y mirrors X
    setup: int = 1
    z_tool: int | None = None  # tool number Z0 was last set with (hand re-zero policy)
    centre: tuple = (0.0, 0.0)  # mm: the middle of the part's bounding box, which the program calls X0 Y0
    low: float = 0.0  # mm: the part's lowest and highest z in the design
    high: float = 0.0
    cuts: dict = field(default_factory=dict)  # feature name -> Cut, for every hole, pocket and slot
    held: tuple | None = None  # tabs: (from, to mm above the bottom as it lies now, height asked for, step)


@dataclass
class Cut:
    """What a feature's cut volume says of how to machine it (mm, in the design's z)."""

    side: int  # 1: cut from the top, -1: from the bottom, 0: from a side
    low: float  # the cut volume's extent in z
    high: float
    outline: str = ""  # pockets: "rect", "circle" or "slot" when it is exactly that, else "any"
    through: bool = True
    known: bool = True  # False: a hole with no depth recorded that does not go through the part
    bottom: float = 0.0  # blind holes: where the full diameter ends (a drill's point goes on to `low`)
    head: str = ""  # "counterbore" or "countersink"
    head_d: float = 0.0  # a counterbore's diameter
    head_z: float = 0.0  # and its floor


@dataclass
class Program:
    """A machining program worked out by Da Ponte code (cnc.program): the G-code and setup sheet after their title
    lines, which `daponte build` writes with the job's name (as a Job's)."""

    body: str
    sheet_body: str
    minutes: float
    count: int

    def gcode_named(self, name: str) -> str:
        return f"%\n(Da Ponte machining program: {name})\n" + self.body

    def sheet_named(self, name: str) -> str:
        return f"# Setup sheet: {name}\n" + self.sheet_body

    def shown(self) -> str:
        return (f"CNC program: {self.count} steps, about {math.ceil(self.minutes)} min, "
                f"{self.body.count(chr(10)) + 2} lines of G-code")


def _f(x: float) -> str:
    # a tie (10.0835) goes away from zero, so that the last bit of the arithmetic does not choose: compiler/src/cnc.dp f3
    s = f"{x + math.copysign(1e-9, x):.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _mm(q) -> float:
    return q.n * M_TO_MM


def _rpm(q) -> float:
    return q.n * 60 / (2 * math.pi)


def _mm_per_min(q) -> float:
    return q.n * M_TO_MM * 60


# ------------------------------------------------------------------ constructors


def _speeds(op: str, a: dict) -> dict:
    """Spindle and feed for a step: from the step if given, otherwise from its tool."""
    tool: Tool = a["tool"]
    rpm = _rpm(a["spindle"]) if "spindle" in a else tool.rpm
    feed = _mm_per_min(a["feed"]) if "feed" in a else tool.feed
    missing = [n for n, v in (("spindle", rpm), ("feed", feed)) if v is None]
    if missing:
        raise CncError("MACHINING_SETUP_INCOMPLETE",
                       f"cnc.{op} has no {' or '.join(missing)} for {tool.label()}",
                       help=f"give {', '.join(f'{m}:' for m in missing)} on this step, or once on the tool, e.g. "
                            "cnc.end_mill(number: 1, diameter: 6 mm, flutes: 2, spindle: 18000 rpm, "
                            "feed: 600 [mm/min])")
    if rpm <= 0 or feed <= 0:
        raise CncError("MACHINING_SETUP_INVALID", "spindle speed and feed must be positive")
    return dict(tool=tool, rpm=rpm, feed=feed)


def _length_or_default(a: dict, key: str, tool: Tool, fraction: float, what: str, defaults: list) -> float:
    if key in a:
        return _mm(a[key])
    value = fraction * tool.diameter
    defaults.append(f"{what} {_f(value)} mm (default: {fraction * 100:g}% of tool ⌀)")
    return value


def make(op: str, a: dict, owner_name: str):
    if op == "machine":
        return Machine(a["name"], tuple(_mm(v) for v in a["travel"]), _rpm(a["max_spindle"]),  # type: ignore[arg-type]
                       _mm_per_min(a["max_feed"]), bool(a.get("tool_length_offsets", False)),
                       a.get("dialect") or "generic")  # type: ignore[arg-type]
    if op == "stock":
        size = tuple(_mm(v) for v in a["size"])
        if min(size) <= 0:
            raise CncError("MACHINING_SETUP_INVALID", "stock dimensions must be positive")
        return Stock(size, a["material"])  # type: ignore[arg-type]
    if op == "stock_for":
        margin = _mm(a["margin"])
        extra = _mm(a["extra_top"]) if "extra_top" in a else 0.0
        below = _mm(a["extra_bottom"]) if "extra_bottom" in a else 0.0
        if margin < 0 or extra < 0 or below < 0:
            raise CncError("MACHINING_SETUP_INVALID", "stock margins cannot be negative")
        x, y, z = a["part"].bbox_mm()
        return Stock((x + 2 * margin, y + 2 * margin, z + extra + below), a["material"], below)
    if op == "flip":
        about = a.get("about") or "y"
        if about == "z":
            raise CncError("MACHINING_SETUP_INVALID", "cnc.flip turns the part over, so it needs a horizontal axis",
                           help='write cnc.flip() to turn it about Y (left and right swap) or cnc.flip(about: "x")')
        defaults = [] if "about" in a else ["turned over about Y (default): X is mirrored"]
        return Step("flip", None, 0.0, 0.0, about=about, defaults=defaults)  # type: ignore[arg-type]
    if op in ("end_mill", "drill_bit"):
        number = a["number"].n
        if number != int(number) or number < 1:
            raise CncError("MACHINING_SETUP_INVALID", f"tool number must be a positive whole number, not {number:g}")
        d = _mm(a["diameter"])
        if d <= 0:
            raise CncError("MACHINING_SETUP_INVALID", "tool diameter must be positive")
        rpm = _rpm(a["spindle"]) if "spindle" in a else None
        feed = _mm_per_min(a["feed"]) if "feed" in a else None
        if op == "drill_bit":
            return Tool("drill", int(number), d, 2, rpm, feed)
        return Tool("end mill", int(number), d, int(a["flutes"].n), rpm, feed)
    common = _speeds(op, a)
    tool: Tool = common["tool"]
    defaults: list[str] = []
    if op == "holes":
        return Step("holes", about=a.get("named", ""), **common)
    if op in ("drill", "helical_bore", "counterbore"):
        ax = getattr(a["hole"], "axis", (0.0, 0.0, 1.0))
        if abs(abs(ax[2]) - 1) > 1e-6:
            raise CncError("MACHINING_SETUP_INVALID", f"hole '{a['hole'].name}' is drilled into a side of the part, "
                           "and a three-axis program cuts down from the top",
                           help="drill it by hand or on a fourth axis, or make it from the top face")
    if op == "drill":
        if tool.kind != "drill":
            raise CncError("MACHINING_TOOL_INVALID", f"cnc.drill needs a drill bit, but {tool.label()} is an end mill",
                           help="use cnc.helical_bore with an end mill, or give a cnc.drill_bit")
        peck = _length_or_default(a, "peck", tool, DEFAULT_PECK, "peck", defaults)
        return Step("drill", feature=a["hole"], peck=peck, defaults=defaults, **common)
    if op in ("helical_bore", "counterbore"):
        if tool.kind != "end mill":
            raise CncError("MACHINING_TOOL_INVALID", f"cnc.{op} needs an end mill",
                           help="a drill bit cannot cut sideways; use cnc.drill with a bit of the hole's size")
        pitch = _length_or_default(a, "pitch", tool, DEFAULT_PITCH, "pitch", defaults)
        return Step(op, feature=a["hole"], pitch=pitch, defaults=defaults, **common)
    if op == "pocket":
        f = a["feature"]
        if tool.kind != "end mill":
            raise CncError("MACHINING_TOOL_INVALID", "cnc.pocket needs an end mill (a drill cannot cut sideways)")
        if f.kind not in ("pocket", "slot"):
            raise CncError("MACHINING_SETUP_INVALID", f"'{f.name}' is a {f.kind}; cnc.pocket clears pockets and slots",
                           help="use cnc.drill or cnc.helical_bore for bores")
        dpp = _length_or_default(a, "depth_per_pass", tool, DEFAULT_PASS, "depth per pass", defaults)
        so = _length_or_default(a, "stepover", tool, DEFAULT_STEPOVER, "stepover", defaults)
        finish = _mm(a["finish"]) if "finish" in a else 0.0
        if finish < 0 or so <= 0 or so > tool.diameter or dpp <= 0:
            raise CncError("MACHINING_SETUP_INVALID", "pocket: stepover must be between 0 and the tool diameter, "
                           "depth per pass positive, and the finishing allowance not negative")
        return Step("pocket", feature=f, depth_per_pass=dpp, stepover=so, finish=finish, defaults=defaults, **common)
    if op in ("profile", "face"):
        if tool.kind != "end mill":
            raise CncError("MACHINING_TOOL_INVALID", f"cnc.{op} needs an end mill")
        if op == "profile":
            dpp = _length_or_default(a, "depth_per_pass", tool, DEFAULT_PASS, "depth per pass", defaults)
            finish = _mm(a["finish"]) if "finish" in a else 0.0
            tabs = a["tabs"].n if "tabs" in a else 0
            if tabs != int(tabs) or tabs < 0:
                raise CncError("MACHINING_SETUP_INVALID", f"tabs must be a whole number of tabs, not {tabs:g}")
            if finish < 0:
                raise CncError("MACHINING_SETUP_INVALID", "the finishing allowance cannot be negative")
            tab_w = tab_h = 0.0
            if tabs:
                for key, dflt, what in (("tab_width", DEFAULT_TAB_WIDTH_MM, "tab width"),
                                        ("tab_height", DEFAULT_TAB_HEIGHT_MM, "tab height")):
                    if key not in a:
                        defaults.append(f"{what} {_f(dflt)} mm (default)")
                tab_w = _mm(a["tab_width"]) if "tab_width" in a else DEFAULT_TAB_WIDTH_MM
                tab_h = _mm(a["tab_height"]) if "tab_height" in a else DEFAULT_TAB_HEIGHT_MM
                if tab_w <= 0 or tab_h <= 0:
                    raise CncError("MACHINING_SETUP_INVALID", "tab width and height must be positive")
            return Step("profile", depth_per_pass=dpp, finish=finish, tabs=int(tabs), tab_width=tab_w,
                        tab_height=tab_h, defaults=defaults, **common)
        so = _length_or_default(a, "stepover", tool, DEFAULT_STEPOVER, "stepover", defaults)
        return Step("face", stepover=so, defaults=defaults, **common)
    raise AssertionError(op)


# ------------------------------------------------------------------ planning + G-code


def _move(block: Block, pos: list[float], x=None, y=None, z=None, feed=None, comment="") -> None:
    nx = pos[0] if x is None else x
    ny = pos[1] if y is None else y
    nz = pos[2] if z is None else z
    dist = math.dist(pos, (nx, ny, nz))
    words = ["G0" if feed is None else "G1"]
    if x is not None:
        words.append(f"X{_f(nx)}")
    if y is not None:
        words.append(f"Y{_f(ny)}")
    if z is not None:
        words.append(f"Z{_f(nz)}")
    if feed is not None:
        words.append(f"F{_f(feed)}")
        block.cut_mm += dist
    else:
        block.rapid_mm += dist
    block.lines.append(" ".join(words) + (f"  ({comment})" if comment else ""))
    pos[:] = [nx, ny, nz]


def _tol_text(q) -> str:
    """'12 mm +0.018/-0' style text for a feature dimension with its tolerance."""
    from . import tolerance as tol

    if not q.c:
        return f"{_f(_mm(q))} mm"
    r = tol.analyze(q.n, q.c)
    return f"{_f(_mm(q))} mm +{_f(r.wc_upper * M_TO_MM)}/-{_f(-r.wc_lower * M_TO_MM)}"


def _tool_change(job: Job, block: Block, tool: Tool, rpm: float, pos: list[float]) -> None:
    """Load the tool and start the spindle, unless that tool is already running at that speed.

    Tool length has one owner per machine (spec 10.4): with tool_length_offsets the machine's tool
    table does it (G43 H<n>); otherwise the program pauses (M0) so you can re-zero Z with the new tool.
    """
    if job.loaded == (tool.number, round(rpm)):
        block.lines.append(f"(same tool, {tool.label()}, still in the spindle at {_f(round(rpm))} rpm)")
    elif job.loaded is not None and job.loaded[0] == tool.number:
        why = "spindle back on" if job.loaded[1] is None else "new spindle speed"
        block.lines.append(f"S{_f(round(rpm))} M3  (same tool, {why}: {_f(round(rpm))} rpm)")
    else:
        block.lines += [
            f"(tool change: {tool.label()}, {tool.flutes} flutes)" if tool.kind == "end mill"
            else f"(tool change: {tool.label()})",
            f"T{tool.number} M6",
        ]
        if job.machine.tool_table:
            block.lines.append(f"G43 H{tool.number}  (tool length offset {tool.number} from the machine's tool table)")
        elif job.z_tool != tool.number:
            block.lines.append(f"M0  (PAUSE: re-zero Z on the top of the stock with T{tool.number}, "
                               "then press cycle start)")
        job.z_tool = tool.number
        block.lines.append(f"S{_f(round(rpm))} M3  (spindle on, clockwise, {_f(round(rpm))} rpm)")
    job.loaded = (tool.number, round(rpm))
    _move(block, pos, z=SAFE_Z_MM, comment="safe height")


def _cut_of(part, f, low: float, high: float) -> Cut:
    """How a hole, pocket or slot is cut, read from its cut volume."""
    from .std_cad import DRILL_POINT, exact_bbox

    up = f.axis[2]
    side = 1 if up > 1 - 1e-6 else -1 if up < -1 + 1e-6 else 0
    _, _, z0, _, _, z1 = exact_bbox(f.tool)
    out = Cut(side, z0, z1)
    if side == 0:
        return out
    if f.kind != "bore":
        out.through = z0 <= low + 1e-4 if side == 1 else z1 >= high - 1e-4
        kinds = [e.geomType() for e in _lowest(f.tool).outerWire().Edges()]
        plain = (f.outline == "slot" and f.kind == "slot" or f.outline == "rect" and kinds == ["LINE"] * 4
                 or f.outline == "circle" and set(kinds) == {"CIRCLE"})
        out.outline = f.outline if plain else "any"
        return out
    r = _mm(f.diameter) / 2
    out.through = f.depth is None
    if not out.through:
        tip = r / math.tan(math.radians(DRILL_POINT / 2))
        out.bottom = z0 + tip if side == 1 else z1 - tip
    for face in f.tool.Faces():
        if face.geomType() != "PLANE" or abs(abs(face.normalAt().z) - 1) > 1e-6:
            continue
        area, z = face.Area(), face.Center().z
        if len(face.innerWires()) == 1:
            out.head, out.head_d, out.head_z = "counterbore", 2 * math.sqrt(area / math.pi + r * r), z
        elif not out.head and math.sqrt(area / math.pi) > r + 0.01:
            out.head = "countersink"
    if out.through:
        import cadquery as cq

        x, y = _mm(f.x), _mm(f.y)
        solids = part.shape.val().Solids()
        n = 40
        out.known = not any(s.isInside(cq.Vector(x, y, low + (high - low) * (k + 0.5) / n))
                            for k in range(n) for s in solids)
    return out


def _lowest(solid):
    return min(solid.Faces(), key=lambda f: f.Center().z)


def _side(job: Job) -> int:
    """Which side of the design faces up in this setup: 1 the top, -1 the bottom."""
    return job.mirror[0] * job.mirror[1]


def _reach(job: Job, f, z: float) -> float:
    """A depth in the design as the program's Z in this setup (Z0 is the top of the stock)."""
    return -job.top_extra - (job.high - z if _side(job) == 1 else z - job.low)


def _check_side(job: Job, f) -> None:
    """A feature that does not go through is cut from the side it opens on."""
    c = job.cuts[f.name]
    what = "hole" if f.kind == "bore" else f.kind
    if c.side == 0:
        raise CncError("MACHINING_SETUP_INVALID", f"{what} '{f.name}' is cut into a side of the part, and a "
                       "three-axis program cuts down from the top",
                       help="make it by hand or on a fourth axis, or make it from the top face")
    if not c.known:
        raise CncError("MACHINING_SETUP_INVALID", f"hole '{f.name}' does not go all the way through the part and has "
                       "no depth recorded, so the program cannot tell where to stop",
                       help="give the hole a depth: in cad.hole")
    if not c.through and c.side != _side(job):
        opens = "top" if c.side == 1 else "bottom"
        raise CncError("MACHINING_SETUP_INVALID", f"{what} '{f.name}' is cut into the {opens} face of the design; "
                       f"machine it {'before' if c.side == 1 else 'after'} cnc.flip()")


def _depth(job: Job) -> float:
    """How far below Z0 a through-cut goes: to the bottom of the stock in this setup, plus breakthrough."""
    return job.setup_thickness + BREAKTHROUGH_MM


def _xy(job: Job, f) -> tuple[float, float]:
    """A feature's design position as machine coordinates in the current setup (mirrored after a flip)."""
    return job.mirror[0] * (_mm(f.x) - job.centre[0]), job.mirror[1] * (_mm(f.y) - job.centre[1])


def _plan_drill(job: Job, n: int, s: Step, pos: list[float]) -> Block:
    f = s.feature
    d, hole_d = s.tool.diameter, _mm(f.diameter)
    b = Block(f"STEP {n}: drill hole '{f.name}' ⌀{_tol_text(f.diameter)} with {s.tool.label()}")
    if abs(d - hole_d) > 0.01:
        raise CncError("MACHINING_TOOL_INVALID",
                       f"hole '{f.name}' is ⌀{_f(hole_d)} mm but the drill bit is ⌀{_f(d)} mm",
                       help="use a drill bit of the hole's diameter, or cnc.helical_bore with a smaller end mill")
    if s.peck <= 0:
        raise CncError("MACHINING_SETUP_INVALID", "peck depth must be positive")
    _check_side(job, f)
    x, y = _xy(job, f)
    _tool_change(job, b, s.tool, s.rpm, pos)
    _move(b, pos, x=x, y=y, comment=f"over hole '{f.name}'")
    c = job.cuts[f.name]
    depth = _depth(job) if c.through else -_reach(job, f, c.low if c.side == 1 else c.high)
    z = 0.0
    k = 0
    while z > -depth + 1e-9:
        k += 1
        z = max(z - s.peck, -depth)
        _move(b, pos, z=z, feed=s.feed, comment=f"peck {k} to {_f(-z)} mm deep")
        _move(b, pos, z=1.0, comment="clear chips")
        if z > -depth + 1e-9:
            _move(b, pos, z=z + 0.5, comment="back down near the last depth")
    _move(b, pos, z=SAFE_Z_MM, comment="safe height")
    return b


def _rings(path_r: float, tool_r: float, open_r: float) -> list[float]:
    """The circles that clear a hole, from the inside out: the wall's, and inside it as many as it takes to leave no
    core standing (or none wider than the hole `open_r` already there). A core cut free by a through hole would be a
    loose slug beside a running cutter."""
    inner = max(0.9 * tool_r, open_r + 0.9 * tool_r)
    if path_r - tool_r <= open_r + 1e-9 or path_r <= inner:
        return [path_r]
    n = math.ceil((path_r - inner) / (RING_STEP * 2 * tool_r) - 1e-9)
    return [inner + (path_r - inner) * k / n for k in range(n + 1)]


def _helices(b: Block, s: Step, pos: list[float], x: float, y: float, rings: list[float], depth: float,
             what: str) -> None:
    """Spiral down each ring to `depth`, the innermost first."""
    for i, path_r in enumerate(rings):
        # rings between the first and the wall only widen the hole, so they can go down faster
        pitch = max(s.pitch, RING_PITCH * s.tool.diameter) if 0 < i < len(rings) - 1 else s.pitch
        _move(b, pos, x=x + path_r, y=y, comment=f"start of circle around {what}, radius {_f(path_r)} mm")
        _move(b, pos, z=0.5, comment="just above the stock")
        turns = math.ceil((depth + 0.5) / pitch - 1e-9)  # the helix starts 0.5 mm above the stock
        z = 0.5
        for k in range(turns):
            z = max(z - pitch, -depth)
            b.lines.append(f"G2 X{_f(x + path_r)} Y{_f(y)} Z{_f(z)} I{_f(-path_r)} J0 F{_f(s.feed)}  "
                           f"(helix turn {k + 1}/{turns}, down to {_f(-z)} mm)")
            b.cut_mm += math.hypot(2 * math.pi * path_r, pitch)
        b.lines.append(f"G2 X{_f(x + path_r)} Y{_f(y)} I{_f(-path_r)} J0 F{_f(s.feed)}  "
                       "(one flat circle at full depth)")
        b.cut_mm += 2 * math.pi * path_r
        pos[:] = [x + path_r, y, z]
        _move(b, pos, x=x, y=y, feed=s.feed, comment="move to the hole centre before lifting")
        _move(b, pos, z=SAFE_Z_MM, comment="safe height")


def _check_ring(job: Job, s: Step, path_r: float, hole_d: float, what: str) -> None:
    if path_r <= 0.05:
        raise CncError("MACHINING_TOOL_INVALID",
                       f"the ⌀{_f(s.tool.diameter)} mm end mill is too big to helically bore ⌀{_f(hole_d)} mm "
                       f"{what}", help="use a smaller end mill (roughly 50-70% of the hole diameter)")
    if s.pitch <= 0:
        raise CncError("MACHINING_SETUP_INVALID", "helix pitch must be positive")


def _bore_head(job: Job, s: Step, f, b: Block, pos: list[float], open_r: float) -> None:
    """The counterbore: rings down to its floor, clearing it out to the hole already there."""
    c = job.cuts[f.name]
    x, y = _xy(job, f)
    path_r = c.head_d / 2 - s.tool.diameter / 2
    depth = -_reach(job, f, c.head_z)
    b.lines.append(f"(counterbore ⌀{_f(c.head_d)} mm, floor at Z{_f(-depth)})")
    _helices(b, s, pos, x, y, _rings(path_r, s.tool.diameter / 2, open_r), depth, f"the counterbore of '{f.name}'")


def _plan_helix(job: Job, n: int, s: Step, pos: list[float]) -> Block:
    f = s.feature
    hole_r, tool_r = _mm(f.diameter) / 2, s.tool.diameter / 2
    b = Block(f"STEP {n}: helical bore hole '{f.name}' ⌀{_tol_text(f.diameter)} with {s.tool.label()}")
    path_r = hole_r - tool_r
    _check_ring(job, s, path_r, 2 * hole_r, f"hole '{f.name}'")
    _check_side(job, f)
    c = job.cuts[f.name]
    x, y = _xy(job, f)
    _tool_change(job, b, s.tool, s.rpm, pos)
    rings = _rings(path_r, tool_r, 0.0)
    if len(rings) > 1:
        b.lines.append(f"(the hole is wider than twice the tool: its middle is cleared first, so no "
                       f"⌀{_f(2 * (path_r - tool_r))} mm core is left)")
    _helices(b, s, pos, x, y, rings, _depth(job) if c.through else -_reach(job, f, c.bottom), f"'{f.name}'")
    # a through hole can be bored from either side, its counterbore only from the side it opens on
    own = any(t.op == "counterbore" and t.feature.name == f.name for t in job.steps)
    if c.head == "counterbore" and not own and c.side == _side(job):
        _bore_head(job, s, f, b, pos, hole_r)
    if f.diameter.c:
        from . import tolerance as tol

        r = tol.analyze(f.diameter.n, f.diameter.c)
        band = (r.wc_upper - r.wc_lower) * M_TO_MM
        if band < TIGHT_TOLERANCE_MM:
            job.notes.append(f"Hole '{f.name}' has a {_f(band)} mm tolerance band; helical boring alone is not "
                             "expected to hold that. Plan a finishing pass or ream, and measure it.")
    return b


def _plan_counterbore(job: Job, n: int, s: Step, pos: list[float]) -> Block:
    f = s.feature
    c = job.cuts[f.name]
    b = Block(f"STEP {n}: counterbore hole '{f.name}' with {s.tool.label()}")
    if c.head != "counterbore":
        raise CncError("MACHINING_SETUP_INVALID", f"hole '{f.name}' has no counterbore",
                       help="give it one in cad.hole: counterbore: 6.5 mm, counterbore_depth: 3.4 mm")
    _check_ring(job, s, c.head_d / 2 - s.tool.diameter / 2, c.head_d, f"counterbore of hole '{f.name}'")
    if c.side != _side(job):
        raise CncError("MACHINING_SETUP_INVALID", f"the counterbore of hole '{f.name}' opens on the "
                       f"{'top' if c.side == 1 else 'bottom'} face of the design; machine it "
                       f"{'before' if c.side == 1 else 'after'} cnc.flip()")
    _tool_change(job, b, s.tool, s.rpm, pos)
    _bore_head(job, s, f, b, pos, 0.0)
    return b


def _widest(part):
    """The solid whose lowest face gives the outside of the part: the part itself, or when its bottom face is smaller
    than the part (a chamfered edge, a step) the part above the first height where the section is as wide as it."""
    import cadquery as cq

    from .std_cad import exact_bbox

    whole = part.shape.val()
    x0, y0, z0, x1, y1, z1 = exact_bbox(whole)

    def fits(solid) -> bool:
        a = exact_bbox(_lowest(solid))
        return max(abs(a[0] - x0), abs(a[1] - y0), abs(a[3] - x1), abs(a[4] - y1)) < 0.05

    if fits(whole):
        return whole
    for share in (0.5, 0.25, 0.75, 0.1, 0.9):
        z = z0 + (z1 - z0) * share
        above = whole.intersect(cq.Solid.makeBox(x1 - x0 + 2, y1 - y0 + 2, z1 - z + 1, cq.Vector(x0 - 1, y0 - 1, z)))
        if above.Faces() and fits(above):
            return above
    raise CncError("MACHINING_SETUP_INVALID", "no level of the part is as wide as the whole part, so cutting straight "
                   "down round it would cut into it", help="mill it as a 3-D shape with std.mill3d")


def _outline(solid, offset_mm: float, what: str = ""):
    """Outer outline of a solid's lowest face, offset outward by the tool radius (inward when negative, for a pocket).

    Returns (start_xy, segments, counterclockwise). Each segment is ("line", end_xy) or
    ("arc", end_xy, centre_xy, clockwise). Circular edges stay true arcs, so the G-code
    is a few readable G2/G3 moves instead of hundreds of tiny chords.
    """
    from .cad_shapes import fresh_circle

    try:
        wires = fresh_circle(_lowest(solid).outerWire()).offset2D(offset_mm, "arc")
    except Exception:  # Open CASCADE raises when nothing is left inside
        wires = []
    if offset_mm < 0 and len(wires) != 1:
        raise CncError("MACHINING_TOOL_INVALID", f"the tool is too wide for {what}: "
                       + ("it cannot get through its narrowest part" if wires else "it does not fit inside"),
                       help="use a smaller end mill")
    if not wires:
        raise CncError("CAD_OPERATION_FAILED", "Open CASCADE could not offset the part's outline")
    # an outline whose notch the tool cannot enter gives the notch's own loop too: the outside is the widest
    wire = max(wires, key=lambda w: w.BoundingBox().DiagonalLength)

    def xy(v):
        return (round(v.x, 4), round(v.y, 4))

    # The kernel returns a wire's edges in no guaranteed order or direction, so chain them
    # end-to-end and flip any edge that runs backwards.
    remaining = list(wire.Edges())
    first = remaining.pop(0)
    ordered = [(first, False)]
    cur = xy(first.positionAt(1))
    while remaining:
        best = min(remaining, key=lambda e: min(math.dist(cur, xy(e.positionAt(0))),
                                                math.dist(cur, xy(e.positionAt(1)))))
        flipped = math.dist(cur, xy(best.positionAt(1))) < math.dist(cur, xy(best.positionAt(0)))
        remaining.remove(best)
        ordered.append((best, flipped))
        cur = xy(best.positionAt(0 if flipped else 1))

    segments = []
    start = None
    for edge, flipped in ordered:
        p0, p1 = xy(edge.positionAt(1 if flipped else 0)), xy(edge.positionAt(0 if flipped else 1))
        if start is None:
            start = p0
        kind = edge.geomType()
        if kind == "LINE":
            segments.append(("line", p1))
        elif kind == "CIRCLE":
            c = xy(edge.arcCenter())
            pm = xy(edge.positionAt(0.5))
            cross = (p0[0] - c[0]) * (pm[1] - c[1]) - (p0[1] - c[1]) * (pm[0] - c[0])
            cw = cross < 0
            if math.dist(p0, p1) < 1e-6:  # full circle: split so each arc has a distinct end point
                segments.append(("arc", pm, c, cw))
            segments.append(("arc", p1, c, cw))
        else:  # other curves: short chords, about 1 mm long, the way the chain runs the edge
            n = max(4, int(math.ceil(edge.Length() / 1.0)))
            for i in range(1, n + 1):
                segments.append(("line", xy(edge.positionAt((n - i) / n if flipped else i / n))))
    pts = [start] + [seg[1] for seg in segments]
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:]))
    return start, segments, area > 0


def _mirrored(job: Job, outline):
    """The outline as seen in the current setup: measured from the part's centre, and after a flip with one axis
    mirrored, which also reverses the direction of travel around the part and of every arc."""
    sx, sy = job.mirror
    cx, cy = job.centre
    start, segments, ccw = outline
    turned = sx * sy == -1

    def m(p):
        return (sx * (p[0] - cx), sy * (p[1] - cy))

    segs = [("line", m(seg[1])) if seg[0] == "line" else ("arc", m(seg[1]), m(seg[2]), seg[3] != turned)
            for seg in segments]
    return m(start), segs, ccw != turned


def _from_path(outline, p) -> float:
    """How far a point is from the nearest point of the tool's path."""
    start, segments, _ = outline
    best, a = math.inf, start
    for seg in segments:
        e = seg[1]
        near = min(math.dist(p, a), math.dist(p, e))
        if seg[0] == "line":
            ux, uy = e[0] - a[0], e[1] - a[1]
            l2 = ux * ux + uy * uy
            t = ((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / l2 if l2 > 0 else -1.0
            if 0 <= t <= 1:
                near = math.dist(p, (a[0] + t * ux, a[1] + t * uy))
        else:
            c = seg[2]
            if math.dist(p, c) > 1e-9:
                half = _arc_len(a, seg)
                r = math.dist(a, c)
                q = (c[0] + (p[0] - c[0]) * r / math.dist(p, c), c[1] + (p[1] - c[1]) * r / math.dist(p, c))
                if _arc_len(a, ("arc", q, c, seg[3])) <= half:
                    near = math.dist(p, q)
        best = min(best, near)
        a = e
    return best


def _missed(solid, path, reach: float) -> int:
    """How many of the outline's edges the tool never touches (their middles are further from its path than its
    radius): a gap or an inside corner narrower than the tool."""
    mids = [e.positionAt(0.5) for e in _lowest(solid).outerWire().Edges()]
    return sum(1 for m in mids if _from_path(path, (m.x, m.y)) > reach + 0.02)


def _arc_len(p0, seg) -> float:
    _, e, c, cw = seg
    a0, a1 = math.atan2(p0[1] - c[1], p0[0] - c[0]), math.atan2(e[1] - c[1], e[0] - c[0])
    sweep = (a0 - a1) % (2 * math.pi) if cw else (a1 - a0) % (2 * math.pi)
    return math.dist(p0, c) * sweep


def _pieces(outline):
    """(segment index, distance along the outline where it starts, length, start point) per segment."""
    start, segments, _ = outline
    out, s, p = [], 0.0, start
    for idx, seg in enumerate(segments):
        length = math.dist(p, seg[1]) if seg[0] == "line" else _arc_len(p, seg)
        out.append((idx, s, length, p))
        s += length
        p = seg[1]
    return out, s


def _place_tabs(outline, count: int, span: float, width: float) -> list[tuple[float, float]]:
    """Spread `count` tabs evenly around the outline, each on a straight edge. Returns tab centres (x, y).

    `span` is how far the tool centre lifts along its path for one tab (tab width + tool diameter)."""
    _, segments, _ = outline
    pieces, total = _pieces(outline)
    half = span / 2 + TAB_EDGE_CLEAR_MM
    lines = [(idx, s0, length, p0) for idx, s0, length, p0 in pieces
             if segments[idx][0] == "line" and length >= 2 * half]
    gap = span + 1.0  # centres closer than this would merge two tabs
    chosen: list[tuple[float, int, float, tuple]] = []
    for k in range(count):
        target = (k + 0.5) * total / count
        best = None
        for idx, s0, length, p0 in lines:
            lo, hi = s0 + half, s0 + length - half
            options = [target] + [c + d for c, *_ in chosen for d in (-gap, gap)]
            for want in options:
                c = min(max(want, lo), hi)
                if any(abs(c - o) < gap - 1e-9 for o, *_ in chosen):
                    continue
                if best is None or abs(c - target) < best[0]:
                    best = (abs(c - target), c, idx, s0, p0)
        if best is None:
            straight = sum(length for idx, _, length, _ in pieces if segments[idx][0] == "line")
            raise CncError("MACHINING_SETUP_INVALID",
                           f"cannot fit {count} tabs {_f(width)} mm wide on the straight edges of the outline "
                           f"({_f(straight)} mm of straight edge in all; each tab needs {_f(span + 2 * TAB_EDGE_CLEAR_MM)} mm "
                           "of one edge, counting the tool)",
                           help="use fewer tabs (tabs: 2) or narrower ones (tab_width: 3 mm)")
        _, c, idx, s0, p0 = best
        chosen.append((c, idx, s0, p0))
    out = []
    for c, idx, s0, p0 in sorted(chosen):
        end = segments[idx][1]
        length = math.dist(p0, end)
        t = (c - s0) / length
        out.append((p0[0] + (end[0] - p0[0]) * t, p0[1] + (end[1] - p0[1]) * t))
    return out


def _tab_spans(outline, centres, span: float) -> dict[int, list[tuple[float, float, int]]]:
    """Where the tool lifts on this outline: {segment index: [(from mm, to mm along it, tab number)]}.

    Tab centres are found on the final outline; a roughing outline (offset further out) gets each
    tab at the closest point of its parallel straight edge, so both laps leave the same tab."""
    _, segments, _ = outline
    pieces, _ = _pieces(outline)
    spans: dict[int, list] = {}
    for k, c in enumerate(centres, 1):
        best = None
        for idx, _, length, p0 in pieces:
            if segments[idx][0] != "line" or length < 1e-9:
                continue
            end = segments[idx][1]
            ux, uy = (end[0] - p0[0]) / length, (end[1] - p0[1]) / length
            t = (c[0] - p0[0]) * ux + (c[1] - p0[1]) * uy
            if not span / 2 <= t <= length - span / 2:
                continue
            d = abs((c[0] - p0[0]) * uy - (c[1] - p0[1]) * ux)
            if best is None or d < best[0]:
                best = (d, idx, t)
        assert best is not None, "tab centre has no matching straight edge"
        _, idx, t = best
        spans.setdefault(idx, []).append((t - span / 2, t + span / 2, k))
    return spans


def _lap(b: Block, pos: list[float], outline, feed: float, spans=None, tab_top: float = 0.0) -> None:
    """One trip around the outline at the current depth, lifting to tab_top over each tab span."""
    _, segments, _ = outline
    for idx, seg in enumerate(segments):
        if seg[0] == "line":
            p0, end = (pos[0], pos[1]), seg[1]
            length = math.dist(p0, end)
            z = pos[2]
            for t0, t1, k in sorted((spans or {}).get(idx, [])):
                a = (p0[0] + (end[0] - p0[0]) * t0 / length, p0[1] + (end[1] - p0[1]) * t0 / length)
                e = (p0[0] + (end[0] - p0[0]) * t1 / length, p0[1] + (end[1] - p0[1]) * t1 / length)
                _move(b, pos, x=a[0], y=a[1], feed=feed)
                _move(b, pos, z=tab_top, feed=feed, comment=f"tab {k}: lift over it")
                _move(b, pos, x=e[0], y=e[1], feed=feed)
                _move(b, pos, z=z, feed=feed / 2, comment=f"tab {k}: back down")
            _move(b, pos, x=end[0], y=end[1], feed=feed)
        else:
            _, (ex, ey), (cx, cy), cw = seg
            i, j = cx - pos[0], cy - pos[1]
            b.lines.append(f"{'G2' if cw else 'G3'} X{_f(ex)} Y{_f(ey)} I{_f(i)} J{_f(j)} F{_f(feed)}"
                           f"  (arc, radius {_f(math.hypot(i, j))} mm)")
            b.cut_mm += _arc_len((pos[0], pos[1]), seg)
            pos[:] = [ex, ey, pos[2]]


def _plan_profile(job: Job, n: int, s: Step, pos: list[float]) -> Block:
    b = Block(f"STEP {n}: cut the outside profile with {s.tool.label()}")
    if s.depth_per_pass <= 0:
        raise CncError("MACHINING_SETUP_INVALID", "depth per pass must be positive")
    r = s.tool.diameter / 2
    solid = _widest(job.part)
    path = _outline(solid, r)
    final = _mirrored(job, path)
    rough = _mirrored(job, _outline(solid, r + s.finish)) if s.finish > 0 else final
    depth = _depth(job)
    tab_top, centres, span = 0.0, [], 0.0
    if s.tabs:
        if s.tab_height >= job.setup_thickness - 1e-9:
            raise CncError("MACHINING_SETUP_INVALID",
                           f"tabs {_f(s.tab_height)} mm high do not fit in {_f(job.setup_thickness)} mm of stock",
                           help="use a lower tab_height")
        tab_top = -(job.setup_thickness - s.tab_height)
        span = s.tab_width + s.tool.diameter
        centres = _place_tabs(final, s.tabs, span, s.tab_width)
    _tool_change(job, b, s.tool, s.rpm, pos)
    direction = ("counterclockwise around the part: climb milling with the spindle in M3" if final[2]
                 else "clockwise around the part: conventional milling with the spindle in M3")
    leave = f" plus {_f(s.finish)} mm left for the finishing lap" if s.finish > 0 else ""
    b.lines.append(f"(the tool centre runs {_f(r)} mm outside the part edge{leave}, {direction})")
    if s.tabs:
        b.lines.append(f"({s.tabs} tabs, {_f(s.tab_width)} mm wide: below Z{_f(tab_top)} the tool lifts over them)")
    start = rough[0]
    _move(b, pos, x=start[0], y=start[1], comment="start of the outline")
    passes = math.ceil(depth / s.depth_per_pass - 1e-9)
    rough_spans = _tab_spans(rough, centres, span) if s.tabs else {}
    for k in range(passes):
        z = -min(depth, (k + 1) * s.depth_per_pass)
        _move(b, pos, z=z, feed=s.feed / 2, comment=f"pass {k + 1}/{passes}: plunge to {_f(-z)} mm, half feed")
        _lap(b, pos, rough, s.feed, rough_spans if s.tabs and z < tab_top - 1e-9 else None, tab_top)
    if s.finish > 0:
        b.lines.append(f"(finishing lap: remove the last {_f(s.finish)} mm in one full-depth pass at the final size)")
        _move(b, pos, z=SAFE_Z_MM, comment="safe height")
        _move(b, pos, x=final[0][0], y=final[0][1], comment="start of the final outline")
        _move(b, pos, z=-depth, feed=s.feed / 2, comment=f"plunge to {_f(depth)} mm, half feed")
        _lap(b, pos, final, s.feed, _tab_spans(final, centres, span) if s.tabs else None, tab_top)
    _move(b, pos, z=SAFE_Z_MM, comment="safe height")
    missed = _missed(solid, path, r)
    if missed:
        job.notes.append(f"Step {n} cannot reach {missed} edge{'s' if missed != 1 else ''} of the outline: a gap or "
                         f"inside corner there is narrower than the ⌀{_f(s.tool.diameter)} mm tool. Use a smaller "
                         "end mill, or finish it by hand.")
    if s.tabs:
        low, high = 0.0, s.tab_height
        if job.held is not None:
            low, high = max(low, job.held[0]), min(high, job.held[1])
        job.held = (low, high, s.tab_height, n)
        _check_held(job, f"this second outside profile cuts away the tabs that hold the part (step {n})",
                    "cut the outside profile once, in the last setup")
    else:
        job.held = None
    if s.tabs:
        job.notes.append(f"Step {n} leaves {s.tabs} tabs ({_f(s.tab_width)} mm wide, {_f(s.tab_height)} mm high) "
                         "holding the part in the stock: cut them after the program ends and file the edges flush.")
    else:
        job.notes.append(f"Step {n} cuts all the way through with no tabs: hold the part with double-sided tape or "
                         "a spoilboard clamp layout, or add tabs: 4 to the cnc.profile step.")
    return b


def _check_held(job: Job, what: str, help: str) -> None:
    low, high, asked, _ = job.held
    if high - low < min(MIN_TAB_MM, asked) - 1e-9:
        raise CncError("MACHINING_SETUP_INVALID", what + ": it would come loose while the tool is cutting", help=help)


# ------------------------------------------------------------------ clearing a pocket of any outline


def _monotone(outline) -> list[tuple]:
    """The outline as pieces that only rise or only fall: (start, end, centre or None, which side of the centre)."""
    out = []
    a = outline[0]
    for seg in outline[1]:
        e = seg[1]
        if seg[0] == "line":
            out.append((a, e, None, 0))
        else:
            c, cw = seg[2], seg[3]
            r = math.dist(a, c)
            whole = _arc_len(a, seg) / r if r > 0 else 0.0
            a0 = math.atan2(a[1] - c[1], a[0] - c[0])
            cuts = []  # how far round the arc its highest and lowest points are
            for top in (math.pi / 2, -math.pi / 2):
                t = (a0 - top) % (2 * math.pi) if cw else (top - a0) % (2 * math.pi)
                if 1e-9 < t < whole - 1e-9:
                    cuts.append(t)
            p, t0 = a, 0.0
            for t in sorted(cuts) + [whole]:
                ang = a0 - t if cw else a0 + t
                q = e if t == whole else (c[0] + r * math.cos(ang), c[1] + r * math.sin(ang))
                mid = a0 - (t0 + t) / 2 if cw else a0 + (t0 + t) / 2
                out.append((p, q, c, 1 if math.cos(mid) > 0 else -1))
                p, t0 = q, t
        a = e
    return out


def _x_at(piece, y: float) -> float:
    a, e, c, side = piece
    if c is None:
        return a[0] + (e[0] - a[0]) * (y - a[1]) / (e[1] - a[1])
    r = math.dist(a, c)
    return c[0] + side * math.sqrt(max(r * r - (y - c[1]) ** 2, 0.0))


def _crossings(pieces, y: float) -> list[float]:
    return sorted(_x_at(p, y) for p in pieces if (p[0][1] <= y) != (p[1][1] <= y))


def _clear_between(pieces, p, q) -> bool:
    """Whether the straight move from p to q stays inside the outline (both ends are on it or inside)."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return True
    eps = 1e-3 / length
    for a, e, c, side in pieces:
        hits = []
        if c is None:
            ex, ey = e[0] - a[0], e[1] - a[1]
            det = dx * ey - dy * ex
            if abs(det) > 1e-12:
                t = ((a[0] - p[0]) * ey - (a[1] - p[1]) * ex) / det
                u = ((a[0] - p[0]) * dy - (a[1] - p[1]) * dx) / det
                if -1e-9 <= u <= 1 + 1e-9:
                    hits.append(t)
        else:
            r = math.dist(a, c)
            fx, fy = p[0] - c[0], p[1] - c[1]
            half = (fx * dx + fy * dy) / (length * length)
            rest = half * half - (fx * fx + fy * fy - r * r) / (length * length)
            if rest > 0:
                for t in (-half - math.sqrt(rest), -half + math.sqrt(rest)):
                    x, y = p[0] + t * dx, p[1] + t * dy
                    if min(a[1], e[1]) - 1e-9 <= y <= max(a[1], e[1]) + 1e-9 and (x - c[0]) * side >= -1e-9:
                        hits.append(t)
        if any(eps < t < 1 - eps for t in hits):
            return False
    my = (p[1] + q[1]) / 2
    return sum(1 for x in _crossings(pieces, my) if x < (p[0] + q[0]) / 2 + 1e-6) % 2 == 1


def _rows(pieces, stepover: float) -> list[tuple]:
    """Straight cuts across the inside of the outline, `stepover` apart, each way in turn: ((from), (to))."""
    ys = [y for p in pieces for y in (p[0][1], p[1][1])]
    low, high = min(ys), max(ys)
    n = math.ceil((high - low) / stepover - 1e-9)
    out = []
    for k in range(n):
        y = low + (high - low) * (k + 0.5) / n
        xs = _crossings(pieces, y)
        row = [((a, y), (b, y)) for a, b in zip(xs[0::2], xs[1::2]) if b - a > 1e-6]
        out += row if k % 2 == 0 else [(b, a) for a, b in reversed(row)]
    return out


def _clear_any(job: Job, s: Step, b: Block, pos: list[float], zs: list[float], top: float) -> None:
    """Clear a pocket of any outline: rows across it at each depth, then once round its wall."""
    f = s.feature
    r = s.tool.diameter / 2
    face = _lowest(f.tool) if _side(job) == 1 else None
    if face is None:  # cut from the bottom: the outline is the same at the other end
        face = max(f.tool.Faces(), key=lambda x: x.Center().z)
    if face.innerWires():
        raise CncError("MACHINING_SETUP_INVALID", f"{f.kind} '{f.name}' leaves an island standing inside it, which "
                       "cnc.pocket cannot clear around", help="mill it as a 3-D shape with std.mill3d")
    what = f"{f.kind} '{f.name}'"
    path = _outline(f.tool, -r, what)
    final = _mirrored(job, path)
    rough = _mirrored(job, _outline(f.tool, -(r + s.finish), what)) if s.finish > 0 else final
    pieces = _monotone(rough)
    rows = _rows(pieces, s.stepover)

    def to(x, y, z):
        """Cut straight there when that stays inside the pocket, or lift over."""
        if pos[2] == z and _clear_between(pieces, (pos[0], pos[1]), (x, y)):
            _move(b, pos, x=x, y=y, feed=s.feed)
            return
        _move(b, pos, z=top + 1.0)
        _move(b, pos, x=x, y=y)
        _move(b, pos, z=z, feed=s.feed / 3, comment="plunge")

    _move(b, pos, x=rows[0][0][0] if rows else rough[0][0], y=rows[0][0][1] if rows else rough[0][1])
    for z in zs:
        for p, q in rows:
            to(p[0], p[1], z)
            _move(b, pos, x=q[0], y=q[1], feed=s.feed)
        to(rough[0][0], rough[0][1], z)
        _lap(b, pos, rough, s.feed)
    if s.finish > 0:
        b.lines.append(f"(finishing lap: the last {_f(s.finish)} mm of the walls)")
        _move(b, pos, x=final[0][0], y=final[0][1], feed=s.feed)
        _lap(b, pos, final, s.feed)
    missed = _missed(f.tool, path, r)
    if missed:
        job.notes.append(f"{f.kind.capitalize()} '{f.name}': the tool cannot reach {missed} "
                         f"edge{'s' if missed != 1 else ''} of its outline, which "
                         f"{'are' if missed != 1 else 'is'} in a corner or gap narrower than the "
                         f"⌀{_f(s.tool.diameter)} mm tool. Use a smaller end mill, or finish it by hand.")


def _plan_pocket(job: Job, n: int, s: Step, pos: list[float]) -> Block:
    """Clear a pocket or slot from the inside out at each depth, leaving `finish` on the walls, then one
    finishing lap at full size on the last depth. Plunges at the start point: use a centre-cutting end mill."""
    f = s.feature
    b = Block(f"STEP {n}: clear {f.kind} '{f.name}' with {s.tool.label()}")
    _check_side(job, f)
    c = job.cuts[f.name]
    r = s.tool.diameter / 2
    cx, cy = _xy(job, f)
    w, ln = _mm(f.width), _mm(f.length)
    top = -job.top_extra
    floor = -_depth(job) if c.through else _reach(job, f, c.low if c.side == 1 else c.high)
    smallest = min(w, ln) if c.outline != "slot" else w
    if s.tool.diameter > smallest + 1e-9:
        raise CncError("MACHINING_TOOL_INVALID", f"the ⌀{_f(s.tool.diameter)} mm end mill is wider than {f.kind} "
                       f"'{f.name}' ({_f(smallest)} mm)", help="use a smaller end mill")
    fa = s.finish
    # square loops further apart than this leave points standing between their corners
    stepover = min(s.stepover, 1.4 * r) if c.outline == "rect" else s.stepover
    _tool_change(job, b, s.tool, s.rpm, pos)
    zs, z = [], top
    while z - s.depth_per_pass > floor + 1e-9:
        z -= s.depth_per_pass
        zs.append(z)
    zs.append(floor)
    b.lines.append(f"({len(zs)} depth passes to Z{_f(floor)}; stepover {_f(stepover)} mm"
                   + (f"; {_f(fa)} mm left for a finishing lap)" if fa else ")"))

    if c.outline == "any":
        _clear_any(job, s, b, pos, zs, top)
        _move(b, pos, z=SAFE_Z_MM, comment="safe height")
        return b

    def loops(extra: float):
        """Tool-centre paths from the inside out, the last one `extra` inside the final wall position."""
        out = []
        if f.outline == "rect":
            hx, hy = w / 2 - r - extra, ln / 2 - r - extra
            k = 0
            while hx - k * stepover > -1e-9 and hy - k * stepover > -1e-9:
                out.append(("rect", max(hx - k * stepover, 0.0), max(hy - k * stepover, 0.0)))
                k += 1
            inside = min(out[-1][1], out[-1][2]) if out else 0.0
            if inside > r:  # a wide stepover would leave a strip standing in the middle
                out.append(("rect", out[-1][1] - inside, out[-1][2] - inside))
        else:
            h = (w / 2 - r - extra)
            k = 0
            while h - k * stepover > -1e-9:
                out.append((f.outline, max(h - k * stepover, 0.0)))
                k += 1
            if out and out[-1][1] > r:
                out.append((f.outline, 0.0))
        return list(reversed(out))

    ux, uy = math.cos(f.angle) * job.mirror[0], math.sin(f.angle) * job.mirror[1]
    half = max((ln - w) / 2, 0.0)

    def start_of(loop):
        if loop[0] == "rect":
            return cx + loop[1], cy + loop[2]
        if loop[0] == "circle":
            return cx + loop[1], cy
        return cx - ux * half - uy * loop[1], cy - uy * half + ux * loop[1]

    def cut(loop):
        if loop[0] == "rect":
            hx, hy = loop[1], loop[2]
            for px, py in ((cx - hx, cy + hy), (cx - hx, cy - hy), (cx + hx, cy - hy), (cx + hx, cy + hy)):
                _move(b, pos, x=px, y=py, feed=s.feed)
            return
        rho = loop[1]
        if loop[0] == "circle":
            if rho < 1e-9:
                return
            for ex, i in ((cx - rho, -rho), (cx + rho, rho)):
                b.lines.append(f"G3 X{_f(ex)} Y{_f(cy)} I{_f(i)} J0 F{_f(s.feed)}  (arc, radius {_f(rho)} mm)")
                b.cut_mm += math.pi * rho
                pos[:] = [ex, cy, pos[2]]
            return
        # slot: an obround of half-width rho around the centre line
        p1 = (cx - ux * half, cy - uy * half)
        p2 = (cx + ux * half, cy + uy * half)
        nx, ny = -uy * rho, ux * rho
        _move(b, pos, x=p2[0] + nx, y=p2[1] + ny, feed=s.feed)
        if rho > 1e-9:
            b.lines.append(f"G2 X{_f(p2[0] - nx)} Y{_f(p2[1] - ny)} I{_f(-nx)} J{_f(-ny)} F{_f(s.feed)}  "
                           f"(arc, radius {_f(rho)} mm)")
            b.cut_mm += math.pi * rho
            pos[:] = [p2[0] - nx, p2[1] - ny, pos[2]]
            _move(b, pos, x=p1[0] - nx, y=p1[1] - ny, feed=s.feed)
            b.lines.append(f"G2 X{_f(p1[0] + nx)} Y{_f(p1[1] + ny)} I{_f(nx)} J{_f(ny)} F{_f(s.feed)}  "
                           f"(arc, radius {_f(rho)} mm)")
            b.cut_mm += math.pi * rho
            pos[:] = [p1[0] + nx, p1[1] + ny, pos[2]]
        else:
            _move(b, pos, x=p1[0], y=p1[1], feed=s.feed)

    rough = loops(fa)
    for z in zs:
        sx, sy = start_of(rough[0])
        _move(b, pos, x=sx, y=sy)
        _move(b, pos, z=top + 1.0)
        _move(b, pos, z=z, feed=s.feed / 3, comment="plunge")
        for lp in rough:
            sx, sy = start_of(lp)
            _move(b, pos, x=sx, y=sy, feed=s.feed)
            cut(lp)
    if fa > 0:
        final = loops(0.0)[-1]
        sx, sy = start_of(final)
        b.lines.append(f"(finishing lap: the last {_f(fa)} mm of the walls)")
        _move(b, pos, x=sx, y=sy, feed=s.feed)
        cut(final)
    _move(b, pos, z=SAFE_Z_MM, comment="safe height")
    if c.outline == "rect":
        job.notes.append(f"The inside corners of {f.kind} '{f.name}' come out with the tool's radius, {_f(r)} mm.")
    return b


def _plan_flip(job: Job, n: int, s: Step, pos: list[float]) -> Block:
    """End this setup and start the next with the part turned over."""
    job.setup += 1
    b = Block(f"STEP {n}: turn the part over for setup {job.setup}")
    swap = "left and right edges swap" if s.about == "y" else "front and back edges swap"
    b.lines.append("M5  (spindle off)")
    _move(b, pos, z=SAFE_Z_MM, comment="safe height")
    b.lines.append(f"M0  (PAUSE: turn the part over about the {s.about.upper()} axis, {swap}. Clamp it, set X0 Y0 "
                   "at the part centre and Z0 on the new top, then press cycle start)")
    if s.about == "y":
        job.mirror = (-job.mirror[0], job.mirror[1])
        b.lines.append("(from here on X is mirrored: a feature 10 mm right of the part's centre is cut at X-10)")
    else:
        job.mirror = (job.mirror[0], -job.mirror[1])
        b.lines.append("(from here on Y is mirrored: a feature 10 mm behind the part's centre is cut at Y-10)")
    job.top_extra, job.bottom_extra = job.bottom_extra, job.top_extra
    job.setup_thickness = job.thickness
    if job.held is not None:
        low, high, asked, step = job.held
        job.held = (job.thickness - high, job.thickness - low, asked, step)
    if job.loaded is not None:
        job.loaded = (job.loaded[0], None)  # same tool, spindle stopped; Z0 was just set with it
        job.z_tool = job.loaded[0]
    return b


def _of_name(name: str, wanted: str) -> bool:
    """Whether a hole is one of those called `wanted`: the hole itself, or one of a pattern (bolts_1, bolts_2, ...)."""
    return name == wanted or (name.startswith(wanted + "_") and name[len(wanted) + 1:].isdigit())


def _expand_holes(job: Job) -> list[Step]:
    """Replace each cnc.holes(...) step with one step per hole its tool can make: a drill makes the holes of its own
    size, an end mill the ones it fits inside. A step with a name makes only the holes of that name. Holes with a step of their own are left to it, and so are holes the
    setup cannot reach; the setup sheet lists whatever is left."""
    out: list[Step] = []
    bores = [f for f in job.part.features.values() if f.kind == "bore"]
    own = {s.feature.name for s in job.steps if s.op in ("drill", "helical_bore")}
    taken = set(own)
    side = 1
    for s in job.steps:
        if s.op == "flip":  # a through hole may be made again from the other side
            side = -side
            taken = set(own)
        if s.op != "holes":
            out.append(s)
            continue
        if not bores:
            raise CncError("MACHINING_SETUP_INVALID", "cnc.holes found no holes on the part")

        group = [f for f in bores if not s.about or _of_name(f.name, s.about)]
        if not group:
            raise CncError("FEATURE_REFERENCE_INVALID", f"cnc.holes: the part has no holes named '{s.about}'",
                           help="its holes: " + ", ".join(f.name for f in bores)
                           + ". A pattern is named without its numbers: bolts for bolts_1, bolts_2, ...")

        def fits(f) -> bool:
            d = _mm(f.diameter)
            return abs(d - s.tool.diameter) <= 0.01 if s.tool.kind == "drill" else (d - s.tool.diameter) / 2 > 0.05

        mine = [f for f in group if f.name not in taken and fits(f) and job.cuts[f.name].side != 0
                and job.cuts[f.name].known and (job.cuts[f.name].through or job.cuts[f.name].side == side)]
        if not mine:
            left = ", ".join(f"'{f.name}' ⌀{_f(_mm(f.diameter))} mm" for f in group if f.name not in taken)
            raise CncError("MACHINING_TOOL_INVALID", f"cnc.holes with {s.tool.label()} has no hole to make here: "
                           + (f"none of the holes left suits it from this side ({left})" if left
                              else "every hole already has a step"),
                           help="a drill makes holes of its own diameter; an end mill makes holes wider than itself")
        for f in mine:
            taken.add(f.name)
            defaults: list[str] = []
            if s.tool.kind == "drill":
                peck = DEFAULT_PECK * s.tool.diameter
                defaults.append(f"peck {_f(peck)} mm (default: {DEFAULT_PECK * 100:g}% of tool ⌀)")
                out.append(Step("drill", s.tool, s.rpm, s.feed, feature=f, peck=peck, defaults=defaults))
            else:
                pitch = DEFAULT_PITCH * s.tool.diameter
                defaults.append(f"pitch {_f(pitch)} mm (default: {DEFAULT_PITCH * 100:g}% of tool ⌀)")
                out.append(Step("helical_bore", s.tool, s.rpm, s.feed, feature=f, pitch=pitch, defaults=defaults))
    return out


def _left_uncut(job: Job) -> list[str]:
    """What the plan leaves: features no step cuts, counterbores and countersinks, threads to tap."""
    cut: dict[str, set] = {}
    side = 1
    for s in job.steps:
        if s.op == "flip":
            side = -side
        if s.feature is not None:
            ops = cut.setdefault(s.feature.name, set())
            ops.add(s.op)
            if s.op == "helical_bore" and side == job.cuts[s.feature.name].side:
                ops.add("counterbore")
    features = [f for f in job.part.features.values() if f.name in job.cuts]
    whole = [f for f in features if f.name not in cut]
    notes = []
    if whole:
        def named(f):
            size = f" ⌀{_f(_mm(f.diameter))} mm" if f.kind == "bore" else ""
            where = " (in a side of the part)" if job.cuts[f.name].side == 0 else ""
            return f"{'hole' if f.kind == 'bore' else f.kind} '{f.name}'{size}{where}"

        notes.append("No step cuts " + ", ".join(named(f) for f in whole)
                     + ". Add a step for each, or make them another way.")
    for f in features:
        if f.kind != "bore" or f.name not in cut:
            continue
        c = job.cuts[f.name]
        if c.head == "counterbore" and "counterbore" not in cut[f.name]:
            notes.append(f"No step cuts the ⌀{_f(c.head_d)} mm counterbore of hole '{f.name}'. Add cnc.counterbore for "
                         "it, in the setup where it faces up.")
        if c.head == "countersink":
            notes.append(f"Hole '{f.name}' has a countersink, which this program does not cut: cut it with a "
                         "countersink bit.")
        if f.thread:
            notes.append(f"Hole '{f.name}' is tapped {f.thread[0]}: this program only makes the hole. Tap it "
                         "afterwards.")
    return notes


def _plan_face(job: Job, n: int, s: Step, pos: list[float]) -> Block:
    """Zig-zag across the stock, stepping down to the top of the part."""
    st = job.stock
    remove = job.top_extra
    side = "top" if job.setup % 2 == 1 else "other side"
    b = Block(f"STEP {n}: face the stock down {_f(remove)} mm to the {side} of the part with {s.tool.label()}")
    if remove <= 1e-6:
        b.lines.append("(nothing to face: this side is already at the part's surface)")
        return b
    job.thickness -= remove
    job.top_extra = 0.0
    if job.held is not None:
        low, high, asked, step = job.held
        job.held = (low, min(high, job.thickness), asked, step)
        _check_held(job, f"facing this side cuts away the tabs that hold the part: step {step} left them in the "
                    f"{_f(remove)} mm this step removes", "cut the outline last (put cnc.profile after cnc.flip() and "
                    f"this cnc.face), or make the tabs taller: tab_height: {_f(remove + asked)} mm")
        if job.held[1] < high - 1e-9:
            job.notes.append(f"Step {n} faces the tabs from step {step} down to {_f(job.held[1] - low)} mm thick.")
    if s.stepover <= 0 or s.stepover > s.tool.diameter:
        raise CncError("MACHINING_SETUP_INVALID",
                       f"stepover must be between 0 and the tool diameter ({_f(s.tool.diameter)} mm)")
    r = s.tool.diameter / 2
    x0, x1 = -st.size[0] / 2 - r, st.size[0] / 2 + r
    y0, y1 = -st.size[1] / 2, st.size[1] / 2
    rows = max(1, math.ceil((y1 - y0) / s.stepover - 1e-9)) + 1
    max_depth = DEFAULT_PASS * s.tool.diameter
    layers = max(1, math.ceil(remove / max_depth - 1e-9))
    _tool_change(job, b, s.tool, s.rpm, pos)
    b.lines.append(f"(rows {_f(s.stepover)} mm apart, {layers} layer{'s' if layers != 1 else ''} of up to {_f(max_depth)} mm)")
    for layer in range(1, layers + 1):
        z = -min(remove, layer * max_depth)
        _move(b, pos, x=x0, y=y0, comment=f"layer {layer}/{layers}: start corner")
        _move(b, pos, z=z, feed=s.feed / 2, comment=f"down to {_f(-z)} mm, half feed")
        for row in range(rows):
            y = min(y0 + row * s.stepover, y1)
            if row:
                _move(b, pos, y=y, feed=s.feed)
            _move(b, pos, x=x1 if row % 2 == 0 else x0, feed=s.feed)
        _move(b, pos, z=SAFE_Z_MM, comment="safe height")
    return b


def plan(job: Job) -> Job:
    """Check the setup and resolve every step into G-code blocks. Raises CncError on any problem."""
    part, st, m = job.part, job.stock, job.machine
    from .std_cad import exact_bbox

    x0, y0, job.low, x1, y1, job.high = exact_bbox(part.shape.val())
    job.centre = tuple(round(c + 1e-9, 4) + 0.0 for c in ((x0 + x1) / 2, (y0 + y1) / 2))
    job.cuts = {f.name: _cut_of(part, f, job.low, job.high) for f in part.features.values()
                if f.kind in ("bore", "pocket", "slot") and f.tool is not None}
    job.steps = _expand_holes(job)
    px, py, pz = part.bbox_mm()
    if px > st.size[0] + 1e-6 or py > st.size[1] + 1e-6 or pz > st.size[2] + 1e-6:
        raise CncError("MACHINING_SETUP_INVALID",
                       f"the part ({_f(px)} × {_f(py)} × {_f(pz)} mm) does not fit in the stock "
                       f"({_f(st.size[0])} × {_f(st.size[1])} × {_f(st.size[2])} mm)",
                       help="use cnc.stock_for(part, margin: 5 mm, material: ...) to size the stock automatically")
    if st.extra_bottom > st.size[2] - pz + 1e-6:
        raise CncError("MACHINING_SETUP_INVALID", f"the stock has {_f(st.extra_bottom)} mm below the part but is only "
                       f"{_f(st.size[2] - pz)} mm thicker than it")
    for i, (need, have) in enumerate(zip(st.size, m.travel)):
        if need > have + 1e-6:
            raise CncError("MACHINING_SETUP_INVALID",
                           f"the stock's {'XYZ'[i]} size ({_f(need)} mm) exceeds {m.name}'s travel ({_f(have)} mm)")
    used: dict[int, Tool] = {}
    for k, s in enumerate(job.steps, 1):
        if s.tool is None:
            continue
        if s.rpm > m.max_rpm + 1e-6:
            raise CncError("MACHINING_SETUP_INVALID",
                           f"step {k} asks for {_f(round(s.rpm))} rpm; {m.name} tops out at {_f(round(m.max_rpm))} rpm")
        if s.feed > m.max_feed + 1e-6:
            raise CncError("MACHINING_SETUP_INVALID",
                           f"step {k} asks for a feed of {_f(s.feed)} mm/min; {m.name} allows {_f(m.max_feed)} mm/min")
        prev = used.get(s.tool.number)
        if prev is not None and (prev.diameter != s.tool.diameter or prev.kind != s.tool.kind):
            raise CncError("MACHINING_TOOL_INVALID", f"tool number T{s.tool.number} is used for two different tools "
                           f"({prev.label()} and {s.tool.label()})")
        used[s.tool.number] = s.tool
    if job.steps and job.steps[0].op == "flip":
        raise CncError("MACHINING_SETUP_INVALID", "the plan starts with cnc.flip(): there is nothing to turn over yet",
                       help="clamp the stock the way the first setup needs it and remove the first cnc.flip()")
    pos = [0.0, 0.0, SAFE_Z_MM]
    job.blocks = []
    job.loaded = None
    job.thickness = job.setup_thickness = st.size[2]
    job.bottom_extra = st.extra_bottom
    job.top_extra = st.size[2] - pz - st.extra_bottom
    job.mirror, job.setup = (1, 1), 1
    first = next((s.tool for s in job.steps if s.tool is not None), None)
    job.z_tool = first.number if first else None  # Z0 is set with the first tool during setup
    job.held = None
    planners = {"drill": _plan_drill, "helical_bore": _plan_helix, "counterbore": _plan_counterbore, "profile": _plan_profile, "face": _plan_face,
                "flip": _plan_flip, "pocket": _plan_pocket}
    for k, s in enumerate(job.steps, 1):
        block = planners[s.op](job, k, s, pos)
        block.step = s
        job.blocks.append(block)
    left = job.thickness - pz
    if left > 1e-6:
        fix = ("add a cnc.face step" if job.top_extra > 1e-6
               else f"the extra {_f(job.bottom_extra)} mm is on the side facing the table: add cnc.flip() and "
                    "then a cnc.face step, or face that side before the last flip")
        job.notes.append(f"The stock is still {_f(left)} mm thicker than the part at the end of the plan: the part "
                         f"will come out thicker than designed ({fix}).")
    job.notes += _left_uncut(job)
    rapid = sum(b.rapid_mm for b in job.blocks)
    cut_min = sum(b.cut_mm / b.step.feed for b in job.blocks if b.step.feed > 0)
    tools = [s.tool.number for s in job.steps if s.tool is not None]
    tool_changes = sum(1 for a, b in zip([None] + tools, tools) if a != b)
    flips = sum(1 for s in job.steps if s.op == "flip")
    # rapids ~5 m/min, ~30 s per tool change, ~5 min to turn the part over and re-zero
    job.minutes = cut_min + rapid / 5000.0 + 0.5 * tool_changes + 5.0 * flips
    job.gcode = emit(job)
    job.sheet = setup_sheet(job)
    return job


def emit(job: Job) -> str:
    st = job.stock
    head = [
        "%",
        f"(Da Ponte machining program: {job.name})",
        f"(Stock: {_f(st.size[0])} x {_f(st.size[1])} x {_f(st.size[2])} mm {st.material})",
        f"(Part features: {', '.join(job.part.features) or 'none'})",
        f"(Machine: {job.machine.name})",
        "(Origin: X0 Y0 = centre of the part, Z0 = top of the stock)",
        *([f"({_design_origin(job)})"] if job.centre != (0.0, 0.0) else []),
        _tool_length_text(job, gcode=True),
        "(Units: millimetres. Generated from Da Ponte source; edit the .dp file, not this file.)",
        "",
        "G21  (units: millimetres)",
        "G90  (absolute positioning)",
        "G17  (XY plane for arcs)",
        "G54  (work offset 1)",
        f"G0 Z{_f(SAFE_Z_MM)}  (lift to safe height before moving)",
    ]
    if job.machine.dialect == "linuxcnc":
        head.insert(head.index("G54  (work offset 1)") + 1, "G64 P0.01  (LinuxCNC: blend corners within 0.01 mm)")
        head.insert(head.index("G21  (units: millimetres)") + 1, "G40  (cutter radius compensation off)")
    body = []
    for blk in job.blocks:
        body += ["", f"({blk.title})"] + blk.lines
    tail = ["", "(END)", "M5  (spindle off)", f"G0 Z{_f(SAFE_Z_MM)}", "M30  (end of program)", "%"]
    return "\n".join(head + body + tail) + "\n"


def _design_origin(job: Job) -> str:
    return (f"The design's own X0 Y0 is at X{_f(-job.centre[0])} Y{_f(-job.centre[1])} from there: every position in "
            "this program is measured from the part's centre")


def _tool_length_text(job: Job, gcode: bool = False) -> str:
    if job.machine.tool_table:
        text = ("Tool lengths: from the machine's tool table, G43 H = tool number. Measure every tool into "
                "the table before running")
    else:
        first = next((s.tool for s in job.steps if s.tool is not None), None)
        text = (f"Tool lengths: set Z0 with {f'T{first.number}' if first else 'the first tool'}; the program "
                "pauses with M0 after each later tool change so you can re-zero Z. Set tool_length_offsets: true "
                "on cnc.machine if your machine has a tool table")
    return f"({text})" if gcode else f"- {text}"


def setup_sheet(job: Job) -> str:
    st, m = job.stock, job.machine
    tools = {}
    for s in job.steps:
        if s.tool is not None:
            tools[s.tool.number] = s.tool
    lines = [
        f"# Setup sheet: {job.name}",
        "",
        "Generated by Da Ponte from the source plan. Check every item before running the machine.",
        "",
        "## Stock and origin",
        f"- Stock: {_f(st.size[0])} × {_f(st.size[1])} × {_f(st.size[2])} mm, {st.material}",
        "- Work origin (G54): X0 Y0 at the **centre of the part**, Z0 on the **top of the stock**",
        *([f"- {_design_origin(job)}"] if job.centre != (0.0, 0.0) else []),
        f"- Through-cuts go {_f(BREAKTHROUGH_MM)} mm below the stock: use a spoilboard",
        f"- Machine: {m.name} (travel {_f(m.travel[0])} × {_f(m.travel[1])} × {_f(m.travel[2])} mm)",
        _tool_length_text(job),
    ]
    if st.extra_bottom > 0:
        lines.append(f"- The stock has {_f(st.extra_bottom)} mm extra below the part: it is faced off after the flip")
    if job.setup > 1:
        lines.append(f"- {job.setup} setups: the program stops (M0) at each cnc.flip() step with instructions. "
                     "After a flip, re-set X0 Y0 at the part centre and Z0 on the new top")
    lines += [
        "",
        "## Tools",
        "| Tool | Type | Diameter |",
        "|---|---|---|",
    ]
    for num in sorted(tools):
        t = tools[num]
        lines.append(f"| T{num} | {t.kind}{f' ({t.flutes} flutes)' if t.kind == 'end mill' else ''} | {_f(t.diameter)} mm |")
    lines += ["", "## Steps", "| # | What | Tool | Spindle | Feed | Defaults used |", "|---|---|---|---|---|---|"]
    for k, (s, b) in enumerate(zip(job.steps, job.blocks), 1):
        what = b.title.split(": ", 1)[1].split(" with ")[0]
        used = "; ".join(s.defaults) or "none"
        if s.tool is None:
            lines.append(f"| {k} | {what} | — | — | — | {used} |")
            continue
        lines.append(f"| {k} | {what} | T{s.tool.number} | {_f(round(s.rpm))} rpm | {_f(s.feed)} mm/min | {used} |")
    lines += ["", f"Estimated run time: about {math.ceil(job.minutes)} min (cutting moves, rapids, tool changes and turning the part over).",
              ""]
    if job.notes:
        lines.append("## Notes")
        lines += [f"- {n}" for n in job.notes]
        lines.append("")
    lines += ["## Not checked", "- Fixture and clamp collisions, cutting forces, chatter and tool deflection are not "
              "modelled (spec 10.5).", ""]
    return "\n".join(lines)


def verify_gcode(text: str, travel: tuple[float, float, float]) -> list[str]:
    """Independent re-read of emitted G-code (spec B08): modal setup present, every position finite and
    within the machine's travel measured from the centred origin. Returns a list of problems."""
    problems = []
    words = {w for line in text.splitlines() for w in line.split("(")[0].split()}
    for need in ("G21", "G90", "G17", "G54", "M30"):
        if need not in words:
            problems.append(f"missing {need}")
    # Da Ponte's paths are tool-centre paths: cutter radius compensation would offset them a second time (B09).
    for n, line in enumerate(text.splitlines(), 1):
        code = line.split("(")[0].split()
        for comp in ("G41", "G42", "G41.1", "G42.1"):
            if comp in code:
                problems.append(f"line {n}: {comp} turns on cutter radius compensation, but this program's paths "
                                "already follow the tool centre, so the cut would be shifted by the tool radius "
                                "twice (duplicate radius compensation)")
    pos = {"X": 0.0, "Y": 0.0, "Z": SAFE_Z_MM}
    modal = {"feed": None, "spindle": False}  # modal state an interpreter carries from line to line
    for n, line in enumerate(text.splitlines(), 1):
        depth = 0
        for ch in line:  # G-code comments cannot nest: "(a (b))" ends at the first ")" on many controllers
            depth += (ch == "(") - (ch == ")")
            if depth > 1 or depth < 0:
                problems.append(f"line {n}: nested or unbalanced parentheses in a comment")
                break
        code = line.split("(")[0].strip()
        if not code or code == "%":
            continue
        before = dict(pos)
        words = code.split()
        offsets = {}
        if "M3" in words or "M4" in words:
            modal["spindle"] = True
        if "M5" in words:
            modal["spindle"] = False
        for word in words:
            if word.startswith("F"):
                try:
                    modal["feed"] = float(word[1:])
                except ValueError:
                    problems.append(f"line {n}: bad number {word}")
        if words and words[0] in ("G1", "G2", "G3"):
            if modal["feed"] is None:
                problems.append(f"line {n}: {words[0]} before any feed rate (F) was set")
            if not modal["spindle"]:
                problems.append(f"line {n}: {words[0]} cutting move with the spindle off")
        for word in words:
            letter, val = word[0], word[1:]
            if letter in "XYZIJ":
                try:
                    num = float(val)
                except ValueError:
                    problems.append(f"line {n}: bad number {word}")
                    continue
                if letter in "XYZ":
                    pos[letter] = num
                else:
                    offsets[letter] = num
        if words and words[0] in ("G2", "G3"):
            # An arc's start and end must be the same distance from its centre (I, J are relative to the start).
            cx, cy = before["X"] + offsets.get("I", 0.0), before["Y"] + offsets.get("J", 0.0)
            r0 = math.hypot(before["X"] - cx, before["Y"] - cy)
            r1 = math.hypot(pos["X"] - cx, pos["Y"] - cy)
            if abs(r0 - r1) > 0.01:
                problems.append(f"line {n}: arc radius changes from {_f(r0)} to {_f(r1)} mm")
            if r0 < 1e-6:
                problems.append(f"line {n}: arc has zero radius")
        for i, ax in enumerate("XYZ"):
            if not math.isfinite(pos[ax]):
                problems.append(f"line {n}: non-finite {ax}")
            limit = travel[i] / 2 if ax != "Z" else travel[2]
            if abs(pos[ax]) > limit + 1e-6:
                problems.append(f"line {n}: {ax}{_f(pos[ax])} is outside the machine travel")
    return problems


# ------------------------------------------------------------------ checker and evaluator hooks
# (registered in domains.py; the checker and evaluator dispatch here)

from . import typesys as T
from . import units as _units
from .syntax import ArrayLit

T.NAMEABLE_OPAQUE.add("Job")  # so a library written in Da Ponte (std.lathe) can return one


def ret_type(ck, fn: str, bound: dict, e):
    if fn in ("end_mill", "drill_bit"):
        return T.OpaqueType("Tool")
    if fn in ("machine", "stock"):
        return T.OpaqueType(fn.capitalize())
    if fn == "stock_for":
        return T.OpaqueType("Stock")
    if fn in ("drill", "helical_bore", "counterbore"):
        hole_arg, hole_t = bound["hole"]
        if hole_t.kind not in ("", "bore"):  # type: ignore[attr-defined]
            ck.diags.error("TYPE_MISMATCH", f"cnc.{fn}: '{hole_t.feature}' is a {hole_t.kind}, not a bore",  # type: ignore[attr-defined]
                           hole_arg.span, help="drill, helical_bore and counterbore machine round holes made with cad.hole")
            return T.ERROR
        return T.OpaqueType("Step", hole_t.feature)  # type: ignore[attr-defined]
    if fn == "pocket":
        f_arg, f_t = bound["feature"]
        if f_t.kind not in ("pocket", "slot"):  # type: ignore[attr-defined]
            ck.diags.error("TYPE_MISMATCH", f"cnc.pocket: '{f_t.feature}' is a {f_t.kind or 'bore'}, not a pocket or slot",  # type: ignore[attr-defined]
                           f_arg.span, help="cnc.pocket clears features made with cad.pocket or cad.slot")
            return T.ERROR
        return T.OpaqueType("Step", f_t.feature)  # type: ignore[attr-defined]
    if fn in ("profile", "face", "holes", "flip"):
        return T.OpaqueType("Step")
    if fn == "estimated_time":
        return T.QType(_units.dim(T=1))
    if fn == "program":
        return T.OpaqueType("Job")
    # job: every hole a step machines must be a feature of the part being made (spec 10.6, 7.3)
    part: T.PartType = bound["part"][1]  # type: ignore[assignment]
    steps_arg = bound["steps"][0]
    if isinstance(steps_arg.value, ArrayLit):
        for item in steps_arg.value.items:
            st = ck.node_types.get(id(item))
            if isinstance(st, T.OpaqueType) and st.detail and st.detail not in part.features:
                ck.diags.error(
                    "FEATURE_REFERENCE_INVALID",
                    f"this step machines feature '{st.detail}', which the job's part does not have",
                    item.span, notes=[f"features of the part: {', '.join(sorted(part.features)) or 'none'}"],
                )
                return T.ERROR
    return T.OpaqueType("Job")


def call(ev, fn: str, e, env, owner):
    from .evaluator import (MECH_OPS, Q, Vec3, _fail, qadd, qmul)  # noqa: F401
    from dataclasses import replace  # noqa: F401
    from . import units  # noqa: F401
    from . import std_cnc as cnc

    a = ev._bind_std(cnc.SIGNATURES[fn], e, env, owner)
    try:
        if fn == "job":
            name = owner.qualified if owner is not None else "job"
            return cnc.plan(cnc.Job(name, a["part"], a["stock"], a["machine"], list(a["steps"])))  # type: ignore[arg-type]
        if fn == "estimated_time":
            return Q(a["job"].minutes * 60.0, units.dim(T=1), None, units.lookup("min"))  # type: ignore[union-attr]
        if fn == "program":
            count = a["steps"].n
            if count != int(count) or count < 0:
                raise cnc.CncError("MACHINING_SETUP_INVALID", f"a program's steps are a whole number, not {count:g}")
            if a["minutes"].n < 0:
                raise cnc.CncError("MACHINING_SETUP_INVALID", "a program's run time cannot be negative")
            return cnc.Program(a["gcode"], a["sheet"], a["minutes"].n / 60.0, int(count))  # type: ignore[arg-type]
        return cnc.make(fn, a, owner.qualified if owner else "")
    except cnc.CncError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
