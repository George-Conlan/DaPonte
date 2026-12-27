"""Firmware for a body co-processor (roadmap item 144): an ESP32 between a robot's brain and its serial-bus servos.

The brain (a computer running Python) sends joint targets over USB serial (body_link); the board checks each against
its joint's limits, moves the commands toward them with the robot's @control module, and drives the Feetech buses
(one per protocol, each on its own UART). It reports positions, loads and temperatures back. An emergency stop cuts
torque on the next tick and latches; commands that stop arriving hold the joints (stale), then turn torque off (link
lost); a servo that stops answering is a driver error. Its range checks repeat the client's, so a brain that skips
the client still cannot move a joint past its limit.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .reserved import safe_name
from .firmware import Board, FirmwareError, ServoOut, platformio_ini


@dataclass
class BusSpec:
    tx: int
    rx: int
    baud: int
    big_endian: bool  # unused: each servo carries its own byte order (ServoOut.big_endian)
    servos: list  # ServoOut on this bus, in telemetry order within the bus
    serial: int = 0  # the board's SerialN for this bus (set when the firmware is built)


@dataclass
class BodyFirmware:
    name: str
    board: Board
    controller: object  # std_control.ControllerVal (with .info)
    joints: list  # joint names in the robot's order ("l1.femur")
    limits: list  # (lower, upper) rad per joint
    buses: list  # BusSpec
    disconnect_s: float
    policy: dict
    ck: object = None
    local: list = field(default_factory=list)  # ServoOut for joints on the board's own pins: PWM, stepper, DC
    ik: list = field(default_factory=list)  # std_ik.SolverVal: chains the board solves for reach commands
    can: object = None  # std_firmware._Can: the CAN bus the CAN drives are on
    estop_pin: int = None  # a normally-closed emergency-stop button to ground (pin pulled up: open = stop)

    @property
    def servos(self) -> list:
        return [s for b in self.buses for s in b.servos] + self.local

    def daponte_fmt(self) -> str:
        where = [f"{len(self.buses)} bus(es)"] if self.buses else []
        pins = [s for s in self.local if s.driver != "can"]
        cans = [s for s in self.local if s.driver == "can"]
        if pins:
            where.append(f"{len(pins)} on its own pins")
        if cans:
            where.append(f"{len(cans)} on CAN")
        return (f"BodyFirmware({self.name}: {self.board.label}, controller {self.controller.module}, "
                f"{len(self.joints)} joints ({', '.join(where)}), commands from the brain over USB)")

    def daponte_key(self):
        return ("body", self.name, self.board.key, self.controller.revision, tuple(self.joints), tuple(self.limits),
                tuple((b.tx, b.rx, b.baud, b.big_endian, tuple(sorted(vars(s).items()) for s in b.servos))
                      for b in self.buses), self.disconnect_s, tuple(sorted(self.policy.items())),
                tuple(tuple(sorted((k, str(v)) for k, v in vars(s).items())) for s in self.local),
                tuple(s.daponte_key() for s in self.ik))


def field_of(joint: str) -> str:
    """A joint's field in the controller's records: "l1.femur" -> "l1_femur"."""
    return joint.replace(".", "_")


def _bus_code(i: int, b: BusSpec, joint_index: dict, on_error_stop: bool) -> list[str]:
    n = len(b.servos)
    p = f"bus{i}"  # not B0/B1: Arduino defines those as binary literals
    ns = "daponte_dxl" if b.servos[0].protocol == "dynamixel2" else "daponte_feetech"
    kinds = sorted({"SCS" if s.big_endian else "STS" for s in b.servos})
    family = "Dynamixel protocol 2.0" if ns == "daponte_dxl" else \
        f"Feetech {' and '.join(kinds)} (each servo in its own byte order)"
    L = [f"// ---- bus {i}: {family}, "
         f"Serial{i + 1} at {b.baud} baud (TX GPIO {b.tx}, RX GPIO {b.rx}) through a half-duplex adapter",
         f"static HardwareSerial& {p} = Serial{b.serial};",
         f"static const int {p}_N = {n};",
         f"static const BusServo {p}_OUT[{p}_N] = {{"]
    for s in b.servos:
        L.append(f"    {{{s.bus_id}, {s.act_lo!r}, {s.act_hi!r}, {s.direction}, {float(s.ratio)!r}, {float(s.zero)!r}, "
                 f"{s.resolution}, {joint_index[s.field]}, {'true' if s.big_endian else 'false'}}},  // {s.field}")
    L += ["};",
          f"static uint8_t {p}_ids[{p}_N] = {{" + ", ".join(str(s.bus_id) for s in b.servos) + "};",
          f"static bool {p}_be[{p}_N] = {{" + ", ".join("true" if s.big_endian else "false" for s in b.servos) + "};",
          f"static uint8_t {p}_buf[16 + 10 * {p}_N];", f"static bool {p}_torque = false;",
          f"static int {p}_next = 0, {p}_asked = -1;", f"static uint8_t {p}_misses[{p}_N] = {{0}};",
          f"static void {p}_off() {{",
          f"    {p}.write({p}_buf, {ns}::sync_torque({p}_buf, {p}_ids, {p}_N, false));",
          f"    {p}_torque = false;", "}",
          f"static void {p}_to(const double* joint) {{  // joint angles in the robot's order",
          f"    uint16_t pos[{p}_N];",
          f"    for (int i = 0; i < {p}_N; i++) pos[i] = to_ticks({p}_OUT[i], joint[{p}_OUT[i].joint]);",
          f"    if (!{p}_torque) {{",
          f"        {p}.write({p}_buf, {ns}::sync_torque({p}_buf, {p}_ids, {p}_N, true));",
          f"        {p}_torque = true;", "    }",
          f"    {p}.write({p}_buf, {ns}::sync_positions_each({p}_buf, {p}_ids, pos, {p}_be, {p}_N));", "}",
          f"static void {p}_monitor() {{  // one servo's status per tick, in turn",
          "    uint8_t reply[96];  // our own packets may come back first (an echoing bus)", "    int got = 0;",
          f"    while ({p}.available() && got < (int)sizeof reply) reply[got++] = {p}.read();",
          f"    if ({p}_asked >= 0) {{",
          f"        const BusServo& s = {p}_OUT[{p}_asked];",
          f"        {ns}::Status st;",
          f"        if ({ns}::find_status(reply, got, s.id, s.be, &st)) {{",
          f"            {p}_misses[{p}_asked] = 0;",
          "            position[s.joint] = (float)from_ticks(s, st.position);",
          "            load[s.joint] = st.load;", "            temperature[s.joint] = st.temperature;",
          f"        }} else if (++{p}_misses[{p}_asked] >= 5) {{"]
    if on_error_stop:
        L.append('            daponte_fault("a bus servo stopped answering (driver_error: stop)");')
    else:
        L.append('            Serial.print("bus servo "); Serial.print(s.id); Serial.println(" is not answering");')
    L += ["        }", "    }",
          f"    {p}_asked = {p}_next;", f"    {p}_next = ({p}_next + 1) % {p}_N;",
          f"    {p}.write({p}_buf, {ns}::read_status({p}_buf, {p}_OUT[{p}_asked].id));", "}", ""]
    return L


def body_main(fw: BodyFirmware, ctl: str, header: str, input_type: str, target_fields: list, command_fields: list):
    n = len(fw.joints)
    index = {field_of(j): k for k, j in enumerate(fw.joints)}
    for f in (field_of(j) for j in fw.joints):
        for names, what in ((target_fields, "target"), (command_fields, "command")):
            if f not in names:
                raise FirmwareError("FIRMWARE_CONTROLLER_SHAPE", f"the controller's {what} has no field '{f}'",
                                    help=f"name each field after its joint, with '_' for '.': {what}: "
                                         + ", ".join(names))
    stop_on = {e for e, r in fw.policy.items() if r == "stop"}
    L = ["// main.cpp: the body co-processor's firmware, generated by Da Ponte. Edit the .dp source, not this file.",
         f"// Board: {fw.board.label}. Controller: {fw.controller.module} rev {fw.controller.revision} at "
         f"{fw.controller.rate:g} Hz (declared; measure it on the board).",
         "// Joint targets arrive from the brain over USB serial (daponte_link); each is checked against its joint's",
         "// limits; the controller moves the commands toward them; the outputs carry them to the actuators.",
         "#include <Arduino.h>", "#include <math.h>", '#include "daponte_runtime.hpp"', f'#include "{header}"',
         '#include "daponte_feetech.hpp"', '#include "daponte_dxl.hpp"', f"#define DAPONTE_LINK_JOINTS {max(n, 3 * len(fw.ik))}",
         '#include "daponte_link.hpp"'] + [f'#include "{_ik_ns(s)}.hpp"' for s in fw.ik] + _local_includes(fw) + ["", "using namespace daponte_gen;", "",
         "static volatile bool faulted = false;",
         'void daponte_fault(const char* what) { faulted = true; Serial.print("fault: "); Serial.println(what); }', "",
         f"static const int JOINTS = {n};",
         "static const double LOWER[JOINTS] = {" + ", ".join(repr(lo) for lo, _ in fw.limits) + "};",
         "static const double UPPER[JOINTS] = {" + ", ".join(repr(hi) for _, hi in fw.limits) + "};",
         "static const double EDGE = 1e-5;  // rad: float32 round-off a target at its limit may carry",
         "static float position[JOINTS];", "static int16_t load[JOINTS];", "static uint8_t temperature[JOINTS];",
         "struct BusServo { uint8_t id; double act_lo, act_hi; int direction; double ratio, zero; int resolution; "
         "int joint; bool be; };",
         "static uint16_t to_ticks(const BusServo& s, double joint) {",
         "    double a = s.direction * s.ratio * joint + s.zero;  // the actuator's angle (device binding)",
         "    if (a < s.act_lo) a = s.act_lo;", "    if (a > s.act_hi) a = s.act_hi;",
         "    return (uint16_t)lround((a - s.act_lo) / (s.act_hi - s.act_lo) * (s.resolution - 1));", "}",
         "static double from_ticks(const BusServo& s, uint16_t t) {  // back to the joint's angle",
         "    double a = s.act_lo + t / (double)(s.resolution - 1) * (s.act_hi - s.act_lo);",
         "    return (a - s.zero) / (s.direction * s.ratio);", "}", ""]
    for i, b in enumerate(fw.buses):
        L += _bus_code(i, b, index, "driver_error" in stop_on)
    L += _local_code(fw, index)
    buses = range(len(fw.buses))
    L += ["static void outputs_off() { " + " ".join([f"bus{i}_off();" for i in buses] + ["local_off();"]) + " }",
          "static void outputs_to(const double* q) { " + " ".join([f"bus{i}_to(q);" for i in buses] + ["local_to(q);"])
          + " }",
          "static void monitor() { " + " ".join([f"bus{i}_monitor();" for i in buses] + ["local_monitor();"]) + " }",
          "",
          "// ---- the brain link", "static daponte_link::Reader reader;", "static daponte_link::Command cmd;",
          "static double target[JOINTS];", "static bool have_target = false, estop = false, refused = false;",
          "static uint32_t last_seq = 0, received_us = 0;", "static uint8_t out_payload[8 + 7 * JOINTS];",
          "static bool driving = false;  // torque on and the controller running",
          f"static uint8_t out_frame[8 + 7 * JOINTS + 6];", "",
] + _reach_code(fw, index) + [
          "static bool button_stop() {"
          + (f"  // normally closed to ground: pressed, or a cut wire, reads high\n    return digitalRead({fw.estop_pin}) "
             "== HIGH;\n}" if fw.estop_pin is not None else " return false; }  // no emergency-stop button wired"),
          "static void on_command() {",
          "    if (cmd.mode == daponte_link::EMERGENCY_STOP) { estop = true; outputs_off(); last_seq = cmd.seq; return; }",
          "    if (cmd.mode == daponte_link::TORQUE_OFF) {  // clears an emergency stop, unless the button is still open",
          "        estop = button_stop(); have_target = false; outputs_off(); last_seq = cmd.seq; received_us = micros();",
          "        return;", "    }",
          "    if (estop) { refused = true; return; }  // latched until a torque-off command",
          "    if (cmd.mode == daponte_link::REACH) { reach(); return; }",
          "    for (int i = 0; i < JOINTS; i++)  // float32 round-off allowed: a target sent at a limit may land just past it",
          "        if (!(cmd.target[i] >= LOWER[i] - EDGE && cmd.target[i] <= UPPER[i] + EDGE)) { refused = true; return; }"]
    if fw.policy.get("rejected") == "stop":
        L[-1] = L[-1].replace("{ refused = true; return; }", "{ refused = true; outputs_off(); have_target = false; return; }")
    L += ["    for (int i = 0; i < JOINTS; i++)",
          "        target[i] = cmd.target[i] < LOWER[i] ? LOWER[i] : (cmd.target[i] > UPPER[i] ? UPPER[i] : cmd.target[i]);",
          "    refused = false; have_target = true; last_seq = cmd.seq; received_us = micros();", "}", "",
          f"static {ctl} controller;", "static uint32_t next_tick_us = 0, ticks = 0;",
          f"static const uint32_t PERIOD_US = {round(1e6 / fw.controller.rate)};",
          f"static const double DISCONNECT_S = {fw.disconnect_s!r};", "",
          "void setup() {", f"    Serial.begin({fw.board.link_baud});"]
    for i, b in enumerate(fw.buses):
        if fw.board.family == "esp32":
            L.append(f"    bus{i}.begin({b.baud}, SERIAL_8N1, {b.rx}, {b.tx});")
        else:  # fixed pins
            L.append(f"    bus{i}.begin({b.baud});")
    if fw.estop_pin is not None:
        L.append(f"    pinMode({fw.estop_pin}, INPUT_PULLUP);")
    L += ["    for (int i = 0; i < JOINTS; i++) { position[i] = NAN; load[i] = 0; temperature[i] = 0; }",
          "    local_setup();", "    outputs_off();", "    next_tick_us = micros();", "}", "",
          "void loop() {",
          "    if (button_stop() && !estop) {  // checked every pass of the loop, before anything else",
          "        estop = true; outputs_off();", '        Serial.println("emergency stop: button");', "    }",
          "    local_run();  // steppers step as often as the loop turns, between ticks too",
          "    while (Serial.available())",
          "        if (reader.feed((uint8_t)Serial.read()) && "
          "daponte_link::parse_command(reader.payload, reader.length, reader.length > 2 && "
          "reader.payload[2] == daponte_link::REACH ? REACH_COUNT : JOINTS, &cmd)) on_command();",
          "    uint32_t now = micros();", "    if ((int32_t)(now - next_tick_us) < 0) return;",
          "    next_tick_us += PERIOD_US;", "    uint8_t flags = 0;",
          "    double age = have_target ? (now - received_us) * 1e-6 : 1e9;",
          "    if (faulted || estop || !have_target || age > DISCONNECT_S) {",
          "        if (driving) outputs_off();",
          "        driving = false;",
          "        if (have_target && age > DISCONNECT_S) { have_target = false; flags |= daponte_link::LINK_LOST; }",
          "    } else {",
          "        if (!driving) {  // torque comes on from where the joints are, never from the controller's start",
          "            bool known = true;",
          "            for (int i = 0; i < JOINTS; i++) if (isnan(position[i])) known = false;",
          "            if (!known) { monitor(); return; }  // wait until every servo has reported its position",
          "            local_on();"]
    L += [f"            controller.state.at.{safe_name(field_of(j))} = position[{k}];" for k, j in enumerate(fw.joints)]
    L += ["            driving = true;", "        }",
          f"        {input_type} input;"]
    L += [f"        input.target.{safe_name(field_of(j))} = target[{k}];" for k, j in enumerate(fw.joints)]
    L += ["        input.age = age;", "        auto step = controller.step(input);",
          "        double q[JOINTS] = {" + ", ".join(f"step.command.{safe_name(field_of(j))}" for j in fw.joints) + "};",
          "        outputs_to(q);", "        flags |= daponte_link::TORQUE_ON;",
          "        if (step.stale) flags |= daponte_link::STALE;", "    }",
          "    monitor();",
          "    if (faulted) flags |= daponte_link::FAULTED;", "    if (estop) flags |= daponte_link::ESTOP;",
          "    if (refused) flags |= daponte_link::REFUSED;",
          "    if (++ticks % 10 == 0) {  // telemetry at a tenth of the control rate",
          "        int n = daponte_link::telemetry(out_payload, flags, last_seq, JOINTS, position, load, temperature);",
          "        Serial.write(out_frame, daponte_link::frame(out_frame, out_payload, n));", "    }", "}", ""]
    return "\n".join(L)


def _ik_ns(s) -> str:
    return "daponte_ik_" + "".join(c if c.isalnum() else "_" for c in s.chain.name)


def _reach_code(fw: BodyFirmware, index: dict) -> list[str]:
    """reach(): each IK chain's point solved from the joints' current targets (or measured positions), all chains or
    none; a point out of reach is refused like a target outside its limits."""
    refuse = ("{ refused = true; outputs_off(); have_target = false; return; }" if fw.policy.get("rejected") == "stop"
              else "{ refused = true; return; }")
    L = [f"static const int REACH_COUNT = {3 * len(fw.ik)};  // x, y, z per IK chain"]
    if not fw.ik:
        return L + ["static void reach() { refused = true; }  // this body solves no inverse kinematics", ""]
    L += ["static void reach() {", "    double next[JOINTS];",
          "    for (int i = 0; i < JOINTS; i++) {  // start from where each joint is headed, or is",
          "        double v = have_target ? target[i] : (isnan(position[i]) ? 0.0 : (double)position[i]);",
          "        next[i] = v < LOWER[i] ? LOWER[i] : (v > UPPER[i] ? UPPER[i] : v);", "    }"]
    for k, s in enumerate(fw.ik):
        ns, m = _ik_ns(s), s.chain.n
        idx = [index[n.replace(".", "_")] for n in s.names]
        L += ["    {", f"        static const int IDX[{m}] = {{" + ", ".join(map(str, idx)) + f"}};  // {s.chain.name}",
              f"        double goal[3] = {{cmd.target[{3 * k}], cmd.target[{3 * k + 1}], cmd.target[{3 * k + 2}]}};",
              f"        double seed[{m}], q[{m}];", f"        for (int i = 0; i < {m}; i++) seed[i] = next[IDX[i]];",
              f"        if (!{ns}::solve(goal, seed, q, 0, 0)) {refuse}",
              f"        for (int i = 0; i < {m}; i++) next[IDX[i]] = q[i];", "    }"]
    L += ["    for (int i = 0; i < JOINTS; i++) target[i] = next[i];",
          "    refused = false; have_target = true; last_seq = cmd.seq; received_us = micros();", "}", ""]
    return L


def _local_includes(fw: BodyFirmware) -> list[str]:
    kinds = {s.driver for s in fw.local}
    L = []
    if "pwm" in kinds:
        L.append("#include <ESP32Servo.h>" if fw.board.family == "esp32" else "#include <Servo.h>")
    if "stepper" in kinds:
        L.append("#include <AccelStepper.h>")
    if "can" in kinds:
        L += ['#include "driver/twai.h"', '#include "daponte_can.hpp"']
    return L


def _local_libs(fw: BodyFirmware) -> list[str]:
    kinds = {s.driver for s in fw.local}
    libs = []
    if "pwm" in kinds:
        libs.append("madhephaestus/ESP32Servo@3.0.6" if fw.board.family == "esp32" else "arduino-libraries/Servo@1.2.2")
    if "stepper" in kinds:
        libs.append("waspinator/AccelStepper@1.64")
    return libs


def _local_code(fw: BodyFirmware, index: dict) -> list[str]:
    """C++ for the joints on the board's own pins, portable across the ESP32, RP2040 and AVR: PWM servos through the
    Servo library, steppers through AccelStepper, and DC motors with an H-bridge (analogWrite and a direction pin) and
    a quadrature encoder counted in pin-change interrupts, held by a position PID each tick. None has a position
    sensor the board can ask at power-on, so each starts at its binding's zero (the actuator at 0): switch on with
    the joints there. PWM servos then report what they were last told; steppers their step count; DC motors their
    encoder."""
    pwm = [s for s in fw.local if s.driver == "pwm"]
    st = [s for s in fw.local if s.driver == "stepper"]
    dc = [s for s in fw.local if s.driver == "dc"]
    cn = [s for s in fw.local if s.driver == "can"]
    L = ["// ---- joints on the board's own pins"]
    if not fw.local:
        return L + ["static void local_setup() {}", "static void local_run() {}", "static void local_on() {}",
                    "static void local_off() {}", "static void local_to(const double*) {}",
                    "static void local_monitor() {}", ""]
    L += ["struct Local { double act_lo, act_hi; int direction; double ratio, zero, per_rad; int joint; };",
          "static double clamp_act(const Local& d, double q) {  // joint angle -> the actuator's, inside its range",
          "    double a = d.direction * d.ratio * q + d.zero;",
          "    return a < d.act_lo ? d.act_lo : (a > d.act_hi ? d.act_hi : a);", "}",
          "static double joint_of(const Local& d, double a) { return (a - d.zero) / (d.direction * d.ratio); }"]

    def table(name, rows, per_rad):
        out = [f"static const Local {name}[{len(rows)}] = {{"]
        for s, k in zip(rows, per_rad):
            out.append(f"    {{{s.act_lo!r}, {s.act_hi!r}, {s.direction}, {float(s.ratio)!r}, {float(s.zero)!r}, {k!r}, "
                       f"{index[s.field]}}},  // {s.field}")
        return out + ["};"]

    setup, run, on, off, to, mon = [], [], [], [], [], []
    if pwm:
        L += table("PWM", pwm, [1.0] * len(pwm))
        L += [f"static const int PWM_PIN[{len(pwm)}] = {{" + ", ".join(str(s.gpio) for s in pwm) + "};",
              f"static const int PWM_LO[{len(pwm)}] = {{" + ", ".join(str(round(s.pulse_lo)) for s in pwm) + "};",
              f"static const int PWM_HI[{len(pwm)}] = {{" + ", ".join(str(round(s.pulse_hi)) for s in pwm) + "};",
              f"static Servo pwm_servo[{len(pwm)}];", f"static double pwm_at[{len(pwm)}];  // actuator angle last sent"]
        setup.append(f"    for (int i = 0; i < {len(pwm)}; i++) pwm_at[i] = clamp_act(PWM[i], joint_of(PWM[i], 0));")
        off.append(f"    for (int i = 0; i < {len(pwm)}; i++) if (pwm_servo[i].attached()) pwm_servo[i].detach();")
        to += [f"    for (int i = 0; i < {len(pwm)}; i++) {{",
               "        const Local& d = PWM[i];", "        pwm_at[i] = clamp_act(d, q[d.joint]);",
               "        if (!pwm_servo[i].attached()) pwm_servo[i].attach(PWM_PIN[i], PWM_LO[i], PWM_HI[i]);",
               "        pwm_servo[i].writeMicroseconds((int)lround(PWM_LO[i] + (pwm_at[i] - d.act_lo) / "
               "(d.act_hi - d.act_lo) * (PWM_HI[i] - PWM_LO[i])));", "    }"]
        mon.append(f"    for (int i = 0; i < {len(pwm)}; i++) position[PWM[i].joint] = (float)joint_of(PWM[i], pwm_at[i]);")
    if st:
        L += table("STEP", st, [s.per_rad for s in st])
        for i, s in enumerate(st):
            L.append(f"static AccelStepper stepper{i}(AccelStepper::DRIVER, {s.pins['step']}, {s.pins['dir']});")
            setup += [f"    stepper{i}.setMaxSpeed({s.max_speed!r});", f"    stepper{i}.setAcceleration({s.accel!r});",
                      f"    stepper{i}.setCurrentPosition(lround(clamp_act(STEP[{i}], joint_of(STEP[{i}], 0)) * "
                      f"STEP[{i}].per_rad));"]
            if "enable" in s.pins:
                setup += [f"    stepper{i}.setEnablePin({s.pins['enable']});",
                          f"    stepper{i}.setPinsInverted(false, false, true);  // enable is active low on most drivers"]
                on.append(f"    stepper{i}.enableOutputs();")
                off.append(f"    stepper{i}.disableOutputs();")
            else:
                off.append(f"    stepper{i}.moveTo(stepper{i}.currentPosition());  // no enable pin: stop where it is")
            run.append(f"    stepper{i}.run();")
            to.append(f"    stepper{i}.moveTo(lround(clamp_act(STEP[{i}], q[STEP[{i}].joint]) * STEP[{i}].per_rad));")
            mon.append(f"    position[STEP[{i}].joint] = (float)joint_of(STEP[{i}], stepper{i}.currentPosition() / "
                       f"STEP[{i}].per_rad);")
    if dc:
        n = len(dc)
        L += table("DC", dc, [s.per_rad for s in dc])
        L += [f"static const double GAIN[{n}][4] = {{" + ", ".join(
                  "{" + ", ".join(repr(float(g)) for g in s.gains) + "}" for s in dc) + "};  // kp, ki, kd, max duty",
              f"static const int DC_PWM[{n}] = {{" + ", ".join(str(s.pins["pwm"]) for s in dc) + "};",
              f"static const int DC_DIR[{n}] = {{" + ", ".join(str(s.pins["dir"]) for s in dc) + "};",
              f"static const int DC_A[{n}] = {{" + ", ".join(str(s.pins["a"]) for s in dc) + "};",
              f"static const int DC_B[{n}] = {{" + ", ".join(str(s.pins["b"]) for s in dc) + "};",
              f"static volatile long enc_count[{n}];", f"static volatile uint8_t enc_state[{n}];",
              f"static double dc_integral[{n}], dc_last[{n}];",
              f"static const double DT = {1.0 / fw.controller.rate!r};",
              "// quadrature: (previous AB << 2 | AB) -> a step forward, back, or none",
              "static const int8_t QUAD[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};",
              "#if defined(ESP32)", "#define DAPONTE_ISR IRAM_ATTR", "#else", "#define DAPONTE_ISR", "#endif",
              "static void DAPONTE_ISR enc_step(int i) {",
              "    uint8_t s = (uint8_t)(((enc_state[i] << 2) | (digitalRead(DC_A[i]) << 1) | digitalRead(DC_B[i])) & 0x0F);",
              "    enc_count[i] += QUAD[s];", "    enc_state[i] = s;", "}"]
        L += [f"static void DAPONTE_ISR enc{i}() {{ enc_step({i}); }}" for i in range(n)]
        L += [f"static void (*const ENC_ISR[{n}])() = {{" + ", ".join(f"enc{i}" for i in range(n)) + "};",
              "static long counts(int i) { noInterrupts(); long c = enc_count[i]; interrupts(); return c; }",
              "static void dc_drive(int i, double duty) {",
              "    digitalWrite(DC_DIR[i], duty >= 0 ? HIGH : LOW);",
              "    analogWrite(DC_PWM[i], (int)(fabs(duty) * 255));", "}"]
        setup += [f"    for (int i = 0; i < {n}; i++) {{",
                  "        pinMode(DC_DIR[i], OUTPUT);", "        pinMode(DC_A[i], INPUT_PULLUP);",
                  "        pinMode(DC_B[i], INPUT_PULLUP);",
                  "        enc_count[i] = lround(clamp_act(DC[i], joint_of(DC[i], 0)) * DC[i].per_rad);",
                  "        enc_state[i] = (uint8_t)((digitalRead(DC_A[i]) << 1) | digitalRead(DC_B[i]));",
                  "        attachInterrupt(digitalPinToInterrupt(DC_A[i]), ENC_ISR[i], CHANGE);",
                  "        attachInterrupt(digitalPinToInterrupt(DC_B[i]), ENC_ISR[i], CHANGE);",
                  "        dc_drive(i, 0);", "    }"]
        off.append(f"    for (int i = 0; i < {n}; i++) {{ dc_drive(i, 0); dc_integral[i] = 0; dc_last[i] = 0; }}")
        to += [f"    for (int i = 0; i < {n}; i++) {{  // a position PID on the encoder",
               "        const Local& d = DC[i];",
               "        double err = clamp_act(d, q[d.joint]) - counts(i) / d.per_rad;  // rad at the actuator",
               "        dc_integral[i] += err * DT;",
               "        if (GAIN[i][1] > 0) {  // no wind-up past what the integral term could ever use",
               "            double cap = GAIN[i][3] / GAIN[i][1];",
               "            dc_integral[i] = dc_integral[i] > cap ? cap : (dc_integral[i] < -cap ? -cap : dc_integral[i]);",
               "        }",
               "        double u = GAIN[i][0] * err + GAIN[i][1] * dc_integral[i] + GAIN[i][2] * (err - dc_last[i]) / DT;",
               "        dc_last[i] = err;",
               "        u = u > GAIN[i][3] ? GAIN[i][3] : (u < -GAIN[i][3] ? -GAIN[i][3] : u);",
               "        dc_drive(i, u);", "    }"]
        mon.append(f"    for (int i = 0; i < {n}; i++) position[DC[i].joint] = (float)joint_of(DC[i], counts(i) / DC[i].per_rad);")
    if cn:
        L += _can_code(fw, cn, index, table)
        setup.append("    can_setup();")
        on.append("    can_on();")
        off.append("    can_off();")
        to.append("    can_to(q);")
        mon.append("    can_monitor();")
    for name, body in (("local_setup()", setup + [m for m in mon if "can_monitor" not in m]), ("local_run()", run),
                       ("local_on()", on), ("local_off()", off),
                       ("local_to(const double* q)", to), ("local_monitor()", mon)):
        L += [f"static void {name} {{"] + body + ["}"]
    return L + [""]


def _can_code(fw: BodyFirmware, cn: list, index: dict, table) -> list[str]:
    """C++ for the CAN drives: TWAI set up; each tick a position command per drive (ODrive Set_Input_Pos, an MIT
    command with the binding's gains, or a CiA 402 RPDO then a SYNC); replies read without waiting. Until torque
    comes on, the drives are only asked for their positions (MIT: a command with no gains and no torque), so the
    body knows where each joint is before it moves."""
    b = fw.can
    n = len(cn)
    # the ESP-IDF timing macro for the bit rate (built from its suffix: an all-caps literal reads as a diagnostic code)
    timing = "TWAI_TIMING_CONFIG_" + {125000: "125KBITS", 250000: "250KBITS", 500000: "500KBITS",
                                      1000000: "1MBITS"}[b.bitrate]
    L = table("CAN", cn, [1.0] * n)
    L += [f"static const int CANS = {n};",
          "static const uint8_t CAN_NODE[CANS] = {" + ", ".join(str(s.pins["node"]) for s in cn) + "};",
          "static const uint8_t CAN_KIND[CANS] = {" + ", ".join(
              str({"odrive": 0, "cubemars_mit": 1, "cia402": 2}[s.protocol]) for s in cn) + "};  // 0 ODrive, 1 MIT, 2 CiA 402",
          "static const double CAN_GAIN[CANS][5] = {" + ", ".join(
              "{" + ", ".join(repr(float(g)) for g in s.gains) + "}" for s in cn) + "};  // p_max, v_max, t_max, kp, kd (MIT)",
          "static const double CAN_COUNTS_PER_RAD[CANS] = {" + ", ".join(repr(s.per_rad) for s in cn) + "};",
          "static bool can_ok = false, can_driving = false;",
          "static void can_send(const daponte_can::Frame& f) {",
          "    if (!can_ok) return;",
          "    twai_message_t m = {};", "    m.identifier = f.id;", "    m.data_length_code = f.len;",
          "    memcpy(m.data, f.data, f.len);", "    twai_transmit(&m, 0);  // never wait inside a tick", "}",
          "static void can_setup() {",
          f"    twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT((gpio_num_t){b.tx}, (gpio_num_t){b.rx}, "
          "TWAI_MODE_NORMAL);",
          "    g.tx_queue_len = 32;",
          f"    twai_timing_config_t t = {timing}();", "    twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();",
          "    can_ok = twai_driver_install(&g, &t, &f) == ESP_OK && twai_start() == ESP_OK;",
          '    if (!can_ok) daponte_fault("the CAN bus did not start");',
          "    for (int i = 0; i < CANS; i++) {",
          "        if (CAN_KIND[i] == 2) {  // CiA 402: map the PDOs now; the drive enables when torque comes on",
          "            daponte_can::Frame fr[17];",
          "            int n = daponte_can::cia402_setup(CAN_NODE[i], fr);",
          "            for (int k = 0; k < n - 3; k++) { can_send(fr[k]); delay(5); }",
          "        }", "    }", "}",
          "static void can_on() {",
          "    for (int i = 0; i < CANS; i++) {",
          "        if (CAN_KIND[i] == 0) can_send(daponte_can::odrive_set_state(CAN_NODE[i], 8));  // closed loop",
          "        else if (CAN_KIND[i] == 1) can_send(daponte_can::mit_special(CAN_NODE[i], 0xFC));  // motor mode",
          "        else {",
          "            can_send(daponte_can::sdo_write(CAN_NODE[i], 0x6040, 0, 0x06, 2));",
          "            can_send(daponte_can::sdo_write(CAN_NODE[i], 0x6040, 0, 0x07, 2));",
          "            can_send(daponte_can::sdo_write(CAN_NODE[i], 0x6040, 0, 0x0F, 2));",
          "        }", "    }", "    can_driving = true;", "}",
          "static void can_off() {",
          "    for (int i = 0; i < CANS; i++) {",
          "        if (CAN_KIND[i] == 0) can_send(daponte_can::odrive_set_state(CAN_NODE[i], 1));  // idle",
          "        else if (CAN_KIND[i] == 1) can_send(daponte_can::mit_special(CAN_NODE[i], 0xFD));  // leave motor mode",
          "        else can_send(daponte_can::cia402_disable(CAN_NODE[i]));",
          "    }", "    can_driving = false;", "}",
          "static void can_to(const double* q) {",
          "    bool sync = false;",
          "    for (int i = 0; i < CANS; i++) {",
          "        const Local& d = CAN[i];",
          "        double a = clamp_act(d, q[d.joint]);  // rad at the drive",
          "        if (CAN_KIND[i] == 0) can_send(daponte_can::odrive_set_pos(CAN_NODE[i], (float)(a / (2 * M_PI)), 0, 0));",
          "        else if (CAN_KIND[i] == 1) can_send(daponte_can::mit_command(CAN_NODE[i], a, 0, CAN_GAIN[i][3], "
          "CAN_GAIN[i][4], 0, CAN_GAIN[i][0], CAN_GAIN[i][1], CAN_GAIN[i][2]));",
          "        else { can_send(daponte_can::cia402_target(CAN_NODE[i], (int32_t)lround(a * CAN_COUNTS_PER_RAD[i]))); "
          "sync = true; }",
          "    }",
          "    if (sync) can_send(daponte_can::sync());", "}",
          "static void can_monitor() {",
          "    if (!can_driving) {  // not driving: ask each drive where it is",
          "        bool sync = false;",
          "        for (int i = 0; i < CANS; i++) {",
          "            if (CAN_KIND[i] == 1) can_send(daponte_can::mit_command(CAN_NODE[i], 0, 0, 0, 0, 0, CAN_GAIN[i][0], "
          "CAN_GAIN[i][1], CAN_GAIN[i][2]));",
          "            else if (CAN_KIND[i] == 2) sync = true;",
          "        }",
          "        if (sync) can_send(daponte_can::sync());",
          "    }",
          "    twai_message_t m;",
          "    while (can_ok && twai_receive(&m, 0) == ESP_OK) {",
          "        daponte_can::Frame f;", "        f.id = m.identifier;", "        f.len = m.data_length_code;",
          "        memcpy(f.data, m.data, 8);",
          "        for (int i = 0; i < CANS; i++) {",
          "            const Local& d = CAN[i];",
          "            double a;",
          "            if (CAN_KIND[i] == 0) {",
          "                float turns, vel;",
          "                if (!daponte_can::odrive_parse_estimates(f, CAN_NODE[i], &turns, &vel)) continue;",
          "                a = turns * 2 * M_PI;",
          "            } else if (CAN_KIND[i] == 1) {",
          "                double p, v, t;",
          "                if (!daponte_can::mit_parse(f, CAN_NODE[i], CAN_GAIN[i][0], CAN_GAIN[i][1], CAN_GAIN[i][2], &p, "
          "&v, &t)) continue;",
          "                a = p;",
          "            } else {",
          "                int32_t c;",
          "                if (!daponte_can::cia402_parse_actual(f, CAN_NODE[i], &c)) continue;",
          "                a = c / CAN_COUNTS_PER_RAD[i];",
          "            }",
          "            position[d.joint] = (float)joint_of(d, a);",
          "        }", "    }", "}"]
    return L


def body_project(fw: BodyFirmware, ck) -> dict[str, str]:
    from . import body_link, can_proto, cpp, dynamixel, feetech, ik_code
    from .firmware import _controller_records, controller_program

    info = fw.controller.info
    ctl, target_fields, command_fields, input_type = _controller_records(ck, info)
    prog = controller_program(ck, info)
    header = f"{info.module}.hpp"
    module = f"{fw.name}_link"
    max_age = info.max_age if info.max_age is not None else fw.disconnect_s
    return {
        "platformio.ini": platformio_ini(fw.name, fw.board, _local_libs(fw)),
        "include/daponte_runtime.hpp": cpp.RUNTIME,
        f"include/{header}": cpp.generate(prog, header),
        "include/daponte_feetech.hpp": feetech.HEADER,
        "include/daponte_dxl.hpp": dynamixel.HEADER,
        "include/daponte_link.hpp": body_link.HEADER,
        **{f"include/{_ik_ns(s)}.hpp": ik_code.header(s.chain, _ik_ns(s)) for s in fw.ik},
        **({"include/daponte_can.hpp": can_proto.HEADER} if any(s.driver == "can" for s in fw.local) else {}),
        "src/main.cpp": body_main(fw, ctl, header, input_type, target_fields, command_fields),
        f"brain/{module}.py": body_link.client(module, fw.joints, fw.limits, fw.controller.rate, max_age,
                                               fw.disconnect_s, fw.board.link_baud, [s.chain.name for s in fw.ik]),
    }


__all__ = ["BodyFirmware", "BusSpec", "body_project", "field_of", "ServoOut"]
