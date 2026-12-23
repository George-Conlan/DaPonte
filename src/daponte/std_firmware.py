"""std.firmware: PlatformIO projects for a glove-driven arm, in @device modules (roadmap item 137).

    @device module firmware {
        import std.firmware as fw;
        export const arm = fw.arm(name: "arm", board: "esp32-s3-devkitc-1", controller: drive.artifact,
                                  mapping: teleop.map, system: devices.system, pins: [4, 5, 6, 7, 15],
                                  extra: [fw.servo("gripper", actuator: devices.mg996r, pin: 16, channel: "thumb",
                                                   scale: 1, offset: 0 deg)]);
        export const glove = fw.glove(name: "glove", board: "seeed_xiao_esp32s3", glove: teleop.hand, rate: 100 Hz,
                                      sources: [fw.imu("yaw"), fw.imu("pitch"), fw.imu("roll"), fw.analog(1), ...]);
    }

`daponte build` writes each as a PlatformIO project (`pio run` builds it with the board's own toolchain). The
arm's controller is a @control module whose Input has `target` (a record with a field per joint and servo) and
`age`, and whose Step has `command` (the same fields): the generated loop fills the target from the @teleop map
and drives each servo from its command through the device binding. Pins are checked against the board: a pin
that cannot drive a servo, or an analog pin the radio makes unusable, is an error here, not a mystery later.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units
from .firmware import ArmFirmware, FirmwareError, GloveFirmware, ServoOut, board

T.OPAQUE_MEMBERS["ArmFirmware"] = {"report": T.TEXT}
T.NAMEABLE_OPAQUE.update({"FirmwareServo", "GloveSource", "GloveImu"})
T.OPAQUE_MEMBERS["GloveFirmware"] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["BodyFirmware"] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["FlightFirmware"] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["EngineFirmware"] = {"report": T.TEXT}
T.NAMEABLE_OPAQUE.update({"EngineCrank", "EngineSensor"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "arm": (("name", "text", True), ("board", "text_literal", True), ("controller", "controller", True),
            ("mapping", "any", True), ("system", "device_system", True), ("pins", "any", False),
            ("extra", "any", False), ("disconnect", "time", False), ("bus", "any", False),
            ("outputs", "any", False), ("servo_driver", "any", False), ("link", "count", False)),
    # a PCA9685 servo driver on I2C: up to 16 PWM servos on its channels, when the board's own PWM runs out
    "pca9685": (("sda", "count", True), ("scl", "count", True), ("address", "count", False)),
    # pins for a stepper driver (step and direction, optional enable) and for a DC motor (H-bridge PWM and
    # direction, encoder A and B), matched to a device binding by its channel
    "stepper_out": (("channel", "count", True), ("step", "count", True), ("dir", "count", True),
                    ("enable", "count", False)),
    "dc_out": (("channel", "count", True), ("pwm", "count", True), ("dir", "count", True), ("a", "count", True),
               ("b", "count", True)),
    # a serial bus for Feetech servos: the UART's pins (through a half-duplex adapter) and its speed
    "bus": (("tx", "count", True), ("rx", "count", True), ("baud", "count", False),
            ("protocol", "text_literal", False), ("name", "text_literal", False)),
    # a body co-processor: joint targets from the brain over USB, the robot's servos on one bus per protocol
    "body": (("name", "text", True), ("board", "text_literal", True), ("controller", "controller", True),
             ("system", "device_system", True), ("buses", "any", False), ("disconnect", "time", False),
             ("pins", "any", False), ("outputs", "any", False), ("ik", "any", False), ("can", "any", False),
             ("estop", "any", False)),
    "servo": (("name", "text", True), ("actuator", "any", True), ("pin", "count", True),
              ("channel", "text", True), ("scale", "scalar", True), ("offset", "angle", True)),
    "glove": (("name", "text", True), ("board", "text_literal", True), ("glove", "any", True),
              ("sources", "any", True), ("rate", "frequency", True), ("samples", "count", False),
              ("imus", "any", False), ("link", "count", False)),
    "analog": (("pin", "count", True),),
    # a multirotor's flight board: an MPU-6050, ESCs, sticks from a Da Ponte radio (fw.glove firmware) by ESP-NOW
    "flight": (("name", "text", True), ("board", "text_literal", True), ("controller", "controller", True),
               ("radio", "any", True), ("sticks", "any", True), ("arm", "text_literal", True), ("escs", "any", True),
               ("imu", "any", False), ("disconnect", "time", False)),
    "stick": (("field", "text_literal", True), ("channel", "text_literal", True)),
    # a CAN bus on the ESP32's TWAI controller, through a transceiver (SN65HVD230 or similar)
    "can": (("tx", "count", True), ("rx", "count", True), ("bitrate", "count", False)),
    # a hardware emergency stop, wired normally closed: a pressed button or a cut wire both stop the robot
    "estop": (("pin", "count", True),),
    "mpu6050": (("sda", "count", True), ("scl", "count", True)),
    "imu": (("angle", "text_literal", True), ("sensor", "text_literal", False)),
    # a BNO085 on the glove: on the board's I2C (bus 0) or a second I2C on its own pins (bus 1, sda and scl)
    "bno085": (("name", "text_literal", True), ("address", "count", False), ("bus", "count", False),
               ("sda", "count", False), ("scl", "count", False)),
    # an engine's ECU (engine_fw.py): a missing-tooth crank wheel (and a cam pulse), injectors and coils per
    # cylinder (cylinder 1 first), the sensors that fill the controller's Input, the fuel pump's relay
    "engine": (("name", "text", True), ("board", "text_literal", True), ("controller", "controller", True),
               ("crank", "any", True), ("cam", "count", False), ("firing", "any", True), ("injectors", "any", True),
               ("coils", "any", True), ("sensors", "any", True), ("pump", "count", False), ("dwell", "time", False),
               ("inject_end", "angle", False)),
    "crank": (("pin", "count", True), ("teeth", "count", True), ("missing", "count", False), ("tdc", "angle", True)),
    # a sensor whose output runs v_lo..v_hi for lo..hi (MAP, TPS, a wideband controller), seen at the pin through
    # a divider (the pin's volts / the sensor's)
    "linear": (("field", "text_literal", True), ("pin", "count", True), ("v_lo", "voltage", True),
               ("v_hi", "voltage", True), ("lo", "quantity", True), ("hi", "quantity", True),
               ("divider", "scalar", False)),
    # an NTC thermistor to ground under a pull-up to 3.3 V (coolant, intake air): the beta equation from 25 degC
    "thermistor": (("field", "text_literal", True), ("pin", "count", True), ("pullup", "quantity", True),
                   ("r25", "quantity", True), ("beta", "scalar", True)),
}
IMU_ANGLES = ("yaw", "pitch", "roll", "qw", "qx", "qy", "qz")  # Z-Y-X angles, or the orientation's quaternion


def _opaque(ck, bound, name: str, kind: str, what: str) -> bool:
    arg, t = bound[name]
    if isinstance(t, T.OpaqueType) and t.kind == kind:
        return True
    ck.diags.error("TYPE_MISMATCH", f"std.firmware: '{name}' must be {what}, found {t}", arg.span)
    return False


def _list(ck, bound, name: str, kinds: tuple, what: str) -> bool:
    if name not in bound:
        return True
    arg, t = bound[name]
    if isinstance(t, T.ArrayType) and (T.is_int(t.elem) if kinds == ("Int",) else
                                       isinstance(t.elem, T.OpaqueType) and t.elem.kind in kinds):
        return True
    ck.diags.error("TYPE_MISMATCH", f"std.firmware: '{name}' must be a list of {what}, found {t}", arg.span)
    return False


def _board(ck, bound, esp32: bool = False) -> bool:
    arg, _ = bound["board"]
    key = arg.value.value
    try:
        board(key, esp32)
        return True
    except FirmwareError as err:
        ck.diags.error(err.code, str(err), arg.span, help=err.help)
        return False


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "analog":
        return T.OpaqueType("GloveSource")
    if fn in ("stepper_out", "dc_out"):
        return T.OpaqueType("FirmwareOutput")
    if fn == "stick":
        from .flight_fw import STICK_FIELDS

        if bound["field"][0].value.value not in STICK_FIELDS:
            ck.diags.error("FIRMWARE_SOURCE_INVALID", f"a stick gives one of: {', '.join(STICK_FIELDS)}",
                           bound["field"][0].span, help="the IMU gives roll, pitch, yaw and their rates; the link age")
            return T.ERROR
        return T.OpaqueType("FlightStick")
    if fn == "mpu6050":
        return T.OpaqueType("FlightImu")
    if fn == "crank":
        return T.OpaqueType("EngineCrank")
    if fn in ("linear", "thermistor"):
        return T.OpaqueType("EngineSensor")
    if fn == "engine":
        ok = all([_board(ck, bound, True), _opaque(ck, bound, "crank", "EngineCrank", "fw.crank(pin:, teeth:, tdc:)"),
                  _list(ck, bound, "firing", ("Int",), "cylinder numbers in firing order"),
                  _list(ck, bound, "injectors", ("Int",), "GPIO numbers, one per cylinder"),
                  _list(ck, bound, "coils", ("Int",), "GPIO numbers, one per cylinder"),
                  _list(ck, bound, "sensors", ("EngineSensor",), "fw.linear(...) or fw.thermistor(...)")])
        return T.OpaqueType("EngineFirmware") if ok else T.ERROR
    if fn == "pca9685":
        return T.OpaqueType("ServoDriver")
    if fn == "can":
        return T.OpaqueType("CanBus")
    if fn == "estop":
        return T.OpaqueType("EStop")
    if fn == "flight":
        ok = all([_board(ck, bound, True), _opaque(ck, bound, "radio", "Glove", "a radio's channels from tp.glove(...)"),
                  _list(ck, bound, "sticks", ("FlightStick",), "fw.stick(...)"),
                  _list(ck, bound, "escs", ("Int",), "GPIO numbers, one per motor")])
        if ok and "imu" in bound:
            ok = _opaque(ck, bound, "imu", "FlightImu", "fw.mpu6050(sda:, scl:)")
        return T.OpaqueType("FlightFirmware") if ok else T.ERROR
    if fn == "bus":
        if "protocol" in bound:
            PROTOCOLS = bus_protocols()

            arg = bound["protocol"][0]
            if arg.value.value not in PROTOCOLS:
                ck.diags.error("FIRMWARE_DRIVER_UNSUPPORTED", f"no bus protocol '{arg.value.value}' in this build",
                               arg.span, help="protocols: " + ", ".join(PROTOCOLS))
                return T.ERROR
        return T.OpaqueType("FirmwareBus")
    if fn == "body":
        ok = all([_board(ck, bound), _list(ck, bound, "buses", ("FirmwareBus",), "fw.bus(tx:, rx:, protocol:)"),
                  _list(ck, bound, "pins", ("Int",), "GPIO numbers, one per PWM channel"),
                  _list(ck, bound, "outputs", ("FirmwareOutput",), "fw.stepper_out(...) or fw.dc_out(...)"),
                  _list(ck, bound, "ik", ("IkSolver",), "ik.solver(...)")])
        return T.OpaqueType("BodyFirmware") if ok else T.ERROR
    if fn == "bno085":
        return T.OpaqueType("GloveImu")
    if fn == "imu":
        arg, _ = bound["angle"]
        if arg.value.value not in IMU_ANGLES:
            ck.diags.error("FIRMWARE_SOURCE_INVALID", f"the IMU gives {', '.join(IMU_ANGLES)}, not "
                           f"'{arg.value.value}'", arg.span)
            return T.ERROR
        return T.OpaqueType("GloveSource")
    if fn == "servo":
        return T.OpaqueType("FirmwareServo") if _opaque(ck, bound, "actuator", "Actuator", "an actuator from "
                                                         "std.driver") else T.ERROR
    if fn == "arm":
        ok = all([_board(ck, bound, True), _opaque(ck, bound, "mapping", "TeleopMap", "a map from tp.retarget(...)"),
                  _list(ck, bound, "pins", ("Int",), "GPIO numbers, one per device channel"),
                  _list(ck, bound, "extra", ("FirmwareServo",), "fw.servo(...)"),
                  _list(ck, bound, "outputs", ("FirmwareOutput",), "fw.stepper_out(...) or fw.dc_out(...)"),
                  "servo_driver" not in bound or _opaque(ck, bound, "servo_driver", "ServoDriver", "fw.pca9685(...)")])
        return T.OpaqueType("ArmFirmware") if ok else T.ERROR
    ok = all([_board(ck, bound, True), _opaque(ck, bound, "glove", "Glove", "a glove from tp.glove(...)"),
              _list(ck, bound, "sources", ("GloveSource",), "fw.analog(pin) or fw.imu(\"yaw\")")])
    return T.OpaqueType("GloveFirmware") if ok else T.ERROR


class _Servo:
    def __init__(self, name, actuator, pin, channel, scale, offset):
        self.name, self.actuator, self.pin, self.channel, self.scale, self.offset = (
            name, actuator, pin, channel, scale, offset)

    def daponte_fmt(self) -> str:
        return f"FirmwareServo({self.name} on GPIO {self.pin}, following {self.channel})"

    def daponte_key(self):
        return (self.name, self.actuator.daponte_key(), self.pin, self.channel, self.scale, self.offset)


class _Source:
    def __init__(self, kind, what):
        self.kind, self.what = kind, what

    def daponte_fmt(self) -> str:
        return f"GloveSource({self.kind} {self.what})"

    def daponte_key(self):
        return (self.kind, self.what)


class _Can:
    def __init__(self, tx, rx, bitrate):
        self.tx, self.rx, self.bitrate = tx, rx, bitrate

    def daponte_fmt(self) -> str:
        return f"CanBus(TX GPIO {self.tx}, RX GPIO {self.rx}, {self.bitrate // 1000} kbit/s)"

    def daponte_key(self):
        return ("can", self.tx, self.rx, self.bitrate)


class _Pca:
    def __init__(self, sda, scl, address):
        self.sda, self.scl, self.address = sda, scl, address

    def daponte_fmt(self) -> str:
        return f"ServoDriver(PCA9685 at 0x{self.address:02X} on SDA GPIO {self.sda}, SCL GPIO {self.scl})"

    def daponte_key(self):
        return ("pca9685", self.sda, self.scl, self.address)


class _Imu:
    def __init__(self, sda, scl):
        self.sda, self.scl = sda, scl

    def daponte_fmt(self) -> str:
        return f"FlightImu(MPU-6050 on SDA GPIO {self.sda}, SCL GPIO {self.scl})"

    def daponte_key(self):
        return ("mpu6050", self.sda, self.scl)


def _flight(ev, a, b):
    from .flight_fw import BOARD_INPUTS, FlightFirmware, records

    ctl, radio = a["controller"], a["radio"]
    if getattr(ctl, "info", None) is None:
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "the controller artifact carries no compiled tick")
    fields, motors, _, _ = records(ctl.info)
    channels = [c.name for c in radio.channels]
    sticks = list(a["sticks"])
    for f, ch in sticks:
        if ch not in channels:
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the {f} stick reads channel '{ch}', which the radio does not "
                                "have", help="channels: " + ", ".join(channels))
        if f not in fields:
            raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"a stick gives {f}, but the controller's Input has no "
                                f"field {f}", help="Input fields: " + ", ".join(fields))
    if len({f for f, _ in sticks}) != len(sticks):
        raise FirmwareError("FIRMWARE_SOURCE_INVALID", "two sticks give the same field")
    if a["arm"] not in channels:
        raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the arm switch is channel '{a['arm']}', which the radio does "
                            "not have", help="channels: " + ", ".join(channels))
    given = {f for f, _ in sticks}
    for f in fields:
        if f not in BOARD_INPUTS and f not in given:
            raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"the flight board cannot fill Input.{f}: the IMU gives "
                                "roll, pitch, yaw and their rates, the link its age, and sticks the rest",
                                help="add fw.stick(field: \"" + f + "\", channel: ...) or drop the field (no altimeter "
                                "on this board)" if f in ("altitude", "climb_rate", "target_altitude") else
                                "add fw.stick(...) for it")
    escs = [int(p.n) for p in a["escs"]]
    if len(escs) != len(motors):
        raise FirmwareError("FIRMWARE_MISMATCH", f"{len(escs)} ESC pins for the controller's {len(motors)} motors "
                            f"({', '.join(motors)})")
    imu = a.get("imu") or _Imu(*b.i2c)
    for pin, what in [(p, f"ESC for {m}") for p, m in zip(escs, motors)] + [(imu.sda, "IMU SDA"), (imu.scl, "IMU SCL")]:
        _check_pin(b, pin, what)
    allp = escs + [imu.sda, imu.scl]
    if len(set(allp)) != len(allp):
        raise FirmwareError("FIRMWARE_PIN_INVALID", "two of the ESCs and the IMU share a pin")
    disconnect = a["disconnect"].n if "disconnect" in a else 0.5
    return FlightFirmware(a["name"], b, ctl, radio, sticks, a["arm"], escs, (imu.sda, imu.scl), disconnect, ev.ck)


def _engine_part(fn: str, a: dict):
    """fw.crank, fw.linear and fw.thermistor: checked as far as they can be on their own."""
    from .engine_fw import Crank, EngineSensor

    if fn == "crank":
        teeth, missing = int(a["teeth"].n), int(a["missing"].n) if "missing" in a else 1
        if not 4 <= teeth <= 120 or not 1 <= missing <= teeth // 4:
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"a {teeth}-{missing} crank wheel: give 4 to 120 teeth with "
                                "1 to a quarter of them missing", help="36-1 and 60-2 are the usual wheels")
        return Crank(int(a["pin"].n), teeth, missing, math.degrees(a["tdc"].n))
    pin = int(a["pin"].n)
    if fn == "linear":
        v_lo, v_hi, lo, hi = a["v_lo"].n, a["v_hi"].n, a["lo"], a["hi"]
        div = a["divider"].n if "divider" in a else 1.0
        if v_hi <= v_lo or v_lo < 0:
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the {a['field']} sensor's v_lo..v_hi must rise from 0 V or "
                                "more")
        if not 0 < div <= 1:
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the {a['field']} sensor's divider is the pin's volts over "
                                f"the sensor's, between 0 and 1, not {div:g}")
        if v_hi * div > 3.3 + 1e-9:
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"the {a['field']} sensor reaches {v_hi * div:.3g} V at the pin, "
                                "more than the board's 3.3 V", help=f"add a divider: divider: {3.1 / v_hi:.2g} or less")
        if lo.dim != hi.dim:
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the {a['field']} sensor's lo and hi are in different units")
        return EngineSensor("linear", a["field"], pin, (float(v_lo), float(v_hi), float(lo.n), float(hi.n), float(div), lo.dim))
    ohm = units.dim(M=1, L=2, T=-3, I=-2)
    for k in ("pullup", "r25"):
        if a[k].dim != ohm or a[k].n <= 0:
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the {a['field']} thermistor's {k} is a resistance, e.g. "
                                "2.49 kohm")
    if a["beta"].n <= 0:
        raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the {a['field']} thermistor's beta must be positive")
    return EngineSensor("thermistor", a["field"], pin, (float(a["pullup"].n), float(a["r25"].n), float(a["beta"].n)))


def _engine(ev, a, b):
    from .engine_fw import MAX_CYLINDERS, EngineFirmware, check_records, records

    ctl = a["controller"]
    if getattr(ctl, "info", None) is None:
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "the controller artifact carries no compiled tick")
    firing = [int(x.n) for x in a["firing"]]
    n = len(firing)
    if not 1 <= n <= MAX_CYLINDERS or sorted(firing) != list(range(1, n + 1)):
        raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the firing order names each cylinder from 1 to {n} once, "
                            f"not {firing}", help=f"1 to {MAX_CYLINDERS} cylinders, e.g. [1, 3, 4, 2]")
    inj, coils = [int(x.n) for x in a["injectors"]], [int(x.n) for x in a["coils"]]
    for pins, what in ((inj, "injector"), (coils, "coil")):
        if len(pins) != n:
            raise FirmwareError("FIRMWARE_MISMATCH", f"{len(pins)} {what} pins for {n} cylinders",
                                help=f"one GPIO per cylinder, cylinder 1 first")
    crank, cam = a["crank"], int(a["cam"].n) if "cam" in a else None
    pump = int(a["pump"].n) if "pump" in a else None
    sensors = list(a["sensors"])
    outs = [(p, f"cylinder {k + 1}'s injector") for k, p in enumerate(inj)] + \
           [(p, f"cylinder {k + 1}'s coil") for k, p in enumerate(coils)] + \
           [(crank.pin, "the crank sensor")] + ([(cam, "the cam sensor")] if cam is not None else []) + \
           ([(pump, "the pump")] if pump is not None else [])
    for p, what in outs:
        _check_pin(b, p, what)
    for s in sensors:
        _check_pin(b, s.pin, f"the {s.field} sensor", analog=True)
    used = [p for p, _ in outs] + [s.pin for s in sensors]
    if len(set(used)) != len(used):
        dup = next(p for p in used if used.count(p) > 1)
        raise FirmwareError("FIRMWARE_PIN_INVALID", f"GPIO {dup} is used twice",
                            help=", ".join(w for p, w in outs if p == dup) or "two sensors")
    dwell = a["dwell"].n if "dwell" in a else 0.003
    if not 0.0005 <= dwell <= 0.01:
        raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"a dwell of {dwell * 1000:g} ms: a coil charges in 0.5 to 10 ms",
                            help="the coil's data sheet gives it; 3 ms is usual for coil-on-plug")
    inject_end = math.degrees(a["inject_end"].n) if "inject_end" in a else 360.0
    inputs, commands, _, _ = records(ctl.info)
    check_records(inputs, commands, sensors, pump)
    return EngineFirmware(a["name"], b, ctl, crank, cam, firing, inj, coils, sensors, pump, dwell, inject_end,
                          list(inputs), list(commands), ev.ck)


class _Output:
    def __init__(self, kind, channel, pins):
        self.kind, self.channel, self.pins = kind, channel, pins

    def daponte_fmt(self) -> str:
        return f"FirmwareOutput({self.kind} channel {self.channel}: " + ", ".join(
            f"{k} GPIO {v}" for k, v in self.pins.items()) + ")"

    def daponte_key(self):
        return (self.kind, self.channel, tuple(sorted(self.pins.items())))


class _Bus:
    def __init__(self, tx, rx, baud, protocol=None, name=None):
        self.tx, self.rx, self.baud, self.protocol, self.name = tx, rx, baud, protocol, name

    def daponte_fmt(self) -> str:
        return f"FirmwareBus(TX GPIO {self.tx}, RX GPIO {self.rx}, {self.baud} baud)"

    def daponte_key(self):
        return (self.tx, self.rx, self.baud, self.protocol, self.name)


def bus_protocols() -> dict:
    """Bus protocols firmware is generated for, each with its byte order (True: high byte first)."""
    from .dynamixel import PROTOCOL as DXL
    from .feetech import PROTOCOLS as FEETECH

    return {**FEETECH, DXL: False}


def bus_family(protocol: str) -> str:
    """Servos of one family can share a bus: Feetech SCS and STS can, Dynamixel and Feetech cannot."""
    return "dynamixel" if protocol == "dynamixel2" else "feetech"


def _servo_out(field_name, act, gpio, direction, zero, source="joint", scale=1.0, offset=0.0,
               ratio=1.0, pins=None) -> ServoOut:
    PROTOCOLS = bus_protocols()

    if act.driver == "stepper":
        steps_per_rad = act.steps_per_rev * act.microsteps * act.ratio / (2 * math.pi)
        speed = (act.max_speed or 2 * math.pi) * steps_per_rad
        accel = (act.accel or 4 * math.pi) * steps_per_rad
        return ServoOut(field_name, -1, 0.0, 0.0, act.lo, act.hi, direction, zero, ratio, act.rate, source, scale,
                        offset, driver="stepper", pins=dict(pins or {}), per_rad=steps_per_rad, max_speed=speed,
                        accel=accel, microsteps=int(act.microsteps))
    if act.driver == "can":
        return ServoOut(field_name, -1, 0.0, 0.0, act.lo, act.hi, direction, zero, ratio, act.rate, source, scale,
                        offset, driver="can", pins=dict(pins or {}), protocol=act.protocol,
                        gains=(getattr(act, "p_max", 0.0), getattr(act, "v_max", 0.0), getattr(act, "t_max", 0.0),
                               getattr(act, "kp", 0.0), getattr(act, "kd", 0.0)),
                        per_rad=getattr(act, "counts_per_rev", 0) / (2 * math.pi))
    if act.driver == "dc":
        counts_per_rad = act.counts_per_rev * act.ratio / (2 * math.pi)
        return ServoOut(field_name, -1, 0.0, 0.0, act.lo, act.hi, direction, zero, ratio, act.rate, source, scale,
                        offset, driver="dc", pins=dict(pins or {}), per_rad=counts_per_rad,
                        gains=(act.kp, act.ki, act.kd, act.max_duty))

    if act.driver == "bus":
        if act.protocol not in PROTOCOLS:
            raise FirmwareError("FIRMWARE_DRIVER_UNSUPPORTED", f"{act.name}: this build generates firmware for "
                                f"the bus protocols {', '.join(PROTOCOLS)}, not '{act.protocol}'",
                                help="Feetech STS servos (STS3215, STS3032) use feetech_sts; SCS servos (SCS0009) "
                                     "feetech_scs; Dynamixel X series (XL430, XM430) dynamixel2")
        if not 0 <= gpio <= 253:
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"{act.name}: bus id {gpio} is not 0..253")
        return ServoOut(field_name, -1, 0.0, 0.0, act.lo, act.hi, direction, zero, ratio, act.rate, source, scale,
                        offset, driver="bus", bus_id=gpio, big_endian=PROTOCOLS[act.protocol], protocol=act.protocol,
                        resolution=act.resolution)
    if act.driver != "pwm":
        raise FirmwareError("FIRMWARE_DRIVER_UNSUPPORTED", f"{act.name}: this build generates firmware for PWM "
                            f"servos, bus servos, steppers and DC motors, not {act.driver} actuators")
    return ServoOut(field_name, gpio, act.pulse_lo, act.pulse_hi, act.lo, act.hi, direction, zero, ratio,
                    act.rate, source, scale, offset)


def _check_pin(b, gpio: int, what: str, analog: bool = False) -> None:
    allowed = b.adc if analog else b.outputs
    if gpio not in allowed:
        kind = "an ADC1 pin (ADC2 does not work with the radio on)" if analog else "a pin that can drive an output"
        raise FirmwareError("FIRMWARE_PIN_INVALID", f"{what}: GPIO {gpio} is not {kind} on the {b.label}",
                            help="usable: " + ", ".join(str(p) for p in allowed))


def _ik(solvers: list, names: list) -> list:
    """Each IK chain's joints must be joints of the body's robot, and no joint solved twice."""
    seen = set()
    for s in solvers:
        for n in s.names:
            if n not in names:
                raise FirmwareError("FIRMWARE_MISMATCH", f"IK chain {s.chain.name} solves joint {n}, which the body's "
                                    "robot does not have", help="make the solver from the same robot as the system")
            if n in seen:
                raise FirmwareError("FIRMWARE_MISMATCH", f"joint {n} is in two IK chains")
            seen.add(n)
    return solvers


def _body(ev, a, b):
    """A body co-processor: every joint of the robot on a Feetech bus. Bindings that name a bus (`bus: "left"`) go on
    the fw.bus with that name, and one bus may then carry SCS and STS servos together; otherwise each servo goes on
    the bus of its protocol."""
    from .body_firmware import BusSpec, BodyFirmware, field_of
    PROTOCOLS = bus_protocols()

    system, ctl = a["system"], a["controller"]
    if getattr(ctl, "info", None) is None:
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "the controller artifact carries no compiled tick")
    robot = system.robot
    if hasattr(robot, "branches"):  # a kinematic tree: joints are named "<branch>.<joint>"
        joints = [(f"{br.name}.{j.name}", j) for br, j in robot.movable]
    else:
        joints = [(j.name, j) for j in robot.movable]
    buses = list(a.get("buses") or [])
    if len(buses) > b.bus_uarts:
        raise FirmwareError("FIRMWARE_PIN_INVALID", f"{len(buses)} buses, but the {b.label} has {b.bus_uarts} UART(s) "
                            "free beside the link to the brain",
                            help="a Mega has three, an ESP32 two, a Pico one, an Uno or Nano none")
    serial_of = {}
    for k, bv in enumerate(buses):
        if b.family == "esp32":
            serial_of[id(bv)] = k + 1
        elif (bv.tx, bv.rx) in b.uarts:
            serial_of[id(bv)] = b.uarts.index((bv.tx, bv.rx)) + 1
        else:
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"a bus on TX {bv.tx}, RX {bv.rx}: the {b.label}'s UARTs are on "
                                "fixed pins", help="UARTs (tx, rx): " + ", ".join(f"({t}, {r})" for t, r in b.uarts))
    pins = [p for bv in buses for p in (bv.tx, bv.rx)]
    if len(set(pins)) != len(pins):
        raise FirmwareError("FIRMWARE_PIN_INVALID", "two buses share a pin")
    for bv in buses:
        for pin, what in ((bv.tx, "bus TX"), (bv.rx, "bus RX")):
            _check_pin(b, pin, what)
    named = {bv.name: bv for bv in buses if bv.name is not None}
    if len(named) != len([bv for bv in buses if bv.name is not None]):
        raise FirmwareError("FIRMWARE_PIN_INVALID", "two buses have the same name")
    by_protocol = {}
    for bv in buses:
        if bv.protocol is not None:
            if bv.protocol in by_protocol:
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"two buses carry {bv.protocol}",
                                    help="name the buses (fw.bus(name: \"left\", ...)) and put bus: on each binding")
            by_protocol[bv.protocol] = bv
        elif bv.name is None:
            raise FirmwareError("FIRMWARE_PIN_INVALID", "each of a body's buses names its protocol or its name",
                                help='fw.bus(tx: 17, rx: 18, protocol: "feetech_sts"), or name: "left"')
    specs = {id(bv): BusSpec(bv.tx, bv.rx, bv.baud, False, [], serial_of[id(bv)]) for bv in buses}
    pins = [int(p.n) for p in a.get("pins") or []]
    outs = {(o.kind, o.channel): o for o in a.get("outputs") or []}
    local, used = [], [p for bv in buses for p in (bv.tx, bv.rx)]
    for bd in system.bindings:
        act = bd.actuator
        if act.driver == "pwm":
            if bd.channel >= len(pins):
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"{bd.joint} is on PWM channel {bd.channel}, and pins: "
                                    f"lists {len(pins)}", help="pins: [GPIO for channel 0, channel 1, ...]")
            _check_pin(b, pins[bd.channel], f"joint {bd.joint}")
            local.append(_servo_out(field_of(bd.joint), act, pins[bd.channel], bd.direction, bd.zero, ratio=bd.ratio))
            used.append(pins[bd.channel])
            continue
        if act.driver == "can":
            cb = a.get("can")
            if cb is None:
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"{bd.joint} is on a CAN drive, and the body has no CAN bus",
                                    help="can: fw.can(tx:, rx:) (through a CAN transceiver)")
            if b.family != "esp32":
                raise FirmwareError("FIRMWARE_DRIVER_UNSUPPORTED", f"CAN drives need the ESP32's TWAI controller; the "
                                    f"{b.label} has none", help="use an ESP32 board for a CAN body")
            limit = 63 if act.protocol == "odrive" else 127
            if not 1 <= bd.channel <= limit:
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"{bd.joint}: node id {bd.channel} is not 1..{limit} "
                                    f"({act.protocol})")
            local.append(_servo_out(field_of(bd.joint), act, -1, bd.direction, bd.zero, ratio=bd.ratio,
                                    pins={"node": bd.channel}))
            continue
        if act.driver in ("stepper", "dc"):
            o = outs.pop((act.driver, bd.channel), None)
            if o is None:
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"joint {bd.joint} is on {act.driver} channel {bd.channel}, "
                                    "and no output gives its pins")
            for role, gpio in o.pins.items():
                _check_pin(b, gpio, f"joint {bd.joint} ({role})")
                if role in ("a", "b") and b.interrupts is not None and gpio not in b.interrupts:
                    raise FirmwareError("FIRMWARE_PIN_INVALID", f"joint {bd.joint}'s encoder {role.upper()} is on "
                                        f"GPIO {gpio}, which has no interrupt on the {b.label}",
                                        help="interrupt pins: " + ", ".join(map(str, b.interrupts)))
                if role == "pwm" and b.pwm is not None and gpio not in b.pwm:
                    raise FirmwareError("FIRMWARE_PIN_INVALID", f"joint {bd.joint}'s motor PWM is on GPIO {gpio}, "
                                        f"which has no hardware PWM on the {b.label}",
                                        help="PWM pins: " + ", ".join(map(str, b.pwm)))
                used.append(gpio)
            local.append(_servo_out(field_of(bd.joint), act, -1, bd.direction, bd.zero, ratio=bd.ratio, pins=o.pins))
            continue
        if not buses:
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"{bd.joint}'s servo is on a serial bus, and the body has none",
                                help='buses: [fw.bus(tx:, rx:, protocol: "feetech_sts")]')
        if bd.bus is not None:
            if bd.bus not in named:
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"{bd.joint} is on bus '{bd.bus}', which no fw.bus names",
                                    help="buses: " + (", ".join(named) or "none named"))
            bv = named[bd.bus]
        elif act.protocol in by_protocol:
            bv = by_protocol[act.protocol]
        else:
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"{bd.joint}'s servo speaks {act.protocol}, and no bus carries it",
                                help=f'add fw.bus(tx:, rx:, protocol: "{act.protocol}")')
        if bv.protocol is not None and bv.protocol != act.protocol:
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"{bd.joint}'s servo speaks {act.protocol}, but its bus is "
                                f"for {bv.protocol}")
        specs[id(bv)].servos.append(_servo_out(field_of(bd.joint), act, bd.channel, bd.direction, bd.zero,
                                               ratio=bd.ratio))
    if outs:
        k, ch = next(iter(outs))
        raise FirmwareError("FIRMWARE_PIN_INVALID", f"the {k} output on channel {ch} drives no joint")
    es = a.get("estop")
    if es is not None:
        _check_pin(b, es[1], "emergency stop")
        used.append(es[1])
    cb = a.get("can")
    if cb is not None:
        _check_pin(b, cb.tx, "CAN TX")
        _check_pin(b, cb.rx, "CAN RX")
        used += [cb.tx, cb.rx]
        nodes = [s.pins["node"] for s in local if s.driver == "can"]
        if len(set(nodes)) != len(nodes):
            raise FirmwareError("FIRMWARE_PIN_INVALID", "two CAN drives have the same node id")
    if len(set(used)) != len(used):
        raise FirmwareError("FIRMWARE_PIN_INVALID", "two outputs are on the same GPIO")
    if any(s.driver == "pwm" for s in local):
        clash = [g for s in local if s.driver == "dc" for g in [s.pins["pwm"]] if g in b.servo_timer]
        if clash:
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"motor PWM on GPIO {clash[0]}: the Servo library takes that "
                                f"pin's timer on the {b.label}", help="move the motor's PWM to another PWM pin")
    for spec in specs.values():
        if len({bus_family(s.protocol) for s in spec.servos}) > 1:
            raise FirmwareError("FIRMWARE_DRIVER_UNSUPPORTED", "Dynamixel and Feetech servos on one bus: their "
                                "packets differ", help="give each family its own bus")
        ids = [s.bus_id for s in spec.servos]
        if len(set(ids)) != len(ids):
            raise FirmwareError("FIRMWARE_PIN_INVALID", "two servos on one bus have the same id",
                                help="set each servo's id with the maker's tool before assembly")
    from .firmware import _controller_records

    _, target_fields, command_fields, _ = _controller_records(ev.ck, ctl.info)
    for name, _ in joints:
        for names, what in ((target_fields, "target"), (command_fields, "command")):
            if field_of(name) not in names:
                raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"the controller's {what} has no field "
                                    f"'{field_of(name)}' for joint {name}",
                                    help="name each field after its joint, with '_' for '.'")
    state = ctl.info.initial.type
    inp = ctl.info.tick.params[1][1]
    at = dict(state.fields).get("at") if hasattr(state, "fields") else None
    target = dict(inp.fields).get("target")
    if not (at is not None and getattr(at, "decl", None) is getattr(target, "decl", 0)):
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "a body's controller keeps its joints in State.at (the same "
                            "record as Input.target), so torque can come on from where the joints are",
                            help="export record State { at: Joints; }")
    disconnect = a["disconnect"].n if "disconnect" in a else 0.5
    return BodyFirmware(a["name"], b, ctl, [n for n, _ in joints], [(j.lower.n, j.upper.n) for _, j in joints],
                        [sp for sp in specs.values() if sp.servos], disconnect, dict(system.policy.responses), ev.ck,
                        local, _ik(list(a.get("ik") or []), [n for n, _ in joints]), a.get("can"),
                        es[1] if es is not None else None)


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "analog":
            return _Source("analog", int(a["pin"].n))
        if fn == "imu":
            sensor = a.get("sensor") or "imu"
            return _Source("imu", a["angle"] if sensor == "imu" else f"{sensor}.{a['angle']}")
        if fn == "bno085":
            addr = int(a["address"].n) if "address" in a else 0x4A
            if addr not in (0x4A, 0x4B):
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"a BNO085's I2C address is 0x4A (74) or 0x4B (75, its "
                                    f"DI pad bridged), not {addr}")
            bus = int(a["bus"].n) if "bus" in a else 0
            if bus not in (0, 1):
                raise FirmwareError("FIRMWARE_PIN_INVALID", "a glove has I2C bus 0 (the board's) or 1 (a second)")
            if bus == 1 and ("sda" not in a or "scl" not in a):
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"IMU {a['name']} on bus 1 needs its sda and scl pins")
            return ("bno085", a["name"], addr, bus, int(a["sda"].n) if "sda" in a else None,
                    int(a["scl"].n) if "scl" in a else None)
        if fn == "stick":
            return (a["field"], a["channel"])
        if fn == "mpu6050":
            return _Imu(int(a["sda"].n), int(a["scl"].n))
        if fn in ("crank", "linear", "thermistor"):
            return _engine_part(fn, a)
        if fn == "pca9685":
            addr = int(a["address"].n) if "address" in a else 0x40
            if not 0x40 <= addr <= 0x7F:
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"a PCA9685's I2C address is 0x40..0x7F (64..127), not {addr}",
                                    help="0x40 (64) with no address pads bridged")
            return _Pca(int(a["sda"].n), int(a["scl"].n), addr)
        if fn == "estop":
            return ("estop", int(a["pin"].n))
        if fn == "can":
            rate = int(a["bitrate"].n) if "bitrate" in a else 1000000
            if rate not in (125000, 250000, 500000, 1000000):
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"CAN bitrate {rate}: this build sets 125k, 250k, 500k or 1M")
            return _Can(int(a["tx"].n), int(a["rx"].n), rate)
        if fn in ("stepper_out", "dc_out"):
            pins = {k: int(a[k].n) for k in ("step", "dir", "enable", "pwm", "a", "b") if k in a}
            return _Output("stepper" if fn == "stepper_out" else "dc", int(a["channel"].n), pins)
        if fn == "bus":
            return _Bus(int(a["tx"].n), int(a["rx"].n), int(a["baud"].n) if "baud" in a else 1000000,
                        a.get("protocol"), a.get("name"))
        if fn == "servo":
            return _Servo(a["name"], a["actuator"], int(a["pin"].n), a["channel"], a["scale"].n, a["offset"].n)
        b = board(a["board"], esp32=fn != "body")
        if fn == "body":
            return _body(ev, a, b)
        if fn == "flight":
            return _flight(ev, a, b)
        if fn == "engine":
            return _engine(ev, a, b)
        if fn == "glove":
            glove = a["glove"]
            sources = list(a["sources"])
            if len(sources) != len(glove.channels):
                raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"{len(sources)} sources for the glove's "
                                    f"{len(glove.channels)} channels", help="one source per channel, in order: "
                                    + ", ".join(c.name for c in glove.channels))
            pins = [s.what for s in sources if s.kind == "analog"]
            for s, c in zip(sources, glove.channels):
                if s.kind == "analog":
                    _check_pin(b, s.what, f"channel {c.name}", analog=True)
            if len(set(pins)) != len(pins):
                raise FirmwareError("FIRMWARE_PIN_INVALID", "two glove channels read the same pin")
            if any(s.kind == "imu" for s in sources) and set(b.i2c) & set(pins):
                raise FirmwareError("FIRMWARE_PIN_INVALID", f"the IMU's I2C pins (GPIO {b.i2c[0]}, {b.i2c[1]}) are "
                                    "also used as analog inputs")
            samples = int(a["samples"].n) if "samples" in a else 8
            imus = [(n, addr, bus, sda, scl) for _, n, addr, bus, sda, scl in (a.get("imus") or [])]
            if not imus and any(s.kind == "imu" for s in sources):
                imus = [("imu", 0x4A, 0, None, None)]  # one BNO085 on the board's I2C, as before
            names = [i[0] for i in imus]
            if len(set(names)) != len(names):
                raise FirmwareError("FIRMWARE_SOURCE_INVALID", "two IMUs have the same name")
            places = [(i[2], i[1]) for i in imus]
            if len(set(places)) != len(places):
                raise FirmwareError("FIRMWARE_PIN_INVALID", "two IMUs on the same bus at the same address",
                                    help="a BNO085 is at 0x4A, or 0x4B with its DI pad bridged: two per bus")
            for s, c in zip(sources, glove.channels):
                if s.kind == "imu":
                    sensor = s.what.split(".")[0] if "." in s.what else "imu"
                    if sensor not in names:
                        raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"channel {c.name} reads IMU '{sensor}', which "
                                            "the glove does not have", help="IMUs: " + ", ".join(names))
            second = [i for i in imus if i[2] == 1]
            if len({(i[3], i[4]) for i in second}) > 1:
                raise FirmwareError("FIRMWARE_PIN_INVALID", "the IMUs on bus 1 give different pins")
            for i in second:
                for pin, what in ((i[3], "SDA"), (i[4], "SCL")):
                    _check_pin(b, pin, f"IMU {i[0]}'s {what}")
                    if pin in pins or pin in b.i2c:
                        raise FirmwareError("FIRMWARE_PIN_INVALID", f"IMU {i[0]}'s {what} (GPIO {pin}) is already used")
            return GloveFirmware(a["name"], b, glove, [(s.kind, s.what) for s in sources], a["rate"].n, samples, b.i2c,
                                 imus, _link(a))
        # the arm
        system, mapping, ctl = a["system"], a["mapping"], a["controller"]
        if getattr(ctl, "info", None) is None:
            raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "the controller artifact carries no compiled tick")
        if [j.name for j in mapping.robot.movable] != [j.name for j in system.robot.movable]:
            raise FirmwareError("FIRMWARE_MISMATCH", "the teleop map and the device system are for different robots")
        for act in [bd.actuator for bd in system.bindings] + [s.actuator for s in a.get("extra") or []]:
            _servo_out("check", act, 0, 1, 0.0)  # an actuator this build cannot drive: say so before anything else
        pins = [int(p.n) for p in a.get("pins") or []]  # PWM channels only; an all-bus arm has none
        pca = a.get("servo_driver")  # with a servo driver, pins are its channels (0..15), not GPIOs
        if pca is not None:
            _check_pin(b, pca.sda, "the servo driver's SDA")
            _check_pin(b, pca.scl, "the servo driver's SCL")
            if pca.sda == pca.scl:
                raise FirmwareError("FIRMWARE_PIN_INVALID", "the servo driver's SDA and SCL are the same GPIO")
            extra_pins = [int(s.pin) for s in a.get("extra") or [] if s.actuator.driver == "pwm"]
            for ch in pins + extra_pins:
                if not 0 <= ch <= 15:
                    raise FirmwareError("FIRMWARE_PIN_INVALID", f"a PCA9685 has channels 0..15, not {ch}",
                                        help="with servo_driver:, pins: are the driver's channels")
        pwm_bindings = [bd for bd in system.bindings if bd.actuator.driver == "pwm"]
        channels = sorted(bd.channel for bd in pwm_bindings)
        if channels != list(range(len(pins))):
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"{len(pins)} pins for PWM device channels {channels}",
                                help="give one GPIO per PWM device channel, channel 0 first (a bus servo's channel "
                                     "is its bus id, and needs no pin)")
        servos = []
        outs = {(o.kind, o.channel): o for o in a.get("outputs") or []}
        for bd in sorted(system.bindings, key=lambda x: (x.actuator.driver != "pwm", x.channel)):
            if bd.actuator.driver == "pwm":
                if pca is None:
                    _check_pin(b, pins[bd.channel], f"joint {bd.joint}")
                servos.append(_servo_out(bd.joint, bd.actuator, pins[bd.channel], bd.direction, bd.zero,
                                         ratio=bd.ratio))
            elif bd.actuator.driver in ("stepper", "dc"):
                o = outs.pop((bd.actuator.driver, bd.channel), None)
                if o is None:
                    want = "fw.stepper_out(channel:, step:, dir:)" if bd.actuator.driver == "stepper" else \
                        "fw.dc_out(channel:, pwm:, dir:, a:, b:)"
                    raise FirmwareError("FIRMWARE_PIN_INVALID", f"joint {bd.joint} is on {bd.actuator.driver} channel "
                                        f"{bd.channel}, and no output gives its pins", help=f"add {want} to outputs")
                for role, gpio in o.pins.items():
                    _check_pin(b, gpio, f"joint {bd.joint} ({role})")
                servos.append(_servo_out(bd.joint, bd.actuator, -1, bd.direction, bd.zero, ratio=bd.ratio,
                                         pins=o.pins))
            else:
                servos.append(_servo_out(bd.joint, bd.actuator, bd.channel, bd.direction, bd.zero, ratio=bd.ratio))
        chans = {c.name for c in mapping.glove.channels}
        for s in a.get("extra") or []:
            if s.channel not in chans:
                raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"servo {s.name} follows '{s.channel}', which the "
                                    "glove does not have", help="channels: " + ", ".join(sorted(chans)))
            if s.actuator.driver == "pwm" and pca is None:
                _check_pin(b, s.pin, f"servo {s.name}")
            servos.append(_servo_out(s.name, s.actuator, s.pin, 1, 0.0, s.channel, s.scale, s.offset))
        if outs:
            k, ch = next(iter(outs))
            raise FirmwareError("FIRMWARE_PIN_INVALID", f"the {k} output on channel {ch} drives no joint")
        used = ([s.gpio for s in servos if s.driver == "pwm"] if pca is None else [pca.sda, pca.scl]) \
            + [g for s in servos for g in (s.pins or {}).values()]
        if len(set(used)) != len(used):
            raise FirmwareError("FIRMWARE_PIN_INVALID", "two outputs are on the same GPIO")
        if pca is not None:
            chans = [s.gpio for s in servos if s.driver == "pwm"]
            if len(set(chans)) != len(chans):
                raise FirmwareError("FIRMWARE_PIN_INVALID", "two servos are on the same servo-driver channel")
            rates = {s.rate for s in servos if s.driver == "pwm"}
            if len(rates) > 1:
                raise FirmwareError("FIRMWARE_PIN_INVALID", "the servos on a PCA9685 run at "
                                    + " and ".join(f"{r:g} Hz" for r in sorted(rates)) + ": it has one frame rate",
                                    help="give every servo on the driver the same rate (50 Hz is usual)")
        ids = [s.bus_id for s in servos if s.driver == "bus"]
        if len(set(ids)) != len(ids):
            raise FirmwareError("FIRMWARE_PIN_INVALID", "two bus servos have the same id",
                                help="set each servo's id with the maker's tool before assembly")
        bus = None
        if ids:
            if len({bus_family(s.protocol) for s in servos if s.driver == "bus"}) > 1:
                raise FirmwareError("FIRMWARE_DRIVER_UNSUPPORTED", "Dynamixel and Feetech servos on one bus: their "
                                    "packets differ", help="use one family of servo on the arm's bus")
            if len({s.big_endian for s in servos if s.driver == "bus"}) > 1:
                raise FirmwareError("FIRMWARE_DRIVER_UNSUPPORTED", "SCS and STS servos on one bus: they store "
                                    "positions in opposite byte orders", help="put each protocol on its own bus")
            bv = a.get("bus")
            if bv is None:
                raise FirmwareError("FIRMWARE_PIN_INVALID", "bus servos need a serial bus",
                                    help="add bus: fw.bus(tx: 17, rx: 18) (through a half-duplex adapter)")
            for pin, what in ((bv.tx, "bus TX"), (bv.rx, "bus RX")):
                _check_pin(b, pin, what)
            if bv.tx in used or bv.rx in used:
                raise FirmwareError("FIRMWARE_PIN_INVALID", "a bus pin is also a PWM servo's pin")
            bus = (bv.tx, bv.rx, bv.baud)
        # the controller must name every joint and servo it drives (checked now, not when the project is written)
        from .firmware import _controller_records

        _, target_fields, command_fields, _ = _controller_records(ev.ck, ctl.info)
        for s in servos:
            for names, what in ((target_fields, "target"), (command_fields, "command")):
                if s.field not in names:
                    raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"the controller's {what} has no field "
                                        f"'{s.field}' for the {s.field} servo", help=f"{what}: " + ", ".join(names))
        disconnect = a["disconnect"].n if "disconnect" in a else 0.5
        return ArmFirmware(a["name"], b, ctl, mapping, servos, disconnect, dict(system.policy.responses), ev.ck,
                           bus, (pca.sda, pca.scl, pca.address) if pca is not None else None, _link(a))
    except FirmwareError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None


def _link(a) -> int:
    """The glove link number (link:, 0 to 255; 0 when not given): a sleeve's packets carry it, its arm takes only those."""
    k = int(round(getattr(a.get("link"), "n", a.get("link") or 0)))
    if not 0 <= k <= 255:
        raise FirmwareError("FIRMWARE_LINK_INVALID", f"a glove link is a number from 0 to 255, not {k}")
    return k


__all__ = ["SIGNATURES", "ret_type", "call", "units"]
