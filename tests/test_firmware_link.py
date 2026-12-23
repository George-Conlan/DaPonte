"""Two arms and two sleeves sharing the air (roadmap item 177d): each sleeve's packets carry its link number
(fw.glove link:), and each arm (fw.arm link:) takes only the packets carrying its own; 0 when not given."""

import unittest

from helpers import values
from test_firmware import codes, model

from daponte import firmware


def linked(arm: int, glove: int) -> str:
    return (model().replace("        system: system, pins:", f"        link: {arm}, system: system, pins:")
            .replace("rate: 100 Hz,\n        sources:", f"rate: 100 Hz, link: {glove},\n        sources:"))


class Link(unittest.TestCase):
    def test_each_side_carries_its_number(self):
        v = values(linked(1, 1))
        self.assertEqual((v["devices.arm_fw"].link, v["devices.glove_fw"].link), (1, 1))
        arm = firmware.arm_project(v["devices.arm_fw"], v["devices.arm_fw"].ck)["src/main.cpp"]
        glove = firmware.glove_project(v["devices.glove_fw"])["src/main.cpp"]
        self.assertIn("if (p.link != 1) return;", arm)  # another arm's sleeve: ignored
        self.assertIn("p.link = 1;", glove)

    def test_zero_when_not_given(self):
        v = values(model())
        self.assertEqual((v["devices.arm_fw"].link, v["devices.glove_fw"].link), (0, 0))

    def test_the_packet_says_so(self):
        v = values(model())
        header = firmware.glove_project(v["devices.glove_fw"])["include/glove_packet.hpp"]
        self.assertIn("uint8_t link;", header)
        self.assertIn("PACKET_VERSION = 2", header)

    def test_a_byte(self):
        self.assertIn("FIRMWARE_LINK_INVALID", codes(linked(300, 0)))


if __name__ == "__main__":
    unittest.main()
