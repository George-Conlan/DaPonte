"""Cable-driven parallel robots (roadmap item 160). Checked against closed forms and balance: a camera hanging at the
centre of four symmetric cables takes m g L / (4 dz) in each; whatever tensions come back balance the load exactly
(forces, and moments for a platform); a load too heavy for the cables, or a cable that would have to push, is not
feasible; and the winch's motor torque is tension x drum / (ratio x efficiency)."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

CAM = """@mechanics module m {
    import std.mechanics as mech;
    import std.cable as cab;
    export const cam = cab.robot(anchors: [[0 m, 0 m, 10 m], [20 m, 0 m, 10 m], [20 m, 15 m, 10 m], [0 m, 15 m, 10 m]],
                                 mass: 12 kg, tension: [20 N, 2000 N], drum: 50 mm);
    export const cube = cab.robot(anchors: [[0 m, 0 m, 0 m], [2 m, 0 m, 0 m], [2 m, 2 m, 0 m], [0 m, 2 m, 0 m],
                                            [0 m, 0 m, 2 m], [2 m, 0 m, 2 m], [2 m, 2 m, 2 m], [0 m, 2 m, 2 m]],
                                  attachments: [[0.1 m, -0.1 m, -0.1 m], [0.1 m, 0.1 m, -0.1 m], [-0.1 m, 0.1 m, -0.1 m],
                                                [-0.1 m, -0.1 m, -0.1 m], [-0.05 m, 0.05 m, 0.1 m], [-0.05 m, -0.05 m, 0.1 m],
                                                [0.05 m, -0.05 m, 0.1 m], [0.05 m, 0.05 m, 0.1 m]],
                                  mass: 5 kg, tension: [10 N, 500 N]);
    BODY
}"""
G = 9.80665


def src(body: str) -> str:
    return wrap(CAM.replace("BODY", body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class PointPlatform(unittest.TestCase):
    def test_lengths(self):
        v = values(src("export const l = cab.lengths(cam, at: [10 m, 7.5 m, 4 m]);"))
        self.assertAlmostEqual(v["m.l"][0].n, math.dist((0, 0, 10), (10, 7.5, 4)), places=12)

    def test_symmetric_hang(self):
        v = values(src("export const t = cab.tensions(cam, at: [10 m, 7.5 m, 4 m]);"))
        t = v["m.t"]
        L = math.dist((0, 0, 10), (10, 7.5, 4))
        want = 12 * G * L / (4 * 6)
        self.assertTrue(t.feasible)
        for x in t.t:
            self.assertAlmostEqual(x, want, places=6)

    def test_off_centre_still_balances(self):
        v = values(src("export const t = cab.tensions(cam, at: [4 m, 11 m, 6 m], accel: [1 [m/s^2], -0.5 [m/s^2], "
                       "0.5 [m/s^2]]);"))
        rob, t = v["m.cam"], v["m.t"]
        self.assertTrue(t.feasible)
        A = rob.structure((4, 11, 6), (0, 0, 0))
        w = rob.wrench((0, 0, 0), (1, -0.5, 0.5))
        for row, want in zip(A, w):
            self.assertAlmostEqual(sum(a * x for a, x in zip(row, t.t)), want, places=6)
        self.assertTrue(all(20 - 1e-9 <= x <= 2000 + 1e-9 for x in t.t))

    def test_infeasible(self):
        v = values(src("export const heavy = cab.tensions(cam, at: [10 m, 7.5 m, 9.9 m], load: [0 N, 0 N, -2000 N]);\n"
                       "export const outside = cab.tensions(cam, at: [25 m, 7.5 m, 4 m]);"))
        self.assertFalse(v["m.heavy"].feasible)  # nearly level cables cannot hold 2 kN without breaking
        self.assertFalse(v["m.outside"].feasible)  # beyond the anchors one cable would have to push
        self.assertIn("not feasible", v["m.outside"].daponte_fmt())

    def test_workspace_and_winch(self):
        v = values(src("export const ok = cab.workspace(cam, from: [4 m, 4 m, 1 m], to: [16 m, 11 m, 8 m], samples: 4);\n"
                       "export const high = cab.workspace(cam, from: [2 m, 2 m, 1 m], to: [18 m, 13 m, 9.99 m], samples: 4, "
                       "load: [0 N, 0 N, -300 N]);\n"
                       "const motor = mech.motor(continuous: 1.5 [N*m], peak: 4 [N*m]);\n"
                       "export const winch = cab.winch_check(cam, at: [10 m, 7.5 m, 4 m], motor: motor, ratio: 20);"))
        self.assertEqual((v["m.ok"].status, v["m.high"].status, v["m.winch"].status), ("pass", "fail", "pass"))
        L = math.dist((0, 0, 10), (10, 7.5, 4))
        need = 12 * G * L / 24 * 0.05 / (20 * 0.9)
        self.assertIn(f"{need:.3g} N·m", v["m.winch"].message)


class SixDof(unittest.TestCase):
    def test_platform_balances_forces_and_moments(self):
        v = values(src("export const t = cab.tensions(cube, at: [1 m, 1 m, 1 m], roll: 5 deg, load: [3 N, 0 N, -10 N]);"))
        rob, t = v["m.cube"], v["m.t"]
        self.assertTrue(t.feasible)
        rpy = (math.radians(5), 0.0, 0.0)
        A = rob.structure((1, 1, 1), rpy)
        w = rob.wrench((3, 0, -10), (0, 0, 0))
        self.assertEqual(len(A), 6)
        for row, want in zip(A, w):
            self.assertAlmostEqual(sum(a * x for a, x in zip(row, t.t)), want, places=6)

    def test_refusals(self):
        self.assertIn("CABLE_INVALID", codes(src("export const r = cab.robot(anchors: [[0 m, 0 m, 1 m], [1 m, 0 m, 1 m], "
                                                 "[1 m, 1 m, 1 m]], mass: 1 kg, tension: [1 N, 10 N]);")))
        self.assertIn("CABLE_INVALID", codes(src("export const r = cab.robot(anchors: [[0 m, 0 m, 1 m], [1 m, 0 m, 1 m], "
                                                 "[1 m, 1 m, 1 m], [0 m, 1 m, 1 m]], mass: 1 kg, tension: [10 N, 1 N]);")))
        self.assertIn("CABLE_SINGULAR", codes(src("export const t = cab.tensions(cam, at: [10 m, 7.5 m, 10 m]);")))

    def test_agrees_with_a_linear_program(self):
        try:
            import numpy as np
            from scipy.optimize import linprog
        except ImportError:
            self.skipTest("SciPy not installed")
        import random

        rob = values(src("export const z = 1;"))["m.cube"]
        random.seed(8)
        both = 0
        for _ in range(40):
            p = (random.uniform(0.6, 1.4), random.uniform(0.6, 1.4), random.uniform(0.6, 1.4))
            rpy = (random.uniform(-0.2, 0.2), random.uniform(-0.2, 0.2), random.uniform(-0.2, 0.2))
            load = (random.uniform(-20, 20), random.uniform(-20, 20), random.uniform(-60, 20))
            A = np.array(rob.structure(p, rpy))
            w = np.array(rob.wrench(load, (0, 0, 0)))
            lp = linprog(np.zeros(8), A_eq=A, b_eq=w, bounds=[(10, 500)] * 8).status == 0
            _, ours, _ = rob.tensions(p, rpy, load, (0, 0, 0))
            self.assertEqual(ours, lp, (p, rpy, load))
            both += ours
        self.assertGreater(both, 5)  # the comparison saw feasible poses, not only infeasible ones


if __name__ == "__main__":
    unittest.main()
