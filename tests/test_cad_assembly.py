"""Roadmap item 191j: `veyra import robot.step` on a whole assembly from a CAD program writes one Veyra file per
distinct part and one that places every instance under the name the CAD tree gives it. The STEP files here are made
with CadQuery's assemblies, written with a product tree as SolidWorks, Onshape and Fusion write theirs. Each placement
is checked by building the written assembly; the tests plant wrong angles and moves to show that check fails."""
import contextlib
import io
import math
import re
import tempfile
import unittest
from pathlib import Path

from helpers import needs_cad

from veyra.cli import main as cli_main

try:
    import cadquery as cq
except ImportError:
    cq = None


def robot(folder: Path, mirrored: bool = False) -> Path:
    """A plate, four of one standoff, and one bracket placed twice: turned about a skew axis and stood on end."""
    plate = (cq.Workplane().box(120, 80, 6).faces(">Z").workplane()
             .rect(100, 60, forConstruction=True).vertices().hole(4))
    standoff = cq.Workplane().circle(4).circle(1.6).extrude(20)
    bracket = cq.Workplane("XY").moveTo(0, 0).lineTo(40, 0).lineTo(40, 10).lineTo(10, 30).lineTo(0, 30).close() \
        .extrude(4).faces(">Z").workplane().center(20, 5).hole(5)
    a = cq.Assembly(name="robot")
    a.add(plate, name="base_plate")
    for k, (x, y) in enumerate([(50, 30), (-50, 30), (50, -30), (-50, -30)], 1):
        a.add(standoff, name=f"standoff-{k}", loc=cq.Location((x, y, 3)))
    a.add(bracket, name="bracket-1", loc=cq.Location((10, -5, 40), (1, 2, 3), 37.5))
    a.add(bracket, name="bracket-2", loc=cq.Location((-20, 15, 60), (0, 1, 0), 90))
    if mirrored:
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf

        t = gp_Trsf()
        t.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)))
        a.add(bracket.val().transformGeometry(cq.Matrix(_rows(t))), name="bracket-3")
    f = folder / "robot.step"
    a.export(str(f)) if hasattr(a, "export") else a.save(str(f))
    return f


def _rows(t):
    return [[t.Value(i, j) for j in (1, 2, 3, 4)] for i in (1, 2, 3)] + [[0, 0, 0, 1]]


def run_cli(*args) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = cli_main(list(args))
    return rc, out.getvalue()


@needs_cad
class AssemblyImport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from veyra import cad_assembly

        cls.ca = cad_assembly
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        cls.step = robot(cls.folder)
        cls.rc, cls.said = run_cli("import", str(cls.step), "--time", "120")
        cls.vey = cls.folder / "robot.vey"
        cls.text = cls.vey.read_text(encoding="utf-8") if cls.vey.exists() else ""

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_part_and_placement(self):
        self.assertEqual(self.rc, 0, self.said)
        self.assertIn("7 instance(s) of 3 part(s)", self.said)
        self.assertIn("3 part(s) written as features", self.said)
        parts = sorted(p.name for p in (self.folder / "robot_parts").glob("*.vey"))
        # one file per distinct part, named without the CAD program's instance number
        self.assertEqual(parts, ["base_plate.vey", "bracket.vey", "standoff.vey"])
        ids = re.findall(r'id: "([a-z_0-9]+)"', self.text)
        self.assertEqual(ids, ["base_plate", "standoff_1", "standoff_2", "standoff_3", "standoff_4", "bracket_1",
                               "bracket_2"])
        self.assertEqual(self.text.count("standoff.parts.standoff"), 4)
        self.assertIn("orientation: rot_y(90 deg)", self.text)

    def test_the_assembly_builds_where_the_cad_file_has_it(self):
        """A point of the bracket, asked of the written assembly, lands where the CAD file's transform puts it."""
        src = self.text.replace("        ]);\n", "        ]);\n        export const tip = asm.point(robot, of: "
                                "\"bracket_1\", at: [40 mm, 10 mm, 4 mm]);\n", 1)
        probe = self.folder / "probe.vey"
        probe.write_text(src, encoding="utf-8", newline="\n")
        rc, out = run_cli("eval", "--python", str(probe))
        self.assertEqual(rc, 0, out)
        got = [float(x) * 1000 for x in re.search(r"tip += \[([-0-9.e]+) m, ([-0-9.e]+) m, ([-0-9.e]+) m\]",
                                                    out).groups()]
        loc = cq.Location((10, -5, 40), (1, 2, 3), 37.5)
        want = cq.Vertex.makeVertex(40, 10, 4).moved(loc).toTuple()
        self.assertLess(math.dist(got, want), 1e-4, (got, want))

    def test_a_wrong_turn_or_move_is_caught(self):
        protos, insts = self.ca.read(self.step)
        ids = self.ca._unique([i.name for i in insts])
        for i, n in zip(insts, ids):
            i.ident = n
        for p, n in zip(protos, self.ca._unique([self.ca._part_name(p.name) for p in protos])):
            p.ident = n
        self.ca.check(self.vey, protos, insts, "robot")  # as written: passes
        for wrong, why in [(lambda s: re.sub(r"rot_y\(16\.\d+ deg\)", "rot_y(16.3 deg)", s), "an angle 0.03 deg off"),
                           (lambda s: s.replace("at: [50 mm, -30 mm, 3 mm]", "at: [50 mm, -30 mm, -3 mm]"),
                            "a sign of a move"),
                           (lambda s: s.replace("rot_y(90 deg)", "rot_y(-90 deg)"), "a turn the wrong way")]:
            bad = wrong(self.text)
            self.assertNotEqual(bad, self.text, why)
            planted = self.folder / "robot.vey"
            planted.write_text(bad, encoding="utf-8", newline="\n")
            try:
                with self.assertRaises(RuntimeError, msg=why) as e:
                    self.ca.check(planted, protos, insts, "robot")
                self.assertIn("from where the CAD file has it", str(e.exception))
            finally:
                planted.write_text(self.text, encoding="utf-8", newline="\n")

    def test_a_single_part_still_goes_to_the_part_converter(self):
        f = self.folder / "single.step"
        cq.exporters.export(cq.Workplane().box(30, 20, 5), str(f))
        rc, out = run_cli("import", str(f))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("instance(s)", out)
        self.assertIn("export const single = cad.translate(cad.extrude(", (self.folder / "single.vey").read_text(encoding="utf-8"))


@needs_cad
class Mirrored(unittest.TestCase):
    def test_a_mirrored_copy_is_a_part_of_its_own(self):
        with tempfile.TemporaryDirectory() as d:
            step = robot(Path(d), mirrored=True)
            rc, said = run_cli("import", str(step), "--time", "120")
            self.assertEqual(rc, 0, said)
            text = (Path(d) / "robot.vey").read_text(encoding="utf-8")
            self.assertIn('id: "bracket_3"', text)
            self.assertIn("8 instance(s)", said)


@needs_cad
class ToCnc(unittest.TestCase):
    def test_an_imported_part_goes_to_g_code_in_one_step(self):
        """`--cnc` writes a milling job beside the part that builds as it is, for a part written as features and
        for one kept as its STEP solid; a second import keeps the person's edits to it."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            bracket = (cq.Workplane().box(40, 30, 8).faces(">Z").workplane().rect(24, 14).cutBlind(-4)
                       .faces(">Z").workplane().hole(5))
            blob = cq.Workplane().rect(24, 24).workplane(offset=10).circle(7).loft()  # a loft: kept as its solid
            for name, shape in [("bracket", bracket), ("blob", blob)]:
                f = d / f"{name}.step"
                cq.exporters.export(shape, str(f))
                rc, out = run_cli("import", str(f), "--cnc", "--time", "60")
                self.assertEqual(rc, 0, out)
                job = d / f"{name}_cnc.vey"
                self.assertTrue(job.exists(), out)
                rc, out = run_cli("eval", "--python", str(job))
                self.assertEqual(rc, 0, out)
                self.assertRegex(out, r"CNC program: 3 steps, about \d+ min, \d+ lines of G-code")
            self.assertIn("cad.import_step", (d / "blob.vey").read_text(encoding="utf-8"))
            job = d / "bracket_cnc.vey"
            job.write_text(job.read_text(encoding="utf-8").replace('"6061-t6"', '"7075-t6"'), encoding="utf-8",
                           newline="\n")
            rc, out = run_cli("import", str(d / "bracket.step"), "--cnc")
            self.assertEqual(rc, 0, out)
            self.assertIn("kept your", out)
            self.assertIn('"7075-t6"', job.read_text(encoding="utf-8"))


@needs_cad
class Names(unittest.TestCase):
    def test_instance_numbers_come_off_part_names(self):
        from veyra.cad_assembly import _part_name

        for n, want in [("bracket-1", "bracket"), ("bracket <3>", "bracket"), ("bracket:2", "bracket"),
                        ("bracket (2)", "bracket"), ("M3-0.5 screw", "M3-0.5 screw"), ("part", "part")]:
            self.assertEqual(_part_name(n), want, n)

    def test_turns_are_written_exactly(self):
        from veyra.cad_assembly import _euler, _orientation, _rot_of

        import random

        rng = random.Random(191)
        for _ in range(200):
            a, b, c = (rng.uniform(-180, 180) for _ in range(3))
            if rng.random() < 0.2:
                b = rng.choice([90.0, -90.0])  # gimbal
            R = _rot_of(f"rot_x({a:.9f} deg)rot_y({b:.9f} deg)rot_z({c:.9f} deg)")
            back = _rot_of(_orientation(R))
            err = max(abs(R[i][j] - back[i][j]) for i in range(3) for j in range(3))
            self.assertLess(err, 1e-9, (a, b, c, _orientation(R)))
        self.assertIsNone(_euler([[-1, 0, 0], [0, 1, 0], [0, 0, 1]]))


if __name__ == "__main__":
    unittest.main()
