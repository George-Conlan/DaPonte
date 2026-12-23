"""Computer and electronics systems (roadmap item 125): trace impedance against the published 50-ohm geometry,
IPC-2221 current both ways, the decoupling network's impedance by hand at resonance, the fan operating point, and
air and junction temperatures by energy balance; then the single-board-computer reference."""

import math
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values, wrap

from daponte import electronics as E

ROOT = Path(__file__).resolve().parents[1]


class Board(unittest.TestCase):
    def test_microstrip(self):
        z, ee = E.microstrip(0.35e-3, 0.18e-3, 0.0, 4.3)
        self.assertAlmostEqual(z, 50.0, delta=1.0)  # w/h near 1.9 on FR-4 is the classic 50-ohm line
        self.assertTrue(1 < ee < 4.3)
        # wider is lower impedance; copper thickness lowers it a little too
        self.assertLess(E.microstrip(0.5e-3, 0.18e-3, 0.0, 4.3)[0], z)
        self.assertLess(E.microstrip(0.35e-3, 0.18e-3, 35e-6, 4.3)[0], z)
        self.assertAlmostEqual(E.critical_length(1e-9, 4.0), 1e-9 / (6 * 2 / 299_792_458.0), places=12)

    def test_ipc_2221_both_ways(self):
        w = E.width_for_current(3.0, 35e-6, 10, False)
        self.assertAlmostEqual(E.trace_current(w, 35e-6, 10, False), 3.0, places=9)
        self.assertGreater(E.width_for_current(3.0, 35e-6, 10, True), w)  # inner layers shed heat worse

    def test_capacitor_resonance(self):
        c = E.Capacitor(1e-6, 0.01, 0.5e-9)
        f0 = 1 / (2 * math.pi * math.sqrt(1e-6 * 0.5e-9))
        self.assertAlmostEqual(abs(c.z(f0)), 0.01, places=9)  # pure ESR at self-resonance

    def test_fan_and_air(self):
        q, dp = E.fan_operating_point([0, 0.002, 0.004, 0.006], [30, 22, 10, 0], 1e6)
        self.assertAlmostEqual(dp, 1e6 * q * q, places=9)
        self.assertTrue(0.002 < q < 0.004)
        self.assertAlmostEqual(E.air_rise(10, 0.005), 10 / (1.16 * 1007 * 0.005), places=12)

    def test_language_and_mistakes(self):
        v = values(wrap("""    import std.electronics as elx;
    export const t = elx.microstrip(width: 0.35 mm, height: 0.18 mm, thickness: 0 mm, permittivity: 4.3);
    export const z = t.impedance;
    export const bad = elx.length_match(t, lengths: [40 mm, 46 mm], skew: 10 ps);"""))
        self.assertAlmostEqual(v["z"].n, 50, delta=1)
        self.assertEqual(v["bad"].status, "fail")  # 6 mm is about 36 ps
        self.assertIn("TYPE_MISMATCH", codes(wrap("""    import std.electronics as elx;
    const c = elx.capacitor(c: 1 uF, esr: 10 mohm, esl: 1 uF);""")))
        r = check_text(wrap("""    import std.electronics as elx;
    const t = elx.microstrip(width: 10 mm, height: 0.1 mm, permittivity: 4.3);"""))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["ELECTRONICS_INVALID"])


class Reference(unittest.TestCase):
    def test_single_board_computer(self):
        v = values((ROOT / "examples" / "sbc_enclosure.dp").read_text(encoding="utf-8"))
        for k in ("board.ddr_impedance", "board.byte_lane"):
            self.assertEqual(v[k].status, "pass", v[k].message)
        self.assertTrue(v["board.core_rail"].ok, v["board.core_rail"].report())
        self.assertFalse(v["board.first_try"].ok)  # two bulk capacitors leave a resonance above target
        cool = v["enclosure.cooling"]
        self.assertTrue(cool.daponte_member("ok"), cool.report())
        # energy balance: the outlet air carries all the heat
        total = sum(c.power for c in cool.comps)
        self.assertAlmostEqual(cool.outlet - cool.inlet, total / (1.16 * 1007 * cool.q), places=9)


if __name__ == "__main__":
    unittest.main()
