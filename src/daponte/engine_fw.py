"""Firmware for an engine's ECU (roadmap item 177h): an ESP32 that reads a missing-tooth crank wheel (and a cam pulse,
when there is one), runs the user's @control engine controller at its rate, and opens each injector and fires each
coil at its crank angle from the numbers the controller sets.

    @device module ecu_firmware {
        import std.firmware as fw;
        export const ecu = fw.engine(name: "ecu", board: "esp32-s3-devkitc-1", controller: ecu.artifact,
            crank: fw.crank(pin: 40, teeth: 36, missing: 1, tdc: 90 deg), cam: 39,
            firing: [1, 3, 7, 8, 6, 2, 4, 5], injectors: [4, 5, 6, 7, 15, 16, 17, 18],
            coils: [11, 12, 13, 14, 42, 48, 47, 21], pump: 41,
            sensors: [fw.linear(field: "map", pin: 8, v_lo: 0.5 V, v_hi: 4.5 V, lo: 20 kPa, hi: 250 kPa, divider: 0.6),
                      fw.thermistor(field: "clt", pin: 3, pullup: 2.49 kohm, r25: 2.8 kohm, beta: 3450), ...]);
    }

The controller is a @control module whose Input has `speed` (an AngularVelocity, from the crank), `age` (a Time) and
a field for each sensor, and whose Step's `command` has `pulse` (a Time: how long each injector opens per cycle) and
`advance` (an Angle: spark before top dead centre), and may have `fuel_cut` and `pump` (Bools). Sensors that give the
same field are averaged (an O2 sensor on each bank).

The crank: `teeth` evenly spaced with `missing` of them left out; `tdc` is how far the crank turns from the first
tooth after the gap to cylinder 1's top dead centre. With a cam pulse (once per cycle, in the revolution before the
one in which cylinder 1 fires) the firmware knows the whole 720 degree cycle: injection is sequential and each coil
fires once per cycle. Without one it knows only the revolution: every event comes each revolution, each injector
opening twice per cycle for half the pulse, and each coil firing twice (wasted spark).

Safety is generated, not left to the controller:
- the Input's `age` is the time since the last crank tooth, so an engine that stops goes stale within the
  controller's max_input_age and its on_stale decides (cut the fuel and the pump);
- a sensor reading within 50 mV of either rail (an open or shorted wire) makes the input stale too;
- after a second with no tooth every injector and coil is switched off and nothing more is scheduled until the
  wheel is found again;
- a coil switched on is switched off again after twice its dwell whatever else happens, so a lost spark event
  cannot leave a coil burning;
- the pump runs for two seconds at power-on to prime the rail, then as the command says.

The crank decoder, the planner (which events a tooth schedules, and when) and the event queue are in a header with no
Arduino calls (daponte_engine.hpp), so tests compile it with the host's g++ and compare it, event for event, with the
Python twin here. One hardware timer fires the queue's events; the crank's interrupt fills it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from .firmware import Board, FirmwareError, platformio_ini

PRIME_S = 2.0  # the pump's run at power-on
STALL_S = 1.0  # no tooth for this long: everything off
RAIL_MV = 50  # a sensor this close to 0 V or 3.3 V is a broken wire
ADC_MV = 3300
MAX_CYLINDERS = 12
MAX_DUTY = 0.85  # an injector open longer than this share of its window is held to it


@dataclass
class EngineSensor:
    kind: str  # "linear" or "thermistor"
    field: str
    pin: int
    params: tuple  # linear: (v_lo, v_hi, lo, hi, divider) in V and SI; thermistor: (pullup, r25, beta) in ohm

    def daponte_fmt(self) -> str:
        return f"EngineSensor({self.kind} {self.field} on GPIO {self.pin})"

    def daponte_key(self):
        return (self.kind, self.field, self.pin, self.params)


@dataclass
class Crank:
    pin: int
    teeth: int
    missing: int
    tdc_deg: float

    def daponte_fmt(self) -> str:
        return f"Crank({self.teeth}-{self.missing} wheel on GPIO {self.pin}, cylinder 1 TDC {self.tdc_deg:g} deg after the gap)"

    def daponte_key(self):
        return ("crank", self.pin, self.teeth, self.missing, self.tdc_deg)


@dataclass
class EngineFirmware:
    name: str
    board: Board
    controller: object
    crank: Crank
    cam: int | None  # GPIO of the cam pulse, or None (wasted spark)
    firing: list  # cylinder numbers in firing order
    injectors: list  # GPIO of each cylinder's injector, cylinder 1 first
    coils: list  # GPIO of each cylinder's coil
    sensors: list  # [EngineSensor]
    pump: int | None
    dwell_s: float
    inject_end_deg: float  # where injection ends, before each cylinder's compression TDC
    inputs: list  # the controller's Input fields
    commands: list  # the controller's command fields
    ck: object = None

    def daponte_fmt(self) -> str:
        how = "sequential, cam on GPIO " + str(self.cam) if self.cam is not None else "wasted spark, no cam"
        return (f"EngineFirmware({self.name}: {self.board.label}, controller {self.controller.module} at "
                f"{self.controller.rate:g} Hz, {len(self.firing)} cylinders, {self.crank.teeth}-{self.crank.missing} "
                f"wheel, {how})")

    def daponte_key(self):
        return ("engine", self.name, self.board.key, self.controller.revision, self.crank.daponte_key(), self.cam,
                tuple(self.firing), tuple(self.injectors), tuple(self.coils),
                tuple(s.daponte_key() for s in self.sensors), self.pump, self.dwell_s, self.inject_end_deg)

    def tdc_degs(self) -> list:
        """Each cylinder's compression TDC in the cycle, cylinder 1 first: its place in the firing order times 720/n."""
        n = len(self.firing)
        return [self.firing.index(c + 1) * 720.0 / n for c in range(n)]


# ------------------------------------------------------------------ the Python twin of daponte_engine.hpp


def wrap(x: float, cycle: float) -> float:
    r = math.fmod(x, cycle)
    return r + cycle if r < 0 else r


class Decoder:
    """A missing-tooth wheel, and a cam pulse when there is one: where the crank is at each tooth."""

    def __init__(self, teeth, missing, tdc, use_cam):
        self.teeth, self.missing, self.tdc, self.use_cam = teeth, missing, tdc, use_cam
        self.tooth_deg = 360.0 / teeth
        self.cycle = 720.0 if use_cam else 360.0
        self.last_us, self.period_us, self.tooth, self.count = 0, 0, -1, 0
        self.synced, self.phase, self.cam_seen, self.cam_known = False, 0, False, False
        self.gap_us, self.rev_us, self.edges, self.gaps = 0, 0, 0, 0

    def edge(self, now: int) -> bool:
        dt = (now - self.last_us) & 0xFFFFFFFF
        self.last_us = now
        self.edges += 1
        if self.edges == 1:
            return False
        if self.period_us > 0 and dt * 2 > self.period_us * (self.missing + 2):  # the gap
            whole = self.tooth >= 0 and self.count == self.teeth - self.missing
            if self.gaps > 0:
                self.rev_us = (now - self.gap_us) & 0xFFFFFFFF
            self.gap_us = now
            self.gaps += 1
            if self.cam_seen:
                self.phase, self.cam_known = 0, True
            else:
                self.phase ^= 1
            self.cam_seen = False
            self.tooth, self.count = 0, 1
            self.synced = whole and (self.cam_known or not self.use_cam)
            return self.synced
        self.period_us = dt
        if self.tooth >= 0:
            self.tooth += 1
            self.count += 1
            if self.tooth > self.teeth - self.missing - 1:  # more teeth than the wheel has: noise
                self.synced, self.tooth = False, -1
        return self.synced

    def angle(self) -> float:
        """Degrees after cylinder 1's compression TDC at the last tooth."""
        return wrap(self.tooth * self.tooth_deg - self.tdc + self.phase * 360.0, self.cycle)

    def us_per_deg(self) -> float:
        return self.period_us / self.tooth_deg

    def window(self) -> float:
        """Degrees to the next tooth: one tooth, or across the gap from the last."""
        last = self.tooth == self.teeth - self.missing - 1
        return self.tooth_deg * (self.missing + 1) if last else self.tooth_deg

    def speed(self) -> float:
        """rad/s: over the last revolution when there is one, else over the last tooth."""
        if self.rev_us > 0:
            return 2 * math.pi * 1e6 / self.rev_us
        if self.period_us > 0:
            return self.tooth_deg * math.pi / 180.0 * 1e6 / self.period_us
        return 0.0


def plan(tdc_of: list, cycle: float, inject_end: float, dwell_us: float, angle: float, usd: float, window: float,
         now: int, pulse_us: float, advance_deg: float, fuel: bool) -> list:
    """The events a tooth at `angle` schedules: (time in us, output, level); output k < n is cylinder k+1's
    injector, n + k its coil. Each event falls in [angle, angle + window) once per cycle, so it is scheduled once."""
    n = len(tdc_of)
    out = []

    def due(a):
        d = wrap(a - angle, cycle)
        return d < window, d

    def at(d):
        return (now + int(d * usd + 0.5)) & 0xFFFFFFFF

    each = pulse_us * cycle / 720.0  # without a cam each injector opens twice a cycle, for half
    most = MAX_DUTY * cycle * usd  # an injection comes every `cycle` degrees
    if each > most:
        each = most
    for i in range(n):
        spark = tdc_of[i] - advance_deg
        on = spark - dwell_us / usd
        ok, d = due(on)
        if ok:
            t = at(d)
            out.append((t, n + i, 1))
            out.append(((t + int(2 * dwell_us + 0.5)) & 0xFFFFFFFF, n + i, 0))  # the backstop
        ok, d = due(spark)
        if ok:
            out.append((at(d), n + i, 0))
        if fuel and each > 0:
            start = tdc_of[i] - inject_end - each / usd
            ok, d = due(start)
            if ok:
                t = at(d)
                out.append((t, i, 1))
                out.append(((t + int(each + 0.5)) & 0xFFFFFFFF, i, 0))
    return out


# one file, read by both compilers; its MAX_DUTY is the one above
HEADER = (Path(__file__).resolve().parent / "runtime" / "daponte_engine.hpp").read_text(encoding="utf-8")


# ------------------------------------------------------------------ the controller's records


def records(info) -> tuple:
    """(Input fields {name: type}, command fields {name: type}, controller struct, input C++ type)."""
    from . import typesys as T
    from .cpp import cname

    inp = info.tick.params[1][1]
    command = dict(info.tick.ret.fields).get("command")
    if not isinstance(command, T.RecordType):
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"controller {info.module}'s Step must have a command record "
                            "(pulse: Time, advance: Angle; fuel_cut and pump: Bool if wanted)")
    return dict(inp.fields), dict(command.fields), f"{info.module}_controller", cname(inp.decl.qualified)


def check_records(inputs: dict, commands: dict, sensors: list, pump: int | None) -> None:
    """The controller's Input and command against what the board gives and drives."""
    from . import typesys as T
    from . import units

    def q(t, dim, kind=None):
        return isinstance(t, T.QType) and t.dim == dim and (kind is None or t.kind == kind)

    if not q(inputs.get("speed"), units.dim(T=-1)):
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "the engine controller's Input needs speed: AngularVelocity "
                            "(the crank gives it)")
    if not q(inputs.get("age"), units.dim(T=1)):
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "the engine controller's Input needs age: Time (the time "
                            "since the last crank tooth)")
    given = {s.field for s in sensors}
    for f, t in inputs.items():
        if f in ("speed", "age"):
            continue
        if f not in given:
            raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"no sensor gives Input.{f}",
                                help=f'add fw.linear(field: "{f}", ...) or fw.thermistor(field: "{f}", ...) to sensors')
        if not isinstance(t, T.QType):
            raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"Input.{f} is {t}: a sensor gives a number or quantity")
    for f in given:
        if f not in inputs:
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"a sensor gives {f}, but the controller's Input has no "
                                f"field {f}", help="Input fields: " + ", ".join(inputs))
    for s in sensors:
        t = inputs[s.field]
        if s.kind == "thermistor" and t.dim != units.dim(Th=1):
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"a thermistor gives a temperature, but Input.{s.field} is "
                                f"{t}")
        if s.kind == "linear" and s.params[5] != t.dim:
            raise FirmwareError("FIRMWARE_SOURCE_INVALID", f"the {s.field} sensor's lo and hi are not in the units of "
                                f"Input.{s.field} ({t})")
    if not q(commands.get("pulse"), units.dim(T=1)):
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "the engine controller's command needs pulse: Time (each "
                            "injector's opening per cycle)")
    if not q(commands.get("advance"), units.dim(), units.ANGLE):
        raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", "the engine controller's command needs advance: Angle "
                            "(spark before top dead centre)")
    for f, t in commands.items():
        if f in ("pulse", "advance"):
            continue
        if f not in ("fuel_cut", "pump") or not isinstance(t, T.BoolType):
            raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"nothing on the board takes command.{f}",
                                help="the board takes pulse (Time), advance (Angle), and fuel_cut and pump (Bool)")
    if "pump" in commands and pump is None:
        raise FirmwareError("FIRMWARE_PIN_INVALID", "the controller commands the pump, but the board has no pump pin",
                            help="add pump: <GPIO> (the pump relay's driver)")


# ------------------------------------------------------------------ main.cpp


def _sensor_lines(fw: EngineFirmware) -> list:
    L = ["// ---- sensors: millivolts at the pin, averaged over 4 readings; a wire open or shorted is a fault",
         f"static const int RAIL_MV = {RAIL_MV};",
         "static bool sensor_fault = false;",
         "static double pin_mv(int pin) {",
         "    uint32_t mv = 0;",
         "    for (int k = 0; k < 4; k++) mv += analogReadMilliVolts(pin);",
         "    mv /= 4;",
         f"    if (mv < (uint32_t)RAIL_MV || mv > (uint32_t)({ADC_MV} - RAIL_MV)) sensor_fault = true;",
         "    return (double)mv;", "}",
         "// a sensor whose output runs v_lo..v_hi volts for lo..hi, seen at the pin through a divider",
         "static double linear(int pin, double v_lo, double v_hi, double lo, double hi, double divider) {",
         "    double v = pin_mv(pin) / 1000.0 / divider;",
         "    return lo + (v - v_lo) / (v_hi - v_lo) * (hi - lo);", "}",
         f"// a thermistor to ground under a pull-up to {ADC_MV / 1000:g} V: its resistance, then the beta equation (K)",
         "static double thermistor(int pin, double pullup, double r25, double beta) {",
         "    double v = pin_mv(pin);",
         f"    double r = pullup * v / ({ADC_MV}.0 - v);",
         "    return 1.0 / (1.0 / 298.15 + log(r / r25) / beta);", "}"]
    return L


def engine_main(fw: EngineFirmware, header: str) -> str:
    inputs, commands, ctl, input_type = records(fw.controller.info)
    n = len(fw.firing)
    c = fw.crank
    tdc = fw.tdc_degs()
    L = ["// main.cpp: the engine's ECU firmware, generated by Da Ponte. Edit the .dp source, not this file.",
         f"// Board: {fw.board.label}. Controller: {fw.controller.module} rev {fw.controller.revision} at "
         f"{fw.controller.rate:g} Hz. {n} cylinders, firing order {'-'.join(str(x) for x in fw.firing)};",
         f"// a {c.teeth}-{c.missing} crank wheel on GPIO {c.pin}" +
         (f", the cam pulse on GPIO {fw.cam}: sequential injection and spark." if fw.cam is not None else
          ", no cam: each injector opens twice a cycle for half, each coil fires every revolution (wasted spark)."),
         "// The crank's interrupt plans each tooth's injector and coil events; one hardware timer fires them.",
         "// Stopped (no tooth for a second): every output off. A coil is always switched off again after twice its",
         "// dwell. A sensor wire open or shorted makes the input stale, so the controller's on_stale decides.",
         "// Check the timing with a strobe light before running under load.",
         "#include <Arduino.h>", "#include <math.h>", '#include "daponte_runtime.hpp"', f'#include "{header}"',
         '#include "daponte_engine.hpp"', "", "using namespace daponte_gen;", "",
         "static volatile bool faulted = false;",
         'void daponte_fault(const char* what) { faulted = true; Serial.printf("fault: %s\\n", what); }', "",
         f"static const int CYL = {n};",
         "static const int INJ[CYL] = {" + ", ".join(map(str, fw.injectors)) + "};  // cylinder 1 first",
         "static const int COIL[CYL] = {" + ", ".join(map(str, fw.coils)) + "};",
         "static const double TDC[CYL] = {" + ", ".join(f"{x!r}" for x in tdc) +
         "};  // each cylinder's compression TDC, deg after cylinder 1's",
         f"static const int CRANK_PIN = {c.pin};"] + \
        ([f"static const int CAM_PIN = {fw.cam};"] if fw.cam is not None else []) + \
        ([f"static const int PUMP_PIN = {fw.pump};"] if fw.pump is not None else []) + [
         f"static const double DWELL_US = {fw.dwell_s * 1e6!r};",
         f"static const double INJECT_END = {fw.inject_end_deg!r};  // deg before compression TDC",
         f"static const uint32_t STALL_US = {int(STALL_S * 1e6)};",
         f"static const uint32_t PRIME_MS = {int(PRIME_S * 1000)};", "",
         "static daponte_engine::Decoder wheel;", "static daponte_engine::Queue queue;",
         "static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;",
         "static hw_timer_t* timer = nullptr;",
         "static volatile uint32_t last_tooth_us = 0;", "static volatile bool have_tooth = false;",
         "static volatile bool running = false;  // the wheel is found and events are being planned",
         "// what the controller last set (read by the crank's interrupt)",
         "static volatile double pulse_us = 0, advance_deg = 10;", "static volatile bool fuel_on = false;", "",
         "static void ARDUINO_ISR_ATTR set_out(int out, int level) {",
         "    digitalWrite(out < CYL ? INJ[out] : COIL[out - CYL], level);", "}",
         "static void all_off() {",
         "    for (int i = 0; i < CYL; i++) { digitalWrite(INJ[i], LOW); digitalWrite(COIL[i], LOW); }", "}",
         "// set the timer for the soonest event (called with the lock held)",
         "static void ARDUINO_ISR_ATTR arm_timer(uint32_t now) {",
         "    if (queue.n == 0) return;",
         "    int32_t wait = (int32_t)(queue.ev[0].at - now);",
         "    if (wait < 2) wait = 2;",
         "    timerAlarmWrite(timer, timerRead(timer) + (uint64_t)wait, false);",
         "    timerAlarmEnable(timer);", "}",
         "static void ARDUINO_ISR_ATTR on_timer() {",
         "    portENTER_CRITICAL_ISR(&lock);",
         "    uint32_t now = micros();",
         "    while (queue.due(now)) { daponte_engine::Event e = queue.pop(); set_out(e.out, e.level); }",
         "    arm_timer(micros());",
         "    portEXIT_CRITICAL_ISR(&lock);", "}",
         "static void ARDUINO_ISR_ATTR on_tooth() {",
         "    uint32_t now = micros();",
         "    portENTER_CRITICAL_ISR(&lock);",
         "    last_tooth_us = now;", "    have_tooth = true;",
         "    if (wheel.edge(now)) {",
         "        running = true;",
         "        daponte_engine::Event ev[4 * CYL];",
         "        int k = daponte_engine::plan(TDC, CYL, wheel.cycle, INJECT_END, DWELL_US, wheel.angle(), wheel.us_per_deg(),",
         "                                   wheel.window(), now, pulse_us, advance_deg, fuel_on, ev);",
         "        for (int i = 0; i < k; i++) queue.push(ev[i], now);",
         "        arm_timer(now);", "    }",
         "    portEXIT_CRITICAL_ISR(&lock);", "}"] + \
        (["static void ARDUINO_ISR_ATTR on_cam() {",
          "    portENTER_CRITICAL_ISR(&lock);", "    wheel.cam_seen = true;", "    portEXIT_CRITICAL_ISR(&lock);", "}"]
         if fw.cam is not None else []) + [""]
    L += _sensor_lines(fw) + ["", f"static {ctl} controller;", "static uint32_t next_tick_us = 0;",
                              f"static const uint32_t PERIOD_US = {round(1e6 / fw.controller.rate)};", "",
                              "void setup() {", "    Serial.begin(115200);",
                              "    for (int i = 0; i < CYL; i++) { pinMode(INJ[i], OUTPUT); pinMode(COIL[i], OUTPUT); }",
                              "    all_off();"]
    if fw.pump is not None:
        L += ["    pinMode(PUMP_PIN, OUTPUT);", "    digitalWrite(PUMP_PIN, HIGH);  // prime the rail"]
    L += [f"    wheel.init({c.teeth}, {c.missing}, {c.tdc_deg!r}, {'true' if fw.cam is not None else 'false'});",
          "    timer = timerBegin(0, 80, true);  // 1 MHz",
          "    timerAttachInterrupt(timer, &on_timer, true);",
          "    pinMode(CRANK_PIN, INPUT);", "    attachInterrupt(CRANK_PIN, on_tooth, FALLING);"]
    if fw.cam is not None:
        L += ["    pinMode(CAM_PIN, INPUT);", "    attachInterrupt(CAM_PIN, on_cam, FALLING);"]
    L += ["    analogReadResolution(12);",
          '    Serial.printf("daponte engine: %s\\n", "' + fw.name + '");',
          "    next_tick_us = micros();", "}", "",
          "void loop() {", "    uint32_t now = micros();", "    if ((int32_t)(now - next_tick_us) < 0) return;",
          "    next_tick_us += PERIOD_US;",
          "    portENTER_CRITICAL(&lock);", "    uint32_t tooth_at = last_tooth_us;", "    bool turning = have_tooth;",
          "    double speed = wheel.speed();", "    portEXIT_CRITICAL(&lock);",
          "    double since = turning ? (now - tooth_at) * 1e-6 : 1e9;",
          "    if (since * 1e6 > STALL_US && running) {  // stopped: everything off until the wheel is found again",
          "        portENTER_CRITICAL(&lock);", "        running = false;", "        queue.n = 0;",
          "        wheel = daponte_engine::Decoder();",
          f"        wheel.init({c.teeth}, {c.missing}, {c.tdc_deg!r}, {'true' if fw.cam is not None else 'false'});",
          "        have_tooth = false;", "        portEXIT_CRITICAL(&lock);", "        all_off();",
          '        Serial.println("stopped: outputs off");', "    }",
          "    sensor_fault = false;", f"    {input_type} input;"]
    for f in inputs:
        if f == "speed":
            L.append("    input.speed = speed;")
        elif f == "age":
            continue
        else:
            parts = []
            for s in (s for s in fw.sensors if s.field == f):
                if s.kind == "linear":
                    v_lo, v_hi, lo, hi, div, _ = s.params
                    parts.append(f"linear({s.pin}, {v_lo!r}, {v_hi!r}, {lo!r}, {hi!r}, {div!r})")
                else:
                    pu, r25, beta = s.params
                    parts.append(f"thermistor({s.pin}, {pu!r}, {r25!r}, {beta!r})")
            expr = parts[0] if len(parts) == 1 else "(" + " + ".join(parts) + f") / {len(parts)}.0"
            L.append(f"    input.{f} = {expr};")
    L += ["    input.age = (sensor_fault || faulted) ? 1e9 : since;  // stale: stopped, or a sensor wire broken",
          "    auto step = controller.step(input);  // stale input (age > max_input_age): its on_stale decides",
          "    portENTER_CRITICAL(&lock);",
          "    pulse_us = step.command.pulse * 1e6;",
          "    advance_deg = step.command.advance * 180.0 / M_PI;",
          "    fuel_on = step.command.pulse > 0" + (" && !step.command.fuel_cut" if "fuel_cut" in commands else "") + ";",
          "    portEXIT_CRITICAL(&lock);"]
    if fw.pump is not None:
        cmd = "step.command.pump" if "pump" in commands else "since < 1.0"
        L.append(f"    digitalWrite(PUMP_PIN, (millis() < PRIME_MS || {cmd}) ? HIGH : LOW);")
    L += ["}", ""]
    return "\n".join(L)


def engine_project(fw: EngineFirmware, ck) -> dict:
    from . import cpp
    from .firmware import controller_program

    info = fw.controller.info
    prog = controller_program(ck, info)
    header = f"{info.module}.hpp"
    return {
        "platformio.ini": platformio_ini(fw.name, fw.board, []),
        "include/daponte_runtime.hpp": cpp.RUNTIME,
        f"include/{header}": cpp.generate(prog, header),
        "include/daponte_engine.hpp": HEADER,
        "src/main.cpp": engine_main(fw, header),
    }
