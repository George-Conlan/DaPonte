"""Stability, control and performance (roadmap item 109): a neutral point that does not move with the CG, static
margin, trim to lift = weight with zero moment, the Lanchester phugoid, weathercock stability from the fin, and
Breguet and electric range by formula."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

PLANE = """    import std.aircraft as ac;
    export const wing = ac.surface(name: "wing", airfoil: ac.naca("2412"), span: 10 m, root_chord: 1.6 m,
                                   tip_chord: 1.0 m, dihedral: 3 deg, twist: -2 deg, incidence: 2 deg, at: [0 m, 0 m, 0 m],
                                   panels: 12, chordwise: 3);
    export const tail = ac.surface(name: "tail", airfoil: ac.naca("0012"), span: 3.4 m, root_chord: 0.9 m,
                                   tip_chord: 0.6 m, incidence: -1 deg, at: [5 m, 0 m, 0.3 m], panels: 8, chordwise: 2);
    export const fin = ac.surface(name: "fin", airfoil: ac.naca("0010"), span: 1.4 m, root_chord: 1.1 m,
                                  tip_chord: 0.6 m, sweep: 30 deg, at: [4.9 m, 0 m, 0 m], vertical: true, panels: 6,
                                  chordwise: 2);
    export const plane = ac.aircraft(name: "trainer", surfaces: [wing, tail, fin], mass: 900 kg, cg: [{cg} m, 0 m, 0 m]);
"""
INERTIA = "[1300 [kg*m^2], 1800 [kg*m^2], 2900 [kg*m^2]]"


def model(body: str, cg: str = "0.45") -> str:
    return wrap(PLANE.format(cg=cg) + "    " + body)


class Flight(unittest.TestCase):
    def test_neutral_point_and_margin(self):
        a = values(model(f"export const s = ac.stability(plane, speed: 55 [m/s], inertia: {INERTIA});"))["s"]
        b = values(model(f"export const s = ac.stability(plane, speed: 55 [m/s], inertia: {INERTIA});", "0.65"))["s"]
        self.assertAlmostEqual(a.np_, b.np_, delta=0.005)  # the neutral point is a property of the shape, not the CG
        c = a.ac.ref.mac
        self.assertAlmostEqual(a.sm, (a.np_ - 0.45) / c, places=12)
        self.assertAlmostEqual(a.sm - b.sm, 0.2 / c, delta=0.005)
        self.assertTrue(a.sm > 0 and a.stable, a.report())
        self.assertGreater(a.m["cn_beta"], 0)  # the fin weathercocks the nose into the wind
        # Lanchester's phugoid
        self.assertAlmostEqual(a.m["phugoid_hz"], math.sqrt(2) * 9.80665 / 55 / (2 * math.pi), places=12)
        far = values(model(f"export const s = ac.stability(plane, speed: 55 [m/s], inertia: {INERTIA});", "2.5"))["s"]
        self.assertFalse(far.stable)
        self.assertIn("UNSTABLE", far.report())

    def test_trim(self):
        v = values(model("export const t = ac.trim(plane, speed: 55 [m/s]);"))["t"]
        from daponte import flight
        r = flight.coeffs(v.ac, v.alpha, 0.0, flight._with_tail(v.ac, v.delta))
        rho = 1.225
        self.assertAlmostEqual(r["cl"] * 0.5 * rho * 55 ** 2 * v.ac.ref.area, 900 * 9.80665, delta=1.0)
        self.assertAlmostEqual(r["cm"], 0.0, delta=1e-7)

    def test_performance_by_formula(self):
        v = values(model("""export const elec = ac.performance(plane, cl_max: 1.5, power: 80 kW, battery: 40 kWh,
                                           prop_efficiency: 0.8, system_efficiency: 0.9);
    export const gas = ac.performance(plane, cl_max: 1.5, power: 80 kW, fuel: 100 kg, sfc: 0.08 [kg/kW/h])"""
                         + ";"))
        e, g = v["elec"], v["gas"]
        w = 900 * 9.80665
        self.assertAlmostEqual(e.v_stall, math.sqrt(2 * w / (1.225 * e.ac.ref.area * 1.5)), delta=0.01)
        self.assertAlmostEqual(e.range_, 40 * 3.6e6 * 0.9 * 0.8 * e.ld_max / w, places=6)
        sfc = 0.08 / 3.6e6
        self.assertAlmostEqual(g.range_, 0.8 / (sfc * 9.80665) * g.ld_max * math.log(w / (w - 100 * 9.80665)),
                               delta=1e-6 * g.range_)
        self.assertTrue(8 < e.ld_max < 25 and e.roc > 0, e.report())

    def test_cannot_trim_without_a_tail(self):
        r = check_text(wrap("""    import std.aircraft as ac;
    const wing = ac.surface(name: "wing", airfoil: ac.naca("2412"), span: 10 m, root_chord: 1.6 m, tip_chord: 1.0 m,
                            at: [0 m, 0 m, 0 m]);
    const flying = ac.aircraft(name: "w", surfaces: [wing], mass: 900 kg, cg: [0.4 m, 0 m, 0 m]);
    const t = ac.trim(flying, speed: 55 [m/s]);"""))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["AIRCRAFT_INVALID"])


if __name__ == "__main__":
    unittest.main()
