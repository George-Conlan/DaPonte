"""Enclosure airflow (roadmap item 130): laminar flow between plates against the developed-flow drop plus Shah's
entrance correction, blockages raising the resistance, and the resistance feeding the fan model. Needs OpenFOAM."""

import unittest

from helpers import values, wrap

from daponte import cfd_enclosure as CE
from daponte import std_cfd

OK, WHY = std_cfd.available()


@unittest.skipUnless(OK, WHY)
class Enclosure(unittest.TestCase):
    def test_channel_against_theory(self):
        e = CE.Enclosure((0.4, 0.004, 0.01), (), 0.1 * 0.004 * 0.01, 0.001, 800, slip_sides=True)
        r = CE.run(e)
        mu = CE.NU * CE.RHO
        theory = 12 * mu * 0.4 * 0.1 / 0.01 ** 2 + 0.674 * 0.5 * CE.RHO * 0.1 ** 2
        self.assertTrue(r.converged, r.report())
        self.assertAlmostEqual(r.drop, theory, delta=0.05 * theory)

    def test_blocks_raise_resistance_and_feed_the_fan(self):
        v = values(wrap("""export @test module air {
    import std.cfd as cfd;
    export const empty = cfd.enclosure(size: [120 mm, 80 mm, 30 mm], flow: 2 [L/s], mesh: 4 mm, iterations: 300);
    export const board = cfd.enclosure(size: [120 mm, 80 mm, 30 mm], flow: 2 [L/s], mesh: 4 mm, iterations: 300,
        blocks: [cfd.block(center: [40 mm, 40 mm, 10 mm], size: [24 mm, 40 mm, 12 mm]),
                 cfd.block(center: [85 mm, 25 mm, 8 mm], size: [16 mm, 30 mm, 8 mm])]);
    export const k = board.resistance;
}
export module thermal {
    import std.electronics as elx;
    export const cool = elx.thermal(components: [elx.component(name: "SoC", power: 5 W, theta_ja: 9 [K/W],
                                                               max_junction: 105 degC)],
                                    fan_flows: [0 [L/s], 2 [L/s], 4 [L/s]], fan_pressures: [20 Pa, 12 Pa, 0 Pa],
                                    resistance: air.k, inlet: 35 degC);
}"""))
        empty, board = v["air.empty"].r, v["air.board"].r
        self.assertGreater(board.drop, empty.drop)
        self.assertAlmostEqual(v["air.k"].n, board.drop / 0.002 ** 2, delta=1e-9 * board.drop / 0.002 ** 2)
        self.assertGreater(v["thermal.cool"].q, 0.002)  # a weak system resistance lets the fan move more air


if __name__ == "__main__":
    unittest.main()
