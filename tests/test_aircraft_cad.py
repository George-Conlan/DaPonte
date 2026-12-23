"""Aircraft geometry into CAD (roadmap item 108b): lofted wings with the right volume and extents, fins, a
fuselage of revolution, body drag by Raymer's method, and parts that take materials and mass."""

import math
import unittest

from helpers import values, wrap

from daponte import std_cad

OK = std_cad.available()


@unittest.skipUnless(OK, "CadQuery is not installed")
class Geometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(wrap("""export module air {
    import std.aircraft as ac;
    export const wing = ac.surface(name: "wing", airfoil: ac.naca("0012"), span: 4 m, root_chord: 0.5 m,
                                   tip_chord: 0.5 m, at: [0 m, 0 m, 0 m]);
    export const fin = ac.surface(name: "fin", airfoil: ac.naca("0010"), span: 1.2 m, root_chord: 0.9 m,
                                  tip_chord: 0.5 m, sweep: 30 deg, at: [5 m, 0 m, 0 m], vertical: true);
    export const body = ac.fuselage(name: "body", length: 7 m, diameter: 1.1 m, at: [-1.5 m, 0 m, 0 m]);
    export const wing_part = ac.part(wing);
    export const fin_part = ac.part(fin);
    export const body_part = ac.part(body);
    export const plane = ac.aircraft(name: "p", surfaces: [wing], mass: 500 kg, cg: [0.12 m, 0 m, 0 m],
                                     bodies: [body]);
    export const clean = ac.aircraft(name: "p", surfaces: [wing], mass: 500 kg, cg: [0.12 m, 0 m, 0 m]);
    export const with_body = ac.aero(plane, alpha: 3 deg, speed: 40 [m/s]);
    export const bare = ac.aero(clean, alpha: 3 deg, speed: 40 [m/s]);
}
export @cad module parts {
    import std.material as mat;
    export const wing = mat.assign(air.wing_part, mat.named("6061-t6"));
    export const mass = mat.mass(wing);
}"""))

    def test_wing_volume_and_extent(self):
        part = self.v["air.wing_part"]
        # a NACA 4-digit section's area is close to 0.685 t c^2
        self.assertAlmostEqual(part.volume_m3(), 0.6851 * 0.12 * 0.5 ** 2 * 4, delta=0.02 * 0.0822)
        x, y, z = part.bbox_mm()
        self.assertAlmostEqual(y, 4000, delta=1)
        self.assertAlmostEqual(x, 500, delta=1)
        self.assertAlmostEqual(z, 60, delta=1.5)  # 12% of the chord
        self.assertAlmostEqual(self.v["parts.mass"].n, part.volume_m3() * 2700, delta=0.03 * part.volume_m3() * 2700)

    def test_fin_stands_up(self):
        x, y, z = self.v["air.fin_part"].bbox_mm()
        self.assertAlmostEqual(z, 1200, delta=1)
        self.assertAlmostEqual(x, 1200 * math.tan(math.radians(30)) + 500, delta=2)
        self.assertAlmostEqual(y, 90, delta=1.5)  # 10% of the 0.9 m root chord

    def test_fuselage_and_its_drag(self):
        x, y, z = self.v["air.body_part"].bbox_mm()
        self.assertAlmostEqual(x, 7000, delta=1)
        self.assertAlmostEqual(y, 1100, delta=1)
        f = self.v["air.body"].f
        self.assertAlmostEqual(f.form_factor(), 1 + 60 / (7 / 1.1) ** 3 + (7 / 1.1) / 400, places=12)
        extra = self.v["air.with_body"].r["cd0"] - self.v["air.bare"].r["cd0"]
        self.assertAlmostEqual(extra, self.v["air.with_body"].body_cd, places=12)
        self.assertTrue(0.002 < extra < 0.05, extra)


if __name__ == "__main__":
    unittest.main()
