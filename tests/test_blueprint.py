"""Blueprints (roadmap item 177e): a fork block whose sizes are known is drawn, and every number on its sheet is
checked against the model: the overall sizes, the bores (one through both cheeks, four on a bolt circle), the fork's
cheek thickness and gap across section A-A, the walls and gaps as values in the language, and that no two labels
on the sheet overlap. A drawing set becomes a PDF with one page per blueprint."""

import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap, needs_cad

try:
    import cadquery  # noqa: F401
    HAVE_CQ = True
except ImportError:  # pragma: no cover
    HAVE_CQ = False

from daponte import blueprint as B

# 60 x 40 x 30 mm, a slot 20 mm high cut 40 mm in from the +x end: two 5 mm cheeks; a 8 mm bore through both
# cheeks at x = 20; four 3 mm holes round a 12 mm circle in the solid end
PART = """
    import std.cad as cad;
    const blank = cad.box([60 mm, 40 mm, 30 mm]);
    const fork = cad.cut(blank, cad.translate(cad.box([40 mm, 40 mm, 20 mm]), x: 10 mm));
    const pin = cad.cut(fork, cad.translate(cad.cylinder(radius: 4 mm, height: 40 mm), x: 20 mm));
    const h1 = cad.hole(pin, x: -14 mm, y: 0 mm, diameter: 3 mm, name: "h1");
    const h2 = cad.hole(h1, x: -26 mm, y: 0 mm, diameter: 3 mm, name: "h2");
    const h3 = cad.hole(h2, x: -20 mm, y: 6 mm, diameter: 3 mm, name: "h3");
    export const block = cad.hole(h3, x: -20 mm, y: -6 mm, diameter: 3 mm, name: "h4");
"""

SHEET = """
    import std.drawing as drw;
    export const bp = drw.blueprint(p.block, name: "fork_block", title: "Fork block", material: "PETG");
    export const wall = bp.thinnest_wall;
    export const gap = bp.narrowest_gap;
    export const set = drw.drawing_set([bp], name: "fork_set");
    export const blue = drw.drawing_set([bp], name: "fork_blue", style: "blue");
"""


def src(sheet=SHEET):
    return wrap("@cad module p {" + PART + "}\n@cad module s {" + sheet + "}")


def overlaps(a, b, pad=0.0):
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Blueprint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(src())
        cls.bp = cls.v["s.bp"].bp
        cls.sheet = cls.bp.sheet()

    def test_overall(self):
        for got, want in zip(self.bp.overall, (60, 40, 30)):
            self.assertAlmostEqual(got, want, places=6)

    def test_bores(self):
        labels = [r.label() for r in self.bp.facts["rounds"]]
        self.assertIn("⌀8 THRU", labels)  # one bore through both cheeks
        self.assertIn("4× ⌀3 THRU EQ SP ON ⌀12 BC", labels)

    def test_fork_in_section(self):
        walls = sorted(round(w[2], 6) for w in self.bp.walls if w[1] == "wall")
        gaps = sorted(round(w[2], 6) for w in self.bp.walls if w[1] == "gap")
        self.assertEqual(set(walls), {5.0})  # the two cheeks
        self.assertEqual(set(gaps), {20.0})  # the fork gap
        self.assertAlmostEqual(self.v["s.wall"].n, 0.005, places=9)
        self.assertAlmostEqual(self.v["s.gap"].n, 0.020, places=9)

    def test_scale_and_sheet(self):
        self.assertEqual((self.bp.scale, self.bp.sheet_size), ((1, 1), "A4"))  # the smallest sheet at full size or larger

    def test_nothing_collides(self):
        boxes = []
        for it in self.sheet.items:
            if it[0] == "text":
                _, x, y, s, size, anchor, rot, bold, mask = it
                boxes.append((s, self.sheet.text_box(x, y, s, size, anchor, rot)))
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                self.assertFalse(overlaps(boxes[i][1], boxes[j][1]), f"{boxes[i][0]!r} and {boxes[j][0]!r}")
        for s, (x0, y0, x1, y1) in boxes:  # every label on the sheet, inside the border
            self.assertTrue(B.MARGIN <= x0 and x1 <= self.sheet.W - B.MARGIN, s)
            self.assertTrue(B.MARGIN <= y0 and y1 <= self.sheet.H - B.MARGIN, s)

    def test_svg_and_pdf(self):
        svg = self.sheet.svg()
        for want in ("SECTION A-A", "ISOMETRIC", "⌀8 THRU", 'fill="url(#hatch)"', "Fork block"):
            self.assertIn(want, svg)
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "set.pdf"
            B.write_pdf(pdf, [self.sheet, self.sheet])
            try:
                from pypdf import PdfReader
            except ImportError:
                self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))
                return  # pypdf (to count the pages) is not installed

            pages = PdfReader(str(pdf)).pages
            self.assertEqual(len(pages), 2)
            w, h = float(pages[0].mediabox.width), float(pages[0].mediabox.height)
            self.assertAlmostEqual(w / 72 * 25.4, 297, delta=0.5)  # A4 landscape
            self.assertAlmostEqual(h / 72 * 25.4, 210, delta=0.5)

    def test_an_open_shell_writes_a_pdf(self):
        # A box shelled open at one end: a view can hold an empty outline, which the PDF writer used to reject
        # ("'vertices' must be 2D") while the SVG and DXF wrote it as nothing.
        v = values(wrap("""@cad module p {
    import std.cad as cad;
    import std.drawing as drw;
    export const duct = cad.shell(cad.box(size: [60 mm, 40 mm, 120 mm]), thickness: 4 mm, open: "-z");
    export const bp = drw.blueprint(duct, name: "duct", title: "Duct");
}"""))
        sheet = v["p.bp"].bp.sheet()
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "duct.pdf"
            B.write_pdf(pdf, [sheet])
            self.assertGreater(pdf.stat().st_size, 1000)

    def test_detail(self):
        # the 3 mm holes draw under 6 mm across at 1:1: detail B shows them at 5:1, with their diameter
        self.assertEqual(self.bp.detail, ("4× ⌀3 THRU EQ SP ON ⌀12 BC", "top", 5))
        svg = self.sheet.svg()
        self.assertIn("DETAIL B (5:1)", svg)
        self.assertIn("⌀3<", svg)

    def test_blue(self):
        paper, ink = B.STYLES["blue"]
        svg = self.sheet.svg("blue")
        self.assertIn(f'fill="{paper}"', svg)  # the paper
        self.assertIn(f'stroke="{ink}"', svg)  # the lines
        self.assertNotIn('stroke="black"', svg)
        self.assertEqual(self.v["s.blue"].styles, ["blue"])  # the set's style covers its pages

    def test_set(self):
        self.assertEqual(self.v["s.set"].daponte_member("pages"), 1.0)
        self.assertIn("fork_block: A4 sheet at 1:1", self.v["s.set"].daponte_member("report"))


class Runs(unittest.TestCase):
    def test_material_runs(self):
        # a U: base 0..2, cheeks 2..10 at x in 0..2 and 8..10
        u = [[(0, 0), (10, 0), (10, 10), (8, 10), (8, 2), (2, 2), (2, 10), (0, 10)]]
        self.assertEqual(B.material_runs(u, 1), [(0, 10)])
        self.assertEqual(B.material_runs(u, 5), [(0, 2)])
        ring = [[(0, 0), (10, 0), (10, 10), (0, 10)], [(2, 2), (8, 2), (8, 8), (2, 8)]]  # a square tube
        self.assertEqual(B.material_runs(ring, 5), [(0, 2), (8, 10)])

    @needs_cad
    def test_errors(self):
        for bad, code in (('drw.blueprint(p.block, name: "a b")', "DRAWING_INVALID"),
                          ('drw.blueprint(p.block, name: "x", sheet: "B4")', "TYPE_MISMATCH"),
                          ('drw.drawing_set([1 mm], name: "x")', "TYPE_MISMATCH"),
                          ('drw.blueprint(p.block, name: "x", style: "pink")', "TYPE_MISMATCH")):
            r = check_text(src(f"    import std.drawing as drw;\n    export const x = {bad};"))
            if r.ok:
                evaluate(r)
            self.assertIn(code, r.diags.codes(), bad)


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Holes(unittest.TestCase):
    def test_a_bore_that_breaks_into_a_cross_hole_is_not_thru(self):
        # a 2 mm channel along x from the end of a 40 mm block, stopping in a 4 mm cross hole 15 mm short of the far
        # end; past the cross hole the line meets solid material again, so the channel is 25 deep, not THRU
        import cadquery as cq

        block = cq.Workplane("XY").box(40, 10, 10)
        channel = cq.Workplane("YZ").workplane(offset=-21).circle(1).extrude(26)  # x from -21 to 5
        cross = cq.Workplane("XY").workplane(offset=-6).center(5, 0).circle(2).extrude(12)
        rounds = {round(r.d, 3): r for r in B.analyse(block.cut(channel).cut(cross))["rounds"]}
        self.assertFalse(rounds[2.0].thru)
        self.assertAlmostEqual(rounds[2.0].depth, 23.0, delta=0.5)  # from the end face to where it meets the cross hole
        self.assertTrue(rounds[4.0].thru)  # the cross hole itself runs through

    def test_a_thin_skin_beyond_a_blind_hole_still_stops_it(self):
        # a 6 mm hole 8 mm deep in a 10 mm plate, and a 0.3 mm sheet standing 5 mm beyond its open end: the line
        # from the open end leaves the plate, then meets the sheet, so the hole is not THRU from that side either
        import cadquery as cq

        plate = cq.Workplane("XY").box(40, 40, 10).faces(">Z").workplane().hole(6, 8)
        sheet = cq.Workplane("XY").workplane(offset=10).rect(40, 40).extrude(0.3)
        post = cq.Workplane("XY").workplane(offset=5).center(15, 15).rect(4, 4).extrude(5)
        rounds = B.analyse(plate.union(post).union(sheet))["rounds"]
        bore = next(r for r in rounds if r.kind == "bore" and abs(r.d - 6) < 1e-6)
        self.assertFalse(bore.thru)

    def test_many_holes_in_a_large_part_are_quick(self):
        # Sixty through holes and a blind one in a 600 mm plate. Each hole's line was once tried every half
        # millimetre across the whole part, with the solid's classifier rebuilt for every point: minutes here, and
        # more than half an hour on an engine block. Now a line that meets no face again is hardly tried at all.
        import time

        import cadquery as cq

        pts = [(-270 + 45 * i, -80 + 40 * j) for i in range(12) for j in range(5)]
        plate = cq.Workplane("XY").box(600, 240, 12).faces(">Z").workplane().pushPoints(pts).hole(6)
        plate = plate.faces(">Z").workplane().center(285, 100).hole(4, 5)
        start = time.time()
        rounds = B.analyse(plate)["rounds"]
        took = time.time() - start
        through = [r for r in rounds if abs(r.d - 6) < 1e-6]
        self.assertEqual(sum(r.count for r in through), 60)
        self.assertTrue(all(r.thru for r in through))
        self.assertFalse(next(r for r in rounds if abs(r.d - 4) < 1e-6).thru)
        self.assertLess(took, 20.0)


if __name__ == "__main__":
    unittest.main()
