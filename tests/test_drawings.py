"""Drawings with GD&T (roadmap item 164c). The views are checked against the part's own geometry (each outline's
extent, each hole a circle of its radius at its place, each hidden hole a pair of dashed lines); every Y14.5 rule
the check knows is broken once and caught; and the fastener formulas give Y14.5's numbers."""

import math
import unittest
import xml.etree.ElementTree as ET

from helpers import check_text, evaluate, values, wrap

try:
    import cadquery  # noqa: F401
    HAVE_CQ = True
except ImportError:  # pragma: no cover
    HAVE_CQ = False

from daponte import std_drawing as D

PART = """
    import std.cad as cad;
    const blank = cad.box([80 mm, 60 mm, 8 mm]);
    const a = cad.hole(blank, x: -30 mm, y: -20 mm, diameter: 3.4 mm + 0.1 mm - 0 mm tol, name: "m3_a");
    const b = cad.hole(a, x: 30 mm, y: -20 mm, diameter: 3.4 mm + 0.1 mm - 0 mm tol, name: "m3_b");
    export const plate = cad.hole(b, x: 0 mm, y: 10 mm, diameter: 22 mm ± 0.02 mm, name: "bearing");
"""

SHEET = """
    import std.drawing as drw;
    const A = drw.datum("A", face: "bottom");
    const B = drw.datum("B", face: "left");
    const C = drw.datum("C", face: "front");
    export const sheet = drw.drawing(p.plate, name: "plate", title: "Motor plate", datums: [A, B, C],
        controls: [CONTROLS]);
    export const rules = drw.check(sheet);
"""

GOOD = ('drw.flatness(face: "bottom", tolerance: 0.05 mm), '
        'drw.position(p.plate.features.m3_a, tolerance: 0.2 mm, at: "mmc", datums: ["A", "B", "C"]), '
        'drw.position(p.plate.features.bearing, tolerance: 0.05 mm, datums: ["A", "B", "C"]), '
        'drw.perpendicularity(p.plate.features.bearing, tolerance: 0.02 mm, datums: ["A"])')


def src(controls=GOOD, extra="", part=PART):
    return wrap("@cad module p {" + part + "}\n@cad module s {" + SHEET.replace("CONTROLS", controls) + extra + "}")


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Views(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(src())
        cls.d = cls.v["s.sheet"]

    def test_outlines(self):
        for view, want in (("top", (-40, -30, 40, 30)), ("front", (-40, -4, 40, 4)), ("right", (-30, -4, 30, 4))):
            vis, _ = D.project(self.d.part.shape, view)
            got = D._bounds(vis)
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w, places=6, msg=view)

    def test_holes_in_the_top_view(self):
        vis, _ = D.project(self.d.part.shape, "top")
        circles = []
        for pl in vis:
            if len(pl) > 8:  # a curve, discretised
                x0, y0, x1, y1 = D._bounds([pl])
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                r = max(math.hypot(p[0] - cx, p[1] - cy) for p in pl)
                circles.append((round(cx, 2), round(cy, 2), round(r, 2)))
        # each hole is a circle at its place on the top face (and again on the bottom, hidden or coincident)
        for want in ((-30.0, -20.0, 1.7), (30.0, -20.0, 1.7), (0.0, 10.0, 11.0)):
            self.assertIn(want, circles)

    def test_hidden_holes_in_the_front_view(self):
        _, hid = D.project(self.d.part.shape, "front")
        # vertical hidden lines inside the outline (the back face's edges at x = ±40 lie under the front's)
        xs = sorted({round(pl[0][0], 3) for pl in hid if abs(pl[0][0] - pl[-1][0]) < 1e-9 and abs(pl[0][0]) < 39.99})
        self.assertEqual(xs, [-31.7, -28.3, -11.0, 11.0, 28.3, 31.7])  # each hole's two sides, dashed

    def test_sheet(self):
        text = D.svg(self.d)
        root = ET.fromstring(text)
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual((root.get("width"), root.get("height")), ("420mm", "297mm"))  # 1:1 needs A3
        self.assertEqual(self.d.scale_text, "1:1")
        frames = [g.get("data-frame") for g in root.iter(ns + "g") if g.get("class") == "fcf"]
        self.assertEqual(frames, ["⌖ | ⌀0.2 Ⓜ | A | B | C", "⌖ | ⌀0.05 | A | B | C", "⟂ | 0.02 | A", "⏥ | 0.05"])
        table = [t.text for g in root.iter(ns + "g") if g.get("class") == "hole-table" for t in g.iter(ns + "text")]
        i = table.index("m3_a")
        self.assertEqual(table[i:i + 4], ["m3_a", "10", "10", "⌀3.4 +0.1/-0"])  # basic, from datums B and C
        self.assertIn("⌀22 +0.02/-0.02", table)
        datums = sorted(g.get("id") for g in root.iter(ns + "g") if g.get("class") == "datum")
        self.assertEqual(datums, ["datum-A", "datum-B", "datum-C"])
        self.assertEqual(text, D.svg(values(src())["s.sheet"]))  # the same drawing, the same file

    def test_scale(self):
        small = PART.replace("[80 mm, 60 mm, 8 mm]", "[16 mm, 12 mm, 3 mm]").replace("-30 mm", "-5 mm") \
            .replace("30 mm, y: -20 mm", "5 mm, y: -3 mm").replace("y: -20 mm", "y: -3 mm") \
            .replace("diameter: 22 mm ± 0.02 mm", "diameter: 4 mm ± 0.02 mm").replace("y: 10 mm, d", "y: 2 mm, d")
        d = values(src(part=small))["s.sheet"]
        # 16 x 12 x 3 mm with an eight-row table: 5:1 would need 150 mm of height for the views, A4 has 110
        self.assertEqual((d.scale_text, d.layout()["sheet"]), ("2:1", "A4"))

    def test_a_long_table_goes_beside_the_views(self):
        # a 280 mm bar with 24 holes: its 25-row table (162 mm) leaves too little height under it on A3, so the
        # table stands at the right above the title block and the views keep 1:2 on A3 (the V8 head, 177h)
        holes = "".join(f'    const h{k} = cad.hole({"blank" if k == 0 else f"h{k - 1}"}, x: {-126.5 + 11 * k} mm, '
                        f'y: 0 mm, diameter: 4 mm, name: "hole_{k + 1}");\n' for k in range(24))
        bar = "    import std.cad as cad;\n    const blank = cad.box([280 mm, 40 mm, 8 mm]);\n" + holes + \
              "    export const plate = h23;\n"
        d = values(wrap("@cad module p {" + bar + "}\n@cad module s {\n    import std.drawing as drw;\n"
                        '    export const sheet = drw.drawing(p.plate, name: "bar", datums: [drw.datum("A", face: '
                        '"bottom")], controls: [drw.flatness(face: "bottom", tolerance: 0.05 mm)]);\n}'))["s.sheet"]
        L = d.layout()
        self.assertEqual((d.scale_text, L["sheet"], L["table"]), ("1:2", "A3", "side"))
        root = ET.fromstring(D.svg(d))
        ns = "{http://www.w3.org/2000/svg}"
        xs = [float(t.get("x")) for g in root.iter(ns + "g") if g.get("class") == "hole-table" for t in g.iter(ns + "text")]
        self.assertGreater(min(xs), 420 - 10 - L["table_w"] - 1e-6)  # the table at the right
        ys = [float(t.get("y")) for g in root.iter(ns + "g") if g.get("class") == "hole-table" for t in g.iter(ns + "text")]
        self.assertLess(max(ys), 297 - 10 - 34)  # above the title block


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Rules(unittest.TestCase):
    def status(self, controls, extra=""):
        r = values(src(controls, extra))["s.rules"]
        return r.status, r.message

    def test_good_sheet(self):
        st, msg = self.status(GOOD)
        self.assertEqual(st, "pass", msg)
        self.assertIn("m3_a: 0.2 mm at MMC (3.4 mm), up to 0.3 mm at LMC (3.5 mm); virtual condition 3.2 mm", msg)

    def test_each_rule(self):
        cases = {
            'drw.flatness(face: "bottom", tolerance: 0.05 mm)':
                None,
            'drw.parallelism("top", tolerance: 0.05 mm)': "needs at least one datum",
            'drw.position(p.plate.features.m3_a, tolerance: 0.2 mm)': "needs at least one datum",
            'drw.position(p.plate.features.m3_a, tolerance: 0.2 mm, datums: ["A", "D"])': "datum D, which is not",
            'drw.position(p.plate.features.m3_a, tolerance: 0.2 mm, datums: ["A", "A"])': "names a datum twice",
            'drw.perpendicularity("left", tolerance: 0.05 mm, datums: ["A"], at: "mmc")':
                "a material condition needs a feature of size",
            'drw.perpendicularity(p.plate.features.bearing, tolerance: 0.05 mm, datums: ["A"])':
                "must be tighter than its position tolerance",
        }
        for control, want in cases.items():
            st, msg = self.status(GOOD.replace('drw.perpendicularity(p.plate.features.bearing, tolerance: 0.02 mm, '
                                               'datums: ["A"])', control))
            if want is None:
                self.assertEqual(st, "pass", msg)
            else:
                self.assertEqual(st, "fail", control)
                self.assertIn(want, msg, control)

    def test_a_form_control_has_no_datums(self):
        self.assertEqual(D.ControlVal("flatness", "bottom", 5e-5, ["A"], None).kind, "flatness")
        d = values(src())["s.sheet"]
        d.controls.append(D.ControlVal("flatness", "bottom", 5e-5, ["A"], None))
        ok, lines = D.check(d)
        self.assertFalse(ok)
        self.assertIn("a form control has none", "\n".join(lines))

    def test_a_feature_is_not_its_own_datum(self):
        st, msg = self.status(GOOD, "")
        extra_src = src(GOOD).replace('const C = drw.datum("C", face: "front");',
                                      'const C = drw.datum("C", feature: p.plate.features.bearing);')
        r = values(extra_src)["s.rules"]
        self.assertEqual(r.status, "fail")
        self.assertIn("names its own feature as datum C", r.message)

    def test_a_located_feature_must_be_basic(self):
        part = PART.replace("x: -30 mm, y: -20 mm", "x: -30 mm ± 0.1 mm, y: -20 mm")
        r = values(src(part=part))["s.rules"]
        self.assertEqual(r.status, "fail")
        self.assertIn("m3_a's location (x) has a ± as well as a position tolerance", r.message)

    def test_refusals(self):
        self.assertIn("DRAWING_INVALID", codes(src().replace('drw.datum("B"', 'drw.datum("I"')))
        self.assertIn("DRAWING_INVALID", codes(src().replace('drw.datum("B"', 'drw.datum("A"')))
        self.assertIn("DRAWING_INVALID", codes(src().replace('drw.datum("C"', 'drw.datum("CC"')))
        self.assertIn("TYPE_MISMATCH", codes(src().replace('drw.datum("C", face: "front")',
                                                           'drw.datum("C", face: "front", '
                                                           'feature: p.plate.features.bearing)')))
        self.assertIn("TYPE_MISMATCH", codes(src().replace('face: "front"', 'face: "side"')))
        self.assertIn("TYPE_MISMATCH", codes(src(GOOD.replace('at: "mmc"', 'at: "most"'))))


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Fasteners(unittest.TestCase):
    def check(self, fastener, mount, tol="0.2 mm"):
        r = values(src(GOOD.replace("tolerance: 0.2 mm", f"tolerance: {tol}"),
                       f'\n    export const f = drw.fastener_check(sheet, p.plate.features.m3_a, fastener: {fastener}, '
                       f'mount: "{mount}");'))["s.f"]
        return r.status, r.message

    def test_floating(self):
        st, msg = self.check("3 mm", "floating")
        self.assertEqual(st, "pass")
        self.assertIn("T = H - F = 0.4 mm", msg)  # 3.4 - 3.0
        self.assertEqual(self.check("3 mm", "floating", "0.45 mm")[0], "fail")

    def test_fixed(self):
        st, msg = self.check("3 mm", "fixed")
        self.assertEqual(st, "pass")
        self.assertIn("T = (H - F) / 2 = 0.2 mm", msg)  # equal shares: (3.4 - 3.0) / 2
        self.assertEqual(self.check("3 mm", "fixed", "0.25 mm")[0], "fail")

    def test_too_big_and_unlocated(self):
        st, msg = self.check("3.5 mm", "floating")
        self.assertEqual(st, "fail")
        self.assertIn("does not fit the smallest hole", msg)
        r = values(src(GOOD, '\n    export const f = drw.fastener_check(sheet, p.plate.features.m3_b, '
                             'fastener: 3 mm);'))["s.f"]
        self.assertEqual(r.status, "unknown")  # m3_b has no position tolerance on this sheet


if __name__ == "__main__":
    unittest.main()
