"""std.hv: the high-voltage system of an electric vehicle, for any module (roadmap item 106).

    import std.hv as hv;
    export const inv = hv.inverter(name: "SiC 1200 V", device: "mosfet", on_resistance: 2 mohm,
                                   switching_energy: 1 mJ, ref_voltage: 600 V, ref_current: 200 A,
                                   frequency: 10 kHz, max_current: 500 A, device_voltage: 1200 V);
    export const at_cruise = hv.inverter_loss(inv, power: 30 kW, dc_voltage: 400 V);
    export const main = hv.size_cable(current: 250 A, length: 4 m, voltage: 400 V, ambient: 40 degC);
    export const hot = hv.cable_at(main, current: 250 A, ambient: 40 degC);
    export const safe = hv.protection_check(main, current: 250 A, ambient: 40 degC, fuse: 300 A,
        contactor_current: 400 A, contactor_voltage: 500 V, pack_voltage: 403 V, capacitance: 1 mF,
        precharge: 50 ohm, precharge_time: 0.5 s, precharge_energy: 200 J);

The models and their limits are in hv.py.
"""

from __future__ import annotations

import math

from . import hv as H
from . import typesys as T
from . import units

POWER = units.dim(M=1, L=2, T=-3)
VOLT = units.dim(M=1, L=2, T=-3, I=-1)
AMP = units.dim(I=1)
OHM = units.dim(M=1, L=2, T=-3, I=-2)
ENERGY = units.dim(M=1, L=2, T=-2)
FARAD = units.dim(M=-1, L=-2, T=4, I=2)
TEMP = units.dim(Th=1)

T.OPAQUE_MEMBERS["InverterLoss"] = {"efficiency": T.SCALAR, "conduction": T.QType(POWER), "switching": T.QType(POWER),
                                    "current": T.QType(AMP), "report": T.TEXT}
T.OPAQUE_MEMBERS["HvCable"] = {"area": T.QType(units.dim(L=2)), "report": T.TEXT}
T.OPAQUE_MEMBERS["CableState"] = {"temperature": T.QType(TEMP, units.TEMPERATURE), "drop": T.QType(VOLT),
                                  "ampacity": T.QType(AMP), "ok": T.BOOL, "report": T.TEXT}


def _q(value, dim, unit=None, kind=None):
    from .evaluator import Q

    return Q(value, dim, kind, units.parse(unit) if unit else None)


class InverterVal:
    def __init__(self, inv: H.Inverter):
        self.inv = inv

    def daponte_fmt(self) -> str:
        i = self.inv
        return f"Inverter({i.name}: {i.device}, {i.max_current:g} A, {i.v_device:g} V devices, {i.f_sw / 1000:g} kHz)"

    def daponte_key(self):
        return ("inverter", self.inv)


class LossVal:
    def __init__(self, inv: H.Inverter, power: float, dc: float, pf: float):
        self.inv, self.power, self.dc, self.pf = inv, power, dc, pf
        self.eta, self.i = inv.efficiency(power, dc, pf)
        self.cond, self.sw = inv.losses(self.i, dc, 0.9, pf)

    def report(self) -> str:
        return (f"{self.power / 1000:.4g} kW on {self.dc:g} V: phase current {self.i:.4g} A rms, conduction "
                f"{self.cond:.4g} W, switching {self.sw:.4g} W, efficiency {self.eta:.2%}; sinusoidal PWM, "
                f"modulation 0.9, power factor {self.pf:g}, switching energy linear in voltage and current")

    def daponte_member(self, name: str):
        if name == "efficiency":
            return _q(self.eta, units.DIMLESS)
        if name == "conduction":
            return _q(self.cond, POWER, "W")
        if name == "switching":
            return _q(self.sw, POWER, "W")
        if name == "current":
            return _q(self.i, AMP, "A")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"InverterLoss({self.report()})"

    def daponte_key(self):
        return ("inverter_loss", self.inv, self.power, self.dc, self.pf)


class CableVal:
    def __init__(self, c: H.Cable):
        self.c = c

    def report(self) -> str:
        c = self.c
        return (f"{c.area * 1e6:g} mm^2 {c.material}, {c.length:g} m each way, insulation rated "
                f"{c.max_temp - 273.15:.4g} degC; free air, single cable")

    def daponte_member(self, name: str):
        if name == "area":
            return _q(self.c.area, units.dim(L=2), "mm^2")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"HvCable({self.report()})"

    def daponte_key(self):
        return ("cable", self.c)


class CableStateVal:
    def __init__(self, c: H.Cable, current: float, ambient: float):
        self.c, self.current, self.ambient = c, current, ambient
        self.t = c.temperature(current, ambient)
        self.v = c.drop(current, ambient) if math.isfinite(self.t) else math.inf

    def report(self) -> str:
        ok = "within its rating" if self.t <= self.c.max_temp else "ABOVE its insulation rating"
        return (f"{self.current:g} A at {self.ambient - 273.15:.4g} degC ambient: conductor {self.t - 273.15:.4g} degC "
                f"({ok}), drop {self.v:.4g} V there and back, ampacity {self.c.ampacity(self.ambient):.4g} A")

    def daponte_member(self, name: str):
        if name == "temperature":
            return _q(self.t, TEMP, "degC", units.TEMPERATURE)
        if name == "drop":
            return _q(self.v, VOLT, "V")
        if name == "ampacity":
            return _q(self.c.ampacity(self.ambient), AMP, "A")
        if name == "ok":
            return self.t <= self.c.max_temp
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"CableState({self.report()})"

    def daponte_key(self):
        return ("cable_at", self.c, self.current, self.ambient)


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "inverter": (("name", "text", True), ("device", "text_literal", True), ("on_resistance", "any", True),
                 ("threshold", "voltage", False), ("switching_energy", "any", True), ("ref_voltage", "voltage", True),
                 ("ref_current", "current", True), ("frequency", "frequency", True), ("max_current", "current", True),
                 ("device_voltage", "voltage", True)),
    "inverter_loss": (("inverter", "any", True), ("power", "any", True), ("dc_voltage", "voltage", True),
                      ("power_factor", "scalar", False)),
    "cable": (("area", "quantity", True), ("length", "length", True), ("material", "text_literal", False),
              ("rating", "any", False)),
    "size_cable": (("current", "current", True), ("length", "length", True), ("voltage", "voltage", True),
                   ("ambient", "any", True), ("material", "text_literal", False), ("rating", "any", False),
                   ("max_drop", "scalar", False)),
    "cable_at": (("cable", "any", True), ("current", "current", True), ("ambient", "any", True)),
    "dcdc_efficiency": (("rated", "any", True), ("efficiency", "scalar", True), ("power", "any", True)),
    "protection_check": (("cable", "any", True), ("current", "current", True), ("ambient", "any", True),
                         ("fuse", "current", True), ("contactor_current", "current", True),
                         ("contactor_voltage", "voltage", True), ("pack_voltage", "voltage", True),
                         ("capacitance", "any", True), ("precharge", "any", True), ("precharge_time", "time", True),
                         ("precharge_energy", "any", True)),
}


def _is(t, kind):
    return isinstance(t, T.OpaqueType) and t.kind == kind


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    checks = {"on_resistance": (OHM, "2 mohm"), "switching_energy": (ENERGY, "1 mJ"), "power": (POWER, "30 kW"),
              "rated": (POWER, "2.5 kW"), "area": (units.dim(L=2), "35 [mm^2]"), "capacitance": (FARAD, "1 mF"),
              "precharge": (OHM, "50 ohm"), "precharge_energy": (ENERGY, "200 J")}
    for k, (d, eg) in checks.items():
        if k in bound and getattr(bound[k][1], "dim", None) != d:
            return bad(k, f"{k} is like {eg}")
        if k in bound and d == ENERGY and bound[k][1].kind == units.TORQUE:
            ck.diags.error("TYPE_KIND_MISMATCH", f"{k} is an energy, e.g. {eg}, not a torque", bound[k][0].span)
            return T.ERROR
    for k in ("rating", "ambient"):
        if k in bound:
            t = bound[k][1]
            if getattr(t, "dim", None) != TEMP or getattr(t, "kind", None) == units.TEMP_DIFF:
                return bad(k, f"{k} is a temperature, e.g. 40 degC")
    if "material" in bound and bound["material"][0].value.value not in H.CONDUCTORS:
        return bad("material", f"material is one of {', '.join(H.CONDUCTORS)}")
    if fn == "inverter":
        if bound["device"][0].value.value not in ("mosfet", "igbt"):
            return bad("device", 'device is "mosfet" or "igbt"')
        return T.OpaqueType("Inverter")
    if fn == "inverter_loss":
        return T.OpaqueType("InverterLoss") if _is(bound["inverter"][1], "Inverter") else bad("inverter", "'inverter' is from hv.inverter(...)")
    if fn in ("cable", "size_cable"):
        return T.OpaqueType("HvCable")
    if fn == "dcdc_efficiency":
        return T.SCALAR
    if not _is(bound["cable"][1], "HvCable"):
        return bad("cable", "'cable' is from hv.cable(...) or hv.size_cable(...)")
    return T.OpaqueType("CableState") if fn == "cable_at" else T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("HV_INVALID", msg, e.span)

    def opt(k, d):
        return a[k].n if k in a else d

    if fn == "inverter":
        inv = H.Inverter(a["name"], a["device"], a["on_resistance"].n, opt("threshold", 0.0), a["switching_energy"].n,
                         a["ref_voltage"].n, a["ref_current"].n, a["frequency"].n, a["max_current"].n,
                         a["device_voltage"].n)
        if min(inv.r_on, inv.v_ref, inv.i_ref, inv.f_sw, inv.max_current, inv.v_device) <= 0 or inv.e_sw < 0:
            raise fail("inverter values are positive")
        return InverterVal(inv)
    if fn == "inverter_loss":
        pf = opt("power_factor", 0.9)
        if not 0 < pf <= 1 or a["power"].n <= 0:
            raise fail("power is positive and the power factor in (0, 1]")
        return LossVal(a["inverter"].inv, a["power"].n, a["dc_voltage"].n, pf)
    material = a.get("material", "copper")
    rating = opt("rating", 423.15)
    if fn == "cable":
        if a["area"].n <= 0 or a["length"].n <= 0:
            raise fail("area and length are positive")
        return CableVal(H.Cable(a["area"].n, a["length"].n, material, rating))
    if fn == "size_cable":
        c = H.size_cable(a["current"].n, a["length"].n, material, rating, a["ambient"].n, a["voltage"].n,
                         opt("max_drop", 0.01))
        if c is None:
            raise fail(f"no standard size up to {H.SIZES_MM2[-1]} mm^2 carries {a['current'].n:g} A within its rating "
                       "and the voltage-drop limit: use parallel conductors or a lower current")
        return CableVal(c)
    if fn == "dcdc_efficiency":
        if a["rated"].n <= 0 or not 0 < a["efficiency"].n <= 1 or a["power"].n < 0:
            raise fail("rated power positive, efficiency in (0, 1], load not negative")
        return _q(H.dcdc_efficiency(a["power"].n, a["rated"].n, a["efficiency"].n), units.DIMLESS)
    c = a["cable"].c
    st = CableStateVal(c, a["current"].n, a["ambient"].n)
    if fn == "cable_at":
        return st
    problems = []
    i, fuse = a["current"].n, a["fuse"].n
    amp = c.ampacity(a["ambient"].n)
    if st.t > c.max_temp:
        problems.append(st.report())
    if fuse < 1.25 * i:
        problems.append(f"the {fuse:g} A fuse is below 1.25 x the {i:g} A continuous current: it will age and blow")
    if fuse > amp:
        problems.append(f"the {fuse:g} A fuse is above the cable's {amp:.4g} A ampacity: it does not protect the cable")
    if a["contactor_current"].n < i:
        problems.append(f"the contactor's {a['contactor_current'].n:g} A rating is below the {i:g} A current")
    vp = a["pack_voltage"].n
    if a["contactor_voltage"].n < vp:
        problems.append(f"the contactor's {a['contactor_voltage'].n:g} V rating is below the pack's {vp:g} V")
    cap, r = a["capacitance"].n, a["precharge"].n
    t95 = 3 * r * cap
    if t95 > a["precharge_time"].n:
        problems.append(f"precharge to 95% takes {t95:.3g} s (3 R C), longer than the {a['precharge_time'].n:g} s allowed")
    energy = 0.5 * cap * vp * vp
    if energy > a["precharge_energy"].n:
        problems.append(f"each precharge puts {energy:.4g} J into the resistor, above its {a['precharge_energy'].n:g} J "
                        "pulse rating")
    summary = (f"cable {c.area * 1e6:g} mm^2 at {st.t - 273.15:.4g} degC (ampacity {amp:.4g} A), fuse {fuse:g} A, "
               f"precharge {t95:.3g} s and {energy:.4g} J")
    return TestVal("fail" if problems else "pass", "; ".join(problems) if problems else summary)
