"""Item 193b: a part revolved from an offset spline outline survives STEP. Open CASCADE's offset of a spline is an
offset curve; a solid revolved from it is valid in memory, but STEP writes and reads it back as an open shell, so
the file a shop or SolidWorks opens had no solid (the turbojet's compressor cover). Both compilers now convert the
offset curves, and only those, to B-splines before the solid is made: the volume is unchanged and the STEP file
reads back as one closed solid."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from daponte.cli import main as cli_main

try:
    import cadquery as cq

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False

SOURCE = """module t {
    export @cad module c {
        import std.cad as cad;
        const line = cad.outline(start: [2 mm, 0 mm], segments: [
            cad.line(to: [33 mm, 0 mm]), cad.line(to: [33 mm, 7 mm]),
            cad.spline(to: [23 mm, 24 mm], through: [[29 mm, 10 mm], [25 mm, 16 mm]]),
            cad.line(to: [2 mm, 24 mm])]);
        export const cover = cad.cut(cad.translate(cad.cylinder(radius: 40 mm, height: 30 mm), z: 12 mm),
                                     cad.revolve(cad.offset(line, distance: 0.4 mm)));
        export const plain = cad.revolve(line);
    }
}
"""


def built(native: bool) -> dict:
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "t.dp"
        src.write_text(SOURCE, encoding="utf-8")
        out = Path(d) / "out"
        args = ["build", str(src), "--out", str(out)] + ([] if native else ["--python"])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                rc = cli_main(args)
            except SystemExit as e:
                rc = e.code
        assert rc in (0, None), rc
        got = {}
        for name in ("cover", "plain"):
            step = next(out.glob(f"*{name}.step"))
            shape = cq.importers.importStep(str(step))
            got[name] = (len(shape.solids().vals()), sum(s.Volume() for s in shape.solids().vals()),
                         shape.val().isValid())
        return got


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class OffsetSplineStep(unittest.TestCase):
    def check(self, got):
        n, v, ok = got["cover"]
        self.assertEqual(n, 1)
        self.assertTrue(ok)
        # the cylinder less the revolved, offset profile, about 57% of it. Without the fix the cut was lost in the
        # file and the whole cylinder came back
        cyl = 3.14159265 * 40 ** 2 * 30
        self.assertTrue(0.5 * cyl < v < 0.65 * cyl, v)
        self.assertEqual(got["plain"][0], 1)

    def test_python(self):
        self.check(built(native=False))

    @unittest.skipUnless(shutil.which("g++"), "needs g++")
    def test_native_agrees(self):
        py, nat = built(native=False), built(native=True)
        self.check(nat)
        for k in py:
            self.assertAlmostEqual(py[k][1], nat[k][1], delta=1e-4 * py[k][1])


if __name__ == "__main__":
    unittest.main()
