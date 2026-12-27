"""Joining solids never loses one. Open CASCADE's joins can leave a solid out and report no error, so each join is
checked by its volume (roadmap item 200): a wheel's smooth twin spokes, four of whose seven pairs used to vanish."""

import unittest
from pathlib import Path

from helpers import values

WHEEL = (Path(__file__).resolve().parent / "fixtures" / "eval_std" / "cad_spokes.dp").read_text(encoding="utf-8")


class LostSolids(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(WHEEL)

    def cm3(self, name):
        return self.v[name].volume_m3() * 1e6

    def test_every_pair_of_spokes_is_there(self):
        # two spokes less what they share, seven pairs less what neighbours share, worked out by hand from the
        # kernel's own common volumes
        self.assertAlmostEqual(self.cm3("spokes"), 1590.15, delta=0.1)
        self.assertGreater(self.cm3("spokes"), 6 * self.cm3("one"))

    def test_the_wheel_is_the_same_whichever_way_it_is_joined(self):
        self.assertAlmostEqual(self.cm3("wheel"), self.cm3("whole"), delta=0.05)

    def test_a_pattern_of_one_is_the_part(self):
        self.assertGreater(self.cm3("one"), 200)


if __name__ == "__main__":
    unittest.main()
