"""Real-gas turbojet cycle (roadmap item 127): the properties against air tables and against Cantera itself (where
it is installed), the burner's energy balance, and agreement with the two-gamma model where both are valid."""

import importlib.util
import unittest

from helpers import check_text, values, wrap

from daponte import realgas as R
from daponte import std_jet as J

class RealGas(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("cantera"), "Cantera is not installed (pip install cantera)")
    def test_the_properties_are_canteras(self):
        import cantera as ct

        g = ct.Solution("gri30.yaml")
        for comp in (R.AIR_Y, R.products(0.01), R.products(0.02)):
            for temp in (220.0, 600.0, 999.0, 1001.0, 1500.0):
                for pres in (30000.0, 101325.0, 1.5e6):
                    g.TPY = temp, pres, dict(comp)
                    mine = R._State(comp, temp, pres)
                    for name in ("enthalpy_mass", "entropy_mass", "cp_mass", "cv_mass", "mean_molecular_weight",
                                 "density_mass"):
                        with self.subTest(temp=temp, pres=pres, name=name):
                            want = getattr(g, name)
                            self.assertAlmostEqual(getattr(mine, name), want, delta=1e-12 * max(abs(want), 1.0))

    def test_air_properties_match_tables(self):
        # ideal-gas air, e.g. Cengel and Boles table A-2: cp 1.005 kJ/(kg K) at 300 K, 1.142 at 1000 K
        self.assertAlmostEqual(R.cp(R.AIR_Y, 300) / 1000, 1.005, delta=0.004)
        self.assertAlmostEqual(R.cp(R.AIR_Y, 1000) / 1000, 1.142, delta=0.006)
        self.assertAlmostEqual(R.gamma(R.AIR_Y, 300), 1.400, delta=0.002)
        self.assertLess(R.gamma(R.AIR_Y, 1000), 1.34)  # gamma falls as the gas heats

    def test_burner_energy_balance(self):
        e = J.TurbojetVal("t", 1.0, 8.0, 1200.0, 0.87, 0.9, 0.93, 0.98, 0.99, 0.95, 0.05, 43.1e6, "convergent", gas="real")
        r = J.run(e, 0.0, 0.0)
        f = r.fuel_flow
        t3 = r.stations["3"][0]
        lhs = (1 + f) * R.h(R.products(f), 1200.0)
        rhs = R.h(R.AIR_Y, t3) + f * 0.98 * 43.1e6
        self.assertAlmostEqual(lhs, rhs, delta=1e-6 * rhs)
        prod = dict(R.products(f))
        self.assertAlmostEqual(sum(prod.values()), 1.0, places=12)
        self.assertGreater(prod["H2O"], 0)

    def test_agrees_with_two_gamma(self):
        for mach, alt in ((0.0, 0.0), (0.8, 10000.0)):
            runs = {}
            for gas in ("two_gamma", "real"):
                e = J.TurbojetVal("t", 1.0, 8.0, 1200.0, 0.87, 0.9, 0.93, 0.98, 0.99, 0.95, 0.05, 43.1e6,
                                  "convergent", gas=gas)
                runs[gas] = J.run(e, mach, alt)
            a, b = runs["two_gamma"], runs["real"]
            self.assertAlmostEqual(b.thrust, a.thrust, delta=0.03 * a.thrust)
            self.assertAlmostEqual(b.stations["3"][0], a.stations["3"][0], delta=5)  # cold section: nearly the same
            self.assertTrue(0.8 * a.fuel_flow < b.fuel_flow < a.fuel_flow)  # sensible enthalpies need less fuel
            self.assertIn("real gas", b.report())

    def test_language(self):
        v = values(wrap("""    import std.jet as jet;
    export const e = jet.turbojet(name: "rc", mass_flow: 0.25 [kg/s], pressure_ratio: 3.5, turbine_inlet: 1100 K,
                                  eta_compressor: 0.75, eta_turbine: 0.8, gas: "real");
    export const thrust = jet.run(e, mach: 0, altitude: 0 m).thrust;"""))
        self.assertTrue(100 < v["thrust"].n < 150)
        self.assertIn("TYPE_MISMATCH", check_text(wrap("""    import std.jet as jet;
    const e = jet.turbojet(name: "x", mass_flow: 1 [kg/s], pressure_ratio: 4, turbine_inlet: 1100 K, gas: "steam");""")).diags.codes())


if __name__ == "__main__":
    unittest.main()
