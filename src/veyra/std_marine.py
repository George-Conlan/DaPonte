"""std.marine: underwater vehicles (roadmap item 122c).

    import std.marine as sea;
    export const rov = sea.vehicle(name: "bench ROV", hull: parts.hull, mass: 2.4 kg, com: [0 mm, 0 mm, -15 mm],
                                   water: "fresh", cd: 0.9);
    export const floats = rov.net_buoyancy;                          // + floats up, - sinks
    export const thrusters = [sea.thruster(at: [100 mm, 80 mm, 0 mm], direction: [1, 0, 0], max: 20 N), ...];
    export const control = sea.allocate(rov, thrusters, force: [20 N, 0 N, 0 N], moment: [0 [N*m], 0 [N*m], 0 [N*m]]);
    export const top = sea.top_speed(rov, thrusters);

Buoyancy comes from the CAD hull's displaced volume and its centroid (the centre of buoyancy), fully submerged;
the weight and centre of gravity are declared (or weighed). Drag is 1/2 rho Cd A v^2 with A the hull's frontal
area seen along +x (Cd stated; use std.cfd with fluid: "water" to estimate it). Thruster allocation solves the
least-squares thrusts for a requested force and moment, reports which of the six motions the thrusters cannot
produce at all, and fails when a thruster would exceed its maximum.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T
from . import units

G = 9.80665
WATER = {"fresh": 998.2, "salt": 1025.0}
AXES = ("surge (x)", "sway (y)", "heave (z)", "roll", "pitch", "yaw")


def hull_volume(part) -> tuple[float, tuple]:
    """(volume m^3, centroid m) of the hull solid."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(part.shape.val().wrapped, g)
    c = g.CentreOfMass()
    return g.Mass() * 1e-9, (c.X() / 1000, c.Y() / 1000, c.Z() / 1000)


@dataclass
class VehicleVal:
    name: str
    volume: float
    cob: tuple  # centre of buoyancy, m
    mass: float
    cog: tuple  # centre of gravity, m
    rho: float
    cd: float
    area: float  # frontal area along +x, m^2

    @property
    def buoyancy(self) -> float:
        return self.rho * G * self.volume

    @property
    def net(self) -> float:
        return self.buoyancy - self.mass * G

    @property
    def bg(self) -> float:
        """Height of the centre of buoyancy above the centre of gravity (m); positive is self-righting."""
        return self.cob[2] - self.cog[2]

    def report(self) -> str:
        trim = ("floats" if self.net > 0 else "sinks") + f" with {abs(self.net):.3g} N net"
        right = (f"self-righting: centre of buoyancy {self.bg * 1000:.3g} mm above the centre of gravity, "
                 f"{self.mass * G * self.bg * math.sin(math.radians(10)):.3g} N m restoring at 10 deg of roll"
                 if self.bg > 0 else
                 f"NOT self-righting: centre of buoyancy {abs(self.bg) * 1000:.3g} mm below the centre of gravity")
        return (f"{self.name}: displaces {self.volume * 1e6:.4g} cm^3 ({self.buoyancy:.4g} N buoyancy in "
                f"{'salt' if self.rho > 1000 else 'fresh'} water), weighs {self.mass * G:.4g} N, {trim}; {right}; "
                "fully submerged, rigid hull")

    def drag(self, v: float) -> float:
        return 0.5 * self.rho * self.cd * self.area * v * v

    def veyra_member(self, name: str):
        from .evaluator import Q

        F = units.dim(M=1, L=1, T=-2)
        if name == "net_buoyancy":
            return Q(self.net, F, None, units.parse("N"))
        if name == "buoyancy":
            return Q(self.buoyancy, F, None, units.parse("N"))
        if name == "righting":
            return Q(self.bg, units.dim(L=1), None, units.parse("mm"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def veyra_fmt(self) -> str:
        return f"Vehicle({self.report()})"

    def veyra_key(self):
        return (self.name, round(self.volume, 12), self.mass, self.cog, self.rho, self.cd)


@dataclass
class ThrusterVal:
    at: tuple  # m
    direction: tuple  # unit
    max: float  # N

    def column(self, ref: tuple) -> list:
        r = [a - b for a, b in zip(self.at, ref)]
        d = self.direction
        m = (r[1] * d[2] - r[2] * d[1], r[2] * d[0] - r[0] * d[2], r[0] * d[1] - r[1] * d[0])
        return list(d) + list(m)

    def veyra_fmt(self) -> str:
        return f"Thruster(at {tuple(round(c * 1000, 3) for c in self.at)} mm, direction {self.direction}, max {self.max:g} N)"

    def veyra_key(self):
        return (self.at, self.direction, self.max)


def allocate(v: VehicleVal, thrusters: list, wrench: list) -> tuple[str, str, list]:
    import numpy as np

    B = np.array([t.column(v.cog) for t in thrusters]).T  # 6 x n
    sol, *_ = np.linalg.lstsq(B, np.array(wrench), rcond=None)
    got = B @ sol
    u, s, vt = np.linalg.svd(B)
    rank = int((s > 1e-9 * max(s.max(), 1e-30)).sum())
    lines = []
    blind = []
    if rank < 6:
        null = u[:, rank:]  # wrench directions the thrusters cannot produce
        for i, name in enumerate(AXES):
            if np.linalg.norm(null[i, :]) > 0.5:
                blind.append(name)
        lines.append(f"cannot produce: {', '.join(blind) or 'a combination of motions'} ({rank} of 6 controllable)")
    miss = float(np.linalg.norm(got - np.array(wrench)))
    over = [(i, float(x)) for i, x in enumerate(sol) if abs(x) > thrusters[i].max * (1 + 1e-9)]
    status = "pass"
    if miss > 1e-6 * max(1.0, float(np.linalg.norm(wrench))):
        status = "fail"
        left = got - np.array(wrench)
        parts = [f"{AXES[i]} {left[i]:+.3g} {'N' if i < 3 else 'N m'}" for i in range(6) if abs(left[i]) > 1e-9]
        lines.append("not exactly achievable: the closest thrusts leave " + ", ".join(parts))
    if over:
        status = "fail"
        lines += [f"thruster {i + 1} would need {abs(x):.3g} N of its {thrusters[i].max:g} N" for i, x in over]
    lines.insert(0, "thrusts: " + ", ".join(f"{x:.3g} N" for x in sol))
    return status, "; ".join(lines), [float(x) for x in sol]


def top_speed(v: VehicleVal, thrusters: list) -> float:
    """Forward speed where the thrusters' best surge force equals the drag. Sway, heave and yaw are held at zero;
    roll and pitch moments are left to the hull's righting moment (centre of buoyancy above the centre of gravity)."""
    import numpy as np
    from scipy.optimize import linprog

    B = np.array([t.column(v.cog) for t in thrusters]).T
    n = len(thrusters)
    # maximize surge force subject to zero other forces and moments and each thruster within +-max
    hold = B[[1, 2, 5]]
    res = linprog(-B[0], A_eq=hold, b_eq=np.zeros(3), bounds=[(-t.max, t.max) for t in thrusters], method="highs")
    if not res.success:
        return 0.0
    f = float(B[0] @ res.x)
    return math.sqrt(max(f, 0.0) / (0.5 * v.rho * v.cd * v.area)) if v.area > 0 else 0.0


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "vehicle": (("name", "text", True), ("hull", "part", True), ("mass", "mass", True), ("com", "length3", True),
                ("water", "text_literal", False), ("cd", "scalar", False)),
    "thruster": (("at", "length3", True), ("direction", "any", True), ("max", "force", True)),
    "allocate": (("vehicle", "any", True), ("thrusters", "any", True), ("force", "any", True), ("moment", "any", False)),
    "top_speed": (("vehicle", "any", True), ("thrusters", "any", True)),
    "drag": (("vehicle", "any", True), ("speed", "speed", True)),
}
T.OPAQUE_MEMBERS["MarineVehicle"] = {"net_buoyancy": T.QType(units.dim(M=1, L=1, T=-2)),
                                     "buoyancy": T.QType(units.dim(M=1, L=1, T=-2)),
                                     "righting": T.QType(units.dim(L=1)), "report": T.TEXT}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "vehicle":
        if "water" in bound and bound["water"][0].value.value not in WATER:
            ck.diags.error("TYPE_MISMATCH", f"water is one of: {', '.join(WATER)}", bound["water"][0].span)
            return T.ERROR
        return T.OpaqueType("MarineVehicle")
    if fn == "thruster":
        t = bound["direction"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == units.DIMLESS):
            ck.diags.error("TYPE_MISMATCH", "direction is three plain numbers, e.g. [1, 0, 0]", bound["direction"][0].span)
            return T.ERROR
        return T.OpaqueType("Thruster")
    vt = bound["vehicle"][1]
    if not (isinstance(vt, T.OpaqueType) and vt.kind == "MarineVehicle"):
        ck.diags.error("TYPE_MISMATCH", f"'vehicle' must be from sea.vehicle(...), found {vt}", bound["vehicle"][0].span)
        return T.ERROR
    if fn == "drag":
        return T.QType(units.dim(M=1, L=1, T=-2))
    tt = bound["thrusters"][1]
    if not (isinstance(tt, T.ArrayType) and getattr(tt.elem, "kind", "") == "Thruster"):
        ck.diags.error("TYPE_MISMATCH", "thrusters must be a list of sea.thruster(...)", bound["thrusters"][0].span)
        return T.ERROR
    if fn == "top_speed":
        return T.QType(units.dim(L=1, T=-1))
    for key, dim, eg in (("force", units.dim(M=1, L=1, T=-2), "[20 N, 0 N, 0 N]"),
                         ("moment", units.dim(M=1, L=2, T=-2), "[0 [N*m], 0 [N*m], 1 [N*m]]")):
        if key not in bound:
            continue
        t = bound[key][1]
        items = getattr(bound[key][0].value, "items", None)
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == dim) or (
                items is not None and len(items) != 3):
            ck.diags.error("TYPE_MISMATCH", f"{key} is three values along x, y, z, e.g. {eg}", bound[key][0].span)
            return T.ERROR
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "vehicle":
        from .std_cad import available
        from .std_cfd import _tessellate, frontal_area

        if not available():
            raise _fail("BACKEND_MISSING", "sea.vehicle measures the hull with CadQuery: pip install cadquery", e.span)
        vol, cob = hull_volume(a["hull"])
        verts, tris = _tessellate(a["hull"], 0.5)
        return VehicleVal(a["name"], vol, cob, a["mass"].n, tuple(c.n for c in a["com"]),
                          WATER[a.get("water", "fresh")], a["cd"].n if "cd" in a else 1.0, frontal_area(verts, tris))
    if fn == "thruster":
        d = [c.n for c in a["direction"]]
        n = math.sqrt(sum(x * x for x in d))
        if n == 0 or a["max"].n <= 0:
            raise _fail("TYPE_MISMATCH", "a thruster needs a direction and a positive maximum thrust", e.span)
        return ThrusterVal(tuple(c.n for c in a["at"]), tuple(x / n for x in d), a["max"].n)
    v: VehicleVal = a["vehicle"]
    if fn == "drag":
        return Q(v.drag(a["speed"].n), units.dim(M=1, L=1, T=-2), None, units.parse("N"))
    th = list(a["thrusters"])
    if fn == "top_speed":
        return Q(top_speed(v, th), units.dim(L=1, T=-1), None, units.parse("m/s"))
    w = [x.n for x in a["force"]] + ([x.n for x in a["moment"]] if "moment" in a else [0.0, 0.0, 0.0])
    status, msg, _ = allocate(v, th, w)
    return TestVal(status, msg)
