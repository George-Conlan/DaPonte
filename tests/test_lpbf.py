"""Metal parts by laser powder-bed fusion (roadmap item 186; std.lpbf, written in Da Ponte). Checked on parts whose
answers are known: a slotted block stood upside down needs no support and as modelled needs its slot's ceiling
supported; a sealed sphere inside a block is trapped powder of its own volume; a 0.25 mm wall is thinner than
titanium's 0.3 mm, over both its faces; the point of a cone hanging under an arm is an island; a bar too long to
stand fits lying down; the time is the volume over the alloy's rate plus a recoat per layer; and `daponte build`
writes the part, as it stands, as a 3MF on the plate with its build sheet."""

import math
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from helpers import check_text, evaluate, values

from daponte.evaluator import OptVal

try:
    import cadquery  # noqa: F401
    HAVE_CAD = True
except ImportError:
    HAVE_CAD = False

ROOT = Path(__file__).resolve().parents[1]

PARTS = """export @cad module parts {
    import std.cad as cad;
    export const slotted = cad.cut(cad.box(size: [40 mm, 30 mm, 20 mm]),
                                   cad.translate(cad.box(size: [30 mm, 40 mm, 10 mm]), z: -5 mm));
    export const hollow = cad.cut(cad.box(size: [30 mm, 30 mm, 30 mm]), cad.sphere(radius: 10 mm));
    export const slab = cad.box(size: [0.25 mm, 20 mm, 15 mm]);
    const arm = cad.union(cad.translate(cad.box(size: [10 mm, 10 mm, 40 mm]), z: 20 mm),
                          cad.translate(cad.box(size: [40 mm, 10 mm, 5 mm]), x: 15 mm, z: 37.5 mm));
    const tip = cad.revolve(cad.polygon([[0 mm, 0 mm], [5 mm, 15 mm], [0 mm, 15 mm]]), angle: 360 deg);
    export const hook = cad.union(arm, cad.translate(tip, x: 30 mm, z: 20 mm));
    export const bar = cad.box(size: [20 mm, 20 mm, 120 mm]);
}
"""

BODY = PARTS + """export @fabricate(process: print3d) module make {
    import std.lpbf as lpbf;
    const big = lpbf.machine(name: "250 mm machine", plate: [250 mm, 250 mm], height: 325 mm);
    const small = lpbf.machine(name: "small machine", plate: [130 mm, 130 mm], height: 100 mm, lasers: 2, recoat: 8 s);
    BODY
}
"""


def src(body: str) -> str:
    return "module t {\n" + BODY.replace("BODY", body) + "\n}\n"


def v(body: str) -> dict:
    return values(src(body))


def codes(body: str) -> list:
    r = check_text(src(body))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def f(record, name):
    x = record.fields[name]
    x = x.value if isinstance(x, OptVal) else x
    return x.n if hasattr(x, "n") else x


@unittest.skipUnless(HAVE_CAD, "needs CadQuery")
class Plans(unittest.TestCase):
    def test_orientation_and_support(self):
        got = v('export const best = lpbf.plan(parts.slotted, machine: big, alloy: "316l");\n'
                'export const as_is = lpbf.plan(parts.slotted, machine: big, alloy: "316l", turn: some([0 deg, 0 deg]));')
        best, as_is = got["make.best"], got["make.as_is"]
        self.assertEqual(f(best, "orientation"), "180 deg about X")
        self.assertEqual(f(best, "supported"), 0)
        self.assertEqual(f(as_is, "orientation"), "as modelled")
        # the slot's ceiling, 30 x 30 mm, 10 mm over the plate: a fifth-solid lattice under it
        self.assertAlmostEqual(f(as_is, "supported") * 1e6, 900, delta=1e-6)
        self.assertAlmostEqual(f(as_is, "support_volume") * 1e9, 900 * 10 * 0.2, delta=1e-6)
        self.assertEqual(f(best, "islands").items if hasattr(f(best, "islands"), "items") else f(best, "islands"), [])

    def test_time(self):
        got = v('export const p = lpbf.plan(parts.slotted, machine: small, alloy: "alsi10mg", layer: some(0.06 mm), '
                'turn: some([180 deg, 0 deg]));')["make.p"]
        layers = 20 / 0.06
        self.assertEqual(f(got, "layers"), math.ceil(layers))
        rate = 30.0 * (0.06 / 0.03) * 2 * 1000  # mm^3 an hour: the alloy's rate at its layer, scaled, two lasers
        want = 15000 / rate + math.ceil(layers) * 8 / 3600
        self.assertAlmostEqual(f(got, "hours") / 3600, want, places=9)
        self.assertAlmostEqual(f(got, "mass") * 1000, 15.0 * 2.67, places=6)

    def test_trapped_powder(self):
        got = v('export const p = lpbf.plan(parts.hollow, machine: big, alloy: "inconel-718");\n'
                'export const c = lpbf.check(p);')
        p = got["make.p"]
        self.assertEqual(f(p, "hollows"), 1)
        self.assertAlmostEqual(f(p, "hollow_volume") * 1e9 / (4 / 3 * math.pi * 1000), 1, delta=0.02)
        self.assertEqual(f(p, "bodies"), 1)
        self.assertEqual(got["make.c"].status, "fail")
        self.assertIn("1 closed hollow", got["make.c"].message)

    def test_thin_wall(self):
        got = v('export const p = lpbf.plan(parts.slab, machine: big, alloy: "ti-6al-4v", turn: some([0 deg, 0 deg]));\n'
                'export const c = lpbf.check(p);')
        p = got["make.p"]
        self.assertAlmostEqual(f(p, "thinnest") * 1000, 0.25, delta=1e-6)
        self.assertAlmostEqual(f(p, "thin_area") * 1e6, 2 * 20 * 15, delta=1e-3)  # both faces of the slab
        self.assertEqual(got["make.c"].status, "fail")

    def test_island(self):
        got = v('export const p = lpbf.plan(parts.hook, machine: big, alloy: "316l", turn: some([0 deg, 0 deg]));')
        isles = f(got["make.p"], "islands")
        isles = isles.items if hasattr(isles, "items") else isles
        self.assertEqual(len(isles), 1)
        # the cone's point: 30 mm along the arm, 20 mm over the plate (the part's lowest point is the post's foot)
        pt = [c.n * 1000 for c in (isles[0].items if hasattr(isles[0], "items") else isles[0])]
        self.assertAlmostEqual(pt[2], 20, delta=1e-3)

    def test_lies_down_to_fit(self):
        got = v('export const p = lpbf.plan(parts.bar, machine: small, alloy: "316l");')["make.p"]
        s = f(got, "size")
        size = [c.n * 1000 for c in (s.items if hasattr(s, "items") else s)]
        self.assertLessEqual(size[2], 100)
        self.assertAlmostEqual(max(size), 120, delta=1e-6)

    def test_mistakes(self):
        self.assertIn("PRINT_TOO_LARGE", codes('export const p = lpbf.plan(parts.bar, machine: small, alloy: "316l", '
                                               'turn: some([0 deg, 0 deg]));'))
        self.assertIn("PRINT_SETUP_INVALID", codes('export const p = lpbf.plan(parts.slotted, machine: big, alloy: "brass");'))
        self.assertIn("PRINT_SETUP_INVALID", codes('export const p = lpbf.plan(parts.slotted, machine: big, alloy: "316l", '
                                                   'layer: some(0.5 mm));'))


@unittest.skipUnless(HAVE_CAD, "needs CadQuery")
class Build(unittest.TestCase):
    def test_writes_the_part_on_the_plate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bracket.dp"
            path.write_text(src('export const plan = lpbf.plan(parts.slotted, machine: big, alloy: "316l");\n'
                                'export const job = lpbf.job(plan);'), encoding="utf-8")
            out = Path(tmp) / "out"
            r = subprocess.run([sys.executable, "-m", "daponte", "build", "--python", str(path), "--out", str(out)],
                               capture_output=True, text=True, cwd=ROOT, env={**__import__("os").environ,
                                                                             "PYTHONPATH": str(ROOT / "src"),
                                                                             "DAPONTE_EVAL": "python"})
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("powder-bed build, about", r.stdout)
            sheet = (out / "make_job.build.md").read_text(encoding="utf-8")
            self.assertIn("| Orientation | 180 deg about X |", sheet)
            with zipfile.ZipFile(out / "make_job.3mf") as z:
                model = z.read("3D/3dmodel.model").decode("utf-8")
            pts = [tuple(float(c) for c in m) for m in re.findall(r'x="([^"]+)" y="([^"]+)" z="([^"]+)"', model)]
            xs, ys, zs = zip(*pts)
            self.assertAlmostEqual(min(zs), 0, delta=1e-6)  # on the plate
            self.assertAlmostEqual(max(zs), 20, delta=1e-6)
            self.assertAlmostEqual((min(xs) + max(xs)) / 2, 125, delta=1e-6)  # in the plate's middle
            self.assertAlmostEqual((min(ys) + max(ys)) / 2, 125, delta=1e-6)
            # upside down: the slot now opens upward, so the top face (z = 20) is only the two lands beside it
            top = [p for p in pts if abs(p[2] - 20) < 1e-6]
            self.assertTrue(all(abs(p[0] - 125) >= 15 - 1e-6 for p in top))


if __name__ == "__main__":
    unittest.main()
