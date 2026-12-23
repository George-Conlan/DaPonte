"""FRC robots (roadmap item 167). The motor constants against WPILib's own formulas; the arm and elevator
feedforward against a simulation of the motor driving the mechanism (the gains make it follow its path, and
without kG it sags); the sprint against the closed form of a DC motor accelerating a mass; the brownout against
the battery's sag at the first instant; and Constants.java against javac."""

import math
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import std_frc as F

ROBOT = """
    import std.frc as frc;
    const kraken = frc.motor("kraken_x60");
    export const arm = frc.arm(kraken, count: 2, ratio: 100, mass: 6 kg, com: 0.45 m, inertia: 1.6 [kg*m^2],
                               current_limit: 40 A, name: "arm");
    export const lift = frc.elevator(frc.motor("neo"), count: 2, ratio: 12, drum: 22 mm, mass: 8 kg, name: "lift");
    export const drive = frc.drivetrain(kraken, count: 4, ratio: 6.75, wheel: 2 inch, mass: 60 kg,
                                        current_limit: 80 A, name: "drive");
    BODY
"""


def v(body="export const z = 1;"):
    return values(wrap(ROBOT.replace("BODY", body)))


def codes(body):
    r = check_text(wrap(ROBOT.replace("BODY", body)))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def quintic(t, T, a, b):
    s = t / T
    p = 10 * s ** 3 - 15 * s ** 4 + 6 * s ** 5
    dp = (30 * s ** 2 - 60 * s ** 3 + 30 * s ** 4) / T
    ddp = (60 * s - 180 * s ** 2 + 120 * s ** 3) / T ** 2
    return a + (b - a) * p, (b - a) * dp, (b - a) * ddp


class Motors(unittest.TestCase):
    def test_wpilib_formulas(self):
        m = F.Motor("kraken_x60")
        self.assertAlmostEqual(m.R, 12 / 366, places=12)
        self.assertAlmostEqual(m.kv, 6000 * 2 * math.pi / 60 / (12 - 12 / 366 * 2), places=9)
        self.assertAlmostEqual(m.kt, 7.09 / 366, places=12)
        for key in F.MOTORS:  # every motor: at stall, R I = 12 V; free, Kv (12 V - R I_free) = the free speed
            m = F.Motor(key)
            self.assertAlmostEqual(m.R * m.stall_current, 12.0, places=9)
            self.assertAlmostEqual(m.kv * (12 - m.R * m.free_current), m.free_speed, places=9)


class Feedforward(unittest.TestCase):
    def simulate_arm(self, arm, kG_scale=1.0):
        """The arm driven by the feedforward voltage along a quintic from -30 to 60 degrees in 1 s."""
        Mo = arm.motor
        th, w = math.radians(-30), 0.0
        dt, worst = 1e-5, 0.0
        for k in range(int(1.0 / dt)):
            t = k * dt
            r, rd, rdd = quintic(t, 1.0, math.radians(-30), math.radians(60))
            V = kG_scale * arm.kG * math.cos(r) + arm.kV * rd + arm.kA * rdd
            I = (V - arm.G * w / Mo.kv) / Mo.R  # each motor: its voltage less its back-EMF, over its resistance
            alpha = (arm.per_amp * I - arm.m * F.G0 * arm.r * math.cos(th)) / arm.J
            w += alpha * dt
            th += w * dt
            worst = max(worst, abs(th - r))
        return worst

    def test_the_arm_follows_its_path(self):
        arm = v()["arm"]
        self.assertLess(self.simulate_arm(arm), 2e-4)  # radians: the gains are the model's inverse
        self.assertGreater(self.simulate_arm(arm, kG_scale=0.0), 0.05)  # without kG it sags well off the path

    def test_the_elevator_follows_its_path(self):
        lift = v()["lift"]
        Mo = lift.motor
        x, u, dt, worst = 0.0, 0.0, 1e-5, 0.0
        for k in range(int(1.2 / dt)):
            t = k * dt
            r, rd, rdd = quintic(t, 1.2, 0.0, 0.9)
            V = lift.kG + lift.kV * rd + lift.kA * rdd
            I = (V - lift.G * (u / lift.d) / Mo.kv) / Mo.R
            a = (lift.per_amp * I / lift.d - lift.m * F.G0) / lift.m
            u += a * dt
            x += u * dt
            worst = max(worst, abs(x - r))
        self.assertLess(worst, 2e-4)  # metres

    def test_holding_checks(self):
        arm = v()["arm"]
        ok, lines = arm.checks()
        self.assertTrue(ok)
        self.assertAlmostEqual(arm.hold_current(), 6 * F.G0 * 0.45 / (100 * 2 * arm.motor.kt), places=9)
        weak = F.Arm(F.Motor("neo_550"), 1, 10, 1.0, 20.0, "weak", 6.0, 0.45, 1.6)
        ok, lines = weak.checks()
        self.assertFalse(ok)  # a NEO 550 at 10:1 cannot hold 6 kg out at 0.45 m


class Drivetrain(unittest.TestCase):
    def test_sprint_against_the_closed_form(self):
        Mo = F.Motor("kraken_x60")
        d = F.Drive(Mo, 4, 6.75, 1.0, None, "d", 0.0508, 60.0, 100.0)  # no limit, no slip, a stiff battery
        V = 12.0
        vinf = V * d.w * Mo.kv / d.G
        tau = Mo.R * d.w ** 2 * Mo.kv * d.m / (d.n * d.G ** 2 * d.e * Mo.kt)
        lo, hi = 0.0, 20.0
        for _ in range(100):  # x(t) = v_inf (t - tau (1 - e^-t/tau)) = 5 m
            mid = (lo + hi) / 2
            x = vinf * (mid - tau * (1 - math.exp(-mid / tau)))
            lo, hi = (mid, hi) if x < 5.0 else (lo, mid)
        t, vmax, low, slip = d.sprint(5.0, V, 0.0)
        self.assertAlmostEqual(t, lo, delta=3e-4)
        self.assertAlmostEqual(vmax, vinf * (1 - math.exp(-lo / tau)), delta=2e-3)
        self.assertEqual(slip, 0.0)

    def test_brownout_at_the_first_instant(self):
        d = v()["drive"]
        # at rest the motors draw their limit (80 A) unless traction or the battery allows less
        stall = 12.5 / (d.motor.R + 0.020 * d.n)
        traction = d.mu * d.m * F.G0 * d.w / d.per_amp
        first = min(80.0, stall, traction)
        t, vmax, low, slip = d.sprint(5.0, 12.5, 0.020)
        self.assertAlmostEqual(low, 12.5 - 0.020 * 4 * first, places=6)
        r = v('export const s = frc.sprint_check(frc.drivetrain(kraken, count: 4, ratio: 6.75, wheel: 2 inch, '
              'mass: 60 kg, friction: 1.6), distance: 5 m);')["s"]
        self.assertEqual(r.status, "fail")  # no current limit: 4 Krakens pull the bus under 6.8 V
        self.assertIn("brownout at 6.8 V", r.message)
        r = v('export const s = frc.sprint_check(drive, distance: 5 m, within: 1.8 s);')["s"]
        self.assertEqual(r.status, "pass", r.message)


class JavaConstants(unittest.TestCase):
    @unittest.skipUnless(shutil.which("javac"), "needs javac")
    def test_compiles_and_holds_the_values(self):
        r = v('export const code = frc.constants(name: "Constants", arms: [arm], elevators: [lift], drives: [drive]);')
        text = r["code"].java()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "Constants.java"
            src.write_text(text, encoding="utf-8")
            proc = subprocess.run(["javac", str(src)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        got = dict(re.findall(r"public static final double (KG) = ([0-9.eE+-]+);", text.split("class Arm")[1]
                              .split("}")[0]))
        self.assertEqual(float(got["KG"]), r["arm"].kG)
        self.assertTrue(text.isascii())


class Refusals(unittest.TestCase):
    def test_codes(self):
        self.assertIn("TYPE_MISMATCH", codes('export const m = frc.motor("falcon_9000");'))
        self.assertIn("FRC_INVALID", codes('export const a = frc.arm(kraken, ratio: 50, mass: 5 kg, com: 0.5 m, '
                                           'inertia: 0.5 [kg*m^2]);'))  # below m r^2 = 1.25
        self.assertIn("FRC_INVALID", codes('export const c = frc.constants(name: "constants", arms: [arm]);'))
        self.assertIn("FRC_INVALID", codes('export const a = frc.arm(kraken, ratio: 50, efficiency: 1.2, mass: 5 kg, '
                                           'com: 0.5 m);'))


if __name__ == "__main__":
    unittest.main()
