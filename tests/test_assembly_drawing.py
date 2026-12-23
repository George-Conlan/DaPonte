"""Assembly drawings (roadmap item 177e): a small assembly (a base plate, two identical posts, a cap) is drawn with
balloons and a parts list, and exploded. Identical parts are one item with their count; every item has one
balloon, none touching another; the exploded view moves each part out from the centre; a drawing set counts the
assembly drawing's two pages."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

try:
    import cadquery  # noqa: F401
    HAVE_CQ = True
except ImportError:  # pragma: no cover
    HAVE_CQ = False

from daponte import assembly_drawing as A

PARTS = """
    import std.cad as cad;
    import std.assembly as asm;
    export const plate = cad.box([80 mm, 40 mm, 6 mm]);
    export const post = cad.cylinder(radius: 5 mm, height: 30 mm);
    export const cap = cad.box([80 mm, 20 mm, 4 mm]);
    export const frame = asm.assembly([
        asm.place(plate, id: "plate"),
        asm.place(post, id: "post_left", at: [-30 mm, 0 mm, 18 mm]),
        asm.place(post, id: "post_right", at: [30 mm, 0 mm, 18 mm]),
        asm.place(cap, id: "cap", at: [0 mm, 0 mm, 35 mm])]);
"""

SHEET = """
    import std.drawing as drw;
    export const ad = drw.assembly_drawing(p.frame, name: "frame", title: "Frame", style: "blue");
    export const bp = drw.blueprint(p.plate, name: "plate");
    export const set = drw.drawing_set([bp], name: "frame_set", assemblies: [ad]);
"""


def src(sheet=SHEET):
    return wrap("@cad module p {" + PARTS + "}\n@cad module s {" + sheet + "}")


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class AssemblyDrawing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(src())
        cls.ad = cls.v["s.ad"].ad
        cls.pages = cls.ad.sheets()

    def test_items(self):
        got = [(num, name, len(insts)) for num, name, insts, _ in self.ad.items]
        self.assertEqual(got, [(1, "plate", 1), (2, "post", 2), (3, "cap", 1)])  # the two posts are one item
        self.assertEqual(self.v["s.ad"].daponte_member("parts"), 4.0)

    def test_balloons(self):
        nums = sorted(n for n, _, _ in self.ad.balloons)
        self.assertEqual(nums, [1, 2, 3])  # one balloon an item
        b = self.ad.balloons
        for i in range(len(b)):
            for j in range(i + 1, len(b)):
                self.assertGreaterEqual(math.dist(b[i][1:], b[j][1:]), 2 * A.BALLOON_R, (b[i], b[j]))

    def test_exploded(self):
        moved = dict((i.id, s.BoundingBox().center) for i, s in self.ad._shapes(True))
        still = dict((i.id, s.BoundingBox().center) for i, s in self.ad._shapes(False))
        # the cap is above the centre, so it moves up; the plate below it moves down
        self.assertGreater(moved["cap"].z, still["cap"].z)
        self.assertLess(moved["plate"].z, still["plate"].z)
        self.assertLess(moved["post_left"].x, still["post_left"].x)

    def test_pages_and_parts_list(self):
        self.assertEqual(len(self.pages), 2)
        svg = self.pages[0].svg("blue")
        for want in ("ITEM", "PART", "QTY", "MATERIAL", "post", "ASSEMBLY"):
            self.assertIn(want, svg)
        self.assertIn("EXPLODED VIEW", self.pages[1].svg())
        self.assertEqual(self.v["s.set"].daponte_member("pages"), 3.0)  # two for the assembly, one blueprint
        self.assertEqual(self.v["s.set"].styles, ["blue", "blue", "white"])

    def test_errors(self):
        for bad, code in (('drw.assembly_drawing(p.frame, name: "x", explode: 20)', "DRAWING_INVALID"),
                          ('drw.assembly_drawing(p.plate, name: "x")', "TYPE_MISMATCH")):
            r = check_text(src(f"    import std.drawing as drw;\n    export const x = {bad};"))
            if r.ok:
                evaluate(r)
            self.assertIn(code, r.diags.codes(), bad)


if __name__ == "__main__":
    unittest.main()
