"""Combustion powertrains (roadmap item 107): an engine map from the cycle model with friction, the Willans line,
gears driving the vehicle, and drive-cycle fuel with gear choice and fuel cut."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import powertrain as P

ENGINE = '''eng.engine(name: "2.0 I4", bore: 86 mm, stroke: 86 mm, rod: 145 mm, reciprocating: 500 g,
        banks: [0 deg], spacing: 90 mm,
        cylinders: [eng.cylinder(1, bank: 0, pin: 0 deg), eng.cylinder(2, bank: 0, pin: 180 deg),
                    eng.cylinder(3, bank: 0, pin: 180 deg), eng.cylinder(4, bank: 0, pin: 0 deg)],
        firing_order: [1, 3, 4, 2])'''


def model(body: str) -> str:
    return wrap(f"""    import std.engine as eng;
    import std.vehicle as veh;
    export const motor = {ENGINE};
    export const map = veh.engine_map(motor, compression: 10.5, redline: 6500 rpm);
    export const box = veh.gearbox(ratios: [3.6, 2.1, 1.4, 1.0, 0.8], final: 3.9, wheel_radius: 0.31 m);
    export const pt = veh.powertrain(map, box);
    export const car = veh.vehicle(name: "sedan", mass: 1400 kg, wheelbase: 2.7 m, cg_height: 0.5 m, front_share: 0.6,
                                   track: 1.55 m, drag_area: 0.62 [m^2], rolling: 0.011, tyre: veh.tyre(),
                                   drive: "front", powertrain: pt);
    {body}""")


class Powertrain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(model('''export const go = veh.accelerate(car, to: 100 [km/h]);
    export const vmax = veh.top_speed(car);
    export const cruise = veh.cycle(name: "cruise", times: [0 s, 600 s], speeds: [90 [km/h], 90 [km/h]]);
    export const d = veh.drive(car, cruise, kind: "fuel", auxiliary: 0 W);
    export const town = veh.cycle(name: "town", times: [0 s, 10 s, 20 s, 30 s, 40 s],
                                  speeds: [0 [km/h], 50 [km/h], 50 [km/h], 0 [km/h], 0 [km/h]]);
    export const t = veh.drive(car, town, kind: "fuel", auxiliary: 0 W);'''))

    def test_map_is_cycle_torque_less_friction(self):
        m = self.v["map"].m
        for n, ti in zip(m.rpms, m.indicated):
            self.assertAlmostEqual(m.max_torque(n), ti - P.fmep(n) * m.displacement / (4 * math.pi), places=9)
        t, nt, p, np_ = m.peak()
        self.assertTrue(150 < t < 260, self.v["map"].report())  # a naturally aspirated 2.0 litre
        self.assertGreater(np_, nt)

    def test_willans_line(self):
        m = self.v["map"].m
        n = 2500.0
        w = n * 2 * math.pi / 60
        f0, f1 = m.fuel_rate(0, n), m.fuel_rate(100, n)
        self.assertAlmostEqual(f1 - f0, 100 * w / (m._interp(m.efficiency, n) * m.lhv), places=12)
        self.assertAlmostEqual(f0, m.friction(n) * w / (m._interp(m.efficiency, n) * m.lhv), places=12)

    def test_gears_drive_the_car(self):
        v = self.v
        self.assertTrue(6 < v["go"].t < 14, v["go"].report())
        car = v["car"].v
        vmax = v["vmax"].n
        f, gear = car.powertrain.wheel_force(vmax)
        self.assertAlmostEqual(f, car.road_load(vmax), delta=0.01 * f)
        self.assertGreater(vmax * 3.6, 170)

    def test_drive_cycle_fuel(self):
        v = self.v
        d = v["d"].r
        car = v["car"].v
        s = 25.0
        force = car.road_load(s)
        k, n, tq = car.powertrain.cruise_gear(s, force)
        self.assertEqual(k, 4)  # top gear at a steady 90 km/h
        expect = car.powertrain.engine.fuel_rate(tq, n) * 601
        self.assertAlmostEqual(d.fuel_mass, expect, delta=1e-9 * expect)
        litres = d.fuel_mass / 0.745 / (d.distance / 1000) * 100
        self.assertTrue(3 < litres < 9, d.report())
        town = v["t"].r
        self.assertIn("fuel cut", town.notes)
        self.assertGreater(town.fuel_mass / town.distance, d.fuel_mass / d.distance)  # stop-go burns more per metre

    def test_mistakes(self):
        src = model("")
        self.assertIn("TYPE_MISMATCH", codes(src.replace("powertrain: pt);", "powertrain: pt, power: 100 kW);")))
        r = check_text(src.replace("ratios: [3.6, 2.1, 1.4, 1.0, 0.8]", "ratios: [0.8, 1.0, 3.6]"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["VEHICLE_INVALID"])


if __name__ == "__main__":
    unittest.main()
