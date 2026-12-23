"""Extrude up to a face (roadmap item 177c): `cad.extrude_to(sketch, part)` runs the sketch along its plane's normal
until it meets the part, even a curved face, and joins the two; a sketch that never meets the part is refused."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad

# a tube of radius 20 mm lying along x, its axis 40 mm up; a 10 x 6 mm post from the floor up to it
TUBE = ("    const tube = cad.extrude(cad.on(cad.circle(20 mm, x: 0 mm, y: 40 mm), plane: \"yz\", at: -30 mm), 60 mm);\n")


def cad(body: str) -> str:
    return wrap("@cad module p {\n    import std.cad as cad;\n" + TUBE + body + "\n}")


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class ExtrudeTo(unittest.TestCase):
    def test_post_up_to_a_curved_face(self):
        v = values(cad("    const post = cad.extrude_to(cad.rect(10 mm, 6 mm), tube);\n"
                       "    export const added = cad.volume(post) - cad.volume(tube);"))
        # the post rises to the tube's underside: z = 40 - sqrt(400 - y^2) mm, the same along x
        h = lambda y: 40 - math.sqrt(400 - y * y)  # noqa: E731
        n = 2000
        area = sum(h(-3 + 6 * (i + 0.5) / n) for i in range(n)) * 6 / n  # mm^2 across y, times 10 mm along x
        self.assertAlmostEqual(v["p.added"].n * 1e9, area * 10, delta=1.0)

    def test_a_sketch_that_misses(self):
        r = check_text(cad("    const post = cad.extrude_to(cad.rect(10 mm, 6 mm, x: 0 mm, y: 100 mm), tube);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["CAD_OPERATION_FAILED"])
        self.assertIn("must face the part", r.diags.items[0].help)


if __name__ == "__main__":
    unittest.main()
