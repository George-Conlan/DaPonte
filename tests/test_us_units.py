"""US length units: `inch` (because `in` is a reserved word) and `ft`."""

import unittest

from helpers import check_text, values, wrap


class UsUnits(unittest.TestCase):
    def test_inch_and_foot(self):
        v = values(wrap("export const a = 5 inch; export const b = 1 ft; export const c = 2 inch + 3 mm;"))
        self.assertAlmostEqual(v["a"].n, 0.127)
        self.assertAlmostEqual(v["b"].n, 0.3048)
        self.assertAlmostEqual(v["c"].n, 0.0538)
        self.assertAlmostEqual(values(wrap("export const f = 20 [inch/min];"))["f"].n, 0.0254 * 20 / 60)

    def test_in_is_still_reserved(self):
        self.assertTrue(check_text(wrap("const a = 5 in;")).diags.codes())


if __name__ == "__main__":
    unittest.main()
