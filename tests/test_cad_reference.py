"""std.cad against reference models (roadmap item 177c: "each capability proven against a reference model").

Each shape Da Ponte builds is set beside a reference made another way: a closed form (a frustum's volume, Pappus's
theorem for a sweep), or the same solid built from CadQuery's primitives by a different route, compared by the
volume of their symmetric difference (what is in one and not the other), which is zero for the same solid. Gears
are proven by what makes an involute right: the tooth fills exactly half the pitch circle, and two gears set at
their centre distance mesh without overlapping while they turn together, and overlap as soon as one turns ahead."""

import math
import unittest

from helpers import check_text, evaluate

try:
    import cadquery as cq

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False


def build(body: str) -> dict:
    r = check_text("module t { export @cad module c {\n import std.cad as cad;\n" + body + "\n} }")
    assert r.ok, [d.render() for d in r.diags]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags]
    return {s.qualified.split(".")[-1]: v.shape.val() for s, v in ev.values if hasattr(v, "shape")}


def xor_volume(a, b) -> float:
    """The volume in one solid and not the other: zero when they are the same solid."""
    return a.cut(b).Volume() + b.cut(a).Volume()


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class AgainstReferences(unittest.TestCase):
    def same(self, a, b, rel: float = 1e-6):
        self.assertTrue(a.isValid())
        self.assertAlmostEqual(a.Volume(), b.Volume(), delta=rel * b.Volume())
        self.assertAlmostEqual(a.Area(), b.Area(), delta=rel * 10 * b.Area())
        self.assertLess(xor_volume(a, b), rel * 10 * b.Volume())

    def test_an_outline_with_an_arc_is_a_box_and_half_a_cylinder(self):
        v = build("export const p = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
                  "    cad.arc([40 mm, 20 mm], through: [50 mm, 10 mm]), cad.line([0 mm, 20 mm])]), 5 mm);")
        box = cq.Solid.makeBox(40, 20, 5)
        half = cq.Solid.makeCylinder(10, 5, cq.Vector(40, 10, 0)).cut(cq.Solid.makeBox(20, 20, 5, cq.Vector(20, 0, 0)))
        self.same(v["p"], box.fuse(half).clean())
        self.assertAlmostEqual(v["p"].Volume(), (800 + 50 * math.pi) * 5, places=6)

    def test_rounded_rect_and_its_offset_are_filleted_boxes(self):
        v = build("export const r = cad.extrude(cad.rounded_rect(40 mm, 20 mm, 5 mm), 3 mm);\n"
                  "export const o = cad.extrude(cad.offset(cad.rounded_rect(40 mm, 20 mm, 5 mm), 2 mm), 3 mm);")
        for name, (w, h, rr) in (("r", (40, 20, 5)), ("o", (44, 24, 7))):
            ref = cq.Workplane("XY").box(w, h, 3, centered=(True, True, False)).edges("|Z").fillet(rr).val()
            b = v[name].BoundingBox()  # set the reference where Da Ponte's sits
            ref = ref.translate(cq.Vector(b.center.x, b.center.y, 0))
            self.same(v[name], ref)

    def test_a_drafted_circle_is_a_cone_frustum(self):
        v = build("export const d = cad.extrude(cad.circle(10 mm), 10 mm, draft: 10 deg);")
        top = 10 - 10 * math.tan(math.radians(10))
        c = v["d"].BoundingBox().center
        self.same(v["d"], cq.Solid.makeCone(10, top, 10, cq.Vector(c.x, c.y, 0)), rel=1e-4)

    def test_lofts_between_circles_and_squares_are_frustums(self):
        v = build("export const c = cad.loft([cad.circle(10 mm), cad.on(cad.circle(5 mm), plane: \"xy\", at: 30 mm)]);\n"
                  "export const s = cad.loft([cad.rect(20 mm, 20 mm), cad.on(cad.rect(10 mm, 10 mm), plane: \"xy\", "
                  "at: 30 mm)], ruled: true);")
        self.assertAlmostEqual(v["c"].Volume(), math.pi * 30 / 3 * (100 + 50 + 25), delta=0.05)
        self.assertAlmostEqual(v["s"].Volume(), 30 / 3 * (400 + 100 + math.sqrt(400 * 100)), delta=1e-6)
        self.same(v["c"], cq.Solid.makeCone(10, 5, 30), rel=1e-4)

    def test_a_sweep_keeps_its_section_along_the_path(self):
        v = build("export const line = cad.sweep(cad.circle(2 mm), path: [[0 mm, 0 mm, 0 mm], [0 mm, 30 mm, 40 mm]]);\n"
                  "export const bend = cad.sweep(cad.circle(2 mm), path: [[0 mm, 0 mm, 0 mm], [0 mm, 20 mm, 30 mm], "
                  "[0 mm, 50 mm, 40 mm]]);")
        rod = cq.Solid.makeCylinder(2, 50, cq.Vector(0, 0, 0), cq.Vector(0, 30, 40))
        self.same(v["line"], rod)
        # Pappus: a section swept square to its path (bending gently) holds the section's area times the length
        path = cq.Edge.makeSpline([cq.Vector(0, 0, 0), cq.Vector(0, 20, 30), cq.Vector(0, 50, 40)])
        self.assertAlmostEqual(v["bend"].Volume(), math.pi * 4 * path.Length(), delta=1e-3 * v["bend"].Volume())

    def test_filleted_and_shelled_boxes(self):
        v = build("const b = cad.box(size: [40 mm, 30 mm, 20 mm]);\n"
                  "export const f = cad.fillet(b, edges: \"|z\", radius: 4 mm);\n"
                  "export const s = cad.shell(b, thickness: 2 mm, open: \"+z\");")
        self.assertAlmostEqual(v["f"].Volume(), (40 * 30 - (4 - math.pi) * 16) * 20, places=4)
        outer = cq.Solid.makeBox(40, 30, 20, cq.Vector(-20, -15, -10))
        inner = cq.Solid.makeBox(36, 26, 18, cq.Vector(-18, -13, -8))
        self.same(v["s"], outer.cut(inner))

    def test_a_revolved_rectangle_off_the_axis_is_a_tube(self):
        v = build("export const t = cad.revolve(cad.rect(10 mm, 20 mm, x: 20 mm, y: 10 mm));")
        ro, ri, h = 25.0, 15.0, 20.0
        self.assertAlmostEqual(v["t"].Volume(), math.pi * (ro ** 2 - ri ** 2) * h, delta=1e-6 * v["t"].Volume())
        area = 2 * math.pi * (ro + ri) * h + 2 * math.pi * (ro ** 2 - ri ** 2)  # the two walls and the two ends
        self.assertAlmostEqual(v["t"].Area(), area, delta=1e-6 * area)

    def test_chamfered_edges_and_rounded_sketch_corners(self):
        v = build("const b = cad.box(size: [40 mm, 30 mm, 20 mm]);\n"
                  "export const c = cad.chamfer(b, edges: \"|z\", size: 3 mm);\n"
                  "export const r = cad.extrude(cad.round_corners(cad.rect(40 mm, 20 mm), radius: 5 mm), 3 mm);\n"
                  "export const rr = cad.extrude(cad.rounded_rect(40 mm, 20 mm, 5 mm), 3 mm);")
        self.assertAlmostEqual(v["c"].Volume(), (40 * 30 - 4 * 3 * 3 / 2) * 20, places=6)  # four corner prisms
        self.same(v["r"], v["rr"])  # rounding a rectangle's corners is the rounded rectangle

    def test_a_tangent_arc_is_the_half_cylinder_an_arc_through_a_point_makes(self):
        v = build("export const p = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
                  "    cad.tangent([40 mm, 20 mm]), cad.line([0 mm, 20 mm])]), 5 mm);")
        box = cq.Solid.makeBox(40, 20, 5)
        half = cq.Solid.makeCylinder(10, 5, cq.Vector(40, 10, 0)).cut(cq.Solid.makeBox(20, 20, 5, cq.Vector(20, 0, 0)))
        self.same(v["p"], box.fuse(half).clean())

    def test_a_spline_through_points_on_a_circle_follows_the_circle(self):
        pts = ", ".join(f"[{40 + 10 * math.cos(math.radians(a)):.9f} mm, {10 + 10 * math.sin(math.radians(a)):.9f} mm]"
                        for a in (-60, -30, 0, 30, 60))
        v = build("export const p = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
                  f"    cad.spline([40 mm, 20 mm], through: [{pts}]), cad.line([0 mm, 20 mm])]), 5 mm);")
        box = cq.Solid.makeBox(40, 20, 5)
        half = cq.Solid.makeCylinder(10, 5, cq.Vector(40, 10, 0)).cut(cq.Solid.makeBox(20, 20, 5, cq.Vector(20, 0, 0)))
        ref = box.fuse(half).clean()
        self.assertTrue(v["p"].isValid())
        self.assertAlmostEqual(v["p"].Volume(), ref.Volume(), delta=2e-3 * ref.Volume())
        self.assertLess(xor_volume(v["p"], ref), 5e-3 * ref.Volume())

    def test_a_symmetric_extrude_is_centred_on_its_plane(self):
        v = build("export const s = cad.extrude(cad.rect(20 mm, 10 mm), 8 mm, symmetric: true);")
        self.same(v["s"], cq.Solid.makeBox(20, 10, 8, cq.Vector(-10, -5, -4)))

    def test_extruding_up_to_a_part_stops_at_its_first_face_flat_or_curved(self):
        v = build("const b = cad.box(size: [40 mm, 40 mm, 20 mm]);\n"
                  "export const f = cad.extrude_to(cad.on(cad.circle(5 mm), plane: \"xy\", at: -30 mm), b);\n"
                  "const c = cad.rotate(cad.cylinder(20 mm, 60 mm), axis: \"y\", angle: 90 deg);\n"
                  "export const k = cad.extrude_to(cad.on(cad.circle(5 mm), plane: \"xy\", at: -40 mm), c);")
        box = cq.Solid.makeBox(40, 40, 20, cq.Vector(-20, -20, -10))
        self.same(v["f"], box.fuse(cq.Solid.makeCylinder(5, 20, cq.Vector(0, 0, -30))).clean())
        drum = cq.Solid.makeCylinder(20, 60, cq.Vector(-30, 0, 0), cq.Vector(1, 0, 0))
        self.same(v["k"], drum.fuse(cq.Solid.makeCylinder(5, 40, cq.Vector(0, 0, -40))).clean(), rel=1e-5)

    def test_rotate_and_mirror_move_a_part_as_a_rigid_body(self):
        v = build("const b = cad.translate(cad.box(size: [20 mm, 10 mm, 4 mm]), x: 30 mm);\n"
                  "export const r = cad.rotate(b, axis: \"z\", angle: 90 deg);\n"
                  "export const ra = cad.rotate(b, axis: \"z\", angle: 180 deg, about: [30 mm, 0 mm, 0 mm]);\n"
                  "export const m = cad.mirror(b, plane: \"yz\");\n"
                  "export const mo = cad.mirror(b, plane: \"yz\", keep: false);")
        self.same(v["r"], cq.Solid.makeBox(10, 20, 4, cq.Vector(-5, 20, -2)))
        self.same(v["ra"], cq.Solid.makeBox(20, 10, 4, cq.Vector(20, -5, -2)))  # turned about its own centre
        self.same(v["mo"], cq.Solid.makeBox(20, 10, 4, cq.Vector(-40, -5, -2)))
        both = cq.Solid.makeBox(20, 10, 4, cq.Vector(20, -5, -2)).fuse(cq.Solid.makeBox(20, 10, 4, cq.Vector(-40, -5, -2)))
        self.same(v["m"], both)

    def test_patterns_are_the_copies_placed_by_hand(self):
        v = build("const peg = cad.translate(cad.cylinder(3 mm, 10 mm), x: 25 mm);\n"
                  "export const c = cad.circular(peg, count: 6);\n"
                  "export const l = cad.linear(cad.box(size: [4 mm, 4 mm, 4 mm]), count: 5, step: [10 mm, 0 mm, 2 mm]);")
        ring = None
        for k in range(6):
            a = math.radians(60 * k)
            p = cq.Solid.makeCylinder(3, 10, cq.Vector(25 * math.cos(a), 25 * math.sin(a), -5))
            ring = p if ring is None else ring.fuse(p)
        self.same(v["c"], ring, rel=1e-5)
        row = None
        for k in range(5):
            p = cq.Solid.makeBox(4, 4, 4, cq.Vector(10 * k - 2, -2, 2 * k - 2))
            row = p if row is None else row.fuse(p)
        self.same(v["l"], row)
        self.assertAlmostEqual(v["c"].Volume(), 6 * math.pi * 9 * 10, delta=1e-3)

    def test_an_involute_tooth_fills_half_the_pitch_circle(self):
        v = build("export const g = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm);")
        r, d = 20.0, 0.02  # the pitch radius, m z / 2, and a thin ring about it
        ring = cq.Solid.makeCylinder(r + d, 10, cq.Vector(0, 0, -5)).cut(cq.Solid.makeCylinder(r - d, 10, cq.Vector(0, 0, -5)))
        self.assertAlmostEqual(v["g"].intersect(ring).Volume() / ring.Volume(), 0.5, delta=0.003)

    def test_two_involute_gears_mesh_as_they_turn(self):
        v = build("export const a = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm);\n"
                  "export const b = cad.spur_gear(gear_module: 2 mm, teeth: 31, width: 10 mm);")
        za, zb, m = 20, 31, 2.0
        c = m * (za + zb) / 2  # the centre distance: the pitch circles touch
        z_axis = cq.Vector(0, 0, 1)
        # b's tooth centres face a at angle 0, so turned half a tooth a gap faces a's tooth there
        b0 = v["b"].rotate(cq.Vector(0, 0, 0), z_axis, 180 / zb + 180).translate(cq.Vector(c, 0, 0))

        def overlap(turn_a: float, ahead: float = 0.0) -> float:
            ga = v["a"].rotate(cq.Vector(0, 0, 0), z_axis, turn_a + ahead)
            gb = b0.rotate(cq.Vector(c, 0, 0), cq.Vector(c, 0, 1), -turn_a * za / zb)
            return ga.intersect(gb).Volume()

        for t in (0.0, 3.0, 7.5, 12.0, 17.0):  # through more than one tooth's turn (18 deg)
            self.assertLess(overlap(t), 0.05, f"the teeth overlap at {t} deg")
        self.assertGreater(overlap(5.0, ahead=1.5), 1.0)  # a turned ahead of b drives into its teeth,
        self.assertGreater(overlap(5.0, ahead=-1.5), 1.0)  # and behind, into the other flank: little backlash


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class SphereCaps(unittest.TestCase):
    """cad.sphere and cad.sphere_cap against the closed forms (cap volume pi h^2 (3r - h) / 3, base radius
    sqrt(h (2r - h))) and against the same cap cut from a sphere with a box."""

    def test_caps_of_every_height(self):
        r = 10.0
        for h in (1.0, 4.0, 10.0, 16.0, 20.0):
            cap = build(f"export const k = cad.sphere_cap(radius: {r:g} mm, height: {h:g} mm);")["k"]
            self.assertTrue(cap.isValid())
            self.assertAlmostEqual(cap.Volume(), math.pi * h * h * (3 * r - h) / 3, delta=1e-6 * r ** 3)
            bb = cap.BoundingBox()
            self.assertAlmostEqual(bb.zmin, 0.0, places=6)
            self.assertAlmostEqual(bb.zmax, h, places=6)
            base = math.sqrt(h * (2 * r - h)) if h <= r else r  # widest at the base up to a hemisphere
            self.assertAlmostEqual(bb.xmax, base, places=4)
            ref = cq.Workplane("XY").sphere(r).translate((0, 0, h - r)).intersect(
                cq.Workplane("XY").box(4 * r, 4 * r, 4 * r, centered=(True, True, False))).val()
            self.assertLess(xor_volume(cap, ref), 1e-6 * r ** 3)

    def test_sphere(self):
        s = build("export const k = cad.sphere(radius: 7 mm);")["k"]
        self.assertAlmostEqual(s.Volume(), 4 / 3 * math.pi * 7 ** 3, delta=1e-6 * 7 ** 3)

    def test_a_cap_taller_than_its_sphere_is_refused(self):
        r = check_text("module t { export @cad module c {\n import std.cad as cad;\n"
                       "export const k = cad.sphere_cap(radius: 10 mm, height: 25 mm);\n} }")
        self.assertTrue(r.ok)
        ev = evaluate(r)
        self.assertIn("CAD_INVALID", r.diags.codes())


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class RootFillets(unittest.TestCase):
    """cad.root_fillet: thin walls joined to a base with a built fillet each side of the root, where the kernel's
    rolling fillet fails (blades on an impeller's hub). On a flat base the added material is exactly the two
    fillets' cross-section, 2 (1 - pi/4) r^2, times the root's length."""

    def test_a_rib_on_a_plate_is_exact(self):
        v = build("""
            const plate = cad.box(size: [60 mm, 40 mm, 4 mm]);
            const rib = cad.translate(cad.box(size: [40 mm, 2 mm, 10 mm]), z: 6.5 mm);
            export const plain = cad.union(plate, rib);
            export const k = cad.root_fillet(base: plate, walls: rib, radius: 1.5 mm);""")
        self.assertTrue(v["k"].isValid())
        self.assertEqual(len(v["k"].Solids()), 1)
        self.assertAlmostEqual(v["k"].Volume() - v["plain"].Volume(), 2 * (1 - math.pi / 4) * 1.5 ** 2 * 40, delta=1e-6)

    def test_blades_on_a_curved_hub(self):
        v = build("""
            const hub = cad.revolve(cad.outline(start: [0 mm, 0 mm], segments: [cad.line(to: [30 mm, 0 mm]),
                cad.line(to: [30 mm, 2 mm]), cad.spline(to: [10 mm, 20 mm], through: [[22 mm, 4 mm], [14 mm, 10 mm]]),
                cad.line(to: [0 mm, 20 mm])]));
            const blade = cad.extrude(cad.on(cad.polygon([[11 mm, 0.5 mm], [29 mm, 0.5 mm], [29 mm, 8 mm],
                                                          [11 mm, 22 mm]]), plane: "xz"), 1.2 mm, symmetric: true);
            const blades = cad.circular(blade, count: 8, axis: "z");
            export const plain = cad.union(hub, blades);
            export const k = cad.root_fillet(base: hub, walls: blades, radius: 1.5 mm);""")
        k = v["k"]
        self.assertTrue(k.isValid())
        self.assertEqual(len(k.Solids()), 1)
        added = k.Volume() - v["plain"].Volume()
        # Each blade's root runs 23.4 mm along the hub. On a flat base the fillets would add 2 (1 - pi/4) r^2 per mm
        # of it; across this hub, which curves tightly near the nose and gently at the rim, each side's round is the
        # rolling ball for the tightest curvature, so it stands lower where the hub is flatter and adds less, but
        # never more than a flat base's fillet and never nothing.
        per_blade, flat = added / 8, 2 * (1 - math.pi / 4) * 1.5 ** 2 * 23.4
        self.assertGreater(per_blade, 0.5 * flat)
        self.assertLess(per_blade, 1.05 * flat)

    def test_refusals(self):
        def message(wall: str) -> str:
            r = check_text("module t { export @cad module c {\n import std.cad as cad;\n"
                           "const plate = cad.box(size: [60 mm, 40 mm, 4 mm]);\n"
                           f"export const k = cad.root_fillet(base: plate, walls: {wall}, radius: 1 mm);\n}} }}")
            self.assertTrue(r.ok)
            evaluate(r)
            return " ".join(d.message for d in r.diags.items)

        # a post is not a wall: its two flat ends are not its sides
        self.assertIn("no two parallel flat sides",
                      message("cad.translate(cad.cylinder(radius: 3 mm, height: 10 mm), z: 6 mm)"))
        self.assertIn("does not meet the base", message("cad.translate(cad.box(size: [10 mm, 2 mm, 5 mm]), z: 20 mm)"))


def _inv(t: float) -> float:
    return math.tan(t) - t


def _half_angle(m, z, alpha_deg, x, rr):
    """A tooth's half angle at radius rr (ISO 21771), worked here apart from std.cad."""
    a = math.radians(alpha_deg)
    rb = m * z / 2 * math.cos(a)
    return math.pi / (2 * z) + 2 * x * math.tan(a) / z + _inv(a) - _inv(math.acos(rb / rr))


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class HelicalGear(unittest.TestCase):
    """cad.spur_gear(helix:) against the involute helicoid itself: at 24 heights (between the loft's sections as
    well as on them) a point just inside each flank is in the gear and just outside is not, the transverse profile
    worked here from ISO 21771 (module m / cos(beta), pressure angle atan(tan(alpha) / cos(beta))) and turned by
    z tan(beta) / r; both hands; and too large a helix refused."""

    @classmethod
    def setUpClass(cls):
        cls.v = build("export const h = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 16 mm, helix: 20 deg);\n"
                      "export const l = cad.spur_gear(gear_module: 1.5 mm, teeth: 15, width: 12 mm, helix: -30 deg, "
                      "shift: 0.3, bore: 6 mm);")

    def test_flanks_follow_the_helicoid(self):
        for name, mn, z, an, deg, x, w in (("h", 2.0, 20, 20.0, 20.0, 0.0, 16.0), ("l", 1.5, 15, 20.0, -30.0, 0.3, 12.0)):
            g, beta = self.v[name], math.radians(deg)
            mt = mn / math.cos(beta)
            at = math.degrees(math.atan(math.tan(math.radians(an)) / math.cos(beta)))
            r = mt * z / 2
            rb, ra, rf = r * math.cos(math.radians(at)), r + (1 + x) * mn, r - (1.25 - x) * mn
            r0 = max(rb, rf)
            for k in range(24):
                zz = -w / 2 + w * (k + 0.5) / 24
                turn = zz * math.tan(beta) / r
                for i in range(1, 16):
                    rr = r0 + (ra - r0) * i / 16
                    psi = _half_angle(mt, z, at, x * math.cos(beta), rr)
                    for side in (-1, 1):
                        for d, want in ((-0.004, True), (0.004, False)):
                            tt = side * (psi + d / rr) + turn
                            p = cq.Vector(rr * math.cos(tt), rr * math.sin(tt), zz)
                            self.assertEqual(g.isInside(p, 1e-6), want, f"{name} at z {zz:.2f}, r {rr:.3f}, {side}, {d}")

    def test_too_large_a_helix_is_refused(self):
        with self.assertRaises(Exception) as c:
            build("export const x = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm, helix: 50 deg);")
        self.assertIn("under 45 deg", str(c.exception))


def _outline_area(m, z, alpha_deg, x, add, ded):
    """The area inside a gear outline as cad_shapes draws it (root circle, radial line up to the base circle, involute,
    tip arc), worked out here from ISO 21771's tooth thickness: at radius r a tooth spans 2 psi(r), so the area is
    pi rf^2 + z (psi(r0) (r0^2 - rf^2) + integral from r0 to ra of 2 psi(r) r dr), the integral by Simpson's rule."""
    a = math.radians(alpha_deg)
    r = m * z / 2
    rb, ra, rf = r * math.cos(a), r + add * m, r - ded * m
    r0 = max(rb, rf)

    def psi(rr):
        return _half_angle(m, z, alpha_deg, x, rr)

    n = 4000
    h = (ra - r0) / n
    s = sum((1 if i in (0, n) else 4 if i % 2 else 2) * 2 * psi(r0 + i * h) * (r0 + i * h) for i in range(n + 1)) * h / 3
    return math.pi * rf * rf + z * (psi(r0) * (r0 * r0 - rf * rf) + s)


def _transverse(mn, alpha_deg, beta_deg):
    """ISO 21771's normal system: the transverse module and pressure angle of a helical gear."""
    b = math.radians(beta_deg)
    return mn / math.cos(b), math.degrees(math.atan(math.tan(math.radians(alpha_deg)) / math.cos(b)))


def _helix_misses(part, mn, z, deg, w, ring=False, x=0.0, heights=12):
    """Probes of a helical gear's (or ring's) flanks that land on the wrong side, against the involute helicoid of
    a helix of `deg`: at each height the transverse tooth (for a ring, the tooth space) turned by z tan(beta) / r,
    a point 4 um inside each flank in the tooth and 4 um outside it not (the other way round for a ring)."""
    beta = math.radians(deg)
    mt, at = _transverse(mn, 20.0, deg)
    r = mt * z / 2
    add, ded = (1.25, 1.0) if ring else (1 + x, 1.25 - x)
    rb, ra, rf = r * math.cos(math.radians(at)), r + add * mn, r - ded * mn
    r0 = max(rb, rf)
    misses = 0
    for k in range(heights):
        zz = -w / 2 + w * (k + 0.5) / heights
        turn = zz * math.tan(beta) / r
        for i in range(1, 12):
            rr = r0 + (ra - r0) * i / 12
            psi = _half_angle(mt, z, at, x * math.cos(beta), rr)
            for side in (-1, 1):
                for d, inside in ((-0.004, True), (0.004, False)):
                    tt = side * (psi + d / rr) + turn
                    p = cq.Vector(rr * math.cos(tt), rr * math.sin(tt), zz)
                    misses += part.isInside(p, 1e-6) != (inside != ring)
    return misses


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class HelicalVolumeAndRing(unittest.TestCase):
    """Helical gears checked from outside std.cad: twisting a section along the helix does not change its area, so a
    helical gear's volume is its transverse outline's area (worked out here from the involute) times its width, as a
    straight gear's is; a helical ring's tooth spaces follow the involute helicoid; a helical planet runs in a ring of
    the same hand without the two overlapping at any height, and a planet of the other hand, or the flank probes
    with a helix 1 deg out, are caught."""

    @classmethod
    def setUpClass(cls):
        cls.v = build("export const h = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 16 mm, helix: 20 deg, bore: 8 mm);\n"
                      "export const l = cad.spur_gear(gear_module: 1.5 mm, teeth: 15, width: 12 mm, helix: -30 deg, shift: 0.3);\n"
                      "export const s = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm);\n"
                      "export const r = cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 8 mm, outer: 72 mm, helix: 20 deg);\n"
                      "export const p = cad.spur_gear(gear_module: 1 mm, teeth: 20, width: 8 mm, helix: 20 deg);\n"
                      "export const q = cad.spur_gear(gear_module: 1 mm, teeth: 20, width: 8 mm, helix: -20 deg);")

    def test_twisting_keeps_the_volume(self):
        from daponte.std_cad import volume_props

        for name, mn, z, deg, x, w, bore in (("h", 2.0, 20, 20.0, 0.0, 16.0, 8.0), ("l", 1.5, 15, -30.0, 0.3, 12.0, 0.0),
                                            ("s", 2.0, 20, 0.0, 0.0, 10.0, 0.0)):
            cb = math.cos(math.radians(deg))
            mt, at = _transverse(mn, 20.0, deg)
            want = _outline_area(mt, z, at, x * cb, (1 + x) * cb, (1.25 - x) * cb) * w - math.pi * (bore / 2) ** 2 * w
            got = volume_props(self.v[name]).Mass()
            self.assertAlmostEqual(got / want, 1, delta=2e-5, msg=f"{name}: {got} against {want}")
        # the ring: its cylinder less the tooth spaces' outline
        mt, at = _transverse(1.0, 20.0, 20.0)
        want = (math.pi * 36 ** 2 - _outline_area(mt, 60, at, 0.0, 1.25 * math.cos(math.radians(20)),
                                                  math.cos(math.radians(20)))) * 8
        self.assertAlmostEqual(volume_props(self.v["r"]).Mass() / want, 1, delta=2e-5)

    def test_ring_spaces_follow_the_helicoid(self):
        self.assertEqual(_helix_misses(self.v["r"], 1.0, 60, 20.0, 8.0, ring=True), 0)

    def test_a_wrong_helix_is_caught(self):
        """The probes are fine enough to see a helix angle 1 deg out (the planted fault: the right gear judged
        against the wrong helicoid, the transverse section and the lead both changed with it)."""
        self.assertEqual(_helix_misses(self.v["h"], 2.0, 20, 20.0, 16.0), 0)
        self.assertGreater(_helix_misses(self.v["h"], 2.0, 20, 21.0, 16.0), 100)
        self.assertGreater(_helix_misses(self.v["h"], 2.0, 20, 19.0, 16.0), 100)
        self.assertGreater(_helix_misses(self.v["r"], 1.0, 60, 21.0, 8.0, ring=True), 100)

    def test_ring_and_planet_of_the_same_hand_mesh(self):
        zr, zp = 60, 20
        mt, _ = _transverse(1.0, 20.0, 20.0)
        c = mt * (zr - zp) / 2
        axis = cq.Vector(0, 0, 1)

        def overlap(planet, turn_r: float, ahead: float = 0.0) -> int:
            """Points near the mesh in both parts, at 9 heights (the contact moves along the face with the helix)."""
            from OCP.BRepClass3d import BRepClass3d_SolidClassifier
            from OCP.gp import gp_Pnt
            from OCP.TopAbs import TopAbs_IN

            ring = BRepClass3d_SolidClassifier(self.v["r"].rotate(cq.Vector(0, 0, 0), axis, turn_r).wrapped)
            p0 = planet.translate(cq.Vector(c, 0, 0))
            pl = BRepClass3d_SolidClassifier(p0.rotate(cq.Vector(c, 0, 0), cq.Vector(c, 0, 1), turn_r * zr / zp + ahead).wrapped)

            def inside(k, q):
                k.Perform(q, 1e-7)
                return k.State() == TopAbs_IN

            hits = 0
            for kz in range(9):
                zz = -3.6 + 0.9 * kz
                for i in range(13):  # where the teeth meet: the ring's tip to its root, 18 deg either side
                    rr = 30.6 + 2.6 * i / 12
                    for j in range(37):
                        th = math.radians(-18 + 36 * j / 36)
                        q = gp_Pnt(rr * math.cos(th), rr * math.sin(th), zz)
                        hits += inside(ring, q) and inside(pl, q)
            return hits

        for t in (0.0, 2.0, 4.0):  # across one ring tooth (6 deg)
            self.assertEqual(overlap(self.v["p"], t), 0, f"ring and planet overlap at {t} deg")
        self.assertGreater(overlap(self.v["p"], 2.0, ahead=3.0), 20)  # turned ahead, it drives into the ring's teeth
        self.assertGreater(overlap(self.v["q"], 0.0), 20)  # a planet of the other hand cannot run in it

    def test_a_too_thin_helical_ring_is_refused(self):
        """The wall is measured from the transverse root circle (module m / cos(beta)), past a straight ring's."""
        with self.assertRaises(Exception) as c:
            build("export const x = cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 8 mm, outer: 67 mm, helix: 20 deg);")
        self.assertIn("beyond its tooth roots (66.3", str(c.exception))
        with self.assertRaises(Exception) as c:
            build("export const x = cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 8 mm, outer: 72 mm, helix: 45 deg);")
        self.assertIn("under 45 deg", str(c.exception))


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class CycloidDisc(unittest.TestCase):
    """cad.cycloid_disc against the profile itself: a point just inside the curve is in the disc and just outside
    it is not, all the way round; its area against the curve's own (shoelace on 20,000 points); and the refusals."""

    @classmethod
    def setUpClass(cls):
        cls.v = build("export const d = cad.cycloid_disc(pins: 21, pin_circle: 80 mm, pin: 6 mm, "
                      "eccentricity: 1.5 mm, width: 8 mm);\n"
                      "export const h = cad.cycloid_disc(pins: 11, pin_circle: 60 mm, pin: 8 mm, "
                      "eccentricity: 1.2 mm, width: 10 mm, bore: 16 mm);")

    @staticmethod
    def _profile(n, r, rr, e, f):
        s = (1 - n) * f
        psi = math.atan2(math.sin(s), r / (e * n) - math.cos(s))
        return (r * math.cos(f) - rr * math.cos(f + psi) - e * math.cos(n * f),
                -r * math.sin(f) + rr * math.sin(f + psi) + e * math.sin(n * f))

    def test_the_outline_is_the_cycloid(self):
        for name, n, r, rr, e in (("d", 21, 40.0, 3.0, 1.5), ("h", 11, 30.0, 4.0, 1.2)):
            g = self.v[name]
            for i in range(400):
                f = 2 * math.pi * (i + 0.37) / 400
                a, b = self._profile(n, r, rr, e, f - 1e-6), self._profile(n, r, rr, e, f + 1e-6)
                x, y = self._profile(n, r, rr, e, f)
                tx, ty = b[0] - a[0], b[1] - a[1]
                k = math.hypot(tx, ty)
                nx, ny = -ty / k, tx / k  # the curve runs clockwise, so this normal points out
                for d, want in ((-0.004, True), (0.004, False)):
                    pt = cq.Vector(x + d * nx, y + d * ny, 0)
                    self.assertEqual(g.isInside(pt, 1e-6), want, f"{name} at f {f:.4f}, {d}")

    def test_the_face_is_the_curve_area(self):
        for name, n, r, rr, e, w, bore in (("d", 21, 40.0, 3.0, 1.5, 8.0, 0.0), ("h", 11, 30.0, 4.0, 1.2, 10.0, 16.0)):
            pts = [self._profile(n, r, rr, e, 2 * math.pi * i / 20000) for i in range(20000)]
            area = abs(sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(20000))) / 2
            want = area - math.pi * (bore / 2) ** 2
            # the top face's area: Open CASCADE's volume integral on spline faces is off by 0.06 % (worse with a
            # tighter tolerance), while its surface integral is not
            from OCP.GProp import GProp_GProps
            from OCP.BRepGProp import BRepGProp
            top = [f for f in self.v[name].Faces() if f.normalAt().z > 0.9]
            self.assertEqual(len(top), 1, name)
            pr = GProp_GProps()
            BRepGProp.SurfaceProperties_s(top[0].wrapped, pr, 1e-9)
            self.assertAlmostEqual(pr.Mass() / want, 1, delta=2e-5, msg=name)
            bb = self.v[name].BoundingBox()
            self.assertAlmostEqual(bb.zmax - bb.zmin, w, delta=1e-4, msg=name)

    def test_impossible_discs_are_refused(self):
        for call, why in (("pins: 21, pin_circle: 80 mm, pin: 6 mm, eccentricity: 2 mm", "cusps"),
                          ("pins: 21, pin_circle: 80 mm, pin: 14 mm, eccentricity: 1.5 mm", "undercut"),
                          ("pins: 21, pin_circle: 80 mm, pin: 6 mm, eccentricity: 1.5 mm, bore: 75 mm", "bore")):
            with self.assertRaises(Exception) as c:
                build(f"export const x = cad.cycloid_disc({call}, width: 8 mm);")
            self.assertIn(why, str(c.exception))


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class ExactGears(unittest.TestCase):
    """cad.spur_gear's flanks against the involute itself (a point just inside each flank is in the gear, just
    outside it is not), a profile shift's thicker tooth, and cad.ring_gear meshing with a planet as they turn."""

    @classmethod
    def setUpClass(cls):
        cls.v = build("export const a = cad.spur_gear(gear_module: 2 mm, teeth: 20, width: 10 mm);\n"
                      "export const b = cad.spur_gear(gear_module: 2 mm, teeth: 12, width: 10 mm, shift: 0.4, "
                      "pressure_angle: 25 deg);\n"
                      "export const r = cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 8 mm, outer: 72 mm);\n"
                      "export const p = cad.spur_gear(gear_module: 1 mm, teeth: 20, width: 8 mm);")

    def test_flanks_follow_the_involute(self):
        for name, m, z, alpha, x in (("a", 2.0, 20, 20.0, 0.0), ("b", 2.0, 12, 25.0, 0.4)):
            g = self.v[name]
            rb = m * z / 2 * math.cos(math.radians(alpha))
            r0, ra = max(rb, m * z / 2 - (1.25 - x) * m), m * z / 2 + (1 + x) * m
            for i in range(1, 20):
                rr = r0 + (ra - r0) * i / 20
                psi = _half_angle(m, z, alpha, x, rr)
                for side in (-1, 1):  # the tooth at angle 0: its flanks at -psi and +psi
                    for d, want in ((-0.004, True), (0.004, False)):  # toward the tooth's middle: in the gear
                        t = side * (psi + d / rr)
                        p = cq.Vector(rr * math.cos(t), rr * math.sin(t), 0)
                        self.assertEqual(g.isInside(p, 1e-6), want, f"{name} at r {rr:.3f}, side {side}, {d}")

    def test_a_shift_thickens_the_tooth_at_the_pitch_circle(self):
        r, d = 12.0, 0.02
        ring = cq.Solid.makeCylinder(r + d, 10, cq.Vector(0, 0, -5)).cut(cq.Solid.makeCylinder(r - d, 10, cq.Vector(0, 0, -5)))
        want = 0.5 + 2 * 0.4 * math.tan(math.radians(25)) / math.pi
        self.assertAlmostEqual(self.v["b"].intersect(ring).Volume() / ring.Volume(), want, delta=0.003)

    def test_ring_and_planet_mesh_as_they_turn(self):
        zr, zp, m = 60, 20, 1.0
        c = m * (zr - zp) / 2
        axis = cq.Vector(0, 0, 1)
        # the planet's tooth at angle 0 points out along +x into the ring's tooth space at angle 0
        p0 = self.v["p"].translate(cq.Vector(c, 0, 0))

        def overlap(turn_r: float, ahead: float = 0.0) -> int:
            """Points of the contact zone in both parts. Not a boolean: gears in mesh touch along whole lines, and
            Open CASCADE's common then fails (it takes the whole planet for inside the ring)."""
            from OCP.BRepClass3d import BRepClass3d_SolidClassifier
            from OCP.gp import gp_Pnt
            from OCP.TopAbs import TopAbs_IN

            ring = BRepClass3d_SolidClassifier(self.v["r"].rotate(cq.Vector(0, 0, 0), axis, turn_r).wrapped)
            planet = BRepClass3d_SolidClassifier(
                p0.rotate(cq.Vector(c, 0, 0), cq.Vector(c, 0, 1), turn_r * zr / zp + ahead).wrapped)

            def inside(k, q):
                k.Perform(q, 1e-7)
                return k.State() == TopAbs_IN

            hits = 0
            for i in range(25):  # where the teeth meet: 28.8 to 31.3 mm from the ring's centre, 15 deg either side
                rr = 28.8 + 2.5 * i / 24
                for j in range(61):
                    th = math.radians(-15 + 30 * j / 60)
                    q = gp_Pnt(rr * math.cos(th), rr * math.sin(th), 0)
                    hits += inside(ring, q) and inside(planet, q)
            return hits

        for t in (0.0, 1.5, 3.0, 4.5):  # past one ring tooth (6 deg)
            self.assertEqual(overlap(t), 0, f"ring and planet overlap at {t} deg")
        self.assertGreater(overlap(2.0, ahead=3.0), 20)  # the planet turned ahead drives into the ring's teeth,
        self.assertGreater(overlap(2.0, ahead=-3.0), 20)  # and behind, into the other flanks

    def test_refused(self):
        for body, why in (("cad.spur_gear(gear_module: 1 mm, teeth: 8, width: 5 mm, shift: 1.2)", "come to a point"),
                          ("cad.spur_gear(gear_module: 1 mm, teeth: 20, width: 5 mm, pressure_angle: 35 deg)", "14 to 30"),
                          ("cad.ring_gear(gear_module: 1 mm, teeth: 60, width: 5 mm, outer: 62 mm)", "beyond its tooth roots")):
            r = check_text("module t { export @cad module c {\n import std.cad as cad;\nexport const g = " + body + ";\n} }")
            self.assertTrue(r.ok)
            evaluate(r)
            self.assertIn("CAD_INVALID", r.diags.codes(), body)
            self.assertTrue(any(why in d.message for d in r.diags), [d.message for d in r.diags])
