"""Kinematic trees (roadmap item 114): branching robots (legs on a body, a gripper's fingers on an arm),
with tip positions and cross-branch gravity torques checked against MuJoCo on the generated model."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_sim

HIP = 'mech.revolute("hip", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -60 deg, upper: 60 deg, mass: 20 g, com: [10 mm, 0 mm, 0 mm])'
KNEE = 'mech.revolute("knee", axis: "y", offset: [40 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, mass: 30 g, com: [30 mm, 0 mm, 0 mm])'
FINGER = 'mech.revolute("curl", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -45 deg, upper: 45 deg, mass: 5 g, com: [10 mm, 0 mm, 0 mm])'


def model(body: str, branches: str | None = None) -> str:
    branches = branches or f"""
        kin.branch("left", mount: [50 mm, 40 mm, 0 mm], joints: [{HIP}, {KNEE}], tool: [60 mm, 0 mm, 0 mm]),
        kin.branch("right", mount: [50 mm, -40 mm, 0 mm], rotate: rot_z(180 deg), joints: [{HIP}, {KNEE}],
                   tool: [60 mm, 0 mm, 0 mm]),
        kin.branch("arm", mount: [0 mm, 0 mm, 30 mm], joints: [{HIP.replace('"hip"', '"turn"')}, {KNEE.replace('"knee"', '"lift"')}],
                   tool: [80 mm, 0 mm, 0 mm]),
        kin.branch("finger_a", parent: "arm", mount: [0 mm, 10 mm, 0 mm], joints: [{FINGER}], tool: [20 mm, 0 mm, 0 mm]),
        kin.branch("finger_b", parent: "arm", mount: [0 mm, -10 mm, 0 mm], joints: [{FINGER}], tool: [20 mm, 0 mm, 0 mm])"""
    return wrap(f"""frame body;
export @mechanics module bot {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    export const robot = kin.tree(base: body, branches: [{branches}
    ]);
    {body}
}}""")


Q = "[10 deg, 20 deg, -15 deg, 30 deg, 25 deg, -40 deg, 10 deg, -20 deg]"


class Trees(unittest.TestCase):
    def test_tips_follow_mounts_rotations_and_parents(self):
        v = values(model(f"export const feet = kin.tips(robot, {Q});\n    export const zero = kin.tips(robot, "
                         "[0 deg, 0 deg, 0 deg, 0 deg, 0 deg, 0 deg, 0 deg, 0 deg]);"))
        zero = [[c.n for c in p.xyz] for p in v["bot.zero"]]
        self.assertEqual([round(c, 9) for c in zero[0]], [0.15, 0.04, 0.0])  # 50 + 40 + 60 mm along +x
        self.assertEqual([round(c, 9) for c in zero[1]], [-0.05, -0.04, 0.0])  # turned round: 50 - 40 - 60 mm
        self.assertEqual([round(c, 9) for c in zero[3]], [0.14, 0.01, 0.03])  # finger on the arm's tool frame

    @unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
    def test_tips_and_gravity_match_mujoco(self):
        import mujoco

        from daponte import std_kinematics
        v = values(model(f"export const feet = kin.tips(robot, {Q});\n    export const hold = "
                         f"kin.gravity_torques(robot, {Q});"))
        tree = v["bot.robot"]
        q = [math.radians(a) for a in (10, 20, -15, 30, 25, -40, 10, -20)]
        m = mujoco.MjModel.from_xml_string(std_kinematics.mjcf(tree))
        d = mujoco.MjData(m)
        for name, a in zip(tree.names, q):
            d.qpos[m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, name)]] = a
        mujoco.mj_forward(m, d)
        for b, p in zip(tree.branches, v["bot.feet"]):
            site = d.site_xpos[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, b.name + "_tip")]
            self.assertLess(math.dist([c.n for c in p.xyz], site), 1e-9, b.name)
        for name, t in zip(tree.names, v["bot.hold"]):
            dof = m.jnt_dofadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, name)]
            self.assertAlmostEqual(t.n, d.qfrc_bias[dof], delta=1e-6, msg=name)  # the arm's lift carries the fingers

    def test_ik_moves_one_branch(self):
        v = values(model("const start = [0 deg, 0 deg, 0 deg, 0 deg, 0 deg, 0 deg, 0 deg, 0 deg];\n"
                         "    export const step = kin.ik(robot, \"left\", point(140.746 mm, 73.034 mm, -20 mm, frame: body), start);\n"
                         "    export const foot = match step { ok(q) => kin.tip(robot, \"left\", q), "
                         "err(why) => point(0 mm, 0 mm, 0 mm, frame: body) };"))
        self.assertTrue(v["bot.step"].ok, v["bot.step"].value)
        self.assertLess(math.dist([c.n for c in v["bot.foot"].xyz], (0.140746, 0.073034, -0.02)), 1e-4)
        self.assertEqual([round(a.n, 12) for a in v["bot.step"].value[2:]], [0.0] * 6)  # other branches unmoved

    def test_structure_is_checked(self):
        bad_parent = model("", f'kin.branch("finger", parent: "arm", joints: [{FINGER}], tool: [20 mm, 0 mm, 0 mm]),\n'
                               f'        kin.branch("arm", joints: [{HIP}], tool: [80 mm, 0 mm, 0 mm])')
        self.assertEqual(check_text(bad_parent).diags.codes(), ["KIN_TREE_INVALID"])
        self.assertEqual(check_text(model("const f = kin.tips(robot, [1 deg]);")).diags.codes(),
                         ["JOINT_COUNT_MISMATCH"])
        self.assertEqual(check_text(model(f'const f = kin.tip(robot, "tail", {Q});')).diags.codes(),
                         ["KIN_TREE_INVALID"])
        r = check_text(model(f'export const f = kin.tips(robot, {Q.replace("20 deg", "95 deg", 1)});'))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["JOINT_LIMIT"])


if __name__ == "__main__":
    unittest.main()
