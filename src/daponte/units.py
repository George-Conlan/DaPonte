"""Physical dimensions, units, and semantic quantity kinds (spec Sections 6.1–6.2).

A dimension is a vector of integer exponents over the seven SI base
dimensions. Angle is a *kind* of dimensionless quantity, not a dimension
(revision 0.4+ target semantics). Values are stored SI-normalized; units
carry a scale to SI and keep their authored text for display.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

BASE = ("m", "kg", "s", "A", "K", "mol", "cd")
Dim = tuple[int, int, int, int, int, int, int]

DIMLESS: Dim = (0, 0, 0, 0, 0, 0, 0)


def dim(L=0, M=0, T=0, I=0, Th=0, N=0, J=0) -> Dim:
    return (L, M, T, I, Th, N, J)


def dim_mul(a: Dim, b: Dim) -> Dim:
    return tuple(x + y for x, y in zip(a, b))  # type: ignore[return-value]


def dim_div(a: Dim, b: Dim) -> Dim:
    return tuple(x - y for x, y in zip(a, b))  # type: ignore[return-value]


def dim_pow(a: Dim, n: int) -> Dim:
    return tuple(x * n for x in a)  # type: ignore[return-value]


def dim_third(a: Dim) -> Dim | None:
    if any(x % 3 for x in a):
        return None
    return tuple(x // 3 for x in a)  # type: ignore[return-value]


def dim_half(a: Dim) -> Dim | None:
    if any(x % 2 for x in a):
        return None
    return tuple(x // 2 for x in a)  # type: ignore[return-value]


@dataclass(frozen=True)
class Unit:
    text: str
    scale: float  # multiply authored value by this to get SI
    dim: Dim
    kind: str | None = None
    offset: float = 0.0  # added after scaling: degC -> K is value * 1 + 273.15 (absolute temperatures only)


def to_si(value: float, u: "Unit") -> float:
    return value * u.scale + u.offset


def from_si(n: float, u: "Unit") -> float:
    return (n - u.offset) / u.scale


# Semantic kinds that share dimensions with something else.
ANGLE = "angle"
TORQUE = "torque"
ENERGY = "energy"
FREQUENCY = "frequency"
ANGULAR_VELOCITY = "angular_velocity"
# Absolute temperatures and temperature differences share a dimension but are different things
# (spec 6.2): 20 degC + 20 degC has no meaning, 20 degC - 15 degC is a 5 K difference.
TEMPERATURE = "temperature"
TEMP_DIFF = "temperature_difference"
TEMP_KINDS = (TEMPERATURE, TEMP_DIFF)


def temperature_rule(op: str, ak: str | None, bk: str | None) -> tuple[str | None, str | None]:
    """Result kind (or an error message) of + - and comparisons on temperature kinds.
    A kindless temperature-dimensioned value (from multiplication, say) takes the other's kind."""
    if ak is None or bk is None:
        return (ak or bk), None
    if ak == TEMPERATURE and bk == TEMPERATURE:
        if op == "+":
            return None, "two absolute temperatures cannot be added"
        return (TEMP_DIFF if op == "-" else None), None
    if ak == TEMP_DIFF and bk == TEMP_DIFF:
        return (TEMP_DIFF if op in ("+", "-") else None), None
    if op == "+":
        return TEMPERATURE, None
    if op == "-":
        if ak == TEMPERATURE:
            return TEMPERATURE, None
        return None, "an absolute temperature cannot be subtracted from a temperature difference"
    return None, "an absolute temperature cannot be compared with a temperature difference"

_BASE_UNITS: dict[str, Unit] = {}


def _add(sym: str, scale: float, d: Dim, kind: str | None = None) -> None:
    _BASE_UNITS[sym] = Unit(sym, scale, d, kind)


_PREFIXES = {"n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6, "G": 1e9,
             "T": 1e12, "P": 1e15, "E": 1e18, "Z": 1e21, "Y": 1e24, "p": 1e-12, "f": 1e-15}

for _sym, _d, _kind in [
    ("m", dim(L=1), None),
    ("s", dim(T=1), None),
    ("N", dim(M=1, L=1, T=-2), None),
    ("Hz", dim(T=-1), FREQUENCY),
    ("A", dim(I=1), None),
    ("V", dim(M=1, L=2, T=-3, I=-1), None),
    ("W", dim(M=1, L=2, T=-3), None),
    ("J", dim(M=1, L=2, T=-2), ENERGY),
    ("Pa", dim(M=1, L=-1, T=-2), None),
    ("rad", DIMLESS, ANGLE),
]:
    _add(_sym, 1.0, _d, _kind)
    for _p, _f in _PREFIXES.items():
        _add(_p + _sym, _f, _d, _kind)

# Grams are prefixed from g, with SI base kg.
_add("g", 1e-3, dim(M=1))
for _p, _f in _PREFIXES.items():
    _add(_p + "g", _f * 1e-3, dim(M=1))

_add("cm", 1e-2, dim(L=1))
# US lengths. Written "inch" because "in" is a reserved word (for i in 0..n).
_add("inch", 0.0254, dim(L=1))
_add("ft", 0.3048, dim(L=1))
# pressure in bar (engines, hydraulics, tyres): 1 bar = 100 kPa
_add("bar", 1e5, dim(M=1, L=-1, T=-2))
_add("min", 60.0, dim(T=1))
_add("h", 3600.0, dim(T=1))
# energy in watt-hours (batteries, drive cycles), volume in litres (fuel), speed in miles per hour
for _p, _f in (("", 1.0), ("k", 1e3), ("M", 1e6), ("G", 1e9), ("T", 1e12)):
    _add(_p + "Wh", 3600.0 * _f, dim(M=1, L=2, T=-2), ENERGY)
_add("L", 1e-3, dim(L=3))
_add("mL", 1e-6, dim(L=3))
_add("mph", 0.44704, dim(L=1, T=-1))
_add("ps", 1e-12, dim(T=1))  # picoseconds: signal edges and skew
# magnetic flux density in teslas (motors, magnets)
_add("T", 1.0, dim(M=1, T=-2, I=-1))
_add("mT", 1e-3, dim(M=1, T=-2, I=-1))
# astronomy: the astronomical unit (IAU 2012, exact), the day and the Julian year
_add("AU", 1.495978707e11, dim(L=1))
_add("ly", 9460730472580800.0, dim(L=1))  # the light-year (IAU: a Julian year at c)
_add("pc", 3.0856775814913673e16, dim(L=1))  # the parsec (IAU 2015: 648000/pi AU)
# the metric tonne and its multiples (a megagram is written t, not Mg)
for _p, _f in (("", 1.0), ("k", 1e3), ("M", 1e6), ("G", 1e9)):
    _add(_p + "t", 1000.0 * _f, dim(M=1))
_add("d", 86400.0, dim(T=1))
_add("yr", 3.15576e7, dim(T=1))
# battery charge in amp-hours, resistance in ohms (written "ohm": the Greek letter is hard to type)
_add("Ah", 3600.0, dim(I=1, T=1))
_add("mAh", 3.6, dim(I=1, T=1))
# US and everyday units (item 179i-3): exact by their definitions (the pound 0.45359237 kg, standard gravity
# 9.80665 m/s^2, the inch 25.4 mm, the thermochemical calorie 4.184 J, the standard atmosphere 101325 Pa)
_add("lb", 0.45359237, dim(M=1))
_add("oz", 0.45359237 / 16.0, dim(M=1))
_add("lbf", 0.45359237 * 9.80665, dim(M=1, L=1, T=-2))
_add("psi", 0.45359237 * 9.80665 / (0.0254 * 0.0254), dim(M=1, L=-1, T=-2))
_add("atm", 101325.0, dim(M=1, L=-1, T=-2))
_add("cal", 4.184, dim(M=1, L=2, T=-2), ENERGY)
_add("kcal", 4184.0, dim(M=1, L=2, T=-2), ENERGY)
_add("day", 86400.0, dim(T=1))
for _p, _f in (("", 1.0), ("m", 1e-3), ("u", 1e-6), ("k", 1e3), ("M", 1e6)):
    _add(_p + "ohm", _f, dim(M=1, L=2, T=-3, I=-2))
# inductance in henries and magnetic flux in webers (motors)
for _p, _f in (("", 1.0), ("m", 1e-3), ("u", 1e-6), ("n", 1e-9)):
    _add(_p + "H", _f, dim(M=1, L=2, T=-2, I=-2))

    _add(_p + "Wb", _f, dim(M=1, L=2, T=-2, I=-1))
# capacitance in farads (DC links, precharge)
for _p, _f in (("", 1.0), ("m", 1e-3), ("u", 1e-6), ("n", 1e-9), ("p", 1e-12)):
    _add(_p + "F", _f, dim(M=-1, L=-2, T=4, I=2))
_add("deg", math.pi / 180.0, DIMLESS, ANGLE)
_add("arcmin", math.pi / 10800.0, DIMLESS, ANGLE)  # gearbox backlash, encoder accuracy
_add("arcsec", math.pi / 648000.0, DIMLESS, ANGLE)
_add("°", math.pi / 180.0, DIMLESS, ANGLE)
_add("rev", 2 * math.pi, DIMLESS, ANGLE)
_add("rpm", 2 * math.pi / 60.0, dim(T=-1), ANGULAR_VELOCITY)  # spindle and motor speeds
# Temperatures: K, degC and degF are absolute; delta_* units are differences (no offset).
_add("K", 1.0, dim(Th=1), TEMPERATURE)
_add("mK", 1e-3, dim(Th=1), TEMPERATURE)
_BASE_UNITS["degC"] = Unit("degC", 1.0, dim(Th=1), TEMPERATURE, 273.15)
_BASE_UNITS["degF"] = Unit("degF", 5.0 / 9.0, dim(Th=1), TEMPERATURE, 459.67 * 5.0 / 9.0)
_add("delta_K", 1.0, dim(Th=1), TEMP_DIFF)
_add("delta_degC", 1.0, dim(Th=1), TEMP_DIFF)
_add("delta_degF", 5.0 / 9.0, dim(Th=1), TEMP_DIFF)

# Remove prefixed forms that collide with real units or read badly.
for _bad in ("mmin", "nm", "Mg", "Gg", "Tg", "Pg", "Eg", "Zg", "Yg", "µrad", "urad", "nrad", "prad", "frad", "krad",
             "Mrad", "Grad", "Trad", "Prad", "Erad", "Zrad", "Yrad"):
    _BASE_UNITS.pop(_bad, None)
_add("nm", 1e-9, dim(L=1))  # nanometre is legitimate; keep explicitly


def lookup(symbol: str) -> Unit | None:
    return _BASE_UNITS.get(symbol)


def parse(text: str) -> "Unit | None":
    """A unit written as text, e.g. "mm", "deg/s", "N*m", "m/s^2" (same rules as [ ] in source)."""
    import re

    tokens = [t for t in re.split(r"([*/])", text.replace(" ", "")) if t]
    parts: list[tuple[Unit, int]] = []
    sign = 1
    expect_factor = True
    for tok in tokens:
        if tok in "*/":
            if expect_factor:
                return None
            sign = 1 if tok == "*" else -1
            expect_factor = True
            continue
        base, _, exp = tok.partition("^")
        u = lookup(base)
        if u is None or not expect_factor:
            return None
        try:
            n = int(exp) if exp else 1
        except ValueError:
            return None
        if abs(n) > 12:  # as in source: a unit exponent is between -12 and 12
            return None
        parts.append((u, n * sign))
        expect_factor = False
    if not parts or expect_factor:
        return None
    return parts[0][0] if len(parts) == 1 and parts[0][1] == 1 else compose(parts)


def is_unit_symbol(symbol: str) -> bool:
    return symbol in _BASE_UNITS


def compose(parts: list[tuple[Unit, int]]) -> Unit:
    """Build a composite unit from (unit, exponent) factors, e.g. N*m or m/s^2."""
    scale = 1.0
    d = DIMLESS
    merged: list[list] = []  # [text, exponent]: a factor repeated on one side is written once, with its power
    for u, e in parts:
        scale *= u.scale**e
        d = dim_mul(d, dim_pow(u.dim, e))
        same = next((m for m in merged if m[0] == u.text and (m[1] > 0) == (e > 0)), None)
        if same is not None:
            same[1] += e
        else:
            merged.append([u.text, e])
    num = [t if e == 1 else f"{t}^{e}" for t, e in merged if e > 0]
    den = [t if e == -1 else f"{t}^{-e}" for t, e in merged if e < 0]
    # written as it is read: W/m/K, m/s^2 (item 179h-1: m/s·s read as m·s/s)
    text = "·".join(num) or "1"
    if den:
        text += "/" + "/".join(den)
    kind = parts[0][0].kind if len(parts) == 1 and parts[0][1] == 1 else None
    # Angle per time is an angular velocity, not a frequency.
    if (
        len(parts) == 2
        and parts[0][0].kind == ANGLE
        and parts[0][1] == 1
        and parts[1][0].dim == dim(T=1)
        and parts[1][1] == -1
    ):
        kind = ANGULAR_VELOCITY
    return Unit(text, scale, d, kind)


# Named quantity types available in the core prelude: name -> (dimension, kind).
QUANTITY_TYPES: dict[str, tuple[Dim, str | None]] = {
    "Scalar": (DIMLESS, None),
    "Angle": (DIMLESS, ANGLE),
    "Length": (dim(L=1), None),
    "Area": (dim(L=2), None),
    "Volume": (dim(L=3), None),
    "Mass": (dim(M=1), None),
    "Time": (dim(T=1), None),
    "LinearSpeed": (dim(L=1, T=-1), None),
    "Acceleration": (dim(L=1, T=-2), None),
    "AngularVelocity": (dim(T=-1), ANGULAR_VELOCITY),
    "AngularAcceleration": (dim(T=-2), None),
    "RotationalStiffness": (dim(M=1, L=2, T=-2), None),  # torque per radian, e.g. a servo or a spring
    "Frequency": (dim(T=-1), FREQUENCY),
    "Force": (dim(M=1, L=1, T=-2), None),
    "Torque": (dim(M=1, L=2, T=-2), TORQUE),
    "Energy": (dim(M=1, L=2, T=-2), ENERGY),
    "Power": (dim(M=1, L=2, T=-3), None),
    "Pressure": (dim(M=1, L=-1, T=-2), None),
    "Density": (dim(M=1, L=-3), None),
    "Current": (dim(I=1), None),
    "Voltage": (dim(M=1, L=2, T=-3, I=-1), None),
    "Resistance": (dim(M=1, L=2, T=-3, I=-2), None),
    "Charge": (dim(T=1, I=1), None),  # e.g. a battery's capacity in mA*h
    "Temperature": (dim(Th=1), TEMPERATURE),
    "TemperatureDifference": (dim(Th=1), TEMP_DIFF),
    "VolumeFlow": (dim(L=3, T=-1), None),
    "MassFlow": (dim(M=1, T=-1), None),
    "Momentum": (dim(M=1, L=1, T=-1), None),  # also an impulse, N*s
    "AngularMomentum": (dim(M=1, L=2, T=-1), None),
    "MomentOfInertia": (dim(M=1, L=2), None),
    "GravitationalParameter": (dim(L=3, T=-2), None),  # G M, m^3/s^2
    "Irradiance": (dim(M=1, T=-3), None),  # power per area, W/m^2
    "ArealDensity": (dim(M=1, L=-2), None),  # mass per area, kg/m^2
}

# Preferred display units for results whose authored unit was lost.
_DISPLAY: dict[tuple[Dim, str | None], Unit] = {}


def _disp(d: Dim, kind: str | None, sym: str) -> None:
    u = lookup(sym)
    assert u is not None, sym
    _DISPLAY[(d, kind)] = u


_disp(dim(L=1), None, "m")
_disp(dim(M=1), None, "kg")
_disp(dim(T=1), None, "s")
_disp(DIMLESS, ANGLE, "deg")
_disp(dim(T=-1), FREQUENCY, "Hz")
_disp(dim(M=1, L=1, T=-2), None, "N")
_disp(dim(M=1, L=2, T=-2), ENERGY, "J")
_disp(dim(M=1, L=2, T=-3), None, "W")
_disp(dim(I=1), None, "A")
_disp(dim(M=1, L=2, T=-3, I=-1), None, "V")
_disp(dim(M=1, L=-1, T=-2), None, "Pa")
# named where a named unit exists, not in base units (item 179h-3)
_disp(dim(M=1, L=2, T=-3, I=-2), None, "ohm")
_disp(dim(M=-1, L=-2, T=4, I=2), None, "F")
_disp(dim(M=1, L=2, T=-2, I=-1), None, "Wb")
_disp(dim(M=1, T=-2, I=-1), None, "T")
_disp(dim(M=1, L=2, T=-2, I=-2), None, "H")
_DISPLAY[(dim(M=1, T=-2), None)] = compose([(lookup("N"), 1), (lookup("m"), -1)])  # type: ignore[list-item]
_DISPLAY[(dim(M=1, L=2, T=-2), TORQUE)] = compose([(lookup("N"), 1), (lookup("m"), 1)])  # type: ignore[list-item]
_DISPLAY[(dim(M=1, L=2, T=-2), None)] = compose([(lookup("N"), 1), (lookup("m"), 1)])  # type: ignore[list-item]
_DISPLAY[(dim(L=1, T=-1), None)] = compose([(lookup("m"), 1), (lookup("s"), -1)])  # type: ignore[list-item]
_DISPLAY[(dim(L=1, T=-2), None)] = compose([(lookup("m"), 1), (lookup("s"), -2)])  # type: ignore[list-item]
_DISPLAY[(dim(L=2), None)] = compose([(lookup("mm"), 2)])  # type: ignore[list-item]
_DISPLAY[(dim(L=3), None)] = compose([(lookup("cm"), 3)])  # type: ignore[list-item]
_DISPLAY[(dim(M=1, L=-3), None)] = compose([(lookup("kg"), 1), (lookup("m"), -3)])  # type: ignore[list-item]
_DISPLAY[(dim(T=-1), ANGULAR_VELOCITY)] = compose([(lookup("deg"), 1), (lookup("s"), -1)])  # type: ignore[list-item]
# per area, per second, and the like: named units over base ones, as an engineer writes them
for _d, _parts in ((dim(M=1, T=-3), (("W", 1), ("m", -2))), (dim(M=1, L=-2), (("kg", 1), ("m", -2))),
                   (dim(M=1, T=-1), (("kg", 1), ("s", -1))), (dim(L=3, T=-1), (("m", 3), ("s", -1))),
                   (dim(M=1, L=1, T=-1), (("N", 1), ("s", 1))), (dim(M=1, L=2), (("kg", 1), ("m", 2))),
                   (dim(M=1, L=2, T=-1), (("kg", 1), ("m", 2), ("s", -1))), (dim(L=3, T=-2), (("m", 3), ("s", -2))),
                   (dim(M=1, L=2, T=-3, Th=-1), (("W", 1), ("K", -1))), (dim(M=1, L=1, T=-3, Th=-1), (("W", 1), ("m", -1), ("K", -1))),
                   (dim(M=1, T=-3, Th=-1), (("W", 1), ("m", -2), ("K", -1))), (dim(L=2, T=-2, Th=-1), (("J", 1), ("kg", -1), ("K", -1)))):
    _DISPLAY[(_d, None)] = compose([(lookup(_s), _e) for _s, _e in _parts])  # type: ignore[misc]
_disp(dim(Th=1), TEMPERATURE, "degC")
ENERGY_DIM = dim(M=1, L=2, T=-2)
JOULE = _BASE_UNITS["J"]
DIFF_K = Unit("K", 1.0, dim(Th=1), TEMP_DIFF)  # a difference displays in plain kelvin
_DISPLAY[(dim(Th=1), TEMP_DIFF)] = DIFF_K
_DISPLAY[(dim(Th=1), None)] = Unit("K", 1.0, dim(Th=1))


def difference_unit(u: "Unit | None") -> "Unit | None":
    """The unit a difference of two temperatures in unit u is shown in: K (or delta_degF)."""
    if u is None or u.kind != TEMPERATURE:
        return u
    return lookup("delta_degF") if u.text == "degF" else DIFF_K


def display_unit(d: Dim, kind: str | None) -> Unit:
    """Pick a readable unit for a dimension/kind, falling back to SI base units."""
    if (d, kind) in _DISPLAY:
        return _DISPLAY[(d, kind)]
    if (d, None) in _DISPLAY and kind is None:
        return _DISPLAY[(d, None)]
    if d == DIMLESS:
        return Unit("", 1.0, DIMLESS, kind)
    # written as it is read, as compose writes units: kg/s^3, not kg·s^-3
    num = [sym if e == 1 else f"{sym}^{e}" for sym, e in zip(BASE, d) if e > 0]
    den = [sym if e == -1 else f"{sym}^{-e}" for sym, e in zip(BASE, d) if e < 0]
    text = "·".join(num) or "1"
    if den:
        text += "/" + "/".join(den)
    return Unit(text, 1.0, d, kind)


_SUPERSCRIPT = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def describe_dim(d: Dim) -> str:
    if d == DIMLESS:
        return "dimensionless"
    parts = []
    for sym, e in zip(("L", "M", "T", "I", "Θ", "N", "J"), d):
        if e == 1:
            parts.append(sym)
        elif e != 0:
            parts.append(sym + str(e).translate(_SUPERSCRIPT))
    return " ".join(parts)


# Which way a single number is measured (item 192a): a height up-positive, a sink rate down-positive (NED). Each
# direction's opposite; a value measured one way is the negative of the same value measured the other.
DIRECTIONS = {"up": "down", "down": "up", "north": "south", "south": "north", "east": "west", "west": "east",
              "forward": "backward", "backward": "forward", "left": "right", "right": "left"}


def type_name_for(d: Dim, kind: str | None) -> str:
    """Name a quantity type if the prelude has one, else describe the dimension."""
    if kind in DIRECTIONS:
        return f"{type_name_for(d, None)}<{kind}>"
    for name, (qd, qk) in QUANTITY_TYPES.items():
        if qd == d and qk == kind:
            return name
    if kind is None:
        for name, (qd, qk) in QUANTITY_TYPES.items():
            if qd == d and qk is None:
                return name
    label = f"Quantity[{describe_dim(d)}]"
    return f"{label} ({kind})" if kind else label
