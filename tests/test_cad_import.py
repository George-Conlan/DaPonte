"""Roadmap item 191d: `daponte import part.step` writes a part from another CAD program as Da Ponte source. The STEP files
here are made with CadQuery, as any CAD program would write them; each written source is built again and compared
with the file, and a part it cannot write exactly is kept as the file's solid, never written wrong."""
import contextlib
import io
import random
import re
import tempfile
import unittest
from pathlib import Path

from helpers import needs_cad

from daponte.cli import main as cli_main

try:
    import cadquery as cq
except ImportError:
    cq = None


def step_of(part, folder: Path, name: str) -> Path:
    f = folder / f"{name}.step"
    cq.exporters.export(part, str(f))
    return f


def plate():
    return (cq.Workplane("XY").box(80, 50, 6).faces(">Z").workplane()
            .rect(60, 30, forConstruction=True).vertices().hole(5.5).faces(">Z").workplane().hole(12))


def bracket():
    base = (cq.Workplane("XY").moveTo(0, 0).lineTo(70, 0).lineTo(70, 40).threePointArc((60, 50), (50, 40))
            .lineTo(0, 40).close().extrude(10))
    pocket = cq.Workplane("XY").center(40, 20).rect(20, 16).extrude(4).translate((0, 0, 6))
    slot = cq.Workplane("XY").center(20, 20).slot2D(18, 6).extrude(30).translate((0, 0, -5))
    hole = cq.Workplane("XY").center(58, 20).circle(4).extrude(30).translate((0, 0, -5))
    upright = cq.Workplane("XY").box(10, 40, 25, centered=False).translate((0, 0, 10))
    return base.cut(pocket).cut(slot).cut(hole).union(upright)


@needs_cad
class Import(unittest.TestCase):
    def setUp(self):
        from daponte import cad_import
        self.ci = cad_import
        self.tmp = Path(tempfile.mkdtemp())

    def built_volume(self, src: str, part: str) -> float:
        return self.ci._built(src, part).Volume()

    def test_a_plate_becomes_an_extrusion_and_hole_features(self):
        src, c, done = self.ci.convert(step_of(plate(), self.tmp, "plate"))
        self.assertTrue(self.ci.matches(c), done)
        self.assertIn("const blank = cad.translate(cad.extrude(", src)
        self.assertIn('cad.holes(blank, at: [', src)
        self.assertIn('diameter: 5.5 mm, name: "hole_1"', src)
        self.assertIn('diameter: 12 mm, name: "hole_2"', src)
        self.assertAlmostEqual(self.built_volume(src, "plate"), plate().val().Volume(), delta=1e-6 * 22751)

    def test_a_bracket_becomes_bodies_and_cuts(self):
        src, c, done = self.ci.convert(step_of(bracket(), self.tmp, "bracket"))
        self.assertTrue(self.ci.matches(c), done)
        for piece in ("const body_1 = ", "const body_2 = ", "const joined = cad.union(body_1, body_2);",
                      "const slot_1 = ", "const pocket_1 = ", "cad.arc(to: [50 mm, 40 mm], through: [60 mm, 50 mm])"):
            self.assertIn(piece, src)

    def test_countersunk_holes_become_countersinks(self):
        """A 90 degree countersink on a hole (as a 45 degree chamfer of its top edge reads in a STEP file) is written
        as the hole's countersink, with or without a fillet on the part's edges; a 60 degree one, which std.cad
        cannot make, is never written wrong."""
        def sunk(angle=90, fillet=False):
            p = cq.Workplane("XY").box(80, 50, 6)
            if fillet:
                p = p.edges("|Z").fillet(4)
            p = (p.faces(">Z").workplane().rect(60, 30, forConstruction=True).vertices()
                 .cskHole(5.5, 9, angle).faces(">Z").workplane().hole(12))
            return p
        for k, fillet in enumerate((False, True)):
            src, c, done = self.ci.convert(step_of(sunk(fillet=fillet), self.tmp, f"sunk{k}"))
            self.assertTrue(c is not None and self.ci.matches(c), done)
            self.assertIn("diameter: 5.5 mm, countersink: 9 mm", src)
            wider = src.replace("countersink: 9 mm", "countersink: 10 mm")
            self.assertLess(self.built_volume(wider, f"sunk{k}"), self.built_volume(src, f"sunk{k}"))
        # 60 degrees: never std.cad's countersink (90 degrees); kept as the file, or exact as the cones revolved
        src, c, done = self.ci.convert(step_of(sunk(angle=60), self.tmp, "sunk60"))
        self.assertTrue(c is None or self.ci.matches(c), done)
        self.assertNotIn("countersink: ", src)

    def test_blends_on_chosen_edges(self):
        """Fillets and chamfers of different sizes on edges no simple selector names are written on the edges they
        replaced, as cad.edges_at points on those edges; moving one point off its edge is refused, and a larger
        radius gives a different part."""
        part = (cq.Workplane("XY").box(60, 40, 15).edges(">Z and >Y").fillet(3).edges("<Z and <Y").fillet(1.5)
                .edges("<Z and >Y").chamfer(1).faces(">Z").workplane().hole(8))
        src, c, done = self.ci.convert(step_of(part, self.tmp, "chosen"))
        self.assertTrue(c is not None and self.ci.matches(c), done)
        for piece in ("cad.edges_at(points: [[0 mm, 20 mm, 7.5 mm]]), radius: 3 mm",
                      "cad.edges_at(points: [[0 mm, -20 mm, -7.5 mm]]), radius: 1.5 mm",
                      "cad.edges_at(points: [[0 mm, 20 mm, -7.5 mm]]), size: 1 mm"):
            self.assertIn(piece, src)
        bigger = src.replace("radius: 3 mm", "radius: 4 mm")
        self.assertLess(self.built_volume(bigger, "chosen"), self.built_volume(src, "chosen"))
        off = src.replace("[[0 mm, 20 mm, 7.5 mm]]", "[[0 mm, 19 mm, 7.5 mm]]")
        with self.assertRaises(Exception) as e:
            self.built_volume(off, "chosen")
        self.assertIn("is on no edge of the part", str(e.exception))

    def test_holes_from_the_side(self):
        """Round holes along X or Y as well as Z (so no turn of the part makes them all upright): through holes as
        hole features drilled from a side face; holes that cross another (which std.cad will not drill) or stop at a
        wall as cylinders cut over their own length."""
        block = cq.Workplane("XY").box(60, 40, 20).faces(">Z").workplane().center(20, 10).hole(6)
        apart = block.cut(cq.Workplane("XZ").pushPoints([(-15, 0), (15, 0)]).circle(2.5).extrude(100, both=True))
        crossing = (block.cut(cq.Workplane("XY").circle(4).extrude(30, both=True))  # an 8 mm hole the side one crosses
                    .cut(cq.Workplane("YZ").center(5, 2).circle(3).extrude(100, both=True)))
        bracket_ = (cq.Workplane("XY").box(60, 40, 8, centered=False)
                    .union(cq.Workplane("XY").box(8, 40, 40, centered=False))
                    .cut(cq.Workplane("YZ").center(20, 25).circle(4).extrude(8))  # through the upright only
                    .faces(">Z").workplane(origin=(0, 0, 8)).center(35, 20).hole(6))
        for name, part, want in (("apart", apart, 'face: "+y", name: "side_hole"'),
                                 ("crossing", crossing, "cad.cut(undrilled, side_hole_1)"),
                                 ("wall", bracket_, "cad.cylinder(radius: 4 mm, height: 9 mm)")):
            with self.subTest(name):
                src, c, done = self.ci.convert(step_of(part, self.tmp, name))
                self.assertTrue(c is not None and self.ci.matches(c), done)
                self.assertIn(want, src)

    def test_holes_at_any_angle_and_tilted_cuts(self):
        """A hole at 30 degrees from Z and a flat cut on a plane tilted 35 degrees (no turn of the part makes both
        upright): the part without them written as any other, the hole cut by a cylinder turned to its axis, the
        flat by a half-space on its plane; the rebuild is exact, and a tilt off by 0.1 degree is caught."""
        import math

        base = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
        base = base.faces(">Z").workplane().rect(20, 10).cutBlind(-6)
        d = (math.sin(math.radians(30)), 0, math.cos(math.radians(30)))
        hole = cq.Workplane(cq.Plane(origin=(10, 5, 10), xDir=(0, 1, 0), normal=d)).circle(3).extrude(40, both=True)
        cut = (cq.Workplane("XY").box(200, 200, 200).translate((0, 0, 100))
               .rotate((0, 0, 0), (0, 1, 0), 35).translate((30, 0, 12)))
        f = step_of(base.cut(hole).cut(cut), self.tmp, "tilted")
        src, c, done = self.ci.convert(f)
        self.assertTrue(c is not None and self.ci.matches(c), done)
        self.assertIn("1 hole(s), 1 tilted cut(s) off its axis", done)
        self.assertIn('axis: "x", angle: 30 deg', src)
        self.assertIn('axis: "x", angle: 35 deg', src)
        self.assertIn("// a flat cut: everything past the plane through", src)
        bad = src.replace('axis: "x", angle: 35 deg', 'axis: "x", angle: 35.1 deg')
        self.assertNotEqual(bad, src)
        self.assertFalse(self.ci.matches(self.ci.compare(self.ci._solid(f), self.ci._built(bad, "tilted"))))
        # a countersink on the angled hole: its cone revolved and turned to the hole's axis
        csk = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
        csk = csk.cut(cq.Workplane(cq.Plane(origin=(0, 0, 10), xDir=(0, 1, 0), normal=d)).circle(3).extrude(40, both=True))
        csk = csk.cut(cq.Workplane().add(cq.Solid.makeCone(0, 30, 30, pnt=cq.Vector(0, 0, 10) + cq.Vector(*d) * 4,
                                                            dir=cq.Vector(*d))))
        f = step_of(csk, self.tmp, "csk")
        src, c, done = self.ci.convert(f)
        self.assertTrue(c is not None and self.ci.matches(c), done)
        self.assertIn("1 hole(s), 1 cone(s) off its axis", done)
        self.assertIn("cad.revolve(cad.polygon([[0 mm,", src)

    def test_fillets_with_a_hole_at_an_angle(self):
        """Fillets on the top edges both ways (their rounds are cylinders along X and Y, convex) and a hole at 30
        degrees: only the hole is taken off the axis (a round face whose material lies outside it); the fillets
        are left to the part without it, written straight and filleted. Before, the fillets were taken for holes
        and the part was kept as the file. A fillet 0.1 mm off is caught."""
        import math

        base = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10)).edges(">Z").fillet(4)
        d = (math.sin(math.radians(30)), 0, math.cos(math.radians(30)))
        hole = cq.Workplane(cq.Plane(origin=(10, 5, 10), xDir=(0, 1, 0), normal=d)).circle(3).extrude(40, both=True)
        f = step_of(base.cut(hole), self.tmp, "rounded")
        src, c, done = self.ci.convert(f)
        self.assertTrue(c is not None and self.ci.matches(c), done)
        self.assertIn("with fillets and chamfers, with 1 hole(s) off its axis", done)
        self.assertIn("radius: 4 mm", src)
        bad = src.replace("radius: 4 mm", "radius: 4.1 mm", 1)
        self.assertNotEqual(bad, src)
        self.assertFalse(self.ci.matches(self.ci.compare(self.ci._solid(f), self.ci._built(bad, "rounded"))))

    def test_a_block_rounded_on_every_edge(self):
        """A block with every edge rounded and a hole through it: the comparison's points once misread the
        rebuild's corners (a fillet over edges already rounded leaves tori of no major radius, which Open CASCADE's
        classifier misjudges) and refused an exact rebuild; a disagreement now counts only when rays from the
        point agree. The hole moved 1 mm (the same volume and box) is still caught."""
        part = (cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10)).edges().fillet(3)
                .faces(">Z").workplane().hole(8))
        f = step_of(part, self.tmp, "rounded_block")
        src, c, done = self.ci.convert(f)
        self.assertTrue(c is not None and self.ci.matches(c), done)
        # one side's edges, the fillet running on round the smooth loops (all edges would round the hole's rim)
        self.assertIn("radius: 3 mm", src)
        moved = (cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10)).edges().fillet(3)
                 .faces(">Z").workplane().center(1, 0).hole(8))
        self.assertFalse(self.ci.matches(self.ci.compare(self.ci._solid(f), moved.val())))
        # the points themselves, rays and all, still see a hole moved 15 mm (as the comparison asks them to when
        # the boolean fails)
        far = (cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10)).edges().fillet(3)
               .faces(">Z").workplane().center(15, 0).hole(8))
        self.assertGreater(self.ci._points_disagree(self.ci._solid(f), far.val()), 100)
        self.assertEqual(self.ci._points_disagree(self.ci._solid(f), self.ci._solid(f)), 0)

    def test_common_shop_parts(self):
        """Parts as a shop draws them every day, each written exactly: counterbored holes, a flange on a bolt
        circle with a rounded rim, a pocket with a rounded floor, a block chamfered on every edge, a through slot,
        a shaft with chamfered ends and a keyway, an L-bracket with an inside fillet and a side hole, and a block
        rounded on its top edges both ways."""
        box = lambda: cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))  # noqa: E731
        parts = {
            "cbore_plate": (cq.Workplane("XY").box(80, 50, 10).faces(">Z").workplane()
                            .rect(60, 30, forConstruction=True).vertices().cboreHole(6, 10, 4)),
            "flange": (cq.Workplane("XY").circle(40).extrude(10).faces(">Z").workplane().polarArray(30, 0, 360, 6)
                       .hole(6).faces(">Z").workplane().hole(20).edges(">Z").fillet(1.5)),
            "pocket_floor": box().faces(">Z").workplane().rect(30, 20).cutBlind(-8).faces(">Z[1]").edges().fillet(2),
            "chamfer_all": box().edges().chamfer(2),
            "slot": box().faces(">Z").workplane().slot2D(30, 8).cutThruAll(),
            "shaft_key": (cq.Workplane("YZ").circle(10).extrude(80).faces(">X").chamfer(1).faces("<X").chamfer(1)
                          .cut(cq.Workplane("XY").box(30, 6, 4).translate((40, 0, 9)))),
            "bracket": (cq.Workplane("XZ").polyline([(0, 0), (50, 0), (50, 6), (6, 6), (6, 40), (0, 40)]).close()
                        .extrude(-30).edges("|Y and (not <X) and (not >X)")
                        .edges(cq.selectors.NearestToPointSelector((6, 15, 6))).fillet(4)
                        .faces("<X").workplane().center(15, 25).hole(6)),
            "top_rounds": box().edges(">Z").fillet(4),
        }
        for name, part in parts.items():
            with self.subTest(name):
                src, c, done = self.ci.convert(step_of(part, self.tmp, name))
                self.assertTrue(c is not None and self.ci.matches(c), done)

    def test_a_boss_at_an_angle(self):
        """A round boss standing at 30 degrees on a block, bored along its axis: its round face goes all the way
        round (a fillet's goes part of the way), so it is taken off the axis with its end and added back as a
        cylinder turned to its axis, reaching 0.5 mm into the block; the bore is cut after it. A tilt off by 0.1
        degree is caught."""
        import math

        d = (math.sin(math.radians(30)), 0, math.cos(math.radians(30)))
        block = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
        boss = cq.Workplane(cq.Plane(origin=(0, 0, 10), xDir=(0, 1, 0), normal=d)).circle(6).extrude(22)
        bore = cq.Workplane(cq.Plane(origin=(0, 0, 10), xDir=(0, 1, 0), normal=d)).circle(3).extrude(40, both=True)
        f = step_of(block.union(boss).cut(bore), self.tmp, "bossed")
        src, c, done = self.ci.convert(f)
        self.assertTrue(c is not None and self.ci.matches(c), done)
        self.assertIn("1 boss(es), 1 hole(s)", done)
        self.assertIn("cad.union(", src)
        bad = src.replace('axis: "x", angle: 30 deg', 'axis: "x", angle: 30.1 deg')
        self.assertNotEqual(bad, src)
        self.assertFalse(self.ci.matches(self.ci.compare(self.ci._solid(f), self.ci._built(bad, "bossed"))))

    def test_a_round_along_a_tilted_edge(self):
        """A flat cut at a compound angle (no turn of the part makes it upright) whose edge with the top is
        rounded: the round is taken off with the cut and put back last, on the edge where its two flat neighbours
        meet (cad.edges_at a point on it). A radius 0.1 mm off is caught, and a point moved off the edge refused."""
        block = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
        cut = (cq.Workplane("XY").box(200, 200, 200).translate((0, 0, 100)).rotate((0, 0, 0), (0, 1, 0), 35)
               .rotate((0, 0, 0), (0, 0, 1), 25).translate((30, 0, 12)))
        part = block.cut(cut).edges(cq.selectors.NearestToPointSelector((17.4, 0, 20))).fillet(3)
        f = step_of(part, self.tmp, "tilt_round")
        src, c, done = self.ci.convert(f)
        self.assertTrue(c is not None and self.ci.matches(c), done)
        self.assertIn("1 round(s), 1 tilted cut(s) off its axis", done)
        self.assertIn("edges: cad.edges_at(points: [[", src)
        bad = src.replace("radius: 3 mm", "radius: 3.1 mm")
        self.assertNotEqual(bad, src)
        self.assertFalse(self.ci.matches(self.ci.compare(self.ci._solid(f), self.ci._built(bad, "tilt_round"))))
        import re
        off = re.sub(r"points: \[\[([-0-9.]+) mm", lambda m: f"points: [[{float(m.group(1)) + 1:g} mm", src, count=1)
        self.assertNotEqual(off, src)
        with self.assertRaises(Exception):
            self.ci._built(off, "tilt_round")

    def test_sloped_walls_of_grooves_and_pockets(self):
        """A V-groove and a tapered pocket (sloped walls with the part on both sides of each, as on a printed
        robot-arm plate): a half-space past one wall would take the part across the groove, so each piece the walls
        take off is written as where its own flat faces' inner sides overlap; the rebuild is exact, and a wall
        moved 0.01 mm is caught."""
        import math

        base = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
        groove = (cq.Workplane("XZ").polyline([(-19, 20.001), (-11, 20.001), (-15, 16)]).close()
                  .extrude(25, both=True))
        pocket = cq.Workplane("XY", origin=(15, 0, 20.001)).rect(16, 12).extrude(-5.001, taper=30)
        d = (math.sin(math.radians(30)), 0, math.cos(math.radians(30)))
        hole = cq.Workplane(cq.Plane(origin=(0, 10, 10), xDir=(0, 1, 0), normal=d)).circle(3).extrude(40, both=True)
        f = step_of(base.cut(groove).cut(pocket).cut(hole), self.tmp, "sloped")
        src, c, done = self.ci.convert(f)
        self.assertTrue(c is not None and self.ci.matches(c), done)
        self.assertIn("flat faces overlap", src)
        self.assertNotIn("everything past the plane", src)  # no wall's half-space: the part is on both sides
        m = re.search(r"cad\.translate\(cad\.rotate\(cad\.rotate\(cad\.box[^;]*?, x: (-?[0-9.]+) mm", src.split("flat faces overlap")[1])
        self.assertIsNotNone(m)
        bad = src.replace(f"x: {m.group(1)} mm", f"x: {float(m.group(1)) + 0.01:.6f} mm", 1)
        self.assertNotEqual(bad, src)
        self.assertFalse(self.ci.matches(self.ci.compare(self.ci._solid(f), self.ci._built(bad, "sloped"))))

    def test_counterbores_at_an_angle(self):
        """Counterbored holes at an angle (as on a printed robot-arm base): the part without them keeps no step
        or narrow hole, and the wide part's cutter stops at the step (past it the narrow hole leaves the axis open,
        but the step's ring is solid); the rebuild is exact, and a counterbore 0.01 mm deeper is caught."""
        import math

        base = cq.Workplane("XY").box(50, 30, 12).translate((0, 0, 6))
        d = (math.sin(math.radians(25)), 0, math.cos(math.radians(25)))
        part = base
        for x in (-12, 12):
            top = (x + 12 * d[0] / d[2], 0, 12)
            pl = cq.Plane(origin=(top[0] + 6 * d[0], 0, top[2] + 6 * d[2]), xDir=(0, 1, 0), normal=d)
            wide = cq.Workplane(pl).circle(3).extrude(-10)  # 6 mm above the top to 4 mm below it, along the axis
            narrow = cq.Workplane(pl).circle(1.5).extrude(-40)
            part = part.cut(wide).cut(narrow)
        f = step_of(part, self.tmp, "cbore")
        src, c, done = self.ci.convert(f)
        self.assertTrue(c is not None and self.ci.matches(c), done)
        self.assertIn("hole(s)", done)
        m = re.search(r"cad\.cylinder\(radius: 3 mm, height: ([0-9.]+) mm\)", src)
        self.assertIsNotNone(m, src)
        bad = src.replace(f"radius: 3 mm, height: {m.group(1)} mm", f"radius: 3 mm, height: {float(m.group(1)) + 0.02:.6f} mm", 1)
        self.assertNotEqual(bad, src)
        self.assertFalse(self.ci.matches(self.ci.compare(self.ci._solid(f), self.ci._built(bad, "cbore"))))

    def test_the_written_source_is_the_part_to_edit(self):
        # a person changes the plate's thickness in the written source: the part follows
        src, _, _ = self.ci.convert(step_of(plate(), self.tmp, "plate"))
        thicker = src.replace("height: 6 mm", "height: 9 mm")
        self.assertNotEqual(thicker, src)
        self.assertAlmostEqual(self.built_volume(thicker, "plate") / self.built_volume(src, "plate"), 1.5, places=6)

    def test_a_part_it_cannot_write_is_kept_as_the_file(self):
        # an outline with a spline edge: not lines and arcs, so not written as features (yet)
        block = (cq.Workplane("XY").moveTo(0, 0).lineTo(30, 0).spline([(20, 15), (0, 20)], includeCurrent=True)
                 .close().extrude(10))
        f = step_of(block, self.tmp, "block")
        src, c, done = self.ci.convert(f)
        self.assertIsNone(c)
        self.assertIn("kept as the STEP file's solid", done)
        self.assertIn('export const block = cad.import_step("block.step");', src)
        self.assertIn("not converted to features: a face is curved other than round", src)
        # the written file, beside the STEP file, builds the file's part
        (self.tmp / "block.dp").write_text(src, encoding="utf-8", newline="\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli_main(["eval", str(self.tmp / "block.dp"), "--python"]), 0)
        self.assertIn("parts.block = Part(volume", out.getvalue())

    def test_a_freeform_part_is_kept_at_once(self):
        # a loft between a square and a circle has spline faces, which no form writes: said at once, with how many,
        # not after the whole search budget
        import time

        loft = (cq.Workplane("XY").rect(20, 20).workplane(offset=15).circle(6).loft()
                .faces(">Z").workplane().hole(4))
        f = step_of(loft, self.tmp, "loft")
        t = time.monotonic()
        src, c, done = self.ci.convert(f, budget=300)
        self.assertLess(time.monotonic() - t, 30)
        self.assertIsNone(c)
        self.assertRegex(done, r"\d+ freeform spline surface")
        self.assertIn('cad.import_step("loft.step")', src)

    def test_the_comparison_catches_a_wrong_rebuild(self):
        # planted faults in a written source: one hole moved 0.01 mm, the plate 0.01 mm short
        f = step_of(plate(), self.tmp, "plate")
        src, _, _ = self.ci.convert(f)
        original = self.ci._solid(f)
        moved = src.replace("[30 mm, 15 mm]", "[30.01 mm, 15 mm]")
        short = re.sub(r"start: \[40 mm, 25 mm\]", "start: [39.99 mm, 25 mm]", src).replace(
            "cad.line(to: [40 mm, 25 mm])", "cad.line(to: [39.99 mm, 25 mm])").replace(
            "cad.line(to: [40 mm, -25 mm])", "cad.line(to: [39.99 mm, -25 mm])")
        for bad in (moved, short):
            self.assertNotEqual(bad, src)
            self.assertFalse(self.ci.matches(self.ci.compare(original, self.ci._built(bad, "plate"))))

    def test_random_parts_are_written_exactly_or_kept(self):
        rng = random.Random(7)
        written = 0
        for k in range(8):
            L, W, H = rng.uniform(40, 100), rng.uniform(30, 70), rng.uniform(4, 12)
            part = cq.Workplane("XY").box(L, W, H, centered=(True, True, False))
            for _ in range(rng.randint(1, 3)):
                part = part.cut(cq.Workplane("XY").circle(rng.uniform(1.5, 4)).extrude(100)
                                .translate((rng.uniform(-L / 3, L / 3), rng.uniform(-W / 3, W / 3), -50)))
            if rng.random() < 0.7:
                d = rng.uniform(1, H - 1)
                part = part.cut(cq.Workplane("XY").rect(rng.uniform(5, L / 3), rng.uniform(5, W / 3)).extrude(50)
                                .translate((rng.uniform(-L / 5, L / 5), rng.uniform(-W / 5, W / 5), H - d)))
            if len(part.val().Solids()) != 1:
                continue
            f = step_of(part, self.tmp, f"r{k}")
            src, c, done = self.ci.convert(f)
            if c is None:
                self.assertIn("cad.import_step(", src)
                continue
            written += 1
            # checked again by points, independently of the boolean the converter used
            self.assertEqual(self.ci._points_disagree(self.ci._solid(f), self.ci._built(src, f"r{k}"), n=4000), 0)
        self.assertGreaterEqual(written, 6)

    def test_the_command_writes_the_file(self):
        f = step_of(plate(), self.tmp, "plate")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli_main(["import", str(f)]), 0)
        self.assertIn("converted", out.getvalue())
        self.assertTrue((self.tmp / "plate.dp").is_file())
        again = io.StringIO()
        with contextlib.redirect_stdout(again):
            self.assertEqual(cli_main(["import", str(f)]), 0)  # the same file again: already up to date
        self.assertIn("already up to date", again.getvalue())
        (self.tmp / "plate.dp").write_text("module mine {}\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cli_main(["import", str(f)])  # the person's own file, the STEP file unchanged: nothing to carry in
        self.assertEqual((self.tmp / "plate.dp").read_text(encoding="utf-8"), "module mine {}\n")


if __name__ == "__main__":
    unittest.main()
