"""std.dynamics (roadmap item 44; spec 9.4, 6.5): inverse and forward dynamics, mass matrix, Jacobian
and conditioning. Checked against closed forms and, independently, against MuJoCo."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_dynamics as dyn
from daponte import std_sim

ARM = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.dynamics as dyn;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("yaw", axis: "z", offset: [0 mm, 0 mm, 50 mm], lower: -180 deg, upper: 180 deg,
                      mass: 0.3 kg, com: [0 mm, 0 mm, 20 mm]),
        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 40 mm], lower: -120 deg, upper: 120 deg,
                      mass: 0.5 kg, com: [90 mm, 5 mm, 0 mm]),
        mech.revolute("elbow", axis: "y", offset: [180 mm, 0 mm, 0 mm], lower: -150 deg, upper: 150 deg,
                      mass: 0.25 kg, com: [70 mm, 0 mm, -3 mm])
    ], tool: [140 mm, 0 mm, 0 mm]);
    export const q = [20 deg, -35 deg, 60 deg];
"""


def model(body: str) -> str:
    return wrap(ARM + body + "\n}")


def floats(qs):
    return [x.n for x in qs]


class ClosedForm(unittest.TestCase):
    def pendulum(self, body: str):
        return values(wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.dynamics as dyn;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("hinge", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg,
                      mass: 2 kg, com: [300 mm, 0 mm, 0 mm])
    ], tool: [300 mm, 0 mm, 0 mm]);
""" + body + "\n}"))

    def test_pendulum_inverse_dynamics(self):
        v = self.pendulum("export const t = dyn.inverse(arm, [0 deg], [0 [deg/s]], [4 [rad/s^2]]);")
        # m L² α  -  m g L  (gravity pulls the +x mass down, which is +y torque; the motor opposes it)
        self.assertAlmostEqual(v["m.t"][0].n, 2 * 0.09 * 4 - 2 * 9.80665 * 0.3, places=9)

    def test_static_inverse_dynamics_is_gravity(self):
        v = values(model("export const a = dyn.inverse(arm, q, [0 [deg/s], 0 [deg/s], 0 [deg/s]], "
                         "[0 [rad/s^2], 0 [rad/s^2], 0 [rad/s^2]], payload: 0.05 kg);\n"
                         "export const b = mech.gravity_torques(arm, q, payload: 0.05 kg);"))
        for x, y in zip(floats(v["m.a"]), floats(v["m.b"])):
            self.assertAlmostEqual(x, y, places=10)

    def test_forward_undoes_inverse(self):
        v = values(model("export const t = dyn.inverse(arm, q, [10 [deg/s], -20 [deg/s], 30 [deg/s]], "
                         "[1 [rad/s^2], -2 [rad/s^2], 3 [rad/s^2]]);\n"
                         "export const acc = dyn.forward(arm, q, [10 [deg/s], -20 [deg/s], 30 [deg/s]], t);"))
        for got, want in zip(floats(v["m.acc"]), (1, -2, 3)):
            self.assertAlmostEqual(got, want, places=8)

    def test_mass_matrix_is_symmetric_positive(self):
        v = values(model("export const mm = dyn.mass_matrix(arm, q);"))
        mm = [[x.n for x in row] for row in v["m.mm"]]
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(mm[i][j], mm[j][i], places=12)
        self.assertGreater(min(dyn._sym_eigen(mm)), 0)


class Conditioning(unittest.TestCase):
    def test_length_scale_is_required(self):
        self.assertEqual(check_text(model("const c = dyn.condition(arm, q);")).diags.codes(), ["ARGUMENT_MISSING"])

    def test_condition_and_manipulability(self):
        v = values(model("export const c = dyn.condition(arm, q, length_scale: 100 mm);\n"
                         "export const w = dyn.manipulability(arm, q, length_scale: 100 mm);\n"
                         "export const c2 = dyn.condition(arm, q, length_scale: 1 m);\n"
                         "export const j = dyn.jacobian(arm, q, length_scale: 100 mm);"))
        self.assertGreater(v["m.c"].n, 1)
        self.assertGreater(v["m.w"].n, 0)
        self.assertNotAlmostEqual(v["m.c"].n, v["m.c2"].n)  # the declared scale matters, so it must be declared
        self.assertEqual((len(v["m.j"]), len(v["m.j"][0])), (6, 3))

    def test_aligned_axes_are_a_singularity(self):
        src = wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.dynamics as dyn;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("a", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, mass: 1 kg),
        mech.revolute("b", axis: "z", offset: [0 mm, 0 mm, 10 mm], lower: -90 deg, upper: 90 deg, mass: 1 kg)
    ], tool: [0 mm, 0 mm, 50 mm]);
    export const w = dyn.manipulability(arm, [0 deg, 0 deg], length_scale: 100 mm);
    export const c = dyn.condition(arm, [0 deg, 0 deg], length_scale: 100 mm);
}""")
        r = check_text(src)
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["SINGULAR_CONFIGURATION"])

    def test_wrong_inputs(self):
        self.assertEqual(check_text(model("const t = dyn.inverse(arm, q, [0 deg, 0 deg, 0 deg], "
                                          "[0 [rad/s^2], 0 [rad/s^2], 0 [rad/s^2]]);")).diags.codes(),
                         ["TYPE_MISMATCH"])
        self.assertEqual(check_text(model("const t = dyn.mass_matrix(arm, [0 deg, 0 deg]);")).diags.codes(),
                         ["JOINT_COUNT_MISMATCH"])


@unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
class AgainstMuJoCo(unittest.TestCase):
    """Independent check: MuJoCo's inverse dynamics and mass matrix on the exported model."""

    @staticmethod
    def _full_m(mujoco, mdl, d, out):
        try:
            mujoco.mj_fullM(mdl, d, out)  # MuJoCo 4
        except TypeError:
            mujoco.mj_fullM(mdl, out, d.qM)  # MuJoCo 3

    def test_inverse_dynamics_and_mass_matrix_match(self):
        import mujoco

        v = values(model(""))
        robot, q = v["m.arm"], floats(v["m.q"])
        qd, qdd = [0.4, -0.7, 1.1], [1.5, -2.0, 0.8]
        mdl = mujoco.MjModel.from_xml_string(std_sim.mjcf(robot))
        d = mujoco.MjData(mdl)
        d.qpos[:], d.qvel[:], d.qacc[:] = q, qd, qdd
        mujoco.mj_inverse(mdl, d)
        ours = dyn.rnea(robot, q, qd, qdd)
        for i in range(3):  # MuJoCo adds the exported armature and joint damping; tiny link inertias are 1e-9
            theirs = d.qfrc_inverse[i] - std_sim.ARMATURE * qdd[i] - std_sim.DAMPING * qd[i]
            self.assertAlmostEqual(ours[i], theirs, delta=1e-6)
        full = [[0.0] * 3 for _ in range(3)]
        import numpy as np
        mf = np.zeros((3, 3))
        self._full_m(mujoco, mdl, d, mf)
        ours_m = dyn.mass_matrix(robot, q)
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(ours_m[i][j] + (std_sim.ARMATURE if i == j else 0), mf[i][j], delta=1e-6)
        del full


if __name__ == "__main__":
    unittest.main()
