"""CAN bus motor drives (roadmap item 157). The frames match the protocols' published layouts (an SDO download of 8 to
0x6060 on node 5 is 605: 2F 60 60 00 08 00 00 00; ODrive's identifier is node << 5 | command; MIT mode packs 16- and
12-bit fields); the generated C++ builds the same bytes and reads the same replies as the Python reference (host
g++); a body board drives one drive of each kind; the checks refuse what cannot work; and it builds for the ESP32."""

import math
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import can_proto as cp
from daponte.body_firmware import body_project
from test_firmware import _platformio_ready


class Frames(unittest.TestCase):
    def test_published_layouts(self):
        self.assertEqual(cp.sdo_write(5, 0x6060, 0, 8, 1), (0x605, bytes.fromhex("2F60600008000000")))
        self.assertEqual(cp.sdo_write(5, 0x6040, 0, 0x0F, 2), (0x605, bytes.fromhex("2B4060000F000000")))
        self.assertEqual(cp.nmt_start(5), (0x000, bytes([1, 5])))
        ident, data = cp.odrive_set_pos(3, 1.5)
        self.assertEqual(ident, 3 << 5 | 0x0C)
        self.assertEqual(data, struct.pack("<fhh", 1.5, 0, 0))
        self.assertEqual(cp.MIT_ENTER.hex(), "fffffffffffffffc")

    def test_cia402_setup_ends_enabled(self):
        frames = cp.cia402_setup(7)
        self.assertEqual([f[1][4] for f in frames[-3:]], [0x06, 0x07, 0x0F])  # shutdown, switch on, enable
        self.assertIn((0x000, bytes([1, 7])), frames)  # NMT start before enabling
        self.assertEqual(cp.cia402_target(7, -1000), (0x207, struct.pack("<i", -1000)))

    def test_mit_round_trip(self):
        random.seed(6)
        for _ in range(200):
            p, v, t = random.uniform(-12.5, 12.5), random.uniform(-50, 50), random.uniform(-18, 18)
            frame = cp.mit_command(p, v, 10, 1, t, 12.5, 50, 18)
            reply = bytes([3]) + frame[0:2] + bytes([frame[2], (frame[3] & 0xF0) | (frame[6] & 0x0F)]) + frame[7:8]
            back = cp.mit_parse(reply, 3, 12.5, 50, 18)
            self.assertAlmostEqual(back[0], p, delta=25 / 65535 + 1e-12)
            self.assertAlmostEqual(back[1], v, delta=100 / 4095 + 1e-12)
            self.assertAlmostEqual(back[2], t, delta=36 / 4095 + 1e-12)


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class SameBytesInCpp(unittest.TestCase):
    def test_header_matches_the_reference(self):
        harness = r"""#include <stdio.h>
#include "daponte_can.hpp"
using namespace daponte_can;
static void show(const Frame& f) { printf("%03X", (unsigned)f.id); for (int i = 0; i < f.len; i++) printf(" %02X", f.data[i]); printf("\n"); }
int main() {
    show(odrive_set_state(3, 8)); show(odrive_set_pos(3, -2.25f, 1.5f, -0.25f));
    show(mit_special(2, 0xFC)); show(mit_command(2, 1.234, -3.5, 50, 1.2, 4.5, 12.5, 50, 18));
    Frame fr[17]; int n = cia402_setup(5, fr); for (int i = 0; i < n; i++) show(fr[i]);
    show(cia402_target(5, -123456)); show(sync());
    Frame e; e.id = 3 << 5 | 9; e.len = 8; put_f32(e.data, 0.75f); put_f32(e.data + 4, -1.5f);
    float a, b; int ok = odrive_parse_estimates(e, 3, &a, &b);  // before printf reads a and b
    printf("%d %.9g %.9g\n", ok, a, b);
    Frame r; r.id = 0; r.len = 6; r.data[0] = 2; r.data[1] = 0x90; r.data[2] = 0x12; r.data[3] = 0x7F; r.data[4] = 0xF8;
    r.data[5] = 0x22; double p, v, t; mit_parse(r, 2, 12.5, 50, 18, &p, &v, &t); printf("%.12g %.12g %.12g\n", p, v, t);
    Frame q; q.id = 0x185; q.len = 4; put_u32(q.data, (uint32_t)-777); int32_t c; cia402_parse_actual(q, 5, &c);
    printf("%d\n", c);
}
"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_can.hpp").write_text(cp.HEADER, encoding="utf-8")
            Path(d, "h.cpp").write_text(harness, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-o", str(Path(d, "h")), str(Path(d, "h.cpp"))], check=True, cwd=d)
            out = subprocess.run([str(Path(d, "h"))], capture_output=True, text=True, check=True).stdout.splitlines()

        def fmt(f):
            return " ".join([f"{f[0]:03X}"] + [f"{b:02X}" for b in f[1]])

        want = [fmt(cp.odrive_set_state(3, 8)), fmt(cp.odrive_set_pos(3, -2.25, 1.5, -0.25)),
                fmt((2, cp.MIT_ENTER)), fmt((2, cp.mit_command(1.234, -3.5, 50, 1.2, 4.5, 12.5, 50, 18)))]
        want += [fmt(f) for f in cp.cia402_setup(5)] + [fmt(cp.cia402_target(5, -123456)), "080"]
        self.assertEqual(out[:len(want)], want)
        rest = out[len(want):]
        self.assertEqual(rest[0].split(), ["1", "0.75", "-1.5"])
        p, v, t = cp.mit_parse(bytes([2, 0x90, 0x12, 0x7F, 0xF8, 0x22]), 2, 12.5, 50, 18)
        for x, y in zip(rest[1].split(), (p, v, t)):
            self.assertAlmostEqual(float(x), y, places=10)
        self.assertEqual(rest[2], "-777")


ARM = """frame base;
export @mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("base", axis: "z", offset: [0 mm, 0 mm, 100 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg),
        mech.revolute("elbow", axis: "y", offset: [300 mm, 0 mm, 0 mm], lower: -140 deg, upper: 140 deg)
    ], tool: [250 mm, 0 mm, 0 mm]);
}
export @control(rate: 200 Hz, max_input_age: 100 ms) module drive {
    import std.control as control;
    export record Joints { base: Angle; shoulder: Angle; elbow: Angle; }
    export record State { at: Joints; }
    export record Input { target: Joints; age: Time; }
    export record Step { state: State; command: Joints; stale: Bool; }
    export const initial = State(at: Joints(base: 0 deg, shoulder: 0 deg, elbow: 0 deg));
    export fn tick(state: State, input: Input) -> Step = Step(state: State(at: input.target), command: input.target,
                                                              stale: false);
    export fn on_stale(state: State) -> Step = Step(state: state, command: state.at, stale: true);
    export const artifact = control.controller();
}
export @device module d {
    import std.driver as drv;
    import std.device as device;
    import std.firmware as fw;
    export const odrive = drv.can_servo(name: "ODrive S1 with a 9:1 planetary", protocol: "odrive",
                                        range: [-1600 deg, 1600 deg], rate: 200 Hz);
    export const ak = drv.can_servo(name: "AK80-9", protocol: "cubemars_mit", range: [-180 deg, 180 deg], rate: 200 Hz,
                                    MIT);
    export const servo = drv.can_servo(name: "CiA 402 servo drive", protocol: "cia402", range: [-180 deg, 180 deg],
                                       rate: 200 Hz, counts_per_rev: 131072);
    export const system = device.system(robot: m.arm, faults: device.fault_policy(disconnected: "stop",
        stale: "hold", rejected: "hold", driver_error: "stop"), bindings: [
        device.bind(joint: "base", actuator: odrive, channel: NODE, ratio: 9, zero: 0 deg),
        device.bind(joint: "shoulder", actuator: ak, channel: 2, zero: 0 deg),
        device.bind(joint: "elbow", actuator: servo, channel: 5, zero: 0 deg)]);
    export const body = fw.body(name: "can_arm", board: "BOARD", controller: drive.artifact, system: system CAN);
}"""


def model(mit="p_max: 12.5 rad, v_max: 50 [rad/s], t_max: 18 [N*m], kp: 40, kd: 1", node="1",
          board="esp32-s3-devkitc-1", can=", can: fw.can(tx: 5, rx: 6)") -> str:
    return wrap(ARM.replace("MIT", mit).replace("NODE", node).replace("BOARD", board).replace(" CAN", can))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class OnTheBody(unittest.TestCase):
    def build(self, **kw):
        r = check_text(model(**kw))
        ev = evaluate(r)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        fw = {s.qualified: x for s, x in ev.values}["d.body"]
        return body_project(fw, r.checker)

    def test_generated(self):
        files = self.build()
        main = files["src/main.cpp"]
        for want in ('#include "driver/twai.h"', "TWAI_TIMING_CONFIG_1MBITS", "daponte_can::odrive_set_pos",
                     "daponte_can::mit_command", "daponte_can::cia402_target", "can_on();", "can_monitor();"):
            self.assertIn(want, main)
        self.assertIn("include/daponte_can.hpp", files)

    def test_raw_units(self):
        v = values(model())
        self.assertEqual(v["d.servo"].raw(math.pi), (65536.0, "counts"))
        self.assertEqual(v["d.odrive"].raw(math.pi), (0.5, "turns"))

    def test_refusals(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(can="")))  # CAN drives, no bus
        self.assertIn("DEVICE_BINDING_INVALID", codes(model(mit="kp: 40")))  # MIT ranges are the model's
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(node="64")))  # ODrive ids are 6 bits
        self.assertIn("FIRMWARE_DRIVER_UNSUPPORTED", codes(model(board="pico", can=", can: fw.can(tx: 4, rx: 5)")))


@unittest.skipUnless(_platformio_ready(), "PlatformIO with the espressif32 platform is not installed")
class BuildsOnTheToolchain(unittest.TestCase):
    def test_esp32(self):
        r = check_text(model())
        fw = {s.qualified: x for s, x in evaluate(r).values}["d.body"]
        with tempfile.TemporaryDirectory() as d:
            for rel, text in body_project(fw, r.checker).items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", d], capture_output=True, text=True,
                                  timeout=1800)
            self.assertEqual(done.returncode, 0, done.stdout[-4000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
