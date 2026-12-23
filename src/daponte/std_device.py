"""@device: actuator interfaces, device bindings and fault policies (spec 11.4; roadmap item 76).

    @device module arm_bus {
        import std.driver as drv;
        import std.device as device;
        export const mg996r = drv.pwm_servo(name: "MG996R", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg],
                                            rate: 50 Hz, max_speed: 300 [deg/s]);
        export const shoulder = device.bind(joint: "shoulder", actuator: mg996r, channel: 0, zero: 2 deg);
        export const faults = device.fault_policy(disconnected: "stop", stale: "hold", rejected: "hold",
                                                  driver_error: "stop");
        export const system = device.system(robot: arm.robot, bindings: [shoulder, ...], faults: faults);
        export const cmd = device.command(system, [10 deg, ...]);   // Result: raw commands, or the rejection
    }

An actuator interface states its control mode, command units, range, update rate, addressing and what it
needs calibrated (11.4). A binding maps one robot joint onto one actuator channel with a direction and a
zero offset. A system is checked against the robot: every movable joint bound once, no channel used twice,
every joint's limits inside its actuator's range, and a response named for each runtime event (no generic
default). Everything here runs on the host: checking or evaluating a @device module never touches hardware.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units

EVENTS = ("disconnected", "stale", "rejected", "driver_error")
RESPONSES = {"disconnected": ("stop",), "driver_error": ("stop",), "stale": ("hold", "stop"),
             "rejected": ("hold", "stop")}
MEANING = {"stop": "disable every output and wait for an operator", "hold": "keep the last accepted command"}

T.NAMEABLE_OPAQUE.update({"Actuator", "DeviceBinding"})  # a helper may build or take one
T.OPAQUE_MEMBERS["Actuator"] = {"report": T.TEXT, "rate": T.QType(units.dim(T=-1), units.FREQUENCY)}
T.OPAQUE_MEMBERS["DeviceSystem"] = {"report": T.TEXT, "channels": T.INT}
T.OPAQUE_MEMBERS["DeviceCommand"] = {"report": T.TEXT, "raw": T.ArrayType(T.SCALAR)}


class DeviceError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


class ActuatorVal:
    def __init__(self, driver: str, name: str, lo: float, hi: float, rate: float, **kw):
        self.driver, self.name, self.lo, self.hi, self.rate = driver, name, lo, hi, rate
        self.__dict__.update(kw)

    def mode(self) -> str:
        return {"pwm": "position (open loop, PWM pulse width)", "bus": "position (closed loop, serial bus)",
                "stepper": "position (open loop, step count)",
                "dc": "position (closed loop: encoder and PID)",
                "can": "position (closed loop in the drive, over CAN)"}[self.driver]

    def calibration(self) -> str:
        return {"pwm": "zero offset (no feedback)", "bus": "zero offset", "stepper": "zero offset by homing",
                "dc": "zero offset by homing (the encoder counts from power-on)",
                "can": "zero offset (the drive's own encoder)"}[self.driver]

    def raw(self, angle: float) -> tuple[float, str]:
        """Driver-native command for an actuator angle (rad)."""
        frac = (angle - self.lo) / (self.hi - self.lo)
        if self.driver == "pwm":
            return self.pulse_lo + frac * (self.pulse_hi - self.pulse_lo), "us"
        if self.driver == "bus":
            return float(round(frac * (self.resolution - 1))), "ticks"
        if self.driver == "dc":
            return float(round(angle / (2 * math.pi) * self.counts_per_rev * self.ratio)), "counts"
        if self.driver == "can":
            if self.protocol == "odrive":
                return angle / (2 * math.pi), "turns"
            if self.protocol == "cia402":
                return float(round(angle / (2 * math.pi) * self.counts_per_rev)), "counts"
            return angle, "rad"
        return float(round(angle / (2 * math.pi) * self.steps_per_rev * self.microsteps * self.ratio)), "steps"

    def report(self) -> str:
        return (f"{self.name}: {self.mode()}, range {math.degrees(self.lo):g}..{math.degrees(self.hi):g} deg at "
                f"{self.rate:g} Hz; calibrate: {self.calibration()}")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "report":
            return self.report()
        if name == "rate":
            return Q(self.rate, units.dim(T=-1), units.FREQUENCY, units.parse("Hz"))
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Actuator({self.report()})"

    def daponte_key(self):
        return tuple(sorted((k, v) for k, v in vars(self).items()))


class BindingVal:
    def __init__(self, joint: str, actuator: ActuatorVal, channel: int, direction: int, zero: float,
                 ratio: float = 1.0, bus: str | None = None):
        self.joint, self.actuator, self.channel, self.direction, self.zero = joint, actuator, channel, direction, zero
        self.ratio = ratio  # actuator turns per joint turn (a 3:1 belt reduction: 3)
        self.bus = bus  # which bus a bus servo is on, when the robot has more than one

    def actuator_angle(self, q: float) -> float:
        return self.direction * self.ratio * q + self.zero

    def daponte_fmt(self) -> str:
        through = f", through {self.ratio:g}:1" if self.ratio != 1 else ""
        return (f"Binding({self.joint} -> {self.actuator.name} channel {self.channel}, direction {self.direction:+d}"
                f"{through}, zero {math.degrees(self.zero):g} deg)")

    def daponte_key(self):
        return (self.joint, self.actuator.daponte_key(), self.channel, self.direction, self.zero, self.ratio, self.bus)


class PolicyVal:
    def __init__(self, responses: dict):
        self.responses = responses

    def daponte_fmt(self) -> str:
        return "FaultPolicy(" + ", ".join(f"{k}: {v}" for k, v in self.responses.items()) + ")"

    def daponte_key(self):
        return tuple(sorted(self.responses.items()))


class SystemVal:
    def __init__(self, robot, bindings: list, policy: PolicyVal):
        self.robot, self.bindings, self.policy = robot, bindings, policy

    def report(self) -> str:
        lines = [f"{b.joint}: {b.actuator.name} channel {b.channel}" for b in self.bindings]
        lines += [f"on {k}: {v} ({MEANING[v]})" for k, v in self.policy.responses.items()]
        return "; ".join(lines)

    def daponte_member(self, name: str):
        if name == "report":
            return self.report()
        if name == "channels":
            return len(self.bindings)
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"DeviceSystem({self.report()})"

    def daponte_key(self):
        return (tuple(b.daponte_key() for b in self.bindings), self.policy.daponte_key())


class CommandVal:
    def __init__(self, rows: list):
        self.rows = rows  # [(joint, actuator, channel, value, unit)]

    def report(self) -> str:
        return "; ".join(f"{j}: {a} ch {c} {v:.6g} {u}" for j, a, c, v, u in self.rows)

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "report":
            return self.report()
        if name == "raw":
            return [Q(r[3], units.DIMLESS) for r in self.rows]
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"DeviceCommand({self.report()})"

    def daponte_key(self):
        return tuple(self.rows)


def check_system(robot, bindings: list, policy: PolicyVal) -> SystemVal:
    if hasattr(robot, "branches"):  # a kinematic tree: joints are named "<branch>.<joint>"
        joints = {f"{b.name}.{j.name}": j for b, j in robot.movable}
    else:
        joints = {j.name: j for j in robot.movable}
    seen: dict = {}
    channels: dict = {}
    for b in bindings:
        if b.joint not in joints:
            raise DeviceError("DEVICE_BINDING_INVALID", f"the robot has no movable joint '{b.joint}'",
                              help=f"joints: {', '.join(joints)}")
        j = joints[b.joint]
        if j.kind != "revolute":
            raise DeviceError("DEVICE_BINDING_INVALID", f"{b.joint} is {j.kind}; this version binds revolute joints")
        if b.joint in seen:
            raise DeviceError("DEVICE_BINDING_INVALID", f"{b.joint} is bound twice")
        seen[b.joint] = b
        bus = (b.bus or getattr(b.actuator, "protocol", None)) if b.actuator.driver == "bus" else None
        key = (b.actuator.driver, bus, b.channel)  # a bus id is unique per bus, and a bus carries one protocol
        if key in channels:
            where = f"bus {bus} id" if bus else f"{b.actuator.driver} channel"
            raise DeviceError("DEVICE_CHANNEL_CONFLICT", f"{b.joint} and {channels[key]} both use {where} "
                              f"{b.channel}", help="give each binding its own channel or bus id")
        channels[key] = b.joint
        for limit, which in ((j.lower.n, "lower"), (j.upper.n, "upper")):
            a = b.actuator_angle(limit)
            if not (b.actuator.lo - 1e-12 <= a <= b.actuator.hi + 1e-12):
                raise DeviceError("DEVICE_LIMIT_MISMATCH", f"{b.joint}'s {which} limit {math.degrees(limit):g} deg "
                                  f"needs the {b.actuator.name} at {math.degrees(a):g} deg, outside its range "
                                  f"{math.degrees(b.actuator.lo):g}..{math.degrees(b.actuator.hi):g} deg",
                                  help="narrow the joint limits, change the zero offset, or pick another actuator")
    missing = [n for n in joints if n not in seen]
    if missing:
        raise DeviceError("DEVICE_BINDING_INVALID", f"no actuator is bound to {', '.join(missing)}",
                          help="add device.bind(joint: ..., actuator: ..., channel: ..., zero: ...) for each")
    order = [seen[n] for n in joints]
    return SystemVal(robot, order, policy)


def command(system: SystemVal, q: list):
    """(ok, CommandVal or the rejection) for one joint vector."""
    rows = []
    for b, v in zip(system.bindings, q):
        a = b.actuator_angle(v.n)
        if not (b.actuator.lo - 1e-12 <= a <= b.actuator.hi + 1e-12):
            resp = system.policy.responses["rejected"]
            return False, (f"{b.joint}: {math.degrees(v.n):.4g} deg needs the {b.actuator.name} at "
                           f"{math.degrees(a):.4g} deg, outside its range: rejected; response: {resp} ({MEANING[resp]})")
        value, unit = b.actuator.raw(a)
        rows.append((b.joint, b.actuator.name, b.channel, value, unit))
    return True, CommandVal(rows)


# ------------------------------------------------------------------ std.driver


def _angles(ck, bound, name: str) -> bool:
    t = bound[name][1]
    if isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.kind == units.ANGLE:
        return True
    ck.diags.error("TYPE_MISMATCH", f"'{name}' must be [low, high] angles", bound[name][0].span)
    return False


class driver_module:
    SIGNATURES = {
        "pwm_servo": (("name", "text", True), ("pulse", "range2", True), ("range", "range2", True),
                      ("rate", "frequency", True), ("max_speed", "angvel", False)),
        "bus_servo": (("name", "text", True), ("protocol", "text", True), ("resolution", "count", True),
                      ("range", "range2", True), ("rate", "frequency", True), ("max_speed", "angvel", False)),
        # a smart drive on a CAN bus (fw.can): ODrive CANSimple, CubeMars MIT mode or a CANopen CiA 402 servo drive
        "can_servo": (("name", "text", True), ("protocol", "text_literal", True), ("range", "range2", True),
                      ("rate", "frequency", True), ("counts_per_rev", "count", False), ("p_max", "angle", False),
                      ("v_max", "angvel", False), ("t_max", "torque", False), ("kp", "scalar", False),
                      ("kd", "scalar", False), ("max_speed", "angvel", False)),
        "stepper": (("name", "text", True), ("steps_per_rev", "count", True), ("microsteps", "count", True),
                    ("range", "range2", True), ("rate", "frequency", True), ("ratio", "scalar", False),
                    ("max_speed", "angvel", False), ("accel", "angacc", False)),
        # a geared DC motor with a quadrature encoder on its shaft, held at a position by a PID the firmware runs:
        # kp is duty per radian of error, ki per radian-second, kd per radian per second (duty from -1 to 1)
        "dc_motor": (("name", "text", True), ("counts_per_rev", "count", True), ("ratio", "scalar", True),
                     ("range", "range2", True), ("rate", "frequency", True), ("kp", "scalar", True),
                     ("ki", "scalar", False), ("kd", "scalar", False), ("max_duty", "scalar", False)),
    }

    @staticmethod
    def ret_type(ck, fn, bound, e):
        if not _angles(ck, bound, "range"):
            return T.ERROR
        if fn == "pwm_servo":
            t = bound["pulse"][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == units.dim(T=1)):
                ck.diags.error("TYPE_MISMATCH", "pulse must be [shortest, longest] pulse widths, e.g. [500 us, 2500 us]",
                               bound["pulse"][0].span)
                return T.ERROR
        return T.OpaqueType("Actuator", fn)

    @staticmethod
    def call(ev, fn, e, env, owner):
        from .evaluator import _fail

        a = ev._bind_std(driver_module.SIGNATURES[fn], e, env, owner)
        lo, hi = a["range"][0].n, a["range"][1].n
        if not lo < hi:
            raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: range must go from low to high", e.span)
        if a["rate"].n <= 0:
            raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: rate must be positive", e.span)
        speed = a["max_speed"].n if "max_speed" in a else None
        if fn == "pwm_servo":
            p0, p1 = a["pulse"][0].n * 1e6, a["pulse"][1].n * 1e6
            if not 0 < p0 < p1:
                raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: pulse must go from shortest to longest", e.span)
            return ActuatorVal("pwm", a["name"], lo, hi, a["rate"].n, pulse_lo=p0, pulse_hi=p1, max_speed=speed)
        if fn == "can_servo":
            from .can_proto import PROTOCOLS as CAN

            proto = a["protocol"]
            if proto not in CAN:
                raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: CAN protocol '{proto}' unknown", e.span,
                            help="protocols: " + ", ".join(CAN))
            kw = {"protocol": proto, "max_speed": speed}
            if proto == "cia402":
                if "counts_per_rev" not in a or int(a["counts_per_rev"].n) < 1:
                    raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: a CiA 402 drive needs counts_per_rev (its "
                                "position units per turn)", e.span)
                kw["counts_per_rev"] = int(a["counts_per_rev"].n)
            if proto == "cubemars_mit":
                missing = [k for k in ("p_max", "v_max", "t_max") if k not in a]
                if missing:
                    raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: MIT mode packs values into ranges the motor "
                                f"model sets; give {', '.join(missing)} from its datasheet", e.span)
                kw.update(p_max=a["p_max"].n, v_max=a["v_max"].n, t_max=a["t_max"].n,
                          kp=a["kp"].n if "kp" in a else 50.0, kd=a["kd"].n if "kd" in a else 1.0)
                if not (0 <= kw["kp"] <= 500 and 0 <= kw["kd"] <= 5):
                    raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: MIT mode takes kp 0..500 and kd 0..5", e.span)
                if lo < -kw["p_max"] or hi > kw["p_max"]:
                    raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: the range must lie within +-p_max", e.span)
            return ActuatorVal("can", a["name"], lo, hi, a["rate"].n, **kw)
        if fn == "bus_servo":
            res = int(a["resolution"].n)
            if res < 2:
                raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: resolution must be at least 2", e.span)
            return ActuatorVal("bus", a["name"], lo, hi, a["rate"].n, protocol=a["protocol"], resolution=res,
                               max_speed=speed)
        if fn == "dc_motor":
            counts, ratio = int(a["counts_per_rev"].n), a["ratio"].n
            duty = a["max_duty"].n if "max_duty" in a else 1.0
            if counts < 1 or ratio <= 0 or a["kp"].n <= 0 or not 0 < duty <= 1:
                raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: counts and ratio must be positive, kp positive, "
                            "max_duty in (0, 1]", e.span)
            return ActuatorVal("dc", a["name"], lo, hi, a["rate"].n, counts_per_rev=counts, ratio=ratio,
                               kp=a["kp"].n, ki=a["ki"].n if "ki" in a else 0.0, kd=a["kd"].n if "kd" in a else 0.0,
                               max_duty=duty, max_speed=speed)
        steps, micro = int(a["steps_per_rev"].n), int(a["microsteps"].n)
        ratio = a["ratio"].n if "ratio" in a else 1.0
        if steps < 1 or micro < 1 or ratio <= 0:
            raise _fail("DEVICE_BINDING_INVALID", f"{a['name']}: steps, microsteps and ratio must be positive", e.span)
        return ActuatorVal("stepper", a["name"], lo, hi, a["rate"].n, steps_per_rev=steps, microsteps=micro,
                           ratio=ratio, max_speed=speed, accel=a["accel"].n if "accel" in a else None)


# ------------------------------------------------------------------ std.device


class device_module:
    SIGNATURES = {
        "bind": (("joint", "text", True), ("actuator", "actuator", True), ("channel", "count", True),
                 ("zero", "angle", True), ("direction", "any", False), ("ratio", "scalar", False),
                 ("bus", "text_literal", False)),
        "fault_policy": tuple((ev_name, "text_literal", True) for ev_name in EVENTS),
        "system": (("robot", "robot_or_tree", True), ("bindings", "any", True), ("faults", "fault_policy", True)),
        "command": (("system", "device_system", True), ("q", "angles", True)),
    }

    @staticmethod
    def ret_type(ck, fn, bound, e):
        if fn == "bind":
            if "direction" in bound:
                v = bound["direction"][0].value
                from .syntax import NumberLit, Unary
                lit = v.operand if isinstance(v, Unary) and v.op == "-" else v
                if not (isinstance(lit, NumberLit) and lit.is_int and abs(lit.value) == 1):
                    ck.diags.error("TYPE_MISMATCH", "direction is 1 or -1 (does the actuator turn the same way as "
                                   "the joint?)", bound["direction"][0].span)
                    return T.ERROR
            return T.OpaqueType("DeviceBinding")
        if fn == "fault_policy":
            for ev_name in EVENTS:
                arg = bound[ev_name][0]
                if arg.value.value not in RESPONSES[ev_name]:
                    ck.diags.error("DEVICE_FAULT_POLICY_INVALID", f"on {ev_name} the response is "
                                   + " or ".join(f'"{r}"' for r in RESPONSES[ev_name]), arg.span,
                                   notes=[f"{r}: {MEANING[r]}" for r in RESPONSES[ev_name]])
                    return T.ERROR
            return T.OpaqueType("FaultPolicy")
        if fn == "system":
            t = bound["bindings"][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "DeviceBinding"):
                ck.diags.error("TYPE_MISMATCH", "bindings must be a list of device.bind(...)", bound["bindings"][0].span)
                return T.ERROR
            return T.OpaqueType("DeviceSystem")
        return T.ResultType(T.OpaqueType("DeviceCommand"), T.TEXT)

    @staticmethod
    def call(ev, fn, e, env, owner):
        from .evaluator import ResVal, _fail

        a = ev._bind_std(device_module.SIGNATURES[fn], e, env, owner)
        try:
            if fn == "bind":
                direction = int(a["direction"].n) if "direction" in a else 1
                ratio = a["ratio"].n if "ratio" in a else 1.0
                if ratio <= 0:
                    raise DeviceError("DEVICE_BINDING_INVALID", f"{a['joint']}: the ratio must be positive",
                                      help="use direction: -1 for a transmission that reverses")
                if a["channel"].n < 0:
                    raise DeviceError("DEVICE_BINDING_INVALID", f"{a['joint']}: the channel must be 0 or more")
                return BindingVal(a["joint"], a["actuator"], int(a["channel"].n), direction, a["zero"].n, ratio,
                                  a.get("bus"))
            if fn == "fault_policy":
                return PolicyVal({k: a[k] for k in EVENTS})
            if fn == "system":
                return check_system(a["robot"], list(a["bindings"]), a["faults"])
            q = a["q"]
            q = list(q.values) if hasattr(q, "values") else list(q)
            if len(q) != len(a["system"].bindings):
                raise DeviceError("DEVICE_BINDING_INVALID", f"{len(q)} joint values for "
                                  f"{len(a['system'].bindings)} bound joints")
            ok, v = command(a["system"], q)
            return ResVal(ok, v)
        except DeviceError as err:
            raise _fail(err.code, str(err), e.span, help=err.help) from None
