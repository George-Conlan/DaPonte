"""std.rotor: rotordynamics for any spinning shaft (roadmap item 99): turbine spools, spindles, motors, wheels.

    import std.rotor as rot;
    export const spool = rot.rotor(name: "spool", material: parts.steel,     // mat.named("1018") in an @cad module
        shafts: [rot.shaft(length: 300 mm, diameter: 30 mm), rot.shaft(length: 200 mm, diameter: 30 mm)],
        discs: [rot.disc(at: 500 mm, mass: 5 kg, polar: 0.05 [kg*m^2], diametral: 0.025 [kg*m^2])],
        bearings: [rot.bearing(at: 0 mm, stiffness: 1e8 [N/m]), rot.bearing(at: 300 mm, stiffness: 1e8 [N/m])]);
    export const diagram = rot.campbell(spool, max_speed: 20000 rpm, orders: [1, 2]);
    export const clear = rot.critical_check(diagram, operating: [8000 rpm, 12000 rpm], margin: 0.15);

The model and its limits are in rotor.py. A critical speed inside the operating range widened by the margin on
each side fails the check (API 684 asks for separation margins of this kind); the report lists every critical
speed found up to max_speed with its engine order.
"""

from __future__ import annotations

import math

from . import rotor as R
from . import typesys as T
from . import units

ANGVEL = units.dim(T=-1)
T.OPAQUE_MEMBERS["Campbell"] = {"criticals": T.ArrayType(T.QType(ANGVEL, units.ANGULAR_VELOCITY)), "report": T.TEXT,
                                "first": T.QType(units.dim(T=-1), units.FREQUENCY)}


class CampbellVal:
    def __init__(self, c: R.Campbell):
        self.c = c

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "criticals":
            return [Q(w, ANGVEL, units.ANGULAR_VELOCITY, units.parse("rpm")) for w, _, _ in self.c.criticals]
        if name == "first":
            return Q(self.c.table[0][0][0], units.dim(T=-1), units.FREQUENCY, units.parse("Hz"))
        if name == "report":
            return self.c.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Campbell({self.c.report()})"

    def daponte_key(self):
        return ("campbell", self.c.rotor.name, tuple(round(w, 6) for w, _, _ in self.c.criticals))


class RotorVal:
    def __init__(self, r: R.Rotor):
        self.r = r

    def daponte_fmt(self) -> str:
        return (f"Rotor({self.r.name}: {self.r.length * 1000:.4g} mm, {len(self.r.discs)} discs, "
                f"{len(self.r.bearings)} bearings)")

    def daponte_key(self):
        return ("rotor", self.r.name, self.r.segments, self.r.discs, self.r.bearings, self.r.e, self.r.rho)


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "shaft": (("length", "length", True), ("diameter", "length", True), ("bore", "length", False)),
    "disc": (("at", "length", True), ("mass", "mass", True), ("polar", "moment", True), ("diametral", "moment", True)),
    "bearing": (("at", "length", True), ("stiffness", "any", True), ("stiffness_y", "any", False),
                ("damping", "any", False)),
    "rotor": (("name", "text", True), ("material", "material", True), ("shafts", "any", True),
              ("discs", "any", False), ("bearings", "any", True), ("elements", "count", False)),
    "campbell": (("rotor", "any", True), ("max_speed", "angvel", True), ("orders", "any", False),
                 ("modes", "count", False), ("steps", "count", False)),
    "critical_check": (("campbell", "any", True), ("operating", "any", True), ("margin", "scalar", False)),
}


def _is_list_of(t, kind: str) -> bool:
    return isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == kind


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    if fn == "shaft":
        return T.OpaqueType("Shaft")
    if fn == "disc":
        return T.OpaqueType("Disc")
    if fn == "bearing":
        for k, d, eg in (("stiffness", units.dim(M=1, T=-2), "1e8 [N/m]"), ("stiffness_y", units.dim(M=1, T=-2), "1e8 [N/m]"),
                         ("damping", units.dim(M=1, T=-1), "200 [N*s/m]")):
            if k in bound and getattr(bound[k][1], "dim", None) != d:
                return bad(k, f"{k} is like {eg}")
        return T.OpaqueType("Bearing")
    if fn == "rotor":
        if not _is_list_of(bound["shafts"][1], "Shaft"):
            return bad("shafts", "shafts is a list of rot.shaft(...), from the start of the rotor to its end")
        if "discs" in bound and not _is_list_of(bound["discs"][1], "Disc"):
            return bad("discs", "discs is a list of rot.disc(...)")
        if not _is_list_of(bound["bearings"][1], "Bearing"):
            return bad("bearings", "bearings is a list of rot.bearing(...)")
        return T.OpaqueType("Rotor")
    if fn == "campbell":
        rt = bound["rotor"][1]
        if not (isinstance(rt, T.OpaqueType) and rt.kind == "Rotor"):
            return bad("rotor", "'rotor' is from rot.rotor(...)")
        if "orders" in bound:
            ot = bound["orders"][1]
            if not (isinstance(ot, T.ArrayType) and isinstance(ot.elem, T.QType) and ot.elem.dim == units.DIMLESS):
                return bad("orders", "orders is a list of engine orders, e.g. [1, 2]")
        return T.OpaqueType("Campbell")
    ct = bound["campbell"][1]
    if not (isinstance(ct, T.OpaqueType) and ct.kind == "Campbell"):
        return bad("campbell", "'campbell' is from rot.campbell(...)")
    ot = bound["operating"][1]
    items = getattr(bound["operating"][0].value, "items", None)
    if not (isinstance(ot, T.ArrayType) and isinstance(ot.elem, T.QType) and ot.elem.dim == ANGVEL) \
            or (items is not None and len(items) != 2):
        return bad("operating", "operating is the speed range [low, high], e.g. [8000 rpm, 12000 rpm]")
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("ROTOR_INVALID", msg, e.span)

    if fn == "shaft":
        bore = a["bore"].n if "bore" in a else 0.0
        if a["length"].n <= 0 or not 0 <= bore < a["diameter"].n:
            raise fail("a shaft has a positive length and a bore smaller than its diameter")
        return R.Segment(a["length"].n, a["diameter"].n, bore)
    if fn == "disc":
        if a["mass"].n <= 0 or a["polar"].n < 0 or a["diametral"].n < 0:
            raise fail("a disc has a positive mass and non-negative inertias")
        return R.Disc(a["at"].n, a["mass"].n, a["polar"].n, a["diametral"].n)
    if fn == "bearing":
        kx = a["stiffness"].n
        ky = a["stiffness_y"].n if "stiffness_y" in a else kx
        c = a["damping"].n if "damping" in a else 0.0
        if kx <= 0 or ky <= 0 or c < 0:
            raise fail("bearing stiffness is positive and damping not negative")
        return R.Bearing(a["at"].n, kx, ky, c, c)
    if fn == "rotor":
        m = a["material"]
        if m.stiffness is None:
            raise fail(f"material '{m.name}' has no stiffness (Young's modulus)")
        shafts, discs, bearings = tuple(a["shafts"]), tuple(a.get("discs", [])), tuple(a["bearings"])
        length = sum(s.length for s in shafts)
        for what, items in (("disc", discs), ("bearing", bearings)):
            for it in items:
                if not -1e-9 <= it.at <= length + 1e-9:
                    raise fail(f"a {what} at {it.at * 1000:g} mm is off the {length * 1000:g} mm rotor")
        if len(bearings) < 2 and not any(b.kxx > 0 for b in bearings):
            raise fail("a rotor needs bearings to stand on")
        n = int(a["elements"].n) if "elements" in a else 8
        return RotorVal(R.Rotor(shafts, discs, bearings, m.stiffness.n, m.density.n, a["name"], max(2, n)))
    if fn == "campbell":
        top = a["max_speed"].n
        orders = tuple(o.n for o in a["orders"]) if "orders" in a else (1.0,)
        if top <= 0 or any(o <= 0 for o in orders):
            raise fail("max_speed and every engine order are positive")
        modes = int(a["modes"].n) if "modes" in a else 4
        steps = int(a["steps"].n) if "steps" in a else 40
        return CampbellVal(R.campbell(a["rotor"].r, top, orders, modes, steps))
    c: R.Campbell = a["campbell"].c
    lo, hi = (w.n for w in a["operating"])
    m = a["margin"].n if "margin" in a else 0.15
    if lo > hi or m < 0:
        raise fail("operating is [low, high] and the margin is not negative")
    band = (lo * (1 - m), hi * (1 + m))
    rpm = 60 / (2 * math.pi)
    inside = [(w, o) for w, o, _ in c.criticals if band[0] <= w <= band[1]]
    if band[1] > c.speeds[-1]:
        return TestVal("unknown", f"the Campbell diagram stops at {c.speeds[-1] * rpm:.5g} rpm, below the top of the "
                       f"band {band[1] * rpm:.5g} rpm: raise max_speed")
    if inside:
        return TestVal("fail", "critical speed " + ", ".join(f"{w * rpm:.5g} rpm ({o:g}x)" for w, o in inside)
                       + f" inside {lo * rpm:.5g}..{hi * rpm:.5g} rpm widened by {m:.0%}: " + c.report())
    return TestVal("pass", f"no critical speed within {band[0] * rpm:.5g}..{band[1] * rpm:.5g} rpm; " + c.report())
