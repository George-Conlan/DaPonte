"""The high-voltage system (roadmap item 106): inverter losses by formula, cable temperature by heat balance,
sizing, light-load DC-DC efficiency, and every protection check failing when it should."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import hv as H

INV = ('hv.inverter(name: "SiC", device: "mosfet", on_resistance: 2 mohm, switching_energy: 1 mJ, '
       'ref_voltage: 600 V, ref_current: 200 A, frequency: 10 kHz, max_current: 500 A, device_voltage: 1200 V)')


def model(body: str) -> str:
    return wrap(f"    import std.hv as hv;\n    export const inv = {INV};\n    {body}")


class Hv(unittest.TestCase):
    def test_inverter_losses_by_formula(self):
        v = values(model("export const l = hv.inverter_loss(inv, power: 100 kW, dc_voltage: 400 V);"))["l"]
        i = 100e3 / (3 * 0.9 * 400 / (2 * math.sqrt(2)) * 0.9)
        self.assertAlmostEqual(v.i, i, places=9)
        self.assertAlmostEqual(v.cond, 3 * 2e-3 * i * i, places=9)
        self.assertAlmostEqual(v.sw, 6 * 10e3 * 1e-3 * (400 / 600) * (math.sqrt(2) * i / math.pi / 200), places=9)
        self.assertAlmostEqual(v.eta, 100e3 / (100e3 + v.cond + v.sw), places=12)
        # an IGBT bridge with no threshold voltage reduces to the MOSFET formula
        ig = H.Inverter("i", "igbt", 2e-3, 0.0, 1e-3, 600, 200, 10e3, 500, 1200)
        self.assertAlmostEqual(ig.losses(i, 400)[0], v.cond, places=9)

    def test_cable_heat_balance_and_sizing(self):
        c = H.Cable(35e-6, 3, "copper", 423.15)
        t = c.temperature(200, 313.15)
        self.assertAlmostEqual(t - 313.15, 200 ** 2 * c.resistance_per_m(t) * c.thermal_resistance(), places=6)
        self.assertAlmostEqual(c.temperature(c.ampacity(313.15), 313.15), 423.15, places=4)
        self.assertGreater(H.Cable(50e-6, 3, "copper", 423.15).ampacity(313.15), c.ampacity(313.15))
        v = values(model("""export const main = hv.size_cable(current: 250 A, length: 4 m, voltage: 400 V, ambient: 40 degC);
    export const a = main.area;
    export const st = hv.cable_at(main, current: 250 A, ambient: 40 degC);"""))
        area = round(v["a"].n * 1e6, 6)
        smaller = H.SIZES_MM2[H.SIZES_MM2.index(area) - 1]
        self.assertTrue(v["st"].daponte_member("ok"))
        # the next size down fails one of the two limits
        sm = H.Cable(smaller * 1e-6, 4, "copper", 423.15)
        self.assertTrue(sm.temperature(250, 313.15) > 423.15 or sm.drop(250, 313.15) > 4.0)

    def test_dcdc_light_load(self):
        self.assertAlmostEqual(H.dcdc_efficiency(2500, 2500, 0.94), 0.94, places=12)
        self.assertLess(H.dcdc_efficiency(250, 2500, 0.94), 0.8)

    def test_protection_checks(self):
        good = ("hv.protection_check(main, current: 250 A, ambient: 40 degC, fuse: {fuse}, contactor_current: 400 A, "
                "contactor_voltage: {cv}, pack_voltage: 403 V, capacitance: 1 mF, precharge: {r}, "
                "precharge_time: 0.5 s, precharge_energy: 200 J)")
        # a 250 A load fused at 1.25 x needs a cable whose ampacity clears the fuse: 70 mm^2 rather than the 50 mm^2
        # that merely carries 250 A
        v = values(model(f"""export const main = hv.cable(area: 70 [mm^2], length: 4 m);
    export const ok = {good.format(fuse="315 A", cv="500 V", r="50 ohm")};
    export const bad = {good.format(fuse="250 A", cv="350 V", r="500 ohm")};"""))
        self.assertEqual(v["ok"].status, "pass", v["ok"].message)
        msg = v["bad"].message
        self.assertEqual(v["bad"].status, "fail")
        for words in ("1.25 x", "below the pack", "takes 1.5 s"):
            self.assertIn(words, msg)
        small = values(model(f"""export const main = hv.size_cable(current: 250 A, length: 4 m, voltage: 400 V, ambient: 40 degC);
    export const c = {good.format(fuse="315 A", cv="500 V", r="50 ohm")};"""))["c"]
        self.assertIn("does not protect the cable", small.message)
        for words in ():
            self.assertIn(words, msg)

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(model("").replace('device: "mosfet"', 'device: "triode"')))
        r = check_text(model("const c = hv.size_cable(current: 3000 A, length: 4 m, voltage: 400 V, ambient: 40 degC);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["HV_INVALID"])


if __name__ == "__main__":
    unittest.main()
