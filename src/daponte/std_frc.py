"""std.frc: FIRST Robotics Competition robots (roadmap item 167): motors, arms, elevators and drivetrains from
physics, the feedforward gains teams otherwise tune by hand, brownouts, and a generated Constants.java.

    import std.frc as frc;
    const kraken = frc.motor("kraken_x60");
    export const arm = frc.arm(kraken, count: 2, ratio: 100, mass: 6 kg, com: 0.45 m, current_limit: 40 A);
    export const lift = frc.elevator(frc.motor("neo"), count: 2, ratio: 12, drum: 22 mm, mass: 8 kg);
    export const drive = frc.drivetrain(kraken, count: 4, ratio: 6.75, wheel: 2 inch, mass: 60 kg, current_limit: 80 A);
    export const sprint = frc.sprint_check(drive, distance: 5 m, within: 1.6 s);
    export const code = frc.constants(name: "Constants", arms: [arm], elevators: [lift], drives: [drive]);

Motors. Each is WPILib's DCMotor model with WPILib's numbers (wpimath DCMotor.java, 2025): stall torque, stall
current, free current and free speed at 12 V. From them, as WPILib does: R = 12 V / I_stall, Kv = w_free / (12 V -
R I_free), Kt = T_stall / I_stall. `count` motors on one gearbox share the load. A drivetrain's top speed is the model's free speed at 12 V, Kv 12 V w / G.

Feedforward (arm, elevator). WPILib's ArmFeedforward and ElevatorFeedforward write the voltage for a motion as
V = kS sgn(v) + kG (cos theta for an arm) + kV v + kA a. From the motor model with gear ratio G and efficiency e:
an arm of mass m whose centre of mass is r from its pivot, with moment of inertia J (m r^2 unless given), needs
kG = R m g r / (G e n Kt), kV = G / Kv and kA = R J / (G e n Kt); an elevator on a drum of radius d, kG = R m g d /
(G e n Kt), kV = G / (Kv d) and kA = R m d / (G e n Kt). kS (static friction) cannot be computed: it is 0 here, so
measure it (SysId) and add it. The checks: the mechanism can hold itself up within the battery's voltage, the
holding current per motor is within its current limit, and its top speed.

Drivetrains (drivetrain, sprint_check). n drive motors through ratio G on wheels of radius w push the robot with
F = n G e Kt I / w, limited by the current limit and by traction (mu m g; mu 1.1 for tread on carpet by default).
The battery is an open-circuit voltage (12.5 V) behind a resistance (20 mohm with its wiring), so the bus sags to
V0 - R_batt n I. sprint_check drives from rest over a distance and reports the time, the top speed reached and
the lowest bus voltage, which must stay above the roboRIO's brownout (6.8 V).

Code (constants). `daponte build` writes a Constants.java with every gain, ratio and limit as a public static
final double, in SI units, named after the Da Ponte constant, for a WPILib robot project to use.
"""

from __future__ import annotations

import math
import re

from . import typesys as T
from . import units

G0 = 9.80665
V_NOM = 12.0
RPM = 2 * math.pi / 60
# WPILib DCMotor (wpimath, 2025): stall torque N m, stall current A, free current A, free speed rpm
MOTORS = {
    "kraken_x60": ("Kraken X60", 7.09, 366.0, 2.0, 6000.0),
    "kraken_x60_foc": ("Kraken X60 (FOC)", 9.37, 483.0, 2.0, 5800.0),
    "falcon_500": ("Falcon 500", 4.69, 257.0, 1.5, 6380.0),
    "neo": ("REV NEO", 2.6, 105.0, 1.8, 5676.0),
    "neo_vortex": ("REV NEO Vortex", 3.6, 211.0, 3.6, 6784.0),
    "neo_550": ("REV NEO 550", 0.97, 100.0, 1.4, 11000.0),
    "cim": ("CIM", 2.42, 133.0, 2.7, 5310.0),
    "mini_cim": ("Mini CIM", 1.41, 89.0, 3.0, 5840.0),
}

VOLT = units.dim(M=1, L=2, T=-3, I=-1)
AMP = units.dim(I=1)
for _k in ("FrcMotor",):
    T.OPAQUE_MEMBERS[_k] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["FrcArm"] = {"kG": T.QType(VOLT), "kV": T.QType(units.dim_mul(VOLT, units.dim(T=1))),
                              "kA": T.QType(units.dim_mul(VOLT, units.dim(T=2))), "report": T.TEXT}
T.OPAQUE_MEMBERS["FrcElevator"] = {"kG": T.QType(VOLT), "kV": T.QType(units.dim_mul(VOLT, units.dim(T=1, L=-1))),
                                   "kA": T.QType(units.dim_mul(VOLT, units.dim(T=2, L=-1))), "report": T.TEXT}
T.OPAQUE_MEMBERS["FrcDrive"] = {"top_speed": T.QType(units.dim(L=1, T=-1)),
                                "max_acceleration": T.QType(units.dim(L=1, T=-2)), "report": T.TEXT}
T.OPAQUE_MEMBERS["FrcConstants"] = {"report": T.TEXT}
T.NAMEABLE_OPAQUE.update({"FrcMotor", "FrcArm", "FrcElevator", "FrcDrive", "FrcConstants"})

MECH = (("count", "count", False), ("ratio", "scalar", True), ("efficiency", "scalar", False),
        ("current_limit", "current", False))
SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "motor": (("name", "text_literal", True),),
    "arm": (("motor", "any", True),) + MECH + (("mass", "mass", True), ("com", "length", True),
                                              ("inertia", "any", False), ("name", "text", False)),
    "elevator": (("motor", "any", True),) + MECH + (("drum", "length", True), ("mass", "mass", True),
                                                   ("name", "text", False)),
    "drivetrain": (("motor", "any", True),) + MECH + (("wheel", "length", True), ("mass", "mass", True),
                                                     ("friction", "scalar", False), ("name", "text", False)),
    "sprint_check": (("drive", "any", True), ("distance", "length", True), ("within", "time", False),
                     ("battery", "voltage", False), ("battery_resistance", "any", False),
                     ("brownout", "voltage", False)),
    "constants": (("name", "text_literal", True), ("arms", "any", False), ("elevators", "any", False),
                  ("drives", "any", False)),
}


class FrcError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = "FRC_INVALID", help


class Motor:
    def __init__(self, key):
        self.key = key
        self.label, self.stall_torque, self.stall_current, self.free_current, rpm = MOTORS[key]
        self.free_speed = rpm * RPM
        self.R = V_NOM / self.stall_current
        self.kv = self.free_speed / (V_NOM - self.R * self.free_current)
        self.kt = self.stall_torque / self.stall_current

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        return (f"FrcMotor({self.label}: {self.stall_torque:g} N·m stall, {self.free_speed / RPM:g} rpm free; R "
                f"{self.R * 1000:.4g} mohm, Kt {self.kt * 1000:.4g} mN·m/A)")

    def daponte_key(self):
        return ("frc_motor", self.key)


class Mech:
    """Shared: n motors through ratio G at efficiency e."""

    def __init__(self, motor, n, G, e, limit, name):
        self.motor, self.n, self.G, self.e, self.limit, self.name = motor, n, G, e, limit, name

    @property
    def per_amp(self) -> float:
        """Output torque per amp in each motor."""
        return self.G * self.e * self.n * self.motor.kt

    def daponte_member(self, name):
        from .evaluator import Q

        if name in self.MEMBERS:
            value, dim = self.MEMBERS[name](self)
            return Q(value, dim)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)


class Arm(Mech):
    def __init__(self, motor, n, G, e, limit, name, m, r, J):
        super().__init__(motor, n, G, e, limit, name)
        self.m, self.r, self.J = m, r, J

    @property
    def kG(self):
        return self.motor.R * self.m * G0 * self.r / self.per_amp

    @property
    def kV(self):
        return self.G / self.motor.kv

    @property
    def kA(self):
        return self.motor.R * self.J / self.per_amp

    MEMBERS = {"kG": lambda s: (s.kG, VOLT), "kV": lambda s: (s.kV, units.dim_mul(VOLT, units.dim(T=1))),
               "kA": lambda s: (s.kA, units.dim_mul(VOLT, units.dim(T=2)))}

    def hold_current(self):
        return self.m * G0 * self.r / self.per_amp

    def checks(self):
        lines, ok = [], True
        good = self.kG < V_NOM
        ok = ok and good
        lines.append(f"{'✓' if good else '✗'} holds itself level with {self.kG:.3g} V of {V_NOM:g} V")
        if self.limit:
            i = self.hold_current()
            good = i <= self.limit
            ok = ok and good
            lines.append(f"{'✓' if good else '✗'} holding level draws {i:.3g} A per motor (limit {self.limit:g} A)")
        lines.append(f"- top speed level {max(0.0, (V_NOM - self.kG) / self.kV) / RPM:.3g} rpm at the arm")
        return ok, lines

    def daponte_fmt(self):
        return (f"FrcArm({self.name}: kG {self.kG:.4g} V, kV {self.kV:.4g} V·s/rad, kA {self.kA:.4g} V·s²/rad; "
                f"{self.n} x {self.motor.label} at {self.G:g}:1)")

    def daponte_key(self):
        return ("frc_arm", self.name, self.motor.key, self.n, self.G, self.e, self.limit, self.m, self.r, self.J)


class Elevator(Mech):
    def __init__(self, motor, n, G, e, limit, name, d, m):
        super().__init__(motor, n, G, e, limit, name)
        self.d, self.m = d, m

    @property
    def kG(self):
        return self.motor.R * self.m * G0 * self.d / self.per_amp

    @property
    def kV(self):
        return self.G / (self.motor.kv * self.d)

    @property
    def kA(self):
        return self.motor.R * self.m * self.d / self.per_amp

    MEMBERS = {"kG": lambda s: (s.kG, VOLT), "kV": lambda s: (s.kV, units.dim_mul(VOLT, units.dim(T=1, L=-1))),
               "kA": lambda s: (s.kA, units.dim_mul(VOLT, units.dim(T=2, L=-1)))}

    def daponte_fmt(self):
        return (f"FrcElevator({self.name}: kG {self.kG:.4g} V, kV {self.kV:.4g} V·s/m, kA {self.kA:.4g} V·s²/m; top "
                f"speed {max(0.0, (V_NOM - self.kG) / self.kV):.3g} m/s)")

    def daponte_key(self):
        return ("frc_elevator", self.name, self.motor.key, self.n, self.G, self.e, self.limit, self.d, self.m)


class Drive(Mech):
    def __init__(self, motor, n, G, e, limit, name, w, m, mu):
        super().__init__(motor, n, G, e, limit, name)
        self.w, self.m, self.mu = w, m, mu

    def free_speed(self, volts: float = V_NOM) -> float:
        """The model's speed with no load at a bus voltage (WPILib's DCMotor: Kv V; the free current is in Kv)."""
        return self.motor.kv * volts / self.G * self.w

    @property
    def top_speed(self):
        return self.free_speed(V_NOM)

    @property
    def max_acceleration(self):
        stall = self.per_amp * (self.limit if self.limit else self.motor.stall_current) / self.w
        return min(stall, self.mu * self.m * G0) / self.m

    MEMBERS = {"top_speed": lambda s: (s.top_speed, units.dim(L=1, T=-1)),
               "max_acceleration": lambda s: (s.max_acceleration, units.dim(L=1, T=-2))}

    def sprint(self, distance, V0, Rb, dt=1e-4):
        """(time, top speed reached, lowest bus voltage, traction-limited time) from rest over the distance."""
        Mo = self.motor
        x = v = t = 0.0
        low, slip = V0, 0.0
        while x < distance:
            back = self.G * v / self.w / Mo.kv  # back-EMF per motor
            I = max(0.0, (V0 - back) / (Mo.R + Rb * self.n))  # every motor at full output, the bus sagging
            if self.limit:
                I = min(I, self.limit)
            F = self.per_amp * I / self.w
            if F > self.mu * self.m * G0:
                F = self.mu * self.m * G0
                I = F * self.w / self.per_amp  # slipping: the current that traction lets through
                slip += dt
            low = min(low, V0 - Rb * self.n * I)
            v += F / self.m * dt
            x += v * dt
            t += dt
            if t > 120:
                raise FrcError("the robot never covers that distance")
        return t, v, low, slip

    def daponte_fmt(self):
        return (f"FrcDrive({self.name}: {self.n} x {self.motor.label} at {self.G:g}:1 on {self.w * 2000:.4g} mm "
                f"wheels: top speed {self.top_speed:.3g} m/s, up to {self.max_acceleration:.3g} m/s²)")

    def daponte_key(self):
        return ("frc_drive", self.name, self.motor.key, self.n, self.G, self.e, self.limit, self.w, self.m, self.mu)


class ConstantsVal:
    def __init__(self, name, arms, elevators, drives):
        self.name, self.arms, self.elevators, self.drives = name, arms, elevators, drives

    def java(self) -> str:
        def ident(s):
            parts = re.split(r"[^A-Za-z0-9]+", s)
            return "".join(p[:1].upper() + p[1:] for p in parts if p) or "Mechanism"

        o = ["// Generated by Da Ponte. SI units: volts, metres, radians, seconds, amps.",
             "// kS (static friction) is 0 in every feedforward: measure it with SysId and add it.",
             f"public final class {self.name} {{",
             f"    private {self.name}() {{}}"]
        for kind, items in (("Arm", self.arms), ("Elevator", self.elevators), ("Drive", self.drives)):
            for x in items:
                o.append("")
                ascii_ = x.daponte_fmt().replace("·", "*").replace("²", "^2").replace("±", "+/-")
                o.append(f"    /** {ascii_} */")
                o.append(f"    public static final class {ident(x.name)} {{")
                vals = [("gear_ratio", x.G), ("motor_count", float(x.n))]
                if x.limit:
                    vals.append(("current_limit", x.limit))
                if kind in ("Arm", "Elevator"):
                    vals += [("ks", 0.0), ("kg", x.kG), ("kv", x.kV), ("ka", x.kA)]
                if kind == "Elevator":
                    vals.append(("drum_radius", x.d))
                if kind == "Drive":
                    vals += [("wheel_radius", x.w), ("max_speed", x.top_speed), ("max_acceleration", x.max_acceleration),
                             ("kv", x.G / (x.motor.kv * x.w))]
                # Java constant names, upper-cased here (written in lower case above, so they read as names)
                o += [f"        public static final double {k.upper()} = {float(v)!r};" for k, v in vals]
                o.append("    }")
        o.append("}")
        return "\n".join(o) + "\n"

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        return f"FrcConstants({self.name}.java: {len(self.arms)} arms, {len(self.elevators)} elevators, " \
               f"{len(self.drives)} drivetrains)"

    def daponte_key(self):
        return ("frc_constants", self.name, tuple(x.daponte_key() for x in self.arms + self.elevators + self.drives))


# ---------------------------------------------------------------- checker and evaluator

def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "motor":
        if bound["name"][0].value.value not in MOTORS:
            ck.diags.error("TYPE_MISMATCH", f"motor is one of: {', '.join(MOTORS)}", bound["name"][0].span)
            return T.ERROR
        return T.OpaqueType("FrcMotor")
    if "motor" in bound:
        arg, t = bound["motor"]
        if not (isinstance(t, T.OpaqueType) and t.kind == "FrcMotor"):
            ck.diags.error("TYPE_MISMATCH", f"std.frc: 'motor' must be frc.motor(...), found {t}", arg.span)
            return T.ERROR
    if "inertia" in bound:
        arg, t = bound["inertia"]
        if not (isinstance(t, T.QType) and t.dim == units.dim(M=1, L=2)):
            ck.diags.error("TYPE_MISMATCH", "std.frc: 'inertia' is a moment of inertia, e.g. 1.2 [kg*m^2]", arg.span)
            return T.ERROR
    if "battery_resistance" in bound:
        arg, t = bound["battery_resistance"]
        if not (isinstance(t, T.QType) and t.dim == units.dim(M=1, L=2, T=-3, I=-2)):
            ck.diags.error("TYPE_MISMATCH", "std.frc: 'battery_resistance' is a resistance, e.g. 20 mohm", arg.span)
            return T.ERROR
    if fn == "arm":
        return T.OpaqueType("FrcArm")
    if fn == "elevator":
        return T.OpaqueType("FrcElevator")
    if fn == "drivetrain":
        return T.OpaqueType("FrcDrive")
    if fn == "sprint_check":
        arg, t = bound["drive"]
        if not (isinstance(t, T.OpaqueType) and t.kind == "FrcDrive"):
            ck.diags.error("TYPE_MISMATCH", f"std.frc: 'drive' must be frc.drivetrain(...), found {t}", arg.span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    for key, kind in (("arms", "FrcArm"), ("elevators", "FrcElevator"), ("drives", "FrcDrive")):
        if key in bound:
            t = bound[key][1]
            el = t.elem if isinstance(t, T.ArrayType) else None
            if not (isinstance(el, T.OpaqueType) and el.kind == kind):
                ck.diags.error("TYPE_MISMATCH", f"std.frc: '{key}' must be a list of frc."
                               f"{ {'FrcArm': 'arm', 'FrcElevator': 'elevator', 'FrcDrive': 'drivetrain'}[kind]}(...)",
                               bound[key][0].span)
                return T.ERROR
    return T.OpaqueType("FrcConstants")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def n(v):
        return v.n if hasattr(v, "n") else v

    try:
        if fn == "motor":
            return Motor(a["name"])
        if fn in ("arm", "elevator", "drivetrain"):
            cnt = n(a.get("count", 1))
            G, eff = n(a["ratio"]), n(a.get("efficiency", 1.0))
            limit = n(a["current_limit"]) if "current_limit" in a else None
            if cnt != int(cnt) or cnt < 1 or G <= 0 or not 0 < eff <= 1 or (limit is not None and limit <= 0):
                raise FrcError("count is a whole number of motors, the ratio positive, the efficiency in (0, 1], and a "
                               "current limit positive")
            name = a.get("name", fn)
            if fn == "arm":
                m, r = n(a["mass"]), n(a["com"])
                J = n(a["inertia"]) if "inertia" in a else m * r * r
                if m <= 0 or r <= 0 or J < m * r * r - 1e-12:
                    raise FrcError("an arm's mass and centre-of-mass distance are positive, and its inertia at least "
                                   "m r^2 (the parallel-axis theorem)")
                return Arm(a["motor"], int(cnt), G, eff, limit, name, m, r, J)
            if fn == "elevator":
                d, m = n(a["drum"]), n(a["mass"])
                if d <= 0 or m <= 0:
                    raise FrcError("an elevator's drum radius and mass are positive")
                return Elevator(a["motor"], int(cnt), G, eff, limit, name, d, m)
            w, m, mu = n(a["wheel"]), n(a["mass"]), n(a.get("friction", 1.1))
            if w <= 0 or m <= 0 or mu <= 0:
                raise FrcError("a drivetrain's wheel radius, mass and friction are positive")
            return Drive(a["motor"], int(cnt), G, eff, limit, name, w, m, mu)
        if fn == "sprint_check":
            d: Drive = a["drive"]
            V0, Rb = n(a.get("battery", 12.5)), n(a.get("battery_resistance", 0.020))
            brown = n(a.get("brownout", 6.8))
            dist = n(a["distance"])
            if dist <= 0 or V0 <= brown or Rb < 0:
                raise FrcError("the distance is positive, the battery above the brownout voltage, its resistance not "
                               "negative")
            t, v, low, slip = d.sprint(dist, V0, Rb)
            lines = [f"{dist:g} m from rest in {t:.3g} s, reaching {v:.3g} m/s (free speed {d.free_speed(V0):.3g} m/s "
                     f"at {V0:g} V)"]
            ok = True
            if "within" in a:
                good = t <= n(a["within"]) + 1e-9
                ok = ok and good
                lines.append(f"{'✓' if good else '✗'} within {n(a['within']):g} s")
            good = low > brown
            ok = ok and good
            lines.append(f"{'✓' if good else '✗'} the battery sags to {low:.3g} V (brownout at {brown:g} V)"
                         + ("" if good else ": set a lower current limit"))
            if slip > 0:
                lines.append(f"- the wheels slip for the first {slip:.2g} s (traction, mu {d.mu:g}): more current there "
                             "is wasted")
            lines.append(f"(DC motor model, battery {V0:g} V behind {Rb * 1000:g} mohm; no drag, no rolling resistance)")
            return TestVal("pass" if ok else "fail", "\n".join(lines))
        name = a["name"]
        if not re.fullmatch(r"[A-Z][A-Za-z0-9_]*", name):
            raise FrcError(f"'{name}' is not a Java class name: start with a capital letter, then letters and digits")
        arms, els, drives = list(a.get("arms", [])), list(a.get("elevators", [])), list(a.get("drives", []))
        names = [x.name for x in arms + els + drives]
        if len(set(names)) != len(names):
            raise FrcError("each mechanism needs its own name: give them name: \"...\"")
        return ConstantsVal(name, arms, els, drives)
    except FrcError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None


