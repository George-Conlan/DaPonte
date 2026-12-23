"""Turbomachinery meanline design (roadmap item 97): velocity triangles against hand calculations, blade-row
checks that catch stalling designs, centrifugal compressors with slip, and stages feeding the turbojet cycle."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

AXIAL = ('jet.axial(kind: "compressor", rpm: 12000 rpm, mean_radius: 250 mm, axial_velocity: 150 [m/s], '
         'loading: 0.3, reaction: 0.5, inlet_temp: 288.15 K, efficiency: 0.9, stages: {n})')


def model(body: str) -> str:
    return wrap("    import std.jet as jet;\n    " + body)


class Turbo(unittest.TestCase):
    def test_velocity_triangles_by_hand(self):
        v = values(model("export const s = " + AXIAL.format(n=1) + ";\n    export const pr = s.pressure_ratio;\n"
                         "    export const rise = s.temperature_rise;\n    export const u = s.blade_speed;"))
        u = 12000 * 2 * math.pi / 60 * 0.25
        self.assertAlmostEqual(v["u"].n, u, places=9)
        dt = 0.3 * u * u / 1005
        self.assertAlmostEqual(v["rise"].n, dt, places=9)
        self.assertAlmostEqual(v["pr"].n, (1 + 0.9 * dt / 288.15) ** 3.5, places=9)
        # 50% reaction: symmetric triangles, alpha_in = -beta_out
        an = v["s"].stage.angles()
        self.assertAlmostEqual(an["alpha_in"], -an["beta_out"], places=9)
        self.assertAlmostEqual(math.tan(math.radians(an["alpha_out"])) - math.tan(math.radians(an["alpha_in"])),
                               0.3 * u / 150, places=9)  # Euler: swirl change = psi U / Ca

    def test_stages_compound(self):
        v = values(model("export const one = " + AXIAL.format(n=1) + ".pressure_ratio;\n"
                         "    export const five = " + AXIAL.format(n=5) + ".pressure_ratio;"))
        # each later stage starts hotter, so five stages give less than the first stage's ratio to the fifth power
        self.assertLess(v["five"].n, v["one"].n ** 5)
        self.assertGreater(v["five"].n, v["one"].n ** 4)

    def test_checks_catch_a_stalling_rotor(self):
        heavy = AXIAL.format(n=1).replace("loading: 0.3", "loading: 0.5")
        v = values(model(f"export const fine = jet.stage_check({AXIAL.format(n=1)});\n"
                         f"    export const stall = jet.stage_check({heavy});"))
        self.assertEqual(v["fine"].status, "pass", v["fine"].message)
        self.assertEqual(v["stall"].status, "fail")
        self.assertIn("de Haller", v["stall"].message)

    def test_centrifugal_slip(self):
        v = values(model('export const c = jet.centrifugal(rpm: 100000 rpm, diameter: 80 mm, blades: 12, '
                         'inlet_temp: 288.15 K, efficiency: 0.75);\n    export const pr = c.pressure_ratio;'))
        u = 100000 * 2 * math.pi / 60 * 0.04
        work = 1.04 * (1 - 0.63 * math.pi / 12) * u * u
        self.assertAlmostEqual(v["pr"].n, (1 + 0.75 * work / (1005 * 288.15)) ** 3.5, places=9)

    def test_compressor_drives_the_cycle_and_turbine_is_matched(self):
        v = values(model('''export const comp = jet.centrifugal(rpm: 100000 rpm, diameter: 80 mm, blades: 12,
                                     inlet_temp: 288.15 K, efficiency: 0.75);
    export const engine = jet.turbojet(name: "rc", mass_flow: 0.25 [kg/s], compressor: comp, turbine_inlet: 1100 K,
                                       eta_turbine: 0.8);
    export const r = jet.run(engine, mach: 0, altitude: 0 m);
    export const small = jet.turbine_check(r, jet.axial(kind: "turbine", rpm: 100000 rpm, mean_radius: 28 mm,
        axial_velocity: 200 [m/s], loading: 1.2, reaction: 0.4, inlet_temp: 1100 K, efficiency: 0.8));
    export const enough = jet.turbine_check(r, jet.axial(kind: "turbine", rpm: 100000 rpm, mean_radius: 32 mm,
        axial_velocity: 200 [m/s], loading: 1.6, reaction: 0.4, inlet_temp: 1100 K, efficiency: 0.8));'''))
        e = v["engine"]
        self.assertAlmostEqual(e.pr, v["comp"].stage.pressure_ratio(), places=9)
        self.assertGreater(v["r"].thrust, 50)
        self.assertEqual(v["small"].status, "fail", v["small"].message)
        self.assertIn("compressor needs", v["small"].message)
        self.assertEqual(v["enough"].status, "pass", v["enough"].message)

    def test_blade_angles_by_free_vortex(self):
        v = values(model("export const s = " + AXIAL.format(n=1).replace("reaction: 0.5", "reaction: 0.6") + ";\n"
                         "    export const mean = [s.rotor_inlet, s.rotor_outlet, s.vane_inlet, s.vane_outlet];\n"
                         "    export const hub = jet.angles(s, radius: 200 mm);\n"
                         "    export const hub_in = hub.rotor_inlet;\n    export const hub_out = hub.rotor_outlet;\n"
                         "    export const hub_vane = hub.vane_inlet;\n    export const hub_r = hub.reaction;"))
        u, ca, psi, rx = 12000 * 2 * math.pi / 60 * 0.25, 150.0, 0.3, 0.6
        c1, c2 = u * (1 - rx - psi / 2), u * (1 - rx + psi / 2)  # swirl entering and leaving the rotor
        want = [math.atan2(c1 - u, ca), math.atan2(c2 - u, ca), math.atan2(c2, ca), math.atan2(c1, ca)]
        for got, w in zip(v["mean"], want):
            self.assertAlmostEqual(got.n, w, places=12)
        # free vortex: swirl times radius stays, blade speed goes with radius, the axial velocity is the same
        k = 0.25 / 0.2
        self.assertAlmostEqual(v["hub_in"].n, math.atan2(c1 * k - u / k, ca), places=12)
        self.assertAlmostEqual(v["hub_out"].n, math.atan2(c2 * k - u / k, ca), places=12)
        self.assertAlmostEqual(v["hub_vane"].n, math.atan2(c2 * k, ca), places=12)
        self.assertAlmostEqual(v["hub_r"].n, 1 - (1 - rx) * k * k, places=12)  # the textbook free-vortex reaction
        self.assertNotIn("negative", str(v["hub"].daponte_fmt()))
        low = values(model("const s = " + AXIAL.format(n=1).replace("reaction: 0.5", "reaction: 0.2") + ";\n"
                           "    export const hub = jet.angles(s, radius: 150 mm);"))
        self.assertIn("the reaction is negative here", low["hub"].daponte_fmt())

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(model("const s = " + AXIAL.format(n=1).replace('"compressor"', '"fan"') + ";")))
        self.assertIn("TYPE_MISMATCH", codes(model(
            'const e = jet.turbojet(name: "x", mass_flow: 1 [kg/s], turbine_inlet: 1100 K);')))
        r = check_text(model("const s = " + AXIAL.format(n=1).replace("loading: 0.3", "loading: -0.2") + ";"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["JET_INVALID"])
        r = check_text(model('const c = jet.centrifugal(rpm: 90000 rpm, diameter: 110 mm, blades: 12, inlet_temp: 288 K);\n'
                             '    export const a = jet.angles(c, radius: 30 mm);'))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["JET_INVALID"])


if __name__ == "__main__":
    unittest.main()
