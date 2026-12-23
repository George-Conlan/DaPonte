"""More boards (roadmap item 149): a body board's firmware on the Raspberry Pi Pico (RP2040) and the Arduino Uno, Nano
and Mega (AVR) as well as the ESP32, driving PWM servos, steppers and DC motors on its own pins beside bus servos.
The checks know each board's UARTs, interrupt and PWM pins; the link is sized to the robot (an Uno has 2 KB of RAM)
and reads the same on a 16-bit int; and each project builds on its board's own toolchain when it is installed."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, wrap

from daponte import body_link, firmware
from daponte.body_firmware import body_project


def model(board="pico", pins="[2, 10]", outputs="[fw.stepper_out(channel: 0, step: 3, dir: 4, enable: 5), "
          "fw.dc_out(channel: 0, pwm: 6, dir: 7, a: 8, b: 9)]",
          buses='[fw.bus(tx: 0, rx: 1, protocol: "feetech_sts")]', b_knee="sts, channel: 1, zero: 0 deg") -> str:
    bus = f", buses: {buses}" if buses else ""
    return wrap(f"""frame base;
export @mechanics module m {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    fn leg(name: Text, y: Length) -> Branch = kin.branch(name, mount: [0 mm, y, 0 mm], tool: [60 mm, 0 mm, 0 mm],
        joints: [mech.revolute("hip", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -30 deg, upper: 30 deg),
                 mech.revolute("knee", axis: "y", offset: [40 mm, 0 mm, 0 mm], lower: 0 deg, upper: 120 deg)]);
    export const robot = kin.tree(base: base, body_mass: 1 kg, branches: [leg("a", 40 mm), leg("b", -40 mm)]);
}}
export @control(rate: 100 Hz, max_input_age: 100 ms) module drive {{
    import std.control as control;
    export record Joints {{ a_hip: Angle; a_knee: Angle; b_hip: Angle; b_knee: Angle; }}
    export record State {{ at: Joints; }}
    export record Input {{ target: Joints; age: Time; }}
    export record Step {{ state: State; command: Joints; stale: Bool; }}
    export const initial = State(at: Joints(a_hip: 0 deg, a_knee: 0 deg, b_hip: 0 deg, b_knee: 0 deg));
    export fn tick(state: State, input: Input) -> Step = Step(state: State(at: input.target), command: input.target,
                                                              stale: false);
    export fn on_stale(state: State) -> Step = Step(state: state, command: state.at, stale: true);
    export const artifact = control.controller();
}}
export @device module d {{
    import std.driver as drv;
    import std.device as device;
    import std.firmware as fw;
    export const sts = drv.bus_servo(name: "STS", protocol: "feetech_sts", resolution: 4096, range: [-180 deg, 180 deg],
                                     rate: 100 Hz);
    export const pwm = drv.pwm_servo(name: "SG90", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg], rate: 50 Hz);
    export const step = drv.stepper(name: "NEMA 17", steps_per_rev: 200, microsteps: 8, range: [-180 deg, 180 deg],
                                    rate: 100 Hz, max_speed: 180 [deg/s], accel: 360 [deg/s^2]);
    export const gear = drv.dc_motor(name: "N20 gearmotor", counts_per_rev: 28, ratio: 100, range: [-180 deg, 180 deg],
                                     rate: 100 Hz, kp: 1.5, kd: 0.02);
    export const system = device.system(robot: m.robot, faults: device.fault_policy(disconnected: "stop",
        stale: "hold", rejected: "hold", driver_error: "stop"), bindings: [
        device.bind(joint: "a.hip", actuator: pwm, channel: 0, zero: 0 deg),
        device.bind(joint: "a.knee", actuator: step, channel: 0, zero: 0 deg),
        device.bind(joint: "b.hip", actuator: gear, channel: 0, zero: 0 deg),
        device.bind(joint: "b.knee", actuator: {b_knee})]);
    export const body = fw.body(name: "toy", board: "{board}", controller: drive.artifact, system: system,
                                pins: {pins}, outputs: {outputs}{bus});
}}""")


UNO = dict(board="uno", pins="[4, 13]", outputs="[fw.stepper_out(channel: 0, step: 7, dir: 8), "
           "fw.dc_out(channel: 0, pwm: 5, dir: 12, a: 2, b: 3)]", buses="", b_knee="pwm, channel: 1, zero: -60 deg")
MEGA = dict(board="mega", pins="[4]", outputs="[fw.stepper_out(channel: 0, step: 22, dir: 23, enable: 24), "
            "fw.dc_out(channel: 0, pwm: 6, dir: 25, a: 2, b: 3)]",
            buses='[fw.bus(tx: 18, rx: 19, protocol: "feetech_sts")]')
ESP32 = dict(board="esp32-s3-devkitc-1", pins="[4]", outputs="[fw.stepper_out(channel: 0, step: 5, dir: 6), "
             "fw.dc_out(channel: 0, pwm: 7, dir: 15, a: 16, b: 21)]",
             buses='[fw.bus(tx: 17, rx: 18, protocol: "feetech_sts")]')
PICO = dict(pins="[2]")


def codes(src):
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def build(**kw):
    r = check_text(model(**kw))
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags]
    fw = {s.qualified: x for s, x in ev.values}["d.body"]
    return fw, body_project(fw, r.checker)


class Boards(unittest.TestCase):
    def test_each_board_builds_its_project(self):
        for kw, platform, servo_h in ((PICO, "raspberrypi", "<Servo.h>"), (UNO, "atmelavr", "<Servo.h>"),
                                      (MEGA, "atmelavr", "<Servo.h>"), (ESP32, "espressif32", "<ESP32Servo.h>")):
            fw, files = build(**kw)
            self.assertIn(f"platform = {platform}", files["platformio.ini"])
            main = files["src/main.cpp"]
            self.assertIn(servo_h, main, kw)
            self.assertIn("#include <AccelStepper.h>", main)
            self.assertIn("#define DAPONTE_LINK_JOINTS 4", main)
            self.assertNotIn("printf", main)  # an AVR's Serial has no printf
            self.assertIn(f"BAUD = {fw.board.link_baud}", files["brain/toy_link.py"])

    def test_the_uno_links_slower_and_has_no_bus(self):
        fw, files = build(**UNO)
        self.assertIn("Serial.begin(115200)", files["src/main.cpp"])
        self.assertEqual(len(fw.local), 4)
        self.assertEqual(fw.buses, [])

    def test_fixed_uart_pins(self):
        fw, files = build(**MEGA)
        self.assertIn("bus0 = Serial1", files["src/main.cpp"])
        self.assertIn("bus0.begin(1000000);", files["src/main.cpp"])
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(**{**MEGA, "buses": '[fw.bus(tx: 5, rx: 6, protocol: '
                                                                              '"feetech_sts")]'})))

    def test_an_uno_has_no_uart_for_a_bus(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(**{**UNO, "buses": '[fw.bus(tx: 10, rx: 11, protocol: '
                                                                             '"feetech_sts")]',
                                                            "b_knee": "sts, channel: 1, zero: 0 deg"})))

    def test_encoder_needs_interrupt_pins(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(**{**UNO, "outputs": UNO["outputs"].replace("a: 2", "a: 9")})))

    def test_motor_pwm_needs_a_pwm_pin_free_of_the_servo_timer(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(**{**UNO, "outputs": UNO["outputs"].replace("pwm: 5", "pwm: 4")})))
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(**{**UNO, "outputs": UNO["outputs"].replace("pwm: 5", "pwm: 9"),
                                                            "pins": "[4, 13]"})))

    def test_shared_pin(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(**{**UNO, "pins": "[4, 7]"})))

    def test_arm_and_glove_need_an_esp32(self):
        from test_firmware import model as arm_model
        self.assertIn("FIRMWARE_BOARD_UNKNOWN", codes(arm_model(board="pico")))

    def test_unknown_board(self):
        self.assertIn("FIRMWARE_BOARD_UNKNOWN", codes(model(board="teensy41")))


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class LinkOnASixteenBitInt(unittest.TestCase):
    def test_get32_widens_each_byte(self):
        # compiled with a 16-bit int the old expression lost bytes 2 and 3; emulate by checking the widened form
        # reads the reference's bytes back on the host, and that the header sizes the link to the robot
        self.assertIn("(uint32_t)p[1] << 8", body_link.HEADER)
        harness = r"""#include <stdio.h>
#define DAPONTE_LINK_JOINTS 3
#include "daponte_link.hpp"
int main() {
    uint8_t b[4] = {0x78, 0xF6, 0x34, 0x92};
    printf("%u %d %d\n", (unsigned)daponte_link::get32(b), daponte_link::MAX_PAYLOAD, (int)sizeof(daponte_link::Command));
}
"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_link.hpp").write_text(body_link.HEADER, encoding="utf-8")
            Path(d, "h.cpp").write_text(harness, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-o", str(Path(d, "h")), str(Path(d, "h.cpp"))], check=True, cwd=d)
            out = subprocess.run([str(Path(d, "h"))], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(int(out[0]), 0x9234F678)
        self.assertEqual(int(out[1]), 8 + 7 * 3)
        self.assertLess(int(out[2]), 40)


def _platform(name: str) -> bool:
    home = Path(os.environ.get("PLATFORMIO_CORE_DIR", Path.home() / ".platformio"))
    try:
        import platformio  # noqa: F401
    except ImportError:
        return False
    return (home / "platforms").exists() and any(p.name.startswith(name) for p in (home / "platforms").iterdir())


class BuildsOnTheToolchains(unittest.TestCase):
    def compile(self, kw):
        fw, files = build(**kw)
        with tempfile.TemporaryDirectory() as d:
            for rel, text in files.items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", d], capture_output=True, text=True,
                                  timeout=1800)
            self.assertEqual(done.returncode, 0, done.stdout[-4000:] + done.stderr[-2000:])
            return done.stdout

    @unittest.skipUnless(_platform("raspberrypi"), "PlatformIO's raspberrypi platform is not installed")
    def test_pico(self):
        self.compile(PICO)

    @unittest.skipUnless(_platform("atmelavr"), "PlatformIO's atmelavr platform is not installed")
    def test_uno_fits(self):
        out = self.compile(UNO)
        self.assertIn("RAM:", out)

    @unittest.skipUnless(_platform("atmelavr"), "PlatformIO's atmelavr platform is not installed")
    def test_mega(self):
        self.compile(MEGA)

    @unittest.skipUnless(_platform("espressif32"), "PlatformIO's espressif32 platform is not installed")
    def test_esp32(self):
        self.compile(ESP32)


if __name__ == "__main__":
    unittest.main()
