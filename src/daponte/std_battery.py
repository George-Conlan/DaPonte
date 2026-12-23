"""std.battery: traction battery packs for any module (roadmap item 104).

    import std.battery as bat;
    export const cell = bat.cell(name: "21700 NMC", chemistry: "nmc", capacity: 5 Ah, nominal: 3.65 V,
                                 resistance: 20 mohm, mass: 70 g, max_current: 20 A);
    export const pack = bat.pack(cell, series: 96, parallel: 46, overhead: 1.4);
    export const sprint = bat.load(pack, power: 150 kW, soc: 0.3, temperature: -10 degC);
    export const trip = bat.run(pack, drive, soc: 0.95, coolant: 25 degC, conductance: 0.5 [W/K]);

The model and its limits are in battery.py. `drive` is an electric veh.drive(...) result: its battery power at
each second is what the pack must supply. Pack heat can feed a cooling check with fea.thermal and fea.heat.
"""

from __future__ import annotations

import math

from . import battery as B
from . import typesys as T
from . import units

VOLT = units.dim(M=1, L=2, T=-3, I=-1)
AMP = units.dim(I=1)
OHM = units.dim(M=1, L=2, T=-3, I=-2)
CHARGE = units.dim(I=1, T=1)
POWER = units.dim(M=1, L=2, T=-3)
ENERGY = units.dim(M=1, L=2, T=-2)
TEMP = units.dim(Th=1)

T.OPAQUE_MEMBERS["BatteryPack"] = {"voltage": T.QType(VOLT), "energy": T.QType(ENERGY, units.ENERGY),
                                   "capacity": T.QType(CHARGE), "mass": T.QType(units.dim(M=1)),
                                   "resistance": T.QType(OHM), "cells": T.SCALAR, "report": T.TEXT}
T.OPAQUE_MEMBERS["BatteryLoad"] = {"current": T.QType(AMP), "voltage": T.QType(VOLT), "sag": T.QType(VOLT),
                                   "heat": T.QType(POWER), "max_power": T.QType(POWER), "ok": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["BatteryRun"] = {"soc_end": T.SCALAR, "min_voltage": T.QType(VOLT),
                                  "peak_temperature": T.QType(TEMP, units.TEMPERATURE),
                                  "heat": T.QType(ENERGY, units.ENERGY), "ok": T.BOOL, "report": T.TEXT}


def _q(value, dim, unit=None, kind=None):
    from .evaluator import Q

    return Q(value, dim, kind, units.parse(unit) if unit else None)


class PackVal:
    def __init__(self, p: B.Pack):
        self.p = p

    def report(self) -> str:
        p = self.p
        return (f"{p.series}s{p.parallel}p of {p.cell.name}: {p.cell.nominal * p.series:.4g} V nominal, "
                f"{p.energy / 3.6e6:.4g} kWh, {p.capacity / 3600:.4g} Ah, {p.resistance() * 1000:.4g} mohm at 25 degC, "
                f"{p.mass:.4g} kg ({p.cells} cells, mass overhead {p.overhead:g}); cells balanced and equal; "
                f"{p.cell.curve_source}")

    def daponte_member(self, name: str):
        p = self.p
        if name == "voltage":
            return _q(p.cell.nominal * p.series, VOLT, "V")
        if name == "energy":
            return _q(p.energy, ENERGY, "kWh", units.ENERGY)
        if name == "capacity":
            return _q(p.capacity, CHARGE, "Ah")
        if name == "mass":
            return _q(p.mass, units.dim(M=1), "kg")
        if name == "resistance":
            return _q(p.resistance(), OHM, "mohm")
        if name == "cells":
            return _q(p.cells, units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"BatteryPack({self.report()})"

    def daponte_key(self):
        return ("pack", self.p)


class LoadVal:
    def __init__(self, p: B.Pack, power: float, soc: float, temp: float):
        self.p, self.power, self.soc, self.temp = p, power, soc, temp
        self.i = p.current_for(power, soc, temp)
        self.maxp, self.limit = p.max_power(soc, temp)

    @property
    def ok(self) -> bool:
        return self.i is not None and self.power <= self.maxp * (1 + 1e-9)

    def report(self) -> str:
        p, e = self.p, self.p.ocv(self.soc)
        head = f"{self.power / 1000:.4g} kW at {self.soc:.0%} charge and {self.temp - 273.15:.4g} degC: "
        if self.i is None:
            body = "beyond what the pack can deliver at all"
        else:
            v = e - self.i * p.resistance(self.temp)
            body = (f"{self.i:.4g} A, {v:.4g} V (open circuit {e:.4g} V, sag {e - v:.4g} V), heat "
                    f"{self.i ** 2 * p.resistance(self.temp) / 1000:.4g} kW")
        verdict = "within limits" if self.ok else "NOT deliverable"
        return (head + body + f"; most power here {self.maxp / 1000:.4g} kW, set by the {self.limit}; {verdict}; "
                "single-resistance cell model")

    def daponte_member(self, name: str):
        p, e = self.p, self.p.ocv(self.soc)
        i = self.i if self.i is not None else math.nan
        r = p.resistance(self.temp)
        if name == "current":
            return _q(i, AMP, "A")
        if name == "voltage":
            return _q(e - i * r, VOLT, "V")
        if name == "sag":
            return _q(i * r, VOLT, "V")
        if name == "heat":
            return _q(i * i * r, POWER, "kW")
        if name == "max_power":
            return _q(self.maxp, POWER, "kW")
        if name == "ok":
            return self.ok
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"BatteryLoad({self.report()})"

    def daponte_key(self):
        return ("load", self.p, self.power, self.soc, self.temp)


class RunVal:
    def __init__(self, p: B.Pack, r: B.RunResult, coolant: float, name: str):
        self.p, self.r, self.coolant, self.name = p, r, coolant, name

    @property
    def ok(self) -> bool:
        return not self.r.shortfall and self.r.empty_at is None

    def report(self) -> str:
        r = self.r
        head = (f"{self.name}: charge {r.soc_end:.1%} at the end, lowest voltage {r.min_voltage:.4g} V, peak cell "
                f"{r.peak_temp - 273.15:.4g} degC (coolant {self.coolant - 273.15:.4g} degC), heat "
                f"{r.heat / 3.6e6 * 1000:.4g} Wh, delivered {r.energy_out / 3.6e6:.4g} kWh")
        if r.empty_at is not None:
            head += f"; EMPTY at {r.empty_at:.0f} s"
        if r.shortfall:
            head += f"; could not supply the demand for {len(r.shortfall)} s (first at {r.shortfall[0]:.0f} s)"
        return head + "; lumped thermal model per cell"

    def daponte_member(self, name: str):
        r = self.r
        if name == "soc_end":
            return _q(r.soc_end, units.DIMLESS)
        if name == "min_voltage":
            return _q(r.min_voltage, VOLT, "V")
        if name == "peak_temperature":
            return _q(r.peak_temp, TEMP, "degC", units.TEMPERATURE)
        if name == "heat":
            return _q(r.heat, ENERGY, "Wh", units.ENERGY)
        if name == "ok":
            return self.ok
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"BatteryRun({self.report()})"

    def daponte_key(self):
        return ("run", self.p, round(self.r.soc_end, 9))


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "cell": (("name", "text", True), ("chemistry", "text_literal", True), ("capacity", "charge", True),
             ("nominal", "voltage", True), ("resistance", "any", True), ("mass", "mass", True),
             ("max_current", "current", True), ("min_voltage", "voltage", False), ("soc_points", "any", False),
             ("ocv_points", "any", False), ("activation", "scalar", False)),
    "pack": (("cell", "any", True), ("series", "count", True), ("parallel", "count", True),
             ("overhead", "scalar", False)),
    "load": (("pack", "any", True), ("power", "any", True), ("soc", "scalar", True), ("temperature", "any", False)),
    "run": (("pack", "any", True), ("drive", "any", True), ("soc", "scalar", True), ("coolant", "any", False),
            ("conductance", "any", False)),
}


def _is(t, kind):
    return isinstance(t, T.OpaqueType) and t.kind == kind


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    def temp_ok(key):
        t = bound[key][1]
        return key not in bound or (getattr(t, "dim", None) == TEMP and getattr(t, "kind", None) != units.TEMP_DIFF)

    if fn == "cell":
        if bound["chemistry"][0].value.value not in B.OCV:
            return bad("chemistry", f"chemistry is one of {', '.join(B.OCV)}")
        if getattr(bound["resistance"][1], "dim", None) != OHM:
            return bad("resistance", "resistance is like 20 mohm")
        if ("soc_points" in bound) != ("ocv_points" in bound):
            ck.diags.error("TYPE_MISMATCH", "give both soc_points: and ocv_points: for a measured OCV curve", e.span)
            return T.ERROR
        if "ocv_points" in bound:
            t = bound["ocv_points"][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == VOLT):
                return bad("ocv_points", "ocv_points is a list of voltages, e.g. [3.0 V, 3.6 V, 4.2 V]")
        return T.OpaqueType("BatteryCell")
    if fn == "pack":
        return T.OpaqueType("BatteryPack") if _is(bound["cell"][1], "BatteryCell") else bad("cell", "'cell' is from bat.cell(...)")
    if not _is(bound["pack"][1], "BatteryPack"):
        return bad("pack", "'pack' is from bat.pack(...)")
    if fn == "load":
        if getattr(bound["power"][1], "dim", None) != POWER:
            return bad("power", "power is like 150 kW (negative to charge)")
        if "temperature" in bound and not temp_ok("temperature"):
            return bad("temperature", "temperature is the cell temperature, e.g. 25 degC")
        return T.OpaqueType("BatteryLoad")
    if not _is(bound["drive"][1], "DriveResult"):
        return bad("drive", "'drive' is an electric veh.drive(...) result")
    if "coolant" in bound and not temp_ok("coolant"):
        return bad("coolant", "coolant is a temperature, e.g. 25 degC")
    if "conductance" in bound and getattr(bound["conductance"][1], "dim", None) != units.dim(M=1, L=2, T=-3, Th=-1):
        return bad("conductance", "conductance is per cell, e.g. 0.5 [W/K]")
    return T.OpaqueType("BatteryRun")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("BATTERY_INVALID", msg, e.span)

    if fn == "cell":
        chem = a["chemistry"]
        nominal = a["nominal"].n
        if "ocv_points" in a:
            socs, vs = [s.n for s in a["soc_points"]], [v.n for v in a["ocv_points"]]
            if len(socs) != len(vs) or len(socs) < 2 or any(b <= x for x, b in zip(socs, socs[1:])) \
                    or socs[0] < 0 or socs[-1] > 1:
                raise fail("soc_points rise from 0..1 with one voltage each")
            curve, src = tuple(zip(socs, vs)), "measured OCV curve given in the source"
        else:
            curve, src = tuple((s, f * nominal) for s, f in B.OCV[chem]), B.OCV_SOURCE
        vmin = a["min_voltage"].n if "min_voltage" in a else {"nmc": 2.8, "lfp": 2.5}[chem] * nominal / (3.65 if chem == "nmc" else 3.25)
        cell = B.Cell(a["name"], a["capacity"].n, nominal, a["resistance"].n, a["mass"].n, a["max_current"].n, vmin,
                      curve, a["activation"].n if "activation" in a else 20e3, 1000.0, src)
        if min(cell.capacity, nominal, cell.resistance, cell.mass, cell.max_current) <= 0:
            raise fail("capacity, voltage, resistance, mass and current limit are positive")
        return cell
    if fn == "pack":
        s, p = int(a["series"].n), int(a["parallel"].n)
        oh = a["overhead"].n if "overhead" in a else 1.0
        if s < 1 or p < 1 or oh < 1:
            raise fail("at least one cell in series and in parallel; overhead >= 1 (pack mass over cell mass)")
        return PackVal(B.Pack(a["cell"], s, p, oh))
    pack = a["pack"].p
    soc = a["soc"].n
    if not 0 <= soc <= 1:
        raise fail("soc (state of charge) is between 0 and 1")
    if fn == "load":
        return LoadVal(pack, a["power"].n, soc, a["temperature"].n if "temperature" in a else 298.15)
    drive = a["drive"].r
    if drive.kind != "electric" or not getattr(drive, "power_trace", None):
        raise fail("bat.run needs an electric drive (veh.drive(..., kind: \"electric\"))")
    times, powers = drive.power_trace
    coolant = a["coolant"].n if "coolant" in a else 298.15
    g = a["conductance"].n if "conductance" in a else 0.5
    return RunVal(pack, B.run(pack, list(times), list(powers), soc, coolant, g), coolant,
                  f"{pack.series}s{pack.parallel}p over {drive.cycle.name}")
