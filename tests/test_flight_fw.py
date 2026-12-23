"""Flight-board firmware (roadmap item 156). The generated filter, ESC pulse and arming rule match their Python twins
step for step (compiled with the host's g++); one flight controller, written for a radio's sticks, flies in the
6-DOF simulation and builds into flight-board firmware, with the radio's own firmware beside it; the checks refuse a
board that cannot supply an input; and, with PlatformIO installed, both projects build for the ESP32."""

import math
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import firmware, flight_fw
from test_firmware import _platformio_ready

DRONE = """export @mechanics module air_m {
    import std.aerial as air;
    const rotor = air.rotor(diameter: 127 mm, ct: 0.11, cp: 0.045, max_speed: 30000 rpm);
    export const quad = air.multirotor(name: "5-inch quad", mass: 650 g, layout: "quad_x", arm: 110 mm, rotor: rotor);
    export const hop = air.fly_with(quad, controller: flight.artifact, climb: 1 m, duration: 6 s);
}
export @teleop module radio {
    import std.teleop as tp;
    export const sticks = tp.glove(name: "transmitter", calibration: "bench", channels: [
        tp.channel("thr", raw: [0, 4095], value: [0, 1]),
        tp.channel("ail", raw: [0, 4095], value: [-20 deg, 20 deg]),
        tp.channel("ele", raw: [0, 4095], value: [-20 deg, 20 deg]),
        tp.channel("arm", raw: [0, 4095], value: [0, 1])]);
}
export @control(rate: 400 Hz, max_input_age: 100 ms) module flight {
    import std.control as control;
    export record Motors { m1: Scalar; m2: Scalar; m3: Scalar; m4: Scalar; }
    export record State { ticks: Int; }
    export record Input { roll: Angle; pitch: Angle; roll_rate: AngularVelocity; pitch_rate: AngularVelocity;
                          yaw_rate: AngularVelocity; throttle: Scalar; target_roll: Angle; target_pitch: Angle;
                          age: Time; INPUT_EXTRA }
    export record Step { state: State; command: Motors; stale: Bool; }
    fn clip(x: Scalar) -> Scalar = if x < 0.0 { 0.0 } else { if x > 1.0 { 1.0 } else { x } };
    export const initial = State(ticks: 0);
    export fn tick(state: State, input: Input) -> Step {
        const lift = input.throttle;
        const r = -(0.6 * ((input.roll - input.target_roll) / 1 rad) + 0.1 * (input.roll_rate / 1 [rad/s]));
        const p = -(0.6 * ((input.pitch - input.target_pitch) / 1 rad) + 0.1 * (input.pitch_rate / 1 [rad/s]));
        const y = -0.05 * (input.yaw_rate / 1 [rad/s]);
        return Step(state: State(ticks: state.ticks + 1), stale: false,
                    command: Motors(m1: clip(lift + r - p + y), m2: clip(lift + r + p - y),
                                    m3: clip(lift - r + p + y), m4: clip(lift - r - p - y)));
    }
    /// Sticks gone stale: level out, a little under hover, and sink slowly.
    export fn on_stale(state: State) -> Step = Step(state: state, stale: true,
        command: Motors(m1: 0.3, m2: 0.3, m3: 0.3, m4: 0.3));
    export const artifact = control.controller();
}
export @device module board {
    import std.firmware as fw;
    export const fc = fw.flight(name: "quad_fc", board: "esp32-s3-devkitc-1", controller: flight.artifact,
        radio: radio.sticks, sticks: [fw.stick("throttle", channel: "thr"), fw.stick("target_roll", channel: "ail"),
                                      fw.stick("target_pitch", channel: "ele")],
        arm: "arm", escs: ESCS, imu: fw.mpu6050(sda: 8, scl: 9));
    export const tx = fw.glove(name: "quad_tx", board: "seeed_xiao_esp32s3", glove: radio.sticks, rate: 100 Hz,
        sources: [fw.analog(1), fw.analog(2), fw.analog(3), fw.analog(4)]);
}"""


def src(escs="[4, 5, 6, 7]", extra="") -> str:
    return wrap(DRONE.replace("ESCS", escs).replace("INPUT_EXTRA", extra))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class OneController(unittest.TestCase):
    def test_it_flies_in_the_simulation(self):
        hop = values(src())["air_m.hop"]
        self.assertIsNone(hop.crashed)
        self.assertAlmostEqual(hop.reached, 1.0, delta=0.05)

    def test_it_builds_into_firmware(self):
        r = check_text(src())
        ev = evaluate(r)
        vals = {s.qualified: x for s, x in ev.values}
        files = flight_fw.flight_project(vals["board.fc"], r.checker)
        main = files["src/main.cpp"]
        for want in ("arming.update(sw, thr,", "input.throttle = stick(p, 0,", "input.roll = filter.roll;",
                     "esc_write(3, daponte_flight::esc_pulse_us(step.command.m4, true));", "delay(3000);"):
            self.assertIn(want, main)
        self.assertIn("include/glove_packet.hpp", files)
        self.assertIn("GlovePacket", firmware.glove_project(vals["board.tx"])["src/main.cpp"])

    def test_refusals(self):
        self.assertIn("FIRMWARE_CONTROLLER_SHAPE", codes(src(extra="altitude: Length;")))  # no altimeter
        self.assertIn("FIRMWARE_MISMATCH", codes(src(escs="[4, 5, 6]")))
        self.assertIn("FIRMWARE_PIN_INVALID", codes(src(escs="[4, 5, 6, 8]")))  # GPIO 8 is the IMU's SDA
        self.assertIn("FIRMWARE_SOURCE_INVALID", codes(src().replace('arm: "arm"', 'arm: "aux"')))
        self.assertIn("FIRMWARE_SOURCE_INVALID", codes(src().replace('fw.stick("target_pitch"', 'fw.stick("pitch"')))


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class SameStepsInCpp(unittest.TestCase):
    def test_filter_pulse_and_arming(self):
        random.seed(4)
        imu = [[random.uniform(-2, 2), random.uniform(-2, 2), random.uniform(-1, 1), random.uniform(-3000, 3000),
                random.uniform(-3000, 3000), random.uniform(6000, 9000)] for _ in range(60)]
        arm_seq = [(False, 0.0, True, 0.0), (True, 0.5, True, 0.0), (False, 0.0, True, 0.0), (True, 0.0, True, 0.1),
                   (True, 0.6, True, 0.2), (True, 0.6, True, 1.2), (False, 0.0, True, 0.0), (True, 0.0, True, 0.0),
                   (True, 0.4, False, 0.0), (True, 0.0, True, 0.0)]
        rows = ",\n".join("{%s}" % ", ".join(repr(x) for x in r) for r in imu)
        arms = ",\n".join("{%d, %r, %d, %r}" % (a, b, c, d) for a, b, c, d in arm_seq)
        harness = """#include <stdio.h>
#include "daponte_flight.hpp"
static const double IMU[][6] = {%s};
struct A { int sw; double thr; int ok; double tilt; };
static const A ARM[] = {%s};
int main() {
    daponte_flight::Filter f;
    for (unsigned k = 0; k < sizeof IMU / sizeof IMU[0]; k++) {
        f.update(IMU[k][0], IMU[k][1], IMU[k][2], IMU[k][3], IMU[k][4], IMU[k][5], 0.0025);
        printf("%%.17g %%.17g %%.17g\\n", f.roll, f.pitch, f.yaw);
    }
    daponte_flight::Arming a;
    for (unsigned k = 0; k < sizeof ARM / sizeof ARM[0]; k++) {
        int why = a.update(ARM[k].sw, ARM[k].thr, ARM[k].ok, ARM[k].tilt);  // before printf reads a.armed
        printf("%%d %%d\\n", why, (int)a.armed);
    }
    for (int k = 0; k <= 10; k++) printf("%%.17g %%.17g\\n", daponte_flight::esc_pulse_us(k / 10.0, true),
                                         daponte_flight::esc_pulse_us(k / 10.0, false));
}
""" % (rows, arms)
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_flight.hpp").write_text(flight_fw.HEADER, encoding="utf-8")
            Path(d, "h.cpp").write_text(harness, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-ffp-contract=off", "-o", str(Path(d, "h")), str(Path(d, "h.cpp"))],
                           check=True, cwd=d)
            out = subprocess.run([str(Path(d, "h"))], capture_output=True, text=True, check=True).stdout.splitlines()
        f = flight_fw.Filter()
        for row, line in zip(imu, out):
            f.update(*row, 0.0025)
            for want, got in zip((f.roll, f.pitch, f.yaw), line.split()):
                self.assertAlmostEqual(want, float(got), places=12)
        a = flight_fw.Arming()
        for (sw, thr, ok, tilt), line in zip(arm_seq, out[len(imu):]):
            why = a.update(sw, thr, ok, tilt)
            self.assertEqual(line.split(), [str(why), str(int(a.armed))])
        reasons = [int(line.split()[0]) for line in out[len(imu):len(imu) + len(arm_seq)]]
        self.assertEqual(reasons, [0, 5, 0, 1, 0, 4, 0, 1, 3, 0])  # throttle up refuses; a crash and a lost link disarm
        for k, line in enumerate(out[len(imu) + len(arm_seq):]):
            on, off = (float(x) for x in line.split())
            self.assertAlmostEqual(on, flight_fw.esc_pulse_us(k / 10, True), places=12)
            self.assertEqual(off, 1000.0)


@unittest.skipUnless(_platformio_ready(), "PlatformIO with the espressif32 platform is not installed")
class BuildsOnTheToolchain(unittest.TestCase):
    def test_flight_board_and_radio(self):
        r = check_text(src())
        vals = {s.qualified: x for s, x in evaluate(r).values}
        for name, files in (("fc", flight_fw.flight_project(vals["board.fc"], r.checker)),
                            ("tx", firmware.glove_project(vals["board.tx"]))):
            with tempfile.TemporaryDirectory() as d:
                for rel, text in files.items():
                    (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                    (Path(d) / rel).write_text(text, encoding="utf-8")
                done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", d], capture_output=True,
                                      text=True, timeout=1800)
                self.assertEqual(done.returncode, 0, name + "\n" + done.stdout[-4000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
