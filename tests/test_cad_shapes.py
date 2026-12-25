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

    def test_a_spline_leaves_and_arrives_along_its_end_directions(self):
        v, codes, _ = build('''
 const s = cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),
     cad.spline([10 mm, 30 mm], through: [[30 mm, 20 mm]], start: [1, 1], end: [-3, 0]), cad.line([0 mm, 30 mm])]);
 const plain = cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),
     cad.spline([10 mm, 30 mm], through: [[30 mm, 20 mm]]), cad.line([0 mm, 30 mm])]);
 export const p = cad.extrude(s, 5 mm);
 export const q = cad.extrude(plain, 5 mm);''')
        self.assertEqual(codes, [])
        self.assertTrue(v["p"].shape.val().isValid())
        self.assertGreater(abs(vol(v["p"]) - vol(v["q"])), 10.0)  # the directions change the curve
        edge = [e for e in v["p"].shape.edges("<Z").vals() if e.geomType() == "BSPLINE"][0]
        a, b = edge.startPoint(), edge.endPoint()
        t0, t1 = edge.tangentAt(0), edge.tangentAt(1)
        if (a - b).x < 0:  # drawn the other way round
            a, b, t0, t1 = b, a, -t1, -t0
        self.assertAlmostEqual((a.x, a.y), (40.0, 0.0))
        self.assertAlmostEqual(t0.x, math.sqrt(0.5), places=6)
        self.assertAlmostEqual(t0.y, math.sqrt(0.5), places=6)
        self.assertAlmostEqual(t1.x, -1.0, places=6)  # only the direction counts, not its length
        self.assertAlmostEqual(t1.y, 0.0, places=6)

    def test_a_spline_with_end_derivatives_is_onshapes_interpolated_spline(self):
        """Lengths for start: and end: are the curve's exact derivatives along a centripetal parameter from 0 to 1:
        a cubic B-spline clamped at its ends, its inner knots the inner points' parameters."""
        v, codes, _ = build('''
 const s = cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),
     cad.spline([10 mm, 30 mm], through: [[30 mm, 20 mm], [22 mm, 26 mm]], start: [10 mm, 40 mm], end: [-40 mm, 10 mm]),
     cad.line([0 mm, 30 mm])]);
 export const p = cad.extrude(s, 5 mm);''')
        self.assertEqual(codes, [])
        self.assertTrue(v["p"].shape.val().isValid())
        from OCP.gp import gp_Pnt, gp_Vec

        edge = [e for e in v["p"].shape.edges("<Z").vals() if e.geomType() == "BSPLINE"][0]
        bs = edge._geomAdaptor().BSpline()
        pts = [(40.0, 0.0), (30.0, 20.0), (22.0, 26.0), (10.0, 30.0)]
        steps = [math.sqrt(math.dist(a, b)) for a, b in zip(pts, pts[1:])]
        u = [0.0, steps[0] / sum(steps), (steps[0] + steps[1]) / sum(steps), 1.0]
        self.assertEqual(bs.Degree(), 3)
        self.assertEqual(bs.NbPoles(), 6)
        self.assertEqual([bs.Multiplicity(i) for i in range(1, bs.NbKnots() + 1)], [4, 1, 1, 4])
        for i, k in enumerate(u):
            self.assertAlmostEqual(bs.Knot(i + 1), k, places=12)
            at = bs.Value(k)
            self.assertAlmostEqual(at.X(), pts[i][0], places=9)
            self.assertAlmostEqual(at.Y(), pts[i][1], places=9)
        for k, want in ((0.0, (10.0, 40.0)), (1.0, (-40.0, 10.0))):
            at, d = gp_Pnt(), gp_Vec()
            bs.D1(k, at, d)
            self.assertAlmostEqual(d.X(), want[0], places=9)  # the derivative itself, not scaled
            self.assertAlmostEqual(d.Y(), want[1], places=9)

    def test_a_spline_takes_both_end_directions_or_neither(self):
        seg = "cad.spline([10 mm, 30 mm], through: [[30 mm, 20 mm]], {})"
        out = ('export const p = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]), '
               '{}, cad.line([0 mm, 30 mm])]), 5 mm);')
        _, codes, _ = build(out.format(seg.format("start: [1, 1]")))
        self.assertIn("CAD_INVALID", codes)
        _, codes, _ = build(out.format(seg.format("start: [0, 0], end: [1, 0]")))
        self.assertIn("CAD_INVALID", codes)
        _, codes, _ = build(out.format(seg.format("start: [1, 1, 0], end: [1, 0]")))
        self.assertEqual(codes, ["TYPE_MISMATCH"])
        _, codes, _ = build(out.format(seg.format("start: [1 mm, 1 mm], end: [1, 0]")))
        self.assertIn("CAD_INVALID", codes)  # a derivative and a direction
        _, codes, _ = build(out.format(seg.format("start: [1 s, 1 s], end: [1, 0]")))
        self.assertEqual(codes, ["TYPE_MISMATCH"])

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

    def test_airfoils_blades_and_intersect(self):
        from daponte import cad_shapes

        v, codes, _ = build('''
 export const slab = cad.extrude(cad.airfoil(naca: "0012", chord: 50 mm), 10 mm);
 export const wing = cad.loft([cad.airfoil(naca: "0012", chord: 40 mm),
     cad.on(cad.airfoil(naca: "0012", chord: 25 mm, x: 8 mm, angle: -4 deg), plane: "xy", at: 100 mm)]);
 export const trimmed = cad.intersect(cad.extrude(cad.blade_section(chord: 20 mm, inlet: 40 deg, outlet: -20 deg,
     thickness: 0.1), 30 mm), cad.cylinder(radius: 30 mm, height: 20 mm));''')
        self.assertIsNotNone(v, codes)
        # NACA 0012's area per chord squared: the integral of the thickness equation
        n = 20000
        k = sum(2 * 5 * 0.12 * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)
                for x in ((i + 0.5) / n for i in range(n))) / n
        self.assertAlmostEqual(v["slab"].volume_m3() * 1e9, k * 2500 * 10, delta=k * 2500 * 10 * 2e-3)
        self.assertAlmostEqual(bbox(v["slab"])[0], 50.0, delta=0.02)
        # a tapered loft: each section's area goes with its chord squared, so k (c1^2 + c1 c2 + c2^2) / 3 times its length
        self.assertAlmostEqual(v["wing"].volume_m3() * 1e9, k * (1600 + 1000 + 625) / 3 * 100,
                               delta=k * 1075 * 100 * 5e-3)
        # a blade section's centroid is where it was put
        pts = cad_shapes.blade_points(20.0, math.radians(40), math.radians(-20), 0.08, 3.0, -1.0, None)
        cx, cy = cad_shapes.polygon_centroid(pts)
        self.assertAlmostEqual(cx, 3.0, places=9)
        self.assertAlmostEqual(cy, -1.0, places=9)
        self.assertAlmostEqual(bbox(v["trimmed"])[2], 10.0, places=3)  # z from 0 (the extrude) to 10 mm (the cylinder)

    def test_spline_volumes_measured_three_ways(self):
        from daponte.std_cad import volume_props

        # a thin ellipse-like spline outline: Open CASCADE's whole-curve rule is ~16 % low and its adaptive rule ~93 %
        # high; the outline's area by the adaptive rule (for a plane face it is right) times the height is the truth
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps

        pts = [(25 * math.cos(t), 3 * math.sin(t)) for t in [math.radians(5 + 350 * i / 20) for i in range(21)]]
        w = cadquery.Workplane("XY").moveTo(*pts[0]).spline(pts[1:], includeCurrent=True).lineTo(*pts[0]).close()
        solid = w.extrude(10).val()
        face = [f for f in solid.Faces() if f.geomType() == "PLANE" and f.Center().z > 5][0]
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face.wrapped, g, 1e-9)
        self.assertAlmostEqual(volume_props(solid).Mass(), g.Mass() * 10, delta=g.Mass() * 10 * 1e-3)
        # a lofted NACA blade (the default rule ~19 % low) against a fine tessellation
        def naca(t, c, n=40):
            out = []
            for i in range(n + 1):
                x = (1 - math.cos(math.pi * i / n)) / 2
                out.append((c * x, c * 5 * t * (0.2969 * x**0.5 - 0.126 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)))
            return out[::-1] + [(x, -y) for x, y in out[1:]]

        def section(t, c, z, k):
            p = naca(t, c)
            e = cadquery.Edge.makeSpline([cadquery.Vector(x * k, y * k, z) for x, y in p[:-1]] + [cadquery.Vector(p[0][0] * k, p[0][1] * k, z)])
            return cadquery.Wire.assembleEdges([e])

        blade = cadquery.Solid.makeLoft([section(0.12, 30, 0, 1.0), section(0.10, 30, 60, 0.7)])
        self.assertAlmostEqual(volume_props(blade).Mass(), 3014.0, delta=3014.0 * 1e-3)

    def test_blade_and_airfoil_mistakes(self):
        for body, code in (('export const a = cad.airfoil(naca: "24120", chord: 40 mm);', "CAD_INVALID"),
                           ('export const a = cad.airfoil(naca: "2400", chord: 40 mm);', "CAD_INVALID"),
                           ('export const a = cad.airfoil(naca: "2012", chord: 40 mm);', "CAD_INVALID"),
                           ('export const b = cad.blade_section(chord: 20 mm, inlet: 95 deg, outlet: 0 deg, thickness: 0.1);',
                            "CAD_INVALID"),
                           ('export const b = cad.blade_section(chord: 20 mm, inlet: 30 deg, outlet: 0 deg, thickness: 0.5);',
                            "CAD_INVALID"),
                           ('export const i = cad.intersect(cad.box([10 mm, 10 mm, 10 mm]), '
                            'cad.translate(cad.box([10 mm, 10 mm, 10 mm]), x: 30 mm));', "CAD_OPERATION_FAILED")):
            r = check_text("module t { export @cad module c {\n import std.cad as cad;\n" + body + "\n} }")
            self.assertTrue(r.ok, r.diags.codes())
            ev = evaluate(r)
            self.assertFalse(ev.ok, body)
            self.assertIn(code, r.diags.codes(), body)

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
        from daponte.cad_shapes import gear_profile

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
