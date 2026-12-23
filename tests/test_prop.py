"""Propulsion integration (roadmap item 111): blade-element momentum below Froude's ideal efficiency, a static
figure of merit below one, propellers matched to the airframe's trimmed drag, an electric motor's torque check,
and a jet's thrust against drag."""

import math
import unittest

from helpers import values, wrap

from daponte import prop as P

PROP = P.Propeller("p", 1.8, 0.25, 2, 1.5, 0.16, 0.08)
PLANE = """    import std.aircraft as ac;
    import std.motor as mot;
    export const wing = ac.surface(name: "wing", airfoil: ac.naca("2412"), span: 10 m, root_chord: 1.6 m,
                                   tip_chord: 1.0 m, twist: -2 deg, incidence: 2 deg, at: [0 m, 0 m, 0 m],
                                   panels: 12, chordwise: 3);
    export const tail = ac.surface(name: "tail", airfoil: ac.naca("0012"), span: 3.4 m, root_chord: 0.9 m,
                                   tip_chord: 0.6 m, incidence: -1 deg, at: [5 m, 0 m, 0.3 m], panels: 8, chordwise: 2);
    export const body = ac.fuselage(name: "body", length: 7 m, diameter: 1.1 m, at: [-1.5 m, 0 m, 0 m]);
    export const plane = ac.aircraft(name: "trainer", surfaces: [wing, tail], mass: 900 kg, cg: [0.45 m, 0 m, 0 m],
                                     bodies: [body]);
    export const prop = ac.propeller(name: "two-blade", diameter: 1.8 m, hub: 0.25 m, blades: 2, pitch: 1.5 m,
                                     chord_root: 160 mm, chord_tip: 80 mm);
"""


class Propeller(unittest.TestCase):
    def test_below_the_ideal(self):
        for v in (20, 40, 55):
            r = PROP.run(2500, v)
            self.assertGreater(r["thrust"], 0)
            self.assertLess(r["efficiency"], P.ideal_efficiency(r["thrust"], v, 1.8))
            self.assertAlmostEqual(r["ct"], r["thrust"] / (1.225 * (2500 / 60) ** 2 * 1.8 ** 4), places=12)
        s = PROP.run(2500, 0)
        fm = s["thrust"] ** 1.5 / (s["power"] * math.sqrt(2 * 1.225 * math.pi * 0.81))
        self.assertTrue(0.5 < fm < 1, fm)
        # past its zero-thrust advance ratio a fixed-pitch propeller windmills
        self.assertLess(PROP.run(2500, 75)["thrust"], 0)

    def test_matched_to_the_airframe(self):
        v = values(wrap(PLANE + """    export const m = ac.prop_match(plane, prop, speed: 55 [m/s], power_available: 80 kW);
    export const small = ac.prop_match(plane, prop, speed: 55 [m/s], power_available: 10 kW);
    export const motor = mot.pmsm(name: "m", pole_pairs: 10, flux: 0.12 Wb, ld: 0.3 mH, resistance: 20 mohm,
                                  max_current: 300 A);
    export const direct = ac.prop_match(plane, prop, speed: 55 [m/s], motor: motor, dc_voltage: 400 V);
    export const jet_ok = ac.thrust_check(plane, thrust: 2000 N, speed: 55 [m/s]);
    export const jet_low = ac.thrust_check(plane, thrust: 100 N, speed: 55 [m/s]);"""))
        m = v["m"]
        self.assertAlmostEqual(m.run["thrust"], m.drag, delta=0.01 * m.drag)
        self.assertTrue(m.daponte_member("ok"), m.report())
        self.assertFalse(v["small"].daponte_member("ok"))
        self.assertIn("only 10 kW", v["small"].report())
        self.assertIn(v["direct"].daponte_member("ok"), (True, False))
        self.assertEqual(v["jet_ok"].status, "pass")
        self.assertEqual(v["jet_low"].status, "fail")


if __name__ == "__main__":
    unittest.main()
