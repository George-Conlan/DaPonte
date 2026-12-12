"""Gaps the glove found (roadmap item 135): counts read from domain values are Ints that compare with Int literals;
Resistance and Charge are quantity types."""

import unittest

from helpers import codes, values, wrap

TELEOP = """frame base;
export @mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -50 deg, upper: 50 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
}
export @teleop module glove {
    import std.teleop as tp;
    export const hand = tp.glove(name: "g", calibration: "c", channels: [
        tp.channel("yaw", raw: [100, 900], value: [-60 deg, 60 deg]),
        tp.channel("clutch", raw: [0, 1000], value: [0, 1])]);
    export const map = tp.retarget(glove: hand, robot: m.arm, clutch: "clutch", infeasible: "hold",
        joints: [tp.follow("shoulder", channel: "yaw", scale: 1, offset: 0 deg)]);
    export const run = tp.rehearse(map, frames: [[500, 1000], [900, 1000], [500, 1000]], rate: 50 Hz);
    export const one_held = run.held == 1;
    export const two_sent = run.sent == 2;
    export const doubled = run.sent * 2;
}"""


class IntMembers(unittest.TestCase):
    def test_counts_compare_and_compute_as_ints(self):
        v = values(wrap(TELEOP))
        self.assertTrue(v["glove.one_held"])
        self.assertTrue(v["glove.two_sent"])
        self.assertEqual(v["glove.doubled"].n, 4)
        self.assertIsInstance(v["glove.doubled"].n, int)


class ElectricalTypes(unittest.TestCase):
    def test_resistance_and_charge(self):
        v = values(wrap("fn current(v: Voltage, r: Resistance) -> Current = v / r;\n"
                        "fn hours(q: Charge, i: Current) -> Time = q / i;\n"
                        "export const i = current(3.3 V, 47 kohm);\n"
                        "export const t = hours(400 [mA*h], 50 mA);"))
        self.assertAlmostEqual(v["i"].n, 3.3 / 47000)
        self.assertAlmostEqual(v["t"].n, 8 * 3600)
        self.assertIn("TYPE_UNIT_MISMATCH", codes(wrap("export const r: Resistance = 3.3 V;")))


if __name__ == "__main__":
    unittest.main()
