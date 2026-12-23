"""End effectors (roadmap item 158). Checked against the formulas: a cup holds dp x area; the load cases scale it
by safety and friction; evacuation time is (V / Q) ln(p0 / (p0 - dp)); jaws press m (g + a) S / 2 mu; a tool
changer sees m (g + a) at its offset; and a tendon finger's tip force satisfies J^T f = tau (with tau the tension
after the capstan loss times each pulley's radius)."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap


G = 9.80665

BODY = """@mechanics module m {
    import std.grip as grip;
    export const cups = grip.suction(diameter: 40 mm, count: 4, vacuum: 60 kPa, friction: 0.5);
    export const coupler = grip.changer(payload: 10 kg, moment: 25 [N*m]);
    export const finger = grip.finger(links: [45 mm, 30 mm, 22 mm], pulleys: [8 mm, 6 mm, 5 mm]);
    BODY
}"""


def src(body: str) -> str:
    return wrap(BODY.replace("BODY", body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Suction(unittest.TestCase):
    def test_holding_force(self):
        v = values(src("export const h = cups.holding;"))
        self.assertAlmostEqual(v["m.h"].n, 60000 * math.pi * 0.04 ** 2 / 4 * 4, places=9)

    def test_load_cases(self):
        v = values(src('export const flat = grip.suction_check(cups, mass: 3 kg, accel: 5 [m/s^2], load: "flat");\n'
                       'export const side = grip.suction_check(cups, mass: 3 kg, accel: 5 [m/s^2], load: "sideways");\n'
                       'export const wall = grip.suction_check(cups, mass: 3 kg, accel: 5 [m/s^2], load: "vertical");'))
        holds = 60000 * math.pi * 0.0004 * 4  # 301.6 N
        self.assertEqual(v["m.flat"].status, "pass")    # needs 3 (9.81 + 5) 1.5 = 66.6 N
        self.assertEqual(v["m.side"].status, "pass")    # needs 3 (9.81 + 10) 1.5 = 89.1 N
        self.assertEqual(v["m.wall"].status, "pass")    # needs 3 (9.81 + 5) 2 / 0.5 = 177.7 N
        self.assertIn(f"{3 * (G + 5) * 2 / 0.5:.4g} N", v["m.wall"].message)
        heavy = values(src('export const wall = grip.suction_check(cups, mass: 6 kg, accel: 5 [m/s^2], load: "vertical");'))
        self.assertEqual(heavy["m.wall"].status, "fail")  # 355 N needed of 302 N
        self.assertLess(holds, 6 * (G + 5) * 2 / 0.5)

    def test_evacuation(self):
        v = values(src("export const t = grip.evacuation(cups, flow: 20 [L/min], volume: 50 mL);"))
        want = 50e-6 / (20e-3 / 60) * math.log(101325 / (101325 - 60000))
        self.assertAlmostEqual(v["m.t"].n, want, places=12)


class Jaws(unittest.TestCase):
    def test_jaw_force(self):
        v = values(src("export const ok = grip.jaw_check(mass: 0.8 kg, friction: 0.4, accel: 3 [m/s^2], force: 30 N);\n"
                       "export const weak = grip.jaw_check(mass: 0.8 kg, friction: 0.4, accel: 3 [m/s^2], force: 20 N);"))
        need = 0.8 * (G + 3) * 2 / (2 * 0.4)
        self.assertEqual((v["m.ok"].status, v["m.weak"].status), ("pass", "fail"))
        self.assertIn(f"{need:.4g} N", v["m.ok"].message)


class Changer(unittest.TestCase):
    def test_moment_at_the_coupling(self):
        v = values(src("export const ok = grip.changer_check(coupler, tool: 2 kg, part: 3 kg, offset: 120 mm, "
                       "accel: 4 [m/s^2]);\n"
                       "export const far = grip.changer_check(coupler, tool: 2 kg, part: 3 kg, offset: 400 mm, "
                       "accel: 4 [m/s^2]);"))
        self.assertEqual((v["m.ok"].status, v["m.far"].status), ("pass", "fail"))
        self.assertIn(f"{5 * (G + 4) * 0.12:.4g} N·m", v["m.ok"].message)


class Fingers(unittest.TestCase):
    def test_tip_force_balances_the_joint_torques(self):
        v = values(src("export const f = grip.finger_force(finger, q: [20 deg, 30 deg, 20 deg], tension: 40 N, "
                       "wrap: 180 deg, friction: 0.15);"))
        r = v["m.f"].fields
        delivered, tip = r["delivered"].n, r["tip_force"].n
        torques = [t.n for t in r["torques"]]
        self.assertAlmostEqual(delivered, 40 * math.exp(-0.15 * math.pi), places=12)  # the capstan equation
        links = [0.045, 0.030, 0.022]
        q = [math.radians(x) for x in (20, 30, 20)]
        # the planar Jacobian, computed here: column i is the tip's motion per radian at joint i
        J = [[-sum(links[k] * math.sin(sum(q[:k + 1])) for k in range(i, 3)) for i in range(3)],
             [sum(links[k] * math.cos(sum(q[:k + 1])) for k in range(i, 3)) for i in range(3)]]
        # with two coordinates and three joints, the least-squares tip force minimises |J^T f - tau|: the residual
        # is orthogonal to the columns of J^T
        a = sum(x * x for x in J[0]); b = sum(x * y for x, y in zip(*J)); c = sum(y * y for y in J[1])
        r0 = sum(x * t for x, t in zip(J[0], torques)); r1 = sum(y * t for y, t in zip(J[1], torques))
        fx = (c * r0 - b * r1) / (a * c - b * b); fy = (a * r1 - b * r0) / (a * c - b * b)
        self.assertAlmostEqual(tip, math.hypot(fx, fy), places=12)
        resid = [J[0][i] * fx + J[1][i] * fy - torques[i] for i in range(3)]
        self.assertAlmostEqual(sum(J[0][i] * resid[i] for i in range(3)), 0.0, places=12)

    def test_refusals(self):
        self.assertIn("GRIPPER_INVALID", codes(src("export const f = grip.finger_force(finger, q: [0 deg, 0 deg, 0 deg], "
                                                "tension: 40 N);")))
        self.assertIn("GRIPPER_INVALID", codes(src("export const c = grip.suction(diameter: 40 mm, vacuum: 120 kPa);")))
        self.assertIn("GRIPPER_INVALID", codes(src('export const s = grip.suction_check(cups, mass: 1 kg, load: "upside");')))


class WrittenInDaPonte(unittest.TestCase):
    def test_no_python_module(self):
        from daponte import domains
        from daponte.loader import STDLIB

        self.assertNotIn("std.grip", domains.REGISTRY)
        self.assertTrue((STDLIB / "grip.dp").is_file())


if __name__ == "__main__":
    unittest.main()
