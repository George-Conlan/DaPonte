"""Blueprints as DXF (roadmap items 177e and 178): the same sheet as ASCII DXF R12, in mm with y up, read back by
ezdxf: every line, polyline and text is there, the section is outlined and hatched with lines at 45 degrees, hidden
lines are HIDDEN, the ⌀ is DXF's %%c, and the sheet border is the sheet's own size."""

import tempfile
import unittest
from pathlib import Path

from helpers import values

try:
    import cadquery  # noqa: F401
    import ezdxf
    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False


@unittest.skipUnless(HAVE, "needs CadQuery and ezdxf")
class Dxf(unittest.TestCase):
    def test_round_trip(self):
        from test_blueprint import src

        sheet = values(src())["s.bp"].bp.sheet()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fork.dxf"
            sheet.dxf(path)
            doc = ezdxf.readfile(str(path))
        msp = doc.modelspace()
        kinds = {}
        for e in msp:
            kinds.setdefault(e.dxftype(), []).append(e)
        texts = [t.dxf.text for t in kinds["TEXT"]]
        self.assertIn("%%c8 THRU", texts)
        self.assertIn("SECTION A-A", texts)
        self.assertEqual(doc.dxfversion, "AC1009")
        hatch = [ln for ln in kinds["LINE"] if abs((ln.dxf.end.x - ln.dxf.start.x) - (ln.dxf.end.y - ln.dxf.start.y)) < 1e-6]
        self.assertGreater(len(hatch), 10)  # 45 degree lines (y up: x - y is fixed along each)
        self.assertTrue(any(p.dxf.linetype == "HIDDEN" for p in kinds["POLYLINE"]))
        self.assertTrue(any(p.dxf.linetype == "CENTER" for p in kinds["POLYLINE"]))
        xs = [v.dxf.location.x for p in kinds["POLYLINE"] for v in p.vertices]
        ys = [v.dxf.location.y for p in kinds["POLYLINE"] for v in p.vertices]
        self.assertAlmostEqual(max(xs), sheet.W - 10, places=6)  # the border, 10 mm in from the edge
        self.assertAlmostEqual(min(ys), 10, places=6)
        self.assertAlmostEqual(max(ys), sheet.H - 10, places=6)


if __name__ == "__main__":
    unittest.main()
