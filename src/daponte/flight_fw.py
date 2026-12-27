"""Firmware for a multirotor's flight board (roadmap item 156): an ESP32 that reads an MPU-6050, estimates attitude with a
complementary filter, runs the user's @control flight controller at its rate, and drives the ESCs, taking stick
values from a Da Ponte radio (fw.glove firmware on the transmitter) by ESP-NOW.

Safety is generated, not left to the controller: the motors arm only when the arm switch turns on with the throttle
stick low; they disarm when the switch turns off, when the radio has been silent for `disconnect`, or when the craft
tilts past 60 degrees (a crash); disarmed ESCs get the 1000 us minimum pulse, and at power-on the ESCs get it for
three seconds so they initialise. While armed but with stale sticks (older than the controller's max_input_age),
the controller's on_stale decides the motors.

The filter, the ESC pulse and the arming rule are in a header with no Arduino calls (daponte_flight.hpp), so tests
compile it with the host's g++ and compare it, step for step, with the Python twin here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from .reserved import safe_name
from .firmware import Board, FirmwareError, platformio_ini

BOARD_INPUTS = {"roll": "angle", "pitch": "angle", "yaw": "angle", "roll_rate": "rate", "pitch_rate": "rate",
                "yaw_rate": "rate", "age": "time"}  # from the IMU and the link; the rest come from sticks
STICK_FIELDS = ("throttle", "target_roll", "target_pitch", "target_yaw", "target_yaw_rate")
ALPHA = 0.98  # complementary filter: how much of each step trusts the gyro
TILT_LIMIT = math.radians(60)


@dataclass
class FlightFirmware:
    name: str
    board: Board
    controller: object
    radio: object  # std_teleop.GloveVal: the transmitter's channels
    sticks: list  # (Input field, radio channel name)
    arm: str  # radio channel that arms the motors (on above half its range)
    escs: list  # GPIO per Step.command field, in order
    i2c: tuple  # (sda, scl)
    disconnect_s: float
    ck: object = None

    def daponte_fmt(self) -> str:
        return (f"FlightFirmware({self.name}: {self.board.label}, controller {self.controller.module} at "
                f"{self.controller.rate:g} Hz, {len(self.escs)} ESCs, MPU-6050, sticks by ESP-NOW)")

    def daponte_key(self):
        return ("flight", self.name, self.board.key, self.controller.revision, self.radio.daponte_key(),
                tuple(self.sticks), self.arm, tuple(self.escs), self.i2c, self.disconnect_s)


# ------------------------------------------------------------------ the Python twin of daponte_flight.hpp


class Filter:
    def __init__(self, alpha=ALPHA):
        self.alpha, self.roll, self.pitch, self.yaw, self.started = alpha, 0.0, 0.0, 0.0, False

    def update(self, gx, gy, gz, ax, ay, az, dt):
        ar = math.atan2(ay, az)
        ap = math.atan2(-ax, math.sqrt(ay * ay + az * az))
        if not self.started:
            self.roll, self.pitch, self.started = ar, ap, True
            return
        self.roll = self.alpha * (self.roll + gx * dt) + (1 - self.alpha) * ar
        self.pitch = self.alpha * (self.pitch + gy * dt) + (1 - self.alpha) * ap
        self.yaw += gz * dt


def esc_pulse_us(share: float, armed: bool) -> float:
    if not armed:
        return 1000.0
    share = 0.0 if share < 0 else (1.0 if share > 1 else share)
    return 1000.0 + 1000.0 * math.sqrt(share)


class Arming:
    """0 stays disarmed, 1 armed, 2 disarmed by the switch, 3 by lost link, 4 by tilt, 5 refused (throttle up)."""

    def __init__(self):
        self.armed, self.was_on = False, False

    def update(self, switch_on: bool, throttle: float, link_ok: bool, tilt: float) -> int:
        reason = 0
        if self.armed:
            if not switch_on:
                self.armed, reason = False, 2
            elif not link_ok:
                self.armed, reason = False, 3
            elif tilt > TILT_LIMIT:
                self.armed, reason = False, 4
        elif switch_on and not self.was_on:  # the switch has just turned on
            if link_ok and throttle < 0.05 and tilt <= TILT_LIMIT:
                self.armed, reason = True, 1
            else:
                reason = 5
        self.was_on = switch_on
        return reason


HEADER = (Path(__file__).resolve().parent / "runtime" / "daponte_flight.hpp").read_text(encoding="utf-8")  # one file, read by both compilers


# ------------------------------------------------------------------ main.cpp


def records(info):
    """(Input field types {name: kind}, command field names, controller struct, input C++ type)."""
    from . import typesys as T
    from .cpp import cname

    inp = info.tick.params[1][1]
    step = info.tick.ret
    command = dict(step.fields).get("command")
    if not isinstance(command, T.RecordType) or not command.fields or \
            not all(isinstance(t, T.QType) and t.dim == (0,) * 7 for _, t in command.fields):
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"controller {info.module}'s Step.command must be a record of "
                            "Scalars, one per motor (each a share of its full thrust)")
    return dict(inp.fields), [n for n, _ in command.fields], f"{info.module}_controller", cname(inp.decl.qualified)


def flight_main(fw: FlightFirmware, header: str) -> str:
    fields, motors, ctl, input_type = records(fw.controller.info)
    chan = {c.name: k for k, c in enumerate(fw.radio.channels)}
    by_name = {c.name: c for c in fw.radio.channels}
    arm_c = by_name[fw.arm]
    L = ["// main.cpp: the flight board's firmware, generated by Da Ponte. Edit the .dp source, not this file.",
         f"// Board: {fw.board.label}. Controller: {fw.controller.module} rev {fw.controller.revision} at "
         f"{fw.controller.rate:g} Hz. MPU-6050 on I2C; {len(motors)} ESCs; sticks from the radio by ESP-NOW.",
         "// Arms only when the arm switch turns on with the throttle low; disarms on the switch, a silent radio or a",
         "// tilt past 60 deg. Remove the propellers for the first power-up.",
         "#include <Arduino.h>", "#include <WiFi.h>", "#include <Wire.h>", "#include <esp_now.h>",
         "#include <string.h>", "#include <math.h>", '#include "daponte_runtime.hpp"', f'#include "{header}"',
         '#include "daponte_flight.hpp"', '#include "glove_packet.hpp"', "", "using namespace daponte_gen;", "",
         "static volatile bool faulted = false;",
         'void daponte_fault(const char* what) { faulted = true; Serial.printf("fault: %s\\n", what); }', "",
         f"static const int MOTORS = {len(motors)};",
         "static const int ESC_PIN[MOTORS] = {" + ", ".join(str(p) for p in fw.escs) + "};",
         "static const int ESC_HZ = 400, ESC_BITS = 14;  // 2500 us frames",
         "static void esc_write(int i, double us) {",
         "    ledcWrite(i, (uint32_t)(us / (1e6 / ESC_HZ) * ((1 << ESC_BITS) - 1)));", "}",
         "static void escs_min() { for (int i = 0; i < MOTORS; i++) esc_write(i, 1000.0); }", "",
         "// ---- MPU-6050: +-500 deg/s, +-4 g, 44 Hz low-pass",
         "static const uint8_t MPU = 0x68;",
         "static void mpu_write(uint8_t reg, uint8_t v) {",
         "    Wire.beginTransmission(MPU); Wire.write(reg); Wire.write(v); Wire.endTransmission();", "}",
         "static bool mpu_read(int16_t raw[7]) {",
         "    Wire.beginTransmission(MPU); Wire.write(0x3B);",
         "    if (Wire.endTransmission(false) != 0) return false;",
         "    if (Wire.requestFrom((int)MPU, 14) != 14) return false;",
         "    for (int i = 0; i < 7; i++) { int16_t hi = Wire.read(); raw[i] = (int16_t)(hi << 8 | Wire.read()); }",
         "    return true;", "}",
         "static const double GYRO = (M_PI / 180.0) / 65.5;  // rad/s per count",
         "static double bias[3] = {0, 0, 0};",
         "static daponte_flight::Filter filter;", "static double rate_x = 0, rate_y = 0, rate_z = 0;",
         "static bool imu_ok = false;", "",
         "// ---- the radio link (the transmitter runs fw.glove firmware)",
         "static portMUX_TYPE link_lock = portMUX_INITIALIZER_UNLOCKED;",
         "static GlovePacket latest;", "static volatile uint32_t received_us = 0;",
         "static volatile bool have_packet = false;",
         "static void on_receive(const uint8_t* mac, const uint8_t* data, int len) {",
         "    (void)mac;", "    GlovePacket p;", "    if (len != (int)sizeof(GlovePacket)) return;",
         "    memcpy(&p, data, sizeof p);",
         "    if (p.magic != PACKET_MAGIC || p.version != PACKET_VERSION || p.count != CHANNELS) return;",
         "    portENTER_CRITICAL(&link_lock);", "    latest = p;", "    received_us = micros();",
         "    have_packet = true;", "    portEXIT_CRITICAL(&link_lock);", "}",
         "static double stick(const GlovePacket& p, int k, double raw_lo, double raw_hi, double v_lo, double v_hi) {",
         "    double v = v_lo + (p.raw[k] - raw_lo) / (raw_hi - raw_lo) * (v_hi - v_lo);",
         "    double lo = v_lo < v_hi ? v_lo : v_hi, hi = v_lo < v_hi ? v_hi : v_lo;",
         "    return v < lo ? lo : (v > hi ? hi : v);", "}", "",
         f"static {ctl} controller;", "static daponte_flight::Arming arming;",
         "static uint32_t next_tick_us = 0, last_us = 0;",
         f"static const uint32_t PERIOD_US = {round(1e6 / fw.controller.rate)};",
         f"static const double DISCONNECT_S = {fw.disconnect_s!r};", "",
         "void setup() {", "    Serial.begin(115200);",
         "    for (int i = 0; i < MOTORS; i++) { ledcSetup(i, ESC_HZ, ESC_BITS); ledcAttachPin(ESC_PIN[i], i); }",
         "    escs_min();",
         f"    Wire.begin({fw.i2c[0]}, {fw.i2c[1]});", "    Wire.setClock(400000);",
         "    mpu_write(0x6B, 0x00); mpu_write(0x1A, 0x03); mpu_write(0x1B, 0x08); mpu_write(0x1C, 0x08);",
         "    delay(100);",
         "    int16_t raw[7]; int n = 0;  // gyro bias: hold the craft still while it starts",
         "    for (int k = 0; k < 500; k++) {",
         "        if (mpu_read(raw)) { for (int a = 0; a < 3; a++) bias[a] += raw[4 + a]; n++; }",
         "        delay(2);", "    }",
         "    imu_ok = n > 400;", "    for (int a = 0; a < 3; a++) bias[a] = n ? bias[a] / n : 0;",
         '    if (!imu_ok) Serial.println("MPU-6050 not answering: the motors will not arm");',
         "    WiFi.mode(WIFI_STA);",
         "    if (esp_now_init() != ESP_OK) daponte_fault(\"ESP-NOW did not start\");",
         "    esp_now_register_recv_cb(on_receive);",
         "    delay(3000);  // the ESCs initialise on the minimum pulse",
         '    Serial.printf("daponte flight: %s, MAC %s\\n", "' + fw.name + '", WiFi.macAddress().c_str());',
         "    next_tick_us = last_us = micros();", "}", "",
         "void loop() {", "    uint32_t now = micros();", "    if ((int32_t)(now - next_tick_us) < 0) return;",
         "    next_tick_us += PERIOD_US;", "    double dt = (now - last_us) * 1e-6;", "    last_us = now;",
         "    int16_t raw[7];",
         "    if (imu_ok && mpu_read(raw)) {",
         "        rate_x = (raw[4] - bias[0]) * GYRO; rate_y = (raw[5] - bias[1]) * GYRO; rate_z = (raw[6] - bias[2]) * GYRO;",
         "        filter.update(rate_x, rate_y, rate_z, raw[0], raw[1], raw[2], dt);",
         "    }",
         "    GlovePacket p;", "    uint32_t at;", "    bool have;", "    portENTER_CRITICAL(&link_lock);",
         "    p = latest;", "    at = received_us;", "    have = have_packet;", "    portEXIT_CRITICAL(&link_lock);",
         "    double age = have ? (now - at) * 1e-6 : 1e9;",
         "    double tilt = sqrt(filter.roll * filter.roll + filter.pitch * filter.pitch);",
         f"    bool sw = have && stick(p, {chan[fw.arm]}, {float(arm_c.raw_lo)!r}, {float(arm_c.raw_hi)!r}, {float(arm_c.v_lo)!r}, "
         f"{float(arm_c.v_hi)!r}) > {(arm_c.v_lo + arm_c.v_hi) / 2!r};"]
    thr = next((c for f, c in fw.sticks if f == "throttle"), None)
    if thr is not None:
        tc = by_name[thr]
        L.append(f"    double thr = have ? stick(p, {chan[thr]}, {float(tc.raw_lo)!r}, {float(tc.raw_hi)!r}, {float(tc.v_lo)!r}, {float(tc.v_hi)!r}) "
                 ": 0.0;")
    else:
        L.append("    double thr = 0.0;  // no throttle stick: arming needs none")
    L += ["    int why = arming.update(sw, thr, imu_ok && !faulted && age <= DISCONNECT_S, tilt);",
          '    if (why == 1) Serial.println("armed");',
          '    else if (why == 2) Serial.println("disarmed: switch");',
          '    else if (why == 3) Serial.println("disarmed: radio silent or IMU fault");',
          '    else if (why == 4) Serial.println("disarmed: tilt past 60 deg");',
          '    else if (why == 5) Serial.println("not armed: throttle must be low, radio and IMU working");',
          "    if (!arming.armed) { escs_min(); return; }",
          f"    {input_type} input;"]
    imu = {"roll": "filter.roll", "pitch": "filter.pitch", "yaw": "filter.yaw", "roll_rate": "rate_x",
           "pitch_rate": "rate_y", "yaw_rate": "rate_z", "age": "age"}
    stick_of = dict(fw.sticks)
    for f in fields:
        if f in imu:
            L.append(f"    input.{f} = {imu[f]};")
        else:
            c = by_name[stick_of[f]]
            L.append(f"    input.{f} = stick(p, {chan[c.name]}, {float(c.raw_lo)!r}, {float(c.raw_hi)!r}, {float(c.v_lo)!r}, {float(c.v_hi)!r});")
    L.append("    auto step = controller.step(input);  // stale input (age > max_input_age): its on_stale decides")
    for i, m in enumerate(motors):
        L.append(f"    esc_write({i}, daponte_flight::esc_pulse_us(step.command.{safe_name(m)}, true));")
    L += ["}", ""]
    return "\n".join(L)


def flight_project(fw: FlightFirmware, ck) -> dict[str, str]:
    from . import cpp
    from .firmware import controller_program, packet_header

    info = fw.controller.info
    prog = controller_program(ck, info)
    header = f"{info.module}.hpp"
    return {
        "platformio.ini": platformio_ini(fw.name, fw.board, []),
        "include/daponte_runtime.hpp": cpp.RUNTIME,
        f"include/{header}": cpp.generate(prog, header),
        "include/daponte_flight.hpp": HEADER,
        "include/glove_packet.hpp": packet_header(fw.radio),
        "src/main.cpp": flight_main(fw, header),
    }
