"""Seven arm joints from three IMUs (tp.arm_imus): the shoulder from the upper arm's turn since calibration, the
elbow and forearm roll from the forearm's turn relative to the upper arm, the wrist from the hand's relative to the
forearm; the same arithmetic on the host and in the firmware's C++."""

import math
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values

from daponte import firmware
from daponte.std_teleop import _qmul, _qnorm, arm_angles


def _axis(axis, a):
    h = a / 2
    s = math.sin(h)
    return {"x": (math.cos(h), s, 0, 0), "y": (math.cos(h), 0, s, 0), "z": (math.cos(h), 0, 0, s)}[axis]


def limbs(q):
    """The three limbs' turns for joint angles q (base yaw, shoulder, upper roll, elbow, forearm roll, wrist pitch,
    wrist yaw), as the robot's chain composes them."""
    u = _qmul(_qmul(_axis("z", q[0]), _axis("y", q[1])), _axis("x", q[2]))
    f = _qmul(_qmul(u, _axis("y", q[3])), _axis("x", q[4]))
    h = _qmul(_qmul(f, _axis("y", q[5])), _axis("z", q[6]))
    return u, f, h


def random_q(rng):
    return [rng.uniform(-2.5, 2.5), rng.uniform(-1.4, 1.4), rng.uniform(-1.5, 1.5), rng.uniform(-1.4, 1.4),
            rng.uniform(-1.5, 1.5), rng.uniform(-1.4, 1.4), rng.uniform(-1.4, 1.4)]


def random_quat(rng):
    return _qnorm(tuple(rng.gauss(0, 1) for _ in range(4)))


class Arithmetic(unittest.TestCase):
    def test_round_trip(self):
        rng = random.Random(4)
        for _ in range(200):
            q = random_q(rng)
            cal = [random_quat(rng) for _ in range(3)]  # however each IMU sat when the clutch engaged
            reads = [_qmul(c, t) for c, t in zip(cal, limbs(q))]  # its turn since then, in its own frame
            got = arm_angles(*reads, cal)
            for a, b in zip(got, q):
                self.assertAlmostEqual(a, b, places=9)

    def test_at_calibration_everything_is_zero(self):
        cal = [(1.0, 0.0, 0.0, 0.0)] * 3
        self.assertTrue(all(abs(v) < 1e-12 for v in arm_angles(*cal, cal)))


MAP = '''module t {
    export @mechanics module m {
        import std.mechanics as mech;
        export frame world;
        const z = [0 mm, 0 mm, 0 mm];
        export const arm = mech.chain(base: world, joints: [
            mech.revolute("base", axis: "z", offset: z, lower: -150 deg, upper: 150 deg, mass: 0.1 kg, com: z),
            mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 100 mm], lower: -90 deg, upper: 90 deg,
                          mass: 0.1 kg, com: z),
            mech.revolute("upper_roll", axis: "x", offset: z, lower: -90 deg, upper: 90 deg, mass: 0.1 kg, com: z),
            mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -150 deg, upper: 150 deg,
                          mass: 0.1 kg, com: z),
            mech.revolute("forearm_roll", axis: "x", offset: z, lower: -90 deg, upper: 90 deg, mass: 0.1 kg, com: z),
            mech.revolute("wrist_pitch", axis: "y", offset: [180 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                          mass: 0.1 kg, com: z),
            mech.revolute("wrist_yaw", axis: "z", offset: z, lower: -60 deg, upper: 60 deg, mass: 0.1 kg, com: z)],
            tool: [100 mm, 0 mm, 0 mm], tool_axis: "x");
    }
    export @teleop module tele {
        import std.teleop as tp;
        export const hand = tp.glove(name: "sleeve", calibration: "none", channels: [
            tp.channel("button", raw: [0, 1], value: [0, 1]),
            tp.channel("upper_qw", raw: [-16384, 16384], value: [-1, 1]), tp.channel("upper_qx", raw: [-16384, 16384], value: [-1, 1]),
            tp.channel("upper_qy", raw: [-16384, 16384], value: [-1, 1]), tp.channel("upper_qz", raw: [-16384, 16384], value: [-1, 1]),
            tp.channel("fore_qw", raw: [-16384, 16384], value: [-1, 1]), tp.channel("fore_qx", raw: [-16384, 16384], value: [-1, 1]),
            tp.channel("fore_qy", raw: [-16384, 16384], value: [-1, 1]), tp.channel("fore_qz", raw: [-16384, 16384], value: [-1, 1]),
            tp.channel("hand_qw", raw: [-16384, 16384], value: [-1, 1]), tp.channel("hand_qx", raw: [-16384, 16384], value: [-1, 1]),
            tp.channel("hand_qy", raw: [-16384, 16384], value: [-1, 1]), tp.channel("hand_qz", raw: [-16384, 16384], value: [-1, 1])]);
        export const map = tp.retarget(glove: hand, robot: m.arm, clutch: "button", infeasible: "hold",
            joints: [tp.arm_imus(upper: "upper", forearm: "fore", hand: "hand",
                                 joints: ["base", "shoulder", "upper_roll", "elbow", "forearm_roll", "wrist_pitch",
                                          "wrist_yaw"])]);
        export const run = tp.rehearse(map, rate: 100 Hz, frames: FRAMES);
    }
}'''


def frame(button, quats):
    return [button] + [round(c * 16384) for qq in quats for c in qq]


class Rehearsal(unittest.TestCase):
    def test_calibrate_then_follow(self):
        rng = random.Random(9)
        cal = [random_quat(rng) for _ in range(3)]
        bend = [0, 0, 0, 0.6, 0, 0, 0]  # the elbow bent 0.6 rad
        moved = [_qmul(c, t) for c, t in zip(cal, limbs(bend))]
        frames = [frame(0, cal), frame(1, cal), frame(1, moved)]
        v = values(MAP.replace("FRAMES", str(frames)))
        rows = v["tele.run"].rows
        self.assertEqual(rows[0][1], "disengaged")
        self.assertEqual(rows[1][1], "sent")
        self.assertTrue(all(abs(a) < 1e-9 for a in rows[1][2]))  # engaging calibrates: straight out
        self.assertEqual(rows[2][1], "sent")
        self.assertAlmostEqual(rows[2][2][3], 0.6, delta=2e-4)  # the elbow (16384 counts of quaternion)
        self.assertTrue(all(abs(a) < 2e-4 for k, a in enumerate(rows[2][2]) if k != 3))

    def test_refused(self):
        bad = MAP.replace('forearm: "fore"', 'forearm: "elbow"').replace("FRAMES", "[[0" + ", 0" * 12 + "]]")
        r = check_text(bad)
        self.assertTrue(r.ok)
        evaluate(r)
        self.assertIn("TELEOP_MAPPING_INVALID", r.diags.codes())
        self.assertIn("elbow_qw", " ".join(d.message for d in r.diags.items))


@unittest.skipUnless(shutil.which("g++") or shutil.which("clang++"), "needs a C++ compiler")
class SameInCpp(unittest.TestCase):
    def test_the_firmwares_arithmetic(self):
        v = values(MAP.replace("FRAMES", "[[0" + ", 0" * 12 + "]]"))
        header = firmware.retarget_header(v["tele.map"])
        rng = random.Random(11)
        cases = []
        for _ in range(50):
            q = random_q(rng)
            cal = [random_quat(rng) for _ in range(3)]
            reads = [_qmul(c, t) for c, t in zip(cal, limbs(q))]
            cases.append((reads, cal, arm_angles(*reads, cal)))
        body = []
        for reads, cal, _ in cases:
            body.append("    { double q[3][4] = {" + ", ".join("{" + ", ".join(repr(c) for c in r) + "}" for r in reads)
                        + "}; double c[3][4] = {" + ", ".join("{" + ", ".join(repr(x) for x in k) + "}" for k in cal)
                        + "}; double o[7]; daponte_teleop::arm_angles(q, c, o);"
                        + " for (int i = 0; i < 7; i++) printf(\"%.12f \", o[i]); printf(\"\\n\"); }")
        prog = "#include <stdio.h>\n#include <stdint.h>\n" + header + "\nint main() {\n" + "\n".join(body) + "\n}\n"
        with tempfile.TemporaryDirectory() as d:
            Path(d, "t.cpp").write_text(prog, encoding="utf-8")
            cxx = shutil.which("g++") or shutil.which("clang++")
            subprocess.run([cxx, "-std=c++11", "-O1", "-o", str(Path(d, "t")), str(Path(d, "t.cpp"))], check=True)
            out = subprocess.run([str(Path(d, "t"))], capture_output=True, text=True, check=True).stdout.splitlines()
        for (_, _, want), line in zip(cases, out):
            for a, b in zip(want, line.split()):
                self.assertAlmostEqual(float(b), a, places=9)


if __name__ == "__main__":
    unittest.main()
