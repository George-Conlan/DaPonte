"""SolidWorks in the editing loop (roadmap 191c): a file's dimensions out to SolidWorks and back.

`daponte build --format solidworks` writes each dimension of the file it builds into the SolidWorks document as a
global variable ("width" = 30mm), and the document's "Da Ponte source" property names the file. Change a global
variable in SolidWorks (Tools > Equations), save, and `daponte pull DOC` writes the new values back into the .dp file;
building again makes the part (and the SolidWorks file) from them. The source stays the one truth: SolidWorks'
copy of the geometry is replaced by the next build, and only the numbers come back.

A dimension is a constant written as a plain number with a unit of length or angle (`const width = 30 mm;`, also
the nominal of a toleranced one, `12 mm + 0.018 mm - 0 mm tol`), in any module of the file. Its global variable is
named as the constant, or `module.name` where two modules of the file use the same name. Lengths go to SolidWorks
in millimetres and angles in degrees; a value read back is written in the constant's own unit, rounded to a
millionth of it, and only the number changes (its unit, tolerance and everything else stay as written).

compiler/src/pull.dp does the same in the compiler written in Da Ponte; the tests compare the two.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import units
from .parser import parse_source
from .source import SourceFile
from . import syntax as S


@dataclass
class Dim:
    name: str  # as SolidWorks shows it
    value: float  # as written in the source
    to_sw: float  # the written value times this is millimetres (a length) or degrees (an angle)
    angle: bool
    start: int  # where the number is written in the source
    end: int


def _number_end(text: str, i: int) -> int:
    """The end of the number written at text[i:] (digits, _, a point, an exponent)."""
    n = len(text)
    while i < n and (text[i].isdigit() or text[i] in "_."):
        i += 1
    if i < n and text[i] in "eE":
        j = i + 1
        if j < n and text[j] in "+-":
            j += 1
        if j < n and text[j].isdigit():
            i = j
            while i < n and (text[i].isdigit() or text[i] == "_"):
                i += 1
    return i


def _quantity(e):
    if isinstance(e, S.QuantityLit):
        return e
    if isinstance(e, S.Toleranced) and isinstance(e.nominal, S.QuantityLit):
        return e.nominal
    return None


def _scale(u) -> tuple[float, bool] | None:
    """What a number in this unit is multiplied by to give millimetres or degrees, and whether it is an angle."""
    if u is None or u.offset != 0.0:
        return None
    if u.kind == units.ANGLE:
        return u.scale * 180.0 / math.pi, True
    if u.kind is None and tuple(u.dim) == (1, 0, 0, 0, 0, 0, 0):
        return u.scale * 1000.0, False
    return None


CAD_REACH = 1.0e9  # metres: a million kilometres


def dimensions(text: str, name: str = "<source>") -> list[Dim]:
    """The file's dimensions, in the order they are written."""
    root = parse_source(SourceFile(name, text))
    found: list[tuple[str, str, float, float, bool, int, int]] = []

    def walk(m, path):
        for d in m.decls:
            if isinstance(d, S.Module):
                walk(d, path + [d.name])
            elif isinstance(d, S.Const):
                q = _quantity(d.value)
                sc = _scale(q.unit) if q is not None else None
                # a length past a million kilometres (an orbit, a light-year) is no part's dimension
                if sc is not None and (sc[1] or abs(float(q.value) * q.unit.scale) < CAD_REACH):
                    start = q.span.start
                    found.append((".".join(path), d.name, float(q.value), sc[0], sc[1], start, _number_end(text, start)))

    walk(root, [root.name])
    counts: dict[str, int] = {}
    for f in found:
        counts[f[1]] = counts.get(f[1], 0) + 1
    return [Dim(name=(p + "." + n) if counts[n] > 1 else n, value=v, to_sw=s, angle=a, start=b, end=e)
            for p, n, v, s, a, b, e in found]


def number_text(x: float) -> str:
    """x rounded to a millionth, written with no trailing zeros: 30, 12.5, -0.000001."""
    k = math.floor(abs(x) * 1_000_000 + 0.5)  # half away from zero, as pull.dp rounds
    sign = "-" if x < 0 and k > 0 else ""
    whole, frac = divmod(k, 1_000_000)
    f = str(frac).rjust(6, "0").rstrip("0")
    return sign + str(whole) + ("." + f if f else "")


def sw_equation(d: Dim, suffix: str = "") -> str:
    """The global variable as SolidWorks takes it: "width" = 30mm (with `suffix` after the name for one SolidWorks
    keeps for itself: "thickness_")."""
    return f'"{d.name}{suffix}" = {number_text(d.value * d.to_sw)}{"deg" if d.angle else "mm"}'


# SolidWorks' length units (swLengthUnit_e) in millimetres, for a number written there without one.
LENGTH_UNITS = {0: 1.0, 1: 10.0, 2: 1000.0, 3: 25.4, 4: 304.8, 5: 304.8, 6: 1e-6, 7: 0.0254, 8: 0.0000254}
_SUFFIX = [("mm", 1.0, False), ("cm", 10.0, False), ("in", 25.4, False), ("ft", 304.8, False), ('"', 25.4, False),
           ("'", 304.8, False), ("m", 1000.0, False), ("deg", 1.0, True), ("°", 1.0, True), ("rad", 180.0 / math.pi, True)]


def sw_value(equation: str, angle: bool, length_unit: int) -> float | None:
    """The value of a global variable's equation ("width" = 42.5mm) in millimetres or degrees; None when it is not
    a plain number with a unit (an expression, or a unit of the other kind)."""
    eq = equation.find("=")
    if eq < 0:
        return None
    t = equation[eq + 1:].strip().replace(" ", "")
    for suffix, scale, is_angle in _SUFFIX:
        if t.endswith(suffix) and len(t) > len(suffix):
            if is_angle != angle:
                return None
            t, k = t[: -len(suffix)], scale
            break
    else:
        k = 1.0 if angle else LENGTH_UNITS.get(length_unit, 1.0)
    t = t[1:] if t.startswith("+") else t
    if "_" in t:
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v * k if math.isfinite(v) else None


def quoted_name(e: str) -> str:
    """The global variable an equation sets, in lower case ("" for none)."""
    q = e.find('"')
    r = e.find('"', q + 1) if q >= 0 else -1
    return lower_ascii(e[q + 1: r]) if q >= 0 and r > q else ""


def lower_ascii(t: str) -> str:
    """Text with A to Z in lower case (SolidWorks matches global names ignoring case)."""
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in t)


@dataclass
class Pulled:
    text: str  # the source with the new values
    changed: list[str]  # "width: 30 -> 42" for each number rewritten
    skipped: list[str]  # global variables that were not taken, and why


def pulled(text: str, dims: list[Dim], equations: list[str], length_unit: int) -> Pulled:
    """The source with each dimension set to its global variable's value in SolidWorks."""
    by_name: dict[str, str] = {}
    for e in equations:
        if quoted_name(e):
            by_name[quoted_name(e)] = e  # SolidWorks matches global names ignoring case
    edits: list[tuple[int, int, str]] = []
    changed: list[str] = []
    skipped: list[str] = []
    for d in dims:
        e = by_name.get(lower_ascii(d.name), by_name.get(lower_ascii(d.name) + "_"))
        if e is None:
            continue
        v = sw_value(e, d.angle, length_unit)
        if v is None:
            skipped.append(f"{d.name}: {e.strip()} is not a number with a unit of {'angle' if d.angle else 'length'}, so it was left as it is")
            continue
        new = number_text(v / d.to_sw)
        if new != number_text(d.value):
            edits.append((d.start, d.end, new))
            changed.append(f"{d.name}: {number_text(d.value)} -> {new}")
    out = text
    for s, e, new in sorted(edits, reverse=True):
        out = out[:s] + new + out[e:]
    return Pulled(out, changed, skipped)
