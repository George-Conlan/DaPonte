"""Holes a large design ran into, each a wrong answer with no error or a refusal that should not be one: exports
that stacked moved copies on one spot, ids a loop could not write, insets that grew a part, outlines that crossed
themselves, overlaps of tiny parts missed, slow overlap checks, axes other than x, y and z, and no type for a placed
part. Each is checked with the Python evaluator and, where it is built here, the evaluator written in Da Ponte."""

import contextlib
import importlib.util
import io
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import check_text, evaluate, needs_cad

from daponte import native
from daponte.cli import main as cli_main

ROW = '''module row {
export @cad module parts {
    import std.cad as cad;
    import std.assembly as asm;
    const b = cad.box(size: [20 mm, 10 mm, 5 mm]);
    fn copy(k: Int) -> PartInstance = asm.place(cad.translate(b, x: 22 mm * k), id: "box_" + text(k));
    export const row = asm.assembly([copy(0), copy(1), copy(2),
        asm.place(cad.translate(cad.rotate(b, axis: "z", angle: 90 deg), y: 30 mm), id: "turned"),
        asm.place(cad.rotate(b, axis: [1, 1, 0], angle: 90 deg), id: "tilted", at: [0 mm, 0 mm, 40 mm])]);
    const coil = cad.torus(major: 20 mm, minor: 4 mm);
    export const coils = asm.group([cad.translate(coil, x: 60 mm * k) for k in 0..3], prefix: "coil_");
}
}
'''

# where each solid must stand: [xmin, ymin, zmin, xmax, ymax, zmax] in mm
ROW_BOXES = sorted([[-10.0, -5.0, -2.5, 10.0, 5.0, 2.5], [12.0, -5.0, -2.5, 32.0, 5.0, 2.5],
                    [34.0, -5.0, -2.5, 54.0, 5.0, 2.5], [-5.0, 20.0, -2.5, 5.0, 40.0, 2.5]])
COIL_BOXES = [[60.0 * k - 24.0, -24.0, -4.0, 60.0 * k + 24.0, 24.0, 4.0] for k in range(3)]


def run(argv, env: str) -> tuple:
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"DAPONTE_EVAL": env}), contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        try:
            code = cli_main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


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


def stl_box(path: Path) -> list:
    import struct

    d = path.read_bytes()
    n = struct.unpack("<I", d[80:84])[0]
    pts = [struct.unpack("<12fH", d[84 + 50 * k:134 + 50 * k])[3:12] for k in range(n)]
    return [round(f(p[3 * c + i] for p in pts for c in range(3)), 2) for f in (min, max) for i in range(3)]


def native_ready() -> bool:
    return (shutil.which("g++") is not None and native.cad_worker() is not None and native.mesh_worker() is not None)


@needs_cad
class Exports(unittest.TestCase):
    """Moved and turned copies land where the assembly puts them in every export, each part defined once."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        (cls.dir / "row.dp").write_text(ROW, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def built(self, way: str) -> Path:
        out = self.dir / way
        if not out.exists():
            argv = ["build", str(self.dir / "row.dp"), "--out", str(out)] + (["--python"] if way == "py" else [])
            code, said, err = run(argv, "python" if way == "py" else "")
            self.assertEqual(code, 0, said + err)
            self.assertIn("parts.row: assembly of 5 instances (box_0, box_1, box_2, turned, tilted), 64 × 49.27 × 53.11 mm",
                          said)
        return out

    def check(self, out: Path) -> None:
        got = solid_boxes(out / "parts_row.step")
        self.assertEqual(len(got), 5)
        tilted = [b for b in got if b[2] > 20]
        self.assertEqual(sorted(b for b in got if b[2] <= 20), ROW_BOXES)
        # turned 90 deg about [1, 1, 0]: z spans the box's 20 mm x 10 mm diagonal's projection, about 40 mm up
        self.assertEqual(len(tilted), 1)
        self.assertAlmostEqual((tilted[0][2] + tilted[0][5]) / 2, 40.0, places=3)
        self.assertAlmostEqual(tilted[0][5] - tilted[0][2], 15 / 2 ** 0.5 * 2, places=2)
        text = (out / "parts_row.step").read_text(encoding="utf-8", errors="replace")
        self.assertEqual(sorted(re.findall(r"PRODUCT\('([^']*)'", text)), ["box_0", "parts_row"])
        self.assertEqual(len(re.findall(r"NEXT_ASSEMBLY_USAGE_OCCURRENCE", text)), 5)
        self.assertEqual(solid_boxes(out / "parts_coils.step"), COIL_BOXES)
        for got, want in zip(stl_box(out / "parts_coils.stl"), [-24.0, -24.0, -4.0, 144.0, 24.0, 4.0]):
            self.assertAlmostEqual(got, want, delta=0.02)  # the mesh's chords fall inside the curve
        self.assertEqual(stl_box(out / "parts_row.stl")[:2] + stl_box(out / "parts_row.stl")[3:5],
                         [-10.0, -9.27, 54.0, 40.0])

    def test_python(self):
        self.check(self.built("py"))

    def test_in_daponte(self):
        if not native_ready():
            self.skipTest("needs the evaluator in Da Ponte with Gmsh and Open CASCADE set up")
        self.check(self.built("vy"))

    def test_solidworks(self):
        """SolidWorks itself opens the STEP: one box part, five components, each where it stands."""
        from daponte import solidworks, std_assembly

        if not solidworks.available():
            self.skipTest("needs SolidWorks")
        r = check_text(ROW)
        asm = dict((s.qualified, v) for s, v in evaluate(r).values)["parts.row"]
        stem = self.dir / "sw" / "row"
        stem.parent.mkdir(exist_ok=True)
        std_assembly.export(asm, stem, ("step",))
        rep = solidworks.convert(stem.with_suffix(".step"), self.dir / "sw" / "out", asm)
        self.assertEqual(rep.errors, 0)
        self.assertEqual(rep.parts, {"box_0": 5})


def evaluated(src: str):
    r = check_text(src)
    return r, (evaluate(r) if r.ok else None)


def first_error(src: str) -> tuple:
    """The code and message of the first error the Python checker or evaluator gives."""
    r, ev = evaluated(src)
    diags = list(r.diags) if ev is None else list(r.diags)
    errs = [d for d in diags if d.severity.value == "error"]
    return (errs[0].code, errs[0].message) if errs else ("", "")


def native_error(src: str, tmp: Path) -> tuple:
    f = tmp / "case.dp"
    f.write_text(src, encoding="utf-8")
    got = native.evaluate(f)
    return got.code, got.errors


def cad(body: str) -> str:
    return ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n    import std.assembly as asm;\n"
            + body + "\n}\n}\n")


INSET_SQUARE = cad("    export const p = cad.extrude(cad.offset(cad.rect(10 mm, 10 mm), -8 mm), 2 mm);")
INSET_TRIANGLE = cad("    export const p = cad.extrude(cad.offset(cad.polygon([[0 mm, 0 mm], [10 mm, 0 mm], "
                     "[5 mm, 8 mm]]), -20 mm), 2 mm);")
INSET_CIRCLE = cad("    export const p = cad.extrude(cad.offset(cad.circle(5 mm), -6 mm), 2 mm);")
INSET_FINE = cad("    export const p = cad.volume(cad.extrude(cad.offset(cad.rect(10 mm, 10 mm), -4 mm), 2 mm));")
BOWTIE = cad("    export const p = cad.extrude(cad.polygon([[0 mm, 0 mm], [10 mm, 10 mm], [10 mm, 0 mm], "
             "[0 mm, 10 mm]]), 2 mm);")
BOWTIE_UNEVEN = cad("    export const p = cad.extrude(cad.polygon([[0 mm, 0 mm], [10 mm, 0 mm], [2 mm, 6 mm], "
                    "[8 mm, 6 mm]]), 2 mm);")
CROSSED_OUTLINE = cad("    export const p = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([10 mm, 10 mm]), "
                      "cad.line([10 mm, 0 mm]), cad.line([0 mm, 10 mm])]), 2 mm);")
TINY = cad("    const s = cad.sphere(radius: 0.001 mm);\n"
           "    export const same = asm.clear(asm.assembly([asm.place(s, id: \"a\"), asm.place(s, id: \"b\")]));\n"
           "    export const apart = asm.clear(asm.assembly([asm.place(s, id: \"a\"), "
           "asm.place(s, id: \"b\", at: [0.01 mm, 0 mm, 0 mm])]));")
TWINS = cad("    const s = cad.box(size: [1 mm, 1 mm, 1 mm]);\n"
            "    export const a = asm.assembly([asm.place(cad.translate(s, x: 3 mm * k), id: \"c_\" + text(k % 2)) "
            "for k in 0..3]);")
BAD_ID = cad("    const s = cad.box(size: [1 mm, 1 mm, 1 mm]);\n"
             "    export const a = asm.assembly([asm.place(s, id: text(k) + \"_c\") for k in 0..2]);")
TORUS = cad("    const t = cad.torus(major: 20 mm, minor: 4 mm);\n"
            "    export const v = cad.volume(t);\n    export const box = cad.bounds(t);\n"
            "    export const turned = cad.bounds(cad.rotate(cad.box(size: [20 mm, 10 mm, 4 mm]), axis: [0, 0, 2], "
            "angle: 90 deg));")
FAT_TORUS = cad("    export const t = cad.torus(major: 4 mm, minor: 5 mm);")
NO_AXIS = cad("    export const t = cad.rotate(cad.box(size: [1 mm, 1 mm, 1 mm]), axis: [0, 0, 0], angle: 10 deg);")


@needs_cad
class Refusals(unittest.TestCase):
    """What a design must not get past: each refused by both evaluators with the same code and message."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def refused(self, src: str, code: str, message: str) -> None:
        got = first_error(src)
        self.assertEqual(got[0], code, got)
        self.assertIn(message, got[1])
        if native_ready():
            n, errors = native_error(src, self.dir)
            self.assertNotEqual(n, 0, errors)
            self.assertIn(code, errors)
            self.assertIn(message, errors)

    def test_an_inset_that_closes_the_outline_up(self):
        self.refused(INSET_SQUARE, "CAD_INVALID", "an inset of 8 mm closes this outline up. It can be inset by less "
                                                  "than 5 mm")
        self.refused(INSET_TRIANGLE, "CAD_INVALID", "an inset of 20 mm closes this outline up. It can be inset by "
                                                    "less than 2.77 mm")
        self.refused(INSET_CIRCLE, "CAD_INVALID", "an inset of 6 mm closes this outline up. It can be inset by less "
                                                  "than 5 mm")

    def test_an_inset_that_fits(self):
        r, ev = evaluated(INSET_FINE)
        self.assertTrue(ev.ok)
        v = dict((s.qualified, x) for s, x in ev.values)["parts.p"]
        self.assertAlmostEqual(v.n * 1e9, 8.0, places=6)  # a 2 mm square, 2 mm thick

    def test_edges_that_cross(self):
        self.refused(BOWTIE, "CAD_INVALID", "the polygon's edges cross: edge 1 ((0, 0) to (10, 10) mm) meets edge 3 "
                                            "((10, 0) to (0, 10) mm) at (5, 5) mm")
        self.refused(BOWTIE_UNEVEN, "CAD_INVALID", "the polygon's edges cross: edge 2 ((10, 0) to (2, 6) mm) meets "
                                                   "edge 4 ((8, 6) to (0, 0) mm) at (5, 3.75) mm")
        self.refused(CROSSED_OUTLINE, "CAD_INVALID", "the outline's edges cross: edge 1")

    def test_ids_worked_out_are_checked_when_it_runs(self):
        self.assertTrue(check_text(TWINS).ok)  # nothing to say before it runs
        r, ev = evaluated(TWINS)
        self.assertFalse(ev.ok)
        self.assertIn("ASSEMBLY_ID_DUPLICATE", [d.code for d in r.diags])
        if native_ready():
            n, errors = native_error(TWINS, self.dir)
            self.assertIn("ASSEMBLY_ID_DUPLICATE", errors)
        r, ev = evaluated(BAD_ID)
        self.assertIn("FEATURE_NAME_INVALID", [d.code for d in r.diags])
        if native_ready():
            n, errors = native_error(BAD_ID, self.dir)
            self.assertIn("FEATURE_NAME_INVALID", errors)

    def test_a_written_id_twice_is_found_before_it_runs(self):
        src = cad("    const s = cad.box(size: [1 mm, 1 mm, 1 mm]);\n"
                  "    export const a = asm.assembly([asm.place(s, id: \"x\"), asm.place(s, id: \"x\")]);")
        self.assertEqual(first_error(src)[0], "ASSEMBLY_ID_DUPLICATE")

    def test_a_torus_and_any_axis(self):
        self.refused(FAT_TORUS, "CAD_INVALID", "a torus's tube (minor 5 mm) must be thinner than its major radius (4 mm)")
        self.refused(NO_AXIS, "CAD_INVALID", "the axis has no direction")
        r, ev = evaluated(TORUS)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        vals = dict((s.qualified, x) for s, x in ev.values)
        self.assertAlmostEqual(vals["parts.v"].n * 1e9, 2 * 3.141592653589793 ** 2 * 20 * 16, places=3)
        self.assertEqual([[round(c.n * 1000, 4) for c in p] for p in vals["parts.box"]],
                         [[-24.0, -24.0, -4.0], [24.0, 24.0, 4.0]])
        self.assertEqual([[round(c.n * 1000, 4) for c in p] for p in vals["parts.turned"]],
                         [[-5.0, -10.0, -2.0], [5.0, 10.0, 2.0]])
        if native_ready():
            f = self.dir / "torus.dp"
            f.write_text(TORUS, encoding="utf-8")
            got = native.evaluate(f)
            self.assertEqual(got.code, 0, got.errors)
            self.assertRegex(got.out, r"parts\.box += \[\[-0\.024 m, -0\.024 m, -0\.004 m\], \[0\.024 m, 0\.024 m, 0\.004 m\]\]")
            self.assertRegex(got.out, r"parts\.turned += \[\[-0\.005 m, -0\.01 m, -0\.002 m\], \[0\.005 m, 0\.01 m, 0\.002 m\]\]")

    def test_axis_names_still_checked(self):
        src = cad("    export const t = cad.rotate(cad.box(size: [1 mm, 1 mm, 1 mm]), axis: \"w\", angle: 10 deg);")
        self.assertEqual(first_error(src)[0], "AXIS_INVALID")


@needs_cad
class Overlaps(unittest.TestCase):
    def test_tiny_parts_overlap(self):
        r, ev = evaluated(TINY)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        vals = dict((s.qualified, x) for s, x in ev.values)
        self.assertFalse(vals["parts.same"])
        self.assertTrue(vals["parts.apart"])
        if native_ready():
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "tiny.dp"
                f.write_text(TINY, encoding="utf-8")
                got = native.evaluate(f)
                self.assertEqual(got.code, 0, got.errors)
                self.assertRegex(got.out, r"parts\.same += false")
                self.assertRegex(got.out, r"parts\.apart += true")

    def test_only_parts_whose_boxes_meet_are_intersected(self):
        """Forty boxes in a row, each touching only its neighbours: 39 pairs intersected, not 780."""
        from daponte import std_assembly

        src = cad("    const s = cad.box(size: [10 mm, 10 mm, 10 mm]);\n"
                  "    export const a = asm.assembly([asm.place(cad.translate(s, x: 10 mm * k), id: \"b_\" + text(k)) "
                  "for k in 0..40]);")
        r, ev = evaluated(src)
        a = dict((s.qualified, x) for s, x in ev.values)["parts.a"]
        import cadquery as cq

        calls = []
        real = cq.Shape.intersect

        def spy(self, *others, **k):
            calls.append(1)
            return real(self, *others, **k)

        with mock.patch.object(cq.Shape, "intersect", spy):
            self.assertEqual(a.overlaps, [])
        self.assertLessEqual(len(calls), 39 + 1)
        if native_ready():
            with tempfile.TemporaryDirectory() as tmp:
                f = Path(tmp) / "row.dp"
                f.write_text(src.replace("export const a = asm.assembly", "export const a = asm.clear(asm.assembly")
                             .replace("for k in 0..40]);", "for k in 0..40]));"), encoding="utf-8")
                start = time.time()
                got = native.evaluate(f)
                took = time.time() - start
                self.assertEqual(got.code, 0, got.errors)
                self.assertRegex(got.out, r"parts\.a += true")
                self.assertLess(took, 60.0)


@needs_cad
class Types(unittest.TestCase):
    def test_a_function_can_return_a_placed_part(self):
        src = cad("    const s = cad.box(size: [1 mm, 1 mm, 1 mm]);\n"
                  "    fn put(k: Int) -> PartInstance = asm.place(cad.translate(s, x: 2 mm * k), id: \"p_\" + text(k));\n"
                  "    fn moved(p: Part) -> Part = cad.translate(p, z: 1 mm);\n"
                  "    export const a = asm.assembly([put(0), put(1), asm.place(moved(s), id: \"top\", at: [10 mm, 0 mm, 0 mm])]);")
        r, ev = evaluated(src)
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        self.assertTrue(ev.ok)
        self.assertEqual([i.id for i in dict((s.qualified, x) for s, x in ev.values)["parts.a"].instances],
                         ["p_0", "p_1", "top"])


if __name__ == "__main__":
    unittest.main()
