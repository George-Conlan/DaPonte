"""Balancing robots (roadmap item 151). Checked against what must hold whatever the code: the linear model is the
derivative of the nonlinear one at upright; the discrete model is the exact zero-order hold of the continuous one;
the LQR gain is the Riccati fixed point (and matches SciPy when it is installed); the closed loop recovers from a
push in the nonlinear simulation and falls when the motors are too weak; and a @control module can use the gains,
compiled to C++ with the same numbers."""

import contextlib
import io
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import cpp, ir
from daponte.std_balance import WheeledVal, design, discretize, expm, mat_mul, simulate

BOT = WheeledVal(1.2, 0.08, 0.04, 0.1, None, None, 0.6)
ALLOW = [0.2, 0.5, math.radians(5), math.radians(60)]


def src(body: str, torque: str = "0.6 [N*m]", extra: str = "") -> str:
    return wrap(f"""export @mechanics module m {{
    import std.balance as bal;
    export const bot = bal.wheeled(body: 1.2 kg, height: 80 mm, wheel: 40 mm, wheels: 0.1 kg, max_torque: {torque});
    export const k = bal.lqr(bot, rate: 200 Hz, position: 200 mm, speed: 0.5 [m/s], tilt: 5 deg, tilt_rate: 60 [deg/s]);
    {body}
}}""" + extra)


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Model(unittest.TestCase):
    def test_linear_is_the_derivative_at_upright(self):
        A, B = BOT.linear()
        h = 1e-6
        for i in range(4):
            s_plus, s_minus = [0.0] * 4, [0.0] * 4
            s_plus[i], s_minus[i] = h, -h
            ap, am = BOT.accel(s_plus, 0.0), BOT.accel(s_minus, 0.0)
            self.assertAlmostEqual((ap[0] - am[0]) / (2 * h), A[1][i], places=4)
            self.assertAlmostEqual((ap[1] - am[1]) / (2 * h), A[3][i], places=4)
        up, down = BOT.accel([0.0] * 4, h), BOT.accel([0.0] * 4, -h)
        self.assertAlmostEqual((up[0] - down[0]) / (2 * h), B[1][0], places=3)
        self.assertAlmostEqual((up[1] - down[1]) / (2 * h), B[3][0], places=3)

    def test_zero_order_hold(self):
        # for a pure double integrator the hold is known exactly: Ad = [[1, dt], [0, 1]], Bd = [dt^2/2, dt]
        Ad, Bd = discretize([[0.0, 1.0], [0.0, 0.0]], [[0.0], [1.0]], 0.01)
        self.assertAlmostEqual(Ad[0][1], 0.01, places=15)
        self.assertAlmostEqual(Bd[0][0], 0.5e-4, places=15)
        self.assertAlmostEqual(expm([[0.0, -1.0], [1.0, 0.0]])[0][0], math.cos(1.0), places=13)  # a rotation

    def test_gain_is_the_riccati_fixed_point(self):
        g = design(BOT, 200, ALLOW, 0.6)
        self.assertTrue(g.stable)
        try:
            import numpy as np
            import scipy.linalg
        except ImportError:
            self.skipTest("SciPy not installed")
        A, B = BOT.linear()
        Ad, Bd = discretize(A, B, 1 / 200)
        Q = np.diag([1 / x ** 2 for x in ALLOW])
        R = np.array([[1 / 0.36]])
        P = scipy.linalg.solve_discrete_are(np.array(Ad), np.array(Bd), Q, R)
        K = np.linalg.solve(R + np.array(Bd).T @ P @ np.array(Bd), np.array(Bd).T @ P @ np.array(Ad))[0]
        for a, b in zip(g.K, K):
            self.assertAlmostEqual(a, b, delta=1e-7 * max(1, abs(b)))


class Recovery(unittest.TestCase):
    def test_recovers_from_a_push(self):
        run = simulate(design(BOT, 200, ALLOW, 0.6), math.radians(10), 3.0)
        self.assertTrue(run.recovered)
        self.assertLessEqual(run.max_torque, 0.6 + 1e-12)

    def test_too_weak_falls(self):
        weak = WheeledVal(1.2, 0.08, 0.04, 0.1, None, None, 0.05)
        run = simulate(design(weak, 200, ALLOW, 0.05), math.radians(20), 3.0)
        self.assertFalse(run.recovered)
        self.assertIsNotNone(run.fell_at)

    def test_language_level(self):
        v = values(src("""export const ok = bal.check(k, tilt: 8 deg, duration: 3 s);
    export const run = bal.simulate(k, tilt: 8 deg);
    export const kt = k.tilt;
    export const tip = bot.tip_time;"""))
        self.assertEqual(v["m.ok"].status, "pass")
        self.assertTrue(v["m.run"].recovered)
        self.assertLess(v["m.kt"].n, 0)  # lean forward, drive forward: torque = -k.tilt * tilt > 0
        self.assertAlmostEqual(v["m.tip"].n, BOT.tip_time(), places=12)
        v = values(src("export const weak = bal.check(k, tilt: 20 deg);", torque="0.05 [N*m]"))
        self.assertEqual(v["m.weak"].status, "fail")

    def test_refusals(self):
        self.assertIn("BALANCE_UNSTABLE", codes(src("").replace("rate: 200 Hz", "rate: 5 Hz")))
        self.assertIn("BALANCE_INVALID", codes(src("").replace("body: 1.2 kg", "body: -1 kg")))
        self.assertIn("TYPE_UNIT_MISMATCH", codes(src("").replace("speed: 0.5 [m/s]", "speed: 0.5 m")))


CONTROL = """
export @control(rate: 200 Hz, max_input_age: 20 ms) module drive {
    import std.control as control;
    export record State { n: Int; }
    export record Input { x: Length; v: LinearSpeed; tilt: Angle; rate: AngularVelocity; age: Time; }
    export record Step { state: State; torque: Torque; stale: Bool; }
    const kx = m.k.position;
    const kv = m.k.speed;
    const kt = m.k.tilt;
    const kr = m.k.tilt_rate;
    export const initial = State(n: 0);
    export fn tick(state: State, input: Input) -> Step =
        Step(state: State(n: state.n + 1),
             torque: -(kx * input.x + kv * input.v + kt * input.tilt + kr * input.rate), stale: false);
    export fn on_stale(state: State) -> Step = Step(state: state, torque: 0 [N*m], stale: true);
    export const artifact = control.controller();
}"""


class InTheController(unittest.TestCase):
    def test_gains_reach_device_code(self):
        r = check_text(src("", extra=CONTROL))
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        syms = [s for s in r.checker.symbols if s.qualified.startswith("drive.")]
        prog = ir.lower(r.checker, syms)  # not evaluated first: daponte compile's path
        self.assertNotIn("drive.kt", prog.skipped)
        self.assertEqual(len(prog.controllers), 1)
        g = design(BOT, 200, ALLOW, 0.6)
        self.assertAlmostEqual(prog.constants["drive.kt"].value.value, g.K[2], places=12)

    @unittest.skipUnless(shutil.which("g++"), "needs g++")
    def test_compiled_torque_matches(self):
        r = check_text(src("", extra=CONTROL))
        syms = [s for s in r.checker.symbols if s.qualified.startswith("drive.")]
        prog = ir.lower(r.checker, syms)
        g = design(BOT, 200, ALLOW, 0.6)
        state = (0.01, -0.02, math.radians(3), math.radians(-10))
        want = -sum(k * s for k, s in zip(g.K, state))
        with tempfile.TemporaryDirectory() as d:
            Path(d, "daponte_runtime.hpp").write_text(cpp.RUNTIME, encoding="utf-8")
            Path(d, "bal.hpp").write_text(cpp.generate(prog, "bal.hpp"), encoding="utf-8")
            Path(d, "main.cpp").write_text(
                '#include "bal.hpp"\n#include <stdio.h>\nusing namespace daponte_gen;\nint main() {\n'
                "    drive_controller c;\n"
                f"    drive__Step s = c.step(drive__Input{{{state[0]!r}, {state[1]!r}, {state[2]!r}, {state[3]!r}, 0.001}});\n"
                '    printf("%.17g\\n", s.torque);\n}\n', encoding="utf-8")
            exe = Path(d, "m.exe")
            subprocess.run(["g++", "-std=c++17", "-I", d, str(Path(d, "main.cpp")), "-o", str(exe)], check=True,
                           capture_output=True)
            out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout
        self.assertAlmostEqual(float(out), want, places=12)


if __name__ == "__main__":
    unittest.main()
