"""std.vehicle: road-vehicle dynamics for any module (roadmap item 101).

    import std.vehicle as veh;
    export const car = veh.vehicle(name: "hatch", mass: 1500 kg, wheelbase: 2.7 m, cg_height: 0.5 m,
                                   front_share: 0.55, track: 1.55 m, drag_area: 0.65 [m^2], rolling: 0.012,
                                   tyre: veh.tyre(), drive: "rear", power: 110 kW);
    export const launch = veh.accelerate(car, to: 100 [km/h]);     // .time, .distance, .report
    export const v_max = veh.top_speed(car);
    export const stop = veh.braking(car, from: 100 [km/h]);        // a length
    export const feel = veh.handling(car, speed: 80 [km/h]);       // .understeer (deg/g), .yaw_hz, ...
    export const ride = veh.quarter_car(sprung: 375 kg, unsprung: 40 kg, spring: 25 [N/mm], damper: 1500 [N*s/m],
                                        tyre_rate: 200 [N/mm]);

The models and their limits are in vehicle.py. Mass may come from CAD: `mat.mass(assembly)` gives a mass.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units
from . import vehicle as V

SPEED = units.dim(L=1, T=-1)
TIME = units.dim(T=1)
POWER = units.dim(M=1, L=2, T=-3)
FORCE = units.dim(M=1, L=1, T=-2)
LIN_STIFF = units.dim(M=1, T=-2)
LIN_DAMP = units.dim(M=1, T=-1)
FREQ = units.dim(T=-1)

T.OPAQUE_MEMBERS["VehicleLaunch"] = {"time": T.QType(TIME), "distance": T.QType(units.dim(L=1)),
                                     "grip_limited_until": T.QType(SPEED), "report": T.TEXT}
T.OPAQUE_MEMBERS["VehicleHandling"] = {"understeer": T.SCALAR, "characteristic_speed": T.OptionType(T.QType(SPEED)),
                                       "critical_speed": T.OptionType(T.QType(SPEED)), "yaw_gain": T.QType(FREQ),
                                       "yaw_hz": T.QType(FREQ, units.FREQUENCY), "yaw_damping": T.SCALAR,
                                       "stable": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["QuarterCar"] = {"body_hz": T.QType(FREQ, units.FREQUENCY), "wheel_hz": T.QType(FREQ, units.FREQUENCY),
                                  "damping": T.SCALAR, "report": T.TEXT}
T.OPAQUE_MEMBERS["DriveCycle"] = {"distance": T.QType(units.dim(L=1)), "duration": T.QType(TIME), "report": T.TEXT}
T.OPAQUE_MEMBERS["DriveResult"] = {"distance": T.QType(units.dim(L=1)), "energy_per_km": T.QType(FORCE),
                                   "energy": T.QType(units.dim(M=1, L=2, T=-2), units.ENERGY),
                                   "fuel_mass": T.QType(units.dim(M=1)), "fuel_volume": T.QType(units.dim(L=3)),
                                   "followed": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["CornerState"] = {"camber": T.QType(units.DIMLESS, units.ANGLE), "toe": T.QType(units.DIMLESS, units.ANGLE),
                                   "track_change": T.QType(units.dim(L=1)),
                                   "roll_centre": T.OptionType(T.QType(units.dim(L=1))), "report": T.TEXT}
T.OPAQUE_MEMBERS["WheelLoads"] = {"front_left": T.QType(FORCE), "front_right": T.QType(FORCE),
                                  "rear_left": T.QType(FORCE), "rear_right": T.QType(FORCE), "report": T.TEXT}
T.OPAQUE_MEMBERS["EngineMap"] = {"peak_torque": T.QType(units.dim(M=1, L=2, T=-2)), "peak_power": T.QType(POWER),
                                 "report": T.TEXT}
T.OPAQUE_MEMBERS["Vehicle"] = {"mass": T.QType(units.dim(M=1)), "max_grade": T.SCALAR}


def _q(value, dim, unit=None, kind=None):
    from .evaluator import Q

    return Q(value, dim, kind, units.parse(unit) if unit else None)


class VehicleVal:
    def __init__(self, v: V.Vehicle):
        self.v = v

    def daponte_member(self, name: str):
        if name == "mass":
            return _q(self.v.mass, units.dim(M=1), "kg")
        if name == "max_grade":
            return _q(self.v.max_grade(), units.DIMLESS)
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        v = self.v
        return (f"Vehicle({v.name}: {v.mass:g} kg, {v.drive} drive, {v.power / 1000:g} kW at the wheels, "
                f"CdA {v.drag_area:g} m^2)")

    def daponte_key(self):
        return ("vehicle", self.v)


class LaunchVal:
    def __init__(self, car: V.Vehicle, to: float, t: float, x: float, grip: float):
        self.car, self.to, self.t, self.x, self.grip = car, to, t, x, grip

    def report(self) -> str:
        g = (f"grip-limited up to {self.grip * 3.6:.4g} km/h" if self.grip > 0 else "never grip-limited")
        return (f"0 to {self.to * 3.6:.4g} km/h in {self.t:.3g} s over {self.x:.4g} m ({g}); {self.car.drive} drive, "
                f"load transfer, drag and rolling resistance, rotating-mass factor {self.car.mass_factor:g}")

    def daponte_member(self, name: str):
        if name == "time":
            return _q(self.t, TIME, "s")
        if name == "distance":
            return _q(self.x, units.dim(L=1), "m")
        if name == "grip_limited_until":
            return _q(self.grip, SPEED, "km/h")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Launch({self.report()})"

    def daponte_key(self):
        return ("launch", self.car, self.to)


class HandlingVal:
    def __init__(self, car: V.Vehicle, speed: float):
        self.car, self.speed = car, speed
        self.k = car.understeer_gradient()
        self.hz, self.zeta = car.yaw_mode(speed)

    @property
    def deg_per_g(self) -> float:
        return math.degrees(self.k) * V.G

    def report(self) -> str:
        if self.k > 0:
            what = (f"understeer {self.deg_per_g:.3g} deg/g, characteristic speed "
                    f"{math.sqrt(self.car.wheelbase / self.k) * 3.6:.4g} km/h")
        elif self.k < 0:
            what = (f"oversteer {-self.deg_per_g:.3g} deg/g, unstable above the critical speed "
                    f"{math.sqrt(self.car.wheelbase / -self.k) * 3.6:.4g} km/h")
        else:
            what = "neutral steer"
        yaw = (f"yaw mode {self.hz:.3g} Hz, damping {self.zeta:.3g}" if self.zeta >= 0
               else "the yaw motion is unstable at this speed")
        return (f"at {self.speed * 3.6:.4g} km/h: {what}; {yaw}; linear bicycle model, cornering stiffness from "
                "the tyre at static load")

    def daponte_member(self, name: str):
        from .evaluator import OptVal

        if name == "understeer":
            return _q(self.deg_per_g, units.DIMLESS)
        if name in ("characteristic_speed", "critical_speed"):
            want = self.k > 0 if name == "characteristic_speed" else self.k < 0
            if not want:
                return OptVal(False)
            return OptVal(True, _q(math.sqrt(self.car.wheelbase / abs(self.k)), SPEED, "km/h"))
        if name == "yaw_gain":
            return _q(self.car.yaw_gain(self.speed), FREQ)
        if name == "yaw_hz":
            return _q(self.hz, FREQ, "Hz", units.FREQUENCY)
        if name == "yaw_damping":
            return _q(self.zeta, units.DIMLESS)
        if name == "stable":
            return self.zeta >= 0
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Handling({self.report()})"

    def daponte_key(self):
        return ("handling", self.car, self.speed)


class QuarterCarVal:
    def __init__(self, r: dict):
        self.r = r

    def report(self) -> str:
        r = self.r
        return (f"body {r['body_hz']:.3g} Hz, wheel hop {r['wheel_hz']:.3g} Hz, body damping ratio {r['damping']:.3g} "
                f"(ride rate {r['ride_rate'] / 1000:.4g} N/mm); quarter car, linear spring, damper and tyre")

    def daponte_member(self, name: str):
        if name in ("body_hz", "wheel_hz"):
            return _q(self.r[name], FREQ, "Hz", units.FREQUENCY)
        if name == "damping":
            return _q(self.r["damping"], units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"QuarterCar({self.report()})"

    def daponte_key(self):
        return ("quarter", tuple(sorted(self.r.items())))


class CycleVal:
    def __init__(self, c):
        self.c = c

    def report(self) -> str:
        c = self.c
        return (f"cycle {c.name}: {c.distance / 1000:.4g} km in {c.times[-1] - c.times[0]:.0f} s, top "
                f"{max(c.speeds) * 3.6:.4g} km/h, mean {c.distance / (c.times[-1] - c.times[0]) * 3.6:.4g} km/h")

    def daponte_member(self, name: str):
        if name == "distance":
            return _q(self.c.distance, units.dim(L=1), "km")
        if name == "duration":
            return _q(self.c.times[-1] - self.c.times[0], TIME, "s")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Cycle({self.report()})"

    def daponte_key(self):
        return ("cycle", self.c)


class DriveVal:
    def __init__(self, r):
        self.r = r

    def daponte_member(self, name: str):
        from .cycles import FUELS

        r = self.r
        if name == "distance":
            return _q(r.distance, units.dim(L=1), "km")
        if name == "energy_per_km":
            return _q(r.per_km, FORCE, "Wh/km")
        if name == "energy":
            return _q(r.source, units.dim(M=1, L=2, T=-2), "kWh", units.ENERGY)
        if name == "fuel_mass":
            return _q(r.fuel_mass, units.dim(M=1), "kg")
        if name == "fuel_volume":
            return _q(r.fuel_mass / FUELS[r.fuel_name][1] if r.kind == "fuel" else 0.0, units.dim(L=3), "L")
        if name == "followed":
            return not r.misses
        if name == "report":
            return r.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Drive({self.r.report()})"

    def daponte_key(self):
        return ("drive", self.r.car_name, self.r.cycle, round(self.r.source, 6))


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "cycle": (("name", "text", True), ("times", "any", True), ("speeds", "any", True)),
    "cycle_file": (("name", "text", True), ("file", "text_literal", True), ("speed_unit", "text_literal", False)),
    "drive": (("vehicle", "any", True), ("cycle", "any", True), ("kind", "text_literal", True),
              ("efficiency", "scalar", False), ("regen", "scalar", False), ("auxiliary", "any", False),
              ("engine_efficiency", "scalar", False), ("idle_fuel", "any", False), ("fuel", "text_literal", False)),
    "double_wishbone": tuple((k, "length3", True) for k in ('upper_front', 'upper_rear', 'upper_ball', 'lower_front', 'lower_rear', 'lower_ball', 'tie_inner', 'tie_outer', 'wheel_centre', 'contact')),
    "wheel_loads": (("vehicle", "any", True), ("lateral", "scalar", False), ("longitudinal", "scalar", False),
                    ("vertical", "scalar", False)),
    "corner_at": (("corner", "any", True), ("travel", "length", True), ("rack", "length", False)),
    "range": (("drive", "any", True), ("battery", "any", False), ("tank", "any", False)),
    "tyre": (("grip", "scalar", False), ("b", "scalar", False), ("c", "scalar", False), ("e", "scalar", False),
             ("b_lateral", "scalar", False), ("c_lateral", "scalar", False), ("e_lateral", "scalar", False),
             ("rated_load", "force", False)),
    "vehicle": (("name", "text", True), ("mass", "mass", True), ("wheelbase", "length", True),
                ("cg_height", "length", True), ("front_share", "scalar", True), ("track", "length", True),
                ("drag_area", "quantity", True), ("rolling", "scalar", True), ("tyre", "any", True),
                ("drive", "text_literal", True), ("power", "any", False), ("max_force", "force", False),
                ("yaw_inertia", "moment", False), ("mass_factor", "scalar", False), ("powertrain", "any", False)),
    "engine_map": (("engine", "any", True), ("compression", "scalar", True), ("redline", "angvel", True),
                   ("idle", "angvel", False), ("fuel", "text_literal", False), ("ve", "scalar", False)),
    "gearbox": (("ratios", "any", True), ("final", "scalar", True), ("wheel_radius", "length", True),
                ("efficiency", "scalar", False)),
    "powertrain": (("engine", "any", True), ("gearbox", "any", True), ("lowest", "angvel", False)),
    "accelerate": (("vehicle", "any", True), ("to", "speed", True), ("grade", "scalar", False)),
    "top_speed": (("vehicle", "any", True), ("grade", "scalar", False)),
    "braking": (("vehicle", "any", True), ("from", "speed", True)),
    "handling": (("vehicle", "any", True), ("speed", "speed", True)),
    "quarter_car": (("sprung", "mass", True), ("unsprung", "mass", True), ("spring", "any", True),
                    ("damper", "any", True), ("tyre_rate", "any", True)),
}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    def want(key, d, eg):
        return key not in bound or getattr(bound[key][1], "dim", None) == d or bad(key, f"{key} is like {eg}") is None

    if fn == "tyre":
        return T.OpaqueType("Tyre")
    if fn in ("cycle", "cycle_file", "drive", "range"):
        return _cycle_types(ck, fn, bound, e, bad)
    if fn == "double_wishbone":
        return T.OpaqueType("Corner")
    if fn == "wheel_loads":
        if not (isinstance(bound["vehicle"][1], T.OpaqueType) and bound["vehicle"][1].kind == "Vehicle"):
            return bad("vehicle", "'vehicle' is from veh.vehicle(...)")
        return T.OpaqueType("WheelLoads")
    if fn == "corner_at":
        if not (isinstance(bound["corner"][1], T.OpaqueType) and bound["corner"][1].kind == "Corner"):
            return bad("corner", "'corner' is from veh.double_wishbone(...)")
        return T.OpaqueType("CornerState")
    if fn == "engine_map":
        if not (isinstance(bound["engine"][1], T.OpaqueType) and bound["engine"][1].kind == "Engine"):
            return bad("engine", "'engine' is from eng.engine(...)")
        if "fuel" in bound and bound["fuel"][0].value.value not in ("gasoline", "e85", "methanol"):
            return bad("fuel", 'fuel is "gasoline", "e85" or "methanol" (the friction correlation is for spark ignition)')
        return T.OpaqueType("EngineMap")
    if fn == "gearbox":
        t = bound["ratios"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == units.DIMLESS):
            return bad("ratios", "ratios is a list of numbers, first gear first, e.g. [3.6, 2.1, 1.4, 1.0, 0.8]")
        return T.OpaqueType("Gearbox")
    if fn == "powertrain":
        if not (isinstance(bound["engine"][1], T.OpaqueType) and bound["engine"][1].kind == "EngineMap"):
            return bad("engine", "'engine' is from veh.engine_map(...)")
        if not (isinstance(bound["gearbox"][1], T.OpaqueType) and bound["gearbox"][1].kind == "Gearbox"):
            return bad("gearbox", "'gearbox' is from veh.gearbox(...)")
        return T.OpaqueType("Powertrain")
    if fn == "vehicle":
        if not (want("drag_area", units.dim(L=2), "0.65 [m^2]") and want("power", POWER, "110 kW")):
            return T.ERROR
        if ("power" in bound) == ("powertrain" in bound):
            ck.diags.error("TYPE_MISMATCH", "give the vehicle power: (with max_force:) or powertrain: from "
                           "veh.powertrain(...), not both or neither", e.span)
            return T.ERROR
        if "powertrain" in bound and not (isinstance(bound["powertrain"][1], T.OpaqueType)
                                          and bound["powertrain"][1].kind == "Powertrain"):
            return bad("powertrain", "'powertrain' is from veh.powertrain(...)")
        if not (isinstance(bound["tyre"][1], T.OpaqueType) and bound["tyre"][1].kind == "Tyre"):
            return bad("tyre", "'tyre' is from veh.tyre(...)")
        if bound["drive"][0].value.value not in ("front", "rear", "all"):
            return bad("drive", 'drive is "front", "rear" or "all"')
        return T.OpaqueType("Vehicle")
    if fn == "quarter_car":
        if not (want("spring", LIN_STIFF, "25 [N/mm]") and want("tyre_rate", LIN_STIFF, "200 [N/mm]")
                and want("damper", LIN_DAMP, "1500 [N*s/m]")):
            return T.ERROR
        return T.OpaqueType("QuarterCar")
    if not (isinstance(bound["vehicle"][1], T.OpaqueType) and bound["vehicle"][1].kind == "Vehicle"):
        return bad("vehicle", "'vehicle' is from veh.vehicle(...)")
    return {"accelerate": T.OpaqueType("VehicleLaunch"), "top_speed": T.QType(SPEED),
            "braking": T.QType(units.dim(L=1)), "handling": T.OpaqueType("VehicleHandling")}[fn]


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("VEHICLE_INVALID", msg, e.span)

    def opt(k, d):
        return a[k].n if k in a else d

    if fn in ("cycle", "cycle_file", "drive", "range"):
        return _cycle_call(ev, fn, a, e, fail, opt)
    if fn in ("double_wishbone", "corner_at"):
        return _corner_call(fn, a, fail)
    if fn == "wheel_loads":
        return WheelLoadsVal(a["vehicle"].v, opt("lateral", 0.0), opt("longitudinal", 0.0), opt("vertical", 1.0))
    if fn in ("engine_map", "gearbox", "powertrain"):
        return _powertrain_call(fn, a, fail, opt)
    if fn == "tyre":
        t = V.Tyre(opt("grip", 1.0), opt("b", 10.0), opt("c", 1.9), opt("e", 0.97), opt("b_lateral", 10.0),
                   opt("c_lateral", 1.3), opt("e_lateral", -1.0), opt("rated_load", 6000.0))
        if t.mu <= 0 or t.rated_load <= 0:
            raise fail("grip and rated load are positive")
        return t
    if fn == "vehicle":
        m, wb = a["mass"].n, a["wheelbase"].n
        fs = a["front_share"].n
        pt = a["powertrain"].pt if "powertrain" in a else None
        power = a["power"].n if "power" in a else pt.engine.peak()[2] * pt.gearbox.efficiency
        if m <= 0 or wb <= 0 or not 0 < fs < 1 or a["cg_height"].n < 0 or power <= 0 or a["rolling"].n < 0:
            raise fail("positive mass, wheelbase and power; front_share between 0 and 1; a CG height and rolling "
                       "coefficient that are not negative")
        iz = opt("yaw_inertia", m * wb * wb * fs * (1 - fs))  # the two-point-mass estimate
        return VehicleVal(V.Vehicle(a["name"], m, wb, a["cg_height"].n, fs, a["track"].n, a["drag_area"].n,
                                    a["rolling"].n, a["tyre"], a["drive"], power, opt("max_force", math.inf),
                                    iz, opt("mass_factor", 1.05), pt))
    if fn == "quarter_car":
        vals = [a[k].n for k in ("sprung", "unsprung", "spring", "damper", "tyre_rate")]
        if any(v <= 0 for v in vals):
            raise fail("masses, rates and damping are positive")
        return QuarterCarVal(V.quarter_car(*vals))
    car: V.Vehicle = a["vehicle"].v
    grade = math.atan(opt("grade", 0.0))
    if fn == "accelerate":
        to = a["to"].n
        if to <= 0:
            raise fail("the target speed is positive")
        out = car.accelerate(to, grade=grade)
        if out is None:
            raise fail(f"the car never reaches {to * 3.6:.4g} km/h (top speed {car.top_speed(grade) * 3.6:.4g} km/h)")
        return LaunchVal(car, to, *out)
    if fn == "top_speed":
        return _q(car.top_speed(grade), SPEED, "km/h")
    if fn == "braking":
        return _q(car.braking_distance(a["from"].n), units.dim(L=1), "m")
    if a["speed"].n <= 0:
        raise fail("the speed is positive")
    return HandlingVal(car, a["speed"].n)


SPEED_UNITS = {"m/s": 1.0, "km/h": 1 / 3.6, "mph": 0.44704}


def _cycle_types(ck, fn, bound, e, bad):
    from .cycles import FUELS

    if fn == "cycle":
        for k, d, eg in (("times", TIME, "[0 s, 10 s]"), ("speeds", SPEED, "[0 [km/h], 50 [km/h]]")):
            t = bound[k][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == d):
                return bad(k, f"{k} is a list like {eg}")
        return T.OpaqueType("DriveCycle")
    if fn == "cycle_file":
        if "speed_unit" in bound and bound["speed_unit"][0].value.value not in SPEED_UNITS:
            return bad("speed_unit", f"speed_unit is one of {', '.join(SPEED_UNITS)}")
        from .std_replay import resolve

        p = resolve(ck, e, bound["file"][0].value.value)
        if p is None:
            return T.ERROR
        owner = getattr(ck, "std_owner", None)
        if owner is not None:  # incremental builds hash the trace
            ck.file_inputs.setdefault(owner, set()).add(str(p))
        ck.replay_files[id(e)] = p
        return T.OpaqueType("DriveCycle")
    if fn == "drive":
        if not (isinstance(bound["vehicle"][1], T.OpaqueType) and bound["vehicle"][1].kind == "Vehicle"):
            return bad("vehicle", "'vehicle' is from veh.vehicle(...)")
        if not (isinstance(bound["cycle"][1], T.OpaqueType) and bound["cycle"][1].kind == "DriveCycle"):
            return bad("cycle", "'cycle' is from veh.cycle(...) or veh.cycle_file(...)")
        if bound["kind"][0].value.value not in ("electric", "fuel"):
            return bad("kind", 'kind is "electric" or "fuel"')
        if "fuel" in bound and bound["fuel"][0].value.value not in FUELS:
            return bad("fuel", f"fuel is one of {', '.join(FUELS)}")
        for k, d, eg in (("auxiliary", units.dim(M=1, L=2, T=-3), "300 W"), ("idle_fuel", units.dim(M=1, T=-1), "0.2 [g/s]")):
            if k in bound and getattr(bound[k][1], "dim", None) != d:
                return bad(k, f"{k} is like {eg}")
        return T.OpaqueType("DriveResult")
    if not (isinstance(bound["drive"][1], T.OpaqueType) and bound["drive"][1].kind == "DriveResult"):
        return bad("drive", "'drive' is from veh.drive(...)")
    if ("battery" in bound) == ("tank" in bound):
        ck.diags.error("TYPE_MISMATCH", "give battery: (an energy, e.g. 60 kWh) or tank: (a volume, e.g. 50 L)", e.span)
        return T.ERROR
    if "battery" in bound and getattr(bound["battery"][1], "dim", None) != units.dim(M=1, L=2, T=-2):
        return bad("battery", "battery is an energy, e.g. 60 kWh")
    if "tank" in bound and getattr(bound["tank"][1], "dim", None) != units.dim(L=3):
        return bad("tank", "tank is a volume, e.g. 50 L")
    return T.QType(units.dim(L=1))


def _cycle_call(ev, fn, a, e, fail, opt):
    from . import cycles

    if fn == "cycle":
        ts, vs = [t.n for t in a["times"]], [v.n for v in a["speeds"]]
        why = cycles.check_trace(ts, vs)
        if why:
            raise fail(why)
        return CycleVal(cycles.Cycle(a["name"], tuple(ts), tuple(vs)))
    if fn == "cycle_file":
        ts, vs = cycles.read_csv(ev.ck.replay_files[id(e)], SPEED_UNITS[a.get("speed_unit", "km/h")])
        why = cycles.check_trace(ts, vs)
        if why:
            raise fail(f"{a['file']}: {why}")
        return CycleVal(cycles.Cycle(a["name"], tuple(ts), tuple(vs)))
    if fn == "drive":
        eff, regen = opt("efficiency", 0.85), opt("regen", 0.6)
        eng = opt("engine_efficiency", 0.25)
        if not (0 < eff <= 1 and 0 <= regen <= 1 and 0 < eng <= 1):
            raise fail("efficiencies are in (0, 1] and regen in [0, 1]")
        r = cycles.drive(a["vehicle"].v, a["cycle"].c, a["kind"], eff, regen, opt("auxiliary", 300.0), eng,
                         opt("idle_fuel", 0.0003), a.get("fuel", "gasoline"))
        return DriveVal(r)
    r = a["drive"].r
    if "battery" in a:
        if r.kind != "electric":
            raise fail("battery range needs an electric drive (kind: \"electric\")")
        return _q(a["battery"].n / r.per_km, units.dim(L=1), "km")
    if r.kind != "fuel":
        raise fail("tank range needs a fuel drive (kind: \"fuel\")")
    per_m = r.fuel_mass / cycles.FUELS[r.fuel_name][1] / r.distance
    return _q(a["tank"].n / per_m, units.dim(L=1), "km")


class CornerVal:
    def __init__(self, c):
        self.c = c

    def sweep(self, lo: float = -0.05, hi: float = 0.05, n: int = 5) -> list:
        return [(lo + (hi - lo) * k / (n - 1), self.c.at(lo + (hi - lo) * k / (n - 1))) for k in range(n)]

    def report(self) -> str:
        rows = "; ".join(f"{t * 1000:+.0f} mm: camber {r['camber']:+.2f} deg, toe {r['toe']:+.2f} deg"
                         for t, r in self.sweep())
        rc = self.c.roll_centre()
        rc_t = "at infinity" if rc is None else f"{rc * 1000:.1f} mm"
        return f"double wishbone: {rows}; roll centre {rc_t} at ride height; rigid links, ideal joints"

    def daponte_fmt(self) -> str:
        return f"Corner({self.report()})"

    def daponte_key(self):
        return ("corner", self.c)


class CornerStateVal:
    def __init__(self, c, travel: float, rack: float):
        self.c, self.travel, self.rack = c, travel, rack
        self.s = c.at(travel, rack)
        self.base = c.at(0.0)

    def report(self) -> str:
        s = self.s
        rc = self.c.roll_centre(self.travel)
        return (f"travel {self.travel * 1000:+.4g} mm, rack {self.rack * 1000:+.4g} mm: camber {s['camber']:+.3f} deg, "
                f"toe {s['toe']:+.3f} deg, track change {(s['contact'][1] - self.base['contact'][1]) * 1000:+.3f} mm, "
                f"roll centre {'at infinity' if rc is None else f'{rc * 1000:.1f} mm'}")

    def daponte_member(self, name: str):
        from .evaluator import OptVal

        if name in ("camber", "toe"):
            return _q(math.radians(self.s[name]), units.DIMLESS, "deg", units.ANGLE)
        if name == "track_change":
            return _q(self.s["contact"][1] - self.base["contact"][1], units.dim(L=1), "mm")
        if name == "roll_centre":
            rc = self.c.roll_centre(self.travel)
            return OptVal(False) if rc is None else OptVal(True, _q(rc, units.dim(L=1), "mm"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"CornerState({self.report()})"

    def daponte_key(self):
        return ("corner_at", self.c, self.travel, self.rack)


def _corner_call(fn, a, fail):
    from . import suspension

    if fn == "double_wishbone":
        pts = {k: tuple(v.n for v in a[k]) for k in ('upper_front', 'upper_rear', 'upper_ball', 'lower_front', 'lower_rear', 'lower_ball', 'tie_inner', 'tie_outer', 'wheel_centre', 'contact')}
        c = suspension.Corner(**pts)
        for p, q in (("upper_front", "upper_rear"), ("lower_front", "lower_rear")):
            if math.dist(pts[p], pts[q]) < 1e-6:
                raise fail(f"{p} and {q} coincide: a wishbone pivots on an axis between two points")
        try:
            c.at(0.0)
        except (ValueError, ZeroDivisionError, FloatingPointError):
            raise fail("these hardpoints do not assemble") from None
        return CornerVal(c)
    c = a["corner"].c
    travel, rack = a["travel"].n, a["rack"].n if "rack" in a else 0.0
    st = CornerStateVal(c, travel, rack)
    if abs(st.s["wheel_centre"][2] - (c.wheel_centre[2] + travel)) > 1e-6:
        raise fail(f"the wheel cannot reach {travel * 1000:+.4g} mm of travel with these hardpoints")
    return st


class WheelLoadsVal:
    """Vertical tyre loads for a steady manoeuvre (in g): a load case for chassis and suspension FEA.

    Longitudinal transfer m ax h / L moves load between the axles; lateral transfer m ay h / t moves it across
    each axle in proportion to the axle's static share (that is, roll stiffness split like the weight; state a
    different split by changing front_share for the case). Positive lateral g loads the right wheels (a left turn).
    """

    def __init__(self, car, ay: float, ax: float, az: float):
        self.car, self.ay, self.ax, self.az = car, ay, ax, az
        c = car
        w = c.mass * V.G * az
        front = w * c.front_share - c.mass * V.G * ax * c.cg_height / c.wheelbase
        rear = w - front
        lat = c.mass * V.G * ay * c.cg_height / c.track
        lf, lr = lat * c.front_share, lat * (1 - c.front_share)
        self.loads = {"front_left": front / 2 - lf, "front_right": front / 2 + lf,
                      "rear_left": rear / 2 - lr, "rear_right": rear / 2 + lr}

    def report(self) -> str:
        parts = ", ".join(f"{k.replace('_', ' ')} {v:.5g} N" for k, v in self.loads.items())
        lifted = [k for k, v in self.loads.items() if v < 0]
        warn = f"; {', '.join(lifted)} would lift (negative load): the case exceeds the car's rollover or tip limit" if lifted else ""
        return (f"{self.ay:g} g lateral, {self.ax:g} g longitudinal, {self.az:g} g vertical: {parts}{warn}; roll "
                "stiffness split like the static weight")

    def daponte_member(self, name: str):
        if name in self.loads:
            return _q(self.loads[name], FORCE, "N")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"WheelLoads({self.report()})"

    def daponte_key(self):
        return ("wheel_loads", self.car, self.ay, self.ax, self.az)


class EngineMapVal:
    def __init__(self, m):
        self.m = m

    def report(self) -> str:
        m = self.m
        t, nt, p, np_ = m.peak()
        rows = ", ".join(f"{n:.0f} rpm {m.max_torque(n):.4g} N*m" for n in m.rpms[::2])
        return (f"{m.name}: peak {t:.4g} N*m at {nt:.0f} rpm, {p / 1000:.4g} kW at {np_:.0f} rpm (brake: indicated "
                f"from the cycle model at full throttle less Heywood friction); {rows}; part load on a Willans line")

    def daponte_member(self, name: str):
        t, _, p, _ = self.m.peak()
        if name == "peak_torque":
            return _q(t, units.dim(M=1, L=2, T=-2), "N*m")
        if name == "peak_power":
            return _q(p, POWER, "kW")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"EngineMap({self.report()})"

    def daponte_key(self):
        return ("engine_map", self.m)


class GearboxVal:
    def __init__(self, g):
        self.g = g

    def daponte_fmt(self) -> str:
        g = self.g
        return f"Gearbox({', '.join(f'{r:g}' for r in g.ratios)}; final {g.final:g}; wheel {g.wheel_radius * 1000:g} mm)"

    def daponte_key(self):
        return ("gearbox", self.g)


class PowertrainVal:
    def __init__(self, pt):
        self.pt = pt

    def daponte_fmt(self) -> str:
        return f"Powertrain({self.pt.engine.name}, {len(self.pt.gearbox.ratios)} gears)"

    def daponte_key(self):
        return ("powertrain", self.pt)


def _powertrain_call(fn, a, fail, opt):
    from . import powertrain as P
    from .engine_cycle import FUELS

    if fn == "engine_map":
        eg = a["engine"]
        rpm = 60 / (2 * math.pi)
        redline, idle = a["redline"].n * rpm, opt("idle", 800 / rpm) * rpm
        cr = a["compression"].n
        if cr <= 1 or redline <= idle or idle <= 0:
            raise fail("compression above 1 and a redline above a positive idle speed")
        fuel = a.get("fuel", "gasoline")
        lhv = FUELS[fuel]
        kw = dict(p_intake=101325.0, t_intake=313.15, p_exhaust=105000.0, afr={"gasoline": 14.7, "e85": 9.8,
                  "methanol": 6.4}[fuel], lhv=lhv, start=math.radians(-15), duration=math.radians(50),
                  heat_loss=True, gamma=1.28, ve=opt("ve", 0.9))
        return EngineMapVal(P.build_map(eg, eg.name, cr, redline, idle, lhv, kw))
    if fn == "gearbox":
        ratios = tuple(r.n for r in a["ratios"])
        eff = opt("efficiency", 0.95)
        if not ratios or any(r <= 0 for r in ratios) or a["final"].n <= 0 or not 0 < eff <= 1 or a["wheel_radius"].n <= 0:
            raise fail("positive ratios, final drive and wheel radius; efficiency in (0, 1]")
        if any(b >= x for x, b in zip(ratios, ratios[1:])):
            raise fail("list the ratios from first gear (the largest) to top gear (the smallest)")
        return GearboxVal(P.Gearbox(ratios, a["final"].n, eff, a["wheel_radius"].n))
    return PowertrainVal(P.Powertrain(a["engine"].m, a["gearbox"].g, opt("lowest", 0.0) * 60 / (2 * math.pi)))
