"""Sketches on a part's face (roadmap item 177c): `cad.on_face(sketch, part, face:)` puts a sketch on the part's
outermost flat face facing that way, and each result is checked against the same solid made another way."""

import math
import unittest

from helpers import check_text, evaluate

try:
    import cadquery  # noqa: F401
    HAVE_CQ = True
except ImportError:  # pragma: no cover
    HAVE_CQ = False


def build(body: str):
    r = check_text("module t { export @cad module c {\n    import std.cad as cad;\n"
                   "    const base = cad.translate(cad.box([40 mm, 30 mm, 10 mm]), z: 5 mm);\n" + body + "\n} }")
    assert r.ok, [d.render() for d in r.diags.items]
    vals = {s.qualified: v for s, v in evaluate(r).values}
    return vals, r.diags.codes()


def box(s):
    bb = s.BoundingBox()
    return tuple(round(v, 6) for v in (bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax))


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class OnFace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v, _ = build('''
    export const boss = cad.union(base, cad.extrude(cad.on_face(cad.circle(5 mm, x: 10 mm, y: 0 mm), base,
                                                                face: "+z"), 6 mm));
    export const boss_ref = cad.union(base, cad.translate(cad.cylinder(radius: 5 mm, height: 6 mm), x: 10 mm, z: 13 mm));
    export const tab = cad.union(base, cad.extrude(cad.on_face(cad.rect(10 mm, 4 mm, x: 3 mm, y: 5 mm), base,
                                                               face: "-x"), 3 mm));
    export const front = cad.extrude(cad.on_face(cad.rect(6 mm, 4 mm, x: 7 mm, y: 2 mm), base, face: "-y"), 2 mm);
    export const xz = cad.extrude(cad.on(cad.rect(6 mm, 4 mm, x: 7 mm, y: 2 mm), plane: "xz", at: -15 mm), 2 mm);
    export const under = cad.extrude(cad.on_face(cad.rect(6 mm, 4 mm, x: 7 mm, y: 2 mm), base, face: "-z"), 2 mm);
    export const pocket = cad.cut(base, cad.extrude(cad.on_face(cad.rect(10 mm, 10 mm), base, face: "+z"), 8 mm,
                                                    symmetric: true));
    const step = cad.union(base, cad.translate(cad.box([10 mm, 30 mm, 10 mm]), x: 15 mm, z: 15 mm));
    export const on_top = cad.extrude(cad.on_face(cad.circle(2 mm, x: 15 mm, y: 0 mm), step, face: "+z"), 1 mm);
''')

    def test_a_boss_on_the_top(self):
        s, ref = self.v["c.boss"].shape.val(), self.v["c.boss_ref"].shape.val()
        self.assertAlmostEqual(s.Volume(), 40 * 30 * 10 + math.pi * 25 * 6, places=3)
        self.assertAlmostEqual(s.cut(ref).Volume() + ref.cut(s).Volume(), 0.0, places=3)  # the same solid

    def test_a_tab_on_a_side(self):
        # on the -x face, seen from outside: x runs along -Y, y up along Z
        s = self.v["c.tab"].shape.val().cut(self.v["c.boss_ref"].shape.val())  # the tab alone (and nothing of the base)
        self.assertEqual(box(s), (-23.0, -8.0, 3.0, -20.0, 2.0, 7.0))

    def test_the_front_face_is_the_xz_plane(self):
        a, b = self.v["c.front"].shape.val(), self.v["c.xz"].shape.val()
        self.assertEqual(box(a), box(b))
        self.assertEqual(box(a), (4.0, -17.0, 0.0, 10.0, -15.0, 4.0))

    def test_underneath(self):
        # on -z, seen from below: x along X, y along -Y, growing down
        self.assertEqual(box(self.v["c.under"].shape.val()), (4.0, -4.0, -2.0, 10.0, 0.0, 0.0))

    def test_a_pocket(self):
        self.assertAlmostEqual(self.v["c.pocket"].shape.val().Volume(), 40 * 30 * 10 - 10 * 10 * 4, places=3)

    def test_the_outermost_face(self):
        # the step's top at z = 20 is further out than the base's at z = 10
        self.assertEqual(box(self.v["c.on_top"].shape.val()), (13.0, -2.0, 20.0, 17.0, 2.0, 21.0))

    def test_no_flat_face_that_way(self):
        r = check_text('''module t { export @cad module c {
    import std.cad as cad;
    export const s = cad.extrude(cad.on_face(cad.circle(2 mm), cad.cylinder(radius: 10 mm, height: 5 mm), face: "+x"), 1 mm);
} }''')
        self.assertTrue(r.ok, [d.render() for d in r.diags.items])
        evaluate(r)
        self.assertIn("CAD_INVALID", r.diags.codes())
        self.assertIn("no flat face facing +x", " ".join(d.message for d in r.diags.items))


if __name__ == "__main__":
    unittest.main()
