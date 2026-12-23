"""Steppers and DC motors in generated firmware (roadmap item 148). The models carry what the firmware needs (steps
or encoder counts per radian, speeds, PID gains); fw.stepper_out and fw.dc_out give their pins; missing or spare
outputs and shared GPIOs are refused; and, with PlatformIO installed, the project builds with the board's own
toolchain, AccelStepper and ESP32Encoder included."""

import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap
from test_firmware import MODEL, _platformio_ready

from daponte import firmware

DEVICES = """export @device module devices {
    import std.driver as drv;
    import std.device as device;
    import std.firmware as fw;
    export const yaw_motor = drv.dc_motor(name: "37 mm gearmotor", counts_per_rev: 64, ratio: 30,
                                          range: [-180 deg, 180 deg], rate: 100 Hz, kp: 2, kd: 0.05);
    export const lift_motor = drv.stepper(name: "NEMA 17", steps_per_rev: 200, microsteps: 16, range: [-180 deg, 180 deg],
                                          rate: 100 Hz, ratio: 5, max_speed: 90 [deg/s], accel: 180 [deg/s^2]);
    export const small = drv.pwm_servo(name: "180 deg servo", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg],
                                       rate: 50 Hz);
    export const system = device.system(robot: m.arm, faults: device.fault_policy(disconnected: "stop",
        stale: "hold", rejected: "hold", driver_error: "stop"), bindings: [
        device.bind(joint: "yaw", actuator: yaw_motor, channel: 0, zero: 0 deg),
        device.bind(joint: "lift", actuator: lift_motor, channel: 1, zero: 0 deg)]);
    export const arm_fw = fw.arm(name: "arm", board: "esp32-s3-devkitc-1", controller: drive.artifact,
        mapping: glove.map, system: system, OUTPUTS
        extra: [fw.servo("grip", actuator: small, pin: 16, channel: "bend", scale: 1, offset: 0 deg)]);
}"""

GOOD = ("outputs: [fw.dc_out(channel: 0, pwm: 4, dir: 5, a: 6, b: 7), "
        "fw.stepper_out(channel: 1, step: 8, dir: 9, enable: 10)],")


def model(outputs: str = GOOD) -> str:
    head = MODEL[:MODEL.index("export @device module devices")]
    head = head.replace("POLICY", "hold").replace("FRAMES", "[[0, 2600, 2600]]")
    return wrap(head + DEVICES.replace("OUTPUTS", outputs))


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Models(unittest.TestCase):
    def test_what_the_firmware_needs(self):
        v = values(model())
        by = {s.field: s for s in v["devices.arm_fw"].servos}
        self.assertEqual((by["yaw"].driver, by["lift"].driver, by["grip"].driver), ("dc", "stepper", "pwm"))
        self.assertAlmostEqual(by["lift"].per_rad, 200 * 16 * 5 / (2 * math.pi))
        self.assertAlmostEqual(by["lift"].max_speed, math.radians(90) * by["lift"].per_rad)
        self.assertAlmostEqual(by["yaw"].per_rad, 64 * 30 / (2 * math.pi))
        self.assertEqual(by["yaw"].gains, (2.0, 0.0, 0.05, 1.0))
        self.assertEqual(by["lift"].pins, {"step": 8, "dir": 9, "enable": 10})

    def test_raw_commands(self):
        v = values(model())
        yaw = v["devices.yaw_motor"]
        self.assertEqual(yaw.raw(math.pi), (64 * 30 / 2, "counts"))
        self.assertIn("encoder and PID", yaw.report())

    def test_generated_source(self):
        r = check_text(model())
        ev = evaluate(r)
        vals = {s.qualified: x for s, x in ev.values}
        files = firmware.arm_project(vals["devices.arm_fw"], r.checker)
        main = files["src/main.cpp"]
        for want in ("#include <AccelStepper.h>", "#include <ESP32Encoder.h>", "steppers_run();", "stepper_to(0,",
                     "dc_to(0,", "attachFullQuad", "motors_off();", "motors_on();"):
            self.assertIn(want, main)
        self.assertIn("waspinator/AccelStepper", files["platformio.ini"])
        self.assertIn("ESP32Encoder", files["platformio.ini"])

    def test_a_motor_without_an_output(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model("outputs: [fw.dc_out(channel: 0, pwm: 4, dir: 5, a: 6, b: 7)],")))

    def test_a_spare_output(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(GOOD[:-2] + ", fw.dc_out(channel: 7, pwm: 11, dir: 12, "
                                                          "a: 13, b: 14)],")))

    def test_a_shared_gpio(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(GOOD.replace("enable: 10", "enable: 16"))))

    def test_a_bad_motor(self):
        self.assertIn("DEVICE_BINDING_INVALID", codes(model().replace("kp: 2, kd", "kp: 0, kd")))

    def test_wrong_output_list(self):
        self.assertIn("TYPE_MISMATCH", codes(model("outputs: [1, 2],")))


@unittest.skipUnless(_platformio_ready(), "PlatformIO with the espressif32 platform is not installed")
class BuildsOnTheToolchain(unittest.TestCase):
    def test_compiles(self):
        r = check_text(model())
        ev = evaluate(r)
        vals = {s.qualified: x for s, x in ev.values}
        with tempfile.TemporaryDirectory() as d:
            for rel, text in firmware.arm_project(vals["devices.arm_fw"], r.checker).items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", d], capture_output=True, text=True,
                                  timeout=1200)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
