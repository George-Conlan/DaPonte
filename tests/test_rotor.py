"""Rotordynamics (roadmap item 99): natural frequencies against closed forms, gyroscopic splitting into forward
and backward whirl, critical speeds and the separation-margin check."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap, needs_cad

from daponte import rotor as R

E, RHO = 205e9, 7870.0  # steel 1018 in the material table
RIGID = "1e13 [N/m]"


def model(body: str, shafts: str = "rot.shaft(length: 1000 mm, diameter: 50 mm)", discs: str = "",
          bearings: str = f"rot.bearing(at: 0 mm, stiffness: {RIGID}), rot.bearing(at: 1000 mm, stiffness: {RIGID})") -> str:
    return wrap(f"""export @cad module parts {{
    import std.material as mat;
    export const steel = mat.named("1018");
}}
export module m {{
    import std.rotor as rot;
    export const r = rot.rotor(name: "test", material: parts.steel, shafts: [{shafts}],
                               {f'discs: [{discs}],' if discs else ''} bearings: [{bearings}], elements: 20);
    {body}
}}""")


class Rotor(unittest.TestCase):
    @needs_cad
    def test_simply_supported_shaft(self):
        v = values(model("export const c = rot.campbell(r, max_speed: 30000 rpm);\n    export const f = c.first;"))
        area, inertia = math.pi / 4 * 0.05 ** 2, math.pi / 64 * 0.05 ** 4
        f1 = (math.pi / 1.0) ** 2 * math.sqrt(E * inertia / (RHO * area)) / (2 * math.pi)
        self.assertAlmostEqual(v["m.f"].n, f1, delta=1e-4 * f1)
        # without discs nothing splits: the critical speeds are the natural frequencies (1x)
        crit = [w.n / (2 * math.pi) for w in v["m.c"].daponte_member("criticals")]
        self.assertAlmostEqual(crit[0], f1, delta=1e-3 * f1)
        self.assertAlmostEqual(crit[1], 4 * f1, delta=4e-3 * f1)

    def test_jeffcott_rotor(self):
        rot = R.Rotor((R.Segment(0.5, 0.02), R.Segment(0.5, 0.02)), (R.Disc(0.5, 20, 0.1, 0.05),),
                      (R.Bearing(0, 1e13, 1e13), R.Bearing(1.0, 1e13, 1e13)), E, 1e-6)
        k = 48 * E * math.pi / 64 * 0.02 ** 4
        self.assertAlmostEqual(rot.modes(0, 1)[0][0], math.sqrt(k / 20) / (2 * math.pi), delta=2e-4 * math.sqrt(k / 20))

    def test_gyroscopics_split_forward_up_backward_down(self):
        rot = R.Rotor((R.Segment(0.3, 0.03), R.Segment(0.2, 0.03)), (R.Disc(0.5, 5, 0.05, 0.025),),
                      (R.Bearing(0, 1e13, 1e13), R.Bearing(0.3, 1e13, 1e13)), E, RHO)
        rest = rot.modes(0, 2)
        spun = rot.modes(1000, 2)
        self.assertAlmostEqual(rest[0][0], rest[1][0], places=6)
        self.assertEqual(spun[0][1], "backward")
        self.assertEqual(spun[1][1], "forward")
        self.assertLess(spun[0][0], rest[0][0])
        self.assertGreater(spun[1][0], rest[0][0])

    @needs_cad
    def test_critical_check(self):
        body = ("export const c = rot.campbell(r, max_speed: 30000 rpm);\n"
                "    export const bad = rot.critical_check(c, operating: [5000 rpm, 7000 rpm]);\n"
                "    export const good = rot.critical_check(c, operating: [10000 rpm, 15000 rpm], margin: 0.2);\n"
                "    export const short = rot.critical_check(c, operating: [20000 rpm, 29000 rpm]);")
        v = values(model(body))
        self.assertEqual(v["m.bad"].status, "fail")
        self.assertIn("critical speed", v["m.bad"].message)
        self.assertEqual(v["m.good"].status, "pass", v["m.good"].message)
        self.assertEqual(v["m.short"].status, "unknown")

    @needs_cad
    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(model("", bearings="rot.bearing(at: 0 mm, stiffness: 5 N)")))
        self.assertIn("TYPE_MISMATCH", codes(model("const c = rot.campbell(r, max_speed: 1000 rpm, orders: [1 mm]);")))
        r = check_text(model("", discs="rot.disc(at: 2000 mm, mass: 1 kg, polar: 0.01 [kg*m^2], "
                                       "diametral: 0.005 [kg*m^2])"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["ROTOR_INVALID"])


if __name__ == "__main__":
    unittest.main()
