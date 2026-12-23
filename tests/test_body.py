"""A body co-processor (roadmap item 144): fw.body, the brain-body link and the brain's generated Python client.
The client, the Python reference and the board's C++ agree byte for byte (checked with the host's g++); the client
refuses a target outside its joint's limits; the checks catch buses and servos that do not fit; and the firmware
builds on the ESP32 toolchain when it is installed."""

import importlib.util
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import body_link
from daponte.body_firmware import body_project
from test_firmware import _platformio_ready


def model(buses='[fw.bus(tx: 17, rx: 18, protocol: "feetech_sts"), fw.bus(tx: 15, rx: 16, protocol: "feetech_scs")]',
          hip='sts', target_hip="a_hip") -> str:
    return wrap(f"""frame base;
export @mechanics module m {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    fn leg(name: Text, y: Length) -> Branch = kin.branch(name, mount: [0 mm, y, 0 mm], tool: [60 mm, 0 mm, 0 mm],
        joints: [mech.revolute("hip", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -30 deg, upper: 30 deg),
                 mech.revolute("knee", axis: "y", offset: [40 mm, 0 mm, 0 mm], lower: 0 deg, upper: 120 deg)]);
    export const robot = kin.tree(base: base, body_mass: 1 kg, branches: [leg("a", 40 mm), leg("b", -40 mm)]);
}}
export @control(rate: 200 Hz, max_input_age: 100 ms) module drive {{
    import std.control as control;
    export record Joints {{ {target_hip}: Angle; a_knee: Angle; b_hip: Angle; b_knee: Angle; }}
    export record State {{ at: Joints; }}
    export record Input {{ target: Joints; age: Time; }}
    export record Step {{ state: State; command: Joints; stale: Bool; }}
    export const initial = State(at: Joints({target_hip}: 0 deg, a_knee: 60 deg, b_hip: 0 deg, b_knee: 60 deg));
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
                                     rate: 200 Hz);
    export const scs = drv.bus_servo(name: "SCS", protocol: "feetech_scs", resolution: 1024, range: [-150 deg, 150 deg],
                                     rate: 200 Hz);
    export const pwm = drv.pwm_servo(name: "PWM", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg], rate: 50 Hz);
    export const system = device.system(robot: m.robot, faults: device.fault_policy(disconnected: "stop",
        stale: "hold", rejected: "hold", driver_error: "stop"), bindings: [
        device.bind(joint: "a.hip", actuator: {hip}, channel: 1, zero: 0 deg),
        device.bind(joint: "a.knee", actuator: scs, channel: 1, zero: -60 deg),
        device.bind(joint: "b.hip", actuator: sts, channel: 2, zero: 0 deg),
        device.bind(joint: "b.knee", actuator: scs, channel: 2, zero: -60 deg)]);
    export const body = fw.body(name: "toy_body", board: "esp32-s3-devkitc-1", controller: drive.artifact,
                                system: system, buses: {buses});
}}""")


def codes(src):
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def project():
    r = check_text(model())
    ev = evaluate(r)
    fw = {s.qualified: x for s, x in ev.values}["d.body"]
    return fw, body_project(fw, r.checker)


def load_client(text: str, d: str):
    path = Path(d, "toy_body_link.py")
    path.write_text(text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("toy_body_link", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["toy_body_link"] = mod  # as `import` would: its dataclasses look themselves up there
    spec.loader.exec_module(mod)
    return mod


class Client(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.fw, self.files = project()
        self.c = load_client(self.files["brain/toy_body_link.py"], self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_joints_and_limits_from_the_robot(self):
        self.assertEqual(self.c.NAMES, ("a.hip", "a.knee", "b.hip", "b.knee"))
        self.assertAlmostEqual(self.c.JOINTS[1][2], math.radians(120))

    def test_same_bytes_as_the_reference(self):
        body = self.c.Body()
        q = {"a.hip": 0.1, "a.knee": 1.0, "b.hip": -0.2, "b.knee": 0.5}
        self.assertEqual(body.drive(q), body_link.command([0.1, 1.0, -0.2, 0.5], "drive", seq=1))
        self.assertEqual(body.emergency_stop(), body_link.command([0.0] * 4, "emergency_stop", seq=2))

    def test_refuses_before_sending(self):
        body = self.c.Body()
        with self.assertRaises(self.c.OutOfRange):
            body.drive({"a.hip": 1.0, "a.knee": 1.0, "b.hip": 0.0, "b.knee": 0.5})  # hip limit is 30 deg
        with self.assertRaises(self.c.MissingJoint):
            body.drive({"a.hip": 0.0})
        with self.assertRaises(self.c.OutOfRange):
            body.drive({"a.hip": float("nan"), "a.knee": 1.0, "b.hip": 0.0, "b.knee": 0.5})

    def test_reads_telemetry_in_pieces_and_drops_damage(self):
        good = body_link.telemetry(1 | 2, 7, [0.1, 0.2, 0.3, 0.4], [5, -6, 7, -8], [30, 31, 32, 33])
        bad = bytearray(good)
        bad[10] ^= 0xFF
        body = self.c.Body()
        got = body.read(b"\x00garbage" + good[:5]) + body.read(good[5:] + bytes(bad))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].seq, 7)
        self.assertEqual(got[0].flags, {"torque_on", "stale"})
        self.assertAlmostEqual(got[0].positions["b.knee"], 0.4, places=6)
        self.assertEqual(got[0].loads["a.knee"], -6)


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class LinkInCpp(unittest.TestCase):
    def test_board_and_brain_agree(self):
        cmd = body_link.command([0.1, 1.0, -0.2, 0.5], "drive", seq=42)
        damaged = bytearray(cmd)
        damaged[9] ^= 1
        feed = b"\xff\xa5" + cmd + bytes(damaged)
        harness = r"""#include <stdio.h>
#include "daponte_link.hpp"
using namespace daponte_link;
int main() {
    const unsigned char in[] = {%s};
    Reader r; Command c; int frames = 0;
    for (unsigned i = 0; i < sizeof in; i++)
        if (r.feed(in[i]) && parse_command(r.payload, r.length, 4, &c)) {
            frames++;
            printf("%%u %%u %%.6f %%.6f %%.6f %%.6f\n", c.mode, c.seq, c.target[0], c.target[1], c.target[2], c.target[3]);
        }
    printf("frames %%d bad %%u\n", frames, r.bad);
    float pos[4] = {0.1f, 0.2f, 0.3f, 0.4f}; int16_t load[4] = {5, -6, 7, -8}; uint8_t temp[4] = {30, 31, 32, 33};
    uint8_t p[64], f[80];
    int n = telemetry(p, 3, 7, 4, pos, load, temp);
    n = frame(f, p, n);
    for (int i = 0; i < n; i++) printf("%%02X", f[i]);
    printf("\n");
}
""" % ", ".join(str(b) for b in feed)
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_link.hpp").write_text(body_link.HEADER, encoding="utf-8")
            Path(d, "h.cpp").write_text(harness, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-o", str(Path(d, "h")), str(Path(d, "h.cpp"))], check=True, cwd=d)
            out = subprocess.run([str(Path(d, "h"))], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(out[0], "0 42 0.100000 1.000000 -0.200000 0.500000")
        self.assertEqual(out[1], "frames 1 bad 1")  # the damaged copy is dropped
        self.assertEqual(out[2], body_link.telemetry(3, 7, [0.1, 0.2, 0.3, 0.4], [5, -6, 7, -8], [30, 31, 32, 33])
                         .hex().upper())


class Checks(unittest.TestCase):
    def test_a_good_body(self):
        fw, files = project()
        self.assertEqual([len(b.servos) for b in fw.buses], [2, 2])
        self.assertIn("include/daponte_link.hpp", files)
        self.assertIn("bus1_to(q);", files["src/main.cpp"])

    def test_each_bus_names_its_protocol(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(buses="[fw.bus(tx: 17, rx: 18), fw.bus(tx: 15, rx: 16, "
                                                                  'protocol: "feetech_scs")]')))

    def test_one_bus_per_protocol(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(buses='[fw.bus(tx: 17, rx: 18, protocol: "feetech_sts"), '
                                                                'fw.bus(tx: 15, rx: 16, protocol: "feetech_sts")]')))

    def test_a_servo_no_bus_carries(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(buses='[fw.bus(tx: 17, rx: 18, protocol: "feetech_sts")]')))

    def test_pwm_servos_need_their_pins(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(model(hip="pwm")))  # a PWM servo on a body needs pins: [...]

    def test_the_controller_names_every_joint(self):
        self.assertIn("FIRMWARE_CONTROLLER_SHAPE", codes(model(target_hip="a_hips")))

    def test_same_id_on_two_buses_is_fine_but_not_on_one(self):
        self.assertEqual(codes(model()), [])
        src = model().replace('device.bind(joint: "b.hip", actuator: sts, channel: 2',
                              'device.bind(joint: "b.hip", actuator: sts, channel: 1')
        self.assertIn("DEVICE_CHANNEL_CONFLICT", codes(src))

    def test_named_buses_carry_both_protocols(self):
        # a robot wired by side: each bus carries STS and SCS servos, each in its own byte order
        src = model(buses='[fw.bus(name: "left", tx: 17, rx: 18), fw.bus(name: "right", tx: 15, rx: 16)]')
        src = src.replace('device.bind(joint: "a.hip", actuator: sts, channel: 1,',
                          'device.bind(joint: "a.hip", actuator: sts, bus: "left", channel: 1,')
        src = src.replace('device.bind(joint: "a.knee", actuator: scs, channel: 1,',
                          'device.bind(joint: "a.knee", actuator: scs, bus: "left", channel: 2,')
        src = src.replace('device.bind(joint: "b.hip", actuator: sts, channel: 2,',
                          'device.bind(joint: "b.hip", actuator: sts, bus: "right", channel: 1,')
        src = src.replace('device.bind(joint: "b.knee", actuator: scs, channel: 2,',
                          'device.bind(joint: "b.knee", actuator: scs, bus: "right", channel: 2,')
        r = check_text(src)
        ev = evaluate(r)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        fw = {s.qualified: x for s, x in ev.values}["d.body"]
        self.assertEqual([[(s.bus_id, s.big_endian) for s in b.servos] for b in fw.buses],
                         [[(1, False), (2, True)], [(1, False), (2, True)]])
        main = body_project(fw, r.checker)["src/main.cpp"]
        self.assertIn("sync_positions_each(bus0_buf, bus0_ids, pos, bus0_be, bus0_N)", main)
        self.assertIn("find_status(reply, got, s.id, s.be, &st)", main)  # replies found past an echo
        # torque comes on from the measured angles, never from the controller's start
        self.assertIn("controller.state.at.a_hip = position[0];", main)
        self.assertIn("if (!known) { monitor(); return; }", main)

    def test_a_named_bus_that_does_not_exist(self):
        src = model().replace('device.bind(joint: "a.hip", actuator: sts, channel: 1,',
                              'device.bind(joint: "a.hip", actuator: sts, bus: "front", channel: 1,')
        self.assertIn("FIRMWARE_PIN_INVALID", codes(src))

    def test_the_controller_keeps_its_joints_in_state_at(self):
        src = model().replace("export record State { at: Joints; }", "export record State { now: Joints; }")
        src = src.replace("State(at:", "State(now:").replace("command: state.at", "command: state.now")
        self.assertIn("FIRMWARE_CONTROLLER_SHAPE", codes(src))

    def test_an_unknown_bus_protocol(self):
        self.assertIn("FIRMWARE_DRIVER_UNSUPPORTED", codes(model(buses='[fw.bus(tx: 17, rx: 18, protocol: "can")]')))

    @unittest.skipUnless(_platformio_ready(), "PlatformIO with the espressif32 platform is not installed")
    def test_builds_on_the_toolchain(self):
        _, files = project()
        with tempfile.TemporaryDirectory() as d:
            for rel, text in files.items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", d], capture_output=True, text=True,
                                  timeout=1200)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
