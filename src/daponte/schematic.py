"""Schematics from a description of a circuit (roadmap item 173): parts from KiCad's own libraries, nets by pin,
every pin accounted for; written as a KiCad schematic, then proven by KiCad: its electrical rules check, and its
netlist read back, which must be exactly the nets declared.

Layout. Each part (each unit of a multi-unit part) sits on a grid with room for its labels; every pin has a short
wire out along its own direction to a net label (unused pins get a no-connect flag). Every connection is a label, so
nothing depends on how wires would be routed, and KiCad joins labels of one name into one net.
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
import uuid as _uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import kicad_lib as K

GRID = 1.27
STUB = 2.54
CHAR = 1.05  # mm per character of a 1.27 mm label, roughly
SHEETS = [("A4", 297, 210), ("A3", 420, 297), ("A2", 594, 420), ("A1", 841, 594), ("A0", 1189, 841)]


class SchematicError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.help = help


@dataclass
class Part:
    ref: str
    symbol: K.Symbol
    footprint: str
    value: str
    on_board: bool = True  # False: wired to the board but not on it (a servo, a motor): no footprint, no pads
    sheet: str = ""  # the subsystem's sheet it is drawn on (a schematic of several sheets); "" is the only sheet

    @property
    def units(self) -> int:
        return self.symbol.units


@dataclass
class Net:
    name: str
    pins: list            # "U1.SDA", "U1.4", "U1.GND*"
    driven: bool = False  # power enters here from outside the schematic (a connector, a battery): PWR_FLAG
    voltage: tuple | None = None  # (lowest, highest) volts the net sits at, when declared


@dataclass
class Rating:
    """A pin's absolute maximum voltage, from its part's datasheet (roadmap item 173c)."""
    pin: str  # "U2.VDD"
    max: float  # V


# Logic families: the levels an output guarantees (VOH at least, VOL at most) and an input needs (VIH at least,
# VIL at most), and the most an input stands (its absolute maximum), in volts, from the JEDEC standards (JESD8)
LOGIC_FAMILIES = {
    "lvcmos33": {"voh": 2.4, "vol": 0.4, "vih": 2.0, "vil": 0.8, "vmax": 3.6, "high": 3.3},
    "lvcmos25": {"voh": 1.7, "vol": 0.7, "vih": 1.7, "vil": 0.7, "vmax": 2.75, "high": 2.5},
    "lvcmos18": {"voh": 1.35, "vol": 0.45, "vih": 1.17, "vil": 0.63, "vmax": 1.98, "high": 1.8},
    "ttl5": {"voh": 2.4, "vol": 0.4, "vih": 2.0, "vil": 0.8, "vmax": 5.5, "high": 5.0},
    "cmos5": {"voh": 4.4, "vol": 0.5, "vih": 3.5, "vil": 1.5, "vmax": 5.5, "high": 5.0},
}


@dataclass
class Logic:
    """A signal pin's logic family and direction (roadmap item 173c)."""
    pin: str  # "U1.IO5"
    family: str  # a key of LOGIC_FAMILIES
    direction: str  # "output" | "input"


@dataclass
class Circuit:
    name: str
    title: str
    parts: list
    nets: list
    unused: list = field(default_factory=list)
    ratings: list = field(default_factory=list)  # [Rating]
    logic: list = field(default_factory=list)  # [Logic]

    def part(self, ref):
        for p in self.parts:
            if p.ref == ref:
                return p
        return None


# ---------------------------------------------------------------- resolving pins

def resolve(c: Circuit, text: str) -> list:
    """(part, [Pin, ...]) for "U1.4", "U1.SDA" or "U1.GND*" (every pin named GND). A stacked pin brings all its
    numbers. Raises SchematicError with what was meant."""
    if "." not in text:
        raise SchematicError(f"'{text}' is not a pin: write PART.PIN, e.g. U1.4 or U1.SDA")
    ref, pin = text.split(".", 1)
    part = c.part(ref)
    if part is None:
        raise SchematicError(f"'{text}': there is no part {ref}")
    pins = part.symbol.pins
    every = pin.endswith("*")
    key = pin[:-1] if every else pin
    by_num = [p for p in pins if p.number == key]
    if by_num and not every:
        found = by_num
    else:
        found = [p for p in pins if p.name == key]
        if not found:
            names = sorted({p.name for p in pins if p.name and p.name != "~"})[:12]
            raise SchematicError(f"'{text}': {part.ref} ({part.symbol.lib_id}) has no pin numbered or named {key}",
                                 help="its pins are named " + ", ".join(names) if names else None)
        if len(found) > 1 and not every:
            nums = ", ".join(p.number for p in found)
            raise SchematicError(f"'{text}': {part.ref} has {len(found)} pins named {key} (numbers {nums})",
                                 help=f"name one by number, or write {ref}.{key}* to join them all")
    # a stacked pin is one connection point: all its numbers go together. So are pins drawn on the same spot of
    # one unit (a vendor symbol's hidden twin of a power pin, Espressif's 3V3 and GND): KiCad joins them.
    out = []
    for p in found:
        out += [q for q in pins if p.stack and q.stack == p.stack] if p.stack else [p]
        out += [q for q in pins if q is not p and (q.x, q.y) == (p.x, p.y) and q.unit in (p.unit, 0)
                and p.unit in (q.unit, 0)]
    return part, list({q.number: q for q in out}.values())


def connectivity(c: Circuit) -> tuple:
    """({net: {(ref, number)}}, {(ref, number)} unused). Errors for a pin in two nets, or in a net and unused."""
    nets: dict = {}
    owner: dict = {}
    for n in c.nets:
        nets.setdefault(n.name, set())
        for t in n.pins:
            part, pins = resolve(c, t)
            for p in pins:
                key = (part.ref, p.number)
                if key in owner and owner[key] != n.name:
                    raise SchematicError(f"{part.ref}.{p.number} ({p.name}) is in two nets, {owner[key]} and {n.name}",
                                         help="a pin belongs to one net; if these are one net, give them one name")
                owner[key] = n.name
                nets[n.name].add(key)
    unused = set()
    for t in c.unused:
        part, pins = resolve(c, t)
        for p in pins:
            key = (part.ref, p.number)
            if key in owner:
                raise SchematicError(f"{part.ref}.{p.number} ({p.name}) is declared unused but is in net {owner[key]}")
            unused.add(key)
    return nets, unused


# ---------------------------------------------------------------- the checks Da Ponte makes itself

def check(c: Circuit, libs: K.Libraries | None = None) -> tuple:
    """(ok, lines)."""
    libs = libs or K.Libraries()
    lines, ok = [], True
    refs = [p.ref for p in c.parts]
    if len(set(refs)) != len(refs):
        dup = sorted({r for r in refs if refs.count(r) > 1})
        return False, [f"✗ references used twice: {', '.join(dup)}"]
    try:
        nets, unused = connectivity(c)
    except SchematicError as e:
        return False, [f"✗ {e}"]
    owner = {k: n for n, ks in nets.items() for k in ks}
    # every pin accounted for
    loose = []
    for part in c.parts:
        for p in part.symbol.pins:
            key = (part.ref, p.number)
            if key in owner or key in unused or p.type == "no_connect":
                continue
            if p.hidden and p.type == "power_in":
                continue  # a hidden power pin joins the net of its name (checked below)
            loose.append(f"{part.ref}.{p.number} ({p.name or '~'})")
    if loose:
        ok = False
        lines.append(f"✗ {len(loose)} pins are in no net and not declared unused: {', '.join(loose[:12])}"
                     + (" ..." if len(loose) > 12 else ""))
    else:
        lines.append("✓ every pin is in a net or declared unused")
    # hidden power pins join the net named after them, as KiCad does: it must be a declared net
    for part in c.parts:
        for p in part.symbol.pins:
            if p.hidden and p.type == "power_in" and (part.ref, p.number) not in owner:
                if p.name not in nets:
                    ok = False
                    lines.append(f"✗ {part.ref}.{p.number} is a hidden power pin; KiCad joins it to a net named "
                                 f"{p.name}, which the schematic does not declare")
    # symbol pins against footprint pads
    pads_ok = True
    for part in c.parts:
        if not part.on_board:
            continue
        try:
            pads = libs.footprint_pads(part.footprint)
        except K.LibraryError as e:
            ok = pads_ok = False
            lines.append(f"✗ {part.ref}: {e}")
            continue
        pins = {p.number for p in part.symbol.pins}
        missing = sorted(pins - set(pads), key=_natural)
        extra = sorted(set(pads) - pins - {""}, key=_natural)
        if missing:
            ok = pads_ok = False
            lines.append(f"✗ {part.ref} ({part.symbol.lib_id} on {part.footprint}): pins {', '.join(missing)} have no "
                         "pad: the footprint does not fit the symbol")
        if extra:
            lines.append(f"- {part.ref}: pads {', '.join(extra)} have no symbol pin (mounting or shield pads, left "
                         "unconnected)")
    if pads_ok:
        on = sum(1 for p in c.parts if p.on_board)
        lines.append(f"✓ every symbol pin of the {on} parts on the board is a pad of its footprint"
                     + (f" ({len(c.parts) - on} more wired to it from off the board)" if on < len(c.parts) else ""))
    # power: every net with a power input has something driving it
    drivers = {n.name for n in c.nets if n.driven}
    types = {(part.ref, p.number): p.type for part in c.parts for p in part.symbol.pins}
    for name, keys in nets.items():
        kinds = {types[k] for k in keys}
        if "power_in" in kinds and "power_out" not in kinds and name not in drivers:
            ok = False
            lines.append(f"✗ net {name} feeds power inputs but nothing drives it",)
            lines.append(f"  (if power enters it from outside, from a connector or a battery, mark it "
                         f"sch.net(\"{name}\", ..., driven: true))")
        outs = sorted((k for k in keys if types[k] in ("output", "power_out")), key=lambda k: _natural(f"{k[0]}.{k[1]}"))
        if len(outs) > 1 and all(types[k] == "output" for k in outs):
            ok = False
            lines.append(f"✗ net {name} has {len(outs)} outputs driving it: {', '.join(f'{r}.{n}' for r, n in outs)}")
        if len(keys) == 1:
            r, num = next(iter(keys))
            lines.append(f"- net {name} has a single pin ({r}.{num})")
    if c.ratings or c.logic or any(n.voltage for n in c.nets):
        e_ok, e_lines = electrical(c, owner)
        ok = ok and e_ok
        lines += e_lines
    return ok, lines


def _v(x: float) -> str:
    return f"{x:.3g} V"


def electrical(c: Circuit, owner: dict) -> tuple:
    """(ok, lines): each pin's rating against its net's voltage, and each logic output against the inputs it drives
    (roadmap item 173c)."""
    ok, lines = True, []
    volts = {n.name: n.voltage for n in c.nets if n.voltage is not None}

    def net_of(ref: str):
        part, pins = resolve(c, ref)
        names = {owner.get((part.ref, p.number)) for p in pins}
        return next(iter(names)) if len(names) == 1 else None

    checked = 0
    for r in c.ratings:
        net = net_of(r.pin)
        if net is None or net not in volts:
            lines.append(f"- {r.pin} is rated {_v(r.max)}, but its net has no declared voltage to compare")
            continue
        lo, hi = volts[net]
        checked += 1
        if hi > r.max + 1e-9:
            ok = False
            lines.append(f"✗ {r.pin} is rated {_v(r.max)} at most, but net {net} reaches {_v(hi)} "
                         f"({_v(lo)} to {_v(hi)})")
    by_net: dict = {}
    for lg in c.logic:
        net = net_of(lg.pin)
        if net is None:
            raise SchematicError(f"{lg.pin} is in no net, so its logic level has nothing to meet")
        by_net.setdefault(net, []).append(lg)
        fam = LOGIC_FAMILIES[lg.family]
        if net in volts and volts[net][1] > fam["vmax"] + 1e-9:
            ok = False
            lines.append(f"✗ {lg.pin} ({lg.family}) stands {_v(fam['vmax'])} at most, but net {net} reaches "
                         f"{_v(volts[net][1])}")
    pairs = 0
    for net, pins in by_net.items():
        outs = [p for p in pins if p.direction == "output"]
        ins = [p for p in pins if p.direction == "input"]
        for o in outs:
            fo = LOGIC_FAMILIES[o.family]
            for i in ins:
                fi = LOGIC_FAMILIES[i.family]
                pairs += 1
                high, low = fo["voh"] - fi["vih"], fi["vil"] - fo["vol"]
                if fo["high"] > fi["vmax"] + 1e-9:
                    ok = False
                    lines.append(f"✗ net {net}: {o.pin} ({o.family}) drives up to {_v(fo['high'])} into {i.pin} "
                                 f"({i.family}), which stands {_v(fi['vmax'])} at most: it needs a level shifter "
                                 "(or a divider)")
                elif high < 0 or low < 0:
                    ok = False
                    why = []
                    if high < 0:
                        why.append(f"its high is {_v(fo['voh'])} where {i.pin} needs {_v(fi['vih'])}")
                    if low < 0:
                        why.append(f"its low is {_v(fo['vol'])} where {i.pin} needs {_v(fi['vil'])} or less")
                    lines.append(f"✗ net {net}: {o.pin} ({o.family}) cannot drive {i.pin} ({i.family}): "
                                 + "; ".join(why))
                else:
                    lines.append(f"✓ net {net}: {o.pin} ({o.family}) drives {i.pin} ({i.family}) with "
                                 f"{_v(high)} to spare high and {_v(low)} low")
    if ok:
        lines.append(f"✓ electrical sense: {checked} pin ratings within their nets' voltages, {pairs} logic "
                     "connections at compatible levels")
    return ok, lines


def _natural(s: str):
    import re
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


# ---------------------------------------------------------------- layout and writing

def _u(seed: str, key: str) -> str:
    return str(_uuid.uuid5(_uuid.NAMESPACE_URL, f"daponte:{seed}:{key}"))


def _snap(v: float) -> float:
    return round(round(v / GRID) * GRID, 4)


@dataclass
class Placed:
    part: Part
    unit: int
    x: float
    y: float


def layout(c: Circuit, labels: dict, parts: list | None = None) -> tuple:
    """Place every unit of every part (or of `parts`, one sheet's) on the page, left to right in rows, with room for
    its pins' labels."""
    boxes = []
    for part in (c.parts if parts is None else parts):
        for unit in range(1, part.units + 1):
            x0, y0, x1, y1 = part.symbol.bbox(unit)
            longest = {"l": 0, "r": 0, "t": 0, "b": 0}
            for p in part.symbol.unit_pins(unit):
                d = K.pin_direction_on_sheet(p.angle, 0, None)
                side = {(1, 0): "l", (-1, 0): "r", (0, 1): "t", (0, -1): "b"}.get(d, "l")
                text = labels.get((part.ref, p.number), "")
                longest[side] = max(longest[side], len(text))
            # sheet box (y down) of the body, grown by stubs and labels
            vertical = longest["t"] or longest["b"]
            names = max(len(part.ref), len(part.value)) * CHAR
            left = -x0 + STUB + longest["l"] * CHAR + 6
            right = x1 + STUB + longest["r"] * CHAR + 6 + (names + 3 if vertical else 0)
            top = y1 + STUB + (longest["t"] * CHAR if longest["t"] else 0) + (6 if vertical else 9)
            bottom = -y0 + STUB + (longest["b"] * CHAR if longest["b"] else 0) + 6
            boxes.append((part, unit, left, right, top, bottom))
    for name, w, h in SHEETS:
        x, y, row_h, placed, fits = 15.0, 15.0, 0.0, [], True
        for part, unit, left, right, top, bottom in boxes:
            wd, ht = left + right, top + bottom
            if x + wd > w - 15:
                x, y, row_h = 15.0, y + row_h, 0.0
            if wd > w - 30 or y + ht > h - 40:
                fits = False
                break
            placed.append(Placed(part, unit, _snap(x + left), _snap(y + top)))
            x += wd
            row_h = max(row_h, ht)
        if fits:
            return placed, (name, w, h), y + row_h
    raise SchematicError(f"{c.name}: the parts do not fit on an A0 sheet; split the design into sheets")


def _flagged(c: Circuit, nets: dict) -> list:
    """A power flag where power enters, and only on a net no power output already drives (two would conflict)."""
    types = {(p.ref, q.number): q.type for p in c.parts for q in p.symbol.pins}
    return [n for n in c.nets if n.driven and not any(types.get(k) == "power_out" for k in nets.get(n.name, ()))]


def write(c: Circuit, libs: K.Libraries | None = None, all_on_board: bool = False) -> str:
    """The KiCad schematic of a one-sheet circuit (see write_files for one of several sheets). `all_on_board` writes
    every part as on the board: KiCad's netlist leaves out parts that are not, so the proof of connectivity reads
    that copy, and the file delivered keeps them off."""
    libs = libs or K.Libraries()
    nets, _ = connectivity(c)
    return _sheet(c, c.parts, libs, all_on_board, path=None, file_uuid=_u(c.name, "root"), global_nets=set(),
                  flagged=_flagged(c, nets), seed=c.name, title=c.title or c.name, top=True)


def sheets_of(c: Circuit) -> list:
    """The circuit's sheets, in the order their parts come: [""] for a one-sheet circuit."""
    out: list = []
    for p in c.parts:
        if p.sheet not in out:
            out.append(p.sheet)
    return out or [""]


def _slug(name: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_") or "sheet"


def write_files(c: Circuit, libs: K.Libraries | None = None, all_on_board: bool = False) -> dict:
    """{file name: text}: one file for a one-sheet circuit; for one of several sheets (a subsystem each), a root
    sheet holding a sheet block per subsystem and a file per subsystem. A net on more than one sheet is a global
    label, one on a single sheet a local label; each power flag sits on the first sheet its net is on."""
    libs = libs or K.Libraries()
    names = sheets_of(c)
    if len(names) == 1:
        return {f"{c.name}.kicad_sch": write(c, libs, all_on_board)}
    nets, _ = connectivity(c)
    root = _u(c.name, "root")
    sheet_of = {p.ref: p.sheet for p in c.parts}
    on = {n: {sheet_of[r] for r, _ in ks} for n, ks in nets.items()}
    crossing = {n for n, s in on.items() if len(s) > 1}
    flagged = _flagged(c, nets)
    first = {n.name: next((s for s in names if s in on.get(n.name, ())), names[0]) for n in flagged}
    files: dict = {}
    blocks = []
    font = '(effects (font (size 1.27 1.27))'
    for k, s in enumerate(names):
        su, fu = _u(c.name, f"sheet:{s}"), _u(c.name, f"file:{s}")
        fname = f"{c.name}-{_slug(s)}.kicad_sch"
        files[fname] = _sheet(c, [p for p in c.parts if p.sheet == s], libs, all_on_board, path=f"/{root}/{su}",
                              file_uuid=fu, global_nets=crossing,
                              flagged=[n for n in flagged if first[n.name] == s], seed=f"{c.name}:{s}",
                              title=f"{c.title or c.name}: {s}", top=False)
        x, y = 25.4 + 63.5 * (k % 4), 30.48 + 30.48 * (k // 4)
        blocks.append(
            f'\t(sheet (at {x} {y}) (size 50.8 20.32) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no)\n'
            f'\t\t(fields_autoplaced yes) (stroke (width 0.1524) (type solid)) (fill (color 0 0 0 0.0000))\n'
            f'\t\t(uuid "{su}")\n'
            f'\t\t(property "Sheetname" {K.quote(s)} (at {x} {round(y - 0.7112, 4)} 0) {font} (justify left bottom)))\n'
            f'\t\t(property "Sheetfile" {K.quote(fname)} (at {x} {round(y + 20.9296, 4)} 0) {font} '
            f'(justify left top)))\n'
            f'\t\t(instances (project {K.quote(c.name)} (path "/{root}" (page "{k + 2}"))))\n\t)')
    files[f"{c.name}.kicad_sch"] = "\n".join(
        [f'(kicad_sch\n\t(version 20250114)\n\t(generator "daponte")\n\t(generator_version "1")\n\t(uuid "{root}")\n'
         f'\t(paper "A4")\n\t(title_block\n\t\t(title {K.quote(c.title or c.name)})\n'
         f'\t\t(comment 1 "Generated by Da Ponte; one sheet per subsystem, joined by global labels")\n\t)\n'
         f'\t(lib_symbols)'] + blocks + ['\t(sheet_instances (path "/" (page "1")))\n)']) + "\n"
    return files


def _sheet(c: Circuit, parts: list, libs: K.Libraries, all_on_board: bool, path: str | None, file_uuid: str,
           global_nets: set, flagged: list, seed: str, title: str, top: bool) -> str:
    """One sheet's file: its parts, a stub and a label on each pin (a global label for a net that crosses sheets),
    no-connect flags, and its power flags. `path` is the sheet's place in the hierarchy (None: the only sheet)."""
    nets, unused = connectivity(c)
    owner = {k: n for n, ks in nets.items() for k in ks}
    placed, (paper, W, H), used_h = layout(c, owner, parts)
    root = _u(c.name, "root")
    inst = path or f"/{root}"
    lib_ids = {p.symbol.lib_id: p.symbol for p in parts}
    if flagged:
        lib_ids["power:PWR_FLAG"] = libs.symbol("power:PWR_FLAG")
    out = [f'(kicad_sch\n\t(version 20250114)\n\t(generator "daponte")\n\t(generator_version "1")\n\t(uuid "{file_uuid}")\n'
           f'\t(paper "{paper}")\n\t(title_block\n\t\t(title {K.quote(title)})\n'
           f'\t\t(comment 1 "Generated by Da Ponte; every connection is a net label")\n\t)\n\t(lib_symbols']
    for lib_id in sorted(lib_ids):
        out.append("\t\t" + K.dump(lib_ids[lib_id].tree, 2))
    out.append("\t)")
    font = '(effects (font (size 1.27 1.27))'

    def label(name, x, y, outward):
        angle = {(-1, 0): 180, (1, 0): 0, (0, -1): 90, (0, 1): 270}[outward]
        if name in global_nets:  # a net that crosses sheets
            just = "right" if angle in (180, 270) else "left"
            out.append(f'\t(global_label {K.quote(name)} (shape passive) (at {x} {y} {angle}) (fields_autoplaced yes) '
                       f'{font} (justify {just})) (uuid "{_u(seed, f"glabel:{name}:{x}:{y}")}")\n'
                       f'\t\t(property "Intersheetrefs" "${{INTERSHEET_REFS}}" (at {x} {y} 0) {font} '
                       f'(justify {just}) (hide yes))))')
            return
        just = "right bottom" if angle in (180, 270) else "left bottom"
        out.append(f'\t(label {K.quote(name)} (at {x} {y} {angle}) {font} (justify {just})) '
                   f'(uuid "{_u(seed, f"label:{name}:{x}:{y}")}"))')

    for pl in placed:
        part = pl.part
        sym = part.symbol
        for p in sym.unit_pins(pl.unit):
            px, py = K.pin_on_sheet(p.x, p.y, pl.x, pl.y, 0, None)
            key = (part.ref, p.number)
            if p.stack and any(q.stack == p.stack and q.number < p.number for q in sym.unit_pins(pl.unit)):
                continue  # one stub for a stacked pin
            if key in unused or p.type == "no_connect":
                if key in unused:
                    out.append(f'\t(no_connect (at {px} {py}) (uuid "{_u(seed, f"nc:{part.ref}:{p.number}")}"))')
                continue
            if key not in owner:
                continue  # a hidden power pin: KiCad joins it by its name
            dx, dy = K.pin_direction_on_sheet(p.angle, 0, None)
            ex, ey = round(px - dx * STUB, 4), round(py - dy * STUB, 4)
            out.append(f'\t(wire (pts (xy {px} {py}) (xy {ex} {ey})) (stroke (width 0) (type default)) '
                       f'(uuid "{_u(seed, f"wire:{part.ref}:{p.number}")}"))')
            label(owner[key], ex, ey, (-dx, -dy))
        bx0, by0, bx1, by1 = sym.bbox(pl.unit)
        dirs = [K.pin_direction_on_sheet(p.angle, 0, None) for p in sym.unit_pins(pl.unit)]
        # the reference and value go on a side of the body with no pins (so no net labels): above, else right,
        # else below
        sides = {{(1, 0): "left", (-1, 0): "right", (0, 1): "top", (0, -1): "bottom"}.get(d) for d in dirs}
        if "top" not in sides:
            spots = [(pl.x, _snap(pl.y - by1 - 5.08), None), (pl.x, _snap(pl.y - by1 - 2.54), None)]
        elif "right" not in sides:
            rx = _snap(pl.x + max(bx1, 1.27) + 1.27)
            spots = [(rx, _snap(pl.y - 1.27), "left"), (rx, _snap(pl.y + 1.27), "left")]
        elif "bottom" not in sides:
            spots = [(pl.x, _snap(pl.y - by0 + 2.54), None), (pl.x, _snap(pl.y - by0 + 5.08), None)]
        else:  # pins on every side: beyond the top-right corner's labels
            rx = _snap(pl.x + bx1 + STUB + 12.7)
            spots = [(rx, _snap(pl.y - by1 - 5.08), "left"), (rx, _snap(pl.y - by1 - 2.54), "left")]
        props = [("Reference", part.ref, spots[0], False), ("Value", part.value, spots[1], False),
                 ("Footprint", part.footprint, (pl.x, pl.y, None), True),
                 ("Datasheet", sym.properties.get("Datasheet", ""), (pl.x, pl.y, None), True),
                 ("Description", sym.properties.get("Description", ""), (pl.x, pl.y, None), True)]
        prop_text = "".join(
            f'\t\t(property {K.quote(k)} {K.quote(v)} (at {x_} {y_} 0) (effects (font (size 1.27 1.27))'
            f'{f" (justify {j})" if j else ""}{" (hide yes)" if hide else ""}))\n'
            for k, v, (x_, y_, j), hide in props)
        raw_pins = []
        for p in sym.unit_pins(pl.unit):
            raw = p.stack or p.number
            if raw not in raw_pins:
                raw_pins.append(raw)
        pin_text = "".join(f'\t\t(pin {K.quote(r)} (uuid "{_u(seed, f"pin:{part.ref}:{pl.unit}:{r}")}"))\n'
                           for r in raw_pins)
        out.append(f'\t(symbol\n\t\t(lib_id {K.quote(sym.lib_id)})\n\t\t(at {pl.x} {pl.y} 0)\n\t\t(unit {pl.unit})\n'
                   f'\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board {"yes" if part.on_board or all_on_board else "no"})'
                   f'\n\t\t(dnp no)\n'
                   f'\t\t(uuid "{_u(seed, f"sym:{part.ref}:{pl.unit}")}")\n{prop_text}{pin_text}'
                   f'\t\t(instances (project {K.quote(c.name)} (path "{inst}" (reference {K.quote(part.ref)}) '
                   f'(unit {pl.unit}))))\n\t)')
    # power flags, one per driven net, in a row under the parts
    fx = 20.0
    fy = _snap(min(used_h + 10, H - 30))
    pf = lib_ids.get("power:PWR_FLAG")
    for k, n in enumerate(flagged):
        x = _snap(fx + 25.4 * k)
        pin = pf.pins[0]
        px, py = K.pin_on_sheet(pin.x, pin.y, x, fy, 0, None)
        ref = f"#FLG{k + 1:02d}"
        out.append(f'\t(wire (pts (xy {px} {py}) (xy {px} {round(py + STUB, 4)})) (stroke (width 0) (type default)) '
                   f'(uuid "{_u(seed, f"flagwire:{n.name}")}"))')
        label(n.name, px, round(py + STUB, 4), (0, 1))
        out.append(f'\t(symbol (lib_id "power:PWR_FLAG") (at {x} {fy} 0) (unit 1) (exclude_from_sim no) (in_bom yes) '
                   f'(on_board yes) (dnp no) (uuid "{_u(seed, f"flag:{n.name}")}")\n'
                   f'\t\t(property "Reference" "{ref}" (at {x} {round(fy - 3, 4)} 0) {font} (hide yes)))\n'
                   f'\t\t(property "Value" "PWR_FLAG" (at {x} {round(fy - 3.81, 4)} 0) {font}))\n'
                   f'\t\t(pin "1" (uuid "{_u(seed, f"flagpin:{n.name}")}"))\n'
                   f'\t\t(instances (project {K.quote(c.name)} (path "{inst}" (reference "{ref}") (unit 1))))\n\t)')
    out.append('\t(sheet_instances (path "/" (page "1")))\n)' if top else ")")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- proof by KiCad

def _lib_tables(c: Circuit, libs: K.Libraries, d: Path) -> None:
    """A vendor library (one not in KiCad's own) named in the project's library tables, as KiCad expects of a
    project that uses it."""
    share = libs.share.resolve() if libs.share is not None else None
    syms, fps = {}, {}
    for part in c.parts:
        lib = part.symbol.lib_id.split(":")[0]
        path = libs.symbol_path(lib).resolve()
        if share is None or share not in path.parents:
            syms[lib] = path
        if part.on_board and ":" in part.footprint:
            flib = part.footprint.split(":")[0]
            fpath = libs.footprint_path(part.footprint).resolve().parent
            if share is None or share not in fpath.parents:
                fps[flib] = fpath

    def table(kind, entries):
        rows = "".join(f'  (lib (name "{n}")(type "KiCad")(uri "{u.as_posix()}")(options "")(descr ""))\n'
                       for n, u in sorted(entries.items()))
        return f"({kind}\n  (version 7)\n{rows})\n"

    if syms:
        (d / "sym-lib-table").write_text(table("sym_lib_table", syms), encoding="utf-8", newline="\n")
    if fps:
        (d / "fp-lib-table").write_text(table("fp_lib_table", fps), encoding="utf-8", newline="\n")


def prove(c: Circuit, folder: Path | None = None, libs: K.Libraries | None = None) -> tuple:
    """(status, lines): KiCad's ERC on the written schematic, and its netlist compared with the declared nets."""
    from .pcb_refresh import kicad_cli

    exe = kicad_cli()
    if exe is None:
        return "unknown", ["KiCad (kicad-cli) was not found: the schematic was not checked by KiCad"]
    libs = libs or K.Libraries()
    nets, unused = connectivity(c)
    with tempfile.TemporaryDirectory() as tmp:
        d = folder or Path(tmp)
        d.mkdir(parents=True, exist_ok=True)
        sch = d / f"{c.name}.kicad_sch"
        for fname, text in write_files(c, libs).items():
            (d / fname).write_text(text, encoding="utf-8", newline="\n")
        proof = Path(tempfile.mkdtemp())  # the same schematic with every part on the board, for the netlist
        for fname, text in write_files(c, libs, all_on_board=True).items():
            (proof / fname).write_text(text, encoding="utf-8", newline="\n")
        _lib_tables(c, libs, d)
        (d / f"{c.name}.kicad_pro").write_text(json.dumps({"meta": {"filename": f"{c.name}.kicad_pro", "version": 1}}),
                                               encoding="utf-8")
        net_file, erc_file = d / f"{c.name}.net", d / f"{c.name}.erc.json"
        p1 = subprocess.run([exe, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(net_file),
                             str(proof / f"{c.name}.kicad_sch")], capture_output=True, text=True)
        p2 = subprocess.run([exe, "sch", "erc", "--format", "json", "--severity-all", "-o", str(erc_file), str(sch)],
                            capture_output=True, text=True)
        if p1.returncode != 0 or not net_file.exists():
            return "fail", [f"✗ KiCad could not read the schematic: {(p1.stderr or p1.stdout).strip()[:300]}"]
        theirs = read_netlist(net_file.read_text(encoding="utf-8"))
        erc = json.loads(erc_file.read_text(encoding="utf-8")) if erc_file.exists() else {}
        (d / f"{c.name}.kicad_prl").unlink(missing_ok=True)
    lines, ok = [], True
    # the round trip: KiCad's nets against ours, by their members (KiCad prefixes local names with the sheet path)
    mine = {frozenset(ks): n for n, ks in nets.items()}
    # hidden power pins: KiCad adds them to the net of their name
    hidden = {}
    for part in c.parts:
        for p in part.symbol.pins:
            key = (part.ref, p.number)
            if p.hidden and p.type == "power_in" and key not in {k for ks in nets.values() for k in ks}:
                hidden.setdefault(p.name, set()).add(key)
    expected = {n: set(ks) | hidden.get(n, set()) for n, ks in nets.items()}
    got_named = {}
    for name, nodes in theirs.items():
        members = {(r, n) for r, n in nodes if not r.startswith("#")}
        if not members:
            continue
        clean = name.split("/")[-1]
        if clean.startswith("unconnected-") or clean.startswith("Net-("):
            for k in members:
                if k not in unused and not any(k in v for v in expected.values()):
                    pass
            if members <= unused and clean.startswith("unconnected-"):
                continue  # unused, or several unused pins on one spot (a hidden twin), which KiCad names as one
        got_named.setdefault(clean, set()).update(members)
    diffs = []
    for n, ks in expected.items():
        if got_named.get(n, set()) != ks:
            extra = got_named.get(n, set()) - ks
            lost = ks - got_named.get(n, set())
            diffs.append(f"net {n}: " + ", ".join(
                ([f"KiCad also joins {', '.join(f'{r}.{p}' for r, p in sorted(extra))}"] if extra else [])
                + ([f"KiCad leaves out {', '.join(f'{r}.{p}' for r, p in sorted(lost))}"] if lost else [])))
    stray = [n for n in got_named if n not in expected and len(got_named[n]) > 1]
    for n in stray:
        diffs.append(f"KiCad has a net {n} the schematic does not declare: "
                     f"{', '.join(f'{r}.{p}' for r, p in sorted(got_named[n]))}")
    if diffs:
        ok = False
        lines += [f"✗ {x}" for x in diffs[:10]]
    else:
        total = sum(len(v) for v in expected.values())
        lines.append(f"✓ KiCad's netlist is exactly the {len(expected)} declared nets ({total} pin connections)")
    errs, warns = [], []
    for sheet in erc.get("sheets", []):
        for v in sheet.get("violations", []):
            item = f"{v.get('type')}: {v.get('description')} (" + "; ".join(
                i.get("description", "") for i in v.get("items", [])) + ")"
            (errs if v.get("severity") == "error" else warns).append(item)
    if errs:
        ok = False
        lines += [f"✗ ERC {x}" for x in errs[:10]]
    else:
        lines.append(f"✓ KiCad's electrical rules check: no errors ({len(warns)} warnings)")
    lines += [f"- ERC {x}" for x in warns[:6]]
    return ("pass" if ok else "fail"), lines


def read_netlist(text: str) -> dict:
    tree = K.parse(text)
    out = {}
    for net in K.kids(K.kid(tree, "nets"), "net"):
        out[str(K.kid(net, "name")[1])] = [(str(K.kid(n, "ref")[1]), str(K.kid(n, "pin")[1]))
                                           for n in K.kids(net, "node")]
    return out
