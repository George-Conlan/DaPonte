"""std.engine: piston engine kinematics, firing and balance (roadmap item 92).

    import std.engine as eng;
    export const v8 = eng.engine(name: "cross-plane V8", bore: 101.6 mm, stroke: 88.4 mm, rod: 154.9 mm,
        reciprocating: 0.85 kg, banks: [-45 deg, 45 deg], spacing: 111.8 mm,
        cylinders: [eng.cylinder(1, bank: 0, pin: 0 deg), eng.cylinder(2, bank: 1, pin: 0 deg), ...],
        firing_order: [1, 8, 4, 3, 6, 5, 7, 2]);
    export const shake = eng.balance(v8, rpm: 6000 rpm);   // free forces and couples, first and second order
    export const firing = eng.firing(v8);                   // intervals between firings (four-stroke, 720 deg)

Conventions: crank angle 0 puts cylinder 1's piston at top dead centre; each cylinder lies along its bank's axis,
tilted from vertical by the bank angle; cylinder positions along the crankshaft are `index x spacing` per
crankpin. Shaking forces come from the reciprocating mass (piston, pin, rings and the small-end share of the
rod) with the exact crank-slider acceleration; rotating masses are assumed balanced by the crank's counterweights.
Each harmonic of the total force and couple is classed as rotating (constant magnitude, so counterweights or the
crank can cancel it) or free (it changes size: balance shafts are needed or it remains).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T
from . import units


def piston(theta: float, r: float, l: float) -> tuple[float, float, float]:
    """Distance from the crank centre to the piston pin (m) and its first and second derivatives per radian."""
    s, c = math.sin(theta), math.cos(theta)
    root = math.sqrt(l * l - r * r * s * s)
    x = r * c + root
    dx = -r * s - r * r * s * c / root
    ddx = -r * c - (r * r * (c * c - s * s) * root * root + (r * r * s * c) ** 2) / root ** 3
    return x, dx, ddx


@dataclass
class CylinderVal:
    number: int
    bank: int  # index into the engine's bank angles
    pin: float  # crankpin angle, rad
    throw: int  # crankpin index along the shaft (sets the position)

    def daponte_fmt(self) -> str:
        return f"Cylinder({self.number}, bank {self.bank}, pin {math.degrees(self.pin):g} deg)"

    def daponte_key(self):
        return (self.number, self.bank, self.pin, self.throw)


@dataclass
class EngineVal:
    name: str
    bore: float
    stroke: float
    rod: float
    recip: float  # kg per cylinder
    banks: list  # rad from vertical
    spacing: float  # m between crankpins
    cylinders: list
    firing_order: list

    @property
    def r(self) -> float:
        return self.stroke / 2

    @property
    def displacement(self) -> float:
        return len(self.cylinders) * math.pi / 4 * self.bore ** 2 * self.stroke

    def axis(self, c: CylinderVal) -> tuple:
        a = self.banks[c.bank]
        return (math.sin(a), math.cos(a))  # (y sideways, z up) in the plane across the crankshaft

    def local_angle(self, c: CylinderVal, theta: float) -> float:
        """The crank angle measured from this cylinder's own top dead centre."""
        return theta - c.pin - self.banks[c.bank]

    def shaking(self, theta: float, omega: float) -> tuple[tuple, tuple]:
        """Total reciprocating inertia force (y, z) N and couple (about y, about z) N m at crank angle theta."""
        fy = fz = my = mz = 0.0
        for c in self.cylinders:
            _, _, ddx = piston(self.local_angle(c, theta), self.r, self.rod)
            f = -self.recip * omega * omega * ddx  # inertia force along the cylinder axis (outward positive)
            ay, az = self.axis(c)
            x = (c.throw - (max(k.throw for k in self.cylinders) / 2)) * self.spacing  # along the crankshaft
            fy += f * ay
            fz += f * az
            my += x * f * az  # a vertical force at x pitches the engine about y
            mz += -x * f * ay
        return (fy, fz), (my, mz)

    def report(self) -> str:
        return (f"{self.name}: {len(self.cylinders)} cylinders, {self.displacement * 1e6:.4g} cm^3 "
                f"({self.bore * 1000:.4g} x {self.stroke * 1000:.4g} mm), rod {self.rod * 1000:.4g} mm "
                f"(r/l {self.r / self.rod:.3g})")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "displacement":
            return Q(self.displacement, units.dim(L=3), None, units.parse("cm^3"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Engine({self.report()})"

    def daponte_key(self):
        return (self.name, self.bore, self.stroke, self.rod, self.recip, tuple(self.banks), self.spacing,
                tuple(c.daponte_key() for c in self.cylinders), tuple(self.firing_order))


def harmonics(samples: list, order: int) -> list:
    """The `order`-th harmonic of a periodic 2-D signal sampled evenly over one revolution: per sample (y, z)."""
    n = len(samples)
    out = []
    coeffs = []
    for d in range(2):
        a = 2 / n * sum(s[d] * math.cos(order * 2 * math.pi * k / n) for k, s in enumerate(samples))
        b = 2 / n * sum(s[d] * math.sin(order * 2 * math.pi * k / n) for k, s in enumerate(samples))
        coeffs.append((a, b))
    for k in range(n):
        t = order * 2 * math.pi * k / n
        out.append(tuple(a * math.cos(t) + b * math.sin(t) for a, b in coeffs))
    return out


def classify(h: list, scale: float) -> tuple[str, float]:
    mags = [math.hypot(*v) for v in h]
    peak, low = max(mags), min(mags)
    if peak <= 1e-9 * max(scale, 1e-30):
        return "none", 0.0
    return ("rotating" if (peak - low) <= 1e-6 * peak else "free"), peak


@dataclass
class BalanceVal:
    rpm: float
    rows: list  # (what, order, class, peak)
    peak_force: float
    peak_couple: float

    def report(self) -> str:
        parts = []
        for what, order, cls, peak in self.rows:
            unit = "N" if what == "force" else "N m"
            name = {1: "primary", 2: "secondary"}[order]
            if cls == "none":
                parts.append(f"{name} {what}: balanced")
            else:
                note = "counterweights can cancel it" if cls == "rotating" else "free: needs balance shafts or remains"
                parts.append(f"{name} {what}: {peak:.4g} {unit} {cls} ({note})")
        return (f"at {self.rpm:g} rpm: " + "; ".join(parts) + f"; reciprocating masses only, rotating masses assumed "
                "balanced, rigid crankshaft")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "free_force":
            return Q(sum(p for w, _, c, p in self.rows if w == "force" and c == "free"), units.dim(M=1, L=1, T=-2),
                     None, units.parse("N"))
        if name == "free_couple":
            return Q(sum(p for w, _, c, p in self.rows if w == "couple" and c == "free"), units.dim(M=1, L=2, T=-2),
                     None, units.parse("N*m"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Balance({self.report()})"

    def daponte_key(self):
        return (self.rpm, tuple((w, o, c, round(p, 9)) for w, o, c, p in self.rows))


def balance(e: EngineVal, rpm: float, samples: int = 720) -> BalanceVal:
    omega = rpm * 2 * math.pi / 60
    forces, couples = [], []
    for k in range(samples):
        f, m = e.shaking(2 * math.pi * k / samples, omega)
        forces.append(f)
        couples.append(m)
    scale = e.recip * e.r * omega * omega * len(e.cylinders)
    rows = []
    for what, data, sc in (("force", forces, scale), ("couple", couples, scale * max(e.spacing, 1e-3))):
        for order in (1, 2):
            cls, peak = classify(harmonics(data, order), sc)
            rows.append((what, order, cls, peak))
    return BalanceVal(rpm, rows, max(math.hypot(*f) for f in forces), max(math.hypot(*m) for m in couples))


def firing_angles(e: EngineVal) -> list:
    """(cylinder, crank angle of its firing) in firing order: each fires at the next top dead centre on its own
    axis after the previous firing. A four-stroke engine must fire them all within 720 degrees."""
    by_num = {c.number: c for c in e.cylinders}
    out = []
    prev = None
    for n in e.firing_order:
        c = by_num[n]
        tdc = (c.pin + e.banks[c.bank]) % (2 * math.pi)  # crank angles where this piston is at top dead centre
        if prev is None:
            angle = tdc
        else:
            angle = tdc + 2 * math.pi * math.ceil((prev + 1e-9 - tdc) / (2 * math.pi))
        out.append((n, angle))
        prev = angle
    span = out[-1][1] - out[0][1]
    if span >= 4 * math.pi - 1e-9:
        raise ValueError(f"firing order {e.firing_order} needs {math.degrees(span):.4g} deg of crank rotation; a "
                         "four-stroke engine fires every cylinder within 720 deg, so this order does not match the "
                         "crankpins and banks")
    return out


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "cylinder": (("number", "count", True), ("bank", "count", True), ("pin", "angle", True), ("throw", "count", False)),
    "engine": (("name", "text", True), ("bore", "length", True), ("stroke", "length", True), ("rod", "length", True),
               ("reciprocating", "mass", True), ("banks", "angles", True), ("spacing", "length", True),
               ("cylinders", "any", True), ("firing_order", "any", False)),
    "balance": (("engine", "any", True), ("rpm", "angvel", True)),
    "firing": (("engine", "any", True),),
    # the four-stroke cycle (engine_cycle.py): pressure trace, IMEP, torque, power, efficiency, rod force
    "cycle": (("engine", "any", True), ("rpm", "angvel", True), ("compression", "scalar", True),
              ("intake", "pressure", False), ("intake_temp", "any", False), ("exhaust", "pressure", False),
              ("afr", "scalar", False), ("fuel", "text_literal", False), ("spark", "angle", False),
              ("burn", "angle", False), ("heat_loss", "bool", False), ("gamma", "scalar", False), ("ve", "scalar", False)),
}
T.OPAQUE_MEMBERS["Engine"] = {"displacement": T.QType(units.dim(L=3)), "report": T.TEXT}
_P = T.QType(units.dim(M=1, L=-1, T=-2))
_F = T.QType(units.dim(M=1, L=1, T=-2))
T.OPAQUE_MEMBERS["Cycle"] = {"peak_pressure": _P, "imep": _P, "torque": T.QType(units.dim(M=1, L=2, T=-2), units.TORQUE),
                             "power": T.QType(units.dim(M=1, L=2, T=-3)), "efficiency": T.SCALAR,
                             "rod_compression": _F, "rod_tension": _F, "report": T.TEXT}
T.OPAQUE_MEMBERS["Balance"] = {"free_force": T.QType(units.dim(M=1, L=1, T=-2)),
                               "free_couple": T.QType(units.dim(M=1, L=2, T=-2)), "report": T.TEXT}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "cylinder":
        return T.OpaqueType("Cylinder")
    if fn == "engine":
        t = bound["cylinders"][1]
        if not (isinstance(t, T.ArrayType) and getattr(t.elem, "kind", "") == "Cylinder"):
            ck.diags.error("TYPE_MISMATCH", "cylinders must be a list of eng.cylinder(...)", bound["cylinders"][0].span)
            return T.ERROR
        if "firing_order" in bound and not (isinstance(bound["firing_order"][1], T.ArrayType)
                                            and T.is_int(bound["firing_order"][1].elem)):
            ck.diags.error("TYPE_MISMATCH", "firing_order lists cylinder numbers, e.g. [1, 8, 4, 3, 6, 5, 7, 2]",
                           bound["firing_order"][0].span)
            return T.ERROR
        return T.OpaqueType("Engine")
    et = bound["engine"][1]
    if not (isinstance(et, T.OpaqueType) and et.kind == "Engine"):
        ck.diags.error("TYPE_MISMATCH", f"'engine' must be from eng.engine(...), found {et}", bound["engine"][0].span)
        return T.ERROR
    if fn == "balance":
        return T.OpaqueType("Balance")
    if fn == "cycle":
        from .engine_cycle import FUELS
        if "fuel" in bound and bound["fuel"][0].value.value not in FUELS:
            ck.diags.error("TYPE_MISMATCH", f"fuel is one of: {', '.join(FUELS)}", bound["fuel"][0].span)
            return T.ERROR
        if "intake_temp" in bound and getattr(bound["intake_temp"][1], "dim", None) != units.dim(Th=1):
            ck.diags.error("TYPE_MISMATCH", "intake_temp is a temperature, e.g. 30 degC", bound["intake_temp"][0].span)
            return T.ERROR
        return T.OpaqueType("Cycle")
    return T.ArrayType(T.ANGLE)  # firing intervals


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "cylinder":
        return CylinderVal(int(a["number"].n), int(a["bank"].n), a["pin"].n,
                           int(a["throw"].n) if "throw" in a else -1)
    if fn == "engine":
        cyls = list(a["cylinders"])
        banks = [b.n for b in (a["banks"].values if hasattr(a["banks"], "values") else a["banks"])]
        if a["bore"].n <= 0 or a["stroke"].n <= 0:
            raise _fail("ENGINE_INVALID", "the bore and the stroke must be positive", e.span)
        if a["rod"].n <= a["stroke"].n / 2:
            raise _fail("ENGINE_INVALID", "the rod must be longer than the crank radius (half the stroke)", e.span)
        nums = [c.number for c in cyls]
        if len(set(nums)) != len(nums):
            raise _fail("ENGINE_INVALID", "cylinder numbers must be unique", e.span)
        for c in cyls:
            if not 0 <= c.bank < len(banks):
                raise _fail("ENGINE_INVALID", f"cylinder {c.number} is on bank {c.bank}, but there are {len(banks)} banks",
                            e.span)
        # crankpins in the order they are written, shared by cylinders with the same pin angle in sequence
        throws: dict = {}
        for i, c in enumerate(cyls):
            if c.throw < 0:
                c.throw = i if len(banks) == 1 else i // len(banks)
            throws[c.throw] = True
        order = [int(x.n) for x in a["firing_order"]] if "firing_order" in a else []
        if order and sorted(order) != sorted(nums):
            raise _fail("ENGINE_INVALID", "firing_order must list every cylinder exactly once", e.span)
        return EngineVal(a["name"], a["bore"].n, a["stroke"].n, a["rod"].n, a["reciprocating"].n, banks,
                         a["spacing"].n, cyls, order)
    eg: EngineVal = a["engine"]
    if fn == "balance":
        return balance(eg, a["rpm"].n * 60 / (2 * math.pi))
    if fn == "cycle":
        from .engine_cycle import FUELS, run
        cr = a["compression"].n
        ve = a["ve"].n if "ve" in a else 0.9
        gamma = a["gamma"].n if "gamma" in a else 1.28
        if cr <= 1 or not 0 < ve <= 1.5 or not 1.0 < gamma < 1.67:
            raise _fail("ENGINE_INVALID", "compression must exceed 1, ve be in (0, 1.5] and gamma in (1, 1.67)", e.span)
        return CycleView(run(eg, a["rpm"].n * 60 / (2 * math.pi), cr,
                             a["intake"].n if "intake" in a else 101325.0,
                             a["intake_temp"].n if "intake_temp" in a else 313.15,
                             a["exhaust"].n if "exhaust" in a else 105000.0,
                             a["afr"].n if "afr" in a else 14.7, FUELS[a.get("fuel", "gasoline")],
                             a["spark"].n if "spark" in a else math.radians(-15),
                             a["burn"].n if "burn" in a else math.radians(50),
                             a["heat_loss"] if "heat_loss" in a else True, gamma, ve=ve))
    if fn == "firing":
        if not eg.firing_order:
            raise _fail("ENGINE_INVALID", "the engine has no firing_order", e.span)
        try:
            ang = firing_angles(eg)
        except ValueError as err:
            raise _fail("ENGINE_INVALID", str(err), e.span) from None
        return [Q((b - a_) % (4 * math.pi), units.DIMLESS, units.ANGLE, units.parse("deg"))
                for (_, a_), (_, b) in zip(ang, ang[1:] + [(ang[0][0], ang[0][1] + 4 * math.pi)])]


class CycleView:
    """The cycle result as a Da Ponte value."""

    def __init__(self, c):
        self.c = c

    def daponte_member(self, name: str):
        from .evaluator import Q

        c = self.c
        P, F = units.dim(M=1, L=-1, T=-2), units.dim(M=1, L=1, T=-2)
        if name == "peak_pressure":
            return Q(c.peak, P, None, units.parse("bar"))
        if name == "imep":
            return Q(c.imep, P, None, units.parse("bar"))
        if name == "torque":
            return Q(c.torque, units.dim(M=1, L=2, T=-2), units.TORQUE, units.parse("N*m"))
        if name == "power":
            return Q(c.power, units.dim(M=1, L=2, T=-3), None, units.parse("kW"))
        if name == "efficiency":
            return Q(c.efficiency, units.DIMLESS)
        if name in ("rod_compression", "rod_tension"):
            return Q(c.rod_force[0 if name == "rod_compression" else 1], F, None, units.parse("N"))
        if name == "report":
            return c.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Cycle({self.c.report()})"

    def daponte_key(self):
        return (self.c.rpm, self.c.compression, round(self.c.work, 9), round(self.c.peak, 6))
