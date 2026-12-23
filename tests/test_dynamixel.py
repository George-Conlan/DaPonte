"""Dynamixel protocol 2.0 servos in generated firmware (roadmap item 148). The packets match ROBOTIS's published
examples (CRC-16 included); byte stuffing goes in and comes out again; the generated C++ builds the same bytes as
the Python reference and reads a stuffed, echoed reply (checked with the host's g++); Dynamixel and Feetech servos
are kept off one bus; and a Dynamixel arm's firmware builds on the ESP32 toolchain when it is installed."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate

from daponte import dynamixel as dxl
from daponte import firmware
from test_feetech import bus_model
from test_firmware import _platformio_ready, codes


class Packets(unittest.TestCase):
    def test_the_makers_examples(self):
        # ROBOTIS's protocol 2.0 manual: ping servo 1, and write 512 to goal position (116) of servo 1
        self.assertEqual(dxl.packet(1, [0x01]), bytes.fromhex("FFFFFD0001030001194E"))
        self.assertEqual(dxl.packet(1, [0x03, 0x74, 0x00, 0x00, 0x02, 0x00, 0x00]),
                         bytes.fromhex("FFFFFD0001090003740000020000CA89"))

    def test_stuffing_round_trip(self):
        body = [0x55, 0, 0xFF, 0xFF, 0xFD, 0x01, 0xFF, 0xFF, 0xFD, 0xFD]
        self.assertEqual(dxl.stuff(body), [0x55, 0, 0xFF, 0xFF, 0xFD, 0xFD, 0x01, 0xFF, 0xFF, 0xFD, 0xFD, 0xFD])
        self.assertEqual(dxl.unstuff(dxl.stuff(body)), body)

    def test_sync_write(self):
        p = dxl.sync_positions([1, 2], [2048, 4095])
        self.assertEqual(p[4], 0xFE)  # broadcast
        self.assertEqual(list(p[7:12]), [0x83, 116, 0, 4, 0])  # sync write, goal position, four bytes each
        self.assertEqual(list(p[12:17]), [1, 0x00, 0x08, 0, 0])  # low byte first
        self.assertEqual(int.from_bytes(p[-2:], "little"), dxl.crc16(p[:-2]))


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "no C++ compiler")
class SameBytesInCpp(unittest.TestCase):
    def test_generated_header_matches_the_reference(self):
        reply = dxl.status_reply(7, position=0x01FDFFFF, load=-25, voltage=118, temperature=41)
        stuffed = dxl.status_reply(7, position=0x0123, load=0, velocity=0x01FDFFFF)
        harness = r"""#include <stdio.h>
#include "daponte_dxl.hpp"
using namespace daponte_dxl;
static void show(const uint8_t* b, int n) { for (int i = 0; i < n; i++) printf("%02X", b[i]); printf("\n"); }
int main() {
    uint8_t b[64]; uint8_t ids[3] = {1, 7, 12}; uint16_t pos[3] = {0, 2048, 4095};
    show(b, sync_positions(b, ids, pos, 3, false));
    show(b, sync_torque(b, ids, 3, true));
    show(b, read_status(b, 7));
    uint8_t r1[] = {R1}, r2[] = {R2};
    Status s;
    bool ok = parse_status(r1, sizeof r1, 7, false, &s);  // before printf reads s: its arguments have no order
    printf("%d %u %d %u %u\n", ok, s.position, s.load, s.voltage, s.temperature);
    ok = parse_status(r2, sizeof r2, 7, false, &s);
    printf("%d %u\n", ok, s.position);
    r2[sizeof r2 - 1] ^= 1;
    printf("%d\n", parse_status(r2, sizeof r2, 7, false, &s));
    uint8_t echoed[96]; int k = read_status(echoed, 7);  // our own request comes back first on an echoing bus
    for (unsigned i = 0; i < sizeof r1; i++) echoed[k + i] = r1[i];
    printf("%d\n", find_status(echoed, k + sizeof r1, 7, false, &s));
}
""".replace("R1", ", ".join(str(x) for x in reply)).replace("R2", ", ".join(str(x) for x in stuffed))
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_dxl.hpp").write_text(dxl.HEADER, encoding="utf-8")
            Path(d, "h.cpp").write_text(harness, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-o", str(Path(d, "h")), str(Path(d, "h.cpp"))], check=True, cwd=d)
            out = subprocess.run([str(Path(d, "h"))], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out[0], dxl.sync_positions([1, 7, 12], [0, 2048, 4095]).hex().upper())
        self.assertEqual(out[1], dxl.sync_torque([1, 7, 12], True).hex().upper())
        self.assertEqual(out[2], dxl.read_status(7).hex().upper())
        self.assertEqual(len(stuffed), 7 + 2 + dxl.STATUS_BYTES + 2 + 1)  # the velocity's FF FF FD was stuffed
        self.assertEqual(out[3:8], ["1", "65535", "-25", "118", "41"])  # a position past 16 bits is held at the top
        self.assertEqual(out[8:10], ["1", str(0x0123)])  # read through the stuffing
        self.assertEqual(out[10], "0")  # a damaged CRC is refused
        self.assertEqual(out[11], "1")


def dxl_model(**kw) -> str:
    return bus_model(proto="dynamixel2", **kw)


class BusFirmware(unittest.TestCase):
    def test_a_dynamixel_arm(self):
        r = check_text(dxl_model())
        ev = evaluate(r)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        fw = {s.qualified: x for s, x in ev.values}["devices.arm_fw"]
        files = firmware.arm_project(fw, r.checker)
        self.assertIn("include/daponte_dxl.hpp", files)
        self.assertNotIn("include/daponte_feetech.hpp", files)
        self.assertIn("daponte_dxl::sync_positions", files["src/main.cpp"])
        self.assertIn("Dynamixel protocol 2.0", files["src/main.cpp"])

    def test_not_on_a_feetech_bus(self):
        self.assertIn("FIRMWARE_DRIVER_UNSUPPORTED", codes(dxl_model(lift_proto="feetech_sts")))

    @unittest.skipUnless(_platformio_ready(), "PlatformIO with the espressif32 platform is not installed")
    def test_builds_on_the_toolchain(self):
        r = check_text(dxl_model())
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
