"""Holes for screws (roadmap item 177c): `cad.hole` blind with a drill point, counterbored and countersunk, each
checked against the same cut made by hand, and called out on a blueprint as one hole."""

import math
import unittest

from helpers import check_text, evaluate

try:
    import cadquery as cq
    HAVE_CQ = True
except ImportError:  # pragma: no cover
    HAVE_CQ = False


def build(body: str):
    r = check_text("module t { export @cad module c {\n    import std.cad as cad;\n"
                   "    const plate = cad.translate(cad.box([40 mm, 30 mm, 10 mm]), z: 5 mm);\n" + body + "\n} }")
    assert r.ok, [d.render() for d in r.diags.items]
    vals = {s.qualified: v for s, v in evaluate(r).values}
    return vals, r


def same(a, b):
    return a.cut(b).Volume() + b.cut(a).Volume()


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Holes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v, _ = build('''
    export const blind = cad.hole(plate, x: 5 mm, y: 0 mm, diameter: 5 mm, depth: 6 mm, name: "tapped");
    export const cbore = cad.hole(plate, x: -5 mm, y: 3 mm, diameter: 3.4 mm, counterbore: 6.5 mm,
                                  counterbore_depth: 3.4 mm, name: "m3");
    export const csk = cad.hole(plate, x: 0 mm, y: 0 mm, diameter: 3.4 mm, countersink: 6.4 mm, name: "flat");
    export const four = cad.hole(cad.hole(cad.hole(cad.hole(plate,
        x: -15 mm, y: -10 mm, diameter: 3.4 mm, counterbore: 6.5 mm, counterbore_depth: 3.4 mm, name: "a"),
        x: 15 mm, y: -10 mm, diameter: 3.4 mm, counterbore: 6.5 mm, counterbore_depth: 3.4 mm, name: "b"),
        x: -15 mm, y: 10 mm, diameter: 3.4 mm, counterbore: 6.5 mm, counterbore_depth: 3.4 mm, name: "c"),
        x: 15 mm, y: 10 mm, diameter: 3.4 mm, counterbore: 6.5 mm, counterbore_depth: 3.4 mm, name: "d");
    export const tapped = cad.hole(plate, x: 10 mm, y: 5 mm, thread: "M3", depth: 6 mm, name: "t");
    export const tapped_thru = cad.hole(cad.hole(plate, x: -10 mm, y: 0 mm, thread: "M4", name: "t1"),
                                        x: 10 mm, y: 0 mm, thread: "M4", name: "t2");
    export const fine = cad.hole(plate, x: 0 mm, y: 0 mm, thread: "M8x1", name: "f");
    export const side = cad.hole(plate, x: 4 mm, y: 5 mm, thread: "M3", depth: 8 mm, face: "+x", name: "s");
    export const front = cad.hole(plate, x: -6 mm, y: 5 mm, diameter: 3.4 mm, counterbore: 6.5 mm,
                                  counterbore_depth: 3 mm, face: "-y", name: "fr");
    export const pattern = cad.holes(plate, at: [[-15 mm, -10 mm], [15 mm, -10 mm], [-15 mm, 10 mm], [15 mm, 10 mm]],
                                     diameter: 3.4 mm, counterbore: 6.5 mm, counterbore_depth: 3.4 mm, name: "m3");
    export const m3_3 = pattern.features.m3_3.x;
    export const under = cad.hole(plate, x: 7 mm, y: 2 mm, diameter: 4 mm, depth: 5 mm, face: "-z", name: "u");
''')
        cls.plate = cq.Solid.makeBox(40, 30, 10, cq.Vector(-20, -15, 0))

    def test_blind_hole_with_a_drill_point(self):
        tip = 2.5 / math.tan(math.radians(59))
        ref = self.plate.cut(cq.Solid.makeCylinder(2.5, 6, cq.Vector(5, 0, 4))) \
            .cut(cq.Solid.makeCone(0, 2.5, tip, cq.Vector(5, 0, 4 - tip)))
        s = self.v["c.blind"].shape.val()
        self.assertAlmostEqual(same(s, ref), 0.0, places=4)
        self.assertAlmostEqual(s.Volume(), 12000 - math.pi * 6.25 * 6 - math.pi * 6.25 * tip / 3, places=3)
        self.assertAlmostEqual(self.v["c.blind"].features["tapped"].depth.n, 0.006)

    def test_counterbore(self):
        ref = self.plate.cut(cq.Solid.makeCylinder(1.7, 10, cq.Vector(-5, 3, 0))) \
            .cut(cq.Solid.makeCylinder(3.25, 3.4, cq.Vector(-5, 3, 6.6)))
        self.assertAlmostEqual(same(self.v["c.cbore"].shape.val(), ref), 0.0, places=4)

    def test_countersink(self):
        sink = (6.4 - 3.4) / 2  # 90 degrees: as deep as it is wide on each side
        ref = self.plate.cut(cq.Solid.makeCylinder(1.7, 10, cq.Vector(0, 0, 0))) \
            .cut(cq.Solid.makeCone(1.7, 3.2, sink, cq.Vector(0, 0, 10 - sink)))
        self.assertAlmostEqual(same(self.v["c.csk"].shape.val(), ref), 0.0, places=4)

    def test_fillet_by_the_feature_finds_the_counterbore(self):
        _, r = build('''
    const h = cad.hole(plate, x: 0 mm, y: 0 mm, diameter: 3.4 mm, counterbore: 6.5 mm, counterbore_depth: 3.4 mm,
                       name: "m3");
    export const e = cad.chamfer(h, edges: h.features.m3, size: 0.3 mm);
''')
        self.assertNotIn("CAD_INVALID", r.diags.codes())

    def test_callouts(self):
        from daponte import blueprint

        labels = lambda name: [rd.label() for rd in blueprint.analyse(self.v[name].shape)["rounds"]]
        self.assertEqual(labels("c.cbore"), ["⌀3.4 THRU, C'BORE ⌀6.5 ↧ 3.4"])
        self.assertEqual(labels("c.csk"), ["⌀3.4 THRU, CSK ⌀6.4 × 90°"])
        self.assertEqual(labels("c.blind"), ["⌀5 ↧ 6"])
        self.assertEqual(labels("c.four"), ["4× ⌀3.4 THRU, C'BORE ⌀6.5 ↧ 3.4"])

    def test_tapped_holes(self):
        # the M3 tap drill, 2.5 mm, drilled 3 pitches past the 6 mm thread
        tip = 1.25 / math.tan(math.radians(59))
        ref = self.plate.cut(cq.Solid.makeCylinder(1.25, 7.5, cq.Vector(10, 5, 2.5)))             .cut(cq.Solid.makeCone(0, 1.25, tip, cq.Vector(10, 5, 2.5 - tip)))
        self.assertAlmostEqual(same(self.v["c.tapped"].shape.val(), ref), 0.0, places=4)
        f = self.v["c.tapped"].features["t"]
        self.assertAlmostEqual(f.diameter.n, 0.0025)
        self.assertEqual(f.thread, ("M3", 0.5, 3.0, 6.0))
        self.assertAlmostEqual(self.v["c.fine"].features["f"].diameter.n, 0.007)  # M8x1: 8 - 1

    def test_tapped_callouts(self):
        from daponte import blueprint

        def labels(name):
            facts = blueprint.analyse(self.v[name].shape)
            blueprint.threads(facts["rounds"], self.v[name].features)
            return [rd.label() for rd in facts["rounds"]]

        self.assertEqual(labels("c.tapped"), ["M3×0.5 ↧ 6, ⌀2.5 ↧ 7.5"])
        self.assertEqual(labels("c.tapped_thru"), ["2× M4×0.7 THRU"])
        self.assertEqual(labels("c.fine"), ["M8×1 THRU"])

    def test_thread_lines(self):
        # ISO 6410 from the side: thin lines at the major diameter as deep as the thread, solid in the section
        from daponte import blueprint

        facts = blueprint.analyse(self.v["c.tapped"].shape)
        blueprint.threads(facts["rounds"], self.v["c.tapped"].features)
        blocks = {k: blueprint.Block(k, [], []) for k in ("front", "right", "section")}
        blueprint._thread_lines(facts["rounds"], blocks, 5.0)
        front = sorted(tuple(round(c, 6) for p in pl for c in p) for pl, _ in blocks["front"].thin)
        self.assertEqual(front, [(8.5, 4.0, 8.5, 10.0), (11.5, 4.0, 11.5, 10.0)])
        self.assertEqual({d for _, d in blocks["front"].thin}, {"1.2,0.8"})
        self.assertEqual(len(blocks["right"].thin), 2)
        self.assertEqual([d for _, d in blocks["section"].thin], [None, None])
        blocks = {k: blueprint.Block(k, [], []) for k in ("front", "right", "section")}
        blueprint._thread_lines(facts["rounds"], blocks, 0.0)  # a cut off its axis does not show it
        self.assertEqual(blocks["section"].thin, [])

    def test_on_other_faces(self):
        # on +x, seen from outside: x along Y, y up along Z; the M3 tap drill 9.5 mm in from x = 20
        tip = 1.25 / math.tan(math.radians(59))
        ref = self.plate.cut(cq.Solid.makeCylinder(1.25, 9.5, cq.Vector(20 - 9.5, 4, 5), cq.Vector(1, 0, 0)))             .cut(cq.Solid.makeCone(0, 1.25, tip, cq.Vector(20 - 9.5 - tip, 4, 5), cq.Vector(1, 0, 0)))
        s = self.v["c.side"]
        self.assertAlmostEqual(same(s.shape.val(), ref), 0.0, places=4)
        self.assertEqual(s.features["s"].axis, (1.0, 0.0, 0.0))
        # on -y (the xz plane): x along X, y up along Z; the counterbore at the y = -15 face
        ref = self.plate.cut(cq.Solid.makeCylinder(1.7, 30, cq.Vector(-6, -15, 5), cq.Vector(0, 1, 0)))             .cut(cq.Solid.makeCylinder(3.25, 3, cq.Vector(-6, -15, 5), cq.Vector(0, 1, 0)))
        self.assertAlmostEqual(same(self.v["c.front"].shape.val(), ref), 0.0, places=4)
        # underneath, seen from below: x along X, y along -Y; drilled up from z = 0
        tip = 2 / math.tan(math.radians(59))
        ref = self.plate.cut(cq.Solid.makeCylinder(2, 5, cq.Vector(7, -2, 0)))             .cut(cq.Solid.makeCone(2, 0, tip, cq.Vector(7, -2, 5)))
        self.assertAlmostEqual(same(self.v["c.under"].shape.val(), ref), 0.0, places=4)

    def test_side_callouts(self):
        from daponte import blueprint

        for name, want in (("c.side", "M3×0.5 ↧ 8, ⌀2.5 ↧ 9.5"), ("c.front", "⌀3.4 THRU, C'BORE ⌀6.5 ↧ 3")):
            facts = blueprint.analyse(self.v[name].shape)
            blueprint.threads(facts["rounds"], self.v[name].features)
            self.assertEqual([rd.label() for rd in facts["rounds"]], [want])

    def test_a_pattern_of_holes(self):
        # cad.holes makes the same part as four cad.hole calls, the features named in order
        self.assertAlmostEqual(same(self.v["c.pattern"].shape.val(), self.v["c.four"].shape.val()), 0.0, places=4)
        self.assertEqual(sorted(self.v["c.pattern"].features), ["m3_1", "m3_2", "m3_3", "m3_4"])
        self.assertAlmostEqual(self.v["c.m3_3"].n, -0.015)
        for body, code in (('const ps = [[0 mm, 0 mm]];\n    export const h = cad.holes(plate, at: ps, diameter: 3 mm, '
                            'name: "a");', "TYPE_MISMATCH"),
                           ('export const h = cad.holes(cad.hole(plate, x: 5 mm, y: 0 mm, diameter: 2 mm, '
                            'name: "a_1"), at: [[0 mm, 0 mm]], diameter: 3 mm, name: "a");', "FEATURE_DUPLICATE"),
                           ('export const h = cad.holes(plate, at: [[0 mm, 0 mm]], diameter: 3 mm, name: "a");\n'
                            '    export const z = h.features.a_2;', "FEATURE_REFERENCE_INVALID")):
            r = check_text("module t { export @cad module c {\n    import std.cad as cad;\n"
                           "    const plate = cad.translate(cad.box([40 mm, 30 mm, 10 mm]), z: 5 mm);\n"
                           f"    {body}\n}} }}")
            self.assertIn(code, r.diags.codes(), body)

    def test_centre_lines(self):
        # a bore seen from its side: a chain line along its axis, 2 mm past each end, in the front and right views,
        # and in the section only when the cut runs through its axis
        from daponte import blueprint

        facts = blueprint.analyse(self.v["c.cbore"].shape)
        for at_y, in_section in ((3.0, 1), (0.0, 0)):
            blocks = {k: blueprint.Block(k, [], []) for k in ("front", "right", "section")}
            blueprint._centre_lines(facts["rounds"], blocks, at_y)
            self.assertEqual([pl for pl, d in blocks["front"].thin], [[(-5.0, -2.0), (-5.0, 12.0)]])
            self.assertEqual(len(blocks["right"].thin), 1)
            self.assertEqual(len(blocks["section"].thin), in_section)
            self.assertEqual({d for _, d in blocks["front"].thin}, {blueprint.CHAIN})

    def test_a_cavity_is_not_a_counterbore(self):
        # a cup: a 30 mm cavity from below meeting a 4 mm hole in its top is two callouts, not a counterbore
        from daponte import blueprint

        cup = cq.Solid.makeCylinder(20, 12).cut(cq.Solid.makeCylinder(15, 10)).cut(cq.Solid.makeCylinder(2, 12))
        labels = sorted(rd.label() for rd in blueprint.analyse(cup)["rounds"])
        self.assertEqual(labels, ["⌀30 ↧ 10", "⌀4 THRU", "⌀40"])

    def test_mistakes(self):
        for body, words in [
            ('diameter: 3.4 mm, counterbore: 6.5 mm', "needs both"),
            ('diameter: 3.4 mm, counterbore: 3 mm, counterbore_depth: 2 mm', "wider than the hole"),
            ('diameter: 3.4 mm, counterbore: 6.5 mm, counterbore_depth: 2 mm, countersink: 6 mm', "both a counterbore"),
            ('diameter: 3.4 mm, depth: 12 mm', "only 10 mm thick"),
            ('diameter: 3.4 mm, depth: 3 mm, counterbore: 6.5 mm, counterbore_depth: 3 mm', "nothing of the hole"),
            ('thread: "M7"', "no ISO coarse pitch"),
            ('thread: "M6", depth: 6.5 mm', "breaks through the bottom"),
            ('diameter: 5 mm, depth: 9 mm', "breaks through the bottom"),
            ('thread: "1/4-20"', "not a metric thread"),
            ('diameter: 3 mm, thread: "M3"', "one of them"),
            ('depth: 3 mm', "one of them"),
        ]:
            r = check_text("module t { export @cad module c {\n    import std.cad as cad;\n"
                           "    const plate = cad.translate(cad.box([40 mm, 30 mm, 10 mm]), z: 5 mm);\n"
                           f'    export const h = cad.hole(plate, x: 0 mm, y: 0 mm, {body}, name: "h");\n}} }}')
            self.assertTrue(r.ok, [d.render() for d in r.diags.items])
            evaluate(r)
            self.assertIn(words, " ".join(d.message for d in r.diags.items), body)


if __name__ == "__main__":
    unittest.main()
