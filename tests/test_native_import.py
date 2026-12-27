"""Roadmap items 180 and 191: `daponte import` in the compiler written in Da Ponte, so the Da Ponte people download (no
Python on their machine) turns a STEP file from any CAD program into Da Ponte source. Each part here is converted by
both compilers and the two sources must be the same to the byte; a part the native converter has no form for yet is
kept as the STEP file's solid, never written wrong; and the comparison that decides it is shown to fail on a part
that differs by 0.01 mm."""
import re
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import needs_cad

from daponte import native

try:
    import cadquery as cq
except ImportError:
    cq = None

STDLIB = Path(__file__).resolve().parents[1] / "src" / "daponte" / "stdlib"


def parts():
    box = lambda: cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))  # noqa: E731
    return {
        "plate": (cq.Workplane("XY").box(80, 50, 6).faces(">Z").workplane().rect(60, 30, forConstruction=True)
                  .vertices().hole(5.5).faces(">Z").workplane().hole(12)),
        "bracket": (cq.Workplane("XY").moveTo(0, 0).lineTo(70, 0).lineTo(70, 40).threePointArc((60, 50), (50, 40))
                    .lineTo(0, 40).close().extrude(10)
                    .cut(cq.Workplane("XY").center(40, 20).rect(20, 16).extrude(4).translate((0, 0, 6)))
                    .cut(cq.Workplane("XY").center(20, 20).slot2D(18, 6).extrude(30).translate((0, 0, -5)))
                    .union(cq.Workplane("XY").box(10, 40, 25, centered=False).translate((0, 0, 10)))),
        "stepped": box().union(cq.Workplane("XY").box(30, 20, 10).translate((0, 0, 25))),
        "cbore": (cq.Workplane("XY").box(80, 50, 10).faces(">Z").workplane().rect(60, 30, forConstruction=True)
                  .vertices().cboreHole(6, 10, 4)),
        "turned": (cq.Workplane("XZ").polyline([(0, 0), (20, 0), (20, 10), (12, 10), (12, 40), (8, 45), (0, 45)])
                   .close().revolve(360, (0, 0, 0), (0, 1, 0))),
        "along_x": cq.Workplane("YZ").box(40, 30, 80).faces(">X").workplane().hole(8),
        "along_y": cq.Workplane("XZ").circle(15).extrude(-60).faces(">Y").workplane().hole(6),
        # level edges filleted or chamfered, holes countersunk: written as the part without them, then each
        "fillet_top": box().edges(">Z").fillet(3),
        "mixed": box().edges("|Z").fillet(6).edges(">Z").chamfer(1.5),
        "csink": (cq.Workplane("XY").box(80, 50, 8).translate((0, 0, 4)).faces(">Z").workplane()
                  .rect(60, 30, forConstruction=True).vertices().cskHole(5, 10, 90)),
        "two_sizes": box().edges(">Z").fillet(3).edges("<Z").fillet(1),
        # edges no selector names alone: picked by the points at their middles
        "one_edge": box().edges(">Z").edges(">X").fillet(4),
        "three_kinds": box().edges(">Z").edges(">X").fillet(4).edges("<Z").chamfer(1).edges(">Z").edges("<X").fillet(2),
        # holes drilled from the side, along X and along Y; and through a filleted block (its rounded edges, also
        # round faces along X and Y, are told from holes by what lies on their axes)
        "cross": (cq.Workplane("XY").box(60, 40, 30).translate((0, 0, 15))
                  .cut(cq.Workplane("YZ").circle(4).extrude(100).translate((-50, 5, 12)))
                  .cut(cq.Workplane("XZ").circle(3).extrude(-100).translate((10, -50, 18)))),
        "fillet_side": (box().edges(">Z").fillet(3).cut(cq.Workplane("YZ").circle(3).extrude(100).translate((-50, 0, 8)))),
        # holes, countersinks and bosses at an angle, and a flat cut on a tilted plane: the part without them, then
        # each turned to its axis
        "tilted": tilted(),
        "csk_angled": csk_angled(),
        "bossed": bossed(),
        # a round along a tilted edge (taken off with the cut, put back last on the edge it replaced); sloped walls of
        # a V-groove and a tapered pocket (each piece they take off where its faces' inner sides overlap); a V-groove
        # running out to a hole (a hollow where its walls' open sides overlap); a block chamfered on every edge
        "tilt_round": tilt_round(),
        "sloped": sloped(),
        "vgroove_hole": vgroove_hole(),
        "chamfered": box().edges().chamfer(2),
        # turned parts with features turning cannot make: bolt holes, a cross hole, a flat and a keyway
        "flange": flange(),
        "pin": pin(),
    }


TILT = (math.sin(math.radians(30)), 0, math.cos(math.radians(30)))


def _at_30(origin, r, both=True, length=40):
    w = cq.Workplane(cq.Plane(origin=origin, xDir=(0, 1, 0), normal=TILT)).circle(r)
    return w.extrude(length, both=both)


def tilted():
    base = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10)).faces(">Z").workplane().rect(20, 10).cutBlind(-6)
    cut = (cq.Workplane("XY").box(200, 200, 200).translate((0, 0, 100)).rotate((0, 0, 0), (0, 1, 0), 35)
           .translate((30, 0, 12)))
    return base.cut(_at_30((10, 5, 10), 3)).cut(cut)


def csk_angled():
    c = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10)).cut(_at_30((0, 0, 10), 3))
    cone = cq.Solid.makeCone(0, 30, 30, pnt=cq.Vector(0, 0, 10) + cq.Vector(*TILT) * 4, dir=cq.Vector(*TILT))
    return c.cut(cq.Workplane().add(cone))


def bossed():
    block = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
    return block.union(_at_30((0, 0, 10), 6, both=False, length=22)).cut(_at_30((0, 0, 10), 3))


def tilt_round():
    block = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
    cut = (cq.Workplane("XY").box(200, 200, 200).translate((0, 0, 100)).rotate((0, 0, 0), (0, 1, 0), 35)
           .rotate((0, 0, 0), (0, 0, 1), 25).translate((30, 0, 12)))
    return block.cut(cut).edges(cq.selectors.NearestToPointSelector((17.4, 0, 20))).fillet(3)


def _groove():
    return cq.Workplane("XZ").polyline([(-19, 20.001), (-11, 20.001), (-15, 16)]).close().extrude(25, both=True)


def sloped():
    base = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
    pocket = cq.Workplane("XY", origin=(15, 0, 20.001)).rect(16, 12).extrude(-5.001, taper=30)
    hole = cq.Workplane(cq.Plane(origin=(0, 10, 10), xDir=(0, 1, 0), normal=TILT)).circle(3).extrude(40, both=True)
    return base.cut(_groove()).cut(pocket).cut(hole)


def vgroove_hole():
    base = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
    return base.cut(_groove()).cut(cq.Workplane("XY").circle(3).extrude(30).translate((-15, 0, -5)))


def lpocket():
    """An L-shaped pocket with tapered walls: neither compiler finds a form that rebuilds it exactly."""
    base = cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10))
    pocket = (cq.Workplane("XY", origin=(0, 0, 20.001))
              .polyline([(-20, -12), (10, -12), (10, 0), (0, 0), (0, 12), (-20, 12)]).close().extrude(-6.001, taper=20))
    return base.cut(pocket)


def flange():
    prof = (cq.Workplane("XZ").moveTo(10, 0).lineTo(40, 0).lineTo(40, 8).lineTo(16, 8)
            .threePointArc((16 - 2 / math.sqrt(2), 10 - 2 / math.sqrt(2)), (14, 10))
            .lineTo(14, 30).lineTo(10, 30).close())
    part = prof.revolve(360, (0, 0, 0), (0, 1, 0))
    for k in range(6):
        a = math.radians(60 * k + 15)
        part = part.cut(cq.Workplane("XY").center(30 * math.cos(a), 30 * math.sin(a)).circle(3.3).extrude(20)
                        .translate((0, 0, -5)))
    return part


def pin():
    sh = cq.Workplane("XY").circle(10).extrude(60)
    sh = sh.cut(cq.Workplane("YZ").center(0, 40).circle(2.5).extrude(30, both=True))
    sh = sh.cut(cq.Workplane("XY").box(30, 30, 20).translate((0, 24, 10)))
    return sh.cut(cq.Workplane("XY").box(4, 6, 20).translate((0, -10, 50)))


@needs_cad
@unittest.skipUnless(shutil.which("g++") and cq is not None, "needs g++ and CadQuery")
class NativeImport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = native.compiler()
        cls.worker = native.cad_worker()
        cls.mesher = native.mesh_worker()
        if cls.worker is None:
            raise unittest.SkipTest("the native CAD worker is not built here")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def native_import(self, step: Path, out: Path, *more: str) -> str:
        work = self.tmp / "work"
        work.mkdir(exist_ok=True)
        mesh = ["--mesh", str(self.mesher)] if self.mesher else []
        r = subprocess.run([str(self.exe), "--import", str(step), str(STDLIB), "--out", str(out),
                            "--cad", str(self.worker), "--work", str(work), *mesh, *more],
                           capture_output=True, text=True, encoding="utf-8", timeout=900)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def test_both_compilers_write_the_same_source(self):
        from daponte import cad_import
        for name, part in parts().items():
            with self.subTest(name):
                step = self.tmp / f"{name}.step"
                cq.exporters.export(part, str(step))
                py_src, c, done = cad_import.convert(step)
                self.assertTrue(c is not None and cad_import.matches(c), done)
                out = self.tmp / f"{name}.dp"
                said = self.native_import(step, out)
                self.assertIn("converted (", said)
                written = out.read_text(encoding="utf-8")
                self.assertEqual(written, py_src)
                self.assertTrue((self.tmp / ".daponte" / "import" / f"{name}.dp.json").exists())

    def test_a_part_with_no_native_form_yet_is_kept_as_the_file(self):
        """A loft from a rectangle to a circle has spline faces no way of writing it makes exactly: kept, not
        written, as the Python compiler keeps it."""
        step = self.tmp / "lofted.step"
        cq.exporters.export(cq.Workplane("XY").rect(40, 30).workplane(offset=20).circle(10).loft(), str(step))
        out = self.tmp / "lofted.dp"
        said = self.native_import(step, out)
        self.assertIn("kept as the STEP file's solid", said)
        self.assertIn('cad.import_step("lofted.step")', out.read_text(encoding="utf-8"))

    def test_a_part_neither_compiler_rebuilds_is_kept_alike(self):
        """An L-shaped pocket with tapered walls: each sloped face pushed out along its normal does not give it
        back, so both compilers keep it as the STEP solid, with the same file and the same reason. The last form each
        got to build is the one it reports: Gmsh's kernel refuses one that CadQuery's builds, so that volume may differ."""
        from daponte import cad_import
        step = self.tmp / "lpocket.step"
        cq.exporters.export(lpocket(), str(step))
        py_src, c, done = cad_import.convert(step)
        self.assertIn("kept as the STEP file's solid", done)
        out = self.tmp / "lpocket.dp"
        said = self.native_import(step, out)
        reason = "kept as the STEP file's solid: the rebuilt part differs from the file (volume 45067.6 vs "
        self.assertIn(reason, done)
        self.assertIn(reason, said)

        def but_the_volume(src: str) -> str:
            return re.sub(r"vs [0-9.]+ mm\^3, [0-9.e+]+ mm\^3 not shared", "vs ...", src)

        self.assertEqual(but_the_volume(out.read_text(encoding="utf-8")), but_the_volume(py_src))

    def test_a_fillet_of_the_wrong_size_is_not_taken_for_the_part(self):
        """The search writes each fillet at the size the file's faces give; a part rebuilt with the fillet 0.05 mm
        bigger (the same source with one number changed) must fail the comparison that accepted the right one."""
        from daponte import cad_import
        step = self.tmp / "fillet_top.step"
        cq.exporters.export(cq.Workplane("XY").box(60, 40, 20).translate((0, 0, 10)).edges(">Z").fillet(3), str(step))
        out = self.tmp / "fillet_top.dp"
        self.native_import(step, out)
        src = out.read_text(encoding="utf-8")
        self.assertIn("radius: 3 mm", src)
        wrong = src.replace("radius: 3 mm", "radius: 3.05 mm")
        rebuilt = cad_import._built(wrong, "fillet_top")
        self.assertFalse(cad_import.matches(cad_import.compare(cad_import._solid(step), rebuilt)))

    def python_import(self, step: Path, out: Path, *more: str) -> str:
        import contextlib
        import io

        from daponte.cli import main as cli_main
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            rc = cli_main(["import", str(step), "--out", str(out), *more])
        self.assertEqual(rc, 0, said.getvalue())
        return said.getvalue()

    def test_an_assembly_and_its_milling_jobs(self):
        """A STEP file of several parts (a plate, four of one standoff, a bracket placed twice, one turned about a
        skew axis): one file per distinct part and one placing every instance, each with a milling job (--cnc),
        every file the same from both compilers; a turn planted the wrong way is refused by the placement check."""
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_cad_assembly import robot

        from daponte import cad_assembly
        py, nat = self.tmp / "py", self.tmp / "nat"
        py.mkdir()
        nat.mkdir()
        step = robot(self.tmp)
        self.python_import(step, py / "robot.dp", "--cnc", "--time", "120")
        said = self.native_import(step, nat / "robot.dp", "--cnc")
        self.assertIn("7 instance(s) of 3 part(s)", said)
        self.assertIn("3 part(s) written as features", said)
        names = sorted(f.name for f in (py / "robot_parts").glob("*.dp"))
        self.assertEqual(names, ["base_plate.dp", "base_plate_cnc.dp", "bracket.dp", "bracket_cnc.dp", "standoff.dp",
                                 "standoff_cnc.dp"])
        self.assertEqual(sorted(f.name for f in (nat / "robot_parts").glob("*.dp")), names)
        self.assertEqual((nat / "robot.dp").read_text(encoding="utf-8"), (py / "robot.dp").read_text(encoding="utf-8"))
        for n in names:
            with self.subTest(n):
                self.assertEqual((nat / "robot_parts" / n).read_text(encoding="utf-8"),
                                 (py / "robot_parts" / n).read_text(encoding="utf-8"))
        protos, insts = cad_assembly.read(step)
        for i, n in zip(insts, cad_assembly._unique([i.name for i in insts])):
            i.ident = n
        cad_assembly.check(nat / "robot.dp", protos, insts, "robot")
        text = (nat / "robot.dp").read_text(encoding="utf-8")
        bad = text.replace("rot_y(90 deg)", "rot_y(-90 deg)")
        self.assertNotEqual(bad, text)
        (nat / "robot.dp").write_text(bad, encoding="utf-8", newline="\n")
        with self.assertRaises(RuntimeError):
            cad_assembly.check(nat / "robot.dp", protos, insts, "robot")

    def test_a_milling_job_for_one_part(self):
        """--cnc on one part: its milling job the same from both compilers; one the person edited is kept."""
        step = self.tmp / "plate.step"
        cq.exporters.export(parts()["plate"], str(step))
        py, nat = self.tmp / "py", self.tmp / "nat"
        py.mkdir()
        nat.mkdir()
        self.python_import(step, py / "plate.dp", "--cnc")
        said = self.native_import(step, nat / "plate.dp", "--cnc")
        self.assertIn("a milling job for plate", said)
        job = (nat / "plate_cnc.dp").read_text(encoding="utf-8")
        self.assertEqual(job, (py / "plate_cnc.dp").read_text(encoding="utf-8"))
        edited = job.replace('material: "6061-t6"', 'material: "7075-t6"')
        self.assertNotEqual(edited, job)
        (nat / "plate_cnc.dp").write_text(edited, encoding="utf-8", newline="\n")
        self.assertIn("kept your", self.native_import(step, nat / "plate.dp", "--cnc"))
        self.assertEqual((nat / "plate_cnc.dp").read_text(encoding="utf-8"), edited)

    def planted(self, name: str, part, right: str, wrong: str) -> None:
        """The native import of a part, then the same source with one number changed: the rebuild of the changed
        source must fail the comparison that accepted the import."""
        from daponte import cad_import
        step = self.tmp / f"{name}.step"
        cq.exporters.export(part, str(step))
        out = self.tmp / f"{name}.dp"
        self.assertIn("converted (", self.native_import(step, out))
        src = out.read_text(encoding="utf-8")
        self.assertIn(right, src)
        bad = src.replace(right, wrong, 1)
        original = cad_import._solid(step)
        self.assertTrue(cad_import.matches(cad_import.compare(original, cad_import._built(src, name))))
        self.assertFalse(cad_import.matches(cad_import.compare(original, cad_import._built(bad, name))))

    def test_a_boss_tilted_a_tenth_of_a_degree_off_is_caught(self):
        self.planted("bossed", bossed(), 'axis: "x", angle: 30 deg', 'axis: "x", angle: 30.1 deg')

    def test_a_round_along_a_tilted_edge_a_tenth_too_big_is_caught(self):
        self.planted("tilt_round", tilt_round(), "radius: 3 mm", "radius: 3.1 mm")

    def test_a_cross_hole_a_twentieth_too_big_is_caught(self):
        self.planted("pin", pin(), "radius: 2.5 mm", "radius: 2.55 mm")

    def test_the_comparison_catches_a_part_off_by_a_hundredth(self):
        """The native worker's comparison, which decides whether a written source is the part, on a plate and the
        same plate with its middle hole 0.01 mm bigger: they must not match (and the plate must match itself)."""
        a, b = self.tmp / "a.step", self.tmp / "b.step"
        plate = lambda d: (cq.Workplane("XY").box(80, 50, 6).faces(">Z").workplane().hole(d))  # noqa: E731
        cq.exporters.export(plate(12), str(a))
        cq.exporters.export(plate(12.01), str(b))
        ba, bb, ba2 = (self.tmp / n for n in ("a.brep", "b.brep", "a2.brep"))
        req = (f"brep {ba.as_posix()} step {a.as_posix()};brep {bb.as_posix()} step {b.as_posix()};"
               f"brep {ba2.as_posix()} step {a.as_posix()};differ {ba.as_posix()} {bb.as_posix()};"
               f"differ {ba.as_posix()} {ba2.as_posix()}")
        r = subprocess.run([str(self.worker), req], capture_output=True, text=True, timeout=600)
        lines = [ln.split() for ln in r.stdout.splitlines() if ln.startswith("differ")]
        self.assertEqual(len(lines), 2, r.stdout + r.stderr)

        def matches(w):
            va, vb, extra, missing, box, disagree = (float(x) for x in w[1:7])
            return abs(va - vb) <= 1e-6 * va and box <= 1e-5 and ((extra <= 1e-6 * va and missing <= 1e-6 * va) or disagree == 0)
        self.assertFalse(matches(lines[0]), lines[0])
        self.assertTrue(matches(lines[1]), lines[1])


if __name__ == "__main__":
    unittest.main()
