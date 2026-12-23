"""Drive cycles and energy (roadmap item 102): steady cruising against road load by hand, regeneration on a
speed-up-and-stop trace, fuel use, range, CSV traces and a car too weak to follow its trace."""

import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values, wrap

CAR = ('veh.vehicle(name: "ev", mass: 1800 kg, wheelbase: 2.8 m, cg_height: 0.5 m, front_share: 0.5, '
       'track: 1.6 m, drag_area: {cda}, rolling: {crr}, tyre: veh.tyre(), drive: "rear", power: {p}, '
       'mass_factor: 1.0)')


def model(body: str, cda="0.6 [m^2]", crr="0.01", p="150 kW") -> str:
    return wrap(f"    import std.vehicle as veh;\n    export const car = {CAR.format(cda=cda, crr=crr, p=p)};\n    {body}")


class Cycles(unittest.TestCase):
    def test_steady_cruise_by_hand(self):
        v = values(model('''export const cruise = veh.cycle(name: "cruise", times: [0 s, 1000 s],
                                       speeds: [90 [km/h], 90 [km/h]]);
    export const d = veh.drive(car, cruise, kind: "electric", efficiency: 0.9, auxiliary: 500 W);
    export const per_km = d.energy_per_km;
    export const reach = veh.range(d, battery: 60 kWh);'''))
        s = 25.0
        load = 0.5 * 1.204 * 0.6 * s * s + 0.01 * 1800 * 9.80665
        # the 1 s resampling gives 1001 samples of 1 s each
        energy = 1001 * (load * s / 0.9 + 500)
        self.assertAlmostEqual(v["d"].r.source, energy, delta=1e-6 * energy)
        self.assertAlmostEqual(v["per_km"].n, energy / 25000, delta=1e-6 * energy / 25000)
        self.assertAlmostEqual(v["reach"].n, 60 * 3.6e6 / (energy / 25000), delta=1.0)

    def test_regeneration_returns_braking_energy(self):
        trace = ('veh.cycle(name: "hop", times: [0 s, 10 s, 20 s, 30 s], '
                 'speeds: [0 [km/h], 72 [km/h], 72 [km/h], 0 [km/h]])')
        none = values(model(f'export const d = veh.drive(car, {trace}, kind: "electric", regen: 0, auxiliary: 0 W);',
                            cda="0 [m^2]", crr="0"))["d"].r
        full = values(model(f'export const d = veh.drive(car, {trace}, kind: "electric", regen: 1, auxiliary: 0 W);',
                            cda="0 [m^2]", crr="0"))["d"].r
        ke = 0.5 * 1800 * 20.0 ** 2
        self.assertAlmostEqual(none.traction, ke, delta=0.06 * ke)  # 1 s differences of a 10 s ramp
        self.assertAlmostEqual(none.braking, none.traction, delta=1e-6 * ke)
        self.assertAlmostEqual(full.source, none.traction / 0.85 - 0.85 * none.braking, delta=1e-6 * ke)

    def test_fuel_and_tank_range(self):
        v = values(model('''export const cruise = veh.cycle(name: "cruise", times: [0 s, 1000 s],
                                       speeds: [90 [km/h], 90 [km/h]]);
    export const d = veh.drive(car, cruise, kind: "fuel", engine_efficiency: 0.25, auxiliary: 0 W);
    export const litres = d.fuel_volume;
    export const reach = veh.range(d, tank: 50 L);'''))
        s = 25.0
        load = 0.5 * 1.204 * 0.6 * s * s + 0.01 * 1800 * 9.80665
        fuel = 1001 * load * s / 0.25 / 43.4e6 / 745.0
        self.assertAlmostEqual(v["litres"].n, fuel, delta=1e-6 * fuel)
        self.assertAlmostEqual(v["reach"].n, 0.05 / (fuel / 25000), delta=1.0)
        self.assertIn("L/100 km", v["d"].r.report())

    def test_csv_trace_and_a_car_that_cannot_keep_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "sprint.csv").write_text("time,speed\n0,0\n5,100\n10,100\n15,0\n", encoding="utf-8")
            src = Path(tmp, "m.dp")
            src.write_text(model('''export const sprint = veh.cycle_file(name: "sprint", file: "sprint.csv",
                                                speed_unit: "km/h");
    export const d = veh.drive(car, sprint, kind: "electric");
    export const kept_up = d.followed;''', p="40 kW"), encoding="utf-8")
            from daponte.driver import check_file
            r = check_file(src)
            self.assertTrue(r.ok, r.diags.codes())
            ev = evaluate(r)
            vals = {s.qualified: v for s, v in ev.values}
        self.assertFalse(vals["kept_up"])  # 0-100 km/h in 5 s needs far more than 40 kW
        self.assertIn("could NOT follow", vals["d"].r.report())

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(model('const c = veh.cycle(name: "x", times: [0 s, 1 s], '
                                                   'speeds: [0 m, 1 m]);')))
        r = check_text(model('const c = veh.cycle(name: "x", times: [0 s, 0 s], speeds: [0 [m/s], 1 [m/s]]);'))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["VEHICLE_INVALID"])
        self.assertIn("TYPE_MISMATCH", codes(model('''const c = veh.cycle(name: "x", times: [0 s, 9 s],
                                                 speeds: [9 [m/s], 9 [m/s]]);
    const d = veh.drive(car, c, kind: "electric");
    const far = veh.range(d, battery: 60 kWh, tank: 40 L);''')))


if __name__ == "__main__":
    unittest.main()
