"""Gas-turbine cycle (roadmap item 95): the turbojet model reproduces the ideal Brayton efficiency, gives a textbook
turbojet realistic thrust and fuel use, chokes its convergent nozzle at altitude, and rejects impossible engines."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import std_jet


def model(body: str, engine: str = "") -> str:
    engine = engine or ('jet.turbojet(name: "RC turbojet", mass_flow: 0.25 [kg/s], pressure_ratio: 3.5, '
                        'turbine_inlet: 1100 K, eta_compressor: 0.75, eta_turbine: 0.8)')
    return wrap(f"""    import std.jet as jet;
    export const engine = {engine};
    {body}""")


class Jet(unittest.TestCase):
    def test_ideal_brayton_efficiency(self):
        v = values(model("export const r = jet.run(engine, mach: 0, altitude: 0 m);\n"
                         "    export const eff = r.thermal_efficiency;",
                         'jet.turbojet(name: "ideal", mass_flow: 1 [kg/s], pressure_ratio: 10, turbine_inlet: 1400 K, '
                         'eta_compressor: 1, eta_turbine: 1, eta_intake: 1, eta_burner: 1, eta_mechanical: 1, '
                         'eta_nozzle: 1, burner_loss: 0, nozzle: "cd", ideal: true)'))
        self.assertAlmostEqual(v["eff"].n, 1 - 10 ** ((1 - 1.4) / 1.4), places=9)

    def test_static_thrust_by_hand(self):
        v = values(model("export const r = jet.run(engine, mach: 0, altitude: 0 m);\n"
                         "    export const thrust = r.thrust;\n    export const fuel = r.fuel_flow;"))
        # hand calculation, station by station, with the two-gamma constants
        t0, p0 = 288.15, 101325.0
        t03 = t0 * (1 + (3.5 ** (0.4 / 1.4) - 1) / 0.75)
        f = (1148 * 1100 - 1005 * t03) / (0.99 * 43.1e6 - 1148 * 1100)
        t05 = 1100 - 1005 * (t03 - t0) / (0.99 * (1 + f) * 1148)
        p05 = 3.5 * p0 * 0.96 * (1 - (1100 - t05) / (0.8 * 1100)) ** 4
        self.assertLess(p05 / p0, (7 / 6) ** 4)  # below the critical ratio: the convergent nozzle is not choked
        vj = math.sqrt(2 * 1148 * 0.95 * t05 * (1 - (p0 / p05) ** 0.25))
        self.assertAlmostEqual(v["thrust"].n, 0.25 * (1 + f) * vj, places=6)
        self.assertAlmostEqual(v["fuel"].n, 0.25 * f, places=9)
        self.assertGreater(v["thrust"].n, 100)  # a model-turbojet class engine: 100-ish newtons

    def test_cruise_chokes_and_stays_realistic(self):
        v = values(model("export const r = jet.run(engine, mach: 0.8, altitude: 10 km);",
                         'jet.turbojet(name: "textbook", mass_flow: 1 [kg/s], pressure_ratio: 8, turbine_inlet: 1200 K, '
                         'eta_compressor: 0.87, eta_turbine: 0.9, eta_intake: 0.93, eta_burner: 0.98, burner_loss: 0.05)'))
        r = v["r"]
        self.assertTrue(r.choked)
        self.assertTrue(0.10 < r.sfc * 3600 < 0.16, r.report())  # a pure turbojet: 1.0-1.6 lb/(lbf h)
        self.assertTrue(0 < r.propulsive < 1 and 0 < r.thermal < 0.5, r.report())
        self.assertIn("choked", r.report())
        t0, p0 = std_jet.isa(10000)
        self.assertAlmostEqual(t0, 223.15, places=2)
        self.assertAlmostEqual(p0, 26436, delta=30)

    def test_more_fire_more_thrust(self):
        v = values(model("export const cool = jet.run(engine, mach: 0, altitude: 0 m).thrust;\n"
                         "    export const hot = jet.run(jet.turbojet(name: \"hot\", mass_flow: 0.25 [kg/s], "
                         "pressure_ratio: 3.5, turbine_inlet: 1250 K, eta_compressor: 0.75, eta_turbine: 0.8), "
                         "mach: 0, altitude: 0 m).thrust;"))
        self.assertGreater(v["hot"].n, v["cool"].n)

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(model("", 'jet.turbojet(name: "x", mass_flow: 1 kg, pressure_ratio: 4, '
                                                       'turbine_inlet: 1100 K)')))
        self.assertIn("TYPE_MISMATCH", codes(model("", 'jet.turbojet(name: "x", mass_flow: 1 [kg/s], pressure_ratio: 4, '
                                                       'turbine_inlet: 1100 K, nozzle: "round")')))
        self.assertIn("TYPE_MISMATCH", codes(model("export const r = jet.run(3, mach: 0, altitude: 0 m);")))
        # a compressor too poor for its turbine: the engine cannot run itself
        weak = ('jet.turbojet(name: "weak", mass_flow: 1 [kg/s], pressure_ratio: 12, turbine_inlet: 900 K, '
                'eta_compressor: 0.6, eta_turbine: 0.6)')
        r = check_text(model("export const r = jet.run(engine, mach: 0, altitude: 0 m);", weak))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["JET_INVALID"])


if __name__ == "__main__":
    unittest.main()
