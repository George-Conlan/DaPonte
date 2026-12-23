"""ROS 2 description packages (roadmap item 120): URDF with ros2_control, SRDF groups, controller config and a
launch file. ROS itself is not needed for the tests: MuJoCo's URDF reader checks the kinematics against Da Ponte's,
YAML is parsed, and the launch file is compiled."""

import contextlib
import io
import math
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, values, needs_yaml

from daponte import ros2, std_sim
from daponte.cli import main

import test_kinematic_trees as trees

Q8 = [10, 20, -15, 30, 25, -40, 10, -20]


def tree_src(extra: str = "") -> str:
    body = (f"export const feet = kin.tips(robot, {trees.Q});\n"
            "}\nexport @library module out {\n    import std.system as sys;\n"
            f'    export const pkg = sys.ros2(mechanics: bot.robot, package: "bot_description", rate: 200 Hz);{extra}')
    return trees.model(body)


def mujoco_tips(urdf_text: str, names: list, q: list, tools: list) -> list:
    import mujoco

    xml = urdf_text.replace("<robot name=", "<robot name=", 1)
    xml = xml.replace("<link name=\"base_link\"/>",
                      '<mujoco><compiler fusestatic="false" discardvisual="false"/></mujoco>\n  <link name="base_link"/>', 1)
    m = mujoco.MjModel.from_xml_string(xml)
    d = mujoco.MjData(m)
    for n, a in zip(names, q):
        d.qpos[m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n)]] = a
    mujoco.mj_forward(m, d)
    return [d.xpos[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, t)] for t in tools]


class Ros2(unittest.TestCase):
    @unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
    def test_tree_urdf_matches_daponte_kinematics(self):
        v = values(tree_src())
        pkg = v["out.pkg"]
        text = ros2.urdf(pkg.mech, pkg.name)
        names = [n for n, _ in ros2.joints_of(pkg.mech)]
        tools = [ros2.ros_name(b.name + "_tool") for b in pkg.mech.branches]
        got = mujoco_tips(text, names, [math.radians(a) for a in Q8], tools)
        for p, g, b in zip(v["bot.feet"], got, pkg.mech.branches):
            self.assertLess(math.dist([c.n for c in p.xyz], g), 1e-7, b.name)

    @unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
    def test_serial_urdf_matches_too(self):
        src = """module t {
frame base;
export @mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg, mass: 100 g),
        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, mass: 80 g)
    ], tool: [150 mm, 0 mm, 0 mm]);
    export const tip = mech.fk(arm, [30 deg, -20 deg]);
}
module out { import std.system as sys; export const pkg = sys.ros2(mechanics: m.arm, package: "arm_description"); }
}"""
        v = values(src)
        pkg = v["out.pkg"]
        got = mujoco_tips(ros2.urdf(pkg.mech, pkg.name), ["shoulder", "elbow"], [math.radians(30), math.radians(-20)],
                          ["tool"])
        self.assertLess(math.dist([c.n for c in v["m.tip"].xyz], got[0]), 1e-7)

    @needs_yaml
    def test_package_files(self):
        import yaml

        v = values(tree_src())
        files = ros2.files(v["out.pkg"].mech, "bot_description", 200)
        self.assertEqual(sorted(files), ["CMakeLists.txt", "config/controllers.yaml", "launch/bot_description.launch.py",
                                         "package.xml", "srdf/bot_description.srdf", "urdf/bot_description.urdf"])
        cfg = yaml.safe_load(files["config/controllers.yaml"])
        self.assertEqual(cfg["controller_manager"]["ros__parameters"]["update_rate"], 200)
        self.assertEqual(len(cfg["joint_trajectory_controller"]["ros__parameters"]["joints"]), 8)
        compile(files["launch/bot_description.launch.py"], "launch.py", "exec")
        self.assertEqual(files["srdf/bot_description.srdf"].count("<group "), 5)  # one per branch
        self.assertIn("mock_components/GenericSystem", files["urdf/bot_description.urdf"])
        self.assertIn('<joint name="finger_a_curl">', files["urdf/bot_description.urdf"])  # ROS names have no dots

    def test_build_writes_the_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "bot.dp"
            f.write_text(tree_src(), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["build", str(f), "--out", tmp]), 0)
            self.assertTrue((Path(tmp) / "bot_description" / "urdf" / "bot_description.urdf").is_file())

    def test_package_names_follow_ros_rules(self):
        self.assertEqual(check_text(tree_src().replace('"bot_description"', '"Bot-Description"')).diags.codes(),
                         ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
