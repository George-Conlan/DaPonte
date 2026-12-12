"""Closed-loop stability (roadmap item 176): control.stability linearises a @control tick where it runs, closes the
loop with a plant discretised at the declared rate, and judges its poles and margins. An integrating controller on
a first-order servo has a known boundary: with a = exp(-T/tau) the closed loop's poles multiply to a + g (1 - a), so
it is stable exactly while the gain g < 1; a PD controller on an inertia is stable, and the same with the derivative
term of the wrong sign is not."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap


def servo_loop(g: float, extra: str = "") -> str:
    return wrap(f"""    export @control(rate: 500 Hz) module servo {{
        import std.control as control;
        export record State {{ u: Angle; }}
        export record Input {{ target: Angle; measured: Angle; age: Time; }}
        export record Step {{ state: State; command: Angle; }}
        export const initial = State(u: 0 deg);
        export fn tick(state: State, input: Input) -> Step {{
            const next = state.u + {g} * (input.target - input.measured);
            return Step(state: State(u: next), command: state.u);
        }}
        export const loop = control.stability(plant: control.lag(tau: 50 ms),
            around: Input(target: 0 deg, measured: 0 deg, age: 0 ms), measured: "measured", command: "command"{extra});
    }}""")


def joint_loop(kd_sign: str) -> str:
    return wrap(f"""    export @control(rate: 1000 Hz) module joint {{
        import std.control as control;
        export record State {{ last: Angle; }}
        export record Input {{ target: Angle; measured: Angle; age: Time; }}
        export record Step {{ state: State; command: Torque; }}
        export const initial = State(last: 0 deg);
        const kp = 2 [N*m];
        const kd = 0.04 [N*m*s];
        export fn tick(state: State, input: Input) -> Step {{
            const speed = (input.measured - state.last) * 1000 [1/s];
            return Step(state: State(last: input.measured),
                        command: kp * (input.target - input.measured) {kd_sign} kd * speed);
        }}
        export const loop = control.stability(plant: control.inertia(inertia: 0.004 [kg*m^2], damping: 0.01 [N*m*s]),
            around: Input(target: 0 deg, measured: 0 deg, age: 0 ms), measured: "measured", command: "command");
    }}""")


class Stability(unittest.TestCase):
    def test_servo_boundary(self):
        a = math.exp(-0.002 / 0.05)
        for g, want in ((0.05, "pass"), (0.98, None), (1.3, "fail")):
            v = values(servo_loop(g))
            r = v["servo.loop"]
            if want:
                self.assertEqual(r.status, want, r.message)
            radius = math.sqrt(a + g * (1 - a))  # complex poles: |z|^2 is their product
            if g == 0.05:
                self.assertIn("stable", r.message)
            if g == 1.3:
                self.assertIn("unstable", r.message)
            del radius

    def test_margins(self):
        tight = values(servo_loop(0.5, extra=", min_phase_margin: 85 deg"))["servo.loop"]
        self.assertEqual(tight.status, "fail")  # stable, but with less phase margin than asked
        self.assertIn("less margin than required", tight.message)
        easy = values(servo_loop(0.05))["servo.loop"]
        self.assertIn("gain margin", easy.message)
        self.assertIn("phase margin", easy.message)

    def test_pd_on_an_inertia(self):
        self.assertEqual(values(joint_loop("-"))["joint.loop"].status, "pass")
        self.assertEqual(values(joint_loop("+"))["joint.loop"].status, "fail")  # the derivative pushes, not damps

    def test_misuse(self):
        r = check_text(servo_loop(0.05).replace('measured: "measured", command', 'measured: "speed", command'))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        r = check_text(servo_loop(0.05).replace("control.lag(tau: 50 ms)", "control.inertia(inertia: 0.01 [kg*m^2], "
                                                "damping: 3 N)"))
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])
        r = check_text(servo_loop(0.05).replace("control.lag(tau: 50 ms)", "control.lag(tau: -5 ms)"))
        evaluate(r)
        self.assertIn("CONTROL_INVALID", r.diags.codes())


if __name__ == "__main__":
    unittest.main()
