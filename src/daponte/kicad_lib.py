"""KiCad's own symbol and footprint libraries, read exactly (roadmap item 173): symbols with their units, pins and
electrical types, derived symbols (`extends`) flattened, and footprints' pads. Schematics Da Ponte writes embed these
symbols, so what KiCad shows is what KiCad ships.

The pin transform (library to sheet) was measured against KiCad's own connectivity, not taken from a description:
see docs/SCHEMATICS_PLAN.md and tests/test_schematics.py.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path


# ---------------------------------------------------------------- S-expressions

class Str(str):
    """A quoted string, kept distinct from a bare token so it is written back quoted."""


def parse(text: str):
    """KiCad's S-expressions as nested lists; quoted strings are Str, bare tokens str."""
    out: list = []
    stack: list = []
    cur = out
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "(":
            new: list = []
            cur.append(new)
            stack.append(cur)
            cur = new
            i += 1
        elif c == ")":
            cur = stack.pop()
            i += 1
        elif c in " \t\r\n":
            i += 1
        elif c == '"':
            j = i + 1
            buf = []
            while text[j] != '"':
                if text[j] == "\\":
                    j += 1
                    buf.append({"n": "\n", "t": "\t"}.get(text[j], text[j]))
                else:
                    buf.append(text[j])
                j += 1
            cur.append(Str("".join(buf)))
            i = j + 1
        else:
            j = i
            while j < n and text[j] not in ' \t\r\n()"':
                j += 1
            cur.append(text[i:j])
            i = j
    return out[0]


def quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def dump(node, indent: int = 0) -> str:
    """Write a tree back, one list per line when it holds lists, as KiCad does."""
    if isinstance(node, Str):
        return quote(node)
    if not isinstance(node, list):
        return str(node)
    if not any(isinstance(x, list) for x in node):
        return "(" + " ".join(dump(x) for x in node) + ")"
    pad = "\t" * (indent + 1)
    first = next(i for i, x in enumerate(node) if isinstance(x, list))
    head = [dump(x) for x in node[:first]]
    body = [pad + dump(x, indent + 1) for x in node[first:]]  # in order: a later atom stays after its lists
    return "(" + " ".join(head) + "\n" + "\n".join(body) + "\n" + "\t" * indent + ")"


def kids(node, name):
    return [k for k in node if isinstance(k, list) and k and k[0] == name]


def kid(node, name):
    for k in node:
        if isinstance(k, list) and k and k[0] == name:
            return k
    return None


# ---------------------------------------------------------------- where KiCad keeps its libraries

def kicad_share() -> Path | None:
    """KiCad's share folder: $KICAD_SHARE, or beside the kicad-cli Da Ponte finds."""
    env = os.environ.get("_".join(("DAPONTE", "KICAD", "SHARE")))
    if env and Path(env).is_dir():
        return Path(env)
    from .pcb_refresh import kicad_cli

    exe = kicad_cli()
    if exe is None:
        return None
    for cand in (Path(exe).parent.parent / "share" / "kicad", Path("/usr/share/kicad"),
                 Path(exe).parent.parent / "SharedSupport"):
        if (cand / "symbols").is_dir():
            return cand
    return None


class LibraryError(Exception):
    pass


# ---------------------------------------------------------------- symbols

@dataclass(frozen=True)
class Pin:
    number: str
    name: str
    type: str        # input, output, bidirectional, tri_state, passive, free, unspecified, power_in, power_out,
                     # open_collector, open_emitter, no_connect
    unit: int        # 0: in every unit
    x: float         # mm, library coordinates (y up)
    y: float
    angle: float     # the direction the pin points from its connection point toward the body, degrees
    length: float
    hidden: bool = False
    stack: str = ""  # a stacked pin ("[3,9]", KiCad 10): every number of it, sharing one connection point


def expand_number(number: str) -> list:
    """A stacked pin's numbers: "[3,9]" -> ["3", "9"]; "[1-4]" -> ["1", "2", "3", "4"]; others as they are."""
    if not (number.startswith("[") and number.endswith("]")):
        return [number]
    out = []
    for part in number[1:-1].split(","):
        part = part.strip()
        if "-" in part[1:]:
            lo, hi = part.split("-", 1)
            if lo.isdigit() and hi.isdigit() and int(lo) <= int(hi):
                out += [str(k) for k in range(int(lo), int(hi) + 1)]
                continue
        out.append(part)
    return out


@dataclass
class Symbol:
    lib_id: str      # "Device:R"
    tree: list       # flattened, ready to embed (named lib_id, sub-units renamed)
    pins: list = field(default_factory=list)
    units: int = 1
    properties: dict = field(default_factory=dict)
    power: bool = False  # a power symbol (power:GND, +5V): its value names a global net

    def unit_pins(self, unit: int) -> list:
        return [p for p in self.pins if p.unit in (0, unit)]

    def bbox(self, unit: int = 1):
        """(xmin, ymin, xmax, ymax) in library coordinates, over the body graphics and pin ends."""
        xs, ys = [], []

        def walk(node, unit_ok):
            for k in node:
                if not isinstance(k, list) or not k:
                    continue
                if k[0] == "symbol":
                    u, st = _unit_style(k[1])
                    walk(k, u in (0, unit) and st in (0, 1))
                elif unit_ok and k[0] in ("rectangle", "polyline", "circle", "arc"):
                    for pt in _points(k):
                        xs.append(pt[0])
                        ys.append(pt[1])
        walk(self.tree, True)
        for p in self.unit_pins(unit):
            xs += [p.x, p.x + p.length * math.cos(math.radians(p.angle))]
            ys += [p.y, p.y + p.length * math.sin(math.radians(p.angle))]
        if not xs:
            return (-2.54, -2.54, 2.54, 2.54)
        return (min(xs), min(ys), max(xs), max(ys))


def _points(node):
    pts = []
    for name in ("start", "end", "center", "mid"):
        k = kid(node, name)
        if k:
            pts.append((float(k[1]), float(k[2])))
    p = kid(node, "pts")
    if p:
        pts += [(float(xy[1]), float(xy[2])) for xy in kids(p, "xy")]
    if node[0] == "circle" and kid(node, "radius"):
        c, r = kid(node, "center"), float(kid(node, "radius")[1])
        pts += [(float(c[1]) - r, float(c[2]) - r), (float(c[1]) + r, float(c[2]) + r)]
    return pts


def _unit_style(name: str):
    """A sub-symbol's unit and body style from its name: R_1_1 is unit 1, style 1; LM2904_0_1 is unit 0 (every unit)."""
    parts = name.rsplit("_", 2)
    try:
        return int(parts[-2]), int(parts[-1])
    except (ValueError, IndexError):
        return 0, 0


class Libraries:
    """KiCad's symbol libraries and footprints, parsed on first use and cached."""

    def __init__(self, share: Path | None = None):
        self.share = share or kicad_share()
        self._sym_libs: dict = {}
        self._fps: dict = {}

    def roots(self) -> list:
        """Where libraries are: KiCad's own, then vendor libraries installed beside Da Ponte (each a folder with
        symbols/ and footprints/, such as Espressif's), from $DAPONTE_KICAD_LIBS (folders separated by the system's
        path separator) and %LOCALAPPDATA%/daponte/kicad-libs/* (or ~/.local/share/daponte/kicad-libs/*)."""
        out = [self.share] if self.share is not None else []
        env = os.environ.get("_".join(("DAPONTE", "KICAD", "LIBS")))
        if env:
            out += [Path(p) for p in env.split(os.pathsep) if p]
        base = Path(os.environ["LOCALAPPDATA"]) if os.environ.get("LOCALAPPDATA") else \
            Path.home() / ".local" / "share"
        vendor = base / "daponte" / "kicad-libs"
        if vendor.is_dir():
            out += sorted(p for p in vendor.iterdir() if p.is_dir())
        return out

    @staticmethod
    def _plain(lib: str) -> str:
        """A library installed through KiCad's add-on manager is named PCM_<name>; its files are <name>."""
        return lib[4:] if lib.startswith("PCM_") else lib

    def symbol_path(self, lib: str) -> Path:
        tried = []
        for root in self.roots():
            for name in dict.fromkeys((lib, self._plain(lib))):
                p = root / "symbols" / f"{name}.kicad_sym"
                tried.append(str(p))
                if p.is_file():
                    return p
        if not self.roots():
            raise LibraryError("KiCad's libraries were not found (install KiCad, or set DAPONTE_KICAD_SHARE)")
        raise LibraryError(f"there is no KiCad symbol library '{lib}' (looked in {', '.join(tried[:3])} ...)")

    def footprint_path(self, fp_id: str) -> Path:
        if ":" not in fp_id:
            raise LibraryError(f"'{fp_id}' is not a footprint: write library:name, e.g. Resistor_SMD:R_0805_2012Metric")
        lib, name = fp_id.split(":", 1)
        for root in self.roots():
            for lname in dict.fromkeys((lib, self._plain(lib))):
                p = root / "footprints" / f"{lname}.pretty" / f"{name}.kicad_mod"
                if p.is_file():
                    return p
        if not self.roots():
            raise LibraryError("KiCad's libraries were not found (install KiCad, or set DAPONTE_KICAD_SHARE)")
        raise LibraryError(f"there is no KiCad footprint '{fp_id}' in KiCad's libraries or the vendor libraries")

    def _symbol_lib(self, lib: str):
        if lib not in self._sym_libs:
            path = self.symbol_path(lib)
            tree = parse(path.read_text(encoding="utf-8"))
            self._sym_libs[lib] = {str(s[1]): s for s in kids(tree, "symbol")}
        return self._sym_libs[lib]

    def symbol(self, lib_id: str) -> Symbol:
        if ":" not in lib_id:
            raise LibraryError(f"'{lib_id}' is not a symbol: write library:name, e.g. Device:R")
        lib, name = lib_id.split(":", 1)
        table = self._symbol_lib(lib)
        if name not in table:
            near = sorted(n for n in table if n.lower().startswith(name.lower()[:3]))[:6]
            raise LibraryError(f"library {lib} has no symbol '{name}'" + (f" (did you mean {', '.join(near)}?)"
                                                                         if near else ""))
        own = table[name]
        chain = [own]
        while kid(chain[-1], "extends") is not None:
            parent = str(kid(chain[-1], "extends")[1])
            if parent not in table or len(chain) > 8:
                raise LibraryError(f"{lib_id} extends '{parent}', which library {lib} does not have")
            chain.append(table[parent])
        base = chain[-1]
        # the flattened symbol: the base's body (units and pins), the most derived properties, its own name
        props: dict = {}
        for s in reversed(chain):
            for p in kids(s, "property"):
                props[str(p[1])] = p
        flat: list = ["symbol", Str(lib_id)]
        for k in base[2:]:
            if not isinstance(k, list):
                flat.append(k)
            elif k[0] in ("property", "extends"):
                continue
            elif k[0] == "symbol":
                u, st = _unit_style(str(k[1]))
                sub = list(k)
                sub[1] = Str(f"{name}_{u}_{st}")
                flat.append(sub)
            else:
                flat.append(k)
        # properties go before the sub-units, as KiCad writes them
        first_sub = next((i for i, k in enumerate(flat) if isinstance(k, list) and k[0] == "symbol"), len(flat))
        flat[first_sub:first_sub] = list(props.values())
        sym = Symbol(lib_id, flat, properties={k: str(v[2]) for k, v in props.items()},
                     power=kid(base, "power") is not None)
        units = set()
        for sub in kids(flat, "symbol"):
            u, st = _unit_style(str(sub[1]))
            if u:
                units.add(u)
            if st not in (0, 1):
                continue  # De Morgan alternates: the normal style's pins are the part's pins
            for p in kids(sub, "pin"):
                at = kid(p, "at")
                nm, num = kid(p, "name"), kid(p, "number")
                ln = kid(p, "length")
                hide = kid(p, "hide")
                raw = str(num[1]) if num else ""
                numbers = expand_number(raw)
                for number in numbers:
                    sym.pins.append(Pin(number, str(nm[1]) if nm else "", str(p[1]), u,
                                        float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0,
                                        float(ln[1]) if ln else 0.0,
                                        hide is not None and (len(hide) < 2 or hide[1] == "yes") or "hide" in p,
                                        raw if len(numbers) > 1 else ""))
        sym.units = max(units) if units else 1
        return sym

    def footprint_pads(self, fp_id: str) -> dict:
        """pad name -> [(x, y, shape, w, h, drill or None, layers)] for a footprint "Library:Name" (a name may
        repeat: several pads of one pin, such as a thermal pad's vias)."""
        if fp_id in self._fps:
            return self._fps[fp_id]
        tree = parse(self.footprint_path(fp_id).read_text(encoding="utf-8"))
        pads: dict = {}
        for p in kids(tree, "pad"):
            at, size, drill = kid(p, "at"), kid(p, "size"), kid(p, "drill")
            layers = kid(p, "layers")
            d = None
            if drill is not None:
                nums = [x for x in drill[1:] if not isinstance(x, list) and x != "oval"]
                d = float(nums[0]) if nums else None
            pads.setdefault(str(p[1]), []).append(
                (float(at[1]), float(at[2]), str(p[3]) if len(p) > 3 else "rect", float(size[1]), float(size[2]), d,
                 [str(x) for x in layers[1:]] if layers else []))
        self._fps[fp_id] = pads
        return pads


# ---------------------------------------------------------------- the measured transform

def pin_on_sheet(px: float, py: float, at_x: float, at_y: float, angle: float, mirror: str | None):
    """Where a library pin lands on the sheet for a symbol placed at (at_x, at_y), rotated `angle` degrees, mirrored.
    Library y is up and the sheet's is down; the rotation is anticlockwise on screen; the mirror applies last."""
    x, y = px, -py
    r = math.radians(-angle)
    x, y = x * math.cos(r) - y * math.sin(r), x * math.sin(r) + y * math.cos(r)
    if mirror == "x":
        y = -y
    elif mirror == "y":
        x = -x
    return round(at_x + x, 4), round(at_y + y, 4)


def pin_direction_on_sheet(angle_lib: float, angle: float, mirror: str | None):
    """The unit vector from a pin's connection point toward its body, on the sheet."""
    a = math.radians(angle_lib)
    x, y = pin_on_sheet(math.cos(a), math.sin(a), 0.0, 0.0, angle, mirror)
    return round(x), round(y)
