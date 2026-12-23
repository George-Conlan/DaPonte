"""std.aircraft: aircraft geometry and aerodynamics for any module (roadmap item 108).

    import std.aircraft as ac;
    export const wing = ac.surface(name: "wing", airfoil: ac.naca("2412"), span: 10 m, root_chord: 1.6 m,
                                   tip_chord: 1.0 m, dihedral: 3 deg, twist: -2 deg, incidence: 2 deg,
                                   at: [0 m, 0 m, 0 m]);
    export const tail = ac.surface(name: "tail", airfoil: ac.naca("0012"), span: 3.2 m, root_chord: 0.9 m,
                                   tip_chord: 0.6 m, incidence: -1 deg, at: [5 m, 0 m, 0.3 m]);
    export const plane = ac.aircraft(name: "trainer", surfaces: [wing, tail], mass: 900 kg, cg: [0.45 m, 0 m, 0 m]);
    export const cruise = ac.aero(plane, alpha: 3 deg, speed: 55 [m/s], altitude: 1500 m);

The first surface is the reference (its area, mean chord and span). The method and its limits are in vlm.py.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T
from . import units
from . import vlm

FORCE = units.dim(M=1, L=1, T=-2)
T.OPAQUE_MEMBERS["AircraftAero"] = {"cl": T.SCALAR, "cd": T.SCALAR, "cdi": T.SCALAR, "cd0": T.SCALAR, "cm": T.SCALAR,
                                    "lift": T.QType(FORCE), "drag": T.QType(FORCE), "l_over_d": T.SCALAR,
                                    "span_efficiency": T.SCALAR, "report": T.TEXT}
T.OPAQUE_MEMBERS["Stability"] = {"neutral_point": T.QType(units.dim(L=1)), "static_margin": T.SCALAR,
                                 "short_period_hz": T.QType(units.dim(T=-1), units.FREQUENCY),
                                 "short_period_damping": T.SCALAR, "phugoid_period": T.QType(units.dim(T=1)),
                                 "phugoid_damping": T.SCALAR, "dutch_roll_damping": T.SCALAR, "stable": T.BOOL,
                                 "report": T.TEXT}
T.OPAQUE_MEMBERS["Trim"] = {"alpha": T.QType(units.DIMLESS, units.ANGLE), "tail": T.QType(units.DIMLESS, units.ANGLE),
                            "drag": T.QType(FORCE), "power_required": T.QType(units.dim(M=1, L=2, T=-3)),
                            "l_over_d": T.SCALAR, "report": T.TEXT}
T.OPAQUE_MEMBERS["Performance"] = {"stall_speed": T.QType(units.dim(L=1, T=-1)), "climb_rate": T.QType(units.dim(L=1, T=-1)),
                                   "ground_roll": T.QType(units.dim(L=1)), "range": T.QType(units.dim(L=1)),
                                   "endurance": T.QType(units.dim(T=1)), "best_glide": T.SCALAR, "report": T.TEXT}
T.OPAQUE_MEMBERS["VnDiagram"] = {"maneuver_speed": T.QType(units.dim(L=1, T=-1)), "design_load_factor": T.SCALAR,
                                 "design_negative": T.SCALAR, "report": T.TEXT}
T.OPAQUE_MEMBERS["WingLoads"] = {"root_shear": T.QType(FORCE), "root_bending": T.QType(units.dim(M=1, L=2, T=-2)),
                                 "report": T.TEXT}
T.OPAQUE_MEMBERS["PropRun"] = {"thrust": T.QType(FORCE), "power": T.QType(units.dim(M=1, L=2, T=-3)),
                               "torque": T.QType(units.dim(M=1, L=2, T=-2)), "efficiency": T.SCALAR, "ct": T.SCALAR,
                               "cp": T.SCALAR, "advance_ratio": T.SCALAR, "tip_mach": T.SCALAR, "report": T.TEXT}
T.OPAQUE_MEMBERS["PropMatch"] = {"rpm": T.QType(units.dim(T=-1), units.ANGULAR_VELOCITY),
                                 "power": T.QType(units.dim(M=1, L=2, T=-3)), "efficiency": T.SCALAR, "ok": T.BOOL,
                                 "report": T.TEXT}
T.OPAQUE_MEMBERS["Airfoil"] = {"zero_lift_angle": T.QType(units.DIMLESS, units.ANGLE), "cd0": T.SCALAR}
T.OPAQUE_MEMBERS["LiftingSurface"] = {"area": T.QType(units.dim(L=2)), "mac": T.QType(units.dim(L=1)),
                                      "aspect_ratio": T.SCALAR}


def _q(value, dim, unit=None, kind=None):
    from .evaluator import Q

    return Q(value, dim, kind, units.parse(unit) if unit else None)


class AirfoilVal:
    def __init__(self, a: vlm.Airfoil):
        self.a = a

    def daponte_member(self, name: str):
        if name == "zero_lift_angle":
            return _q(self.a.zero_lift_angle(), units.DIMLESS, "deg", units.ANGLE)
        if name == "cd0":
            return _q(self.a.cd0, units.DIMLESS)
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Airfoil({self.a.name}, cd0 {self.a.cd0:.4f})"

    def daponte_key(self):
        return ("airfoil", self.a)


class SurfaceVal:
    def __init__(self, s: vlm.Surface):
        self.s = s

    def aspect_ratio(self) -> float:
        s = self.s
        b = s.span if not s.vertical else 2 * s.span  # a fin's effective aspect ratio counts its mirror image
        return b * b / (s.area if not s.vertical else 2 * s.area)

    def daponte_member(self, name: str):
        if name == "area":
            return _q(self.s.area, units.dim(L=2), "m^2")
        if name == "mac":
            return _q(self.s.mac, units.dim(L=1), "m")
        if name == "aspect_ratio":
            return _q(self.aspect_ratio(), units.DIMLESS)
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        s = self.s
        return (f"Surface({s.name}: {s.airfoil.name}, span {s.span:g} m, chords {s.root_chord:g}/{s.tip_chord:g} m, "
                f"area {s.area:.4g} m^2)")

    def daponte_key(self):
        return ("surface", self.s)


@dataclass(frozen=True)
class Aircraft:
    name: str
    surfaces: tuple
    mass: float
    cg: tuple
    bodies: tuple = ()  # aircraft_cad.Fuselage: drag only (the lattice carries no bodies)

    @property
    def ref(self) -> vlm.Surface:
        return self.surfaces[0]

    def lattice(self) -> vlm.Lattice:
        return _lattice(self.surfaces)


_LAT: dict = {}


def _lattice(surfaces: tuple) -> vlm.Lattice:
    if surfaces not in _LAT:
        _LAT[surfaces] = vlm.Lattice(surfaces).build()
    return _LAT[surfaces]


class AircraftVal:
    def __init__(self, a: Aircraft):
        self.a = a

    def daponte_fmt(self) -> str:
        return f"Aircraft({self.a.name}: {len(self.a.surfaces)} surfaces, {self.a.mass:g} kg)"

    def daponte_key(self):
        return ("aircraft", self.a)


class AeroVal:
    def __init__(self, a: Aircraft, alpha: float, speed: float, altitude: float):
        from .std_jet import isa

        self.a, self.alpha, self.speed, self.altitude = a, alpha, speed, altitude
        t, p = isa(altitude)
        self.rho = p / (287.05 * t)
        ref = a.ref
        self.r = dict(vlm.forces(a.lattice(), alpha, ref.area, ref.mac, a.cg))
        self.q = 0.5 * self.rho * speed * speed
        mu = 1.458e-6 * t ** 1.5 / (t + 110.4)  # Sutherland
        self.body_cd = sum(b.drag_area(self.rho * speed / mu) for b in a.bodies) / ref.area
        self.r["cd0"] += self.body_cd

    @property
    def cd(self) -> float:
        return self.r["cdi"] + self.r["cd0"]

    def efficiency(self) -> float:
        ar = self.a.ref.span ** 2 / self.a.ref.area
        return self.r["cl"] ** 2 / (math.pi * ar * self.r["cdi"]) if self.r["cdi"] > 0 else math.nan

    def report(self) -> str:
        r, s = self.r, self.a.ref
        return (f"{self.a.name} at {math.degrees(self.alpha):.3g} deg, {self.speed:g} m/s, {self.altitude:g} m: CL "
                f"{r['cl']:.4f}, CD {self.cd:.5f} (induced {r['cdi']:.5f}, profile {r['cd0']:.5f} of which bodies "
                f"{self.body_cd:.5f}), Cm about the CG "
                f"{r['cm']:.4f}, lift {self.q * s.area * r['cl']:.5g} N against weight {self.a.mass * 9.80665:.5g} N, "
                f"L/D {r['cl'] / self.cd:.3g}, span efficiency {self.efficiency():.3f}; vortex lattice, inviscid and "
                "incompressible, attached flow (no stall), profile drag from flat-plate friction with a form factor")

    def daponte_member(self, name: str):
        r, s = self.r, self.a.ref
        if name in ("cl", "cdi", "cd0", "cm"):
            return _q(r[name], units.DIMLESS)
        if name == "cd":
            return _q(self.cd, units.DIMLESS)
        if name == "lift":
            return _q(self.q * s.area * r["cl"], FORCE, "N")
        if name == "drag":
            return _q(self.q * s.area * self.cd, FORCE, "N")
        if name == "l_over_d":
            return _q(r["cl"] / self.cd, units.DIMLESS)
        if name == "span_efficiency":
            return _q(self.efficiency(), units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Aero({self.report()})"

    def daponte_key(self):
        return ("aero", self.a, self.alpha, self.speed, self.altitude)


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "naca": (("code", "text_literal", True), ("reynolds", "scalar", False)),
    "surface": (("name", "text", True), ("airfoil", "any", True), ("span", "length", True),
                ("root_chord", "length", True), ("tip_chord", "length", True), ("sweep", "angle", False),
                ("dihedral", "angle", False), ("twist", "angle", False), ("incidence", "angle", False),
                ("at", "length3", True), ("vertical", "bool", False), ("panels", "count", False),
                ("chordwise", "count", False)),
    "aircraft": (("name", "text", True), ("surfaces", "any", True), ("mass", "mass", True), ("cg", "length3", True),
                 ("bodies", "any", False)),
    "fuselage": (("name", "text", True), ("length", "length", True), ("diameter", "length", True),
                 ("at", "length3", True), ("nose", "scalar", False), ("tail", "scalar", False)),
    "part": (("of", "any", True),),
    "stability": (("aircraft", "any", True), ("speed", "speed", True), ("altitude", "length", False),
                  ("inertia", "any", True)),
    "trim": (("aircraft", "any", True), ("speed", "speed", True), ("altitude", "length", False)),
    "propeller": (("name", "text", True), ("diameter", "length", True), ("hub", "length", False),
                  ("blades", "count", True), ("pitch", "length", True), ("chord_root", "length", True),
                  ("chord_tip", "length", True), ("cl_max", "scalar", False), ("cd0", "scalar", False)),
    "prop_at": (("propeller", "any", True), ("rpm", "angvel", True), ("speed", "speed", True),
                ("altitude", "length", False)),
    "prop_match": (("aircraft", "any", True), ("propeller", "any", True), ("speed", "speed", True),
              ("altitude", "length", False), ("power_available", "any", False), ("motor", "any", False),
              ("dc_voltage", "voltage", False), ("gear", "scalar", False)),
    "thrust_check": (("aircraft", "any", True), ("thrust", "force", True), ("speed", "speed", True),
                     ("altitude", "length", False)),
    "vn": (("aircraft", "any", True), ("cl_max", "scalar", True), ("cruise", "speed", True), ("dive", "speed", True),
           ("n_limit", "scalar", False), ("n_negative", "scalar", False), ("cl_negative", "scalar", False)),
    "wing_loads": (("aircraft", "any", True), ("load_factor", "scalar", True), ("speed", "speed", True),
                   ("altitude", "length", False)),
    "performance": (("aircraft", "any", True), ("cl_max", "scalar", True), ("power", "any", True),
                    ("prop_efficiency", "scalar", False), ("altitude", "length", False), ("battery", "any", False),
                    ("fuel", "mass", False), ("sfc", "any", False), ("system_efficiency", "scalar", False)),
    "aero": (("aircraft", "any", True), ("alpha", "angle", True), ("speed", "speed", True),
             ("altitude", "length", False)),
}


def _is(t, kind):
    return isinstance(t, T.OpaqueType) and t.kind == kind


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    if fn == "naca":
        code = bound["code"][0].value.value
        if len(code) != 4 or not code.isdigit():
            return bad("code", 'a NACA 4-digit code is four digits, e.g. "2412"')
        return T.OpaqueType("Airfoil")
    if fn == "surface":
        return T.OpaqueType("LiftingSurface") if _is(bound["airfoil"][1], "Airfoil") else bad("airfoil", "'airfoil' is from ac.naca(...)")
    if fn == "aircraft":
        t = bound["surfaces"][1]
        if not (isinstance(t, T.ArrayType) and _is(t.elem, "LiftingSurface")):
            return bad("surfaces", "surfaces is a list of ac.surface(...), the main wing first")
        if "bodies" in bound and not (isinstance(bound["bodies"][1], T.ArrayType) and _is(bound["bodies"][1].elem, "Fuselage")):
            return bad("bodies", "bodies is a list of ac.fuselage(...)")
        return T.OpaqueType("Aircraft")
    if fn == "fuselage":
        return T.OpaqueType("Fuselage")
    if fn == "propeller":
        return T.OpaqueType("Propeller")
    if fn == "prop_at":
        return T.OpaqueType("PropRun") if _is(bound["propeller"][1], "Propeller") else bad("propeller", "'propeller' is from ac.propeller(...)")
    if fn in ("prop_match", "thrust_check"):
        if not _is(bound["aircraft"][1], "Aircraft"):
            return bad("aircraft", "'aircraft' is from ac.aircraft(...)")
        if fn == "thrust_check":
            return T.OpaqueType("TestResult")
        if not _is(bound["propeller"][1], "Propeller"):
            return bad("propeller", "'propeller' is from ac.propeller(...)")
        if "power_available" in bound and getattr(bound["power_available"][1], "dim", None) != units.dim(M=1, L=2, T=-3):
            return bad("power_available", "power_available is a shaft power, e.g. 80 kW")
        if "motor" in bound and not (_is(bound["motor"][1], "Pmsm") and "dc_voltage" in bound):
            return bad("motor", "'motor' is from mot.pmsm(...) and needs dc_voltage:")
        return T.OpaqueType("PropMatch")
    if fn in ("vn", "wing_loads"):
        if not _is(bound["aircraft"][1], "Aircraft"):
            return bad("aircraft", "'aircraft' is from ac.aircraft(...)")
        return T.OpaqueType("VnDiagram" if fn == "vn" else "WingLoads")
    if fn in ("stability", "trim", "performance"):
        if not _is(bound["aircraft"][1], "Aircraft"):
            return bad("aircraft", "'aircraft' is from ac.aircraft(...)")
        if fn == "stability":
            t = bound["inertia"][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == units.dim(M=1, L=2)):
                return bad("inertia", "inertia is [Ixx, Iyy, Izz], e.g. [1200 [kg*m^2], 1800 [kg*m^2], 2800 [kg*m^2]]")
            return T.OpaqueType("Stability")
        if fn == "trim":
            return T.OpaqueType("Trim")
        if getattr(bound["power"][1], "dim", None) != units.dim(M=1, L=2, T=-3):
            return bad("power", "power is the shaft power, e.g. 75 kW")
        if "battery" in bound and getattr(bound["battery"][1], "dim", None) != units.dim(M=1, L=2, T=-2):
            return bad("battery", "battery is an energy, e.g. 30 kWh")
        if ("fuel" in bound) != ("sfc" in bound):
            ck.diags.error("TYPE_MISMATCH", "give fuel: and sfc: together (sfc per shaft power, e.g. 0.08 [kg/kW/h])", e.span)
            return T.ERROR
        if "sfc" in bound and getattr(bound["sfc"][1], "dim", None) != units.dim(L=-2, T=2):
            return bad("sfc", "sfc is fuel per shaft energy, e.g. 0.08 [kg/kW/h]")
        return T.OpaqueType("Performance")
    if fn == "part":
        if not (_is(bound["of"][1], "LiftingSurface") or _is(bound["of"][1], "Fuselage")):
            return bad("of", "ac.part takes an ac.surface(...) or an ac.fuselage(...)")
        return T.PartType(frozenset())
    return T.OpaqueType("AircraftAero") if _is(bound["aircraft"][1], "Aircraft") else bad("aircraft", "'aircraft' is from ac.aircraft(...)")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("AIRCRAFT_INVALID", msg, e.span)

    def opt(k, d):
        return a[k].n if k in a else d

    if fn == "naca":
        re_ = opt("reynolds", 1e6)
        if re_ <= 1e4:
            raise fail("the Reynolds number is above 10^4 (turbulent skin friction is assumed)")
        return AirfoilVal(vlm.naca(a["code"], re_))
    if fn == "surface":
        n, m = int(opt("panels", 16)), int(opt("chordwise", 4))
        s = vlm.Surface(a["name"], a["airfoil"].a, a["span"].n, a["root_chord"].n, a["tip_chord"].n, opt("sweep", 0.0),
                        opt("dihedral", 0.0), opt("twist", 0.0), opt("incidence", 0.0), tuple(v.n for v in a["at"]),
                        bool(a.get("vertical", False)), n, m)
        if s.span <= 0 or s.root_chord <= 0 or s.tip_chord <= 0 or n < 2 or m < 1 or abs(s.sweep) >= math.radians(70):
            raise fail("positive span and chords, at least 2 spanwise panels and 1 chordwise, sweep below 70 deg")
        if not all(1e-3 <= x <= 1e4 for x in (s.span, s.root_chord, s.tip_chord)) or s.span < s.root_chord / 100:
            raise fail("span and chords between 1 mm and 10 km, and the span at least a hundredth of the root chord")
        return SurfaceVal(s)
    if fn == "fuselage":
        from .aircraft_cad import Fuselage

        f = Fuselage(a["name"], a["length"].n, a["diameter"].n, tuple(v.n for v in a["at"]), opt("nose", 0.2),
                     opt("tail", 0.35))
        if f.length <= 0 or f.diameter <= 0 or f.nose <= 0 or f.tail <= 0 or f.nose + f.tail >= 1:
            raise fail("positive length and diameter; nose and tail shares positive and together below 1")
        return FuselageVal(f)
    if fn in ("stability", "trim", "performance"):
        return _flight_call(fn, a, fail, opt)
    if fn in ("vn", "wing_loads"):
        return _struct_call(fn, a, fail, opt)
    if fn in ("propeller", "prop_at", "prop_match", "thrust_check"):
        return _prop_call(fn, a, fail, opt)
    if fn == "part":
        from . import aircraft_cad, std_cad

        if not std_cad.available():
            raise _fail("BACKEND_MISSING", "aircraft parts need CadQuery (pip install cadquery)", e.span)
        from .std_cad import PartVal

        x = a["of"]
        shape = aircraft_cad.surface_solid(x.s) if isinstance(x, SurfaceVal) else x.f.solid()
        return PartVal(shape)
    if fn == "aircraft":
        surfaces = tuple(sv.s for sv in a["surfaces"])
        if not surfaces or surfaces[0].vertical:
            raise fail("the first surface is the main wing (horizontal): it sets the reference area and chord")
        if sum(len(s.panels()) for s in surfaces) > 1500:
            raise fail("more than 1500 panels: reduce panels: or chordwise:")
        return AircraftVal(Aircraft(a["name"], surfaces, a["mass"].n, tuple(v.n for v in a["cg"]),
                                    tuple(b.f for b in a.get("bodies", []))))
    alt = opt("altitude", 0.0)
    if a["speed"].n <= 0 or not 0 <= alt <= 20000 or abs(a["alpha"].n) > math.radians(20):
        raise fail("a positive speed, altitude 0..20 km, and alpha within 20 deg (attached flow)")
    return AeroVal(a["aircraft"].a, a["alpha"].n, a["speed"].n, alt)


class FuselageVal:
    def __init__(self, f):
        self.f = f

    def daponte_fmt(self) -> str:
        f = self.f
        return (f"Fuselage({f.name}: {f.length:g} m x {f.diameter:g} m, wetted {f.wetted_area():.4g} m^2, form factor "
                f"{f.form_factor():.3f})")

    def daponte_key(self):
        return ("fuselage", self.f)


def _rho(alt: float) -> float:
    from .std_jet import isa

    t, p = isa(alt)
    return p / (287.05 * t)


class StabilityVal:
    def __init__(self, ac_, speed, alt, inertia):
        from . import flight

        self.ac, self.speed, self.alt = ac_, speed, alt
        self.np_, self.sm, self.cma = flight.neutral_point(ac_)
        aero = AeroVal(ac_, math.radians(2), speed, alt)
        self.m = flight.modes(ac_, speed, _rho(alt), inertia, aero.r["cl"] / aero.cd)

    @property
    def stable(self) -> bool:
        m = self.m
        return (self.sm > 0 and m["short_period_damping"] > 0 and m["phugoid_damping"] > 0
                and m.get("dutch_roll_damping", 1.0) > 0)

    def report(self) -> str:
        m = self.m
        dr = (f", Dutch roll {m['dutch_roll_hz']:.3g} Hz damping {m['dutch_roll_damping']:.3g} (C_n_beta "
              f"{m['cn_beta']:.4f})" if "dutch_roll_hz" in m else ", no fin: no Dutch roll estimate")
        return (f"{self.ac.name} at {self.speed:g} m/s: neutral point {self.np_:.4g} m, static margin {self.sm:.1%} "
                f"of the mean chord ({'stable' if self.sm > 0 else 'UNSTABLE'} in pitch), Cm_alpha {self.cma:.3f}/rad; "
                f"short period {m['short_period_hz']:.3g} Hz damping {m['short_period_damping']:.3g}, phugoid period "
                f"{1 / m['phugoid_hz']:.3g} s damping {m['phugoid_damping']:.3g}{dr}; vortex lattice derivatives, "
                "literal mode approximations, stick-fixed")

    def daponte_member(self, name: str):
        m = self.m
        if name == "neutral_point":
            return _q(self.np_, units.dim(L=1), "m")
        if name == "static_margin":
            return _q(self.sm, units.DIMLESS)
        if name == "short_period_hz":
            return _q(m["short_period_hz"], units.dim(T=-1), "Hz", units.FREQUENCY)
        if name == "short_period_damping":
            return _q(m["short_period_damping"], units.DIMLESS)
        if name == "phugoid_period":
            return _q(1 / m["phugoid_hz"], units.dim(T=1), "s")
        if name == "phugoid_damping":
            return _q(m["phugoid_damping"], units.DIMLESS)
        if name == "dutch_roll_damping":
            return _q(m.get("dutch_roll_damping", math.nan), units.DIMLESS)
        if name == "stable":
            return self.stable
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Stability({self.report()})"

    def daponte_key(self):
        return ("stability", self.ac, self.speed, self.alt)


class TrimVal:
    def __init__(self, ac_, speed, alt, alpha, delta, r):
        self.ac, self.speed, self.alt, self.alpha, self.delta, self.r = ac_, speed, alt, alpha, delta, r
        rho = _rho(alt)
        aero = AeroVal(ac_, alpha, speed, alt)
        self.cd = r["cdi"] + aero.r["cd0"]
        self.drag = 0.5 * rho * speed * speed * ac_.ref.area * self.cd

    def report(self) -> str:
        return (f"level flight at {self.speed:g} m/s, {self.alt:g} m: alpha {math.degrees(self.alpha):.3g} deg, tail "
                f"incidence {math.degrees(self.delta):+.3g} deg from its setting, CL {self.r['cl']:.4f}, drag "
                f"{self.drag:.5g} N, power required {self.drag * self.speed / 1000:.4g} kW, L/D "
                f"{self.r['cl'] / self.cd:.3g}; all-moving tail, trimmed drag")

    def daponte_member(self, name: str):
        if name == "alpha":
            return _q(self.alpha, units.DIMLESS, "deg", units.ANGLE)
        if name == "tail":
            return _q(self.delta, units.DIMLESS, "deg", units.ANGLE)
        if name == "drag":
            return _q(self.drag, FORCE, "N")
        if name == "power_required":
            return _q(self.drag * self.speed, units.dim(M=1, L=2, T=-3), "kW")
        if name == "l_over_d":
            return _q(self.r["cl"] / self.cd, units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Trim({self.report()})"

    def daponte_key(self):
        return ("trim", self.ac, self.speed, self.alt)


class PerformanceVal:
    """Point performance from the drag polar CD = CD0 + k CL^2 fitted to the lattice."""

    def __init__(self, ac_, cl_max, power, eta_p, alt, battery, fuel, sfc, eta_sys):
        self.ac, self.alt = ac_, alt
        rho = _rho(alt)
        s, w = ac_.ref.area, ac_.mass * 9.80665
        a1, a2 = AeroVal(ac_, math.radians(1), 50, alt), AeroVal(ac_, math.radians(6), 50, alt)
        k = (a2.cd - a1.cd) / (a2.r["cl"] ** 2 - a1.r["cl"] ** 2)
        cd0 = a1.cd - k * a1.r["cl"] ** 2
        self.k, self.cd0 = k, cd0
        self.v_stall = math.sqrt(2 * w / (rho * s * cl_max))
        self.ld_max = 1 / (2 * math.sqrt(k * cd0))
        cl_md = math.sqrt(cd0 / k)
        self.v_md = math.sqrt(2 * w / (rho * s * cl_md))
        avail = power * eta_p
        best = 0.0
        for i in range(200):  # climb rate: largest excess power over speeds above stall
            v = self.v_stall * (1.1 + 2.5 * i / 199)
            cl = 2 * w / (rho * s * v * v)
            drag = 0.5 * rho * v * v * s * (cd0 + k * cl * cl)
            best = max(best, (avail - drag * v) / w)
        self.roc = best
        v_lof = 1.2 * self.v_stall
        thrust = avail / (0.7 * v_lof)  # mean propeller thrust over the roll, at 70% of lift-off speed
        self.roll = 1.44 * w * w / (9.80665 * rho * s * cl_max * thrust)
        self.range_ = self.endurance = math.nan
        self.source = ""
        if battery is not None:
            self.range_ = battery * eta_sys * eta_p * self.ld_max / w
            cl_e = math.sqrt(3 * cd0 / k)  # minimum power
            v_e = math.sqrt(2 * w / (rho * s * cl_e))
            p_min = 0.5 * rho * v_e ** 3 * s * (cd0 + k * cl_e ** 2)
            self.endurance = battery * eta_sys * eta_p / p_min
            self.source = f"electric: {battery / 3.6e6:.4g} kWh at system efficiency {eta_sys:g}"
        elif fuel is not None:
            self.range_ = eta_p / (sfc * 9.80665) * self.ld_max * math.log(w / (w - fuel * 9.80665))
            self.source = f"Breguet: {fuel:g} kg of fuel at {sfc * 3.6e9:.4g} g/(kW h)"
            cl_e = math.sqrt(3 * cd0 / k)
            ld_e = cl_e / (cd0 + k * cl_e ** 2)
            self.endurance = (eta_p / (sfc * 9.80665)) * ld_e * math.sqrt(2 * rho * s * cl_e) * (
                1 / math.sqrt(w - fuel * 9.80665) - 1 / math.sqrt(w))
        self.power, self.eta_p = power, eta_p

    def report(self) -> str:
        rng = (f"; range {self.range_ / 1000:.4g} km, endurance {self.endurance / 3600:.3g} h ({self.source})"
               if math.isfinite(self.range_) else "")
        return (f"{self.ac.name} at {self.alt:g} m: stall {self.v_stall:.3g} m/s, best glide L/D {self.ld_max:.3g} at "
                f"{self.v_md:.3g} m/s, climb {self.roc:.3g} m/s, ground roll {self.roll:.4g} m{rng}; parabolic polar "
                f"CD = {self.cd0:.4f} + {self.k:.4f} CL^2 from the lattice, propeller efficiency {self.eta_p:g}")

    def daponte_member(self, name: str):
        if name == "stall_speed":
            return _q(self.v_stall, units.dim(L=1, T=-1), "m/s")
        if name == "climb_rate":
            return _q(self.roc, units.dim(L=1, T=-1), "m/s")
        if name == "ground_roll":
            return _q(self.roll, units.dim(L=1), "m")
        if name == "range":
            return _q(self.range_, units.dim(L=1), "km")
        if name == "endurance":
            return _q(self.endurance, units.dim(T=1), "h")
        if name == "best_glide":
            return _q(self.ld_max, units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Performance({self.report()})"

    def daponte_key(self):
        return ("performance", self.ac, self.alt, self.power)


def _flight_call(fn, a, fail, opt):
    from . import flight

    ac_ = a["aircraft"].a
    alt = opt("altitude", 0.0)
    if not 0 <= alt <= 20000:
        raise fail("altitude is within 0..20 km")
    if fn == "stability":
        inertia = tuple(v.n for v in a["inertia"])
        if len(inertia) != 3 or min(inertia) <= 0 or a["speed"].n <= 0:
            raise fail("three positive moments of inertia and a positive speed")
        return StabilityVal(ac_, a["speed"].n, alt, inertia)
    if fn == "trim":
        t = flight.trim(ac_, a["speed"].n, _rho(alt))
        if t is None:
            raise fail(f"{ac_.name} cannot trim at {a['speed'].n:g} m/s with its tailplane (no horizontal tail, or "
                       "beyond 20 deg alpha / 30 deg tail)")
        return TrimVal(ac_, a["speed"].n, alt, *t)
    cl_max, p = a["cl_max"].n, a["power"].n
    eta_p, eta_s = opt("prop_efficiency", 0.8), opt("system_efficiency", 0.9)
    if cl_max <= 0 or p <= 0 or not 0 < eta_p <= 1 or not 0 < eta_s <= 1:
        raise fail("positive CL max and power; efficiencies in (0, 1]")
    fuel = a["fuel"].n if "fuel" in a else None
    if fuel is not None and fuel * 9.80665 >= ac_.mass * 9.80665:
        raise fail("the fuel weighs as much as the whole aircraft")
    return PerformanceVal(ac_, cl_max, p, eta_p, alt, a["battery"].n if "battery" in a else None, fuel,
                          a["sfc"].n if "sfc" in a else None, eta_s)


class VnVal:
    def __init__(self, ac_, d):
        self.ac, self.d = ac_, d

    def report(self) -> str:
        d = self.d
        return (f"{self.ac.name}: stall {d['v_stall']:.3g} m/s, manoeuvre speed {d['v_maneuver']:.3g} m/s; limit "
                f"{d['n_pos']:g} / {d['n_neg']:g}; gusts {d['gust_c'][0]:.3g} / {d['gust_c'][1]:.3g} at cruise "
                f"{d['v_c']:g} m/s, {d['gust_d'][0]:.3g} / {d['gust_d'][1]:.3g} at dive {d['v_d']:g} m/s (alleviation "
                f"{d['kg']:.3f}); design {d['design_pos']:.3g} / {d['design_neg']:.3g}; 14 CFR 23 style, speeds "
                "equivalent at sea level")

    def daponte_member(self, name: str):
        d = self.d
        if name == "maneuver_speed":
            return _q(d["v_maneuver"], units.dim(L=1, T=-1), "m/s")
        if name == "design_load_factor":
            return _q(d["design_pos"], units.DIMLESS)
        if name == "design_negative":
            return _q(d["design_neg"], units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Vn({self.report()})"

    def daponte_key(self):
        return ("vn", self.ac, tuple(sorted((k, str(v)) for k, v in self.d.items())))


class WingLoadsVal:
    def __init__(self, ac_, n, rows, dist):
        self.ac, self.n, self.rows, self.dist = ac_, n, rows, dist

    def report(self) -> str:
        pts = "; ".join(f"y {y:.3g} m: shear {v:.5g} N, bending {m:.5g} N*m" for y, v, m in self.rows[:: max(1, len(self.rows) // 4)])
        return (f"{self.ac.name} wing at {self.n:g} g: root shear {self.rows[0][1]:.5g} N, root bending "
                f"{self.rows[0][2]:.5g} N*m (half span); {pts}; lift shape from the vortex lattice, tail share and "
                "inertia relief neglected (conservative)")

    def daponte_member(self, name: str):
        if name == "root_shear":
            return _q(self.rows[0][1], FORCE, "N")
        if name == "root_bending":
            return _q(self.rows[0][2], units.dim(M=1, L=2, T=-2), "N*m")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"WingLoads({self.report()})"

    def daponte_key(self):
        return ("wing_loads", self.ac, self.n)


def _struct_call(fn, a, fail, opt):
    from . import aerostruct

    ac_ = a["aircraft"].a
    if fn == "vn":
        from .std_aircraft import AeroVal as _A
        r1, r2 = _A(ac_, math.radians(1), 50, 0).r["cl"], _A(ac_, math.radians(4), 50, 0).r["cl"]
        cla = (r2 - r1) / math.radians(3)
        clm = a["cl_max"].n
        if clm <= 0 or a["cruise"].n <= 0 or a["dive"].n <= a["cruise"].n:
            raise fail("a positive CL max and cruise speed, and a dive speed above cruise")
        d = aerostruct.vn(ac_.mass, ac_.ref.area, ac_.ref.mac, cla, clm, opt("cl_negative", -0.8 * clm),
                          opt("n_limit", 3.8), opt("n_negative", -1.52), a["cruise"].n, a["dive"].n)
        return VnVal(ac_, d)
    n = a["load_factor"].n
    if n == 0 or a["speed"].n <= 0:
        raise fail("a non-zero load factor and a positive speed")
    rows, dist = aerostruct.wing_loads(ac_, n, a["speed"].n, _rho(opt("altitude", 0.0)))
    return WingLoadsVal(ac_, n, rows, dist)


class PropellerVal:
    def __init__(self, p):
        self.p = p

    def daponte_fmt(self) -> str:
        p = self.p
        return f"Propeller({p.name}: {p.diameter:g} m, {p.blades} blades, pitch {p.pitch:g} m)"

    def daponte_key(self):
        return ("propeller", self.p)


class PropRunVal:
    def __init__(self, p, rpm, speed, alt, r):
        self.p, self.rpm, self.speed, self.alt, self.r = p, rpm, speed, alt, r

    def report(self) -> str:
        r = self.r
        return (f"{self.p.name} at {self.rpm:.5g} rpm, {self.speed:g} m/s: thrust {r['thrust']:.5g} N, shaft power "
                f"{r['power'] / 1000:.4g} kW, efficiency {r['efficiency']:.3f}, J {r['j']:.3f}, CT {r['ct']:.4f}, "
                f"CP {r['cp']:.4f}, tip Mach {r['tip_mach']:.2f}; blade-element momentum with Prandtl tip loss")

    def daponte_member(self, name: str):
        r = self.r
        if name == "thrust":
            return _q(r["thrust"], FORCE, "N")
        if name == "power":
            return _q(r["power"], units.dim(M=1, L=2, T=-3), "kW")
        if name == "torque":
            return _q(r["torque"], units.dim(M=1, L=2, T=-2), "N*m")
        if name in ("efficiency", "ct", "cp", "tip_mach"):
            return _q(r[name], units.DIMLESS)
        if name == "advance_ratio":
            return _q(r["j"], units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"PropRun({self.report()})"

    def daponte_key(self):
        return ("prop_at", self.p, self.rpm, self.speed, self.alt)


def _drag_at(ac_, speed, alt):
    """Trimmed drag when the aircraft has a tailplane, else the drag at the lift that carries the weight."""
    from . import flight

    rho = _rho(alt)
    t = flight.trim(ac_, speed, rho)
    if t is not None:
        return TrimVal(ac_, speed, alt, *t).drag
    w = ac_.mass * 9.80665
    a1, a2 = AeroVal(ac_, math.radians(1), speed, alt), AeroVal(ac_, math.radians(5), speed, alt)
    cl_need = w / (a1.q * ac_.ref.area)
    f = (cl_need - a1.r["cl"]) / (a2.r["cl"] - a1.r["cl"])
    alpha = math.radians(1) + f * math.radians(4)
    return AeroVal(ac_, alpha, speed, alt).daponte_member("drag").n


class MatchVal:
    def __init__(self, ac_, p, speed, alt, drag, rpm, run, problems):
        self.ac, self.p, self.speed, self.alt, self.drag, self.rpm, self.run, self.problems = (
            ac_, p, speed, alt, drag, rpm, run, problems)

    def report(self) -> str:
        r = self.run
        head = (f"{self.ac.name} cruising at {self.speed:g} m/s needs {self.drag:.5g} N: {self.p.name} gives it at "
                f"{self.rpm:.5g} rpm with {r['power'] / 1000:.4g} kW shaft power, efficiency {r['efficiency']:.3f}, "
                f"tip Mach {r['tip_mach']:.2f}")
        return head + ("; " + "; ".join(self.problems) if self.problems else "; matched")

    def daponte_member(self, name: str):
        if name == "rpm":
            return _q(self.rpm * 2 * math.pi / 60, units.dim(T=-1), "rpm", units.ANGULAR_VELOCITY)
        if name == "power":
            return _q(self.run["power"], units.dim(M=1, L=2, T=-3), "kW")
        if name == "efficiency":
            return _q(self.run["efficiency"], units.DIMLESS)
        if name == "ok":
            return not self.problems
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"PropMatch({self.report()})"

    def daponte_key(self):
        return ("prop_match", self.ac, self.p, self.speed, self.alt)


def _prop_call(fn, a, fail, opt):
    from . import prop as PR
    from .std_test import TestVal

    if fn == "propeller":
        p = PR.Propeller(a["name"], a["diameter"].n, opt("hub", 0.15 * a["diameter"].n), int(a["blades"].n),
                         a["pitch"].n, a["chord_root"].n, a["chord_tip"].n, cl_max=opt("cl_max", 1.2),
                         cd0=opt("cd0", 0.012))
        if p.diameter <= 0 or not 0 <= p.hub < p.diameter or p.blades < 2 or p.pitch <= 0 or min(p.chord_root, p.chord_tip) <= 0:
            raise fail("positive diameter, pitch and chords; a hub smaller than the disc; at least two blades")
        return PropellerVal(p)
    alt = opt("altitude", 0.0)
    rho = _rho(alt)
    if fn == "prop_at":
        rpm = a["rpm"].n * 60 / (2 * math.pi)
        if rpm <= 0 or a["speed"].n < 0:
            raise fail("a positive rpm and a speed that is not negative")
        return PropRunVal(a["propeller"].p, rpm, a["speed"].n, alt, a["propeller"].p.run(rpm, a["speed"].n, rho))
    ac_ = a["aircraft"].a
    v = a["speed"].n
    if v <= 0:
        raise fail("the speed is positive")
    drag = _drag_at(ac_, v, alt)
    if fn == "thrust_check":
        t = a["thrust"].n
        ok = t >= drag
        return TestVal("pass" if ok else "fail", f"{t:.5g} N available against {drag:.5g} N of drag at {v:g} m/s "
                       f"({'enough' if ok else 'NOT enough'}; trimmed when the aircraft has a tailplane)")
    p = a["propeller"].p
    lo, hi = 100.0, 20000.0
    if p.run(hi, v, rho)["thrust"] < drag:
        raise fail(f"{p.name} cannot make {drag:.5g} N at {v:g} m/s below 20000 rpm")
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if p.run(mid, v, rho, 24)["thrust"] < drag else (lo, mid)
    rpm = 0.5 * (lo + hi)
    run = p.run(rpm, v, rho)
    problems = []
    if "power_available" in a and run["power"] > a["power_available"].n:
        problems.append(f"needs {run['power'] / 1000:.4g} kW but only {a['power_available'].n / 1000:.4g} kW is available")
    if "motor" in a:
        gear = opt("gear", 1.0)
        m = a["motor"].m
        w_motor = rpm * gear * 2 * math.pi / 60
        t_need = run["torque"] / gear
        t_have = m.max_torque(w_motor, a["dc_voltage"].n / math.sqrt(3))[0]
        if t_need > t_have:
            problems.append(f"the motor makes {t_have:.4g} N*m at {rpm * gear:.5g} rpm but the propeller needs "
                            f"{t_need:.4g} N*m")
    if run["tip_mach"] > 0.7:
        problems.append(f"tip Mach {run['tip_mach']:.2f} is above 0.7: noisy, and compressibility the model ignores")
    return MatchVal(ac_, p, v, alt, drag, rpm, run, problems)
