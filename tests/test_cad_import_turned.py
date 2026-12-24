"""Roadmap item 191e (first part): `daponte import` writes turned parts (solids of revolution) as a profile and
`cad.revolve`, turned parts with features turning cannot make (bolt holes, cross holes, flats, keyways) as the turned
body and straight cuts, and parts drawn along X or Y as the part on Z turned back. Every written source is built
again and compared with the file by exact volumes, a boolean and points; a planted fault in each kind is caught."""
import math
import tempfile
import unittest
from pathlib import Path

from helpers import needs_cad

try:
    import cadquery as cq
except ImportError:
    cq = None


def step_of(part, folder: Path, name: str) -> Path:
    f = folder / f"{name}.step"
    cq.exporters.export(part, str(f))
    return f


def shaft():
    """A stepped shaft with a bore, a chamfer (a cone), a fillet (a torus) and a groove."""
    prof = (cq.Workplane("XZ").moveTo(4, 0).lineTo(12, 0).lineTo(12, 18).lineTo(11, 19).lineTo(8.8, 19)
            .threePointArc((8.8 - 0.8 / math.sqrt(2), 19.8 - 0.8 / math.sqrt(2)), (8, 19.8)).lineTo(8, 30)
            .lineTo(9, 30).lineTo(9, 34).lineTo(8, 34).lineTo(8, 50).lineTo(4, 50).close())
    return prof.revolve(360, (0, 0, 0), (0, 1, 0))


def flange():
    """A turned flange with a filleted hub and six bolt holes."""
    prof = (cq.Workplane("XZ").moveTo(10, 0).lineTo(40, 0).lineTo(40, 8).lineTo(16, 8)
            .threePointArc((16 - 2 / math.sqrt(2), 10 - 2 / math.sqrt(2)), (14, 10))
            .lineTo(14, 30).lineTo(10, 30).close())
    part = prof.revolve(360, (0, 0, 0), (0, 1, 0))
    for k in range(6):
        a = math.radians(60 * k + 15)
        part = part.cut(cq.Workplane("XY").center(30 * math.cos(a), 30 * math.sin(a)).circle(3.3).extrude(20)
                        .translate((0, 0, -5)))
    return part


def featured_shaft():
    """A plain shaft with a cross hole through its axis (along X), a flat and a keyway."""
    sh = cq.Workplane("XY").circle(10).extrude(60)
    sh = sh.cut(cq.Workplane("YZ").center(0, 40).circle(2.5).extrude(30, both=True))
    sh = sh.cut(cq.Workplane("XY").box(30, 30, 20).translate((0, 24, 10)))
    return sh.cut(cq.Workplane("XY").box(4, 6, 20).translate((0, -10, 50)))


@needs_cad
class Turned(unittest.TestCase):
    def setUp(self):
        from daponte import cad_import
        self.ci = cad_import
        self.tmp = Path(tempfile.mkdtemp())

    def convert(self, part, name):
        f = step_of(part, self.tmp, name)
        src, c, done = self.ci.convert(f)
        self.assertIsNotNone(c, done)
        self.assertTrue(self.ci.matches(c), done)
        return f, src, done

    def test_a_turned_part_is_its_profile_revolved(self):
        _, src, done = self.convert(shaft(), "shaft")
        self.assertIn("converted (turned)", done)
        self.assertIn("const profile = cad.outline(start: [4 mm, 0 mm]", src)
        self.assertIn("cad.arc(to: [8 mm, 19.8 mm], through: [8.234315 mm, 19.234315 mm])", src)
        self.assertIn("cad.line(to: [11 mm, 19 mm])", src)  # the chamfer
        self.assertIn("export const shaft = cad.revolve(profile);", src)

    def test_off_the_origin_and_along_x(self):
        _, src, _ = self.convert(shaft().translate((10, -5, 2)), "moved")
        self.assertIn("export const moved = cad.translate(revolved, x: 10 mm, y: -5 mm);", src)
        self.assertIn("start: [4 mm, 2 mm]", src)
        _, src, _ = self.convert(shaft().rotate((0, 0, 0), (0, 1, 0), 90), "along_x")
        self.assertIn('export const along_x = cad.rotate(along_x_on_z, axis: "y", angle: 90 deg);', src)

    def test_a_flat_part_along_y_is_turned_back(self):
        plate = cq.Workplane("XY").box(40, 20, 6).faces(">Z").workplane().hole(5).rotate((0, 0, 0), (1, 0, 0), 90)
        _, src, _ = self.convert(plate, "upright")
        self.assertIn('cad.hole(blank, x: 0 mm, y: 0 mm, diameter: 5 mm, name: "hole")', src)
        self.assertIn('export const upright = cad.rotate(upright_on_z, axis: "x", angle: -90 deg);', src)

    def test_bolt_holes_on_a_turned_flange(self):
        _, src, done = self.convert(flange(), "flange")
        self.assertIn("turned, with features", done)
        self.assertIn("const turned = cad.revolve(profile);", src)
        self.assertEqual(src.count("cad.circle(radius: 3.3 mm"), 6)

    def test_a_cross_hole_a_flat_and_a_keyway(self):
        _, src, done = self.convert(featured_shaft(), "pin")
        self.assertIn("turned, with features", done)
        # the cross hole is one cylinder along X over its wall's length (the wall's two halves joined), written on Z
        # and turned back
        self.assertIn('const hole_1 = cad.rotate(cad.translate(cad.extrude(cad.circle(radius: 2.5 mm, x: -40 mm, '
                      'y: 0 mm), height: 20 mm), z: -10 mm), axis: "y", angle: 90 deg);', src)
        self.assertIn("cad.line(to: [4.358899 mm, 9 mm])", src)  # the flat's chord

    def test_the_volume_is_exact_where_the_file_approximates(self):
        # the file's own intersection curves around the cross hole are approximations; the default volume estimate
        # is 0.16 mm^3 off, the adaptive one agrees with the exact value to 1e-9 of the part
        f = step_of(featured_shaft(), self.tmp, "pin")
        exact = (math.pi * 100 * 60 - 389.6066703026931 - 234.63420042597008
                 - 20 * (100 * math.acos(0.9) - 9 * math.sqrt(19)))
        self.assertAlmostEqual(self.ci._volume(self.ci._solid(f)), exact, delta=1e-8 * exact)

    def test_planted_faults_are_caught(self):
        f, src, _ = self.convert(shaft(), "shaft")
        original = self.ci._solid(f)
        groove = src.replace("cad.line(to: [9 mm, 34 mm])", "cad.line(to: [9 mm, 34.01 mm])").replace(
            "cad.line(to: [8 mm, 34 mm])", "cad.line(to: [8 mm, 34.01 mm])")  # the groove 0.01 mm wider
        fillet = src.replace("through: [8.234315 mm, 19.234315 mm]", "through: [8.24 mm, 19.24 mm]")
        f2, src2, _ = self.convert(featured_shaft(), "pin")
        hole = src2.replace("radius: 2.5 mm, x: -40 mm", "radius: 2.5 mm, x: -40.01 mm")  # cross hole 0.01 mm off
        for bad, part, orig in ((groove, "shaft", original), (fillet, "shaft", original),
                                (hole, "pin", self.ci._solid(f2))):
            self.assertNotEqual(bad, src if part == "shaft" else src2)
            self.assertFalse(self.ci.matches(self.ci.compare(orig, self.ci._built(bad, part))))

    def test_an_edit_to_the_profile_is_the_edit_to_the_part(self):
        _, src, _ = self.convert(cq.Workplane("XY").circle(10).extrude(60), "rod")
        longer = src.replace("[0 mm, 60 mm]", "[0 mm, 90 mm]").replace("[10 mm, 60 mm]", "[10 mm, 90 mm]")
        self.assertNotEqual(longer, src)
        self.assertAlmostEqual(self.ci._volume(self.ci._built(longer, "rod")), math.pi * 100 * 90, delta=1e-6)

    def test_fillets_and_chamfers_on_level_edges(self):
        block = cq.Workplane("XY").box(30, 20, 10).edges("|Z").fillet(3).edges(">Z").chamfer(1)
        f, src, done = self.convert(block, "block")
        self.assertIn("straight, with fillets and chamfers", done)
        self.assertIn('export const block = cad.chamfer(plain, edges: "top", size: 1 mm, name: "chamfer_1");', src)
        both = (cq.Workplane("XY").box(50, 40, 10).faces(">Z").workplane().hole(10).edges(">Z").fillet(1.5)
                .edges("<Z").chamfer(0.5))
        f2, src2, _ = self.convert(both, "both")
        self.assertIn('const chamfered_1 = cad.chamfer(plain, edges: "bottom", size: 0.5 mm, name: "chamfer_1");', src2)
        self.assertIn('export const both = cad.fillet(chamfered_1, edges: "top", radius: 1.5 mm, name: "fillet_2");', src2)
        # planted: a fillet 0.01 mm too big, a chamfer on the wrong side
        for bad, orig, part in ((src2.replace("radius: 1.5 mm", "radius: 1.51 mm"), f2, "both"),
                                (src.replace('edges: "top", size: 1 mm', 'edges: "bottom", size: 1 mm'), f, "block")):
            self.assertFalse(self.ci.matches(self.ci.compare(self.ci._solid(orig), self.ci._built(bad, part))))


if __name__ == "__main__":
    unittest.main()
