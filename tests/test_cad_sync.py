"""Item 191f: `veyra import` again on a STEP file that changed carries the CAD change into the code and keeps the
person's edits (renamed constants, comments, lines of their own); both sides changing one number is a conflict
that leaves the file alone; and the merged source is written only when it rebuilds the changed file."""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from veyra.cad_sync import merge, numbers, renames  # noqa: E402

try:
    import cadquery as cq
except ImportError:  # pragma: no cover
    cq = None


def plate(holes, thick=6.0):
    return cq.Workplane("XY").box(80, 50, thick).faces(">Z").workplane().pushPoints(holes).hole(6)


def run(*argv) -> tuple[int, str]:
    from veyra.cli import main

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = main(list(argv))
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue() + err.getvalue()


class Merge(unittest.TestCase):
    BASE = "a\nconst hole_1 = cad.hole(p, at: [10 mm, 5 mm], d: 3 mm);\nb\nc"
    NEW = "a\nconst hole_1 = cad.hole(p, at: [12 mm, 5 mm], d: 3 mm);\nb\nnew\nc"

    def test_untouched_lines_take_the_new_ones(self):
        m = merge(self.BASE, self.NEW, self.BASE)
        self.assertEqual((m.text, m.conflicts), (self.NEW, []))

    def test_edits_are_kept(self):
        mine = "// mine\na\nconst bolt = cad.hole(p, at: [10 mm, 5 mm], d: 3 mm);  // 3 of these on the M3 plate\nb\nc"
        m = merge(self.BASE, self.NEW, mine)
        self.assertEqual(m.conflicts, [])
        self.assertEqual(m.text, "// mine\na\nconst bolt = cad.hole(p, at: [12 mm, 5 mm], d: 3 mm);  "
                                 "// 3 of these on the M3 plate\nb\nnew\nc")

    def test_one_number_changed_both_ways_is_a_conflict(self):
        mine = self.BASE.replace("10 mm", "11 mm")
        m = merge(self.BASE, self.NEW, mine)
        self.assertEqual(len(m.conflicts), 1)
        self.assertEqual(m.text, mine)

    def test_numbers_in_comments_and_names_are_not_the_imports(self):
        self.assertEqual(numbers("const hole_2 = f(2.5 mm, -3);  // 4 bolts"), ["2.5", "-3"])

    def test_renames_found_and_not_guessed(self):
        base = "const blank = x;\nconst p = f(blank);\nconst q = g(blank);"
        self.assertEqual(renames(base, base.replace("blank", "stock")), {"blank": "stock"})
        two = "const stock = x;\nconst p = f(stock);\nconst q = g(other);"
        self.assertEqual(renames(base, two), {})  # renamed two ways: not a rename


@unittest.skipIf(cq is None, "needs CadQuery")
class Import(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.step = self.tmp / "plate.step"
        self.vey = self.tmp / "plate.vey"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cad(self, part):
        cq.exporters.export(part, str(self.step))

    def test_a_cad_change_comes_into_the_edited_code(self):
        self.cad(plate([(-20, 0), (20, 0)]))
        self.assertEqual(run("import", str(self.step))[0], 0)
        src = self.vey.read_text(encoding="utf-8")
        src = (src.replace("const blank =", "// the stock, before machining\n        const stock =")
               .replace("cad.holes(blank,", "cad.holes(stock,").replace('name: "hole");', 'name: "hole");  // M5 clearance'))
        self.vey.write_text(src, encoding="utf-8")
        self.cad(plate([(-22, 0), (20, 0), (0, 12)]))
        rc, said = run("import", str(self.step))
        self.assertEqual(rc, 0, said)
        self.assertIn("your edits kept", said)
        got = self.vey.read_text(encoding="utf-8")
        for piece in ("// the stock, before machining", "const stock =",
                      "cad.holes(stock, at: [[-22 mm, 0 mm], [0 mm, 12 mm], [20 mm, 0 mm]], diameter: 6 mm, "
                      'name: "hole");  // M5 clearance'):
            self.assertIn(piece, got)
        self.assertNotIn("blank", got)
        rc, said = run("import", str(self.step))
        self.assertEqual((rc, "already up to date" in said), (0, True), said)

    def test_both_sides_changing_a_number_leaves_the_file(self):
        self.cad(plate([(-20, 0), (20, 0)]))
        run("import", str(self.step))
        mine = self.vey.read_text(encoding="utf-8").replace("height: 6 mm", "height: 8 mm")
        self.vey.write_text(mine, encoding="utf-8")
        self.cad(plate([(-20, 0), (20, 0)], thick=5))
        rc, said = run("import", str(self.step))
        self.assertEqual(rc, 1)
        self.assertIn("both changed the same lines", said)
        self.assertEqual(self.vey.read_text(encoding="utf-8"), mine)

    def test_an_edit_that_changes_the_part_is_not_merged_over(self):
        self.cad(plate([(-20, 0), (20, 0)]))
        run("import", str(self.step))
        mine = self.vey.read_text(encoding="utf-8").replace("diameter: 6 mm", "diameter: 7 mm")
        self.vey.write_text(mine, encoding="utf-8")
        self.cad(plate([(-20, 0), (20, 0)], thick=5))
        rc, said = run("import", str(self.step))
        self.assertEqual(rc, 1)
        self.assertIn("builds a different part", said)
        self.assertEqual(self.vey.read_text(encoding="utf-8"), mine)

    def test_a_file_not_from_an_import_is_never_replaced(self):
        self.cad(plate([(-20, 0), (20, 0)]))
        self.vey.write_text("module plate {}\n", encoding="utf-8")
        rc, said = run("import", str(self.step))
        self.assertEqual(rc, 1)
        self.assertIn("was not written by veyra import", said)
        self.assertEqual(self.vey.read_text(encoding="utf-8"), "module plate {}\n")


@unittest.skipIf(cq is None, "needs CadQuery")
class Sync(unittest.TestCase):
    """veyra sync --once: a code edit written to the STEP file, a CAD edit written into the code, both at once
    refused."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.step = self.tmp / "plate.step"
        self.vey = self.tmp / "plate.vey"
        cq.exporters.export(plate([(-20, 0), (20, 0)]), str(self.step))
        self.assertEqual(run("sync", str(self.step), "--once")[0], 0)  # the first pass imports

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def volume(self) -> float:
        from veyra.cad_import import _solid, _volume

        return _volume(_solid(self.step))

    def test_both_ways(self):
        from veyra.cad_import import _volume

        self.assertEqual(run("sync", str(self.step), "--once"), (0, ""))  # nothing changed
        before = self.volume()
        self.vey.write_text(self.vey.read_text(encoding="utf-8").replace("diameter: 6 mm", "diameter: 7 mm"), encoding="utf-8")
        rc, said = run("sync", str(self.step), "--once")
        self.assertEqual(rc, 0, said)
        self.assertIn("written from plate.vey", said)
        want = 2 * 3.141592653589793 * (3.5 ** 2 - 3 ** 2) * 6  # two holes 1 mm wider through 6 mm
        self.assertAlmostEqual(before - self.volume(), want, delta=1e-6 * before)
        self.assertEqual(run("sync", str(self.step), "--once"), (0, ""))
        # now the CAD program moves a hole: the code takes the move and keeps its 7 mm holes
        moved = cq.Workplane("XY").box(80, 50, 6).faces(">Z").workplane().pushPoints([(-25, 0), (20, 0)]).hole(7)
        cq.exporters.export(moved, str(self.step))
        rc, said = run("sync", str(self.step), "--once")
        self.assertEqual(rc, 0, said)
        got = self.vey.read_text(encoding="utf-8")
        self.assertIn("at: [[-25 mm, 0 mm], [20 mm, 0 mm]], diameter: 7 mm", got)
        self.assertAlmostEqual(_volume(moved.val()), self.volume(), delta=1e-6 * before)

    def test_both_changed_is_refused(self):
        code = self.vey.read_text(encoding="utf-8").replace("diameter: 6 mm", "diameter: 7 mm")
        self.vey.write_text(code, encoding="utf-8")
        cq.exporters.export(plate([(-25, 0), (20, 0)]), str(self.step))
        cad = self.step.read_bytes()
        rc, said = run("sync", str(self.step), "--once")
        self.assertEqual(rc, 1)
        self.assertIn("neither is written", said)
        self.assertEqual((self.vey.read_text(encoding="utf-8"), self.step.read_bytes()), (code, cad))


if __name__ == "__main__":
    unittest.main()
