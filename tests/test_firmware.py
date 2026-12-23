"""std.firmware (roadmap item 137): PlatformIO projects for a glove-driven arm. The generated retarget C++ must
do exactly what `tp.rehearse` does (checked by compiling it with the host's g++ and comparing frame by frame);
the checks catch wrong boards, pins, sources and controller shapes; device.bind takes a transmission ratio; and,
when PlatformIO and its ESP32 platform are installed, both projects build with the board's own toolchain."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import firmware

MODEL = """frame base;
export @mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("yaw", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),
        mech.revolute("lift", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -90 deg, upper: 0 deg)
    ], tool: [200 mm, 0 mm, 0 mm]);
}
export @motion module cell {
    import std.motion as motion;
    export const table = motion.keepout(center: point(0 mm, 0 mm, -50 mm, frame: base), size: [800 mm, 800 mm, 100 mm]);
}
export @teleop module glove {
    import std.teleop as tp;
    export const hand = tp.glove(name: "test glove", calibration: "bench", channels: [
        tp.channel("turn", raw: [-12000, 12000], value: [-120 deg, 120 deg]),
        tp.channel("bend", raw: [2600, 1300], value: [0 deg, 90 deg]),
        tp.channel("clutch", raw: [2600, 1300], value: [0, 1])]);
    export const map = tp.retarget(glove: hand, robot: m.arm, clutch: "clutch", infeasible: "POLICY",
        joints: [tp.follow("yaw", channel: "turn", scale: 1, offset: 0 deg),
                 tp.follow("lift", channel: "bend", scale: -1, offset: 0 deg)],
        keepouts: [cell.table]);
    export const run = tp.rehearse(map, rate: 100 Hz, frames: FRAMES);
}
export @control(rate: 100 Hz, max_input_age: 50 ms) module drive {
    import std.control as control;
    export record Joints { yaw: Angle; lift: Angle; grip: Angle; }
    export record State { at: Joints; }
    export record Input { target: Joints; age: Time; }
    export record Step { state: State; command: Joints; stale: Bool; }
    const most = 1 deg;
    fn toward(now: Angle, goal: Angle) -> Angle =
        if goal - now > most { now + most } else { if now - goal > most { now - most } else { goal } };
    export const initial = State(at: Joints(yaw: 0 deg, lift: -45 deg, grip: 0 deg));
    export fn tick(state: State, input: Input) -> Step {
        const next = Joints(yaw: toward(state.at.yaw, input.target.yaw), lift: toward(state.at.lift, input.target.lift),
                            grip: toward(state.at.grip, input.target.grip));
        return Step(state: State(at: next), command: next, stale: false);
    }
    export fn on_stale(state: State) -> Step = Step(state: state, command: state.at, stale: true);
    export const artifact = control.controller();
}
export @device module devices {
    import std.driver as drv;
    import std.device as device;
    import std.firmware as fw;
    export const servo = drv.pwm_servo(name: "270 deg servo", pulse: [500 us, 2500 us], range: [-135 deg, 135 deg],
                                       rate: 50 Hz);
    export const small = drv.pwm_servo(name: "180 deg servo", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg],
                                       rate: 50 Hz);
    export const system = device.system(robot: m.arm, faults: device.fault_policy(disconnected: "stop",
        stale: "hold", rejected: "hold", driver_error: "stop"), bindings: [
        device.bind(joint: "yaw", actuator: small, channel: 0, zero: 0 deg),
        device.bind(joint: "lift", actuator: servo, channel: 1, ratio: 3, zero: 135 deg)]);
    export const arm_fw = fw.arm(name: "arm", board: "BOARD", controller: drive.artifact, mapping: glove.map,
        system: system, pins: PINS, extra: [fw.servo("grip", actuator: small, pin: 16, channel: "bend", scale: 1,
                                                       offset: 0 deg)]);
    export const glove_fw = fw.glove(name: "glove", board: "seeed_xiao_esp32s3", glove: glove.hand, rate: 100 Hz,
        sources: SOURCES);
}"""

FRAMES = [[0, 2600, 2600], [0, 2600, 1300], [4500, 1950, 1300], [0, 1300, 1300], [10000, 1950, 1300], [13000, 1950, 1300],
          [-3000, 2000, 1300], [-3000, 2000, 2600], [100, 1500, 1300]]


def model(policy="hold", board="esp32-s3-devkitc-1", pins="[4, 5]", sources=None, frames=FRAMES) -> str:
    sources = sources or "[fw.imu(\"yaw\"), fw.analog(1), fw.analog(2)]"
    return wrap(MODEL.replace("POLICY", policy).replace("BOARD", board).replace("PINS", pins)
                .replace("SOURCES", sources).replace("FRAMES", str(frames)))


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


HARNESS = """#include <stdio.h>
#include <stdint.h>
#include "daponte_retarget.hpp"
int main() {
    daponte_teleop::Retarget r;
    int16_t frames[][%(n)d] = {%(frames)s};
    for (unsigned k = 0; k < sizeof frames / sizeof frames[0]; k++) {
        daponte_teleop::Status s = r.step(frames[k]);
        printf("%%s", daponte_teleop::STATUS[s]);
        for (int j = 0; j < daponte_teleop::JOINTS; j++) printf(" %%.12g", r.have_last ? r.last[j] : 0.0);
        printf("\\n");
    }
}
"""


class Checks(unittest.TestCase):
    def test_a_good_model_builds_both(self):
        v = values(model())
        self.assertIsInstance(v["devices.arm_fw"], firmware.ArmFirmware)
        self.assertEqual([s.field for s in v["devices.arm_fw"].servos], ["yaw", "lift", "grip"])
        self.assertEqual(v["devices.arm_fw"].servos[1].ratio, 3)

    def test_unknown_board(self):
        self.assertIn("FIRMWARE_BOARD_UNKNOWN", codes(model(board="arduino-uno")))

    def test_pin_that_cannot_drive_a_servo(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(pins="[4, 0]")))  # GPIO 0 is a strapping pin

    def test_analog_pin_the_radio_takes(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(sources="[fw.imu(\"yaw\"), fw.analog(1), fw.analog(43)]")))

    def test_one_source_per_channel(self):
        self.assertIn("FIRMWARE_SOURCE_INVALID", codes(model(sources="[fw.imu(\"yaw\"), fw.analog(1)]")))

    def test_imu_angles(self):
        self.assertIn("FIRMWARE_SOURCE_INVALID", codes(model(sources="[fw.imu(\"heading\"), fw.analog(1), "
                                                                     "fw.analog(2)]")))

    def test_controller_must_name_every_servo(self):
        self.assertIn("FIRMWARE_CONTROLLER_SHAPE", codes(model().replace('fw.servo("grip"', 'fw.servo("claw"')))

    def test_an_unknown_bus_protocol(self):
        pwm = ('drv.pwm_servo(name: "180 deg servo", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg],\n'
               '                                       rate: 50 Hz)')
        bus = 'drv.bus_servo(name: "bus servo", protocol: "dynamixel_2", resolution: 4096, range: [-90 deg, 90 deg], rate: 100 Hz)'
        src = model()
        self.assertIn(pwm, src)
        self.assertIn("FIRMWARE_DRIVER_UNSUPPORTED", codes(src.replace(pwm, bus)))

    def test_map_and_system_for_different_robots(self):
        other = ("export @mechanics module m2 {\n    import std.mechanics as mech;\n"
                 "    export const arm = mech.chain(base: base, joints: [\n"
                 '        mech.revolute("yaw", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),\n'
                 '        mech.revolute("lift", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -90 deg, upper: 0 deg),\n'
                 '        mech.revolute("wrist", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg)\n'
                 "    ], tool: [50 mm, 0 mm, 0 mm]);\n}\n")
        src = model().replace("export @motion module cell", other + "export @motion module cell")
        src = src.replace("device.system(robot: m.arm,", "device.system(robot: m2.arm,").replace(
            'device.bind(joint: "lift", actuator: servo, channel: 1, ratio: 3, zero: 135 deg)]',
            'device.bind(joint: "lift", actuator: servo, channel: 1, ratio: 3, zero: 135 deg),\n'
            '        device.bind(joint: "wrist", actuator: small, channel: 2, zero: 0 deg)]').replace(
            "pins: [4, 5]", "pins: [4, 5, 6]")
        self.assertIn("FIRMWARE_MISMATCH", codes(src))

    def test_device_ratio_turns_the_servo_further(self):
        v = values(model())
        lift = v["devices.system"].bindings[1]
        self.assertAlmostEqual(lift.actuator_angle(-1.5707963267948966), -2.356194490192345)  # -90 x 3 + 135 deg
        self.assertAlmostEqual(lift.actuator_angle(0.0), 2.356194490192345)  # the other end of the servo's travel
        self.assertIn("through 3:1", lift.daponte_fmt())

    def test_ratio_beyond_the_servo_is_caught(self):
        src = model().replace("ratio: 3, zero: 135 deg", "ratio: 4, zero: 135 deg")
        self.assertIn("DEVICE_LIMIT_MISMATCH", codes(src))


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class ServoDriver(unittest.TestCase):
    """A PCA9685 on I2C when the board's own PWM runs out: pins become the driver's channels."""

    def pca(self, pins="[0, 1]", extra_pin="2", address=""):
        src = model(pins=pins).replace("system: system, pins:", "system: system, servo_driver: fw.pca9685(sda: 8, "
                                       f"scl: 9{address}), pins:")
        return src.replace("pin: 16, channel:", f"pin: {extra_pin}, channel:")

    def test_on_the_driver(self):
        v = values(self.pca())
        fw_ = v["devices.arm_fw"]
        self.assertEqual(fw_.servo_driver, (8, 9, 0x40))
        self.assertEqual([s.gpio for s in fw_.servos if s.driver == "pwm"], [0, 1, 2])  # the driver's channels
        files = firmware.arm_project(fw_, fw_.ck)
        main = next(t for n, t in files.items() if n.endswith("main.cpp"))
        self.assertIn("Adafruit_PWMServoDriver PCA(0x40)", main)
        self.assertIn("PCA.writeMicroseconds(s.gpio", main)
        self.assertIn("Wire.begin(8, 9)", main)
        self.assertNotIn("ledcAttachPin(OUT[i].gpio", main)
        ini = next(t for n, t in files.items() if n.endswith("platformio.ini"))
        self.assertIn("adafruit/Adafruit PWM Servo Driver Library@3.0.2", ini)

    def test_refused(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(self.pca(pins="[0, 16]")))  # channels are 0..15
        self.assertIn("FIRMWARE_PIN_INVALID", codes(self.pca(extra_pin="1")))  # two servos on channel 1
        self.assertIn("FIRMWARE_PIN_INVALID", codes(self.pca(address=", address: 200")))
        self.assertIn("FIRMWARE_PIN_INVALID", codes(self.pca().replace("sda: 8, scl: 9", "sda: 0, scl: 9")))  # strapping


class SameAsRehearsal(unittest.TestCase):
    def check(self, policy: str):
        v = values(model(policy=policy))
        run = v["glove.run"]
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_retarget.hpp").write_text(firmware.retarget_header(run.mapping), encoding="utf-8")
            rows = ", ".join("{" + ", ".join(str(x) for x in f) + "}" for f in FRAMES)
            Path(d, "h.cpp").write_text(HARNESS % {"n": 3, "frames": rows}, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-O1", "-o", str(Path(d, "h")), str(Path(d, "h.cpp"))], check=True,
                           cwd=d)
            out = subprocess.run([str(Path(d, "h"))], capture_output=True, text=True, check=True).stdout.splitlines()
        for (t, status, target, _), line in zip(run.rows, out):
            got = line.split()
            self.assertEqual(got[0], status, f"t = {t}")
            if target is not None:
                for want, have in zip(target, got[1:]):
                    self.assertAlmostEqual(float(have), want, places=9)
        self.assertEqual(len(out), len(run.rows))
        return run

    def test_hold(self):
        run = self.check("hold")
        self.assertIn("held", [r[1] for r in run.rows])

    def test_reject(self):
        run = self.check("reject")
        self.assertIn("rejected", [r[1] for r in run.rows])

    def test_clamp(self):
        run = self.check("clamp")
        self.assertIn("projected", [r[1] for r in run.rows])


def _platformio_ready() -> bool:
    home = Path(os.environ.get("PLATFORMIO_CORE_DIR", Path.home() / ".platformio"))
    try:
        import platformio  # noqa: F401
    except ImportError:
        return False
    return (home / "platforms").exists() and any(p.name.startswith("espressif32") for p in (home / "platforms").iterdir())


@unittest.skipUnless(_platformio_ready(), "PlatformIO with the espressif32 platform is not installed")
class BuildsOnTheToolchain(unittest.TestCase):
    def test_both_projects_compile(self):
        import sys

        r = check_text(model())
        ev = evaluate(r)
        vals = {s.qualified: x for s, x in ev.values}
        with tempfile.TemporaryDirectory() as d:
            for name, files in (("arm", firmware.arm_project(vals["devices.arm_fw"], r.checker)),
                                ("glove", firmware.glove_project(vals["devices.glove_fw"]))):
                root = Path(d, name)
                for rel, text in files.items():
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    (root / rel).write_text(text, encoding="utf-8")
                done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", str(root)],
                                      capture_output=True, text=True, timeout=1200)
                self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
