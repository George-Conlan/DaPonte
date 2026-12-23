"""std.motor: permanent-magnet traction motors for any module (roadmap item 105).

    import std.motor as mot;
    export const m = mot.pmsm(name: "rear motor", pole_pairs: 4, flux: 0.05 Wb, ld: 0.2 mH, lq: 0.5 mH,
                              resistance: 20 mohm, max_current: 400 A);
    export const env = mot.envelope(m, dc_voltage: 400 V, max_speed: 15000 rpm);   // peak_torque, base_speed, ...
    export const t = mot.torque_at(m, speed: 10000 rpm, dc_voltage: 400 V);
    export const eta = mot.efficiency(m, torque: 60 [N*m], speed: 3000 rpm, dc_voltage: 400 V);
    export const safe = mot.inverter_check(m, dc_voltage: 400 V, max_speed: 15000 rpm, inverter_current: 450 A,
                                           device_voltage: 650 V);

A motor from a cross-section, by 2D magnetic FEA (magnetics.py):

    export const sec = mot.section(pole_pairs: 14, slots: 24, outer: 46 mm, bore: 36 mm, slot_depth: 7.5 mm,
                                   slot_width: 6 mm, airgap: 0.5 mm, magnet: 2.5 mm, remanence: 1.25 T, turns: 11,
                                   length: 15 mm);
    export const fea = mot.analyze(sec, current: 15 A, positions: 12);       // flux, ke, torque, ld, lq, ...
    export const p_fe = mot.iron_loss(fea, speed: 3000 rpm, build_factor: 1.5);   // stator iron loss, W
    export const p_mag = mot.magnet_loss(fea, speed: 3000 rpm, segments: 4);       // magnet eddy loss, W
    export const m = mot.from_fea(fea, name: "joint", resistance: 80 mohm, max_current: 50 A, iron_at: 3000 rpm);

Iron loss needs at least 12 positions; it prices the stator's flux density (each point's peak and harmonics over the
no-load sweep) with a 0.35 mm NO35-22 steel's datasheet losses, times the build factor (1.3 to 2 in built motors).

Magnet loss follows pole 0's magnet in the rotor's frame over one period of the machine (2 pi / gcd(slots, pole
pairs)), the analysis's current on the q axis, so the slots passing and the winding's space harmonics (large in
fractional-slot windings) both count; steps_per_slot positions a slot pitch (8 by default). The magnet is a long
plate, its eddy currents resistance-limited (sintered NdFeB, 1.5e-6 ohm m unless resistivity says otherwise).
Cutting it into `segments` along its length or `across` pieces across its width (1, 2, 3, 4, 6 or 8) makes each piece
a plate of its own, solved exactly for the field's own shape across it: a slot harmonic shorter than the piece gains
less from cutting than a uniform field would. It is too high where the skin depth at the main harmonics is below
the magnet's width (tens of kHz), and it leaves out the rotor's own iron.

The model and its limits are in motor.py.
"""

from __future__ import annotations

import math

from . import motor as M
from . import typesys as T
from . import units

TORQUE = units.dim(M=1, L=2, T=-2)
POWER = units.dim(M=1, L=2, T=-3)
VOLT = units.dim(M=1, L=2, T=-3, I=-1)
AMP = units.dim(I=1)
ANGVEL = units.dim(T=-1)

T.OPAQUE_MEMBERS["MagneticAnalysis"] = {"flux": T.QType(units.dim(M=1, L=2, T=-2, I=-1)),
                                        "ke": T.QType(units.dim(M=1, L=2, T=-2, I=-1)), "torque": T.QType(TORQUE),
                                        "ripple": T.SCALAR, "cogging": T.QType(TORQUE),
                                        "ld": T.QType(units.dim(M=1, L=2, T=-2, I=-2)),
                                        "lq": T.QType(units.dim(M=1, L=2, T=-2, I=-2)),
                                        "gap_flux": T.QType(units.dim(M=1, T=-2, I=-1)),
                                        "iron_peak": T.QType(units.dim(M=1, T=-2, I=-1)), "report": T.TEXT,
                                        "torque_wave": T.ArrayType(T.QType(TORQUE)), "cogging_wave": T.ArrayType(T.QType(TORQUE)),
                                        "min_h": T.QType(units.dim(I=1, L=-1))}
T.OPAQUE_MEMBERS["MotorEnvelope"] = {"peak_torque": T.QType(TORQUE), "base_speed": T.QType(ANGVEL, units.ANGULAR_VELOCITY),
                                     "max_power": T.QType(POWER), "report": T.TEXT}


def _q(value, dim, unit=None, kind=None):
    from .evaluator import Q

    return Q(value, dim, kind, units.parse(unit) if unit else None)


def vmax(dc: float) -> float:
    return dc / math.sqrt(3)


class EnvelopeVal:
    def __init__(self, m: M.Pmsm, dc: float, top: float, n: int = 16):
        self.m, self.dc, self.top = m, dc, top
        self.base = m.base_speed(vmax(dc))
        self.rows = [(top * k / n, m.max_torque(max(top * k / n, 1e-6), vmax(dc))[0]) for k in range(n + 1)]
        self.peak = self.rows[0][1]
        self.pmax = max(w * t for w, t in self.rows)

    def report(self) -> str:
        rpm = 60 / (2 * math.pi)
        table = ", ".join(f"{w * rpm:.0f} rpm {t:.4g} N*m" for w, t in self.rows[::4])
        return (f"{self.m.name} on {self.dc:g} V DC: peak {self.peak:.4g} N*m to base speed {self.base * rpm:.5g} rpm, "
                f"most power {self.pmax / 1000:.4g} kW; {table}; d-q model with constant inductances, current limit "
                f"{self.m.max_current:g} A peak, voltage limit V_dc / sqrt(3)")

    def daponte_member(self, name: str):
        if name == "peak_torque":
            return _q(self.peak, TORQUE, "N*m")
        if name == "base_speed":
            return _q(self.base, ANGVEL, "rpm", units.ANGULAR_VELOCITY)
        if name == "max_power":
            return _q(self.pmax, POWER, "kW")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"MotorEnvelope({self.report()})"

    def daponte_key(self):
        return ("envelope", self.m, self.dc, self.top)


class MotorVal:
    def __init__(self, m: M.Pmsm):
        self.m = m

    def daponte_fmt(self) -> str:
        m = self.m
        return (f"Pmsm({m.name}: {m.pole_pairs} pole pairs, {m.flux * 1000:g} mWb, Ld {m.ld * 1000:g} mH, "
                f"Lq {m.lq * 1000:g} mH, {m.max_current:g} A)")

    def daponte_key(self):
        return ("pmsm", self.m)


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "pmsm": (("name", "text", True), ("pole_pairs", "count", True), ("flux", "any", True), ("ld", "any", True),
             ("lq", "any", False), ("resistance", "any", True), ("max_current", "current", True),
             ("iron", "scalar", False), ("drag", "any", False)),
    "envelope": (("motor", "any", True), ("dc_voltage", "voltage", True), ("max_speed", "angvel", True)),
    "torque_at": (("motor", "any", True), ("speed", "angvel", True), ("dc_voltage", "voltage", True)),
    "efficiency": (("motor", "any", True), ("torque", "any", True), ("speed", "angvel", True),
                   ("dc_voltage", "voltage", True)),
    "section": (("pole_pairs", "count", True), ("slots", "count", True), ("outer", "length", True),
                ("bore", "length", True), ("slot_depth", "length", True), ("slot_width", "length", False),
                ("airgap", "length", True), ("magnet", "length", True), ("magnet_arc", "scalar", False),
                ("remanence", "any", True), ("magnet_mu_r", "scalar", False), ("turns", "count", True),
                ("length", "length", True), ("slotless", "bool", False), ("outer_rotor", "bool", False),
                ("back_iron", "length", False), ("slot_opening", "length", False), ("tip_depth", "length", False),
                ("tooth_width", "length", False)),
    "analyze": (("section", "any", True), ("current", "current", True), ("positions", "count", False),
                ("mesh", "length", False), ("skew", "angle", False), ("skew_steps", "count", False),
                ("jobs", "count", False),  # solves side by side, at most this many (1 if left out)
                ("remesh", "bool", False)),  # the whole section meshed again at each angle, not the moving band
    "demag": (("analysis", "any", True), ("hcj", "any", True), ("temperature", "any", True),
              ("coefficient", "scalar", False)),
    "from_fea": (("analysis", "any", True), ("name", "text", True), ("resistance", "any", True),
                 ("max_current", "current", True), ("iron_at", "angvel", False), ("build_factor", "scalar", False)),
    "iron_loss": (("analysis", "any", True), ("speed", "angvel", True), ("build_factor", "scalar", False)),
    "magnet_loss": (("analysis", "any", True), ("speed", "angvel", True), ("segments", "count", False),
                    ("resistivity", "any", False), ("steps_per_slot", "count", False), ("across", "count", False)),
    "inverter_check": (("motor", "any", True), ("dc_voltage", "voltage", True), ("max_speed", "angvel", True),
                       ("inverter_current", "current", True), ("device_voltage", "voltage", True)),
}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    if fn == "pmsm":
        for k, d, eg in (("flux", units.dim(M=1, L=2, T=-2, I=-1), "0.05 Wb"), ("ld", units.dim(M=1, L=2, T=-2, I=-2), "0.2 mH"),
                         ("lq", units.dim(M=1, L=2, T=-2, I=-2), "0.5 mH"), ("resistance", units.dim(M=1, L=2, T=-3, I=-2), "20 mohm"),
                         ("drag", units.dim(M=1, L=2, T=-1), "0.01 [N*m*s]")):
            if k in bound and getattr(bound[k][1], "dim", None) != d:
                return bad(k, f"{k} is like {eg}")
        return T.OpaqueType("Pmsm")
    if fn == "section":
        if getattr(bound["remanence"][1], "dim", None) != units.dim(M=1, T=-2, I=-1):
            return bad("remanence", "remanence is a flux density, e.g. 1.2 T")
        return T.OpaqueType("MotorSection")
    if fn == "analyze":
        if not (isinstance(bound["section"][1], T.OpaqueType) and bound["section"][1].kind == "MotorSection"):
            return bad("section", "'section' is from mot.section(...)")
        return T.OpaqueType("MagneticAnalysis")
    if fn == "demag":
        if not (isinstance(bound["analysis"][1], T.OpaqueType) and bound["analysis"][1].kind == "MagneticAnalysis"):
            return bad("analysis", "'analysis' is from mot.analyze(...)")
        if getattr(bound["hcj"][1], "dim", None) != units.dim(I=1, L=-1):
            return bad("hcj", "hcj is a field strength, like 955 [kA/m]")
        if getattr(bound["temperature"][1], "dim", None) != units.dim(Th=1):
            return bad("temperature", "temperature is like 100 degC")
        return T.SCALAR
    if fn in ("iron_loss", "magnet_loss"):
        if not (isinstance(bound["analysis"][1], T.OpaqueType) and bound["analysis"][1].kind == "MagneticAnalysis"):
            return bad("analysis", "'analysis' is from mot.analyze(...)")
        if "resistivity" in bound and getattr(bound["resistivity"][1], "dim", None) != units.dim(M=1, L=3, T=-3, I=-2):
            return bad("resistivity", "resistivity is like 1.5e-6 [ohm*m]")
        return T.QType(POWER)
    if fn == "from_fea":
        if not (isinstance(bound["analysis"][1], T.OpaqueType) and bound["analysis"][1].kind == "MagneticAnalysis"):
            return bad("analysis", "'analysis' is from mot.analyze(...)")
        if getattr(bound["resistance"][1], "dim", None) != units.dim(M=1, L=2, T=-3, I=-2):
            return bad("resistance", "resistance is like 20 mohm")
        return T.OpaqueType("Pmsm")
    if not (isinstance(bound["motor"][1], T.OpaqueType) and bound["motor"][1].kind == "Pmsm"):
        return bad("motor", "'motor' is from mot.pmsm(...)")
    if fn == "envelope":
        return T.OpaqueType("MotorEnvelope")
    if fn == "torque_at":
        return T.QType(TORQUE)
    if fn == "efficiency":
        if getattr(bound["torque"][1], "dim", None) != TORQUE:
            return bad("torque", "torque is like 60 [N*m]")
        return T.SCALAR
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("MOTOR_INVALID", msg, e.span)

    if fn in ("section", "analyze", "from_fea", "iron_loss", "magnet_loss", "demag"):
        return _fea_call(fn, a, fail, e)
    if fn == "pmsm":
        ld = a["ld"].n
        m = M.Pmsm(a["name"], int(a["pole_pairs"].n), a["flux"].n, ld, a["lq"].n if "lq" in a else ld,
                   a["resistance"].n, a["max_current"].n, a["iron"].n if "iron" in a else 0.0,
                   a["drag"].n if "drag" in a else 0.0)
        if m.pole_pairs < 1 or m.flux <= 0 or m.ld <= 0 or m.lq <= 0 or m.resistance < 0 or m.max_current <= 0:
            raise fail("pole pairs, flux, inductances and current limit are positive; resistance is not negative")
        return MotorVal(m)
    m = a["motor"].m
    dc = a["dc_voltage"].n
    if dc <= 0:
        raise fail("the DC voltage is positive")
    if fn == "envelope":
        if a["max_speed"].n <= 0:
            raise fail("max_speed is positive")
        return EnvelopeVal(m, dc, a["max_speed"].n)
    if fn == "torque_at":
        return _q(m.max_torque(max(a["speed"].n, 1e-6), vmax(dc))[0], TORQUE, "N*m")
    if fn == "efficiency":
        t, w = a["torque"].n, a["speed"].n
        eta = m.efficiency(t, w, vmax(dc))
        if eta is None:
            raise fail(f"{t:.4g} N*m at {w * 60 / (2 * math.pi):.5g} rpm is outside the motor's envelope on {dc:g} V")
        return _q(eta, units.DIMLESS)
    # inverter: current rating, DC-link margin, and uncontrolled generation if the inverter stops switching
    rpm = 60 / (2 * math.pi)
    problems = []
    if m.max_current > a["inverter_current"].n:
        problems.append(f"the motor's {m.max_current:g} A peak exceeds the inverter's {a['inverter_current'].n:g} A")
    if dc > 0.8 * a["device_voltage"].n:
        problems.append(f"{dc:g} V DC leaves less than 20% margin below the {a['device_voltage'].n:g} V devices "
                        "for switching overshoot")
    emf = math.sqrt(3) * m.flux * m.pole_pairs * a["max_speed"].n  # line-to-line peak back-EMF
    if emf > dc:
        problems.append(f"at {a['max_speed'].n * rpm:.5g} rpm the back-EMF ({emf:.4g} V line-to-line peak) exceeds "
                        f"the {dc:g} V DC link: if the inverter stops switching the motor charges the battery "
                        "uncontrolled (plan an active short circuit or limit the speed)")
    msg = (f"inverter {a['inverter_current'].n:g} A on {a['device_voltage'].n:g} V devices, motor {m.max_current:g} A, "
           f"DC {dc:g} V, back-EMF at top speed {emf:.4g} V")
    return TestVal("fail" if problems else "pass", "; ".join(problems) if problems else msg)


class SectionVal:
    def __init__(self, m):
        self.m = m

    def daponte_fmt(self) -> str:
        m = self.m
        where = (f"outer rotor, stator {m.stator_outer * 2000:g} mm, back iron {m.back_iron * 1000:g} mm" if m.outer_rotor
                 else f"bore {m.bore * 2000:g} mm")
        shape = ([f"parallel teeth {m.tooth_width * 1000:g} mm"] if m.tooth_width > 0 else []) + \
            ([f"openings {m.slot_opening * 1000:g} mm"] if m.tip_depth > 0 else [])
        tips = f" ({', '.join(shape)})" if shape else ""
        return (f"MotorSection({2 * m.pole_pairs} poles, {m.slots} slots{tips}, {where}, gap "
                f"{m.airgap * 1000:g} mm, magnets {m.magnet_thickness * 1000:g} mm at {m.remanence:g} T)")

    def daponte_key(self):
        return ("section", self.m)


class AnalysisVal:
    def __init__(self, m, r, mesh):
        self.m, self.r, self.mesh = m, r, mesh

    def report(self) -> str:
        r, m = self.r, self.m
        return (f"{2 * m.pole_pairs}-pole, {m.slots}-slot section, {m.length * 1000:g} mm long: phase flux linkage "
                f"{r['psi'] * 1000:.4g} mWb, back-EMF constant {r['ke']:.4g} V*s/rad, {r['torque']:.4g} N*m average at "
                f"{r['current']:g} A (ripple {r['ripple']:.0%}), cogging {r['cogging'] * 1000:.3g} mN*m, Ld "
                f"{r['ld'] * 1000:.4g} mH, Lq {r['lq'] * 1000:.4g} mH, air gap {r['gap']:.3g} T, iron peak "
                f"{r['iron_peak']:.3g} T{' (saturating)' if r['iron_peak'] > 1.6 else ''}; 2D magnetostatic FEA "
                f"(vector potential, nonlinear iron with an approximate steel curve), {self.mesh * 1000:g} mm mesh"
                + (", meshed again at each rotor angle" if r.get("remesh") else "")
                + (f", {r['steps']}-step skew over {math.degrees(r['skew']):.4g} deg" if r["steps"] > 1 else "")
                + ", no end effects or eddy currents (iron loss: mot.iron_loss, magnet loss: mot.magnet_loss)"
                + (f"; the ripple sweep samples a cogging period only {r['per_cogging']:.2g} times: give more "
                   "positions for the ripple" if r["per_cogging"] < 4 else ""))

    def daponte_member(self, name: str):
        r = self.r
        wb, h = units.dim(M=1, L=2, T=-2, I=-1), units.dim(M=1, L=2, T=-2, I=-2)
        table = {"flux": (r["psi"], wb, "mWb"), "ke": (r["ke"], wb), "torque": (r["torque"], TORQUE, "N*m"),
                 "ripple": (r["ripple"], units.DIMLESS), "cogging": (r["cogging"], TORQUE, "N*m"),
                 "ld": (r["ld"], h, "mH"), "lq": (r["lq"], h, "mH"),
                 "gap_flux": (r["gap"], units.dim(M=1, T=-2, I=-1)), "iron_peak": (r["iron_peak"], units.dim(M=1, T=-2, I=-1))}
        if name in table:
            return _q(*table[name])
        if name in ("torque_wave", "cogging_wave"):
            return [_q(v, TORQUE, "N*m") for v in r["torques" if name == "torque_wave" else "cogs"]]
        if name == "min_h":
            return _q(r["min_h"] if r["current"] > 0 else math.nan, units.dim(I=1, L=-1))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"MagneticAnalysis({self.report()})"

    def daponte_key(self):
        return ("magnetic", self.m, self.r["current"], self.mesh)


_FEA: dict = {}


def _fea_call(fn, a, fail, e):
    from . import magnetics as MG
    from .evaluator import _fail

    if fn == "section":
        m = MG.Machine(int(a["pole_pairs"].n), int(a["slots"].n), 3, a["outer"].n, a["bore"].n, a["slot_depth"].n,
                       a["slot_width"].n if "slot_width" in a else 0.0, a["airgap"].n, a["magnet"].n, a["magnet_arc"].n if "magnet_arc" in a else 0.85,
                       a["remanence"].n, a["magnet_mu_r"].n if "magnet_mu_r" in a else 1.05, int(a["turns"].n),
                       a["length"].n, bool(a.get("slotless", False)), bool(a.get("outer_rotor", False)),
                       a["back_iron"].n if "back_iron" in a else 0.0,
                       a["slot_opening"].n if "slot_opening" in a else 0.0, a["tip_depth"].n if "tip_depth" in a else 0.0,
                       a["tooth_width"].n if "tooth_width" in a else 0.0)
        if ("slot_width" in a) == ("tooth_width" in a):
            raise fail("give the slots' shape one way: slot_width for parallel-sided slots, or tooth_width for "
                       "parallel-sided teeth with the slots widening between them")
        if "tooth_width" in a and not (m.tooth_width > 0 and m.half_width(m.slot_span[0]) > 0):
            raise fail("the teeth do not fit: at the slots' narrow end the teeth would fill the whole slot pitch")
        if m.outer_rotor and not m.back_iron > 0:
            raise fail("an outer rotor needs its back_iron: the steel ring the magnets sit on, e.g. 3 mm")
        if not m.outer_rotor and "back_iron" in a:
            raise fail("back_iron is the outer rotor's ring: an inner rotor is solid steel inside its magnets")
        if ("slot_opening" in a) != ("tip_depth" in a):
            raise fail("tooth tips need both slot_opening (the gap between the tips) and tip_depth (how deep they are)")
        gap_side = m.coil_span[1] if m.outer_rotor else m.coil_span[0]
        if "tip_depth" in a and not (0 < m.slot_opening < 2 * m.half_width(gap_side) and 0 < m.tip_depth <= m.slot_depth / 2):
            raise fail("tooth tips: slot_opening between zero and the slot width, tip_depth above zero and at most "
                       "half the slot depth")
        if "tip_depth" in a and m.slotless:
            raise fail("a slotless stator has no tooth tips")
        if not ((m.outer_rotor or 0 < m.rotor_yoke) and m.bore + m.slot_depth < m.stator_outer and (m.slot_width > 0 or m.tooth_width > 0)
                and m.airgap > 0 and 0 < m.magnet_arc <= 1 and m.remanence > 0 and m.slots % (3 * 1) == 0
                and m.pole_pairs >= 1):
            raise fail("the section does not fit: the rotor yoke, magnets, gap, slots and stator back must all have "
                       "room, the magnet arc in (0, 1], and the slot count a multiple of three")
        return SectionVal(m)
    if fn == "analyze":
        try:
            import gmsh  # noqa: F401
        except (ImportError, OSError):
            raise _fail("BACKEND_MISSING", "magnetic FEA needs Gmsh (pip install gmsh)", e.span) from None
        m = a["section"].m
        n = int(a["positions"].n) if "positions" in a else 6
        size = a["mesh"].n if "mesh" in a else max(m.gap_radius / 8, 0.002)
        if n < 4 or size <= 0:
            raise fail("at least 4 rotor positions and a positive mesh size")
        skew = a["skew"].n if "skew" in a else 0.0
        steps = int(a["skew_steps"].n) if "skew_steps" in a else (3 if "skew" in a else 1)
        if ("skew_steps" in a) and "skew" not in a:
            raise fail("skew_steps needs the skew: the angle the rotor's slices are spread over, e.g. one cogging "
                       f"period, {math.degrees(MG.cogging_period(m)):.4g} deg here")
        if skew < 0 or steps < 1 or ("skew" in a and steps < 2):
            raise fail("a skew is a positive angle over at least 2 steps")
        jobs = int(a["jobs"].n) if "jobs" in a else 1
        if jobs < 1:
            raise fail("jobs is how many solves run side by side: at least 1")
        remesh = bool(a.get("remesh", False))
        key = (m, a["current"].n, n, size, skew, steps, remesh)  # the answer is the same whatever jobs is
        if key not in _FEA:
            r = MG.analyze(m, a["current"].n, n, size, skew, steps, jobs, band=not remesh)
            _FEA[key] = AnalysisVal(m, {**r, "remesh": remesh}, size)
        return _FEA[key]
    r = a["analysis"].r
    m = a["analysis"].m
    if fn == "demag":
        k = a["coefficient"].n if "coefficient" in a else -0.006
        hcj = a["hcj"].n * (1 + k * (a["temperature"].n - 293.15))
        if a["hcj"].n <= 0 or hcj <= 0:
            raise fail("the coercivity is positive at that temperature (hcj, and hcj (1 + coefficient (T - 20 degC)))")
        if not r["current"] > 0:
            raise fail("demagnetisation needs the analysis's current: analyse it at the current to check")
        return _q(max(0.0, -r["min_h"]) / hcj, units.DIMLESS)
    if fn == "magnet_loss":
        steps = int(a["steps_per_slot"].n) if "steps_per_slot" in a else 8
        segments = int(a["segments"].n) if "segments" in a else 1
        rho = a["resistivity"].n if "resistivity" in a else MG.NDFEB_RESISTIVITY
        across = int(a["across"].n) if "across" in a else 1
        if steps < 4 or segments < 1 or rho <= 0:
            raise fail("at least 4 steps a slot pitch and 1 segment, and a positive resistivity")
        if not (1 <= across <= 8 and MG.MAGNET_ACROSS % across == 0):
            raise fail("a magnet is cut into 1, 2, 3, 4, 6 or 8 pieces across (its field is sampled at 24 points across)")
        if not r["current"] > 0:
            raise fail("magnet loss needs the analysis's current (the winding's harmonics heat the magnets): "
                       "analyse it with a current above zero")
        size = a["analysis"].mesh
        key = ("magnets", m, r["current"], size, steps, tuple(r["psi_wave"]), r.get("remesh", False))
        if key not in _FEA:
            _FEA[key] = MG.magnet_sweep(m, r, size, steps, band=not r.get("remesh", False))
        got = MG.magnet_loss(m, _FEA[key], a["speed"].n, segments, rho, across)
        return _q(got["loss"], POWER, "W")
    build = a["build_factor"].n if "build_factor" in a else 1.0
    if build < 1:
        raise fail("the build factor is at least 1 (what punching and assembly add to the steel's loss; 1.3 to 2 "
                   "is usual in built motors)")
    if fn == "iron_loss" or "iron_at" in a:
        if len(r["psi_wave"]) < 12:
            raise fail(f"iron loss needs the analysis to sweep at least 12 rotor positions (harmonics up to the 5th); "
                       f"it has {len(r['psi_wave'])}, and 6 gave 11% too little on a test motor")
        speed = a["speed"].n if fn == "iron_loss" else a["iron_at"].n
        if fn == "from_fea" and speed <= 0:
            raise fail("iron_at is a speed above zero")
        loss = MG.iron_loss(m, r, speed, build=build)
        if fn == "iron_loss":
            return _q(loss, POWER, "W")
    if not (r["ld"] > 0 and r["lq"] > 0):
        raise fail("the analysis has no inductances: analyse it with a current above zero")
    iron = loss / (a["iron_at"].n ** 1.5 * r["psi"] ** 2) if "iron_at" in a else 0.0
    return MotorVal(M.Pmsm(a["name"], m.pole_pairs, r["psi"], r["ld"], r["lq"], a["resistance"].n,
                           a["max_current"].n, iron))
