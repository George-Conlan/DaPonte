"""std.electronics: board and system checks for computers and electronics, for any module (roadmap item 125).

    import std.electronics as elx;
    export const ddr = elx.microstrip(width: 0.35 mm, height: 0.18 mm, thickness: 35 um, permittivity: 4.3);
    export const z = ddr.impedance;
    export const ok = elx.impedance_check(ddr, target: 50 ohm, tolerance: 0.1);
    export const usb = elx.trace_width(current: 2 A, thickness: 35 um, temp_rise: 10 delta_K);
    export const core = elx.pdn(voltage: 0.9 V, ripple: 0.03, transient: 3 A, bandwidth: 50 MHz,
        regulator_resistance: 2 mohm, regulator_inductance: 20 nH,
        capacitors: [elx.capacitor(c: 100 uF, esr: 5 mohm, esl: 2 nH), elx.capacitor(c: 1 uF, esr: 10 mohm,
                     esl: 0.5 nH, count: 8)]);
    export const cool = elx.thermal(components: [elx.component(name: "SoC", power: 5 W, theta_ja: 8 [K/W],
                                                               max_junction: 105 degC)],
                                    fan_flows: [...], fan_pressures: [...], resistance: 4e5 [Pa*s^2/m^6],
                                    inlet: 35 degC);

The methods and their limits are in electronics.py.
"""

from __future__ import annotations

import math

from . import electronics as E
from . import typesys as T
from . import units

OHM = units.dim(M=1, L=2, T=-3, I=-2)
HENRY = units.dim(M=1, L=2, T=-2, I=-2)
FARAD = units.dim(M=-1, L=-2, T=4, I=2)
POWER = units.dim(M=1, L=2, T=-3)
FLOW = units.dim(L=3, T=-1)
PRESS = units.dim(M=1, L=-1, T=-2)
TEMP = units.dim(Th=1)

T.OPAQUE_MEMBERS["Trace"] = {"impedance": T.QType(OHM), "effective_permittivity": T.SCALAR,
                             "delay": T.QType(units.dim(T=1, L=-1)), "critical_length": T.QType(units.dim(L=1)),
                             "report": T.TEXT}
T.OPAQUE_MEMBERS["Pdn"] = {"target": T.QType(OHM), "worst": T.QType(OHM), "ok": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["Thermal"] = {"airflow": T.QType(FLOW), "air_rise": T.QType(TEMP, units.TEMP_DIFF),
                               "hottest_margin": T.QType(TEMP, units.TEMP_DIFF), "ok": T.BOOL, "report": T.TEXT}


def _q(value, dim, unit=None, kind=None):
    from .evaluator import Q

    return Q(value, dim, kind, units.parse(unit) if unit else None)


class TraceVal:
    def __init__(self, kind, z, e_eff, rise):
        self.kind, self.z, self.e_eff, self.rise = kind, z, e_eff, rise

    def report(self) -> str:
        crit = f", critical length {E.critical_length(self.rise, self.e_eff) * 1000:.4g} mm at a {self.rise * 1e12:g} ps edge"
        return (f"{self.kind}: {self.z:.4g} ohm, effective permittivity {self.e_eff:.3f}, "
                f"{E.delay_per_m(self.e_eff) * 1e9:.4g} ps/mm{crit}")

    def daponte_member(self, name: str):
        if name == "impedance":
            return _q(self.z, OHM, "ohm")
        if name == "effective_permittivity":
            return _q(self.e_eff, units.DIMLESS)
        if name == "delay":
            return _q(E.delay_per_m(self.e_eff), units.dim(T=1, L=-1))
        if name == "critical_length":
            return _q(E.critical_length(self.rise, self.e_eff), units.dim(L=1), "mm")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Trace({self.report()})"

    def daponte_key(self):
        return ("trace", self.kind, self.z, self.e_eff, self.rise)


class CapVal:
    def __init__(self, c):
        self.c = c

    def daponte_fmt(self) -> str:
        c = self.c
        return f"Capacitor({c.count} x {c.c * 1e6:g} uF, ESR {c.esr * 1000:g} mohm, ESL {c.esl * 1e9:g} nH)"

    def daponte_key(self):
        return ("cap", self.c)


class PdnVal:
    def __init__(self, target, sweep, bandwidth):
        self.target, self.sweep, self.bandwidth = target, sweep, bandwidth
        self.f_worst, self.z_worst = max(sweep, key=lambda fz: fz[1])

    @property
    def ok(self) -> bool:
        return self.z_worst <= self.target

    def report(self) -> str:
        over = [(f, z) for f, z in self.sweep if z > self.target]
        span = (f"; above target from {over[0][0] / 1e6:.4g} to {over[-1][0] / 1e6:.4g} MHz" if over else "")
        return (f"target {self.target * 1000:.4g} mohm up to {self.bandwidth / 1e6:g} MHz; worst {self.z_worst * 1000:.4g} "
                f"mohm at {self.f_worst / 1e6:.4g} MHz ({'met' if self.ok else 'NOT met'}){span}; lumped capacitors "
                "(C, ESR, ESL) in parallel with the regulator, no plane spreading or via inductance beyond the ESL given")

    def daponte_member(self, name: str):
        if name == "target":
            return _q(self.target, OHM, "mohm")
        if name == "worst":
            return _q(self.z_worst, OHM, "mohm")
        if name == "ok":
            return self.ok
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Pdn({self.report()})"

    def daponte_key(self):
        return ("pdn", self.target, self.z_worst, self.f_worst)


class ComponentVal:
    def __init__(self, name, power, theta, tmax):
        self.name, self.power, self.theta, self.tmax = name, power, theta, tmax

    def daponte_fmt(self) -> str:
        return f"Component({self.name}: {self.power:g} W, {self.theta:g} K/W, max {self.tmax - 273.15:g} degC)"

    def daponte_key(self):
        return ("component", self.name, self.power, self.theta, self.tmax)


class ThermalVal:
    def __init__(self, comps, q, dp, inlet):
        self.comps, self.q, self.dp, self.inlet = comps, q, dp, inlet
        self.rows = []
        air = inlet
        for c in comps:
            tj = air + c.power * c.theta
            self.rows.append((c, air, tj))
            air += E.air_rise(c.power, q)
        self.outlet = air

    @property
    def margin(self) -> float:
        return min(c.tmax - tj for c, _, tj in self.rows)

    def report(self) -> str:
        parts = "; ".join(f"{c.name} junction {tj - 273.15:.4g} degC (limit {c.tmax - 273.15:g}, air {air - 273.15:.4g})"
                          for c, air, tj in self.rows)
        return (f"fan at {self.q * 1000:.4g} L/s against {self.dp:.4g} Pa; air {self.inlet - 273.15:.4g} -> "
                f"{self.outlet - 273.15:.4g} degC; {parts}; worst margin {self.margin:.3g} K; lumped: well-mixed air "
                "warming in the listed order, junction-to-air resistance per part")

    def daponte_member(self, name: str):
        if name == "airflow":
            return _q(self.q, FLOW, "L/s")
        if name == "air_rise":
            return _q(self.outlet - self.inlet, TEMP, "delta_K", units.TEMP_DIFF)
        if name == "hottest_margin":
            return _q(self.margin, TEMP, "delta_K", units.TEMP_DIFF)
        if name == "ok":
            return self.margin >= 0
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Thermal({self.report()})"

    def daponte_key(self):
        return ("thermal", tuple(c.daponte_key() for c in self.comps), self.q, self.inlet)


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "microstrip": (("width", "length", True), ("height", "length", True), ("thickness", "length", False),
                   ("permittivity", "scalar", True), ("rise", "time", False)),
    "stripline": (("width", "length", True), ("spacing", "length", True), ("thickness", "length", False),
                  ("permittivity", "scalar", True), ("rise", "time", False)),
    "impedance_check": (("trace", "any", True), ("target", "any", True), ("tolerance", "scalar", False)),
    "length_match": (("trace", "any", True), ("lengths", "any", True), ("skew", "time", True)),
    "trace_current": (("width", "length", True), ("thickness", "length", True), ("temp_rise", "any", True),
                      ("internal", "bool", False)),
    "trace_width": (("current", "current", True), ("thickness", "length", True), ("temp_rise", "any", True),
                    ("internal", "bool", False)),
    "capacitor": (("c", "any", True), ("esr", "any", True), ("esl", "any", True), ("count", "count", False)),
    "pdn": (("voltage", "voltage", True), ("ripple", "scalar", True), ("transient", "current", True),
            ("bandwidth", "frequency", True), ("regulator_resistance", "any", True),
            ("regulator_inductance", "any", True), ("capacitors", "any", True)),
    "component": (("name", "text", True), ("power", "any", True), ("theta_ja", "any", True),
                  ("max_junction", "any", True)),
    "thermal": (("components", "any", True), ("fan_flows", "any", True), ("fan_pressures", "any", True),
                ("resistance", "any", True), ("inlet", "any", True)),
}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    def dim_is(key, d, eg):
        return key not in bound or getattr(bound[key][1], "dim", None) == d or bad(key, f"{key} is like {eg}") is None

    def temp(key, diff):
        t = bound[key][1]
        ok = getattr(t, "dim", None) == TEMP and ((getattr(t, "kind", None) == units.TEMP_DIFF) == diff)
        return ok or bad(key, f"{key} is a temperature {'difference, e.g. 10 delta_K' if diff else ', e.g. 105 degC'}") is None

    def list_of(key, d, eg):
        t = bound[key][1]
        return (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == d) or \
            bad(key, f"{key} is a list like {eg}") is None

    if fn in ("microstrip", "stripline"):
        return T.OpaqueType("Trace")
    if fn in ("impedance_check", "length_match"):
        if not (isinstance(bound["trace"][1], T.OpaqueType) and bound["trace"][1].kind == "Trace"):
            return bad("trace", "'trace' is from elx.microstrip(...) or elx.stripline(...)")
        if fn == "impedance_check" and not dim_is("target", OHM, "50 ohm"):
            return T.ERROR
        if fn == "length_match" and not list_of("lengths", units.dim(L=1), "[42 mm, 43.5 mm]"):
            return T.ERROR
        return T.OpaqueType("TestResult")
    if fn in ("trace_current", "trace_width"):
        if not temp("temp_rise", True):
            return T.ERROR
        return T.QType(units.dim(I=1)) if fn == "trace_current" else T.QType(units.dim(L=1))
    if fn == "capacitor":
        if not (dim_is("c", FARAD, "1 uF") and dim_is("esr", OHM, "10 mohm") and dim_is("esl", HENRY, "0.5 nH")):
            return T.ERROR
        return T.OpaqueType("Capacitor")
    if fn == "pdn":
        t = bound["capacitors"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "Capacitor"):
            return bad("capacitors", "capacitors is a list of elx.capacitor(...)")
        if not (dim_is("regulator_resistance", OHM, "2 mohm") and dim_is("regulator_inductance", HENRY, "20 nH")):
            return T.ERROR
        return T.OpaqueType("Pdn")
    if fn == "component":
        if not (dim_is("power", POWER, "5 W") and dim_is("theta_ja", units.dim(Th=1, M=-1, L=-2, T=3), "8 [K/W]")
                and temp("max_junction", False)):
            return T.ERROR
        return T.OpaqueType("ElectronicComponent")
    t = bound["components"][1]
    if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "ElectronicComponent"):
        return bad("components", "components is a list of elx.component(...), upstream first")
    if not (list_of("fan_flows", FLOW, "[0 [L/s], 5 [L/s]]") and list_of("fan_pressures", PRESS, "[40 Pa, 0 Pa]")
            and dim_is("resistance", units.dim(M=1, L=-7), "4e5 [Pa*s^2/m^6]") and temp("inlet", False)):
        return T.ERROR
    return T.OpaqueType("Thermal")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("ELECTRONICS_INVALID", msg, e.span)

    if fn in ("microstrip", "stripline"):
        w, er = a["width"].n, a["permittivity"].n
        t = a["thickness"].n if "thickness" in a else 35e-6
        rise = a["rise"].n if "rise" in a else 100e-12
        h = a["height"].n if fn == "microstrip" else a["spacing"].n
        if w <= 0 or h <= 0 or t < 0 or er < 1 or rise <= 0:
            raise fail("positive width, height and rise time; permittivity at least 1")
        if fn == "microstrip":
            if not 0.05 <= w / h <= 20:
                raise fail(f"width / height {w / h:.3g} is outside 0.05..20, where the closed form holds")
            z, ee = E.microstrip(w, h, t, er)
            return TraceVal("microstrip", z, ee, rise)
        if 0.8 * w + t >= h:
            raise fail("the strip is too wide for its plane spacing for Cohn's formula")
        return TraceVal("stripline", E.stripline(w, h, t, er), er, rise)
    if fn == "impedance_check":
        tr, target = a["trace"], a["target"].n
        tol = a["tolerance"].n if "tolerance" in a else 0.1
        err = abs(tr.z - target) / target
        msg = f"{tr.z:.4g} ohm against {target:g} ohm +/- {tol:.0%} ({err:.1%} off)"
        return TestVal("pass" if err <= tol else "fail", msg)
    if fn == "length_match":
        tr = a["trace"]
        ls = [x.n for x in a["lengths"]]
        if len(ls) < 2:
            raise fail("match at least two lengths")
        skew = (max(ls) - min(ls)) * E.delay_per_m(tr.e_eff)
        msg = f"lengths {min(ls) * 1000:.4g}..{max(ls) * 1000:.4g} mm: skew {skew * 1e12:.4g} ps against {a['skew'].n * 1e12:g} ps"
        return TestVal("pass" if skew <= a["skew"].n else "fail", msg)
    if fn in ("trace_current", "trace_width"):
        th, dt = a["thickness"].n, a["temp_rise"].n
        internal = bool(a.get("internal", False))
        if th <= 0 or dt <= 0:
            raise fail("positive copper thickness and temperature rise")
        if fn == "trace_current":
            return _q(E.trace_current(a["width"].n, th, dt, internal), units.dim(I=1), "A")
        return _q(E.width_for_current(a["current"].n, th, dt, internal), units.dim(L=1), "mm")
    if fn == "capacitor":
        n = int(a["count"].n) if "count" in a else 1
        if a["c"].n <= 0 or a["esr"].n < 0 or a["esl"].n < 0 or n < 1:
            raise fail("positive capacitance and count; ESR and ESL not negative")
        return CapVal(E.Capacitor(a["c"].n, a["esr"].n, a["esl"].n, n))
    if fn == "pdn":
        v, rip, di, bw = a["voltage"].n, a["ripple"].n, a["transient"].n, a["bandwidth"].n
        r, l = a["regulator_resistance"].n, a["regulator_inductance"].n
        if v <= 0 or not 0 < rip < 1 or di <= 0 or bw <= 1e3:
            raise fail("positive voltage and transient, ripple between 0 and 1, bandwidth above 1 kHz")
        target = v * rip / di
        return PdnVal(target, E.pdn_sweep([c.c for c in a["capacitors"]], 1e3, bw, r, l), bw)
    if fn == "component":
        if a["power"].n < 0 or a["theta_ja"].n <= 0:
            raise fail("power not negative and a positive junction-to-air resistance")
        return ComponentVal(a["name"], a["power"].n, a["theta_ja"].n, a["max_junction"].n)
    flows, pressures = [x.n for x in a["fan_flows"]], [x.n for x in a["fan_pressures"]]
    if len(flows) != len(pressures) or len(flows) < 2 or any(b <= x for x, b in zip(flows, flows[1:])):
        raise fail("the fan curve pairs rising flows with pressures, at least two points")
    k = a["resistance"].n
    if k <= 0:
        raise fail("the system resistance is positive")
    q, dp = E.fan_operating_point(flows, pressures, k)
    if q <= 0:
        raise fail("the fan moves no air against this resistance")
    return ThermalVal(list(a["components"]), q, dp, a["inlet"].n)
