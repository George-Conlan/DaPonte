"""URDF export and backend conventions (roadmap item 47; spec B01, B02). The URDF is checked
independently by loading it into MuJoCo, which has its own URDF reader."""

import math
import unittest
import xml.etree.ElementTree as ET

from helpers import values, wrap

from daponte import std_sim

ARM = wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const servo = mech.motor(continuous: 0.5 [N*m], max_speed: 300 [deg/s]);
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("turn", axis: "z", offset: [0 mm, 0 mm, 40 mm], lower: -90 deg, upper: 90 deg,
                      mass: 0.2 kg, motor: servo, transmission: mech.transmission(ratio: 2, efficiency: 0.9)),
        mech.prismatic("lift", axis: "z", offset: [0 mm, 0 mm, 60 mm], lower: 0 mm, upper: 100 mm, mass: 0.3 kg),
        mech.fixed("mount", offset: [40 mm, 0 mm, 0 mm], mass: 0.05 kg),
        mech.revolute("wrist", axis: "y", offset: [80 mm, 0 mm, 0 mm], lower: -45 deg, upper: 135 deg,
                      mass: 0.1 kg, com: [30 mm, 0 mm, 0 mm])
    ], tool: [60 mm, 0 mm, 10 mm]);
    export const q = mech.q(arm, turn: 35 deg, lift: 42 mm, wrist: 70 deg);
    export const tip = mech.fk(arm, q);
}""")


class Urdf(unittest.TestCase):
    def setUp(self):
        self.v = values(ARM)
        self.text = std_sim.urdf(self.v["m.arm"], "arm")
        self.root = ET.fromstring(self.text)

    def test_structure(self):
        joints = {j.get("name"): j for j in self.root.iter("joint")}
        self.assertEqual([j.get("type") for j in joints.values()], ["revolute", "prismatic", "fixed", "revolute", "fixed"])
        self.assertEqual(joints["wrist"].find("axis").get("xyz"), "0 1 0")
        self.assertEqual(joints["mount"].find("origin").get("xyz"), "0.04 0 0")
        link = next(lk for lk in self.root.iter("link") if lk.get("name") == "wrist_link")
        self.assertEqual(link.find("inertial/origin").get("xyz"), "0.03 0 0")
        self.assertEqual(link.find("inertial/mass").get("value"), "0.1")

    def test_B02_angles_are_converted_per_field(self):
        turn = next(j for j in self.root.iter("joint") if j.get("name") == "turn").find("limit")
        self.assertAlmostEqual(float(turn.get("lower")), -math.pi / 2, places=8)
        lift = next(j for j in self.root.iter("joint") if j.get("name") == "lift").find("limit")
        self.assertAlmostEqual(float(lift.get("upper")), 0.1, places=9)  # a length stays a length, in metres
        self.assertAlmostEqual(float(turn.get("effort")), 0.5 * 2 * 0.9, places=9)
        self.assertAlmostEqual(float(turn.get("velocity")), math.radians(300) / 2, places=7)  # rad/s at the joint (9 significant figures)
        mj = std_sim.mjcf(self.v["m.arm"])
        self.assertIn('range="-1.57079633 1.57079633"', mj)

    def test_unknown_limits_say_so(self):
        self.assertIn("effort/velocity 0: not known", self.text)

    @unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
    def test_mujoco_reads_the_urdf_and_agrees_on_fk(self):
        import mujoco

        text = self.text.replace("<robot name=\"arm\">",
                                 "<robot name=\"arm\"><mujoco><compiler fusestatic=\"false\"/></mujoco>")
        model = mujoco.MjModel.from_xml_string(text)
        data = mujoco.MjData(model)
        data.qpos[:] = [x.n for x in self.v["m.q"]]
        mujoco.mj_kinematics(model, data)
        tool = data.xpos[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "tool")]
        for a, b in zip((c.n for c in self.v["m.tip"].xyz), tool):
            self.assertAlmostEqual(a, b, places=9)


@unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
class Pendulum(unittest.TestCase):
    def test_B01_pendulum_geometry_mass_and_period(self):
        import mujoco

        v = values(wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const p = mech.chain(base: base, joints: [
        mech.revolute("hinge", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg,
                      mass: 1 kg, com: [500 mm, 0 mm, 0 mm])
    ], tool: [500 mm, 0 mm, 0 mm]);
}"""))
        model = mujoco.MjModel.from_xml_string(std_sim.urdf(v["m.p"], "pendulum"))
        self.assertAlmostEqual(model.body_mass[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "hinge_link")], 1.0)
        data = mujoco.MjData(model)
        hang = math.pi / 2  # +90° about y turns the +x arm straight down
        data.qpos[0] = hang + math.radians(4)
        crossings, last = [], data.qpos[0] - hang
        while data.time < 6.0:
            mujoco.mj_step(model, data)
            now = data.qpos[0] - hang
            if last > 0 >= now:
                crossings.append(data.time)
            last = now
        period = (crossings[-1] - crossings[0]) / (len(crossings) - 1)
        self.assertAlmostEqual(period, 2 * math.pi * math.sqrt(0.5 / 9.80665), delta=0.01)


if __name__ == "__main__":
    unittest.main()
