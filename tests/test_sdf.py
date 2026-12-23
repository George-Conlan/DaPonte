"""SDFormat export (roadmap item 164b). The SDF is read back with a resolver written here from the SDFormat 1.9
frame rules (poses relative_to named frames, a joint turning its child link about its axis), not with Da Ponte's
code, and every tool point it gives must match Da Ponte's own forward kinematics at random joint angles: a chain with
joints about x, y and z, and a tree whose branches are turned at their mounts and hung from other branches."""

import math
import random
import unittest
import xml.etree.ElementTree as ET

from helpers import values, wrap

from daponte import sdf
from daponte.std_mechanics import fk_pose

CHAIN = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("j1", axis: "z", offset: [0 mm, 0 mm, 120 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("j2", axis: "y", offset: [20 mm, 0 mm, 30 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute("j3", axis: "x", offset: [0 mm, 15 mm, 250 mm], lower: -150 deg, upper: 150 deg),
        mech.revolute("j4", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -150 deg, upper: 150 deg),
        mech.revolute("j5", axis: "z", offset: [0 mm, -10 mm, 40 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("j6", axis: "x", offset: [60 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)
    ], tool: [30 mm, 10 mm, 80 mm], tool_axis: "z");
}"""

TREE = """frame body;
@mechanics module m {
    import std.mechanics as mech;
    import std.kinematics as kin;
    fn leg(name: Text, x: Length, y: Length, turn: Angle) -> Branch = kin.branch(name,
        mount: [x, y, 0 mm], rotate: rot_z(turn), tool: [0 mm, 0 mm, -110 mm], joints: [
            mech.revolute("hip", axis: "x", offset: [0 mm, 0 mm, 0 mm], lower: -40 deg, upper: 40 deg),
            mech.revolute("thigh", axis: "y", offset: [10 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),
            mech.revolute("knee", axis: "y", offset: [0 mm, 0 mm, -110 mm], lower: 0 deg, upper: 150 deg)]);
    export const dog = kin.tree(base: body, body_mass: 2 kg, branches: [
        leg("fl", 150 mm, 60 mm, 0 deg), leg("fr", 150 mm, -60 mm, 35 deg),
        leg("bl", -150 mm, 60 mm, 180 deg), leg("br", -150 mm, -60 mm, -120 deg),
        kin.branch("tail", parent: "bl", mount: [0 mm, 5 mm, -20 mm], rotate: rot_x(70 deg),
                   tool: [0 mm, 40 mm, 0 mm], joints: [
            mech.revolute("wag", axis: "z", offset: [0 mm, 0 mm, 15 mm], lower: -60 deg, upper: 60 deg)])]);
}"""


def matmul(A, B):
    return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def rot(axis, a):
    c, s = math.cos(a), math.sin(a)
    x, y, z = axis
    return [[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
            [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
            [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]]


def from_rpy(r, p, y):
    return matmul(rot((0, 0, 1), y), matmul(rot((0, 1, 0), p), rot((1, 0, 0), r)))


class Resolver:
    """Places every named frame of one SDF model in the world, for given joint values."""

    def __init__(self, text: str):
        root = ET.fromstring(text)
        assert root.tag == "sdf" and root.get("version") == "1.9"
        self.model = root.find("model")
        self.items = {}
        for el in self.model:
            if el.tag in ("link", "joint", "frame"):
                assert el.get("name") not in self.items, f"duplicate name {el.get('name')}"
                self.items[el.get("name")] = el

    def pose(self, el):
        p = el.find("pose")
        if p is None:
            return None, (0, 0, 0), from_rpy(0, 0, 0)
        nums = [float(x) for x in (p.text or "0 0 0 0 0 0").split()]
        return p.get("relative_to"), tuple(nums[:3]), from_rpy(*nums[3:])

    def world(self, name, q):
        if name in ("world", "base"):
            return (0.0, 0.0, 0.0), from_rpy(0, 0, 0)
        el = self.items[name]
        rel, t, R = self.pose(el)
        assert rel is not None, f"{name}: every pose here names what it is relative to"
        o0, R0 = self.world(rel, q)
        o = tuple(a + b for a, b in zip(o0, [sum(R0[i][k] * t[k] for k in range(3)) for i in range(3)]))
        Rw = matmul(R0, R)
        if el.tag == "link" and self.items[rel].tag == "joint":  # the joint turns its child link
            j = self.items[rel]
            assert j.find("child").text == name
            if j.get("type") == "revolute":
                axis = tuple(float(x) for x in j.find("axis/xyz").text.split())
                Rw = matmul(Rw, rot(axis, q[rel]))
        return o, Rw


class Chain(unittest.TestCase):
    def test_tool_matches_daponte(self):
        robot = values(wrap(CHAIN))["m.arm"]
        text = sdf.chain(robot, "arm")
        res = Resolver(text)
        names = [j.name for j in robot.joints]
        rng = random.Random(7)
        for _ in range(25):
            q = [rng.uniform(j.lower.n, j.upper.n) for j in robot.joints]
            want = fk_pose(robot, q)[0]
            got = res.world("tool", dict(zip(names, q)))[0]
            self.assertLess(math.dist(want, got), 1e-9)

    def test_structure(self):
        robot = values(wrap(CHAIN))["m.arm"]
        root = ET.fromstring(sdf.chain(robot, "arm"))
        model = root.find("model")
        self.assertEqual(model.get("name"), "arm")
        joints = model.findall("joint")
        self.assertEqual([j.get("name") for j in joints], ["base_to_world"] + [f"j{k}" for k in range(1, 7)])
        self.assertEqual(joints[0].find("parent").text, "world")
        for j in joints[1:]:
            self.assertIn(j.find("parent").text, {"base"} | {f"j{k}_link" for k in range(1, 7)})  # links, not frames
            lim = j.find("axis/limit")
            self.assertLess(float(lim.find("lower").text), float(lim.find("upper").text))
        for link in model.findall("link"):
            self.assertGreater(float(link.find("inertial/mass").text), 0)


class Tree(unittest.TestCase):
    def test_every_tip_matches_daponte(self):
        tree = values(wrap(TREE))["m.dog"]
        res = Resolver(sdf.tree(tree, "dog"))
        names = [f"{b.name}.{j.name}" for b, j in tree.movable]
        rng = random.Random(11)
        for _ in range(20):
            q = [rng.uniform(j.lower.n, j.upper.n) for _, j in tree.movable]
            frames = tree.frames(q)
            for b in tree.branches:
                got = res.world(b.name + "_tool", dict(zip(names, q)))[0]
                self.assertLess(math.dist(frames[b.name][3], got), 1e-9, b.name)

    def test_rpy_round_trip(self):
        rng = random.Random(3)
        for _ in range(200):
            r, p, y = rng.uniform(-3, 3), rng.uniform(-1.5, 1.5), rng.uniform(-3, 3)
            R = from_rpy(r, p, y)
            R2 = from_rpy(*sdf.rpy(R))
            self.assertLess(max(abs(R[i][k] - R2[i][k]) for i in range(3) for k in range(3)), 1e-12)
        R = from_rpy(0.3, math.pi / 2, -0.2)  # gimbal lock: a different split, the same rotation
        R2 = from_rpy(*sdf.rpy(R))
        self.assertLess(max(abs(R[i][k] - R2[i][k]) for i in range(3) for k in range(3)), 1e-9)


if __name__ == "__main__":
    unittest.main()
