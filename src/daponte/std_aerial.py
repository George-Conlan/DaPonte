"""std.aerial: multirotor drones (roadmap item 122b).

    import std.aerial as air;
    const rotor = air.rotor(diameter: 127 mm, ct: catalog(0.11, source: "..."), cp: catalog(0.045, source: "..."),
                            max_speed: 18000 rpm);
    export const quad = air.multirotor(name: "5-inch quad", mass: 650 g, layout: "quad_x", arm: 110 mm,
                                       rotor: rotor, battery: power.pack);
    export const ok = air.check(quad);                 // thrust-to-weight, hover throttle, hover time
    export const hop = air.fly(quad, climb: 1 m, rate: 400 Hz, duration: 4 s);   // simulated climb and hold
    const motor = air.motor(kv: 2400 [rpm/V], resistance: 0.06 ohm, no_load: 1.2 A, max_current: 40 A);
    export const power = air.power_check(quad, motor: motor, esc: air.esc(max_current: 45 A), voltage: 14.8 V);
    export const mine = air.fly_with(quad, controller: flight.artifact, climb: 1 m, duration: 4 s);

Rotors follow the standard propeller model: thrust T = Ct rho n^2 D^4 and power P = Cp rho n^3 D^5, with n in
revolutions per second (sea-level air, rho = 1.225 kg/m^3; no ground effect, no wind). Electrical power at the
battery divides the shaft power by a stated drive efficiency (default 0.75). The flight simulation is a 6-DOF
rigid body with rotor spin-up lag, flown by a cascaded controller (altitude PD to collective thrust, attitude PD
to the rotors' differential thrust) updated at the declared rate.

Motors. A brushless motor is its speed constant kv, winding resistance R and no-load current I0 (datasheet values):
torque per amp is 1 / kv (SI), and at a voltage V the motor turns where V = I R + omega / kv with I = Q / Kt + I0,
Q being the propeller's torque Cp rho n^2 D^5 / 2 pi. power_check solves that at full throttle (the battery's
voltage) for speed, thrust and current, and at hover for current and throttle; it checks the current against the
motor's and the ESC's ratings, the thrust-to-weight with the real motor, and the hover throttle. A rotor's own
max_speed caps the speed (the propeller's rating).

Your controller. fly_with flies a @control module's tick in the same simulation at the controller's declared rate,
the tick computed by the evaluator exactly as control.run does. Its Input record may have any of: roll, pitch, yaw
(Angle), roll_rate, pitch_rate, yaw_rate (AngularVelocity), altitude (Length), climb_rate (LinearSpeed),
target_altitude (Length), target_roll, target_pitch, target_yaw (Angle), target_yaw_rate (AngularVelocity),
throttle (Scalar: a stick from 0 to 1) and age (Time); the simulation fills them from the craft's state (perfect
sensors, 1 ms old), and the throttle from a simulated pilot holding the target altitude, so a controller written
for a radio's sticks (fw.flight) can be flown here first. Its Step's `command` is a record with one Scalar per rotor, in
layout order (quad_x: 45, 135, 225, 315 deg from +x, x forward and y left; rotor 1, 3, ... turn counter-clockwise
seen from above), each the share of that rotor's full thrust from 0 to 1 (an ESC's throttle is the square root of
it: speed, not thrust, follows the throttle).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T
from . import units

RHO = 1.225
G = 9.80665
LAYOUTS = {"quad_x": [45, 135, 225, 315], "quad_plus": [0, 90, 180, 270], "hex": [30, 90, 150, 210, 270, 330],
           "octo": [22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5]}


@dataclass
class RotorVal:
    diameter: float  # m
    ct: float
    cp: float
    max_speed: float  # rev/s

    def thrust(self, n: float) -> float:
        return self.ct * RHO * n * n * self.diameter ** 4

    def power(self, n: float) -> float:
        return self.cp * RHO * n ** 3 * self.diameter ** 5

    def speed_for(self, thrust: float) -> float:
        return math.sqrt(max(thrust, 0.0) / (self.ct * RHO * self.diameter ** 4))

    def daponte_fmt(self) -> str:
        return (f"Rotor({self.diameter * 1000:.4g} mm, Ct {self.ct:g}, Cp {self.cp:g}, max {self.max_speed * 60:.5g} rpm, "
                f"max thrust {self.thrust(self.max_speed):.3g} N)")

    def daponte_key(self):
        return (self.diameter, self.ct, self.cp, self.max_speed)


@dataclass
class CraftVal:
    name: str
    mass: float
    layout: str
    arm: float
    rotor: RotorVal
    battery: object  # electrical battery value or None
    efficiency: float
    min_ratio: float

    @property
    def count(self) -> int:
        return len(LAYOUTS[self.layout])

    def hover(self) -> tuple[float, float, float]:
        """(rotor speed rev/s, throttle as a share of max speed, electrical power W) at hover."""
        n = self.rotor.speed_for(self.mass * G / self.count)
        return n, n / self.rotor.max_speed, self.count * self.rotor.power(n) / self.efficiency

    def ratio(self) -> float:
        return self.count * self.rotor.thrust(self.rotor.max_speed) / (self.mass * G)

    def hover_time(self) -> float | None:
        b = self.battery
        if b is None:
            return None
        volts = b.pins["out"].values["voltage"].n  # an elec.battery(...)
        energy = b.capacity_ah * b.usable * volts * 3600  # J
        return energy / self.hover()[2]

    def checks(self) -> list:
        out = []
        r = self.ratio()
        out.append(("pass" if r >= self.min_ratio else "fail",
                    f"thrust-to-weight {r:.3g} (needs {self.min_ratio:g}: room to climb, turn and reject gusts)"))
        n, throttle, power = self.hover()
        out.append(("pass" if throttle <= 0.75 else "fail",
                    f"hovers at {throttle:.0%} of full rotor speed ({n * 60:.5g} rpm), drawing {power:.4g} W"))
        t = self.hover_time()
        if t is None:
            out.append(("unknown", "no battery: hover time unknown"))
        else:
            out.append(("pass", f"hover time about {t / 60:.3g} min from the battery's usable energy "
                                "(constant power, no voltage sag, no reserve)"))
        return out

    def report(self) -> str:
        return (f"{self.name}: {self.count} rotors ({self.layout}), {self.mass * 1000:.4g} g; "
                + "; ".join(t for _, t in self.checks()))

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "thrust_to_weight":
            return Q(self.ratio(), units.DIMLESS)
        if name == "hover_share":  # each rotor's share of its full thrust in a hover: a controller's feed-forward
            return Q(self.mass * G / (self.count * self.rotor.thrust(self.rotor.max_speed)), units.DIMLESS)
        if name == "hover_power":
            return Q(self.hover()[2], units.dim(M=1, L=2, T=-3), None, units.parse("W"))
        if name == "hover_time":
            t = self.hover_time()
            return Q(t or 0.0, units.dim(T=1), None, units.parse("min"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Multirotor({self.report()})"

    def daponte_key(self):
        return (self.name, self.mass, self.layout, self.arm, self.rotor.daponte_key(), self.efficiency)


@dataclass
class FlightVal:
    climb: float
    reached: float  # m, altitude at the end
    overshoot: float  # m
    settle: float | None  # s to stay within 5% of the climb
    max_tilt: float  # rad
    saturated: float  # share of control updates with a rotor at its limit
    rate: float
    crashed: float | None = None  # s, when it hit the ground or turned past 90 degrees

    def failed(self) -> bool:
        return self.crashed is not None or self.settle is None

    def report(self) -> str:
        if self.crashed is not None:
            return (f"CRASHED at {self.crashed:.3g} s (largest tilt {math.degrees(self.max_tilt):.3g} deg, rotors at a "
                    f"limit {self.saturated:.0%} of the time): the controller at {self.rate:g} Hz cannot hold this craft; "
                    "rigid body, rotor lag 20 ms, still air")
        st = f"settles within 5% in {self.settle:.3g} s" if self.settle is not None else "does not settle within 5%"
        return (f"climb to {self.climb:g} m: reached {self.reached:.3g} m, overshoot {self.overshoot * 1000:.3g} mm, {st}, "
                f"largest tilt {math.degrees(self.max_tilt):.3g} deg, rotors at a limit {self.saturated:.0%} of the time; "
                f"control at {self.rate:g} Hz; rigid body, rotor lag 20 ms, still air, no ground effect")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "reached":
            return Q(self.reached, units.dim(L=1), None, units.parse("m"))
        if name == "settled":
            return self.settle is not None and self.crashed is None
        if name == "crashed":
            return self.crashed is not None
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Flight({self.report()})"

    def daponte_key(self):
        return (self.climb, round(self.reached, 9), self.rate)


def fly(c: CraftVal, climb: float, rate: float, duration: float, disturb: float = 0.05) -> FlightVal:
    """Simulate a climb-and-hold (and a small initial roll disturbance) with a cascaded PD controller."""
    dt = 0.0005
    ctrl_every = max(1, int(round(1.0 / (rate * dt))))
    tau = 0.02  # rotor speed lag
    m, L = c.mass, c.arm
    ixx = iyy = 2 * m * (L / 2) ** 2 + 0.02 * m * L * L  # point masses at the motors plus a body share
    izz = ixx * 2
    angles = [math.radians(a) for a in LAYOUTS[c.layout]]
    pos = [math.cos(a) * L for a in angles], [math.sin(a) * L for a in angles]
    spin = [1 if i % 2 == 0 else -1 for i in range(c.count)]
    kq = c.rotor.cp / (2 * math.pi * c.rotor.ct) * c.rotor.diameter  # torque per thrust (from P = Q * omega)
    n_hover = c.rotor.speed_for(m * G / c.count)
    speeds = [n_hover] * c.count
    cmd = list(speeds)
    z = vz = 0.0
    roll, proll = disturb, 0.0
    pitch = ppitch = yaw = pyaw = 0.0
    wn_z, wn_a = 2.0, 12.0  # closed-loop natural frequencies (rad/s), critically damped
    hist, sat_count, updates, max_tilt = [], 0, 0, 0.0
    steps = int(round(duration / dt))
    for k in range(steps):
        if k % ctrl_every == 0:
            updates += 1
            fz = m * (G + wn_z * wn_z * (climb - z) - 2 * wn_z * vz)
            tx = ixx * (-wn_a * wn_a * roll - 2 * wn_a * proll)
            ty = iyy * (-wn_a * wn_a * pitch - 2 * wn_a * ppitch)
            tz = izz * (-wn_a * wn_a * yaw * 0.25 - 2 * wn_a * 0.5 * pyaw)
            # allocate: per rotor thrust fi with sum fi = fz, sum y_i fi = tx, sum -x_i fi = ty, sum s_i kq fi = tz
            want = []
            for i in range(c.count):
                fi = fz / c.count + tx * pos[1][i] / (sum(y * y for y in pos[1]) or 1) \
                    - ty * pos[0][i] / (sum(x * x for x in pos[0]) or 1) + tz * spin[i] / (kq * c.count)
                want.append(fi)
            cmd = []
            sat = False
            for fi in want:
                ni = c.rotor.speed_for(fi)
                if fi <= 0 or ni >= c.rotor.max_speed:
                    sat = True
                cmd.append(min(max(ni, 0.0), c.rotor.max_speed))
            sat_count += sat
        speeds = [s + (cm - s) * dt / tau for s, cm in zip(speeds, cmd)]
        f = [c.rotor.thrust(s) for s in speeds]
        total = sum(f)
        az = total * math.cos(roll) * math.cos(pitch) / m - G
        mx = sum(fi * y for fi, y in zip(f, pos[1]))
        my = -sum(fi * x for fi, x in zip(f, pos[0]))
        mz = sum(s * kq * fi for s, fi in zip(spin, f))
        vz += az * dt
        z += vz * dt
        proll += mx / ixx * dt
        roll += proll * dt
        ppitch += my / iyy * dt
        pitch += ppitch * dt
        pyaw += mz / izz * dt
        yaw += pyaw * dt
        max_tilt = max(max_tilt, math.hypot(roll, pitch))
        hist.append(z)
        if z < -0.02 or max_tilt > math.pi / 2:
            return FlightVal(climb, z, max(0.0, max(hist) - climb), None, max_tilt, sat_count / max(updates, 1), rate,
                             (k + 1) * dt)
    settle = None
    band = 0.05 * climb
    for k in range(len(hist) - 1, -1, -1):
        if abs(hist[k] - climb) > band:
            settle = (k + 1) * dt if k + 1 < len(hist) else None
            break
    else:
        settle = 0.0
    return FlightVal(climb, hist[-1], max(0.0, max(hist) - climb), settle, max_tilt, sat_count / max(updates, 1), rate)


# ------------------------------------------------------------------ brushless motors and ESCs


RPM_PER_V = 2 * math.pi / 60  # rpm/V -> rad/s per volt


@dataclass
class BldcVal:
    kv: float  # rad/s per volt
    resistance: float  # ohm
    no_load: float  # A
    max_current: float  # A

    def daponte_fmt(self) -> str:
        return (f"Motor({self.kv / RPM_PER_V:.4g} rpm/V, {self.resistance * 1000:.3g} mohm, {self.no_load:g} A no load, "
                f"{self.max_current:g} A max)")

    def daponte_key(self):
        return ("bldc", self.kv, self.resistance, self.no_load, self.max_current)


@dataclass
class EscVal:
    max_current: float

    def daponte_fmt(self) -> str:
        return f"ESC({self.max_current:g} A)"

    def daponte_key(self):
        return ("esc", self.max_current)


def motor_speed(c: CraftVal, m: BldcVal, volts: float) -> tuple[float, float]:
    """(rev/s, amps) where the motor and propeller balance at `volts` across the winding."""
    r = c.rotor
    kt = 1.0 / m.kv
    qa = r.cp * RHO * r.diameter ** 5 / (2 * math.pi)  # propeller torque = qa n^2 (n in rev/s)
    a = qa * m.resistance / kt
    b = 2 * math.pi / m.kv
    cc = m.no_load * m.resistance - volts
    n = max((-b + math.sqrt(b * b - 4 * a * cc)) / (2 * a), 0.0)
    return n, qa * n * n / kt + m.no_load  # not capped: past the propeller's rating is a finding, not a limit


def power_check(c: CraftVal, m: BldcVal, esc: EscVal | None, volts: float):
    from .std_test import TestVal

    lines, states = [], []

    def note(st, text):
        states.append(st)
        lines.append({"pass": "✓", "fail": "✗", "unknown": "?"}[st] + " " + text)

    n_full, i_full = motor_speed(c, m, volts)
    over = n_full > c.rotor.max_speed
    t_full = c.count * c.rotor.thrust(min(n_full, c.rotor.max_speed))
    ratio = t_full / (c.mass * G)
    note("fail" if over else "pass", f"full throttle spins the propeller to {n_full * 60:,.0f} rpm"
         + (f", past its {c.rotor.max_speed * 60:,.0f} rpm rating (a lower kv, or a lower voltage)" if over else
            f", within its {c.rotor.max_speed * 60:,.0f} rpm rating"))
    note("pass" if ratio >= c.min_ratio else "fail",
         f"thrust-to-weight {ratio:.3g} at full throttle (needs {c.min_ratio:g})")
    note("pass" if i_full <= m.max_current else "fail",
         f"{i_full:.3g} A per motor at full throttle, the motor's limit {m.max_current:g} A")
    if esc is None:
        note("unknown", "no ESC given: its current rating unchecked")
    else:
        note("pass" if i_full <= esc.max_current else "fail", f"the ESC carries {i_full:.3g} A of its {esc.max_current:g} A")
    n_h = c.rotor.speed_for(c.mass * G / c.count)
    kt = 1.0 / m.kv
    i_h = c.rotor.cp * RHO * c.rotor.diameter ** 5 / (2 * math.pi) * n_h * n_h / kt + m.no_load
    v_h = i_h * m.resistance + 2 * math.pi * n_h / m.kv
    throttle = v_h / volts
    note("pass" if throttle <= 0.75 else "fail", f"hovers at {throttle:.0%} throttle, {i_h:.3g} A per motor "
         f"({c.count * i_h * volts:.4g} W from the battery)")
    b = c.battery
    if b is not None:
        energy = b.capacity_ah * b.usable * 3600 * volts
        lines.append(f"- about {energy / (c.count * i_h * volts) / 60:.3g} min of hover (constant voltage, no reserve)")
    overall = "fail" if "fail" in states else ("unknown" if "unknown" in states else "pass")
    head = (f"power system at {volts:g} V: {overall} (motor model V = I R + omega / kv, propeller torque from Cp; "
            "steady state, sea-level air)")
    return TestVal(overall, "\n".join([head] + ["  " + x for x in lines]))


# ------------------------------------------------------------------ flying the user's own controller

FLIGHT_INPUTS = {"roll": "angle", "pitch": "angle", "yaw": "angle", "roll_rate": "rate", "pitch_rate": "rate",
                 "yaw_rate": "rate", "altitude": "length", "climb_rate": "speed", "target_altitude": "length",
                 "target_roll": "angle", "target_pitch": "angle", "target_yaw": "angle", "age": "time",
                 "throttle": "scalar", "target_yaw_rate": "rate"}


def fly_with(ev, c: CraftVal, ctl, climb: float, duration: float, disturb: float, span):
    from .evaluator import Q, RecordVal, _fail
    from .std_control import _invoke

    info = ctl.info
    in_t = info.tick.params[1][1]
    step_t = info.tick.ret
    fields_in = dict(in_t.fields)
    unknown = [k for k in fields_in if k not in FLIGHT_INPUTS]
    if unknown:
        raise _fail("AERIAL_INVALID", f"the flight simulation cannot fill Input.{unknown[0]}", span,
                    help="Input fields it fills: " + ", ".join(FLIGHT_INPUTS))
    cmd_t = dict(step_t.fields).get("command")
    if not isinstance(cmd_t, T.RecordType) or len(cmd_t.fields) != c.count or \
            not all(isinstance(t, T.QType) and t.dim == units.DIMLESS for _, t in cmd_t.fields):
        raise _fail("AERIAL_INVALID", f"Step.command must be a record of {c.count} Scalars, one per rotor in layout "
                    "order (each rotor's share of its full thrust)", span)
    motor_names = [n for n, _ in cmd_t.fields]
    tick_names = [p.name for p in info.tick.node.params]
    rate = info.rate
    dt = 0.0005
    ctrl_every = max(1, int(round(1.0 / (rate * dt))))
    tau = 0.02
    m, L = c.mass, c.arm
    ixx = iyy = 2 * m * (L / 2) ** 2 + 0.02 * m * L * L
    izz = ixx * 2
    angles = [math.radians(x) for x in LAYOUTS[c.layout]]
    pos = [math.cos(x) * L for x in angles], [math.sin(x) * L for x in angles]
    spin = [1 if i % 2 == 0 else -1 for i in range(c.count)]
    kq = c.rotor.cp / (2 * math.pi * c.rotor.ct) * c.rotor.diameter
    t_max = c.rotor.thrust(c.rotor.max_speed)
    n_hover = c.rotor.speed_for(m * G / c.count)
    speeds = [n_hover] * c.count
    cmd = list(speeds)
    z = vz = 0.0
    roll, proll = disturb, 0.0
    pitch = ppitch = yaw = pyaw = 0.0
    state = ev.const(info.initial)
    hist, sat_count, updates, max_tilt = [], 0, 0, 0.0
    steps = int(round(duration / dt))
    ang = lambda v: Q(v, units.DIMLESS, units.ANGLE)  # noqa: E731
    vals = {"angle": ang, "rate": lambda v: Q(v, units.dim(T=-1), units.ANGULAR_VELOCITY),
            "length": lambda v: Q(v, units.dim(L=1)), "speed": lambda v: Q(v, units.dim(L=1, T=-1)),
            "time": lambda v: Q(v, units.dim(T=1)), "scalar": lambda v: Q(v, units.DIMLESS)}
    hover_share = m * G / (c.count * t_max)
    for k in range(steps):
        if k % ctrl_every == 0:
            updates += 1
            now = {"roll": roll, "pitch": pitch, "yaw": yaw, "roll_rate": proll, "pitch_rate": ppitch,
                   "yaw_rate": pyaw, "altitude": z, "climb_rate": vz, "target_altitude": climb, "target_roll": 0.0,
                   "target_pitch": 0.0, "target_yaw": 0.0, "age": 0.001, "target_yaw_rate": 0.0,
                   # a simulated pilot's throttle stick, holding the target altitude
                   "throttle": min(1.0, max(0.0, hover_share + 0.2 * (climb - z) - 0.2 * vz))}
            inp = RecordVal(in_t.decl, {f: vals[FLIGHT_INPUTS[f]](now[f]) for f in fields_in})
            step = _invoke(ev, info.tick, {tick_names[0]: state, tick_names[1]: inp})
            state = step.fields["state"]
            shares = [step.fields["command"].fields[nm].n for nm in motor_names]
            sat = any(s <= 0 or s >= 1 for s in shares)
            sat_count += sat
            cmd = [c.rotor.max_speed * math.sqrt(min(max(s, 0.0), 1.0)) for s in shares]
        speeds = [s + (cm - s) * dt / tau for s, cm in zip(speeds, cmd)]
        f = [c.rotor.thrust(s) for s in speeds]
        total = sum(f)
        az = total * math.cos(roll) * math.cos(pitch) / m - G
        mx = sum(fi * y for fi, y in zip(f, pos[1]))
        my = -sum(fi * x for fi, x in zip(f, pos[0]))
        mz = sum(s * kq * fi for s, fi in zip(spin, f))
        vz += az * dt
        z += vz * dt
        proll += mx / ixx * dt
        roll += proll * dt
        ppitch += my / iyy * dt
        pitch += ppitch * dt
        pyaw += mz / izz * dt
        yaw += pyaw * dt
        max_tilt = max(max_tilt, math.hypot(roll, pitch))
        hist.append(z)
        if z < -0.02 or max_tilt > math.pi / 2:
            return FlightVal(climb, z, max(0.0, max(hist) - climb), None, max_tilt, sat_count / max(updates, 1), rate,
                             (k + 1) * dt)
    settle = None
    band = 0.05 * climb
    for k in range(len(hist) - 1, -1, -1):
        if abs(hist[k] - climb) > band:
            settle = (k + 1) * dt if k + 1 < len(hist) else None
            break
    else:
        settle = 0.0
    return FlightVal(climb, hist[-1], max(0.0, max(hist) - climb), settle, max_tilt, sat_count / max(updates, 1), rate)


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "rotor": (("diameter", "length", True), ("ct", "scalar", True), ("cp", "scalar", True), ("max_speed", "angvel", True)),
    "multirotor": (("name", "text", True), ("mass", "mass", True), ("layout", "text_literal", True), ("arm", "length", True),
                   ("rotor", "any", True), ("battery", "elecpart", False), ("efficiency", "scalar", False),
                   ("min_ratio", "scalar", False)),
    "check": (("craft", "any", True),),
    "fly": (("craft", "any", True), ("climb", "length", True), ("rate", "frequency", True), ("duration", "time", False)),
    "motor": (("kv", "any", True), ("resistance", "any", True), ("no_load", "any", True), ("max_current", "any", True)),
    "esc": (("max_current", "any", True),),
    "power_check": (("craft", "any", True), ("motor", "any", True), ("voltage", "any", True), ("esc", "any", False)),
    "fly_with": (("craft", "any", True), ("controller", "controller", True), ("climb", "length", True),
                 ("duration", "time", False), ("disturb", "angle", False)),
}
CURRENT = units.dim(I=1)
VOLTAGE = units.dim(M=1, L=2, T=-3, I=-1)

T.OPAQUE_MEMBERS["Multirotor"] = {"thrust_to_weight": T.SCALAR, "hover_share": T.SCALAR, "hover_power": T.QType(units.dim(M=1, L=2, T=-3)),
                                  "hover_time": T.QType(units.dim(T=1)), "report": T.TEXT}
T.OPAQUE_MEMBERS["Flight"] = {"reached": T.QType(units.dim(L=1)), "settled": T.BOOL, "crashed": T.BOOL, "report": T.TEXT}


def _want(ck, bound, key, kind, what) -> bool:
    t = bound[key][1]
    if isinstance(t, T.OpaqueType) and t.kind == kind:
        return True
    ck.diags.error("TYPE_MISMATCH", f"'{key}' must be {what}, found {t}", bound[key][0].span)
    return False


def _dims(ck, bound, wants) -> bool:
    for key, dim, example in wants:
        if key in bound and not ck._want_q(bound[key], T.QType(dim), example, key):
            return False
    return True


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "rotor":
        return T.OpaqueType("Rotor")
    if fn == "motor":
        ok = _dims(ck, bound, [("kv", units.dim(M=-1, L=-2, T=2, I=1), "2400 [rpm/V]"),
                               ("resistance", units.dim(M=1, L=2, T=-3, I=-2), "0.06 ohm"),
                               ("no_load", CURRENT, "1.2 A"), ("max_current", CURRENT, "40 A")])
        return T.OpaqueType("BrushlessMotor") if ok else T.ERROR
    if fn == "esc":
        return T.OpaqueType("Esc") if _dims(ck, bound, [("max_current", CURRENT, "45 A")]) else T.ERROR
    if fn == "power_check":
        ok = _want(ck, bound, "craft", "Multirotor", "a craft from air.multirotor(...)") and \
            _want(ck, bound, "motor", "BrushlessMotor", "a motor from air.motor(...)") and \
            (("esc" not in bound) or _want(ck, bound, "esc", "Esc", "an ESC from air.esc(...)")) and \
            _dims(ck, bound, [("voltage", VOLTAGE, "14.8 V")])
        return T.OpaqueType("TestResult") if ok else T.ERROR
    if fn == "fly_with":
        return T.OpaqueType("Flight") if _want(ck, bound, "craft", "Multirotor", "a craft from air.multirotor(...)") \
            else T.ERROR
    if fn == "multirotor":
        if bound["layout"][0].value.value not in LAYOUTS:
            ck.diags.error("TYPE_MISMATCH", f"layout is one of: {', '.join(LAYOUTS)}", bound["layout"][0].span)
            return T.ERROR
        return T.OpaqueType("Multirotor") if _want(ck, bound, "rotor", "Rotor", "a rotor from air.rotor(...)") else T.ERROR
    if not _want(ck, bound, "craft", "Multirotor", "a craft from air.multirotor(...)"):
        return T.ERROR
    return T.OpaqueType("TestResult") if fn == "check" else T.OpaqueType("Flight")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "rotor":
        vals = (a["diameter"].n, a["ct"].n, a["cp"].n, a["max_speed"].n / (2 * math.pi))
        if min(vals) <= 0:
            raise _fail("AERIAL_INVALID", "diameter, ct, cp and max_speed must be positive", e.span)
        return RotorVal(*vals)
    if fn == "multirotor":
        eff = a["efficiency"].n if "efficiency" in a else 0.75
        ratio = a["min_ratio"].n if "min_ratio" in a else 2.0
        if a["mass"].n <= 0 or a["arm"].n <= 0 or not 0 < eff <= 1:
            raise _fail("AERIAL_INVALID", "mass and arm must be positive and efficiency in (0, 1]", e.span)
        b = a.get("battery")
        if b is not None and getattr(b, "capacity_ah", None) is None:
            raise _fail("AERIAL_INVALID", "battery must be from elec.battery(...)", e.span)
        return CraftVal(a["name"], a["mass"].n, a["layout"], a["arm"].n, a["rotor"], b, eff, ratio)
    if fn == "motor":
        vals = (a["kv"].n, a["resistance"].n, a["no_load"].n, a["max_current"].n)
        if min(vals) <= 0:
            raise _fail("AERIAL_INVALID", "kv, resistance, no_load and max_current must be positive", e.span)
        return BldcVal(*vals)
    if fn == "esc":
        if a["max_current"].n <= 0:
            raise _fail("AERIAL_INVALID", "max_current must be positive", e.span)
        return EscVal(a["max_current"].n)
    c: CraftVal = a["craft"]
    if fn == "power_check":
        if a["voltage"].n <= 0:
            raise _fail("AERIAL_INVALID", "voltage must be positive", e.span)
        return power_check(c, a["motor"], a.get("esc"), a["voltage"].n)
    if fn == "fly_with":
        dur = a["duration"].n if "duration" in a else 5.0
        if not 0 < dur <= 60:
            raise _fail("AERIAL_INVALID", "duration is between 0 and 60 s", e.span)
        ctl = a["controller"]
        if getattr(ctl, "info", None) is None:
            raise _fail("AERIAL_INVALID", "the controller artifact carries no tick", e.span)
        return fly_with(ev, c, ctl, a["climb"].n, dur, a["disturb"].n if "disturb" in a else 0.05, e.span)
    if fn == "check":
        checks = c.checks()
        states = {s for s, _ in checks}
        status = "fail" if "fail" in states else ("unknown" if "unknown" in states else "pass")
        return TestVal(status, "; ".join(t for _, t in checks))
    dur = a["duration"].n if "duration" in a else 5.0
    if not 0 < dur <= 60 or a["rate"].n <= 0:
        raise _fail("AERIAL_INVALID", "duration is between 0 and 60 s and the rate positive", e.span)
    return fly(c, a["climb"].n, a["rate"].n, dur)
