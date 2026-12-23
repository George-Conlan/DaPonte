"""asm.place(..., orientation:): a part modelled flat, the way it prints, stood up in an assembly (found missing by
the arm project, roadmap item 133). Skipped without CadQuery."""

import unittest

from helpers import values
from test_assembly import cad, codes

from daponte import std_cad
from daponte.evaluator import fmt_value


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Orientation(unittest.TestCase):
    def test_standing_a_plate_up(self):
        # the 120 x 40 x 8 mm plate turned a quarter about X: its 40 mm width now stands vertical
        v = values(cad('export const up = asm.place(base, id: "up", orientation: rot_x(90 deg));'))
        bb = v["parts.up"].placed.shape.val().BoundingBox()
        self.assertAlmostEqual(bb.xlen, 120, places=6)
        self.assertAlmostEqual(bb.ylen, 8, places=6)
        self.assertAlmostEqual(bb.zlen, 40, places=6)
        self.assertIn("reoriented", fmt_value(v["parts.up"]))

    def test_features_turn_with_the_part(self):
        v = values(cad('export const up = asm.place(base, id: "up", orientation: rot_x(90 deg), at: [0 mm, 0 mm, 50 mm]);'))
        left = v["parts.up"].placed.features["left"]
        self.assertEqual([round(a, 9) + 0.0 for a in left.axis], [0.0, -1.0, 0.0])  # the bore now runs along Y
        self.assertAlmostEqual(left.x.n * 1000, -40, places=6)
        self.assertAlmostEqual(left.tool.BoundingBox().center.z, 50, places=6)  # its cut volume moved with it

    def test_a_sideways_feature_has_no_top_to_place_onto(self):
        src = cad('export const up = asm.place(base, id: "up", orientation: rot_x(90 deg));\n'
                  'export const p = asm.place(pin, id: "p", at: up.features.left);')
        self.assertIn("CAD_INVALID", codes(src))

    def test_clearance_uses_the_turned_shape(self):
        # stood up at the origin the plate cuts through the flat one; lifted 28 mm it sits on top of it (z 8..48)
        through = values(cad('export const up = asm.place(base, id: "up", orientation: rot_x(90 deg));\n'
                             'export const ok = asm.clear(asm.assembly([b, up]));'))
        above = values(cad('export const up = asm.place(base, id: "up", orientation: rot_x(90 deg), '
                           'at: [0 mm, 0 mm, 28 mm]);\nexport const ok = asm.clear(asm.assembly([b, up]));'))
        self.assertFalse(through["parts.ok"])
        self.assertTrue(above["parts.ok"])

    def test_only_a_rotation(self):
        self.assertIn("TYPE_MISMATCH", codes(cad('export const up = asm.place(base, id: "up", orientation: 90 deg);')))

    def test_z_only_orientation_is_not_reoriented(self):
        v = values(cad('export const up = asm.place(base, id: "up", orientation: rot_z(0 deg));'))
        self.assertNotIn("reoriented", fmt_value(v["parts.up"]))


if __name__ == "__main__":
    unittest.main()
