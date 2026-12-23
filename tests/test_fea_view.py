"""The FEA heat map (`daponte view` on a study), the end-band selector ("+x 15 mm"), reciprocal units ([1/K]) and a
syntax error in an imported file reported, not crashed on."""

import unittest
from pathlib import Path
import tempfile

from helpers import check_text

from daponte import fea_view
from daponte import std_fea as F


class _Level:
    def __init__(self):
        self.extra = {"stress": 2.0, "disp": 0.1}


class _Study:
    """One tetrahedron fixed at its base, with a stress and a displacement at each node."""

    kind, material, converged, yield_strength, location = "static", "PETG", True, 50e6, (0.0, 0.0, 0.0)
    fine = _Level()

    def __init__(self):
        mesh = {"nodes": {1: (0.0, 0.0, 0.0), 2: (10.0, 0.0, 0.0), 3: (0.0, 10.0, 0.0), 4: (0.0, 0.0, 10.0)},
                "tets": [(1, 2, 3, 4)]}
        ids = {1: 1, 2: 2, 3: 3, 4: 4}
        self.field_data = (None, mesh, ids, {4: (0.0, 0.0, -0.1)}, {1: 2.0}, {})

    def report(self):
        return "static FEA"


class HeatMap(unittest.TestCase):
    def test_the_page(self):
        d = fea_view.data(_Study())
        self.assertEqual(sorted(d["fields"]), ["displacement", "stress", "utilisation"])
        self.assertEqual(d["elements"], 1)
        page = fea_view.html("bracket", _Study())
        self.assertIn("<title>bracket</title>", page)
        self.assertIn("of the peak stress", page)

    def test_a_study_with_no_field(self):
        s = _Study()
        s.field_data = None
        with self.assertRaises(ValueError):
            fea_view.data(s)


class EndBands(unittest.TestCase):
    def mesh(self):
        nodes = {k: (float(x), 0.0, 0.0) for k, x in enumerate(range(0, 101, 10), 1)}
        nodes.update({100 + k: (p[0], 5.0, 0.0) for k, p in nodes.items()})
        faces = {1: {"tris": [(k, k + 1, 100 + k) for k in range(1, 11)], "bbox": (0, 0, 0, 100, 5, 0)}}
        return {"nodes": nodes, "faces": faces}

    def test_the_triangles_near_an_end(self):
        m = self.mesh()
        (key,) = F._select(None, m, "+x 15 mm")
        xs = {m["nodes"][n][0] for tri in m["faces"][key]["tris"] for n in tri}
        self.assertEqual(min(xs), 90.0)  # only triangles wholly within 15 mm of x = 100
        (key,) = F._select(None, m, "-x 10 mm")
        self.assertEqual(len(m["faces"][key]["tris"]), 1)

    def test_selectors(self):
        self.assertTrue(F.selector_ok("+x 15 mm", {}))
        self.assertTrue(F.selector_ok("bottom 2.5 mm", {}))
        self.assertFalse(F.selector_ok("+x fifteen", {}))
        self.assertFalse(F.selector_ok("+w 5 mm", {}))


class Units(unittest.TestCase):
    def test_reciprocal(self):
        r = check_text("module t { export const a = 60e-6 [1/K]; export const k = 0.2 [W/m/K]; }")
        self.assertTrue(r.ok, r.diags.codes())


class Loader(unittest.TestCase):
    def test_a_broken_import_used_twice(self):
        from daponte.driver import check_file

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "daponte.toml").write_text('[package]\nname = "p"\nversion = "0.1.0"\nedition = "robotics-1"\n'
                                                  'entry = "src/main.dp"\n')
            d = Path(tmp) / "src"
            d.mkdir()
            (d / "bad.dp").write_text("module bad { export const x = 1 [W/(m*K)]; }")
            (d / "a.dp").write_text("module a { import self.bad as b; }")
            (d / "main.dp").write_text("module main { import self.a as a; import self.bad as b; }")
            r = check_file(d / "main.dp")
            self.assertIn("SYNTAX_ERROR", r.diags.codes())


if __name__ == "__main__":
    unittest.main()
