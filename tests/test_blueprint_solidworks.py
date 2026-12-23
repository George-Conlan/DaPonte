"""Blueprints as native SolidWorks drawings (roadmap item 177e): the sheets go to SolidWorks as one DXF, a
paper-space layout per sheet, with the lines pre-scaled for SolidWorks' import and the texts not; where SolidWorks
is installed it makes the .SLDDRW, each sheet at its drawing's scale with the sketch at the part's own size, and
reads every sheet back (size, scale, the lines' extent, each note's words and place) before it is saved."""

import tempfile
import unittest
from pathlib import Path

from helpers import values
from test_blueprint import HAVE_CQ, PART, src

from daponte import blueprint as B

# a plate too big for A2 at 1:1, so it is drawn at a reduced scale
BIG = """
    import std.cad as cad;
    export const plate = cad.hole(cad.box([300 mm, 200 mm, 20 mm]), x: 0 mm, y: 0 mm, diameter: 40 mm, name: "bore");
"""


def big_src():
    return src().replace("@cad module p {" + PART + "}",
                         "@cad module p {" + PART + "}\n@cad module q {" + BIG + "}").replace(
        'export const bp = drw.blueprint(p.block,',
        'export const big = drw.blueprint(q.plate, name: "plate", title: "Plate");\n'
        '    export const bp = drw.blueprint(p.block,')


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Sheets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(big_src())
        cls.fork = cls.v["s.bp"].sheet()
        cls.plate = cls.v["s.big"].sheet()

    def test_each_sheet_keeps_its_scale(self):
        self.assertEqual(self.fork.scale, (1, 1))
        self.assertGreater(self.plate.scale[1], self.plate.scale[0])  # reduced: 1:2 or smaller

    def test_one_layout_per_sheet(self):
        import ezdxf

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "two.dxf"
            B.write_dxf_sheets(path, [self.fork, self.plate], ["fork_block", "plate"])
            doc = ezdxf.readfile(path)
            self.assertEqual([l.name for l in doc.layouts if l.name != "Model"], ["fork_block", "plate"])
            self.assertEqual(len(doc.modelspace()), 0)
            lay = doc.layouts.get("plate")
            texts = [e for e in lay if e.dxftype() == "TEXT"]
            self.assertEqual(len(texts), len(self.plate.dxf_texts()))

    def test_lines_scaled_texts_not(self):
        import ezdxf

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "g.dxf"
            B.write_dxf_sheets(path, [self.fork], ["fork_block"], [0.02])
            lay = ezdxf.readfile(path).layouts.get("fork_block")
            x0, y0, x1, y1 = self.fork.dxf_extent()
            xs = [p for e in lay.query("LINE") for p in (e.dxf.start.x, e.dxf.end.x)]
            xs += [p[0] for e in lay.query("LWPOLYLINE") for p in e.get_points()]
            self.assertAlmostEqual(max(xs), x1 * 0.02, places=6)
            want = sorted(round(t[1], 6) for t in self.fork.dxf_texts())
            got = sorted(round(e.dxf.align_point.x, 6) for e in lay.query("TEXT"))
            self.assertEqual(got, want)

    def test_sheet_names(self):
        self.assertEqual(B.sheet_names(["a", "a", "A", "x/y:z"]), ["a", "a (2)", "A (3)", "x_y_z"])


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class SolidWorks(unittest.TestCase):
    def test_native_drawing_by_solidworks(self):
        from daponte import solidworks

        if not solidworks.available():
            self.skipTest("needs SolidWorks")
        v = values(big_src())
        fork, plate = v["s.bp"].sheet(), v["s.big"].sheet()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "pair.SLDDRW"
            rep = solidworks.drawing([("fork_block", fork), ("plate", plate)], Path(tmp) / "pair.dxf", target)
            self.assertTrue(target.exists() and target.stat().st_size > 10_000)
        self.assertEqual([s[0] for s in rep.sheets], ["fork_block", "plate"])
        self.assertEqual(rep.sheets[0][3], len(fork.dxf_texts()))  # every text a note, where it was drawn
        self.assertEqual(rep.sheets[1][3], len(plate.dxf_texts()))

    def test_said_when_missing(self):
        from daponte import solidworks

        if solidworks.available():
            self.skipTest("SolidWorks is installed")
        with self.assertRaises(solidworks.SolidWorksError):
            solidworks.drawing([], Path("x.dxf"), Path("x.SLDDRW"))


if __name__ == "__main__":
    unittest.main()
