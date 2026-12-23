"""A left arm from its sleeve (tp.arm_imus side: "left", roadmap item 177d): the left sleeve's IMUs are reflected
across the body's middle before the joint angles are found, so the left robot arm (the right one mirrored, its
joints mirrored too) takes the same angles for a mirrored motion as the right takes for the motion itself; the
firmware does the same reflection on the board."""

import math
import random
import unittest

from helpers import check_text, evaluate, values
from test_teleop_imus import MAP, frame, limbs, random_q, random_quat

from daponte import firmware
from daponte.std_teleop import _qmul, mirror_left

LEFT = MAP.replace('hand: "hand",\n', 'hand: "hand", side: "left",\n')


class LeftArm(unittest.TestCase):
    def test_the_map_says_left(self):
        self.assertIn('side: "left"', LEFT)

    def test_a_mirrored_motion_sends_the_same_angles(self):
        rng = random.Random(5)
        cal = [random_quat(rng) for _ in range(3)]
        q = random_q(rng)
        q = [a * 0.4 for a in q]  # inside every joint's range
        moved = [_qmul(c, t) for c, t in zip(cal, limbs(q))]
        right = [frame(0, cal), frame(1, cal), frame(1, moved)]
        left = [frame(0, [mirror_left(x) for x in cal]), frame(1, [mirror_left(x) for x in cal]),
                frame(1, [mirror_left(x) for x in moved])]
        r = values(MAP.replace("FRAMES", str(right)))["tele.run"].rows
        l = values(LEFT.replace("FRAMES", str(left)))["tele.run"].rows
        self.assertEqual([row[1] for row in l], ["disengaged", "sent", "sent"])
        for a, b in zip(l[2][2], r[2][2]):
            self.assertAlmostEqual(a, b, places=9)
        for a, b in zip(r[2][2], q):
            self.assertAlmostEqual(a, b, delta=3e-4)  # (16384 counts of quaternion)

    def test_swinging_outward(self):
        # each arm swings 0.5 rad away from the body about the vertical: the right one toward -y, the left toward +y;
        # both robots' base joints turn the same way (the left's joint is mirrored, so that is outward for it too)
        level = [(1.0, 0.0, 0.0, 0.0)] * 3
        out_right = [(math.cos(0.25), 0.0, 0.0, -math.sin(0.25))] * 3
        out_left = [(math.cos(0.25), 0.0, 0.0, math.sin(0.25))] * 3
        r = values(MAP.replace("FRAMES", str([frame(1, level), frame(1, out_right)])))["tele.run"].rows
        l = values(LEFT.replace("FRAMES", str([frame(1, level), frame(1, out_left)])))["tele.run"].rows
        self.assertAlmostEqual(r[1][2][0], -0.5, delta=3e-4)
        self.assertAlmostEqual(l[1][2][0], r[1][2][0], places=9)

    def test_the_firmware_reflects_the_left_imus(self):
        flat = "[[0" + ", 0" * 12 + "]]"
        left = firmware.retarget_header(values(LEFT.replace("FRAMES", flat))["tele.map"])
        right = firmware.retarget_header(values(MAP.replace("FRAMES", flat))["tele.map"])
        line = "qs[s][1] = -qs[s][1]; qs[s][3] = -qs[s][3];"
        self.assertIn(line, left)
        self.assertNotIn(line, right)

    def test_only_left_or_right(self):
        r = check_text(MAP.replace('hand: "hand",\n', 'hand: "hand", side: "middle",\n').replace("FRAMES", "[[0" + ", 0" * 12 + "]]"))
        evaluate(r)
        self.assertIn("TELEOP_MAPPING_INVALID", r.diags.codes())


if __name__ == "__main__":
    unittest.main()
