"""Vehicle dynamics (roadmap item 101): straight-line performance against closed forms, load-sensitive tyres
giving understeer, bicycle-model handling and the quarter car."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import vehicle as V

CAR = ('veh.vehicle(name: "hatch", mass: 1500 kg, wheelbase: 2.7 m, cg_height: 0.5 m, front_share: {fs}, '
       'track: 1.55 m, drag_area: 0.65 [m^2], rolling: 0.012, tyre: veh.tyre(), drive: "rear", power: 110 kW)')


def model(body: str, fs: str = "0.55") -> str:
    return wrap(f"    import std.vehicle as veh;\n    export const car = {CAR.format(fs=fs)};\n    {body}")


class Vehicle(unittest.TestCase):
    def test_constant_force_launch_is_exact(self):
        car = V.Vehicle("p", 1000, 2.7, 0.0, 0.5, 1.5, 0.0, 0.0, V.Tyre(mu=100), "all", 1e9, 5000, 1000,
                        mass_factor=1.0)
        t, x, _ = car.accelerate(20)
        self.assertAlmostEqual(t, 4.0, places=9)
        self.assertAlmostEqual(x, 40.0, places=6)

    def test_top_speed_balances_power_and_road_load(self):
        v = values(model("export const vmax = veh.top_speed(car);"))["vmax"].n
        self.assertAlmostEqual(110e3, (0.5 * 1.204 * 0.65 * v * v + 0.012 * 1500 * 9.80665) * v, delta=1.0)

    def test_launch_and_braking(self):
        v = values(model("export const go = veh.accelerate(car, to: 100 [km/h]);\n"
                         "    export const stop = veh.braking(car, from: 100 [km/h]);\n"
                         "    export const t = go.time;"))
        self.assertTrue(5 < v["t"].n < 10, v["go"].report())
        self.assertGreater(v["go"].grip, 0)  # a rear-drive 110 kW car spins its tyres off the line
        ideal = (100 / 3.6) ** 2 / (2 * 9.80665)
        self.assertTrue(0.95 * ideal < v["stop"].n < ideal, v["stop"].n)  # drag helps a little

    def test_load_sensitivity_makes_a_nose_heavy_car_understeer(self):
        heavy = values(model("export const h = veh.handling(car, speed: 80 [km/h]);", "0.6"))["h"]
        tail = values(model("export const h = veh.handling(car, speed: 80 [km/h]);", "0.4"))["h"]
        self.assertGreater(heavy.k, 0)
        self.assertLess(tail.k, 0)
        self.assertIn("critical speed", tail.report())
        # steady yaw gain from the bicycle model: v / (L + K v^2)
        v = 80 / 3.6
        self.assertAlmostEqual(heavy.car.yaw_gain(v), v / (2.7 + heavy.k * v * v), places=12)
        fast = values(model("export const h = veh.handling(car, speed: 250 [km/h]);", "0.4"))["h"]
        self.assertFalse(fast.daponte_member("stable"), fast.report())

    def test_quarter_car(self):
        v = values(wrap("""    import std.vehicle as veh;
    export const q = veh.quarter_car(sprung: 375 kg, unsprung: 40 kg, spring: 25 [N/mm], damper: 1500 [N*s/m],
                                     tyre_rate: 200 [N/mm]);"""))["q"]
        k = 25e3 * 200e3 / 225e3
        self.assertAlmostEqual(v.r["body_hz"], math.sqrt(k / 375) / (2 * math.pi), places=12)
        self.assertAlmostEqual(v.r["damping"], 1500 / (2 * math.sqrt(k * 375)), places=12)

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(model("").replace("power: 110 kW", "power: 110 N")))
        self.assertIn("TYPE_MISMATCH", codes(model("").replace('drive: "rear"', 'drive: "both"')))
        r = check_text(model("const go = veh.accelerate(car, to: 400 [km/h]);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["VEHICLE_INVALID"])


if __name__ == "__main__":
    unittest.main()
