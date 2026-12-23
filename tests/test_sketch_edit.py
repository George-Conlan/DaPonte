"""The 2D sketcher in the VS Code extension (roadmap item 191b): reading cad.outline calls, drawing them (arcs
through their points, tangent arcs along the line before), drags and names written back into the source, and the
editor side through a stand-in for VS Code (tests/sketch_edit_check.js). The outlines it writes are then checked
and built here: a drawn outline extruded has the drawn area, and the source after its edits still builds."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src/ on the path)
from daponte.driver import check_file, evaluate

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "needs Node")
class SketchEdit(unittest.TestCase):
    def test_sketcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "drawn.dp"
            r = subprocess.run([NODE, str(ROOT / "tests" / "sketch_edit_check.js"), str(out)], capture_output=True,
                               text=True, encoding="utf-8", timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(r.stdout.strip().splitlines()[-1], "ok", r.stdout + r.stderr)
            try:
                import cadquery  # noqa: F401
            except ImportError:  # without it @cad is not in the build, so the drawn files do not check either
                self.skipTest("checking and building the outlines needs CadQuery")
            for f in (out, out.with_name("drawn_named.dp")):
                res = check_file(f)
                self.assertTrue(res.ok, f"{f.name}: " + "; ".join(d.message for d in res.diags))
            ev = evaluate(check_file(out))
            self.assertTrue(ev.ok)
            vol = {s.name: v for s, v in ev.values}["vol"]
            # the drawn corners (0,0) (60,0) (60,25) (35,40) (0,40): 2212.5 mm^2, extruded 5 mm
            self.assertAlmostEqual(vol.n * 1e9, 2212.5 * 5, delta=0.01)
            named = evaluate(check_file(out.with_name("drawn_named.dp")))
            self.assertTrue(named.ok)
            # the shape the sketcher draws is the shape the CAD builds: its area (a tangent arc included) against
            # the extruded plate's volume over its 5 mm
            drawn = float(out.with_name("drawn_named.area").read_text())
            built = {s.name: v for s, v in named.values}["plate"]
            from daponte.std_cad import volume_props
            area = volume_props(built.shape.val()).Mass() / 5
            self.assertAlmostEqual(area, drawn, delta=drawn * 0.002)


if __name__ == "__main__":
    unittest.main()
