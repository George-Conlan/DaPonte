"""Battery packs (roadmap item 104): series-parallel sums, the power-current relation, cold sag, a drive-cycle
run with charge and heat bookkeeping, and pack heat into a cooling check through fea.thermal and fea.heat."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import battery as B
from daponte import std_fea

OK, WHY = std_fea.available()
CELL = ('bat.cell(name: "21700", chemistry: "nmc", capacity: 5 Ah, nominal: 3.65 V, resistance: 20 mohm, '
        'mass: 70 g, max_current: 20 A)')


def model(body: str) -> str:
    return wrap(f"""    import std.battery as bat;
    export const cell = {CELL};
    export const pack = bat.pack(cell, series: 96, parallel: 46, overhead: 1.4);
    {body}""")


class Battery(unittest.TestCase):
    def test_pack_sums(self):
        v = values(model("export const e = pack.energy;\n    export const r = pack.resistance;\n"
                         "    export const m = pack.mass;"))
        self.assertAlmostEqual(v["e"].n, 96 * 46 * 5 * 3600 * 3.65, places=3)
        self.assertAlmostEqual(v["r"].n, 0.020 * 96 / 46, places=12)
        self.assertAlmostEqual(v["m"].n, 96 * 46 * 0.070 * 1.4, places=9)

    def test_power_current_relation_and_cold_sag(self):
        v = values(model("export const warm = bat.load(pack, power: 100 kW, soc: 0.5);\n"
                         "    export const cold = bat.load(pack, power: 100 kW, soc: 0.5, temperature: 253.15 K);\n"
                         "    export const huge = bat.load(pack, power: 2000 kW, soc: 0.5);"))
        warm, cold = v["warm"], v["cold"]
        i = warm.i
        e, r = warm.p.ocv(0.5), warm.p.resistance()
        self.assertAlmostEqual((e - i * r) * i, 100e3, places=4)
        self.assertGreater(cold.daponte_member("sag").n, 2 * warm.daponte_member("sag").n)  # Arrhenius: much worse cold
        self.assertTrue(warm.ok)
        self.assertFalse(v["huge"].ok)
        self.assertIn("NOT deliverable", v["huge"].report())

    def test_drive_cycle_run(self):
        v = values(wrap(f"""    import std.battery as bat;
    import std.vehicle as veh;
    export const pack = bat.pack({CELL}, series: 96, parallel: 46, overhead: 1.4);
    export const car = veh.vehicle(name: "ev", mass: 2000 kg, wheelbase: 2.9 m, cg_height: 0.5 m, front_share: 0.5,
                                   track: 1.6 m, drag_area: 0.6 [m^2], rolling: 0.01, tyre: veh.tyre(), drive: "rear",
                                   power: 200 kW);
    export const cruise = veh.cycle(name: "cruise", times: [0 s, 3600 s], speeds: [100 [km/h], 100 [km/h]]);
    export const d = veh.drive(car, cruise, kind: "electric");
    export const trip = bat.run(pack, d, soc: 0.9);"""))
        run = v["trip"].r
        pack = v["pack"].p
        drawn = v["d"].r.source
        # charge used x voltage is close to the energy drawn (plus the heat lost inside)
        used = (0.9 - run.soc_end) * pack.capacity
        self.assertAlmostEqual(run.energy_out, drawn - drawn / 3601, delta=0.01 * drawn)  # last sample not stepped
        # energy balance: charge used at the mean open-circuit voltage = delivered + heat lost inside
        mid = pack.ocv((0.9 + run.soc_end) / 2)
        self.assertAlmostEqual(used * mid, run.energy_out + run.heat, delta=0.01 * drawn)
        self.assertTrue(0 < run.heat < 0.02 * drawn)
        self.assertGreater(run.peak_temp, 298.15)
        self.assertTrue(v["trip"].ok, v["trip"].report())

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(model("").replace("resistance: 20 mohm", "resistance: 20 V")))
        self.assertIn("TYPE_MISMATCH", codes(model("").replace('chemistry: "nmc"', 'chemistry: "lead"')))
        r = check_text(model("const x = bat.load(pack, power: 1 kW, soc: 1.5);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["BATTERY_INVALID"])


@unittest.skipUnless(OK, WHY)
class Cooling(unittest.TestCase):
    def test_uniform_heat_into_a_cooled_face(self):
        v = values(wrap("""export @cad module parts {
    import std.cad as cad;
    import std.material as mat;
    export const module_block = mat.assign(cad.box(size: [100 mm, 100 mm, 20 mm]), mat.named("6061-t6"));
}
export @test module check {
    import std.fea as fea;
    export const t = fea.thermal(part: parts.module_block, temperatures: [fea.temperature(on: "bottom", value: 25 degC)],
                                 loads: [fea.heat(power: 50 W)], mesh: 5 mm, levels: 2);
    export const hot = t.max_temperature;
}"""))
        q = 50 / (0.1 * 0.1 * 0.02)
        rise = q * 0.02 ** 2 / (2 * 167)  # slab heated throughout, one face held, the rest insulated
        self.assertAlmostEqual(v["check.hot"].n - 298.15, rise, delta=0.05 * rise, msg=v["check.t"].report())


if __name__ == "__main__":
    unittest.main()
