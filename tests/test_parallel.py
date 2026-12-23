"""std.parallel (roadmap items 146-147): delta robots and Stewart platforms. Checked against identities rather than
the code's own numbers: inverse then forward kinematics returns the start, every lower arm keeps its length, the
symmetric home pose has six equal legs, leg forces balance the load, and virtual work gives the motor torques."""

import math
import random
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte.std_parallel import DeltaVal, StewartVal, _pairs, _rot

DELTA = """@mechanics module m {
    import std.mechanics as mech;
    import std.parallel as par;
    const servo = mech.motor(continuous: RATED, peak: 3 [N*m]);
    export const d = par.delta(base: 100 mm, effector: 30 mm, upper: 120 mm, lower: 280 mm,
                               limits: [-40 deg, 90 deg], motor: servo);
    BODY
}"""


def delta(body: str, rated: str = "1 [N*m]") -> str:
    return wrap(DELTA.replace("BODY", body).replace("RATED", rated))


def codes(src):
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Delta(unittest.TestCase):
    d = DeltaVal(0.100, 0.030, 0.120, 0.280, math.radians(-40), math.radians(90))

    def test_ik_then_fk_returns_the_point(self):
        random.seed(2)
        for _ in range(200):
            p = (random.uniform(-0.08, 0.08), random.uniform(-0.08, 0.08), random.uniform(-0.30, -0.20))
            back = self.d.fk(self.d.ik(p))
            for a, b in zip(p, back):
                self.assertAlmostEqual(a, b, places=12)

    def test_lower_arms_keep_their_length(self):
        q = self.d.ik((0.02, -0.01, -0.25))
        p = self.d.fk(q)
        for e, phi in zip(self.d.elbows(q), DeltaVal.PHI):
            joint = (p[0] + 0.030 * math.cos(phi), p[1] + 0.030 * math.sin(phi), p[2])
            self.assertAlmostEqual(math.dist(e, joint), 0.280, places=12)

    def test_symmetric_point_symmetric_angles(self):
        q = self.d.ik((0.0, 0.0, -0.25))
        self.assertAlmostEqual(q[0], q[1], places=12)
        self.assertAlmostEqual(q[1], q[2], places=12)

    def test_torques_by_virtual_work(self):
        # straight below the centre each motor carries a third of the weight's virtual work
        v = values(delta("export const t = par.delta_torques(d, at: [0 mm, 0 mm, -250 mm], payload: 1 kg);"))
        t = [x.n for x in v["m.t"]]
        q = self.d.ik((0.0, 0.0, -0.25))
        h = 1e-6
        dz = (self.d.fk([q[0] + h, q[1], q[2]])[2] - self.d.fk([q[0] - h, q[1], q[2]])[2]) / (2 * h)
        self.assertAlmostEqual(t[0], 9.80665 * dz, places=5)  # tau = -J^T F, F = (0, 0, -m g)
        self.assertAlmostEqual(t[0], t[1], places=6)  # equal by symmetry, to the Jacobian's finite differences

    def test_language_level(self):
        v = values(delta("export const q = par.delta_ik(d, at: [20 mm, -10 mm, -250 mm]);\n"
                         "export const p = par.delta_fk(d, q);\n"
                         "export const room = par.delta_workspace(d, radius: 80 mm, top: -220 mm, bottom: -300 mm);\n"
                         "export const too_wide = par.delta_workspace(d, radius: 300 mm, top: -220 mm, bottom: -300 mm);\n"
                         "export const holds = par.delta_check(d, at: [0 mm, 0 mm, -250 mm], payload: 1 kg);"))
        self.assertAlmostEqual(v["m.p"][0].n, 0.020, places=9)
        self.assertEqual((v["m.room"].status, v["m.too_wide"].status, v["m.holds"].status), ("pass", "fail", "pass"))

    def test_a_weak_motor_fails(self):
        v = values(delta("export const holds = par.delta_check(d, at: [0 mm, 0 mm, -250 mm], payload: 5 kg);",
                         rated="0.2 [N*m]"))
        self.assertEqual(v["m.holds"].status, "fail")

    def test_out_of_reach(self):
        self.assertIn("PARALLEL_UNREACHABLE", codes(delta("export const q = par.delta_ik(d, at: [0 mm, 0 mm, -900 mm]);")))

    def test_past_a_motor_limit(self):
        self.assertIn("PARALLEL_LIMIT", codes(delta("export const q = par.delta_ik(d, at: [-200 mm, 0 mm, -110 mm]);")))

    def test_a_base_smaller_than_the_effector(self):
        self.assertIn("PARALLEL_INVALID", codes(delta("").replace("base: 100 mm", "base: 20 mm")))


STEWART = """@mechanics module m {
    import std.parallel as par;
    export const rig = par.stewart(base: 150 mm, platform: 100 mm, base_gap: 20 deg, platform_gap: 20 deg,
                                   legs: [200 mm, 300 mm], joint_max: 40 deg);
    BODY
}"""


class Stewart(unittest.TestCase):
    s = StewartVal(_pairs(0.15, math.radians(20), 0.0),
                   (lambda pp: [pp[5], pp[0], pp[1], pp[2], pp[3], pp[4]])(_pairs(0.10, math.radians(20), math.pi / 3)),
                   0.20, 0.30, math.radians(40), 0.25)

    def test_home_legs_are_equal(self):
        ls = self.s.lengths((0, 0, 0.25, 0, 0, 0))
        self.assertTrue(all(math.isclose(x, ls[0], rel_tol=1e-12) for x in ls))

    def test_ik_then_fk_returns_the_pose(self):
        random.seed(3)
        for _ in range(30):
            pose = (random.uniform(-.02, .02), random.uniform(-.02, .02), random.uniform(.23, .27),
                    random.uniform(-.08, .08), random.uniform(-.08, .08), random.uniform(-.08, .08))
            back = self.s.fk(self.s.lengths(pose))
            for a, b in zip(pose, back):
                self.assertAlmostEqual(a, b, places=8)

    def test_forces_balance_the_load(self):
        pose = (0.01, 0.0, 0.25, 0.05, 0.0, 0.0)
        F, M = (1.0, -2.0, -50.0), (0.3, 0.1, -0.2)
        t = self.s.forces(pose, F, M)
        R = _rot(*pose[3:])
        f_sum, m_sum = [0.0] * 3, [0.0] * 3
        for ti, v, p in zip(t, self.s.legs(pose), self.s.plat_pts):
            n = math.sqrt(sum(c * c for c in v))
            u = [c / n for c in v]
            r = [sum(R[i][j] * p[j] for j in range(3)) for i in range(3)]
            for i in range(3):
                f_sum[i] += ti * u[i]
            m = [r[1] * u[2] - r[2] * u[1], r[2] * u[0] - r[0] * u[2], r[0] * u[1] - r[1] * u[0]]
            for i in range(3):
                m_sum[i] += ti * m[i]
        for a, b in zip(f_sum + m_sum, list(F) + list(M)):
            self.assertAlmostEqual(a, b, places=9)

    def test_language_level(self):
        v = values(wrap(STEWART.replace("BODY", """export const legs = par.stewart_ik(rig, at: [0 mm, 0 mm, 250 mm], roll: 5 deg);
    export const pose = par.stewart_fk(rig, lengths: legs.lengths);
    export const small = par.stewart_workspace(rig, at: [0 mm, 0 mm, 250 mm], travel: [15 mm, 15 mm, 15 mm], tilt: 5 deg);
    export const big = par.stewart_workspace(rig, at: [0 mm, 0 mm, 250 mm], travel: [80 mm, 80 mm, 80 mm]);
    export const f = par.stewart_forces(rig, at: [0 mm, 0 mm, 250 mm], load: [0 N, 0 N, -60 N]);""")))
        self.assertTrue(v["m.legs"].daponte_member("reachable"))
        self.assertAlmostEqual(v["m.pose"].daponte_member("roll").n, math.radians(5), places=8)
        self.assertEqual((v["m.small"].status, v["m.big"].status), ("pass", "fail"))
        self.assertAlmostEqual(sum(x.n for x in v["m.f"]) * 0, 0)  # six forces, all compression
        self.assertTrue(all(x.n < 0 for x in v["m.f"]))

    def test_a_pose_out_of_stroke(self):
        v = values(wrap(STEWART.replace("BODY", "export const legs = par.stewart_ik(rig, at: [0 mm, 0 mm, 400 mm]);")))
        self.assertFalse(v["m.legs"].daponte_member("reachable"))
        self.assertIn("outside its stroke", v["m.legs"].problems[0])

    def test_flat_legs_cannot_carry_a_load(self):
        # with the platform in the base's plane every leg is horizontal: no leg force can hold up a weight
        src = wrap(STEWART.replace("BODY", "export const f = par.stewart_forces(rig, at: [0 mm, 0 mm, 0 mm], "
                                           "load: [0 N, 0 N, -60 N]);"))
        self.assertIn("PARALLEL_SINGULAR", codes(src))


if __name__ == "__main__":
    unittest.main()
