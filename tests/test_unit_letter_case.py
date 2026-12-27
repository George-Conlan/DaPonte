"""12 Mm is twelve million metres. In a file that also uses mm it is probably a slip of the shift key, so both compilers
warn (roadmap item 200). A file that never uses mm, such as a design in space, may use Mm freely."""

import unittest

from helpers import codes, wrap

CODE = "UNIT_LETTER_CASE"


class UnitLetterCase(unittest.TestCase):
    def test_a_slip_among_millimetres(self):
        self.assertEqual(codes(wrap("const w = 40 mm;\nconst d = 12 Mm;")), [CODE])
        self.assertEqual(codes(wrap("const v = 40 [mm/s];\nconst u = 12 [Mm/s];")), [CODE])
        self.assertEqual(codes(wrap("const t = 40 ms;\nconst u = 12 Ms;")), [CODE])
        self.assertEqual(codes(wrap("const t = 40 mA;\nconst u = 12 MA;")), [CODE])

    def test_megametres_alone_are_fine(self):
        self.assertEqual(codes(wrap("const orbit = 42 Mm;\nconst common = 1 km;")), [])

    def test_other_units_are_fine(self):
        self.assertEqual(codes(wrap("const w = 40 mm;\nconst p = 12 MPa;\nconst f = 3 MHz;")), [])


if __name__ == "__main__":
    unittest.main()
