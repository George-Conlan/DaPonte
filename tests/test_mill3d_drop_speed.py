"""cad.drop's drop-cutter made fast (roadmap item 188j): the heights the same, to the bit, as over every triangle.

src/veyra/cad_drop.py's Index and compiler/src/dropcut.vey look at only the triangles that can lift the tool where
it is: those in its cell of a grid seen from above, highest first, and of those only the ones within reach whose
highest corner, less the tool's rise there, is above where the tool already rests; a bull-nose's edge is searched
only where a bound on its peak is higher still. Every one of these may pass over a triangle only when it cannot
change the answer, so the answer must be the brute force's, heights() over every triangle, exactly. Checked here for
a ball-nose, a flat and a bull-nose end mill over a dome, a heap of random triangles and square steps whose corners
lie exactly a tool's radius from the points (where a tool just touches), in Python and compiled from dropcut.vey;
and each check shown catching a planted fault: an index whose cells leave out triangles they should hold, and a
bull-nose's edge bound set too low.

That std.mill3d's G-code is the same to the byte is checked by building tests/fixtures/eval_std/mill3d.vey with
both compilers (tests/test_eval_in_veyra.py).
"""

from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from veyra import cad_drop

ROOT = Path(__file__).resolve().parents[1]
DROPCUT = ROOT / "compiler" / "src" / "dropcut.vey"

# (name, radius, ball, corner)
TOOLS = [("ball", 3.0, True, None), ("flat", 2.0, False, None), ("bull", 3.0, False, 1.0)]
FLOOR = -50.0


def dome(radius: float = 15.0, rings: int = 24, sectors: int = 48) -> np.ndarray:
    """A sphere's top half as triangles, (n, 3, 3) mm, its corners rounded to 1e-9 mm."""
    def at(i, j):
        a, b = (math.pi / 2) * i / rings, 2 * math.pi * j / sectors
        return [radius * math.sin(a) * math.cos(b), radius * math.sin(a) * math.sin(b), radius * math.cos(a)]

    out = []
    for i in range(rings):
        for j in range(sectors):
            p, q, r, s = at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)
            if i > 0:
                out.append([p, q, s])
            out.append([q, r, s])
    return np.round(np.array(out), 9)


def heap(seed: int = 188, n: int = 400) -> np.ndarray:
    rng = np.random.default_rng(seed)
    centre = rng.uniform([-12, -12, -3], [12, 12, 6], size=(n, 1, 3))
    return centre + rng.uniform(-2.5, 2.5, size=(n, 3, 3))


def steps() -> np.ndarray:
    """Square steps 2 mm high on a 4 mm grid, their tops' two triangles each, all corners on whole millimetres."""
    out = []
    for i in range(-3, 3):
        for j in range(-3, 3):
            x, y, z = 4.0 * i, 4.0 * j, 2.0 * ((i + j) % 3)
            out.append([[x, y, z], [x + 4, y, z], [x + 4, y + 4, z]])
            out.append([[x, y, z], [x + 4, y + 4, z], [x, y + 4, z]])
    return np.array(out)


MESHES = {"dome": dome(), "heap": heap(), "steps": steps()}


def points(mesh: str) -> tuple[np.ndarray, np.ndarray]:
    if mesh == "steps":  # on whole millimetres and halves: corners exactly 2 or 3 mm away
        g = np.arange(-13.0, 13.5, 0.5)
    else:
        g = np.linspace(-17.3, 17.3, 41)
    xs, ys = np.meshgrid(g, g)
    return xs.ravel(), ys.ravel()


def brute(tris, xs, ys, radius, ball, corner):
    return np.maximum(cad_drop.heights(tris, xs, ys, radius, ball, FLOOR, corner), FLOOR)


class LeftOut(cad_drop.Index):
    """A planted fault: each triangle put only in the cells its outline grown by a quarter of the radius covers."""

    def __init__(self, tris, radius):
        super().__init__(tris, radius / 4.0, max(radius, 1.0) / 4.0)


class Heights(unittest.TestCase):
    def differ(self, make=cad_drop.Index) -> list:
        """(mesh, tool, how many points) where the index's heights are not the brute force's, to the bit."""
        out = []
        for mesh, tris in MESHES.items():
            xs, ys = points(mesh)
            for name, radius, ball, corner in TOOLS:
                got = make(tris, radius).heights(xs, ys, radius, ball, FLOOR, corner)
                want = brute(tris, xs, ys, radius, ball, corner)
                if not np.array_equal(got, want):
                    out.append((mesh, name, int((got != want).sum())))
        return out

    def test_the_index_gives_the_brute_force_heights_to_the_bit(self):
        self.assertEqual(self.differ(), [])

    def test_the_check_catches_cells_that_leave_triangles_out(self):
        found = self.differ(LeftOut)
        self.assertGreaterEqual(len(found), 6, found)

    def test_the_check_catches_a_bull_nose_edge_bound_too_low(self):
        real = cad_drop._bound
        cad_drop._bound = lambda *a: real(*a) - 0.05
        try:
            found = self.differ()
        finally:
            cad_drop._bound = real
        self.assertTrue(found and all(tool == "bull" for _, tool, _ in found), found)

    def test_big_triangles_and_a_small_tool_coarsen_the_cells(self):
        # two triangles 400 mm across would fill millions of 0.25 mm cells: the cells are doubled until they fit
        tris = np.array([[[-200.0, -200.0, 0.0], [200.0, -200.0, 1.0], [200.0, 200.0, 0.0]], [[-200.0, -200.0, 0.0], [200.0, 200.0, 0.0], [-200.0, 200.0, 2.0]]])
        ix = cad_drop.Index(tris, 0.5)
        self.assertGreater(ix.cell, 0.25)
        self.assertLessEqual(len(ix.ks), cad_drop.CELLS)
        xs, ys = np.linspace(-190, 190, 77), np.linspace(-185, 185, 77)
        for ball, corner in ((True, None), (False, None), (False, 0.2)):
            self.assertTrue(np.array_equal(ix.heights(xs, ys, 0.5, ball, FLOOR, corner), brute(tris, xs, ys, 0.5, ball, corner)))

    def test_a_tool_just_touching_meets_the_triangles_it_met_before(self):
        # a corner 2.0000000001 mm from the point counts as touching a tool of radius 2 (TOUCH), but only where the
        # corner's outline grown by the radius covers the point's 2 mm square, as before the finer cells: the hex
        # job of tests/fixtures/eval_std/mill3d.vey has such a corner, and its G-code depends on it
        near = np.array([[[3.0, -1.0, 4.0], [5.4999999999, 0.0, 4.0], [3.0, 1.0, 4.0]]])  # its square reaches x = 7.5
        far = near + np.array([0.5, 0.0, 0.0])  # 8.0 is the next square's
        for tris, x, met in ((near, 7.5, True), (far, 8.0, False)):
            xs, ys = np.array([x]), np.array([0.0])
            touching = brute(tris, xs, ys, 2.0, False, None)[0]
            self.assertEqual(touching, 4.0)
            got = cad_drop.Index(tris, 2.0).heights(xs, ys, 2.0, False, FLOOR)[0]
            self.assertEqual(got, 4.0 if met else FLOOR)

    def test_along_a_line_the_points_are_the_brute_forces(self):
        class Brute:
            def __init__(self, tris):
                self.tris = tris

            def heights(self, xs, ys, radius, ball, floor, corner=None):
                return np.maximum(cad_drop.heights(self.tris, xs, ys, radius, ball, floor, corner), floor)

        tris = dome(rings=12, sectors=24)
        for name, radius, ball, corner in TOOLS:
            for line in ((-18.0, -3.3, 18.0, 4.1), (2.5, -18.0, -1.5, 18.0)):
                got = cad_drop.along(cad_drop.Index(tris, radius), line, radius, ball, 2.0, 0.05, FLOOR, corner)
                want = cad_drop.along(Brute(tris), line, radius, ball, 2.0, 0.05, FLOOR, corner)
                self.assertEqual(got, want, (name, line))


BENCH = """module bench {
    import std.io as io;
    import self.dropcut as dropcut;

    fn words(line: Text) -> Array<Text> = [w for w in split(line, " ") if w != ""];

    fn num(w: Text) -> Scalar = match parse_number(w) { some(x) => x, none => 0.0 };

    /// each case: a line `radius corner ball triangles points`, the triangles (nine numbers each) and the points;
    /// written: each point's height, exactly
    export fn main(args: Array<Text>) -> Int {
        const t = match io.read_text(args[0]) { ok(s) => s, err(_) => "" };
        const lines = [x for x in split(t, "\\n") if trim(x) != ""];
        var at = 0;
        var out: Array<Text> = [];
        for _ in 0..len(lines) {
            if at < len(lines) {
                const head = [num(w) for w in words(lines[at])];
                const nt = floor(head[3]);
                const np = floor(head[4]);
                const ix = dropcut.index([[num(w) for w in words(lines[at + 1 + k])] for k in 0..nt], head[0]);
                for k in 0..np {
                    const p = [num(w) for w in words(lines[at + 1 + nt + k])];
                    out = out + [text(dropcut.height(ix, p[0], p[1], head[0], head[2] > 0.5, head[1], p[2]), exact: true)];
                }
                at = at + 1 + nt + np;
            }
        }
        const wrote = io.write_text(args[1], join(out, "\\n") + "\\n");
        return 0;
    }
}
"""


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class Compiled(unittest.TestCase):
    """dropcut.vey compiled by the native compiler into a small program: its heights against Python's, exactly."""

    @classmethod
    def setUpClass(cls):
        from veyra import native

        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        try:
            cls.compiler = native.compiler()
        except native.NativeUnavailable as e:
            raise unittest.SkipTest(str(e))
        lines = []
        cls.want = []
        for mesh, tris in MESHES.items():
            xs, ys = points(mesh)
            for name, radius, ball, corner in TOOLS:
                lines.append(f"{radius!r} {(corner or 0.0)!r} {1 if ball else 0} {len(tris)} {len(xs)}")
                lines += [" ".join(repr(float(v)) for v in t.ravel()) for t in tris]
                lines += [f"{float(x)!r} {float(y)!r} {FLOOR!r}" for x, y in zip(xs, ys)]
                cls.want += [float(z) for z in cad_drop.Index(tris, radius).heights(xs, ys, radius, ball, FLOOR, corner)]
        # a tool just touching (Heights.test_a_tool_just_touching_meets_the_triangles_it_met_before): met and not met
        near = np.array([[[3.0, -1.0, 4.0], [5.4999999999, 0.0, 4.0], [3.0, 1.0, 4.0]]])
        for tris, x in ((near, 7.5), (near + np.array([0.5, 0.0, 0.0]), 8.0)):
            lines.append("2.0 0.0 0 1 1")
            lines += [" ".join(repr(float(v)) for v in t.ravel()) for t in tris]
            lines.append(f"{x!r} 0.0 {FLOOR!r}")
            cls.want.append(float(cad_drop.Index(tris, 2.0).heights(np.array([x]), np.array([0.0]), 2.0, False, FLOOR)[0]))
        (cls.dir / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def heights(self, source: str, name: str) -> list:
        from veyra import native

        folder = self.dir / name
        folder.mkdir()
        (folder / "bench.vey").write_text(BENCH, encoding="utf-8", newline="\n")
        (folder / "dropcut.vey").write_text(source, encoding="utf-8", newline="\n")
        exe = native._build(self.compiler, folder / "bench.vey", folder / "out", "bench")
        subprocess.run([str(exe), str(self.dir / "cases.txt"), str(folder / "heights.txt")], check=True, timeout=600)
        return [float(x) for x in (folder / "heights.txt").read_text(encoding="utf-8").split()]

    def test_dropcut_gives_pythons_heights_to_the_bit(self):
        got = self.heights(DROPCUT.read_text(encoding="utf-8"), "real")
        self.assertEqual(len(got), len(self.want))
        self.assertEqual(sum(a != b for a, b in zip(got, self.want)), 0)

    def test_the_check_catches_cells_that_leave_triangles_out(self):
        # the same fault as LeftOut, planted in dropcut.vey: each triangle met where its outline grown by a quarter
        # of the radius covers the point's square
        source = DROPCUT.read_text(encoding="utf-8")
        planted = source.replace(" - radius, grid) for t in tris]", " - radius / 4.0, grid) for t in tris]").replace(
            " + radius, grid) for t in tris]", " + radius / 4.0, grid) for t in tris]")
        self.assertEqual(planted.count("radius / 4.0, grid) for t in tris]"), 4)
        got = self.heights(planted, "planted")
        self.assertGreater(sum(a != b for a, b in zip(got, self.want)), 100)


if __name__ == "__main__":
    unittest.main()
