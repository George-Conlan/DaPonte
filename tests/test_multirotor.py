"""Brushless motors, ESCs and your own flight controller (roadmap item 156). The motor model balances V = I R + omega
/ kv against the propeller's torque (checked by putting the answer back); power_check fails a too-small ESC; and a
flight controller written in Da Ponte as a @control module (altitude and attitude PD, quad-X mixing) holds a hover in
the 6-DOF simulation, while one with its roll correction backwards falls over."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte.std_aerial import RHO, motor_speed

QUAD = """export @mechanics module air_m {
    import std.aerial as air;
    const rotor = air.rotor(diameter: 127 mm, ct: 0.11, cp: 0.045, max_speed: 30000 rpm);
    export const quad = air.multirotor(name: "5-inch quad", mass: 650 g, layout: "quad_x", arm: 110 mm, rotor: rotor);
    export const motor = air.motor(kv: 2400 [rpm/V], resistance: 0.06 ohm, no_load: 1.2 A, max_current: 40 A);
    BODY
}
export @control(rate: 400 Hz, max_input_age: 50 ms) module flight {
    import std.control as control;
    export record Motors { m1: Scalar; m2: Scalar; m3: Scalar; m4: Scalar; }
    export record State { ticks: Int; }
    export record Input { roll: Angle; pitch: Angle; roll_rate: AngularVelocity; pitch_rate: AngularVelocity;
                          yaw_rate: AngularVelocity; altitude: Length; climb_rate: LinearSpeed;
                          target_altitude: Length; age: Time; }
    export record Step { state: State; command: Motors; stale: Bool; }
    const hover = air_m.quad.hover_share;
    fn clip(x: Scalar) -> Scalar = if x < 0.0 { 0.0 } else { if x > 1.0 { 1.0 } else { x } };
    export const initial = State(ticks: 0);
    export fn tick(state: State, input: Input) -> Step {
        const lift = hover + 0.2 * ((input.target_altitude - input.altitude) / 1 m) - 0.2 * (input.climb_rate / 1 [m/s]);
        const r = SIGN * (0.6 * (input.roll / 1 rad) + 0.1 * (input.roll_rate / 1 [rad/s]));
        const p = -(0.6 * (input.pitch / 1 rad) + 0.1 * (input.pitch_rate / 1 [rad/s]));
        const y = -0.05 * (input.yaw_rate / 1 [rad/s]);
        // quad X: m1 front-left (counter-clockwise), m2 back-left, m3 back-right (counter-clockwise), m4 front-right
        return Step(state: State(ticks: state.ticks + 1), stale: false,
                    command: Motors(m1: clip(lift + r - p + y), m2: clip(lift + r + p - y),
                                    m3: clip(lift - r + p + y), m4: clip(lift - r - p - y)));
    }
    export fn on_stale(state: State) -> Step = Step(state: state, stale: true,
        command: Motors(m1: 0.0, m2: 0.0, m3: 0.0, m4: 0.0));
    export const artifact = control.controller();
}"""


def src(body: str = "", sign: str = "-1.0") -> str:
    return wrap(QUAD.replace("BODY", body).replace("SIGN", sign))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Motors(unittest.TestCase):
    def test_the_balance_holds(self):
        v = values(src())
        c, m = v["air_m.quad"], v["air_m.motor"]
        for volts in (7.4, 11.1, 14.8):
            n, amps = motor_speed(c, m, volts)
            if True:  # the balance holds at the answer
                q = c.rotor.cp * RHO * c.rotor.diameter ** 5 / (2 * math.pi) * n * n
                self.assertAlmostEqual(amps, q * m.kv + m.no_load, places=9)
                self.assertAlmostEqual(volts, amps * m.resistance + 2 * math.pi * n / m.kv, places=9)

    def test_power_check(self):
        v = values(src("export const good = air.power_check(quad, motor: motor, esc: air.esc(max_current: 45 A), "
                       "voltage: 11.1 V);\n"
                       "    export const four_s = air.power_check(quad, motor: motor, esc: air.esc(max_current: 45 A), "
                       "voltage: 14.8 V);\n"
                       "    export const tiny = air.power_check(quad, motor: motor, esc: air.esc(max_current: 6 A), "
                       "voltage: 11.1 V);\n"
                       "    export const flat = air.power_check(quad, motor: motor, voltage: 3.7 V);"))
        self.assertEqual((v["air_m.good"].status, v["air_m.tiny"].status, v["air_m.flat"].status),
                         ("pass", "fail", "fail"))
        self.assertEqual(v["air_m.four_s"].status, "fail")  # 2400 kv on 4S spins a 5-inch prop past its rating
        self.assertIn("past its 30,000 rpm rating", v["air_m.four_s"].message)

    def test_units_are_checked(self):
        self.assertIn("TYPE_UNIT_MISMATCH", codes(src("export const bad = air.motor(kv: 2400 rpm, resistance: 0.06 ohm, "
                                                      "no_load: 1.2 A, max_current: 40 A);")))


class YourController(unittest.TestCase):
    def test_it_holds_a_hover(self):
        v = values(src("export const hop = air.fly_with(quad, controller: flight.artifact, climb: 1 m, duration: 6 s);"))
        hop = v["air_m.hop"]
        self.assertIsNone(hop.crashed)
        self.assertIsNotNone(hop.settle)
        self.assertAlmostEqual(hop.reached, 1.0, delta=0.05)

    def test_a_backwards_roll_correction_falls_over(self):
        v = values(src("export const hop = air.fly_with(quad, controller: flight.artifact, climb: 1 m, duration: 6 s);",
                       sign="1.0"))
        self.assertIsNotNone(v["air_m.hop"].crashed)
        self.assertIn("CRASHED", v["air_m.hop"].report())

    def test_inputs_it_cannot_fill(self):
        bad = src("export const hop = air.fly_with(quad, controller: flight.artifact, climb: 1 m);").replace(
            "age: Time; }", "age: Time; wind: LinearSpeed; }")
        self.assertIn("AERIAL_INVALID", codes(bad))


if __name__ == "__main__":
    unittest.main()
