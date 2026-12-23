"""Compressible nozzle flow (roadmap item 96): quasi-1D theory against textbook tables, and OpenFOAM's density-based
solver against that theory, including the normal-shock position. The CFD tests need OpenFOAM."""

import math
import os
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import nozzle, std_cfd

OK, WHY = std_cfd.available()
SLOW = os.environ.get("DAPONTE_SLOW_TESTS") == "1"


class Theory(unittest.TestCase):
    def test_tables(self):
        # Anderson, Modern Compressible Flow, appendix A (gamma 1.4)
        self.assertAlmostEqual(nozzle.area_ratio(2.0, 1.4), 1.6875, places=4)
        self.assertAlmostEqual(nozzle.mach_from_area(2.0, 1.4, True), 2.197, places=3)
        self.assertAlmostEqual(nozzle.mach_from_area(2.0, 1.4, False), 0.3059, places=4)
        m2, p0r = nozzle.shock(2.0, 1.4)
        self.assertAlmostEqual(m2, 0.5774, places=4)
        self.assertAlmostEqual(p0r, 0.7209, places=4)

    def test_regimes_follow_the_back_pressure(self):
        regimes = [nozzle.solve(1e5, 300, pb * 1e5, 1, 2).regime for pb in (0.98, 0.8, 0.3, 0.0935, 0.05)]
        self.assertEqual(regimes, ["subsonic", "shock in nozzle", "over-expanded", "design", "under-expanded"])
        # the shock moves downstream as the back pressure falls
        a = [nozzle.solve(1e5, 300, pb * 1e5, 1, 2).shock_area for pb in (0.9, 0.8, 0.7)]
        self.assertTrue(1 < a[0] < a[1] < a[2] < 2)

    def test_language(self):
        v = values(wrap("""    import std.jet as jet;
    export const n = jet.nozzle(throat_area: 1 [cm^2], exit_area: 2 [cm^2], supply: 1 bar, supply_temp: 300 K,
                                back: 0.75 bar);
    export const flow = n.mass_flow;
    export const shocked = match n.shock_area { some(a) => a > 1.2 [cm^2], none => false };"""))
        choked = 1e-4 * 1e5 / math.sqrt(287 * 300) * math.sqrt(1.4) * (2 / 2.4) ** 3
        self.assertAlmostEqual(v["flow"].n, choked, places=9)
        self.assertTrue(v["shocked"])
        self.assertIn("shock in nozzle", v["n"].report())
        self.assertIn("TYPE_MISMATCH", codes(wrap("""    import std.jet as jet;
    const n = jet.nozzle(throat_area: 1 cm, exit_area: 2 [cm^2], supply: 1 bar, supply_temp: 300 K, back: 0.5 bar);""")))
        r = check_text(wrap("""    import std.jet as jet;
    const n = jet.nozzle(throat_area: 2 [cm^2], exit_area: 1 [cm^2], supply: 1 bar, supply_temp: 300 K, back: 0.5 bar);"""))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["JET_INVALID"])


def cfd_model(back: str) -> str:
    return wrap(f"""    import std.cfd as cfd;
    export const run = cfd.nozzle(inlet: 40 mm, throat: 20 mm, exit: 40 mm, converging: 40 mm, diverging: 80 mm,
                                  supply: 1 bar, supply_temp: 300 K, back: {back});""").replace("module t {", "@test module t {")


@unittest.skipUnless(OK, WHY)
class Cfd(unittest.TestCase):
    def test_normal_shock_where_theory_puts_it(self):
        r = values(cfd_model("0.75 bar"))["run"]
        self.assertTrue(r.converged, r.report())
        self.assertEqual(r.flow.regime, "shock in nozzle")
        # within two cells (0.8 mm each) of the 1D position, and Mach within 0.08 of 1D away from the shock
        self.assertLess(abs(r.shock_at - r.theory_shock_at), 2 * r.cell, r.report())
        self.assertLess(r.mach_error(), 0.08, r.report())
        self.assertAlmostEqual(r.final.mach[-1], r.flow.exit_mach, delta=0.02)

    @unittest.skipUnless(SLOW, "set DAPONTE_SLOW_TESTS=1 for the supersonic-exit case (about a minute)")
    def test_supersonic_exit(self):
        r = values(cfd_model("0.2 bar"))["run"]
        self.assertIsNone(r.shock_at, r.report())
        self.assertAlmostEqual(r.final.mach[-1], nozzle.mach_from_area(2.0, 1.4, True), delta=0.05)


if __name__ == "__main__":
    unittest.main()
