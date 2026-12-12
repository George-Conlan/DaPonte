"""2D magnetic FEA of motor sections (roadmap item 129): the slotless gap flux density against the magnetic-circuit
formula, torque against 1.5 p psi I from the FEA's own flux linkage, no saliency in a surface-magnet machine,
balanced phases, and an FEA-built motor through std.motor. Needs Gmsh."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

try:
    import gmsh  # noqa: F401
    OK = True
except ImportError:
    OK = False

from veyra import magnetics as M

SLOTTED = M.Machine(4, 24, 3, 0.06, 0.035, 0.012, 0.004, 0.001, 0.004, 0.85, 1.2, 1.05, 20, 0.05)


@unittest.skipUnless(OK, "Gmsh is not installed")
class Magnetics(unittest.TestCase):
    def test_slotless_gap_flux(self):
        m = M.Machine(4, 24, 3, 0.06, 0.035, 0.012, 0.004, 0.001, 0.004, 0.85, 1.2, 1.05, 20, 0.05, slotless=True)
        f = M.solve(m, 0.0, 0, 0, 0, 0.004)
        circuit = 1.2 * 0.004 / (0.004 + 1.05 * 0.001)  # Br hm / (hm + mu_r g), infinitely permeable iron
        self.assertAlmostEqual(M.gap_flux_density(f), circuit, delta=0.07 * circuit)  # leakage and curvature
        self.assertAlmostEqual(M.torque(m, f), 0.0, delta=1e-3)  # nothing to pull against: no slots, no current

    def test_torque_matches_flux_linkage(self):
        r = M.analyze(SLOTTED, 10.0, 6, 0.005)
        expect = 1.5 * SLOTTED.pole_pairs * r["psi"] * 10.0
        self.assertAlmostEqual(r["torque"], expect, delta=0.03 * expect)
        self.assertAlmostEqual(r["ld"], r["lq"], delta=0.05 * r["ld"])  # surface magnets: no saliency
        self.assertAlmostEqual(r["ke"], SLOTTED.pole_pairs * r["psi"], places=12)
        # balanced phases: b is a delayed by a third of an electrical period (their sum is not zero: triplen
        # harmonics of a non-sinusoidal flux linkage add up)
        shift = 2 * math.pi / (3 * SLOTTED.pole_pairs)
        psi_b = M.psi_abc(SLOTTED, M.solve(SLOTTED, 0.3, 0, 0, 0, 0.005))[1]
        psi_a = M.psi_abc(SLOTTED, M.solve(SLOTTED, 0.3 - shift, 0, 0, 0, 0.005))[0]
        self.assertAlmostEqual(psi_b, psi_a, delta=0.03 * r["psi"])

    def test_park_round_trip(self):
        i = M.currents(3.0, 4.0, 0.7)
        d, q = M.park(i, 0.7)
        self.assertAlmostEqual(d, 3.0, places=12)
        self.assertAlmostEqual(q, 4.0, places=12)

    def test_language(self):
        v = values(wrap("""    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 4, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,
                                   slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20,
                                   length: 50 mm);
    export const fea = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm);
    export const m = mot.from_fea(fea, name: "fea motor", resistance: 50 mohm, max_current: 15 A);
    export const peak = mot.envelope(m, dc_voltage: 48 V, max_speed: 3000 rpm).peak_torque;"""))
        r = v["fea"].r
        self.assertAlmostEqual(v["peak"].n, 1.5 * 4 * r["psi"] * 15, delta=0.02 * 1.5 * 4 * r["psi"] * 15)
        self.assertIn("2D magnetostatic FEA", v["fea"].report())
        bad = check_text(wrap("""    import std.motor as mot;
    const sec = mot.section(pole_pairs: 4, slots: 24, outer: 40 mm, bore: 35 mm, slot_depth: 12 mm,
                            slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20, length: 50 mm);"""))
        evaluate(bad)
        self.assertEqual(bad.diags.codes(), ["MOTOR_INVALID"])


if __name__ == "__main__":
    unittest.main()
