"""Corners (roadmap item 177c): `cad.round_corners(sketch, radius:)` rounds every sharp corner of a sketch (a sketch
fillet), leaving joins that are already smooth; `edges: "convex"` picks a part's outside edges (a box's, a bore's
rim) and `"concave"` its inside corners (where a pocket's wall meets its floor), so a housing can be rounded all over
the way a casting is."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad


def cad(body: str) -> str:
    return wrap("@cad module p {\n    import std.cad as cad;\n" + body + "\n}")


def codes(src: str) -> list:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


POCKETED = ("    const block = cad.pocket(cad.extrude(cad.rect(40 mm, 30 mm), 10 mm), cad.rect(20 mm, 10 mm), "
            "name: \"tray\", depth: 4 mm);\n")


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class RoundCorners(unittest.TestCase):
    def test_rectangle_area(self):
        v = values(cad("    export const plate = cad.extrude(cad.round_corners(cad.rect(40 mm, 20 mm), radius: 5 mm), "
                       "10 mm);\n    export const vol = cad.volume(plate);"))
        expected = (40 * 20 - (4 - math.pi) * 25) * 10  # mm^3
        self.assertAlmostEqual(v["p.vol"].n * 1e9, expected, places=3)

    def test_smooth_joins_are_left_alone(self):
        # a D shape: two sharp corners, and two where the tangent arc joins smoothly
        d = ("cad.outline(start: [0 mm, 0 mm], segments: [cad.line(to: [30 mm, 0 mm]), "
             "cad.tangent(to: [30 mm, 20 mm]), cad.line(to: [0 mm, 20 mm])])")
        v = values(cad(f"    export const a = cad.volume(cad.extrude({d}, 1 mm));\n"
                       f"    export const b = cad.volume(cad.extrude(cad.round_corners({d}, radius: 3 mm), 1 mm));"))
        self.assertAlmostEqual((v["p.a"].n - v["p.b"].n) * 1e9, 2 * (1 - math.pi / 4) * 9, places=3)

    def test_on_another_plane(self):
        v = values(cad("    export const s = cad.extrude(cad.on(cad.round_corners(cad.rect(40 mm, 20 mm), radius: 5 mm), "
                       "plane: \"xz\", at: 5 mm), 10 mm);\n    export const vol = cad.volume(s);"))
        self.assertAlmostEqual(v["p.vol"].n * 1e9, (800 - (4 - math.pi) * 25) * 10, places=2)

    def test_refusals(self):
        self.assertEqual(codes(cad("    const s = cad.round_corners(cad.circle(10 mm), radius: 1 mm);")),
                         ["CAD_INVALID"])
        self.assertEqual(codes(cad("    const s = cad.round_corners(cad.rect(10 mm, 10 mm), radius: 6 mm);")),
                         ["CAD_OPERATION_FAILED"])
        self.assertEqual(codes(cad("    const s = cad.round_corners(cad.rect(10 mm, 10 mm), radius: 0 mm);")),
                         ["CAD_INVALID"])


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Convexity(unittest.TestCase):
    def counts(self, part_src: str) -> tuple:
        import cadquery as cq

        from daponte.cad_shapes import convexity

        v = values(cad(part_src))
        solid = v["p.block"].shape.val()
        kinds = convexity(solid, solid.Edges(), cq)
        return sum(k == "convex" for k in kinds.values()), sum(k == "concave" for k in kinds.values())

    def test_box_with_a_pocket(self):
        self.assertEqual(self.counts(POCKETED.replace("const block", "export const block")), (16, 8))

    def test_bore_rims_are_convex(self):
        src = "    export const block = cad.hole(cad.extrude(cad.rect(40 mm, 30 mm), 10 mm), x: 0 mm, y: 0 mm, " \
              "diameter: 8 mm, name: \"bore\");"
        self.assertEqual(self.counts(src), (14, 0))

    def test_cast_look(self):
        v = values(cad(POCKETED + "    export const outside = cad.fillet(block, edges: \"convex\", radius: 1 mm);\n"
                       "    export const inside = cad.fillet(block, edges: \"concave\", radius: 1 mm);\n"
                       "    export const v0 = cad.volume(block);\n    export const v1 = cad.volume(outside);\n"
                       "    export const v2 = cad.volume(inside);\n    export const kept = outside.features.tray.depth;"))
        self.assertLess(v["p.v1"].n, v["p.v0"].n)     # rounding outside edges removes material
        self.assertGreater(v["p.v2"].n, v["p.v0"].n)  # rounding inside corners adds it
        self.assertAlmostEqual(v["p.kept"].n, 0.004)  # features carry through

    def test_named_in_the_error(self):
        r = check_text(cad("    const b = cad.fillet(cad.box([10 mm, 10 mm, 10 mm]), edges: \"outside\", radius: 1 mm);"))
        self.assertEqual(r.diags.codes(), ["EDGE_SELECTION_INVALID"])
        self.assertIn('"convex"', r.diags.items[0].message)


if __name__ == "__main__":
    unittest.main()
