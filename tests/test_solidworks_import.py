"""`daponte import PART.SLDPRT` (roadmap item 191g): SolidWorks writes the part's STEP and lists its feature tree,
and each fillet and chamfer the import writes takes the name it has in SolidWorks. The renaming is checked here
without SolidWorks; the round trip through SolidWorks itself only where it is installed."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from daponte import solidworks
from daponte.solidworks import Tree, named_from_tree

SRC = Path(__file__).resolve().parents[1] / "src"

WRITTEN = """        const plain = cad.extrude(cad.rect(60 mm, 40 mm), 12 mm);
        const chamfered_1 = cad.chamfer(plain, edges: "top", size: 1 mm, name: "chamfer_1");
        export const block = cad.fillet(chamfered_1, edges: "vertical", radius: 4 mm, name: "fillet_2");
"""


class Renaming(unittest.TestCase):
    def test_each_round_takes_the_solidworks_name_of_its_kind_and_size(self):
        tree = Tree(Path("x.step"), [("Boss-Extrude1", "Extrusion", [12.0]), ("Fillet1", "Fillet", [4.0]),
                                     ("Chamfer1", "Chamfer", [1.0])])
        text, done = named_from_tree(WRITTEN, tree)
        self.assertEqual(done, [("chamfer_1", "Chamfer1"), ("fillet_2", "Fillet1")])
        self.assertIn('size: 1 mm, name: "Chamfer1")', text)
        self.assertIn('radius: 4 mm, name: "Fillet1")', text)

    def test_a_round_no_feature_matches_keeps_its_name(self):
        # planted: the SolidWorks fillet is 4.01 mm, and a chamfer is listed as a fillet type it is not
        tree = Tree(Path("x.step"), [("Fillet1", "Fillet", [4.01]), ("Chamfer1", "Fillet", [1.0])])
        text, done = named_from_tree(WRITTEN, tree)
        self.assertEqual(done, [])
        self.assertEqual(text, WRITTEN)

    def test_one_feature_names_one_round(self):
        two = WRITTEN.replace('edges: "top", size: 1 mm', 'edges: "top", size: 4 mm').replace("chamfer", "fillet")
        tree = Tree(Path("x.step"), [("Fillet1", "Fillet", [4.0])])
        text, done = named_from_tree(two, tree)
        self.assertEqual(len(done), 1)
        self.assertEqual(text.count('name: "Fillet1"'), 1)


MAKE = r'''
import sys, pythoncom, win32com.client
from win32com.client import VARIANT
from daponte import solidworks as S
out = sys.argv[1]
sw, shared = S.start(pythoncom, win32com, [out])
try:
    m = sw.NewDocument(sw.GetUserPreferenceStringValue(8), 0, 0, 0)
    ext = m.Extension
    nothing = VARIANT(pythoncom.VT_DISPATCH, None)
    ext.SelectByID2("Top Plane", "PLANE", 0, 0, 0, False, 0, nothing, 0)
    m.SketchManager.InsertSketch(True)
    m.SketchManager.CreateCenterRectangle(0, 0, 0, 0.03, 0.02, 0)
    m.SketchManager.InsertSketch(True)
    m.FeatureManager.FeatureExtrusion3(True, False, False, 0, 0, 0.012, 0, False, False, False, False, 0, 0, False,
                                       False, False, False, True, True, True, 0, 0, False)
    m.ClearSelection2(True)
    ext.SelectByID2("", "EDGE", 0.03, 0.006, 0.02, False, 1, nothing, 0)
    r = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [])
    m.FeatureManager.FeatureFillet3(195, 0.004, 0, 0, 0, 0, 0, r, r, r, r, r, r, r)
    m.ClearSelection2(True)
    err = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0); warn = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    assert ext.SaveAs(out, 0, 1, nothing, err, warn), err.value
finally:
    S.close_ours(sw, shared, [out])
'''


@unittest.skipUnless(solidworks.available(), "needs SolidWorks")
class ThroughSolidWorks(unittest.TestCase):
    def test_a_solidworks_fillet_arrives_with_its_name(self):
        env = dict(os.environ, PYTHONPATH=str(SRC), PYTHONIOENCODING="utf-8", DAPONTE_EVAL="python")
        with tempfile.TemporaryDirectory() as d:
            part = Path(d) / "block.SLDPRT"
            made = subprocess.run([sys.executable, "-c", MAKE, str(part)], env=env, capture_output=True, text=True,
                                  timeout=600)
            self.assertEqual(made.returncode, 0, made.stderr)
            out = Path(d) / "block.dp"
            r = subprocess.run([sys.executable, "-m", "daponte", "import", str(part), "--out", str(out)], env=env,
                               capture_output=True, text=True, timeout=900)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("fillet_1 is Fillet1 in SolidWorks", r.stdout)
            self.assertIn("the rebuild matches the file", r.stdout)
            self.assertIn('radius: 4 mm, name: "Fillet1")', out.read_text(encoding="utf-8"))
            # the downloadable Da Ponte (no Python) does the same, to the byte
            from daponte import native

            try:
                exe = native.compiler()
            except (native.NativeUnavailable, native.NotCompiled):
                return
            env["DAPONTE_BACKENDS"] = os.environ.get("DAPONTE_BACKENDS", "cad")  # native.py sets it as it is imported
            out2 = Path(d) / "native" / "block.dp"
            out2.parent.mkdir(); (Path(d) / "work").mkdir()
            n = subprocess.run([str(exe), "--import", str(part), str(native.STDLIB), "--out", str(out2), "--cad", str(native.cad_worker()),
                                "--work", str(Path(d) / "work"), "--runtime", str(Path(native.__file__).resolve().parent / "runtime")], env=env, capture_output=True,
                               text=True, timeout=900)
            self.assertEqual(n.returncode, 0, n.stdout + n.stderr)
            self.assertIn("fillet_1 is Fillet1 in SolidWorks", n.stdout)
            self.assertEqual(out2.read_text(encoding="utf-8").replace(str(out2.parent), "").replace("native", ""),
                             out.read_text(encoding="utf-8").replace(str(out.parent), ""))


if __name__ == "__main__":
    unittest.main()
