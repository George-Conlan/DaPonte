"""Feetech SCS/STS serial-bus servos in generated firmware (roadmap item 141). The packets follow Feetech's
published examples; the generated C++ builds the same bytes as the Python reference (checked with the host's g++);
and a bus-servo arm's firmware builds on the ESP32 toolchain when it is installed."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values

from daponte import feetech, firmware
from test_firmware import _platformio_ready, codes, model

BUS = ('drv.bus_servo(name: "STS3032", protocol: "PROTO", resolution: 4096, range: [-180 deg, 180 deg], '
       'rate: 100 Hz)')


def bus_model(proto="feetech_sts", lift_proto=None, ids=(1, 2), bus="bus: fw.bus(tx: 17, rx: 18)") -> str:
    src = model().replace("pins: [4, 5], ", "")
    src = src.replace('export const servo = drv.pwm_servo(name: "270 deg servo", pulse: [500 us, 2500 us], '
                      'range: [-135 deg, 135 deg],\n                                       rate: 50 Hz);',
                      "export const servo = " + BUS.replace("PROTO", lift_proto or proto) + ";\n    export const yaw_servo = "
                      + BUS.replace("PROTO", proto) + ";")
    src = src.replace('device.bind(joint: "yaw", actuator: small, channel: 0, zero: 0 deg)',
                      f'device.bind(joint: "yaw", actuator: yaw_servo, channel: {ids[0]}, zero: 0 deg)')
    src = src.replace('device.bind(joint: "lift", actuator: servo, channel: 1, ratio: 3, zero: 135 deg)',
                      f'device.bind(joint: "lift", actuator: servo, channel: {ids[1]}, zero: 45 deg)')
    return src.replace("extra: [fw.servo", (bus + ", " if bus else "") + "extra: [fw.servo")


class Packets(unittest.TestCase):
    def test_the_makers_read_example(self):
        # Feetech's manual: read 2 bytes of present position (address 0x38) from servo 1
        self.assertEqual(feetech.packet(1, feetech.READ, [0x38, 2]), bytes.fromhex("FFFF0104023802BE"))

    def test_byte_order(self):
        sts = feetech.sync_positions([1], [0x0800], big_endian=False)
        scs = feetech.sync_positions([1], [0x0200], big_endian=True)
        self.assertEqual(sts[7:10], bytes([1, 0x00, 0x08]))  # STS: low byte first
        self.assertEqual(scs[7:10], bytes([1, 0x02, 0x00]))  # SCS: high byte first
        self.assertEqual(sts[2:7], bytes([0xFE, 7, 0x83, 42, 2]))  # broadcast sync write of goal positions

    def test_checksum(self):
        p = feetech.sync_torque([1, 2, 3], on=True)
        self.assertEqual(p[-1], ~sum(p[2:-1]) & 0xFF)


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class SameBytesInCpp(unittest.TestCase):
    def test_generated_header_matches_the_reference(self):
        harness = r"""#include <stdio.h>
#include "daponte_feetech.hpp"
using namespace daponte_feetech;
static void show(const uint8_t* b, int n) { for (int i = 0; i < n; i++) printf("%02X", b[i]); printf("\n"); }
int main() {
    uint8_t b[64]; uint8_t ids[3] = {1, 7, 12}; uint16_t pos[3] = {0, 2048, 4095};
    show(b, sync_positions(b, ids, pos, 3, false));
    show(b, sync_positions(b, ids, pos, 3, true));
    show(b, sync_torque(b, ids, 3, false));
    show(b, read_status(b, 7));
    uint8_t reply[14] = {0xFF, 0xFF, 7, 10, 0, 0x34, 0x12, 0, 0, 0x05, 0x04, 74, 41, 0};
    reply[13] = checksum(reply, 13);
    Status s; bool ok = parse_status(reply, 14, 7, false, &s);
    printf("%d %u %d %u %u\n", ok, s.position, s.load, s.voltage, s.temperature);
    reply[13] ^= 1;
    printf("%d\n", parse_status(reply, 14, 7, false, &s));
    reply[13] ^= 1;
    uint8_t echoed[64]; int k = read_status(echoed, 7);  // our own request comes back first on an echoing bus
    for (int i = 0; i < 14; i++) echoed[k + i] = reply[i];
    printf("%d %u\n", find_status(echoed, k + 14, 7, false, &s), s.position);
    uint16_t mixed[2] = {0x1234, 0x0102}; bool be[2] = {false, true};
    show(b, sync_positions_each(b, ids, mixed, be, 2));
}
"""
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_feetech.hpp").write_text(feetech.HEADER, encoding="utf-8")
            Path(d, "h.cpp").write_text(harness, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-o", str(Path(d, "h")), str(Path(d, "h.cpp"))], check=True, cwd=d)
            out = subprocess.run([str(Path(d, "h"))], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out[0], feetech.sync_positions([1, 7, 12], [0, 2048, 4095], False).hex().upper())
        self.assertEqual(out[1], feetech.sync_positions([1, 7, 12], [0, 2048, 4095], True).hex().upper())
        self.assertEqual(out[2], feetech.sync_torque([1, 7, 12], False).hex().upper())
        self.assertEqual(out[3], feetech.read_status(7).hex().upper())
        # position 0x1234, load 0x405 = 5 the other way (bit 10), 7.4 V, 41 C; a damaged reply is refused
        self.assertEqual(out[4:9], ["1", str(0x1234), "-5", "74", "41"])
        self.assertEqual(out[9], "0")
        self.assertEqual(out[10:12], ["1", str(0x1234)])  # found past the echoed request
        self.assertEqual(out[12], feetech.sync_positions_each([1, 7], [0x1234, 0x0102], [False, True]).hex().upper())


class BusFirmware(unittest.TestCase):
    def test_a_bus_arm_builds_its_header(self):
        r = check_text(bus_model())
        ev = evaluate(r)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        fw = {s.qualified: x for s, x in ev.values}["devices.arm_fw"]
        self.assertEqual(fw.bus, (17, 18, 1000000))
        self.assertEqual([(s.field, s.driver, s.bus_id) for s in fw.servos],
                         [("yaw", "bus", 1), ("lift", "bus", 2), ("grip", "pwm", 0)])
        files = firmware.arm_project(fw, r.checker)
        self.assertIn("include/daponte_feetech.hpp", files)
        self.assertIn("daponte_feetech::sync_positions", files["src/main.cpp"])
        self.assertIn("BUS_BIG_ENDIAN = false", files["src/main.cpp"])

    def test_needs_a_bus(self):
        self.assertIn("FIRMWARE_PIN_INVALID", codes(bus_model(bus="")))

    def test_two_servos_one_id(self):
        self.assertIn("DEVICE_CHANNEL_CONFLICT", codes(bus_model(ids=(3, 3))))  # a bus servo's channel is its id

    def test_scs_and_sts_on_one_bus(self):
        self.assertIn("FIRMWARE_DRIVER_UNSUPPORTED", codes(bus_model(lift_proto="feetech_scs")))

    def test_an_unknown_protocol(self):
        self.assertIn("FIRMWARE_DRIVER_UNSUPPORTED", codes(bus_model(proto="dynamixel_2")))

    @unittest.skipUnless(_platformio_ready(), "PlatformIO with the espressif32 platform is not installed")
    def test_builds_on_the_toolchain(self):
        r = check_text(bus_model(proto="feetech_scs"))
        fw = {s.qualified: x for s, x in evaluate(r).values}["devices.arm_fw"]
        with tempfile.TemporaryDirectory() as d:
            for rel, text in firmware.arm_project(fw, r.checker).items():
                (Path(d) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / rel).write_text(text, encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "platformio", "run", "-d", d], capture_output=True, text=True,
                                  timeout=1200)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
