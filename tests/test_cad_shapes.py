"""std.cad's shaping operations (roadmap item 177c): outlines with arcs and splines, sketches on other planes,
symmetric and drafted extrudes, lofts, sweeps, shells, rotate, mirror, patterns and involute spur gears."""

import math
import unittest

from helpers import check_text, evaluate

try:
    import cadquery  # noqa: F401

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False


def build(body: str):
    r = check_text("module t { export @cad module c {\n import std.cad as cad;\n" + body + "\n} }")
    if not r.ok:
        return None, r.diags.codes(), r
    ev = evaluate(r)
    return ({s.qualified.split(".")[-1]: v for s, v in ev.values} if ev.ok else None), r.diags.codes(), r


def bbox(part):
    b = part.shape.val().BoundingBox()
    return round(b.xlen, 3), round(b.ylen, 3), round(b.zlen, 3)


def vol(part):
    return part.shape.val().Volume()


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Shapes(unittest.TestCase):
    def test_outline_of_lines_arcs_and_splines(self):
        v, codes, _ = build('''
 const s = cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),
     cad.arc([40 mm, 20 mm], through: [50 mm, 10 mm]), cad.spline([0 mm, 20 mm], through: [[20 mm, 30 mm]])]);
 export const p = cad.extrude(s, 5 mm);''')
        self.assertEqual(codes, [])
        x, y, z = bbox(v["p"])
        self.assertAlmostEqual(x, 50.0, places=2)  # the arc bulges to x = 50
        self.assertEqual(z, 5.0)
        self.assertTrue(v["p"].shape.val().isValid())

    def test_a_tangent_arc_cannot_start_an_outline(self):
        _, codes, _ = build('export const s = cad.extrude(cad.outline(start: [0 mm, 0 mm], '
                            'segments: [cad.tangent([10 mm, 10 mm]), cad.line([0 mm, 10 mm])]), 2 mm);')
        self.assertIn("CAD_INVALID", codes)

    def test_rounded_rect_and_offset(self):
        v, codes, _ = build('''
 export const r = cad.extrude(cad.rounded_rect(40 mm, 20 mm, 5 mm), 1 mm);
 export const o = cad.extrude(cad.offset(cad.rounded_rect(40 mm, 20 mm, 5 mm), 2 mm), 1 mm);''')
        self.assertEqual(codes, [])
        self.assertAlmostEqual(vol(v["r"]), 40 * 20 - (4 - math.pi) * 25, places=3)
        self.assertEqual(bbox(v["o"])[:2], (44.0, 24.0))
        _, codes, _ = build('export const r = cad.extrude(cad.rounded_rect(40 mm, 20 mm, 10 mm), 1 mm);')
        self.assertIn("CAD_INVALID", codes)  # a 10 mm radius does not fit a 20 mm side

    def test_planes_symmetric_and_draft(self):
        v, codes, _ = build('''
 export const xz = cad.extrude(cad.on(cad.rect(30 mm, 10 mm), plane: "xz"), 8 mm, symmetric: true);
 export const yz = cad.extrude(cad.on(cad.rect(30 mm, 10 mm), plane: "yz", at: 5 mm), 4 mm);
 export const d = cad.extrude(cad.circle(10 mm), 10 mm, draft: 10 deg);''')
        self.assertEqual(codes, [])
        b = v["xz"].shape.val().BoundingBox()
        self.assertEqual((round(b.xlen), round(b.ylen), round(b.zlen)), (30, 8, 10))  # its y is Z; centred on Y
        self.assertAlmostEqual(b.ymin, -4.0, places=6)
        b = v["yz"].shape.val().BoundingBox()
        self.assertEqual((round(b.xmin), round(b.xmax), round(b.ylen), round(b.zlen)), (5, 9, 30, 10))
        top = 10 - 10 * math.tan(math.radians(10))  # the radius at the top, drafted in
        self.assertAlmostEqual(vol(v["d"]), math.pi * 10 / 3 * (100 + 10 * top + top * top), delta=1.0)

    def test_loft_and_sweep(self):
        v, codes, _ = build('''
 export const l = cad.loft([cad.rect(20 mm, 20 mm), cad.on(cad.circle(5 mm), plane: "xy", at: 30 mm)]);
 export const s = cad.sweep(cad.circle(2 mm), path: [[0 mm, 0 mm, 0 mm], [0 mm, 20 mm, 30 mm], [0 mm, 50 mm, 40 mm]]);''')
        self.assertEqual(codes, [])
        self.assertEqual(bbox(v["l"])[2], 30.0)
        self.assertTrue(v["s"].shape.val().isValid())
        self.assertGreater(vol(v["s"]), math.pi * 4 * 50)  # longer than its straight-line span

    def test_shell(self):
        v, codes, _ = build('''
 const b = cad.box(size: [40 mm, 40 mm, 40 mm]);
 export const open = cad.shell(b, thickness: 2 mm, open: "+z");
 export const closed = cad.shell(b, thickness: 2 mm);
 const loft = cad.loft([cad.rounded_rect(60 mm, 40 mm, 12 mm), cad.on(cad.rounded_rect(40 mm, 30 mm, 10 mm),
     plane: "xy", at: 120 mm)]);
 export const cast = cad.shell(cad.fillet(loft, edges: "+z", radius: 6 mm), thickness: 3 mm, open: "-z");''')
        self.assertEqual(codes, [])
        self.assertAlmostEqual(vol(v["open"]), 40 ** 3 - 36 * 36 * 38, places=3)
        self.assertAlmostEqual(vol(v["closed"]), 40 ** 3 - 36 ** 3, places=3)
        self.assertTrue(v["cast"].shape.val().isValid())  # where OCC's own shell gives up, hollowed by offset
        self.assertLess(vol(v["cast"]), 0.5 * 50 * 35 * 120)

    def test_rotate_mirror_and_patterns(self):
        v, codes, _ = build('''
 const b = cad.translate(cad.box(size: [10 mm, 4 mm, 2 mm]), x: 15 mm);
 export const r = cad.rotate(b, axis: "z", angle: 90 deg);
 export const m = cad.mirror(b, plane: "yz");
 export const m1 = cad.mirror(b, plane: "yz", keep: false);
 export const c = cad.circular(b, count: 4);
 export const l = cad.linear(b, count: 3, step: [0 mm, 10 mm, 0 mm]);''')
        self.assertEqual(codes, [])
        rb = v["r"].shape.val().BoundingBox()
        self.assertAlmostEqual(rb.ymin, 10.0, places=6)
        self.assertAlmostEqual(vol(v["m"]), 2 * 80, places=6)
        self.assertLess(v["m1"].shape.val().BoundingBox().xmax, 0)
        self.assertAlmostEqual(vol(v["c"]), 4 * 80, places=6)
        self.assertEqual(bbox(v["l"])[1], 24.0)

    def test_involute_spur_gear(self):
        v, codes, _ = build('export const g = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm, bore: 8 mm);')
        self.assertEqual(codes, [])
        x, y, z = bbox(v["g"])
        self.assertAlmostEqual(max(x, y), 2 * (20 + 2), delta=0.05)  # the tip circle, m (z + 2)
        self.assertEqual(z, 10.0)
        from veyra.cad_shapes import gear_profile

        pts = gear_profile(2.0, 20)
        rs = [math.hypot(*p) for p in pts]
        self.assertAlmostEqual(min(rs), 20 - 2.5, places=6)  # the root circle, m z / 2 - 1.25 m
        _, codes, _ = build('export const g = cad.spur_gear(gear_module: 1 mm, teeth: 20, width: 5 mm, bore: 30 mm);')
        self.assertIn("CAD_INVALID", codes)

    def test_new_edge_sets(self):
        v, codes, _ = build('''
 const b = cad.box(size: [20 mm, 20 mm, 20 mm]);
 export const f = cad.fillet(b, edges: "|x", radius: 2 mm);
 export const c = cad.chamfer(b, edges: "+x", size: 1 mm);''')
        self.assertEqual(codes, [])
        self.assertLess(vol(v["f"]), 8000)
        self.assertLess(vol(v["c"]), 8000)

    def test_checked_before_running(self):
        r = check_text('module t { export @cad module c { import std.cad as cad;\n'
                       ' export const p = cad.extrude(cad.on(cad.rect(1 mm, 1 mm), plane: "xw"), 1 mm); } }')
        self.assertIn("TYPE_MISMATCH", r.diags.codes())
        r = check_text('module t { export @cad module c { import std.cad as cad;\n'
                       ' export const p = cad.fillet(cad.box(size: [1 mm, 1 mm, 1 mm]), edges: "sideways", '
                       'radius: 1 mm); } }')
        self.assertIn("EDGE_SELECTION_INVALID", r.diags.codes())


if __name__ == "__main__":
    unittest.main()
