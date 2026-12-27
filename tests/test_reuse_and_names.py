"""More holes a large design ran into: an assembly built a part again for every copy of it, a list of instances
indexed twice looked like twins, a part read from a STEP file could not go in an assembly, every part's STEP named
its bodies "Open CASCADE STEP translator 7.8 1.1" (so SolidWorks mixed two files' parts up), and a function named
after a C++ keyword broke the C++ written for a board. Each is checked with the Python compiler and, where it is
already built here, the compiler written in Da Ponte (these tests never start a native build)."""

import contextlib
import io
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import check_text, evaluate, needs_cad

from daponte import native
from daponte.cli import main as cli_main


def run(argv, env: str) -> tuple:
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"DAPONTE_EVAL": env}), contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        try:
            code = cli_main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def native_built() -> bool:
    """The native compiler and its CAD and mesh workers are built for these sources (none is built here)."""
    if shutil.which("g++") is None:
        return False
    folder = native.home() / native.key()
    return all(native._exe(folder, n).is_file() for n in ("daponte", "cadwork", "meshwork"))


def cad(body: str) -> str:
    return ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n    import std.assembly as asm;\n"
            + body + "\n}\n}\n")


def values(src: str) -> dict:
    r = check_text(src)
    assert r.ok, [d.render() for d in r.diags]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags]
    return dict((s.qualified, v) for s, v in ev.values)


def solid_boxes(step: Path) -> list:
    import cadquery as cq
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    out = []
    for s in cq.importers.importStep(str(step)).solids().vals():
        b = Bnd_Box()
        BRepBndLib.AddOptimal_s(s.wrapped, b, False, False)
        out.append([round(x, 3) + 0.0 for x in b.Get()])
    return sorted(out)


# a part a function makes for every copy, placed turned and moved
BANK = cad('''    fn coil() -> Part {
        const core = cad.cut(cad.cylinder(radius: 15 mm, height: 12 mm), cad.cylinder(radius: 8 mm, height: 14 mm));
        return cad.union(cad.torus(major: 20 mm, minor: 4 mm), cad.cut(core, cad.box(size: [40 mm, 3 mm, 4 mm])));
    }
    fn put(k: Int) -> PartInstance = asm.place(coil(), id: "coil_" + text(k), at: [60 mm * k, 0 mm, 0 mm],
                                              rotate: 30 deg * k);
    export const bank = asm.assembly([put(k) for k in 0..6]);''')


@needs_cad
class OnePartManyCopies(unittest.TestCase):
    def test_a_part_made_again_is_the_same_part(self):
        a = values(BANK)["parts.bank"]
        defs = {id(i.definition) for i in a.instances}
        self.assertEqual(len(defs), 1)  # coil() built once, its six copies share it
        shapes = {i.placed.shape.val().wrapped.TShape().__hash__() for i in a.instances}
        self.assertEqual(len(shapes), 1)  # each copy is the one shape, placed

    def test_the_overlap_check_leaves_the_mesh_alone(self):
        """The check's quick boxes no longer mesh the parts, so the STL is the same whether it ran first or not."""
        from daponte import std_assembly

        with tempfile.TemporaryDirectory() as tmp:
            stems = [Path(tmp) / "first", Path(tmp) / "after"]
            a = values(BANK)["parts.bank"]
            std_assembly.export(a, stems[0], ("stl",))
            b = values(BANK)["parts.bank"]
            self.assertEqual(b.overlaps, [])
            std_assembly.export(b, stems[1], ("stl",))
            self.assertEqual(stems[0].with_suffix(".stl").read_bytes(), stems[1].with_suffix(".stl").read_bytes())

    def test_both_compilers_write_the_same_copies(self):
        if not native_built():
            self.skipTest("needs the compiler written in Da Ponte built here, with Gmsh and Open CASCADE")
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "bank.dp").write_text(BANK, encoding="utf-8")
            for way in ("py", "vy"):
                code, said, err = run(["build", str(d / "bank.dp"), "--out", str(d / way)] + (["--python"] if way == "py" else []),
                                      "python" if way == "py" else "")
                self.assertEqual(code, 0, said + err)
            self.assertEqual((d / "py" / "parts_bank.stl").read_bytes(), (d / "vy" / "parts_bank.stl").read_bytes())
            self.assertEqual(solid_boxes(d / "py" / "parts_bank.step"), solid_boxes(d / "vy" / "parts_bank.step"))


INDEXED = cad('''    const b = cad.box(size: [1 mm, 1 mm, 1 mm]);
    const s = [asm.place(b, id: "a"), asm.place(b, id: "b", at: [3 mm, 0 mm, 0 mm])];
    export const x = asm.assembly([s[0], s[1]]);
    export const y = asm.assembly([s[n] for n in [0, 1]]);''')
TWICE = cad('''    const b = cad.box(size: [1 mm, 1 mm, 1 mm]);
    const s = [asm.place(b, id: "a"), asm.place(b, id: "b", at: [3 mm, 0 mm, 0 mm])];
    export const x = asm.assembly([s[0], s[0]]);''')


@needs_cad
class IndexedInstances(unittest.TestCase):
    def test_two_items_of_a_list_are_not_twins(self):
        v = values(INDEXED)
        self.assertEqual([i.id for i in v["parts.x"].instances], ["a", "b"])
        self.assertEqual([i.id for i in v["parts.y"].instances], ["a", "b"])

    def test_one_item_twice_is_found_when_it_runs(self):
        r = check_text(TWICE)
        self.assertTrue(r.ok, [d.render() for d in r.diags])  # which item is which is known only when it runs
        ev = evaluate(r)
        self.assertFalse(ev.ok)
        self.assertIn("ASSEMBLY_ID_DUPLICATE", [d.code for d in r.diags])

    def test_in_daponte(self):
        if not native_built():
            self.skipTest("needs the compiler written in Da Ponte built here")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "indexed.dp"
            f.write_text(INDEXED, encoding="utf-8")
            got = native.evaluate(f)
            self.assertEqual(got.code, 0, got.errors)
            self.assertIn("parts.x = Assembly(2 instances: a, b", got.out)
            f.write_text(TWICE, encoding="utf-8")
            got = native.evaluate(f)
            self.assertNotEqual(got.code, 0)
            self.assertIn("ASSEMBLY_ID_DUPLICATE", got.errors)


def bought_step(folder: Path) -> Path:
    """A part of three bodies as a STEP file, written by the Python compiler."""
    from daponte import std_cad

    v = values(cad('''    const a = cad.box(size: [10 mm, 10 mm, 10 mm]);
    export const trio = cad.union(cad.union(a, cad.translate(a, y: 30 mm)), cad.translate(a, y: 60 mm));'''))
    std_cad.export(v["parts.trio"], folder / "bought", ("step",))
    return folder / "bought.step"


KIT = cad('''    const bought = cad.import_step("bought.step");
    export const kit = asm.assembly([asm.place(cad.box(size: [100 mm, 100 mm, 5 mm]), id: "plate"),
        asm.place(bought, id: "left", at: [-30 mm, 0 mm, 10 mm]),
        asm.place(bought, id: "right", at: [30 mm, 0 mm, 10 mm], rotate: 90 deg)]);''')
# each solid where it must stand: the plate, and three bodies of each copy
KIT_BOXES = sorted([[-50.0, -50.0, -2.5, 50.0, 50.0, 2.5]]
                   + [[-35.0, -5.0 + 30 * k, 5.0, -25.0, 5.0 + 30 * k, 15.0] for k in range(3)]
                   + [[25.0 - 30 * k, -5.0, 5.0, 35.0 - 30 * k, 5.0, 15.0] for k in range(3)])


@needs_cad
class StepParts(unittest.TestCase):
    """A part read from a STEP file goes in an assembly and out again, and every part's STEP names its products
    after the part."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        bought_step(cls.dir)
        (cls.dir / "kit.dp").write_text(KIT, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def products(self, step: Path) -> list:
        return sorted(re.findall(r"PRODUCT\('([^']*)'", step.read_text(encoding="utf-8", errors="replace")))

    def test_a_part_names_its_bodies(self):
        self.assertEqual(self.products(self.dir / "bought.step"), ["bought", "bought_body1", "bought_body2", "bought_body3"])

    def check_kit(self, out: Path) -> None:
        self.assertEqual(solid_boxes(out / "parts_kit.step"), KIT_BOXES)
        self.assertEqual(self.products(out / "parts_kit.step"), ["left", "parts_kit", "plate"])
        text = (out / "parts_kit.step").read_text(encoding="utf-8", errors="replace")
        self.assertNotIn("Open CASCADE STEP translator", text)

    def test_python(self):
        code, said, err = run(["build", str(self.dir / "kit.dp"), "--python", "--out", str(self.dir / "py")], "python")
        self.assertEqual(code, 0, said + err)
        self.assertIn("parts.kit: assembly of 3 instances (plate, left, right)", said)
        self.check_kit(self.dir / "py")

    def test_in_daponte(self):
        if not native_built():
            self.skipTest("needs the compiler written in Da Ponte built here, with Gmsh and Open CASCADE")
        code, said, err = run(["build", str(self.dir / "kit.dp"), "--out", str(self.dir / "vy")], "")
        self.assertEqual(code, 0, said + err)
        self.assertNotIn("NATIVE_DEFERRED", said + err)
        self.assertIn("parts.kit: assembly of 3 instances (plate, left, right)", said)
        self.check_kit(self.dir / "vy")
        trio = cad('''    const a = cad.box(size: [10 mm, 10 mm, 10 mm]);
    export const trio = cad.union(cad.union(a, cad.translate(a, y: 30 mm)), cad.translate(a, y: 60 mm));''')
        (self.dir / "trio.dp").write_text(trio, encoding="utf-8")
        code, said, err = run(["build", str(self.dir / "trio.dp"), "--out", str(self.dir / "vy_trio")], "")
        self.assertEqual(code, 0, said + err)
        self.assertEqual(self.products(self.dir / "vy_trio" / "parts_trio.step"),
                         ["parts_trio", "parts_trio_body1", "parts_trio_body2", "parts_trio_body3"])

    def test_names_from_elsewhere(self):
        from daponte.std_cad import step_product_name

        self.assertEqual(step_product_name("Open CASCADE STEP translator 7.8 1", "bracket"), "bracket")
        self.assertEqual(step_product_name("Open CASCADE STEP translator 7.8 3.2", "bracket"), "bracket_body2")
        self.assertEqual(step_product_name("Open CASCADE STEP translator 7.9 1.2.3", "bracket"), "bracket_body2_3")


# names that are keywords in C++, Java or JavaScript, everywhere a name can go
KEYWORDS = '''export @control(rate: 100 Hz, max_input_age: 50 ms) module drive {
    export enum Mode { new, delete, auto }
    export record State { count: Int; mode: Mode; }
    export record Input { new: Int; age: Time; }
    export record Step { state: State; command: Int; stale: Bool; }
    export record Pair { int: Int; float: Scalar; }
    fn double(int: Int) -> Int = int * 2;
    fn class(long: Int) -> Int {
        const float = long + 1;
        var delete = float * 3;
        for this in 0..2 { delete = delete + this; }
        return delete;
    }
    fn switch(m: Mode) -> Int = if m == Mode.new { 1 } else if m == Mode.delete { 2 } else { 3 };
    export const initial = State(count: 0, mode: Mode.new);
    export const twice = double(21) + class(2) + switch(Mode.delete);
    export const pair = Pair(int: double(2), float: 1.5);
    export fn tick(state: State, input: Input) -> Step {
        const auto = double(input.new) + class(state.count);
        return Step(state: State(count: auto, mode: Mode.auto), command: auto, stale: false);
    }
    export fn on_stale(state: State) -> Step = Step(state: state, command: 0, stale: true);
}
'''


class KeywordNames(unittest.TestCase):
    """A name that is a keyword where the code goes is written with an underscore after it, in every target of
    both compilers, and the code built there gives Da Ponte's values."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        (cls.dir / "kw.dp").write_text(KEYWORDS, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def compiled(self, target: str, python: bool) -> str:
        tool = {"cpp": "g++", "java": "javac", "js": "node"}[target]
        if shutil.which(tool) is None:
            self.skipTest(f"needs {tool}")
        out = self.dir / f"{target}_{'py' if python else 'vy'}"
        argv = ["compile", str(self.dir / "kw.dp"), "--target", target, "--out", str(out), "--check"]
        code, said, err = run(argv + (["--python"] if python else []), "python")
        self.assertEqual(code, 0, said + err)
        self.assertRegex(said, r"(\d+)/\1 values match Da Ponte")
        return "".join(f.read_text(encoding="utf-8") for f in sorted(out.iterdir()) if f.suffix in (".hpp", ".java", ".js")
                       and not f.name.startswith("daponte_runtime"))

    def check(self, code: str, target: str) -> None:
        self.assertIn("double_(", code)
        self.assertIn("class_(", code)
        self.assertIn("switch_(", code)
        self.assertIn("new_", code)

    def test_python(self):
        for target in ("cpp", "java", "js"):
            with self.subTest(target=target):
                self.check(self.compiled(target, True), target)

    def test_in_daponte(self):
        if not native_built():
            self.skipTest("needs the compiler written in Da Ponte built here")
        for target in ("cpp", "java", "js"):
            with self.subTest(target=target):
                native_code = self.compiled(target, False)
                self.check(native_code, target)
                self.assertEqual(native_code, self.compiled(target, True))  # byte for byte the Python back end's

    def test_the_same_words_in_both_compilers(self):
        from daponte.reserved import RESERVED

        src = (Path(__file__).resolve().parents[1] / "compiler" / "src" / "device.dp").read_text(encoding="utf-8")
        listed = src[src.index("const reserved_words"):]
        listed = listed[:listed.index("];")]
        self.assertEqual(set(re.findall(r'"([^"]+)"', listed)), set(RESERVED))


if __name__ == "__main__":
    unittest.main()
