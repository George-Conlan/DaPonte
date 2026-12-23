"""std.cfd (roadmap item 91): steady external flow around CAD parts through OpenFOAM, with forces, coefficients,
y+, iteration drift and mesh refinement reported. The quick test runs whenever OpenFOAM is present; the cube
validation against published drag runs with DAPONTE_SLOW_TESTS=1 (about a minute)."""

import math
import os
import unittest

from helpers import check_text, values, wrap, needs_cad

from daponte import std_cad, std_cfd

OK, WHY = std_cfd.available()
SLOW = os.environ.get("DAPONTE_SLOW_TESTS") == "1"


def model(call: str, shape: str = "cad.box(size: [50 mm, 50 mm, 50 mm])") -> str:
    return wrap(f"""export @cad module parts {{
    import std.cad as cad;
    export const body = {shape};
}}
export @test module aero {{
    import std.cfd as cfd;
    export const flow = {call};
}}""")


class Inputs(unittest.TestCase):
    @needs_cad
    def test_fluid_and_area_are_checked(self):
        self.assertEqual(check_text(model('cfd.external(part: parts.body, speed: 20 [m/s], fluid: "honey", mesh: 5 mm)'))
                         .diags.codes(), ["TYPE_MISMATCH"])
        self.assertEqual(check_text(model("cfd.external(part: parts.body, speed: 20 [m/s], mesh: 5 mm, area: 3 mm)"))
                         .diags.codes(), ["TYPE_MISMATCH"])

    @unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
    def test_frontal_area_is_the_silhouette(self):
        import cadquery as cq

        from daponte.std_cad import PartVal
        verts, tris = std_cfd._tessellate(PartVal(cq.Workplane().sphere(25)), 0.05)
        self.assertAlmostEqual(std_cfd.frontal_area(verts, tris), math.pi * 0.025 ** 2, delta=0.01 * math.pi * 0.025 ** 2)


@unittest.skipUnless(OK, WHY)
class Flow(unittest.TestCase):
    def test_quick_run_reports_what_it_knows(self):
        v = values(model("cfd.external(part: parts.body, speed: 20 [m/s], mesh: 6 mm, levels: 1, iterations: 60)"))
        f = v["aero.flow"]
        self.assertAlmostEqual(f.area, 0.0025, places=9)
        self.assertGreater(f.daponte_member("drag").n, 0)
        self.assertFalse(f.converged)
        self.assertIn("one mesh only", f.report())
        self.assertGreater(f.fine.yplus[2], 0)  # y+ is read back and reported
        self.assertIn("Re 6.6e+04", f.report())

    @unittest.skipUnless(SLOW, "set DAPONTE_SLOW_TESTS=1 for the cube validation (about a minute)")
    def test_cube_drag_against_published_value(self):
        v = values(model("cfd.external(part: parts.body, speed: 20 [m/s], mesh: 3 mm, levels: 2, iterations: 600, "
                         "tolerance: 0.15)"))
        cd = v["aero.flow"].fine.cd
        self.assertAlmostEqual(cd, 1.05, delta=0.15 * 1.05)  # face-on cube, Re ~ 7e4 (Hoerner, Fluid-Dynamic Drag)


if __name__ == "__main__":
    unittest.main()
