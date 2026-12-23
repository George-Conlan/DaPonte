"""std.elastic (roadmap item 178i): linear static stress written in Da Ponte, a std.solid mesh solved by CalculiX
through std.tool, agrees with beam theory on a cantilever, and names a face it does not know."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src on the path)

from daponte import clibs
from daponte.driver import check_file, evaluate
from daponte.std_tool import found

HAVE = importlib.util.find_spec("gmsh") is not None and found("ccx", linux=True)

SOURCE = """module beam {
    import std.solid as solid;
    import std.elastic as elastic;

    const bar = solid.translate(solid.box(size: [100 mm, 10 mm, 10 mm]), x: 50 mm);
    export const bent = elastic.static(bar, mesh: 4 mm, modulus: 200 GPa, poisson: 0.3, fixed: "x_min", loaded: "x_max",
                                       force: [0 N, 0 N, -100 N]);
}
"""


def run(src: str):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "beam.dp"
        path.write_text(src, encoding="utf-8")
        r = check_file(path)
        if not r.ok:
            raise AssertionError([d.render() for d in r.diags])
        out = evaluate(r)
        return r, {s.name: v for s, v in out.values}


@unittest.skipUnless(HAVE, "needs Gmsh (pip install gmsh) and CalculiX (ccx, in WSL on Windows)")
class Elastic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        clibs.setup_gmsh()

    def test_a_cantilever_bends_as_beam_theory_says(self):
        r, got = run(SOURCE)
        self.assertFalse(r.diags.has_errors, [d.render() for d in r.diags])
        bent = got["bent"].fields
        # F L^3 / (3 E I), with I = 10^4 / 12 mm^4: 0.2 mm, and a little more for shear (Timoshenko: 0.2016 mm)
        tip = -bent["load_displacement"][2].n * 1000
        self.assertGreater(tip, 0.2 * 0.98)
        self.assertLess(tip, 0.2016 * 1.02)
        # M c / I at the root is 60 MPa at the surface; integration points sit inside it
        stress = bent["max_stress"].n / 1e6
        self.assertGreater(stress, 45)
        self.assertLess(stress, 75)
        self.assertGreater(bent["elements"].n, 100)

    def test_an_unknown_face_is_named(self):
        r, _ = run(SOURCE.replace('loaded: "x_max"', 'loaded: "end"'))
        self.assertIn("FEA_SELECTION_INVALID", r.diags.codes())


if __name__ == "__main__":
    unittest.main()
