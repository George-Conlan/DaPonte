"""Aircraft structures (roadmap item 110): the V-n diagram by formula, wing shear and bending against elliptic
lift, and laminates: isotropy of a quasi-isotropic layup, Tsai-Wu at the ply strength, checks and plate buckling."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import composite as C

PLANE = """    import std.aircraft as ac;
    export const wing = ac.surface(name: "wing", airfoil: ac.naca("2412"), span: 10 m, root_chord: 1.3 m,
                                   tip_chord: 1.3 m, at: [0 m, 0 m, 0 m], panels: 20, chordwise: 3);
    export const plane = ac.aircraft(name: "w", surfaces: [wing], mass: 900 kg, cg: [0.33 m, 0 m, 0 m]);
"""


class Loads(unittest.TestCase):
    def test_vn_by_formula(self):
        v = values(wrap(PLANE + "    export const d = ac.vn(plane, cl_max: 1.5, cruise: 60 [m/s], dive: 85 [m/s]);"))["d"]
        d = v.d
        w, s, c = 900 * 9.80665, 13.0, 1.3
        vs = math.sqrt(2 * w / (1.225 * s * 1.5))
        self.assertAlmostEqual(d["v_stall"], vs, places=9)
        self.assertAlmostEqual(d["v_maneuver"], vs * math.sqrt(3.8), places=9)
        cla = None  # recompute alleviation from the stored factor
        dn = d["gust_c"][0] - 1
        mu_k = d["kg"]
        # with the same Kg, the dive gust (half the gust speed) scales with V: dn_d / dn_c = (7.62 x 85) / (15.24 x 60)
        self.assertAlmostEqual((d["gust_d"][0] - 1) / dn, 7.62 * 85 / (15.24 * 60), places=12)
        self.assertTrue(0 < mu_k < 0.88)
        self.assertEqual(d["design_pos"], max(3.8, d["gust_c"][0], d["gust_d"][0]))
        del cla

    def test_wing_root_loads(self):
        v = values(wrap(PLANE + "    export const l = ac.wing_loads(plane, load_factor: 3.8, speed: 60 [m/s]);"))["l"]
        half = 3.8 * 900 * 9.80665 / 2
        self.assertAlmostEqual(v.rows[0][1], half, delta=1e-6 * half)
        # an elliptic load puts the half-span's lift at 4 (b/2) / (3 pi) from the root; a rectangular wing's lift
        # sits a little further out
        elliptic = half * 4 * 5.0 / (3 * math.pi)
        self.assertTrue(elliptic < v.rows[0][2] < 1.12 * elliptic, (v.rows[0][2], elliptic))
        # shear and bending fall to zero toward the tip
        self.assertLess(v.rows[-1][1], 0.1 * half)


class Laminates(unittest.TestCase):
    def test_quasi_isotropic_and_tsai_wu(self):
        r = math.radians
        qi = C.Laminate(C.CARBON, tuple(r(a) for a in (0, 45, -45, 90, 90, -45, 45, 0)))
        ex, ey, gxy, nu = qi.engineering()
        self.assertAlmostEqual(ex, ey, delta=1e-9 * ex)
        self.assertAlmostEqual(gxy, ex / (2 * (1 + nu)), delta=1e-6 * ex)  # isotropic in plane
        import numpy as np
        ud = C.Laminate(C.CARBON, (0.0,) * 8)
        f, _, _ = ud.first_ply_failure(np.array([C.CARBON.xt * ud.thickness, 0, 0, 0, 0, 0]))
        self.assertAlmostEqual(f, 1.0, places=9)

    def test_language(self):
        v = values(wrap("""    import std.composite as comp;
    export const skin = comp.laminate(comp.carbon(), angles: [0 deg, 45 deg, -45 deg, 90 deg], symmetric: true);
    export const t = skin.thickness;
    export const light = comp.check(skin, nx: 100 [N/mm]);
    export const heavy = comp.check(skin, nx: 1000 [N/mm]);
    export const sigma = comp.buckling(stiffness: 70 GPa, poisson: 0.33, thickness: 2 mm, width: 100 mm);"""))
        self.assertAlmostEqual(v["t"].n, 8 * 0.125e-3, places=12)
        self.assertEqual(v["light"].status, "pass", v["light"].message)
        self.assertEqual(v["heavy"].status, "fail", v["heavy"].message)
        self.assertAlmostEqual(v["sigma"].n, 4 * math.pi ** 2 * 70e9 / (12 * (1 - 0.33 ** 2)) * (2 / 100) ** 2, places=3)
        r = check_text(wrap("""    import std.composite as comp;
    const skin = comp.laminate(comp.carbon(), angles: [0 deg]);
    const c = comp.check(skin);"""))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["COMPOSITE_INVALID"])


if __name__ == "__main__":
    unittest.main()
