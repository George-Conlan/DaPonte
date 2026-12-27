"""Firmware generation (roadmap item 137; spec 11.2, 11.6): PlatformIO projects for an arm and its glove.

The robot's behaviour stays in Da Ponte: the per-joint motion is a @control module compiled to C++ (cpp.py), and
the glove-to-arm mapping is the @teleop retarget map, generated here as C++ with the same rules as
`tp.rehearse` (calibration, clutch, joint limits, keep-out zones, the infeasible-target policy). What this
module adds is the board glue: the radio link, sensor reads, the fixed-rate loop, servo pulses from the device
bindings, and the fault responses the device system names.

Boards are the ESP32 family on the Arduino framework (PlatformIO platform `espressif32`, pinned), linked by
ESP-NOW: one packet per glove sample, about a millisecond on air, no pairing stack. A board, pin or sensor this
module does not know is an error at check time, never a guess in generated code.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .reserved import safe_name

PLATFORM = "espressif32@6.9.0"  # Arduino-ESP32 2.0.17: ledcSetup/ledcAttachPin, esp_now callbacks with a MAC
RP2040_PLATFORM = "raspberrypi@1.17.0"  # the Arduino mbed core for the RP2040
AVR_PLATFORM = "atmelavr@5.1.0"
PACKET_MAGIC = 0x5647  # "VG"
PACKET_VERSION = 2  # 2: the link number, so two arms and their sleeves share the air


@dataclass(frozen=True)
class Board:
    key: str  # the name used in Da Ponte source
    pio: str  # PlatformIO board id
    label: str
    adc: tuple  # GPIOs on ADC1 (usable with the radio on)
    outputs: tuple  # GPIOs safe to drive (not strapping, flash, PSRAM or USB pins)
    i2c: tuple  # default (SDA, SCL)
    pins: dict = field(default_factory=dict)  # silkscreen names -> GPIO, for messages
    family: str = "esp32"  # esp32, rp2040 or avr: what the generated code may call
    platform: str = PLATFORM  # the pinned PlatformIO platform
    uarts: tuple = ()  # hardware UARTs free for servo buses, as fixed (tx, rx) pins; () on the ESP32: any two pins
    interrupts: tuple = None  # pins that can take an interrupt (encoders); None: every output
    pwm: tuple = None  # pins with hardware PWM (DC motor drivers); None: every output
    servo_timer: tuple = ()  # pins whose PWM the Servo library takes over when PWM servos are used
    link_baud: int = 921600  # the USB link to the brain (an AVR's USB-serial chip is slower than native USB)

    @property
    def bus_uarts(self) -> int:
        return 2 if self.family == "esp32" else len(self.uarts)


BOARDS = {
    "esp32-s3-devkitc-1": Board(
        "esp32-s3-devkitc-1", "esp32-s3-devkitc-1", "Espressif ESP32-S3-DevKitC-1",
        adc=tuple(range(1, 11)), outputs=tuple(range(1, 19)) + (21, 38, 39, 40, 41, 42, 47, 48), i2c=(8, 9)),
    "seeed_xiao_esp32s3": Board(
        "seeed_xiao_esp32s3", "seeed_xiao_esp32s3", "Seeed XIAO ESP32-S3",
        adc=(1, 2, 3, 4, 5, 6, 7, 8, 9), outputs=(1, 2, 3, 4, 5, 6, 7, 8, 9, 43, 44), i2c=(5, 6),
        pins={"D0": 1, "D1": 2, "D2": 3, "D3": 4, "D4": 5, "D5": 6, "D6": 43, "D7": 44, "D8": 7, "D9": 8, "D10": 9}),
    # Raspberry Pi Pico on the Arduino mbed core: Serial1 is UART0 on GP0/GP1; GP23-25 are the board's own
    "pico": Board(
        "pico", "pico", "Raspberry Pi Pico (RP2040)", adc=(26, 27, 28), outputs=tuple(range(0, 23)) + (26, 27, 28),
        i2c=(4, 5), family="rp2040", platform=RP2040_PLATFORM, uarts=((0, 1),),
        pins={f"GP{n}": n for n in tuple(range(0, 23)) + (26, 27, 28)}),
    # AVR boards: pins 0 and 1 are the USB serial link; A0..A5 are 14..19 (Uno, Nano) or A0..A15 54..69 (Mega)
    "uno": Board(
        "uno", "uno", "Arduino Uno (ATmega328P)", adc=tuple(range(14, 20)), outputs=tuple(range(2, 20)), i2c=(18, 19),
        family="avr", platform=AVR_PLATFORM, interrupts=(2, 3), pwm=(3, 5, 6, 9, 10, 11), servo_timer=(9, 10),
        link_baud=115200, pins={**{f"D{n}": n for n in range(2, 14)}, **{f"A{n}": 14 + n for n in range(6)}}),
    "nano": Board(
        "nano", "nanoatmega328", "Arduino Nano (ATmega328P)", adc=tuple(range(14, 22)), outputs=tuple(range(2, 20)),
        i2c=(18, 19), family="avr", platform=AVR_PLATFORM, interrupts=(2, 3), pwm=(3, 5, 6, 9, 10, 11),
        servo_timer=(9, 10), link_baud=115200,
        pins={**{f"D{n}": n for n in range(2, 14)}, **{f"A{n}": 14 + n for n in range(8)}}),
    "mega": Board(
        "mega", "megaatmega2560", "Arduino Mega 2560", adc=tuple(range(54, 70)), outputs=tuple(range(2, 70)),
        i2c=(20, 21), family="avr", platform=AVR_PLATFORM, uarts=((18, 19), (16, 17), (14, 15)),
        interrupts=(2, 3, 18, 19, 20, 21), pwm=tuple(range(2, 14)) + (44, 45, 46), servo_timer=(44, 45, 46),
        link_baud=115200, pins={**{f"D{n}": n for n in range(2, 54)}, **{f"A{n}": 54 + n for n in range(16)}}),
}


class FirmwareError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


def board(key: str, esp32: bool = False) -> Board:
    if key not in BOARDS:
        raise FirmwareError("FIRMWARE_BOARD_UNKNOWN", f"no firmware support for board '{key}' in this build",
                            help="boards: " + ", ".join(sorted(BOARDS)))
    b = BOARDS[key]
    if esp32 and b.family != "esp32":
        raise FirmwareError("FIRMWARE_BOARD_UNKNOWN", f"the {b.label} has no radio: arm and glove firmware talk by "
                            "ESP-NOW, so they need an ESP32 board",
                            help="boards: " + ", ".join(sorted(k for k, v in BOARDS.items() if v.family == "esp32"))
                            + f"; a {b.label} can be a body board (fw.body)")
    return b


# ------------------------------------------------------------------ values


@dataclass
class ServoOut:
    """One servo output: which controller field drives it, and the binding that turns an angle into a PWM pulse or,
    for a serial-bus servo, a position in ticks."""

    field: str  # name in the controller's command record
    gpio: int
    pulse_lo: float  # us
    pulse_hi: float  # us
    act_lo: float  # rad: the actuator's range
    act_hi: float
    direction: int
    zero: float  # rad
    ratio: float  # actuator turns per joint turn (device.bind ratio)
    rate: float  # Hz (the PWM frame rate)
    source: str = "joint"  # "joint" (from the retargeted target) or a glove channel name
    scale: float = 1.0
    offset: float = 0.0
    driver: str = "pwm"  # "pwm" or "bus"
    bus_id: int = 0  # a bus servo's ID
    big_endian: bool = False  # a bus servo's protocol: SCS (True) or STS (False)
    protocol: str = ""  # a bus servo's protocol by name (feetech_sts, feetech_scs, dynamixel2)
    resolution: int = 0  # a bus servo's ticks over its range
    pins: dict = None  # a stepper's or DC motor's GPIOs by role (a CAN drive: its node id)
    per_rad: float = 0.0  # steps or encoder counts per radian of the actuator's output
    max_speed: float = 0.0  # a stepper's steps per second
    accel: float = 0.0  # a stepper's steps per second squared
    gains: tuple = ()  # a DC motor's (kp, ki, kd, max_duty)
    microsteps: int = 0  # a stepper's microsteps per full step (its driver's MS pins are set to match)


@dataclass
class ArmFirmware:
    name: str
    board: Board
    controller: object  # std_control.ControllerVal (with .info)
    mapping: object  # std_teleop.MapVal
    servos: list  # [ServoOut]
    disconnect_s: float
    policy: dict  # event -> response, from the device system
    ck: object = None  # the checker, to compile the controller (not part of the value's identity)
    bus: tuple | None = None  # (tx, rx, baud) of the serial bus, when any servo is on one
    servo_driver: tuple | None = None  # (sda, scl, address) of a PCA9685: the PWM servos are on its channels
    link: int = 0  # the glove link it listens to: only packets carrying this number

    def daponte_fmt(self) -> str:
        return (f"ArmFirmware({self.name}: {self.board.label}, controller {self.controller.module}, "
                f"{len(self.servos)} servos, ESP-NOW from the glove)")

    def daponte_key(self):
        return ("arm", self.name, self.board.key, self.controller.revision, self.mapping.daponte_key(),
                tuple(sorted(vars(s).items()) for s in self.servos), self.disconnect_s, self.bus, self.servo_driver,
                tuple(sorted(self.policy.items())))


@dataclass
class GloveFirmware:
    name: str
    board: Board
    glove: object  # std_teleop.GloveVal
    sources: list  # per glove channel: ("analog", gpio) or ("imu", "yaw" | "pitch" | "roll")
    rate: float
    samples: int  # ADC readings averaged per sample
    i2c: tuple
    imus: list = None  # [(name, address, bus, sda, scl)]: the BNO085s (bus 0 is the board's I2C)
    link: int = 0  # the number its packets carry: the arm it drives

    def daponte_fmt(self) -> str:
        return (f"GloveFirmware({self.name}: {self.board.label}, {len(self.sources)} channels at {self.rate:g} Hz, "
                "ESP-NOW broadcast)")

    def daponte_key(self):
        return ("glove", self.name, self.board.key, self.glove.daponte_key(), tuple(self.sources), self.rate,
                self.samples, self.i2c)


# ------------------------------------------------------------------ shared text


def platformio_ini(env: str, b: Board, libs: list[str]) -> str:
    lines = ["; Generated by Da Ponte. Edit the .dp source, not this file.", f"[env:{env}]", f"platform = {b.platform}",
             f"board = {b.pio}", "framework = arduino", "monitor_speed = 115200",
             "build_flags = -DDAPONTE_FAULT_HANDLER=daponte_fault -Wall"]
    if libs:
        lines.append("lib_deps =")
        lines += [f"    {lib}" for lib in libs]
    return "\n".join(lines) + "\n"


PACKET = """// The glove's packet: one per sample, little-endian, no padding.
struct __attribute__((packed)) GlovePacket {
    uint16_t magic;     // 0x5647, "VG"
    uint8_t version;    // 2
    uint8_t count;      // channels that follow
    uint8_t link;       // which arm the glove drives (fw.glove / fw.arm link:); an arm ignores any other
    uint32_t seq;       // sample number
    int16_t raw[%(n)d];      // in the glove's channel order: %(names)s
};
static const uint16_t PACKET_MAGIC = 0x5647;
static const uint8_t PACKET_VERSION = 2;
static const uint8_t CHANNELS = %(n)d;
"""


def packet_header(glove) -> str:
    names = ", ".join(c.name for c in glove.channels)
    return "#pragma once\n#include <stdint.h>\n" + PACKET % {"n": len(glove.channels), "names": names}


# ------------------------------------------------------------------ the retarget map, as C++


def _fk_lines(robot) -> list[str]:
    """C++ that sets tip[3] (m, base frame) from q[] (rad) for a serial chain: the same as std_mechanics.fk_float."""
    out = ["    double p[3] = {0, 0, 0};", "    double R[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};"]
    k = 0
    for j in robot.joints:
        o = [c.n for c in j.offset]
        out.append(f"    // {j.kind} {j.name}")
        out.append(f"    move(p, R, {o[0]!r}, {o[1]!r}, {o[2]!r});")
        if j.kind == "revolute":
            out.append(f"    turn(R, '{j.axis}', q[{k}]);")
        if j.kind != "fixed":
            k += 1
    t = [c.n for c in robot.tool]
    out.append(f"    move(p, R, {t[0]!r}, {t[1]!r}, {t[2]!r});")
    out.append("    tip[0] = p[0]; tip[1] = p[1]; tip[2] = p[2];")
    return out


def retarget_header(m) -> str:
    """The teleop map as C++: raw glove counts in, joint targets out, with tp.rehearse's rules."""
    chans = {c.name: i for i, c in enumerate(m.glove.channels)}
    joints = m.robot.movable
    n, nj = len(m.glove.channels), len(joints)
    lines = [
        "// daponte_retarget.hpp: the glove-to-arm mapping, generated by Da Ponte from the @teleop retarget map.",
        f"// Glove '{m.glove.name}', calibration '{m.glove.calibration}'. Policy for infeasible targets: {m.policy}.",
        "#pragma once", "#include <math.h>", "", "namespace daponte_teleop {",
        f"static const int CHANNELS = {n};", f"static const int JOINTS = {nj};",
        "enum Status { SENT, PROJECTED, HELD, REJECTED, INVALID, DISENGAGED };",
        'static const char* const STATUS[] = {"sent", "projected", "held", "rejected", "invalid", "disengaged"};',
        "", "// per channel: raw at two calibration points, the values there, and the valid raw range",
        "struct Channel { double raw_lo, raw_hi, v_lo, v_hi, valid_lo, valid_hi; };",
        "static const Channel CH[CHANNELS] = {"]
    for c in m.glove.channels:
        lines.append(f"    {{{float(c.raw_lo)!r}, {float(c.raw_hi)!r}, {float(c.v_lo)!r}, {float(c.v_hi)!r}, {float(c.valid_lo)!r}, {float(c.valid_hi)!r}}},"
                     f"  // {c.name}")
    lines.append("};")
    imus = next((f.imu[0] for f in m.follows if f.imu is not None), None)
    lines.append("// per joint: the channel it follows (-1: fixed; -2 - k: the k-th angle of the arm from its IMUs), "
                 "scale, offset or fixed value, and its limits")
    lines.append("struct Follow { int channel; double scale, offset, lower, upper; };")
    lines.append("static const Follow J[JOINTS] = {")
    for f, j in zip(m.follows, joints):
        ch = -1 if f.fixed is not None else (-2 - f.imu[1] if f.imu is not None else chans[f.channel])
        off = f.fixed if f.fixed is not None else f.offset
        lines.append(f"    {{{ch}, {float(f.scale) if f.fixed is None else 0.0!r}, {float(off)!r}, {float(j.lower.n)!r}, {float(j.upper.n)!r}}},"
                     f"  // {j.name}")
    lines.append("};")
    lines.append(f"static const int CLUTCH = {chans[m.clutch]};  // {m.clutch}")
    if imus is not None:
        q = {s: [chans[f"{s}_{c}"] for c in ("qw", "qx", "qy", "qz")] for s in (imus.upper, imus.forearm, imus.hand)}
        lines += ["// the arm from three IMUs: each one's quaternion channels (upper arm, forearm, hand)",
                  "static const int IMU_CH[3][4] = {" + ", ".join("{" + ", ".join(str(i) for i in q[s]) + "}"
                                                              for s in (imus.upper, imus.forearm, imus.hand)) + "};"]
    lines.append("// keep-out boxes in the base frame: centre and half sizes (m), margin included")
    lines.append(f"static const int ZONES = {len(m.keepouts)};")
    if m.keepouts:
        lines.append("static const double ZONE[ZONES][6] = {")
        for z in m.keepouts:
            lines.append(f"    {{{', '.join(repr(v) for v in list(z.center) + list(z.half))}}},  // {z.label}")
        lines.append("};")
    else:
        lines.append("static const double ZONE[1][6] = {{0, 0, 0, -1, -1, -1}};")
    lines += [
        "", "inline void move(double p[3], double R[3][3], double x, double y, double z) {",
        "    for (int i = 0; i < 3; i++) p[i] += R[i][0] * x + R[i][1] * y + R[i][2] * z;", "}",
        "inline void turn(double R[3][3], char axis, double a) {",
        "    double c = cos(a), s = sin(a), M[3][3];",
        "    if (axis == 'x') { double T[3][3] = {{1, 0, 0}, {0, c, -s}, {0, s, c}}; for (int i = 0; i < 9; i++) "
        "M[i / 3][i % 3] = T[i / 3][i % 3]; }",
        "    else if (axis == 'y') { double T[3][3] = {{c, 0, s}, {0, 1, 0}, {-s, 0, c}}; for (int i = 0; i < 9; i++) "
        "M[i / 3][i % 3] = T[i / 3][i % 3]; }",
        "    else { double T[3][3] = {{c, -s, 0}, {s, c, 0}, {0, 0, 1}}; for (int i = 0; i < 9; i++) "
        "M[i / 3][i % 3] = T[i / 3][i % 3]; }",
        "    double N[3][3];",
        "    for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) "
        "N[i][j] = R[i][0] * M[0][j] + R[i][1] * M[1][j] + R[i][2] * M[2][j];",
        "    for (int i = 0; i < 9; i++) R[i / 3][i % 3] = N[i / 3][i % 3];", "}",
        "inline void tool_point(const double q[JOINTS], double tip[3]) {"]
    if imus is not None:
        lines[-1:-1] = [
            "// quaternions (w, x, y, z): product, inverse, rotation matrix (as tp.arm_imus on the host)",
            "inline void qmul(const double a[4], const double b[4], double r[4]) {",
            "    r[0] = a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3];",
            "    r[1] = a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2];",
            "    r[2] = a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1];",
            "    r[3] = a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0];", "}",
            "inline void qinv(const double a[4], double r[4]) { r[0] = a[0]; r[1] = -a[1]; r[2] = -a[2]; r[3] = -a[3]; }",
            "inline void qmat(const double q[4], double m[3][3]) {",
            "    double w = q[0], x = q[1], y = q[2], z = q[3];",
            "    m[0][0] = 1 - 2 * (y * y + z * z); m[0][1] = 2 * (x * y - w * z); m[0][2] = 2 * (x * z + w * y);",
            "    m[1][0] = 2 * (x * y + w * z); m[1][1] = 1 - 2 * (x * x + z * z); m[1][2] = 2 * (y * z - w * x);",
            "    m[2][0] = 2 * (x * z - w * y); m[2][1] = 2 * (y * z + w * x); m[2][2] = 1 - 2 * (x * x + y * y);", "}",
            "inline double clamp1(double v) { return v > 1 ? 1 : (v < -1 ? -1 : v); }",
            "// the seven joint angles from the three IMUs' turns since calibration",
            "inline void arm_angles(const double q[3][4], const double cal[3][4], double out[7]) {",
            "    double ci[4], U[4], F[4], H[4], Ui[4], Fi[4], E[4], W[4], u[3][3], e[3][3], w[3][3];",
            "    qinv(cal[0], ci); qmul(ci, q[0], U);", "    qinv(cal[1], ci); qmul(ci, q[1], F);",
            "    qinv(cal[2], ci); qmul(ci, q[2], H);",
            "    qinv(U, Ui); qmul(Ui, F, E);", "    qinv(F, Fi); qmul(Fi, H, W);",
            "    qmat(U, u); qmat(E, e); qmat(W, w);",
            "    out[0] = atan2(u[1][0], u[0][0]); out[1] = -asin(clamp1(u[2][0])); out[2] = atan2(u[2][1], u[2][2]);",
            "    out[3] = -asin(clamp1(e[2][0])); out[4] = atan2(e[2][1], e[2][2]);",
            "    out[5] = atan2(-w[2][0], w[0][0]); out[6] = asin(clamp1(w[1][0]));", "}"]
    lines += _fk_lines(m.robot)
    lines += [
        "}", "inline bool in_zone(const double tip[3]) {",
        "    for (int z = 0; z < ZONES; z++) {", "        bool inside = true;",
        "        for (int i = 0; i < 3; i++) if (fabs(tip[i] - ZONE[z][i]) > ZONE[z][3 + i]) inside = false;",
        "        if (inside) return true;", "    }", "    return false;", "}",
        "", "// The mapping's memory: the last target sent and whether 'reject' has latched.",
        "struct Retarget {", "    double last[JOINTS] = {0};", "    bool have_last = false;", "    bool latched = false;",
        "    double value[CHANNELS] = {0};"] + ([
        "    double cal[3][4] = {{1, 0, 0, 0}, {1, 0, 0, 0}, {1, 0, 0, 0}};  // the IMUs at calibration",
        "    bool calibrated = false;"] if imus is not None else []) + [
        "    // One glove frame in; returns its status and leaves the target to send in `last` (when have_last).",
        "    Status step(const int16_t raw[CHANNELS]) {",
        "        for (int c = 0; c < CHANNELS; c++) {",
        "            double lo = CH[c].valid_lo, hi = CH[c].valid_hi;",
        "            if (raw[c] < lo || raw[c] > hi) return INVALID;", "        }",
        "        for (int c = 0; c < CHANNELS; c++)",
        "            value[c] = CH[c].v_lo + (raw[c] - CH[c].raw_lo) / (CH[c].raw_hi - CH[c].raw_lo) "
        "* (CH[c].v_hi - CH[c].v_lo);",
        "        if (value[CLUTCH] < 0.5) { latched = false;" + (" calibrated = false;" if imus is not None else "")
        + " return DISENGAGED; }"] + ([
        "        double qs[3][4], arm[7];",
        "        for (int s = 0; s < 3; s++) {", "            double n = 0;",
        "            for (int c = 0; c < 4; c++) { qs[s][c] = value[IMU_CH[s][c]]; n += qs[s][c] * qs[s][c]; }",
        "            n = sqrt(n); if (n < 1e-9) n = 1;", "            for (int c = 0; c < 4; c++) qs[s][c] /= n;",
        "        }"] + ([
        "        // a left arm: each IMU reflected across the body's middle (tp.arm_imus side: \"left\")",
        "        for (int s = 0; s < 3; s++) { qs[s][1] = -qs[s][1]; qs[s][3] = -qs[s][3]; }"]
        if getattr(imus, "side", "right") == "left" else []) + [
        "        // engaging the clutch calibrates: the arm held straight out, palm down",
        "        if (!calibrated) { for (int s = 0; s < 3; s++) for (int c = 0; c < 4; c++) cal[s][c] = qs[s][c]; "
        "calibrated = true; }",
        "        arm_angles(qs, cal, arm);"] if imus is not None else []) + [
        "        if (latched) return REJECTED;", f"        double q[JOINTS];",
        "        bool outside = false;", "        for (int j = 0; j < JOINTS; j++) {",
        ("            q[j] = J[j].channel == -1 ? J[j].offset : (J[j].channel < -1 ? J[j].scale * arm[-2 - J[j].channel] "
         "+ J[j].offset : J[j].scale * value[J[j].channel] + J[j].offset);" if imus is not None else
         "            q[j] = J[j].channel < 0 ? J[j].offset : J[j].scale * value[J[j].channel] + J[j].offset;"),
        "            if (q[j] < J[j].lower || q[j] > J[j].upper) outside = true;", "        }",
        "        double tip[3];", "        bool zone = false;",
        "        if (!outside) { tool_point(q, tip); zone = in_zone(tip); }",
        "        if (!outside && !zone) { for (int j = 0; j < JOINTS; j++) last[j] = q[j]; have_last = true; "
        "return SENT; }"]
    if m.policy == "clamp":
        lines += [
            "        if (!zone) {", "            double q2[JOINTS];",
            "            for (int j = 0; j < JOINTS; j++) q2[j] = q[j] < J[j].lower ? J[j].lower : "
            "(q[j] > J[j].upper ? J[j].upper : q[j]);",
            "            tool_point(q2, tip);",
            "            if (!in_zone(tip)) { for (int j = 0; j < JOINTS; j++) last[j] = q2[j]; have_last = true; "
            "return PROJECTED; }", "        }"]
    if m.policy == "reject":
        lines.append("        latched = true;")
        lines.append("        return REJECTED;")
    else:
        lines.append("        return HELD;")
    lines += ["    }", "};", "}  // namespace daponte_teleop", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ the arm's main.cpp


def _controller_records(ck, info) -> tuple[str, list[str], list[str], str]:
    """(controller struct, the input target record's fields, the step command record's fields, input C++ type)."""
    from . import typesys as T
    from .cpp import cname

    inp = info.tick.params[1][1]
    step = info.tick.ret
    target = dict(inp.fields).get("target")
    command = dict(step.fields).get("command")
    if not (isinstance(target, T.RecordType) and isinstance(command, T.RecordType) and "age" in dict(inp.fields)):
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE",
                            f"controller {info.module} must take Input {{ target: <a record of joint angles>; age: Time }} "
                            "and return Step { state; command: <a record of joint angles>; ... }",
                            help="name each field of target and command after the joint or servo it drives")
    return (f"{info.module}_controller", [n for n, _ in target.fields], [n for n, _ in command.fields],
            cname(inp.decl.qualified))


def arm_main(fw: ArmFirmware, target_fields: list[str], command_fields: list[str], ctl: str, header: str,
             input_type: str) -> str:
    m = fw.mapping
    joints = [j.name for j in m.robot.movable]
    chans = {c.name: i for i, c in enumerate(m.glove.channels)}
    pwm = [s for s in fw.servos if s.driver == "pwm"]
    bus = [s for s in fw.servos if s.driver == "bus"]
    steppers = [s for s in fw.servos if s.driver == "stepper"]
    dcs = [s for s in fw.servos if s.driver == "dc"]
    n_servo = len(pwm)
    stop_on = {e for e, r in fw.policy.items() if r == "stop"}
    L = [
        "// main.cpp: the arm's firmware, generated by Da Ponte. Edit the .dp source, not this file.",
        f"// Board: {fw.board.label}. Controller: {fw.controller.module} rev {fw.controller.revision} at "
        f"{fw.controller.rate:g} Hz (declared; measure it on the board).",
        "// Glove frames arrive by ESP-NOW; the @teleop map turns them into joint targets; the controller moves the",
        "// commands toward them; each command becomes a servo pulse through its device binding.",
        "#include <Arduino.h>", "#include <WiFi.h>", "#include <esp_now.h>", "#include <string.h>",
        '#include "daponte_runtime.hpp"', f'#include "{header}"', '#include "daponte_retarget.hpp"',
        '#include "glove_packet.hpp"'] + ([f'#include "{_bus_header(bus)}"'] if bus else []) + \
        (["#include <AccelStepper.h>"] if steppers else []) + (["#include <ESP32Encoder.h>"] if dcs else []) + \
        (["#include <Wire.h>", "#include <Adafruit_PWMServoDriver.h>"] if fw.servo_driver else []) + [
        "", "using namespace daponte_gen;", "",
        "// ---- faults: generated code calls this on an impossible situation (spec 11.4: stop the motors)",
        "static volatile bool faulted = false;",
        'void daponte_fault(const char* what) { faulted = true; Serial.printf("fault: %s\\n", what); }', "",
        ("// ---- PWM servo outputs (on the PCA9685's channels), one per binding" if fw.servo_driver
         else "// ---- PWM servo outputs (LEDC), one per binding"),
        f"static const int SERVOS = {n_servo};",
        "struct Servo { int gpio; double pulse_lo, pulse_hi, act_lo, act_hi; int direction; double ratio, zero, rate; };",
        f"static const Servo OUT[{max(n_servo, 1)}] = {{"]
    if not pwm:
        L.append("    {0, 0, 0, 0, 1, 1, 1, 0, 50},  // none: no PWM servos")
    for s in pwm:
        L.append(f"    {{{s.gpio}, {s.pulse_lo!r}, {s.pulse_hi!r}, {s.act_lo!r}, {s.act_hi!r}, {s.direction}, "
                 f"{float(s.ratio)!r}, {float(s.zero)!r}, {s.rate!r}}},  // {s.field}")
    if fw.servo_driver:
        sda, scl, addr = fw.servo_driver
        L += ["};", f"static Adafruit_PWMServoDriver PCA(0x{addr:02X});",
              "static void servo_off(int i) { PCA.setPWM(OUT[i].gpio, 0, 4096); }  // fully off: the servo goes limp"]
        write = "    PCA.writeMicroseconds(s.gpio, (uint16_t)us);"
    else:
        L += ["};", "static const int PWM_BITS = 14;",
              "static void servo_off(int i) { ledcWrite(i, 0); }  // no pulse: the servo goes limp"]
        write = "    ledcWrite(i, (uint32_t)(us * 1e-6 * s.rate * ((1 << PWM_BITS) - 1)));"
    L += [
        "static void servo_to(int i, double joint_angle) {",
        "    const Servo& s = OUT[i];",
        "    double a = s.direction * s.ratio * joint_angle + s.zero;  // the actuator's angle (device binding)",
        "    if (a < s.act_lo) a = s.act_lo;", "    if (a > s.act_hi) a = s.act_hi;",
        "    double us = s.pulse_lo + (a - s.act_lo) / (s.act_hi - s.act_lo) * (s.pulse_hi - s.pulse_lo);",
        write, "}",
        "static void bus_off();", "static void motors_off();",
        "static void outputs_off() { for (int i = 0; i < SERVOS; i++) servo_off(i); bus_off(); motors_off(); }",
        ""] + _bus_section(fw, bus, stop_on) + _motor_section(steppers, dcs, n_servo, fw.controller.rate) + [
        "// ---- the glove link", "static portMUX_TYPE link_lock = portMUX_INITIALIZER_UNLOCKED;",
        "static GlovePacket latest;", "static volatile uint32_t received_us = 0;",
        "static volatile bool have_packet = false;", "static volatile uint32_t bad_packets = 0;",
        "static void on_receive(const uint8_t* mac, const uint8_t* data, int len) {",
        "    (void)mac;",
        "    GlovePacket p;",
        "    if (len != (int)sizeof(GlovePacket)) { bad_packets++; return; }",
        "    memcpy(&p, data, sizeof p);",
        "    if (p.magic != PACKET_MAGIC || p.version != PACKET_VERSION || p.count != CHANNELS) { bad_packets++; return; }",
        f"    if (p.link != {getattr(fw, 'link', 0)}) return;  // another arm's glove",
        "    portENTER_CRITICAL(&link_lock);", "    latest = p;", "    received_us = micros();",
        "    have_packet = true;", "    portEXIT_CRITICAL(&link_lock);", "}", "",
        "// ---- state", f"static {ctl} controller;", "static daponte_teleop::Retarget retarget;",
        "static bool running = false;  // outputs on", "static uint32_t next_tick_us = 0;",
        f"static const uint32_t PERIOD_US = {round(1e6 / fw.controller.rate)};",
        f"static const double DISCONNECT_S = {fw.disconnect_s!r};", "",
        "void setup() {", "    Serial.begin(115200);", "    WiFi.mode(WIFI_STA);",
        "    if (esp_now_init() != ESP_OK) { daponte_fault(\"ESP-NOW did not start\"); }",
        "    esp_now_register_recv_cb(on_receive);",
        ] + ([f"    Wire.begin({fw.servo_driver[0]}, {fw.servo_driver[1]});", "    PCA.begin();",
              "    PCA.setOscillatorFrequency(25000000);  // the PCA9685's internal clock (trim it on the bench)",
              f"    PCA.setPWMFreq({pwm[0].rate if pwm else 50:g});",
              "    for (int i = 0; i < SERVOS; i++) servo_off(i);"] if fw.servo_driver else [
        "    for (int i = 0; i < SERVOS; i++) {",
        "        ledcSetup(i, OUT[i].rate, PWM_BITS);", "        ledcAttachPin(OUT[i].gpio, i);",
        "        servo_off(i);", "    }"]) + ([f"    BUS.begin({fw.bus[2]}, SERIAL_8N1, {fw.bus[1]}, {fw.bus[0]});",
                                           "    bus_off();"] if bus else []) + \
        (["    motors_setup();"] if steppers or dcs else []) + [
        '    Serial.printf("daponte arm: %s, MAC %s\\n", "' + fw.name + '", WiFi.macAddress().c_str());',
        "    next_tick_us = micros();", "}", "",
        "void loop() {"] + (["    steppers_run();  // as often as the loop turns, between ticks too"] if steppers else []) + [
        "    uint32_t now = micros();", "    if ((int32_t)(now - next_tick_us) < 0) return;",
        "    next_tick_us += PERIOD_US;",
        "    if (faulted) { outputs_off(); running = false; return; }",
        "    GlovePacket p;", "    uint32_t at;", "    bool have;", "    portENTER_CRITICAL(&link_lock);",
        "    p = latest;", "    at = received_us;", "    have = have_packet;", "    portEXIT_CRITICAL(&link_lock);",
        "    double age = have ? (now - at) * 1e-6 : 1e9;"]
    if "disconnected" in stop_on:
        L.append("    if (age > DISCONNECT_S) {  // disconnected: stop (the device system's fault policy)")
    else:
        L.append("    if (age > DISCONNECT_S) {  // disconnected")
    L += ["        if (running) Serial.println(\"glove lost: outputs off\");", "        outputs_off();",
          "        running = false;", "        return;", "    }",
          "    daponte_teleop::Status st = retarget.step(p.raw);", "    if (!retarget.have_last) return;  // nothing valid yet",
          f"    {input_type} input;"]
    for k, name in enumerate(joints):
        if name not in target_fields:
            raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"the controller's target has no field '{name}' for "
                                f"joint {name}", help="target: " + ", ".join(target_fields))
        L.append(f"    input.target.{safe_name(name)} = retarget.last[{k}];")
    for s in fw.servos:
        if s.source != "joint":
            L.append(f"    input.target.{safe_name(s.field)} = {float(s.scale)!r} * retarget.value[{chans[s.source]}] + {float(s.offset)!r};"
                     f"  // follows the glove's {s.source}")
    missing = [f for f in target_fields if f not in joints and f not in {s.field for s in fw.servos}]
    if missing:
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"nothing sets the controller's target field(s) "
                            f"{', '.join(missing)}", help="each target field must be a joint or a servo output")
    L += ["    input.age = age;", f"    auto step = controller.step(input);", "    (void)st;"]
    if any("enable" in (s.pins or {}) for s in fw.servos if s.driver == "stepper"):
        L.append("    if (!running) motors_on();")
    L.append("    running = true;")
    for s in fw.servos:
        if s.field not in command_fields:
            raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"the controller's command has no field '{s.field}'",
                                help="command: " + ", ".join(command_fields))
    for i, s in enumerate(pwm):
        L.append(f"    servo_to({i}, step.command.{safe_name(s.field)});")
    for i, s in enumerate(steppers):
        L.append(f"    stepper_to({i}, step.command.{safe_name(s.field)});")
    for i, s in enumerate(dcs):
        L.append(f"    dc_to({i}, step.command.{safe_name(s.field)});")
    if bus:
        L.append("    double bus_angles[BUS_SERVOS] = {" + ", ".join(f"step.command.{safe_name(s.field)}" for s in bus) + "};")
        L.append("    bus_to(bus_angles);")
        L.append("    bus_monitor();")
    L += ["}", ""]
    return "\n".join(L)


def _motor_section(steppers: list, dcs: list, ledc_base: int, rate: float) -> list[str]:
    """C++ for steppers (AccelStepper: step and direction, acceleration-limited; they count from power-on, taken as
    the actuator at 0) and DC motors (an encoder read by the ESP32's pulse counter, a position PID each tick, an
    H-bridge driven by PWM and a direction pin)."""
    L = []
    if not steppers and not dcs:
        return ["static void motors_off() {}", ""]
    L.append("struct Drive { double act_lo, act_hi; int direction; double ratio, zero, per_rad; };")
    L.append("static long to_units(const Drive& d, double joint) {  // joint angle -> steps or encoder counts")
    L.append("    double a = d.direction * d.ratio * joint + d.zero;")
    L.append("    if (a < d.act_lo) a = d.act_lo;")
    L.append("    if (a > d.act_hi) a = d.act_hi;")
    L.append("    return lround(a * d.per_rad);")
    L.append("}")
    if steppers:
        L.append(f"static const int STEPPERS = {len(steppers)};")
        L.append("static const Drive ST[STEPPERS] = {")
        for s in steppers:
            L.append(f"    {{{s.act_lo!r}, {s.act_hi!r}, {s.direction}, {float(s.ratio)!r}, {float(s.zero)!r}, {s.per_rad!r}}},"
                     f"  // {s.field}")
        L.append("};")
        for i, s in enumerate(steppers):
            L.append(f"static AccelStepper stepper{i}(AccelStepper::DRIVER, {s.pins['step']}, {s.pins['dir']});")
        L.append("static AccelStepper* STEPPER[STEPPERS] = {" + ", ".join(f"&stepper{i}" for i in range(len(steppers)))
                 + "};")
        L.append("static void steppers_run() { for (int i = 0; i < STEPPERS; i++) STEPPER[i]->run(); }")
        L.append("static void stepper_to(int i, double joint) { STEPPER[i]->moveTo(to_units(ST[i], joint)); }")
    if dcs:
        L.append(f"static const int DCS = {len(dcs)};")
        L.append("struct Gains { double kp, ki, kd, max_duty; };")
        L.append("static const Drive DC[DCS] = {")
        for s in dcs:
            L.append(f"    {{{s.act_lo!r}, {s.act_hi!r}, {s.direction}, {float(s.ratio)!r}, {float(s.zero)!r}, {s.per_rad!r}}},"
                     f"  // {s.field}")
        L.append("};")
        L.append("static const Gains GAIN[DCS] = {" + ", ".join(
            f"{{{float(g[0])!r}, {float(g[1])!r}, {float(g[2])!r}, {float(g[3])!r}}}" for g in (s.gains for s in dcs)) + "};")
        L.append("static const int DC_PWM[DCS] = {" + ", ".join(str(s.pins["pwm"]) for s in dcs) + "};")
        L.append("static const int DC_DIR[DCS] = {" + ", ".join(str(s.pins["dir"]) for s in dcs) + "};")
        L.append("static const int DC_A[DCS] = {" + ", ".join(str(s.pins["a"]) for s in dcs) + "};")
        L.append("static const int DC_B[DCS] = {" + ", ".join(str(s.pins["b"]) for s in dcs) + "};")
        L.append(f"static const int DC_LEDC = {ledc_base};  // after the PWM servos' channels")
        L.append("static const int DC_BITS = 10;")
        L.append("static ESP32Encoder encoder[DCS];")
        L.append("static double dc_integral[DCS], dc_last[DCS];")
        L.append(f"static const double DT = {1.0 / rate!r};")
        L.append("static void dc_drive(int i, double duty) {")
        L.append("    digitalWrite(DC_DIR[i], duty >= 0 ? HIGH : LOW);")
        L.append("    ledcWrite(DC_LEDC + i, (uint32_t)(fabs(duty) * ((1 << DC_BITS) - 1)));")
        L.append("}")
        L.append("static void dc_to(int i, double joint) {  // a position PID on the encoder, once per tick")
        L.append("    const Gains& g = GAIN[i];")
        L.append("    double err = (to_units(DC[i], joint) - (double)encoder[i].getCount()) / DC[i].per_rad;  // rad")
        L.append("    dc_integral[i] += err * DT;")
        L.append("    if (g.ki > 0) {  // no wind-up past what the integral term could ever use")
        L.append("        double cap = g.max_duty / g.ki;")
        L.append("        if (dc_integral[i] > cap) dc_integral[i] = cap;")
        L.append("        if (dc_integral[i] < -cap) dc_integral[i] = -cap;")
        L.append("    }")
        L.append("    double u = g.kp * err + g.ki * dc_integral[i] + g.kd * (err - dc_last[i]) / DT;")
        L.append("    dc_last[i] = err;")
        L.append("    if (u > g.max_duty) u = g.max_duty;")
        L.append("    if (u < -g.max_duty) u = -g.max_duty;")
        L.append("    dc_drive(i, u);")
        L.append("}")
    L.append("static void motors_setup() {")
    for i, s in enumerate(steppers):
        L.append(f"    stepper{i}.setMaxSpeed({s.max_speed!r});")
        L.append(f"    stepper{i}.setAcceleration({s.accel!r});")
        L.append(f"    stepper{i}.setCurrentPosition(0);  // switched on with the actuator at 0: home it there")
        if "enable" in s.pins:
            L.append(f"    stepper{i}.setEnablePin({s.pins['enable']});")
            L.append(f"    stepper{i}.setPinsInverted(false, false, true);  // enable is active low on most drivers")
            L.append(f"    stepper{i}.disableOutputs();")
    if dcs:
        L.append("    for (int i = 0; i < DCS; i++) {")
        L.append("        pinMode(DC_DIR[i], OUTPUT);")
        L.append("        ledcSetup(DC_LEDC + i, 20000, DC_BITS);  // 20 kHz: above hearing")
        L.append("        ledcAttachPin(DC_PWM[i], DC_LEDC + i);")
        L.append("        encoder[i].attachFullQuad(DC_A[i], DC_B[i]);")
        L.append("        encoder[i].clearCount();  // switched on with the actuator at 0: home it there")
        L.append("        dc_drive(i, 0);")
        L.append("    }")
    L.append("}")
    L.append("static void motors_off() {")
    for i, s in enumerate(steppers):
        if "enable" in s.pins:
            L.append(f"    stepper{i}.disableOutputs();")
        else:
            L.append(f"    stepper{i}.moveTo(stepper{i}.currentPosition());  // no enable pin: stop where it is")
    if dcs:
        L.append("    for (int i = 0; i < DCS; i++) { dc_drive(i, 0); dc_integral[i] = 0; dc_last[i] = 0; }")
    L.append("}")
    if any("enable" in s.pins for s in steppers):
        L.append("static void motors_on() {")
        for i, s in enumerate(steppers):
            if "enable" in s.pins:
                L.append(f"    stepper{i}.enableOutputs();")
        L.append("}")
    L.append("")
    return L


def _bus_section(fw: ArmFirmware, bus: list, stop_on: set) -> list[str]:
    """C++ for the serial-bus servos: positions by one SYNC_WRITE per tick, torque off as the outputs-off response,
    and each servo's status read in turn; a servo that stops answering is a driver error (the fault policy)."""
    if not bus:
        return ["static void bus_off() {}", ""]
    on_error = "stop" if "driver_error" in stop_on else "hold"
    ns = _bus_ns(bus)
    kind = "Dynamixel protocol 2.0" if ns == "daponte_dxl" else \
        "Feetech " + ("SCS, high byte first" if bus[0].big_endian else "STS, low byte first")
    L = [f"// ---- serial-bus servos ({kind}), on Serial1 at {fw.bus[2]} baud through a half-duplex adapter",
         "static HardwareSerial& BUS = Serial1;", f"static const int BUS_SERVOS = {len(bus)};",
         f"static const bool BUS_BIG_ENDIAN = {'true' if bus[0].big_endian else 'false'};",
         "struct BusServo { uint8_t id; double act_lo, act_hi; int direction; double ratio, zero; int resolution; };",
         "static const BusServo BUSOUT[BUS_SERVOS] = {"]
    for s in bus:
        L.append(f"    {{{s.bus_id}, {s.act_lo!r}, {s.act_hi!r}, {s.direction}, {float(s.ratio)!r}, {float(s.zero)!r}, "
                 f"{s.resolution}}},  // {s.field}")
    L += ["};", "static uint8_t bus_ids[BUS_SERVOS] = {" + ", ".join(str(s.bus_id) for s in bus) + "};",
          "static bool bus_torque = false;", "static uint8_t bus_buf[16 + 10 * BUS_SERVOS];",
          "static void bus_off() {",
          f"    int n = {ns}::sync_torque(bus_buf, bus_ids, BUS_SERVOS, false);",
          "    BUS.write(bus_buf, n);", "    bus_torque = false;", "}",
          "static void bus_to(const double joint[BUS_SERVOS]) {",
          "    uint16_t pos[BUS_SERVOS];", "    for (int i = 0; i < BUS_SERVOS; i++) {",
          "        const BusServo& s = BUSOUT[i];",
          "        double a = s.direction * s.ratio * joint[i] + s.zero;  // the actuator's angle (device binding)",
          "        if (a < s.act_lo) a = s.act_lo;", "        if (a > s.act_hi) a = s.act_hi;",
          "        pos[i] = (uint16_t)lround((a - s.act_lo) / (s.act_hi - s.act_lo) * (s.resolution - 1));", "    }",
          "    if (!bus_torque) {",
          f"        int n = {ns}::sync_torque(bus_buf, bus_ids, BUS_SERVOS, true);",
          "        BUS.write(bus_buf, n);", "        bus_torque = true;", "    }",
          f"    int n = {ns}::sync_positions(bus_buf, bus_ids, pos, BUS_SERVOS, BUS_BIG_ENDIAN);",
          "    BUS.write(bus_buf, n);", "}",
          "// one servo's status per tick, in turn; five unanswered requests in a row is a driver error",
          "static int bus_next = 0, bus_asked = -1;", "static uint8_t bus_misses[BUS_SERVOS] = {0};",
          f"static {ns}::Status bus_status[BUS_SERVOS];", "static uint32_t bus_ticks = 0;",
          "static void bus_monitor() {", "    uint8_t reply[64];", "    int got = 0;",
          "    while (BUS.available() && got < (int)sizeof reply) reply[got++] = BUS.read();",
          "    if (bus_asked >= 0) {",
          f"        if ({ns}::find_status(reply, got, BUSOUT[bus_asked].id, BUS_BIG_ENDIAN, &bus_status[bus_asked]))",
          "            bus_misses[bus_asked] = 0;",
          "        else if (++bus_misses[bus_asked] >= 5) {",
          '            Serial.printf("bus servo %d is not answering\\n", BUSOUT[bus_asked].id);']
    if on_error == "stop":
        L.append('            daponte_fault("a bus servo stopped answering (driver_error: stop)");')
    L += ["        }", "    }", "    bus_asked = bus_next;", "    bus_next = (bus_next + 1) % BUS_SERVOS;",
          f"    int n = {ns}::read_status(bus_buf, BUSOUT[bus_asked].id);", "    BUS.write(bus_buf, n);",
          "    if (++bus_ticks % 200 == 0)",
          "        for (int i = 0; i < BUS_SERVOS; i++)",
          '            Serial.printf("servo %d: position %u, load %d, %u C\\n", BUSOUT[i].id, bus_status[i].position,',
          "                          bus_status[i].load, bus_status[i].temperature);", "}", ""]
    return L


# ------------------------------------------------------------------ the glove's main.cpp


def glove_main(fw: GloveFirmware) -> str:
    n = len(fw.sources)
    imus = fw.imus or ([("imu", 0x4A, 0, None, None)] if any(k == "imu" for k, _ in fw.sources) else [])
    L = [
        "// main.cpp: the glove's firmware, generated by Da Ponte. Edit the .dp source, not this file.",
        f"// Board: {fw.board.label}. Sends {n} channels at {fw.rate:g} Hz by ESP-NOW broadcast.",
        "#include <Arduino.h>", "#include <WiFi.h>", "#include <esp_now.h>", "#include <math.h>",
        '#include "glove_packet.hpp"']
    if imus:
        L += ["#include <Wire.h>", "#include <Adafruit_BNO08x.h>", "",
              "// each BNO085: its orientation (rotation vector) as a quaternion, and as Z-Y-X angles (0.01 deg)",
              "struct Imu { Adafruit_BNO08x dev; bool ok; float q[4]; float yaw_cd, pitch_cd, roll_cd; };"]
        for name, addr, bus, _, _ in imus:
            L.append(f"static Imu imu_{name} = {{Adafruit_BNO08x(), false, {{1, 0, 0, 0}}, 0, 0, 0}};"
                     f"  // 0x{addr:02X} on bus {bus}")
        L += ["static sh2_SensorValue_t reading;"]
    L += ["", f"static const uint32_t PERIOD_US = {round(1e6 / fw.rate)};",
          f"static const int SAMPLES = {fw.samples};  // ADC readings averaged into each sample",
          "static const uint8_t BROADCAST[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};",
          "static uint32_t seq = 0, next_us = 0;", ""]
    if imus:
        L += ["static void read_imu(Imu& m) {",
              "    if (!m.ok || !m.dev.getSensorEvent(&reading)) return;",
              "    if (reading.sensorId != SH2_ROTATION_VECTOR) return;",
              "    float w = reading.un.rotationVector.real, x = reading.un.rotationVector.i;",
              "    float y = reading.un.rotationVector.j, z = reading.un.rotationVector.k;",
              "    m.q[0] = w; m.q[1] = x; m.q[2] = y; m.q[3] = z;",
              "    m.yaw_cd = atan2f(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)) * 18000.0f / (float)M_PI;",
              "    float sp = 2 * (w * y - z * x);", "    sp = sp > 1 ? 1 : (sp < -1 ? -1 : sp);",
              "    m.pitch_cd = asinf(sp) * 18000.0f / (float)M_PI;",
              "    m.roll_cd = atan2f(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)) * 18000.0f / (float)M_PI;", "}", ""]
    L += ["static int16_t average(int gpio) {", "    uint32_t sum = 0;",
          "    for (int k = 0; k < SAMPLES; k++) sum += analogRead(gpio);", "    return (int16_t)(sum / SAMPLES);", "}",
          "", "void setup() {", "    Serial.begin(115200);", "    analogReadResolution(12);",
          "    WiFi.mode(WIFI_STA);", "    esp_now_init();", "    esp_now_peer_info_t peer = {};",
          "    memcpy(peer.peer_addr, BROADCAST, 6);", "    peer.channel = 0;", "    peer.encrypt = false;",
          "    esp_now_add_peer(&peer);"]
    if imus:
        L.append(f"    Wire.begin({fw.i2c[0]}, {fw.i2c[1]});")
        second = [i for i in imus if i[2] == 1]
        if second:
            L.append(f"    Wire1.begin({second[0][3]}, {second[0][4]});")
        for name, addr, bus, _, _ in imus:
            wire = "&Wire1" if bus == 1 else "&Wire"
            L += [f"    imu_{name}.ok = imu_{name}.dev.begin_I2C(0x{addr:02X}, {wire});",
                  f"    if (imu_{name}.ok) imu_{name}.dev.enableReport(SH2_ROTATION_VECTOR, {round(1e6 / fw.rate)});",
                  f'    if (!imu_{name}.ok) Serial.println("BNO085 {name} not found: its channels stay at rest");']
    L += ['    Serial.printf("daponte glove: %s, MAC %s\\n", "' + fw.name + '", WiFi.macAddress().c_str());',
          "    next_us = micros();", "}", "", "void loop() {"]
    for name, *_ in imus:
        L.append(f"    read_imu(imu_{name});")
    L += ["    uint32_t now = micros();", "    if ((int32_t)(now - next_us) < 0) return;", "    next_us += PERIOD_US;",
          "    GlovePacket p;", "    p.magic = PACKET_MAGIC;", "    p.version = PACKET_VERSION;",
          "    p.count = CHANNELS;", f"    p.link = {getattr(fw, 'link', 0)};", "    p.seq = seq++;"]
    qi = {"qw": 0, "qx": 1, "qy": 2, "qz": 3}
    for k, ((kind, what), c) in enumerate(zip(fw.sources, fw.glove.channels)):
        if kind == "analog":
            L.append(f"    p.raw[{k}] = average({what});  // {c.name}: GPIO {what}")
            continue
        sensor, angle = what.split(".") if "." in what else ("imu", what)
        if angle in qi:
            L.append(f"    p.raw[{k}] = (int16_t)lroundf(imu_{sensor}.q[{qi[angle]}] * 16384.0f);"
                     f"  // {c.name}: IMU {sensor} {angle} (x 16384)")
        else:
            L.append(f"    p.raw[{k}] = (int16_t)lroundf(imu_{sensor}.{angle}_cd);  // {c.name}: IMU {sensor} {angle}")
    L += ["    esp_now_send(BROADCAST, (const uint8_t*)&p, sizeof p);", "}", ""]
    return "\n".join(L)


def _libs(fw) -> list[str]:
    libs = []
    if any(s.driver == "stepper" for s in fw.servos):
        libs.append("waspinator/AccelStepper@1.64")
    if any(s.driver == "dc" for s in fw.servos):
        libs.append("madhephaestus/ESP32Encoder@0.11.7")
    if getattr(fw, "servo_driver", None):
        libs.append("adafruit/Adafruit PWM Servo Driver Library@3.0.2")
    return libs


def _bus_ns(servos: list) -> str:
    return "daponte_dxl" if servos and servos[0].protocol == "dynamixel2" else "daponte_feetech"


def _bus_header(servos: list) -> str:
    return _bus_ns(servos) + ".hpp"


def _bus_header_text(servos: list) -> str:
    from . import dynamixel, feetech

    return dynamixel.HEADER if _bus_ns(servos) == "daponte_dxl" else feetech.HEADER


def controller_program(ck, info):
    """What a board runs of a controller: its tick, its on_stale and every function they reach, then the constants
    those use and the initial state, lowered for the device. Each one's dependencies are taken in order of their
    names, so the header is the same from run to run (the checker keeps them in sets)."""
    from . import ir

    roots = [info.tick] + ([info.on_stale] if info.on_stale is not None else [])
    reach, stack = [], list(roots)
    while stack:
        s = stack.pop()
        if s in reach:
            continue
        reach.append(s)
        stack += [d for d in sorted(ck.deps.get(s, ()), key=lambda d: d.qualified) if d.kind == "fn"]
    consts = [d for s in reach for d in sorted(ck.deps.get(s, ()), key=lambda d: d.qualified) if d.kind == "const"]
    prog = ir.lower(ck, reach + consts + [info.initial])
    prog.controllers = [c for c in prog.controllers if c.module == info.module]
    return prog


def arm_project(fw: ArmFirmware, ck) -> dict[str, str]:
    """Files of the arm's PlatformIO project: {relative path: text}."""
    from . import cpp

    bus = [s for s in fw.servos if s.driver == "bus"]

    info = fw.controller.info
    ctl, target_fields, command_fields, input_type = _controller_records(ck, info)
    prog = controller_program(ck, info)
    header = f"{info.module}.hpp"
    return {
        "platformio.ini": platformio_ini(fw.name, fw.board, _libs(fw)),
        "include/daponte_runtime.hpp": cpp.RUNTIME,
        f"include/{header}": cpp.generate(prog, header),
        "include/daponte_retarget.hpp": retarget_header(fw.mapping),
        "include/glove_packet.hpp": packet_header(fw.mapping.glove),
        "src/main.cpp": arm_main(fw, target_fields, command_fields, ctl, header, input_type),
    } | ({f"include/{_bus_header(bus)}": _bus_header_text(bus)} if bus else {})


def glove_project(fw: GloveFirmware) -> dict[str, str]:
    libs = ["adafruit/Adafruit BNO08x@1.2.5"] if any(k == "imu" for k, _ in fw.sources) else []
    return {
        "platformio.ini": platformio_ini(fw.name, fw.board, libs),
        "include/glove_packet.hpp": packet_header(fw.glove),
        "src/main.cpp": glove_main(fw),
    }


__all__ = ["BOARDS", "Board", "ArmFirmware", "GloveFirmware", "ServoOut", "FirmwareError", "arm_project",
           "glove_project", "retarget_header", "board", "math"]
