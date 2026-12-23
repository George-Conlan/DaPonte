"""Humanoids (roadmap item 166). The body against Winter's table; centroidal momentum against MuJoCo's own subtree
momenta for the same model, floating and moving at random; a rigid spin against the closed form k = I_G w; and the
capture point against a simulated linear inverted pendulum, which stops exactly when the point is inside the feet."""

import math
import random
import unittest

from helpers import check_text, evaluate, values, wrap, needs_sim

from daponte import std_humanoid as Hm
from daponte.std_kinematics import mjcf

ZERO = ", ".join(["0 deg"] * 20)
BODY = """frame pelvis;
@mechanics module m {
    import std.humanoid as hum;
    import std.kinematics as kin;
    export const body = hum.humanoid(base: pelvis, height: 1.6 m, mass: 55 kg);
    BODY
}"""


def src(body="export const z = 1;"):
    return wrap(BODY.replace("BODY", body))


def tree():
    return values(src())["m.body"]


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Body(unittest.TestCase):
    def test_winter(self):
        t = tree()
        masses = [t.body_mass] + [j.mass.n for b in t.branches for j in b.joints]
        self.assertAlmostEqual(sum(masses), 55.0, places=9)  # the shares add up to the whole body
        self.assertEqual(len(t.movable), 20)
        # standing straight, the soles are (thigh + shank + ankle height) = 0.530 of the height below the hips
        tips = t.frames([0.0] * 20)
        self.assertAlmostEqual(tips["left_leg"][3][2], -0.530 * 1.6, places=9)
        # the centre of mass by hand from the table: each segment's mass at its centre
        H, M = 1.6, 55.0
        z = (0.497 * M * 0.5 * 0.288 * H
             + 2 * (0.100 * M * -0.433 * 0.245 * H + 0.0465 * M * -(0.245 + 0.433 * 0.246) * H
                    + 0.0145 * M * -(0.491 + 0.039 / 2) * H)
             + 2 * (0.028 * M * (0.288 - 0.436 * 0.186) * H
                    + 0.022 * M * (0.288 - 0.186 - 0.682 * 0.146) * H)
             + 0.081 * M * (0.288 + 0.5 * 0.182) * H) / M
        c = Hm.centroidal(t, [0.0] * 20)[0]
        self.assertAlmostEqual(c[2], z, places=9)
        self.assertAlmostEqual(c[1], 0.0, places=12)  # left and right mirror each other
        self.assertTrue(0.54 < (c[2] + 0.530 * H) / H < 0.60)  # as in people: a little above half the height


class Centroidal(unittest.TestCase):
    @needs_sim
    def test_matches_mujoco(self):
        import mujoco
        import numpy as np

        t = tree()
        model = mujoco.MjModel.from_xml_string(mjcf(t, floating=True, height=1.0))
        data = mujoco.MjData(model)
        base = model.body("base").id
        names = [f"{b.name}.{j.name}" for b, j in t.movable]
        rng = random.Random(3)
        for _ in range(6):
            q = [rng.uniform(j.lower.n, j.upper.n) * 0.6 for _, j in t.movable]
            qd = [rng.uniform(-2, 2) for _ in q]
            vb = [rng.uniform(-1, 1) for _ in range(3)]
            wb = [rng.uniform(-1, 1) for _ in range(3)]
            data.qpos[:] = 0
            data.qvel[:] = 0
            data.qpos[2] = 1.0
            data.qpos[3] = 1.0  # identity orientation: local and world angular velocity agree
            data.qvel[0:3] = vb
            data.qvel[3:6] = wb
            for name, a, r in zip(names, q, qd):
                jid = model.joint(name).id
                data.qpos[model.jnt_qposadr[jid]] = a
                data.qvel[model.jnt_dofadr[jid]] = r
            mujoco.mj_forward(model, data)
            mujoco.mj_subtreeVel(model, data)
            c, cd, p, k, IG, avg, m = Hm.centroidal(t, q, qd, vb, wb)
            total = model.body_subtreemass[base]
            self.assertAlmostEqual(total, m, delta=1e-3)  # MuJoCo adds tiny masses to massless links
            got_c = data.subtree_com[base] - np.array([0, 0, 1.0])
            np.testing.assert_allclose(got_c, c, atol=2e-5)
            np.testing.assert_allclose(data.subtree_linvel[base] * total, p, atol=2e-3)
            np.testing.assert_allclose(data.subtree_angmom[base], k, atol=2e-4)

    def test_a_rigid_spin(self):
        # joints still, the whole body spinning at w: k = I_G w, so the average angular velocity is w itself
        t = tree()
        q = [0.1 * (i % 5 - 2) for i in range(20)]
        w = [0.3, -0.2, 1.1]
        c, cd, p, k, IG, avg, m = Hm.centroidal(t, q, None, (0, 0, 0), w)
        for a, b in zip(avg, w):
            self.assertAlmostEqual(a, b, places=6)
        # and the centre of mass moves with the spin about the base origin: c' = w x c
        cross = [w[1] * c[2] - w[2] * c[1], w[2] * c[0] - w[0] * c[2], w[0] * c[1] - w[1] * c[0]]
        for a, b in zip(cd, cross):
            self.assertAlmostEqual(a, b, places=6)

    def test_linear_momentum_is_mass_times_com_velocity(self):
        t = tree()
        rng = random.Random(9)
        q = [rng.uniform(-0.3, 0.3) for _ in range(20)]
        qd = [rng.uniform(-1, 1) for _ in range(20)]
        h = 1e-5
        c1 = Hm.centroidal(t, [a + h * b for a, b in zip(q, qd)])[0]
        c0 = Hm.centroidal(t, [a - h * b for a, b in zip(q, qd)])[0]
        _, cd, p, _, _, _, m = Hm.centroidal(t, q, qd)
        for a, b, x in zip(c1, c0, p):
            self.assertAlmostEqual((a - b) / (2 * h) * m, x, places=6)


class Balance(unittest.TestCase):
    def pendulum_stops(self, c, v, z, poly_x):
        """Simulate x'' = w^2 (x - p) with the zero-moment point p held at the best place in [lo, hi]."""
        w = math.sqrt(Hm.G / z)
        lo, hi = poly_x
        x, xd, dt = c, v, 1e-4
        for _ in range(int(4.0 / dt)):
            xi = x + xd / w
            p = min(max(xi, lo), hi)  # put the ZMP under the capture point if the foot reaches it
            xd += w * w * (x - p) * dt
            x += xd * dt
            if abs(xd) < 1e-3 and lo <= x <= hi:
                return True
            if abs(x) > 2:
                return False
        return False

    def test_capture_point_agrees_with_the_pendulum(self):
        t = tree()
        q = [0.0] * 20
        pts, z0 = Hm.soles(t, q, ["left_leg", "right_leg"])
        lo, hi = min(p[0] for p in pts), max(p[0] for p in pts)
        c = Hm.centroidal(t, q)[0]
        for v in (-0.6, -0.3, 0.0, 0.3, 0.45, 0.55, 0.8):
            xi, poly, cc, z, w, m = Hm.capture(t, q, ["left_leg", "right_leg"], (v, 0.0))
            inside = Hm.signed_distance(xi, poly) >= 0
            self.assertEqual(inside, self.pendulum_stops(c[0], v, c[2] - z0, (lo, hi)), v)

    def test_the_push_it_survives(self):
        t = tree()
        q = [0.0] * 20
        xi, poly, c, z, w, m = Hm.capture(t, q, ["left_leg", "right_leg"], (0.0, 0.0))
        toe = max(p[0] for p in poly)
        J = m * w * (toe - 0.01 - c[0])  # the impulse that puts the capture point 10 mm inside the toes
        for scale, want in ((0.98, "pass"), (1.02, "fail")):
            v = values(src(f'export const s = hum.push_check(body, [{ZERO}], stance: ["left_leg", "right_leg"], '
                           f'impulse: {J * scale:.6f} [N*s], direction: 0 deg);'))
            self.assertEqual(v["m.s"].status, want, scale)
        # on one foot the polygon is narrower sideways: a push that two feet take, one foot cannot
        two = values(src(f'export const s = hum.push_check(body, [{ZERO}], stance: ["left_leg", "right_leg"], '
                         'impulse: 8 [N*s], direction: 90 deg);'))["m.s"]
        one = values(src(f'export const s = hum.push_check(body, [{ZERO}], stance: ["left_leg"], '
                         'impulse: 8 [N*s], direction: -90 deg);'))["m.s"]
        self.assertEqual((two.status, one.status), ("pass", "fail"))
        self.assertIn("must step", one.message)


class Language(unittest.TestCase):
    def test_works_with_std_kinematics(self):
        v = values(src(f"export const c = kin.com(body, [{ZERO}]);\n"
                       f"export const k = hum.centroidal(body, [{ZERO}]);"))
        com = v["m.c"]
        mine = Hm.centroidal(v["m.body"], [0.0] * 20)[0]
        got = [x.n for x in (com.xyz if hasattr(com, "xyz") else com)]
        for a, b in zip(got, mine):
            self.assertAlmostEqual(a, b, places=9)

    def test_refusals(self):
        self.assertIn("HUMANOID_INVALID", codes(src('export const c = hum.centroidal(body, [0 deg, 0 deg]);')))
        self.assertIn("HUMANOID_INVALID", codes(src(f'export const s = hum.capture_check(body, [{ZERO}], '
                                                    'stance: ["tail"]);')))
        self.assertIn("HUMANOID_INVALID", codes(wrap('frame p;\n@mechanics module m {\nimport std.humanoid as hum;\n'
                                                     'export const b = hum.humanoid(base: p, height: 5 m, '
                                                     'mass: 50 kg);\n}')))
        self.assertIn("TYPE_MISMATCH", codes(src(f'export const s = hum.push_check(body, [{ZERO}], stance: '
                                                 '["left_leg"], impulse: 15 N, direction: 0 deg);')))


if __name__ == "__main__":
    unittest.main()
