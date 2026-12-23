"""Roadmap items 180 and 191: `daponte import` run again and `daponte sync` in the compiler written in Da Ponte, so the
Da Ponte people download (no Python) keeps a STEP file and the source made from it one design both ways. The native
three-way merge is held to Python's cad_sync.merge (difflib's alignment written out in Da Ponte) on fixed and random
edits; a CAD change comes into edited code the same as Python brings it; a clash and an edit that changes the part
leave the file alone; and a code edit is written back to the STEP file."""
import json
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import needs_cad

from daponte import native
from daponte.cad_sync import merge

try:
    import cadquery as cq
except ImportError:
    cq = None

STDLIB = Path(__file__).resolve().parents[1] / "src" / "daponte" / "stdlib"


def plate(holes, thick=6.0, d=6):
    return cq.Workplane("XY").box(80, 50, thick).faces(">Z").workplane().pushPoints(holes).hole(d)


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class NativeMerge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = native.compiler()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def native_merge(self, base: str, new: str, mine: str) -> dict:
        paths = []
        for name, text in (("base", base), ("new", new), ("mine", mine)):
            p = self.tmp / name
            p.write_text(text, encoding="utf-8", newline="\n")
            paths.append(str(p))
        r = subprocess.run([str(self.exe), "--merge", *paths], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def assert_same(self, base: str, new: str, mine: str):
        want = merge(base, new, mine)
        self.assertEqual(self.native_merge(base, new, mine),
                         {"text": want.text, "conflicts": want.conflicts, "changed": want.changed})

    def test_the_fixed_cases(self):
        base = "a\nconst hole_1 = cad.hole(p, at: [10 mm, 5 mm], d: 3 mm);\nb\nc"
        new = "a\nconst hole_1 = cad.hole(p, at: [12 mm, 5 mm], d: 3 mm);\nb\nnew\nc"
        for mine in (base,
                     "// mine\na\nconst bolt = cad.hole(p, at: [10 mm, 5 mm], d: 3 mm);  // 3 of these on the M3 plate\nb\nc",
                     base.replace("10 mm", "11 mm"),  # both changed one number: a conflict
                     base.replace("b\n", "")):         # a line the CAD change sits beside removed
            with self.subTest(mine=mine[:40]):
                self.assert_same(base, new, mine)
        rename = "const blank = x;\nconst p = f(blank);\nconst q = g(blank);"
        self.assert_same(rename, rename.replace("f(blank)", "f(blank, 2 mm)"),
                         rename.replace("blank", "stock") + "  // ok")

    def test_random_edits_on_both_sides(self):
        rnd = random.Random(191)
        lines = [f"const v{k} = cad.f(a{k}, {rnd.randint(1, 50)} mm, -{rnd.randint(1, 9)}.5);" for k in range(14)]
        for t in range(40):
            new, mine = list(lines), list(lines)
            for _ in range(rnd.randint(1, 3)):
                k = rnd.randrange(len(new))
                op = rnd.choice("rdi")
                if op == "r":
                    new[k] = new[k].replace(" mm", "0 mm", 1)
                elif op == "d":
                    del new[k]
                else:
                    new.insert(k, f"const extra{t} = {rnd.randint(1, 99)};")
            for _ in range(rnd.randint(0, 3)):
                k = rnd.randrange(len(mine))
                op = rnd.choice("rcdin")
                if op == "r":
                    mine[k] = mine[k].replace("a", "b", 1)
                elif op == "c":
                    mine[k] += "  // note 3"
                elif op == "d":
                    del mine[k]
                elif op == "i":
                    mine.insert(k, "// my line")
                else:
                    mine[k] = mine[k].replace(" mm", "1 mm", 1)
            with self.subTest(t=t):
                self.assert_same("\n".join(lines), "\n".join(new), "\n".join(mine))


@needs_cad
@unittest.skipUnless(shutil.which("g++") and cq is not None, "needs g++ and CadQuery")
class NativeSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = native.compiler()
        cls.worker = native.cad_worker()
        cls.mesher = native.mesh_worker()
        if cls.worker is None or cls.mesher is None:
            raise unittest.SkipTest("the native CAD and mesh workers are not built here")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.step = self.tmp / "plate.step"
        self.dp = self.tmp / "plate.dp"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def native(self, mode: str, *extra: str) -> tuple[int, str]:
        work = self.tmp / "work"
        work.mkdir(exist_ok=True)
        r = subprocess.run([str(self.exe), mode, str(self.step), str(STDLIB), "--out", str(self.dp), *extra,
                            "--cad", str(self.worker), "--mesh", str(self.mesher), "--work", str(work)],
                           capture_output=True, text=True, encoding="utf-8", timeout=900)
        return r.returncode, r.stdout + r.stderr

    def test_a_cad_change_comes_into_the_edited_code_as_python_brings_it(self):
        from daponte import cad_import
        cq.exporters.export(plate([(-20, 0), (20, 0)]), str(self.step))
        self.assertEqual(self.native("--import")[0], 0)
        first = self.dp.read_text(encoding="utf-8")
        mine = (first.replace("const blank =", "// the stock, before machining\n        const stock =")
                .replace("cad.holes(blank,", "cad.holes(stock,").replace('name: "hole");', 'name: "hole");  // M5 clearance'))
        self.dp.write_text(mine, encoding="utf-8", newline="\n")
        cq.exporters.export(plate([(-22, 0), (20, 0), (0, 12)]), str(self.step))
        rc, said = self.native("--import")
        self.assertEqual(rc, 0, said)
        self.assertIn("your edits kept", said)
        got = self.dp.read_text(encoding="utf-8")
        py_new, _, _ = cad_import.convert(self.step)
        self.assertEqual(got, merge(first, py_new, mine).text)
        self.assertIn('diameter: 6 mm, name: "hole");  // M5 clearance', got)
        self.assertNotIn("blank", got)
        rc, said = self.native("--import")
        self.assertEqual((rc, "already up to date" in said), (0, True), said)

    def test_a_clash_and_a_part_changing_edit_leave_the_file(self):
        cq.exporters.export(plate([(-20, 0), (20, 0)]), str(self.step))
        self.native("--import")
        mine = self.dp.read_text(encoding="utf-8").replace("height: 6 mm", "height: 8 mm")
        self.dp.write_text(mine, encoding="utf-8", newline="\n")
        cq.exporters.export(plate([(-20, 0), (20, 0)], thick=5), str(self.step))
        rc, said = self.native("--import")
        self.assertEqual(rc, 1)
        self.assertIn("both changed the same lines", said)
        self.assertEqual(self.dp.read_text(encoding="utf-8"), mine)
        changed = mine.replace("height: 8 mm", "height: 6 mm").replace("diameter: 6 mm", "diameter: 7 mm")
        self.dp.write_text(changed, encoding="utf-8", newline="\n")
        rc, said = self.native("--import")
        self.assertEqual(rc, 1)
        self.assertIn("builds a different part", said)
        self.assertEqual(self.dp.read_text(encoding="utf-8"), changed)

    def test_sync_both_ways(self):
        from daponte.cad_import import _solid, _volume
        cq.exporters.export(plate([(-20, 0), (20, 0)]), str(self.step))
        self.assertEqual(self.native("--sync")[0], 0)  # the first pass imports
        self.assertEqual(self.native("--sync"), (0, ""))  # nothing changed
        before = _volume(_solid(self.step))
        self.dp.write_text(self.dp.read_text(encoding="utf-8").replace("diameter: 6 mm", "diameter: 7 mm"),
                            encoding="utf-8", newline="\n")
        rc, said = self.native("--sync")
        self.assertEqual(rc, 0, said)
        self.assertIn("written from plate.dp", said)
        want = 2 * 3.141592653589793 * (3.5 ** 2 - 3 ** 2) * 6  # two holes 1 mm wider through 6 mm
        self.assertAlmostEqual(before - _volume(_solid(self.step)), want, delta=1e-6 * before)
        self.assertEqual(self.native("--sync"), (0, ""))
        moved = plate([(-25, 0), (20, 0)], d=7)
        cq.exporters.export(moved, str(self.step))
        rc, said = self.native("--sync")
        self.assertEqual(rc, 0, said)
        self.assertIn("at: [[-25 mm, 0 mm], [20 mm, 0 mm]], diameter: 7 mm", self.dp.read_text(encoding="utf-8"))
        # both changed: neither written
        code = self.dp.read_text(encoding="utf-8").replace("diameter: 7 mm", "diameter: 8 mm")
        self.dp.write_text(code, encoding="utf-8", newline="\n")
        cq.exporters.export(plate([(-20, 0), (20, 0)], d=7), str(self.step))
        cad = self.step.read_bytes()
        rc, said = self.native("--sync")
        self.assertEqual(rc, 1)
        self.assertIn("neither is written", said)
        self.assertEqual((self.dp.read_text(encoding="utf-8"), self.step.read_bytes()), (code, cad))


if __name__ == "__main__":
    unittest.main()
