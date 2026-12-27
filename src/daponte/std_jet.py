"""std.jet: gas-turbine cycle analysis (roadmap item 95).

    import std.jet as jet;
    export const small = jet.turbojet(name: "RC turbojet", mass_flow: 0.25 [kg/s], pressure_ratio: 3.5,
                                      turbine_inlet: 1100 K, eta_compressor: 0.75, eta_turbine: 0.8);
    export const static_run = jet.run(small, mach: 0, altitude: 0 m);
    export const thrust = static_run.thrust;

The textbook two-gamma model (e.g. Saravanamuttoo, Rogers and Cohen, "Gas Turbine Theory"): air in the cold
section (cp 1005 J/(kg K), gamma 1.4), combustion products in the hot section (cp 1148, gamma 1.333). Stations:
0 ambient (ISA atmosphere), 2 compressor face (ram rise through an intake of stated efficiency), 3 compressor
exit, 4 turbine inlet (burner pressure loss), 5 turbine exit (turbine work = compressor work / mechanical
efficiency), 9 nozzle exit. A convergent nozzle chokes when the pressure ratio across it exceeds the critical
ratio ((gamma+1)/2)^(gamma/(gamma-1)) and then adds pressure thrust; a convergent-divergent nozzle expands fully.
The fuel-air ratio comes from the burner's energy balance with a lower heating value of 43.1 MJ/kg (kerosene).
Constant specific heats per section are an approximation; reports say so.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T
from . import units

CPA, GA = 1005.0, 1.4
CPG, GG = 1148.0, 4.0 / 3.0
R = 287.0


def isa(h: float) -> tuple[float, float]:
    """ISA temperature (K) and pressure (Pa) at geometric altitude h (m), troposphere and lower stratosphere."""
    if h <= 11000:
        t = 288.15 - 0.0065 * h
        return t, 101325.0 * (t / 288.15) ** 5.25588
    t11, p11 = 216.65, 22632.1
    return t11, p11 * math.exp(-9.80665 * (h - 11000) / (R * t11))


@dataclass
class TurbojetVal:
    name: str
    mass_flow: float  # kg/s of air
    pr: float
    tit: float  # K
    eta_c: float
    eta_t: float
    eta_i: float
    eta_b: float
    eta_m: float
    eta_j: float
    burner_loss: float  # fraction of p03
    lhv: float
    nozzle: str  # "convergent" | "cd"
    ideal: bool = False  # one gas everywhere (cold properties): for checking against the ideal Brayton cycle
    compressor: object = None  # a turbo.AxialStage or turbo.Centrifugal the pressure ratio came from
    gas: str = "two_gamma"  # "two_gamma" (constant cp per section) or "real" (Cantera properties, realgas.py)

    def daponte_fmt(self) -> str:
        return (f"Turbojet({self.name}: {self.mass_flow:g} kg/s, pressure ratio {self.pr:g}, turbine inlet "
                f"{self.tit:g} K, {self.nozzle} nozzle)")

    def daponte_key(self):
        return tuple(sorted((k, repr(v)) for k, v in vars(self).items()))


@dataclass
class RunVal:
    stations: dict  # name -> (T0 K, p0 Pa)
    thrust: float
    fuel_flow: float
    sfc: float  # kg/(N s)
    specific_thrust: float  # N per kg/s of air
    v_jet: float
    v_flight: float
    choked: bool
    thermal: float
    propulsive: float
    mach: float
    altitude: float
    turbine_work: float = 0.0  # J per kg of gas the turbine must deliver
    tit: float = 0.0
    compressor_note: str = ""
    model: str = "two-gamma model, constant specific heats per section"

    def report(self) -> str:
        st = ", ".join(f"{k} {t:.4g} K {p / 1e5:.4g} bar" for k, (t, p) in self.stations.items())
        prop = f", propulsive {self.propulsive:.1%}" if self.v_flight > 0 else ""
        return (f"Mach {self.mach:g} at {self.altitude:g} m: thrust {self.thrust:.4g} N, fuel {self.fuel_flow * 1000:.4g} g/s, "
                f"SFC {self.sfc * 3600:.4g} kg/(N h), specific thrust {self.specific_thrust:.4g} N s/kg, jet "
                f"{self.v_jet:.4g} m/s, nozzle {'choked' if self.choked else 'not choked'}; thermal efficiency "
                f"{self.thermal:.1%}{prop}; stations: {st}; {self.model}"
                + self.compressor_note)

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "thrust":
            return Q(self.thrust, units.dim(M=1, L=1, T=-2), None, units.parse("N"))
        if name == "fuel_flow":
            return Q(self.fuel_flow, units.dim(M=1, T=-1), None, units.parse("g/s"))
        if name == "sfc":
            return Q(self.sfc, units.dim(T=1, L=-1), None, None)
        if name == "thermal_efficiency":
            return Q(self.thermal, units.DIMLESS)
        if name == "choked":
            return self.choked
        if name == "compressor_outlet_temperature":  # station 3, total: what the combustor takes in
            return Q(self.stations["3"][0], units.dim(Th=1), units.TEMPERATURE, units.parse("K"))
        if name == "compressor_outlet_pressure":
            return Q(self.stations["3"][1], units.dim(M=1, L=-1, T=-2), None, units.parse("bar"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"JetRun({self.report()})"

    def daponte_key(self):
        return (self.mach, self.altitude, round(self.thrust, 9))


def run(e: TurbojetVal, mach: float, altitude: float) -> RunVal:
    if e.gas == "real":
        from . import realgas
        return realgas.run(e, mach, altitude)
    cpg, gg = (CPA, GA) if e.ideal else (CPG, GG)
    t0, p0 = isa(altitude)
    v0 = mach * math.sqrt(GA * R * t0)
    t02 = t0 * (1 + (GA - 1) / 2 * mach * mach)
    p02 = p0 * (1 + e.eta_i * (GA - 1) / 2 * mach * mach) ** (GA / (GA - 1))
    t03 = t02 * (1 + (e.pr ** ((GA - 1) / GA) - 1) / e.eta_c)
    p03 = e.pr * p02
    wc = CPA * (t03 - t02)
    f = (cpg * e.tit - CPA * t03) / (e.eta_b * e.lhv - cpg * e.tit)
    if f <= 0:
        raise ValueError("the turbine inlet temperature is not above the compressor exit: no fuel would be burned")
    p04 = p03 * (1 - e.burner_loss)
    t05 = e.tit - wc / (e.eta_m * (1 + f) * cpg)
    base = 1 - (e.tit - t05) / (e.eta_t * e.tit)
    if base <= 0:
        raise ValueError("the turbine cannot supply the compressor's work at this pressure ratio and efficiency")
    p05 = p04 * base ** (gg / (gg - 1))
    if p05 <= p0:
        raise ValueError(f"after the turbine only {p05 / 1e5:.3g} bar is left, below ambient {p0 / 1e5:.3g} bar: "
                         "no jet thrust")
    crit = ((gg + 1) / 2) ** (gg / (gg - 1))
    mdot_g = e.mass_flow * (1 + f)
    choked = e.nozzle == "convergent" and p05 / p0 > crit
    if choked:
        tc = 2 * t05 / (gg + 1)
        pc = p05 / crit
        vj = math.sqrt(gg * R * tc)
        area = mdot_g * R * tc / (pc * vj)
        thrust = mdot_g * vj - e.mass_flow * v0 + area * (pc - p0)
        t9, p9 = tc, pc
    else:
        dt = e.eta_j * t05 * (1 - (p0 / p05) ** ((gg - 1) / gg))
        vj = math.sqrt(2 * cpg * dt)
        thrust = mdot_g * vj - e.mass_flow * v0
        t9, p9 = t05 - dt, p0
    fuel = e.mass_flow * f
    # effective jet velocity: the fully expanded velocity giving the same thrust (counts pressure thrust)
    ve = (thrust + e.mass_flow * v0) / mdot_g
    dke = 0.5 * mdot_g * ve * ve - 0.5 * e.mass_flow * v0 * v0
    thermal = dke / (fuel * e.lhv)
    propulsive = thrust * v0 / dke if v0 > 0 else 0.0
    stations = {"2": (t02, p02), "3": (t03, p03), "4": (e.tit, p04), "5": (t05, p05), "9": (t9, p9)}
    note = ""
    if e.compressor is not None and abs(e.compressor.t_in - t02) > 0.03 * t02:
        note = (f"; the compressor was designed for {e.compressor.t_in:.4g} K at its face but sees {t02:.4g} K here: "
                "its pressure ratio is the design value (no map)")
    return RunVal(stations, thrust, fuel, fuel / thrust if thrust > 0 else math.inf, thrust / e.mass_flow, vj, v0,
                  choked, thermal, propulsive, mach, altitude, wc / (e.eta_m * (1 + f)), e.tit, note)


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "turbojet": (("name", "text", True), ("mass_flow", "any", True), ("pressure_ratio", "scalar", False),
                 ("compressor", "any", False),
                 ("turbine_inlet", "any", True), ("eta_compressor", "scalar", False), ("eta_turbine", "scalar", False),
                 ("eta_intake", "scalar", False), ("eta_burner", "scalar", False), ("eta_mechanical", "scalar", False),
                 ("eta_nozzle", "scalar", False), ("burner_loss", "scalar", False), ("nozzle", "text_literal", False),
                 ("ideal", "bool", False), ("gas", "text_literal", False)),
    "run": (("engine", "any", True), ("mach", "scalar", True), ("altitude", "length", True)),
    "axial": (("kind", "text_literal", True), ("rpm", "angvel", True), ("mean_radius", "length", True),
              ("axial_velocity", "speed", True), ("loading", "scalar", True), ("reaction", "scalar", False),
              ("inlet_temp", "any", True), ("efficiency", "scalar", False), ("solidity", "scalar", False),
              ("stages", "count", False)),
    "centrifugal": (("rpm", "angvel", True), ("diameter", "length", True), ("blades", "count", True),
                    ("inlet_temp", "any", True), ("efficiency", "scalar", False), ("power_input", "scalar", False)),
    "stage_check": (("stage", "any", True),),
    # an axial stage's flow angles at another radius, by free vortex (swirl times radius constant, the axial
    # velocity the same): the hub and tip sections of a twisted blade
    "angles": (("stage", "any", True), ("radius", "length", True)),
    "turbine_check": (("run", "any", True), ("turbine", "any", True)),
    "nozzle": (("throat_area", "quantity", True), ("exit_area", "quantity", True), ("supply", "pressure", True),
               ("supply_temp", "any", True), ("back", "pressure", True), ("gamma", "scalar", False)),
}
_SPEC_WORK = units.dim(L=2, T=-2)
T.OPAQUE_MEMBERS["TurboStage"] = {"pressure_ratio": T.SCALAR, "temperature_rise": T.QType(units.dim(Th=1), units.TEMP_DIFF),
                                  "work": T.QType(_SPEC_WORK), "blade_speed": T.QType(units.dim(L=1, T=-1)),
                                  "de_haller": T.SCALAR, "diffusion_factor": T.SCALAR, "efficiency": T.SCALAR,
                                  "rotor_inlet": T.ANGLE, "rotor_outlet": T.ANGLE, "vane_inlet": T.ANGLE,
                                  "vane_outlet": T.ANGLE, "report": T.TEXT}
# an axial stage's flow angles at the mean radius, from the axis, positive the way the rotor turns: the rotor's
# relative inlet and outlet angles and its vane's (the stator after a compressor rotor, the nozzle before a turbine
# rotor; a repeating stage, so the vane takes the flow from the rotor's exit swirl back to its inlet swirl); for
# cad.blade_section, whose metal angles differ from these by the incidence and the deviation
_STAGE_ANGLES = ("rotor_inlet", "rotor_outlet", "vane_inlet", "vane_outlet")
T.OPAQUE_MEMBERS["BladeAngles"] = {**{k: T.ANGLE for k in _STAGE_ANGLES}, "reaction": T.SCALAR}


def _swirl_angles(c1: float, c2: float, u: float, ca: float) -> dict:
    return {"rotor_inlet": math.atan2(c1 - u, ca), "rotor_outlet": math.atan2(c2 - u, ca),
            "vane_inlet": math.atan2(c2, ca), "vane_outlet": math.atan2(c1, ca)}


class AnglesVal:
    """jet.angles(stage, radius:): an axial stage's flow angles at a radius, by free vortex."""

    def __init__(self, radius: float, angles: dict, reaction: float):
        self.radius, self.angles, self.reaction = radius, angles, reaction

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "reaction":
            return Q(self.reaction, units.DIMLESS)
        return Q(self.angles[name], units.DIMLESS, units.ANGLE, units.parse("deg"))

    def daponte_fmt(self) -> str:
        d = {k: v * (180.0 / math.pi) for k, v in self.angles.items()}
        return (f"BladeAngles(at {self.radius * 1000:.4g} mm: rotor {d['rotor_inlet']:.4g} -> {d['rotor_outlet']:.4g} "
                f"deg, vane {d['vane_inlet']:.4g} -> {d['vane_outlet']:.4g} deg, reaction {self.reaction:.3g}"
                + ("; the reaction is negative here: raise the stage's reaction" if self.reaction < 0 else "")
                + "; free vortex)")

    def daponte_key(self):
        return ("angles", self.radius, self.reaction, tuple(self.angles[k] for k in _STAGE_ANGLES))


class StageVal:
    """jet.axial(...) or jet.centrifugal(...): a meanline compressor or turbine (turbo.py)."""

    def __init__(self, stage):
        self.stage = stage

    def overall_efficiency(self) -> float:
        """Isentropic efficiency of the whole machine (stages compound: lower than the stage value for a compressor)."""
        st = self.stage
        pr, dt = st.pressure_ratio(), st.temperature_change()
        if getattr(st, "kind", "compressor") == "compressor":
            return st.t_in * (pr ** (0.4 / 1.4) - 1) / dt
        return dt / (st.t_in * (1 - pr ** (-(1 / 3) / (4 / 3))))

    def daponte_member(self, name: str):
        from .evaluator import Q

        st = self.stage
        if name == "pressure_ratio":
            return Q(st.pressure_ratio(), units.DIMLESS)
        if name == "temperature_rise":
            return Q(st.temperature_change(), units.dim(Th=1), units.TEMP_DIFF, units.parse("K"))
        if name == "work":
            return Q(st.work * getattr(st, "stages", 1), _SPEC_WORK)
        if name == "blade_speed":
            return Q(st.u if hasattr(st, "u") else st.tip_speed, units.dim(L=1, T=-1), None, units.parse("m/s"))
        if name == "de_haller":
            return Q(st.de_haller() if hasattr(st, "de_haller") else math.nan, units.DIMLESS)
        if name == "diffusion_factor":
            return Q(st.diffusion_factor() if hasattr(st, "diffusion_factor") else math.nan, units.DIMLESS)
        if name == "efficiency":
            return Q(self.overall_efficiency(), units.DIMLESS)
        if name in _STAGE_ANGLES:
            deg = units.parse("deg")
            if not hasattr(st, "swirls"):
                return Q(math.nan, units.DIMLESS, units.ANGLE, deg)
            c1, c2 = st.swirls()
            return Q(_swirl_angles(c1, c2, st.u, st.ca)[name], units.DIMLESS, units.ANGLE, deg)
        if name == "report":
            return st.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"TurboStage({self.stage.report()})"

    def daponte_key(self):
        return ("stage", self.stage)


T.OPAQUE_MEMBERS["NozzleFlow"] = {"regime": T.TEXT, "exit_mach": T.SCALAR, "exit_pressure": T.QType(units.dim(M=1, L=-1, T=-2)),
                                  "mass_flow": T.QType(units.dim(M=1, T=-1)),
                                  "shock_area": T.OptionType(T.QType(units.dim(L=2))), "report": T.TEXT}


class NozzleVal:
    """jet.nozzle(...): quasi-one-dimensional flow through a convergent-divergent nozzle (nozzle.py)."""

    def __init__(self, flow):
        self.flow = flow

    def mass_flow(self) -> float:
        return self.flow.mass_flow_per_area * self.flow.throat

    def report(self) -> str:
        f = self.flow
        shock = "" if f.shock_area is None else f", normal shock where the area is {f.shock_area / f.throat:.4g} x the throat"
        return (f"{f.regime}{shock}; exit Mach {f.exit_mach:.4g}, exit pressure {f.exit_pressure / 1e5:.4g} bar, "
                f"mass flow {self.mass_flow():.4g} kg/s; quasi-1D, inviscid, adiabatic, gamma {f.g:g}")

    def daponte_member(self, name: str):
        from .evaluator import OptVal, Q

        f = self.flow
        if name == "regime":
            return f.regime
        if name == "exit_mach":
            return Q(f.exit_mach, units.DIMLESS)
        if name == "exit_pressure":
            return Q(f.exit_pressure, units.dim(M=1, L=-1, T=-2), None, units.parse("bar"))
        if name == "mass_flow":
            return Q(self.mass_flow(), units.dim(M=1, T=-1), None, units.parse("kg/s"))
        if name == "shock_area":
            return OptVal(False) if f.shock_area is None else OptVal(True, Q(f.shock_area, units.dim(L=2)))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"NozzleFlow({self.report()})"

    def daponte_key(self):
        f = self.flow
        return ("nozzle", f.p0, f.t0, f.exit_pressure, f.throat, f.exit, f.g)
T.OPAQUE_MEMBERS["JetRun"] = {"thrust": T.QType(units.dim(M=1, L=1, T=-2)), "fuel_flow": T.QType(units.dim(M=1, T=-1)),
                              "sfc": T.QType(units.dim(T=1, L=-1)), "thermal_efficiency": T.SCALAR, "choked": T.BOOL,
                              "compressor_outlet_temperature": T.QType(units.dim(Th=1), units.TEMPERATURE),
                              "compressor_outlet_pressure": T.QType(units.dim(M=1, L=-1, T=-2)), "report": T.TEXT}


def _want_temp(ck, bound, key) -> bool:
    st = bound[key][1]
    if getattr(st, "dim", None) != units.dim(Th=1) or getattr(st, "kind", None) == units.TEMP_DIFF:
        ck.diags.error("TYPE_MISMATCH", f"{key} is an absolute temperature, e.g. 288 K", bound[key][0].span)
        return False
    return True


def _is(t, kind: str) -> bool:
    return isinstance(t, T.OpaqueType) and t.kind == kind


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn in ("axial", "centrifugal"):
        if fn == "axial" and bound["kind"][0].value.value not in ("compressor", "turbine"):
            ck.diags.error("TYPE_MISMATCH", 'kind is "compressor" or "turbine"', bound["kind"][0].span)
            return T.ERROR
        return T.OpaqueType("TurboStage") if _want_temp(ck, bound, "inlet_temp") else T.ERROR
    if fn == "angles":
        if not _is(bound["stage"][1], "TurboStage"):
            ck.diags.error("TYPE_MISMATCH", "'stage' is from jet.axial(...)", bound["stage"][0].span)
            return T.ERROR
        return T.OpaqueType("BladeAngles")
    if fn == "stage_check":
        if not _is(bound["stage"][1], "TurboStage"):
            ck.diags.error("TYPE_MISMATCH", "'stage' is from jet.axial(...) or jet.centrifugal(...)", bound["stage"][0].span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    if fn == "turbine_check":
        if not _is(bound["run"][1], "JetRun") or not _is(bound["turbine"][1], "TurboStage"):
            ck.diags.error("TYPE_MISMATCH", "jet.turbine_check(run from jet.run(...), turbine from jet.axial(kind: "
                           "\"turbine\", ...))", e.span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    if fn == "nozzle":
        for key in ("throat_area", "exit_area"):
            if getattr(bound[key][1], "dim", None) != units.dim(L=2):
                ck.diags.error("TYPE_MISMATCH", f"{key} is an area, e.g. 3 [cm^2]", bound[key][0].span)
                return T.ERROR
        st = bound["supply_temp"][1]
        if getattr(st, "dim", None) != units.dim(Th=1) or getattr(st, "kind", None) == units.TEMP_DIFF:
            ck.diags.error("TYPE_MISMATCH", "supply_temp is an absolute temperature, e.g. 300 K",
                           bound["supply_temp"][0].span)
            return T.ERROR
        return T.OpaqueType("NozzleFlow")
    if fn == "turbojet":
        if ("pressure_ratio" in bound) == ("compressor" in bound):
            ck.diags.error("TYPE_MISMATCH", "give the turbojet either pressure_ratio: (with eta_compressor:) or "
                           "compressor: from jet.axial(...)/jet.centrifugal(...), not both or neither", e.span)
            return T.ERROR
        if "compressor" in bound and not _is(bound["compressor"][1], "TurboStage"):
            ck.diags.error("TYPE_MISMATCH", "'compressor' is from jet.axial(...) or jet.centrifugal(...)",
                           bound["compressor"][0].span)
            return T.ERROR
        for key, d, eg in (("mass_flow", units.dim(M=1, T=-1), "0.25 [kg/s]"), ("turbine_inlet", units.dim(Th=1), "1100 K")):
            if getattr(bound[key][1], "dim", None) != d or bound[key][1].kind == units.TEMP_DIFF:
                ck.diags.error("TYPE_MISMATCH", f"{key} is like {eg}", bound[key][0].span)
                return T.ERROR
        if "gas" in bound and bound["gas"][0].value.value not in ("two_gamma", "real"):
            ck.diags.error("TYPE_MISMATCH", 'gas is "two_gamma" (constant specific heats per section) or "real" '
                           "(temperature-dependent properties through Cantera)", bound["gas"][0].span)
            return T.ERROR
        if "nozzle" in bound and bound["nozzle"][0].value.value not in ("convergent", "cd"):
            ck.diags.error("TYPE_MISMATCH", 'nozzle is "convergent" or "cd" (convergent-divergent)', bound["nozzle"][0].span)
            return T.ERROR
        return T.OpaqueType("Turbojet")
    et = bound["engine"][1]
    if not (isinstance(et, T.OpaqueType) and et.kind == "Turbojet"):
        ck.diags.error("TYPE_MISMATCH", f"'engine' must be from jet.turbojet(...), found {et}", bound["engine"][0].span)
        return T.ERROR
    return T.OpaqueType("JetRun")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "nozzle":
        from . import nozzle

        try:
            g = a["gamma"].n if "gamma" in a else 1.4
            if not 1 < g < 2:
                raise ValueError("gamma is between 1 and 2 (1.4 for air, about 1.33 for hot exhaust)")
            return NozzleVal(nozzle.solve(a["supply"].n, a["supply_temp"].n, a["back"].n, a["throat_area"].n,
                                          a["exit_area"].n, g))
        except ValueError as err:
            raise _fail("JET_INVALID", str(err), e.span) from None
    if fn == "angles":
        st, r = a["stage"].stage, a["radius"].n
        if not hasattr(st, "swirls"):
            raise _fail("JET_INVALID", "blade angles at a radius are for an axial stage (jet.axial)", e.span)
        if r <= 0:
            raise _fail("JET_INVALID", "the radius must be positive", e.span)
        c1, c2 = st.swirls()
        k = st.radius / r
        return AnglesVal(r, _swirl_angles(c1 * k, c2 * k, st.u / k, st.ca), 1.0 - (c1 * k + c2 * k) / (2.0 * (st.u / k)))
    if fn in ("axial", "centrifugal", "stage_check", "turbine_check"):
        return _turbo_call(fn, a, e)
    if fn == "turbojet":
        def g(k, d):
            return a[k].n if k in a else d
        eff = {k: g(k, d) for k, d in (("eta_compressor", 0.85), ("eta_turbine", 0.88), ("eta_intake", 0.95),
                                        ("eta_burner", 0.99), ("eta_mechanical", 0.99), ("eta_nozzle", 0.95))}
        comp = a["compressor"].stage if "compressor" in a else None
        if comp is not None:
            if getattr(comp, "kind", "compressor") != "compressor":
                raise _fail("JET_INVALID", "the compressor: argument is a turbine stage", e.span)
            eff["eta_compressor"] = a["compressor"].overall_efficiency()
            pr = comp.pressure_ratio()
        else:
            pr = a["pressure_ratio"].n
        if any(not 0 < v <= 1 for v in eff.values()) or pr <= 1 or a["mass_flow"].n <= 0:
            raise _fail("JET_INVALID", "efficiencies are in (0, 1], the pressure ratio above 1 and the mass flow positive",
                        e.span)
        return TurbojetVal(a["name"], a["mass_flow"].n, pr, a["turbine_inlet"].n,
                           eff["eta_compressor"], eff["eta_turbine"], eff["eta_intake"], eff["eta_burner"],
                           eff["eta_mechanical"], eff["eta_nozzle"], g("burner_loss", 0.04), 43.1e6,
                           a.get("nozzle", "convergent"), bool(a.get("ideal", False)), comp,
                           a.get("gas", "two_gamma"))
    if a["mach"].n < 0 or a["altitude"].n < 0 or a["altitude"].n > 20000:
        raise _fail("JET_INVALID", "mach is not negative and altitude within 0..20 km (ISA troposphere and lower "
                    "stratosphere)", e.span)
    try:
        return run(a["engine"], a["mach"].n, a["altitude"].n)
    except ValueError as err:
        raise _fail("JET_INVALID", str(err), e.span) from None


def _turbo_call(fn: str, a: dict, e):
    from . import turbo
    from .evaluator import _fail
    from .std_test import TestVal

    if fn == "axial":
        eta = a["efficiency"].n if "efficiency" in a else 0.88
        sol = a["solidity"].n if "solidity" in a else 1.0
        n = int(a["stages"].n) if "stages" in a else 1
        if not (0 < eta <= 1 and sol > 0 and n >= 1 and a["loading"].n > 0 and a["axial_velocity"].n > 0
                and a["mean_radius"].n > 0 and a["rpm"].n > 0):
            raise _fail("JET_INVALID", "efficiency in (0, 1], and positive loading, solidity, stages, speed, radius and "
                        "axial velocity", e.span)
        st = turbo.AxialStage(a["kind"], a["rpm"].n * 60 / (2 * math.pi), a["mean_radius"].n, a["axial_velocity"].n,
                              a["loading"].n, a["reaction"].n if "reaction" in a else 0.5, a["inlet_temp"].n, eta,
                              sol, n)
        try:
            st.pressure_ratio()
        except ValueError as err:
            raise _fail("JET_INVALID", str(err), e.span) from None
        if st.inlet_static_temp() <= 0:
            raise _fail("JET_INVALID", "the gas at the rotor inlet would be colder than 0 K: inlet_temp is too low for "
                        "these velocities", e.span)
        return StageVal(st)
    if fn == "centrifugal":
        eta = a["efficiency"].n if "efficiency" in a else 0.78
        pif = a["power_input"].n if "power_input" in a else 1.04
        z = int(a["blades"].n)
        if not (0 < eta <= 1 and pif >= 1 and z >= 4 and a["diameter"].n > 0 and a["rpm"].n > 0):
            raise _fail("JET_INVALID", "efficiency in (0, 1], power input factor >= 1, at least 4 blades, positive "
                        "speed and diameter", e.span)
        cf = turbo.Centrifugal(a["rpm"].n * 60 / (2 * math.pi), a["diameter"].n, z, a["inlet_temp"].n, eta, pif)
        try:
            ok = cf.pressure_ratio() < 1e300
        except OverflowError:
            ok = False
        if not ok:
            raise _fail("JET_INVALID", "the pressure ratio is too large to work out: inlet_temp is too low for this speed",
                        e.span)
        return StageVal(cf)
    if fn == "stage_check":
        st = a["stage"].stage
        probs = st.problems()
        return TestVal("fail" if probs else "pass", "; ".join(probs) if probs else st.report())
    run, tb = a["run"], a["turbine"].stage
    if getattr(tb, "kind", "") != "turbine":
        return TestVal("fail", "the turbine argument is a compressor stage")
    have = tb.work * tb.stages
    need = run.turbine_work
    notes = []
    if abs(tb.t_in - run.tit) > 0.03 * run.tit:
        notes.append(f"the turbine was designed for {tb.t_in:.4g} K but the cycle's turbine inlet is {run.tit:.4g} K")
    msg = (f"the compressor needs {need / 1000:.4g} kJ/kg from the turbine; the turbine gives {have / 1000:.4g} kJ/kg "
           f"({tb.stages} stage{'s' if tb.stages > 1 else ''} at blade speed {tb.u:.4g} m/s, loading {tb.psi:g})")
    probs = tb.problems()
    if have < need:
        return TestVal("fail", msg + "; raise the blade speed, the loading or the number of stages")
    return TestVal("pass", msg + "".join("; " + n for n in notes + probs))
