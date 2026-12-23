"""An assembly's STEP as SolidWorks and Onshape read it best (roadmap item 177c): each part defined once and
placed by its transform, parts named by part and instances by id, every part coloured; and, where SolidWorks is
installed, SolidWorks itself opens it without errors and saves native files."""

import re
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate

try:
    import cadquery  # noqa: F401

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False

SRC = '''module t { export @cad module c {
    import std.hardware as hw;
    import std.assembly as asm;
    export const pair = asm.assembly([
        asm.place(hw.ds3218mg(), id: "servo_left", at: [0 mm, 0 mm, 47 mm]),
        asm.place(hw.ds3218mg(), id: "servo_right", at: [0 mm, 40 mm, 47 mm], rotate: 90 deg),
        asm.place(hw.bearing_608(), id: "bearing", orientation: rot_x(90 deg), at: [60 mm, 0 mm, 20 mm])]);
} }'''


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Step(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from daponte import std_assembly

        r = check_text(SRC)
        assert r.ok
        cls.asm = dict((s.qualified, v) for s, v in evaluate(r).values)["c.pair"]
        cls.tmp = tempfile.TemporaryDirectory()
        cls.stem = Path(cls.tmp.name) / "pair"
        std_assembly.export(cls.asm, cls.stem, ("step",))
        cls.text = (Path(cls.tmp.name) / "pair.step").read_text(encoding="utf-8", errors="replace")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_each_part_defined_once(self):
        products = re.findall(r"PRODUCT\('([^']*)'", self.text)
        self.assertEqual(sorted(products), ["608-2Z", "DS3218MG", "pair"])  # two servos, one part, by its name
        uses = re.findall(r"NEXT_ASSEMBLY_USAGE_OCCURRENCE\('[^']*','([^']*)'", self.text)
        self.assertEqual(sorted(uses), ["bearing", "servo_left", "servo_right"])

    def test_coloured(self):
        self.assertGreaterEqual(self.text.count("COLOUR_RGB"), 2)

    def test_placed_where_the_assembly_puts_them(self):
        import cadquery as cq
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        def exact(s):
            # the box of the geometry itself: OpenCascade's quick box may be enlarged by its mesh's tolerance
            # (0.02 mm on the servo's curved parts), which is not a difference in where things are
            b = Bnd_Box()
            BRepBndLib.AddOptimal_s(s.wrapped, b, False, False)
            return b.Get()

        shape = cq.importers.importStep(str(self.stem) + ".step").val()
        mine = exact(cq.Compound.makeCompound([i.placed.shape.val() for i in self.asm.instances]))
        for a, b in zip(mine, exact(shape)):
            self.assertAlmostEqual(a, b, places=3)


class SolidWorks(unittest.TestCase):
    def test_native_files_by_solidworks(self):
        from daponte import solidworks

        if not (HAVE_CQ and solidworks.available()):
            self.skipTest("needs SolidWorks")
        from daponte import std_assembly

        r = check_text(SRC)
        asm = dict((s.qualified, v) for s, v in evaluate(r).values)["c.pair"]
        with tempfile.TemporaryDirectory() as tmp:
            stem = Path(tmp) / "pair"
            std_assembly.export(asm, stem, ("step",))
            rep = solidworks.convert(Path(tmp) / "pair.step", Path(tmp) / "sw")
            self.assertEqual(rep.errors, 0)
            self.assertEqual(rep.parts, {"DS3218MG": 2, "608-2Z": 1})
            self.assertTrue((Path(tmp) / "sw" / "pair.SLDASM").exists())
            self.assertTrue((Path(tmp) / "sw" / "DS3218MG.SLDPRT").exists())

    def test_said_when_missing(self):
        from daponte import solidworks

        if solidworks.available():
            self.skipTest("SolidWorks is installed")
        with self.assertRaises(solidworks.SolidWorksError):
            solidworks.convert(Path("x.step"), Path("out"))


class Names(unittest.TestCase):
    def test_part_names_from_instance_ids(self):
        from types import SimpleNamespace

        from daponte import std_assembly

        a, b = object(), object()
        keyed = {id(a): "A", id(b): "B"}
        orig = std_assembly._definition_key
        std_assembly._definition_key = lambda d: keyed[id(d)]
        try:
            inst = [SimpleNamespace(id=i, definition=d) for i, d in
                    (("tower_left", a), ("tower_right", a), ("finger_1", b), ("finger_2", b))]
            names = std_assembly.part_names(SimpleNamespace(instances=inst))
        finally:
            std_assembly._definition_key = orig
        self.assertEqual(sorted(names.values()), ["finger", "tower"])


if __name__ == "__main__":
    unittest.main()
