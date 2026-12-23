"""Importing a URDF (roadmap item 174): mech.from_urdf reads the chain from the root link to the tip into a
std.mechanics robot whose tool point matches the URDF's own kinematics at any joint values, with the URDF's fixed
rotations pushed down the chain; a negative axis becomes positive with a warning; masses come from <inertial>;
branching files need a tip; odd axes and joint types are refused by name; the file is an input of the build."""

import math
import random
import tempfile
import unittest
from pathlib import Path

from helpers import evaluate

from daponte import urdf_import as U
from daponte.driver import check_file
from daponte.std_mechanics import fk_frame

ARM = """<robot name="test_arm">
  <link name="base"/>
  <link name="l1"><inertial><mass value="1.2"/><origin xyz="0 0 0.05"/>
    <inertia ixx="0.01" ixy="0" ixz="0" iyy="0.02" iyz="0" izz="0.03"/></inertial></link>
  <link name="l2"/><link name="l3"/><link name="tool0"/>
  <joint name="yaw" type="revolute"><parent link="base"/><child link="l1"/><origin xyz="0 0 0.1"/>
    <axis xyz="0 0 1"/><limit lower="-3" upper="3"/></joint>
  <joint name="pitch" type="revolute"><parent link="l1"/><child link="l2"/>
    <origin xyz="0 0.02 0.08" rpy="1.5707963267948966 0 0"/><axis xyz="0 0 -1"/><limit lower="-2" upper="1"/></joint>
  <joint name="elbow" type="revolute"><parent link="l2"/><child link="l3"/>
    <origin xyz="0.2 0 0" rpy="0 0 1.5707963267948966"/><axis xyz="0 0 1"/><limit lower="-2" upper="2"/></joint>
  <joint name="flange" type="fixed"><parent link="l3"/><child link="tool0"/>
    <origin xyz="0 -0.15 0.01" rpy="0 1.5707963267948966 0"/></joint>
</robot>"""

# the same arm by the URDF's own rules: origin (xyz, then rpy), then a turn about the axis, link by link
CHAIN = [((0, 0, 0.1), (0, 0, 0), (0, 0, 1)), ((0, 0.02, 0.08), (math.pi / 2, 0, 0), (0, 0, -1)),
         ((0.2, 0, 0), (0, 0, math.pi / 2), (0, 0, 1)), ((0, -0.15, 0.01), (0, math.pi / 2, 0), None)]


def _about(a, q):
    x, y, z = a
    c, s, k = math.cos(q), math.sin(q), 1 - math.cos(q)
    return ((c + x * x * k, x * y * k - z * s, x * z * k + y * s), (y * x * k + z * s, c + y * y * k, y * z * k - x * s),
            (z * x * k - y * s, z * y * k + x * s, c + z * z * k))


def urdf_tip(qs):
    R, p = ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, 0, 0)
    for (xyz, rpy, ax), q in zip(CHAIN, list(qs) + [0]):
        p = tuple(a + b for a, b in zip(p, U._mv(R, xyz)))
        R = U._mm(R, U._rpy(*rpy))
        if ax:
            R = U._mm(R, _about(ax, q))
    return p


class Read(unittest.TestCase):
    def test_same_robot(self):
        imp = U.read(ARM)
        self.assertEqual([(j.name, j.kind, j.axis, j.flipped) for j in imp.joints],
                         [("yaw", "revolute", "z", False), ("pitch", "revolute", "y", False),
                          ("elbow", "revolute", "y", True), ("flange", "fixed", "z", False)])
        robot = U.to_robot(imp, None)
        rnd = random.Random(7)
        for _ in range(100):
            qs = [rnd.uniform(-1.5, 1.0) for _ in range(3)]
            daponte_q = [-q if j.flipped else q for j, q in zip(imp.joints, qs)]
            tip, _ = fk_frame(robot, daponte_q)
            for a, b in zip(tip, urdf_tip(qs)):
                self.assertAlmostEqual(a, b, places=12)

    def test_flipped_limits_and_mass(self):
        imp = U.read(ARM)
        elbow = imp.joints[2]
        self.assertEqual((elbow.lower, elbow.upper), (-2.0, 2.0))
        pitch = imp.joints[1]
        self.assertEqual((pitch.lower, pitch.upper), (-2.0, 1.0))
        self.assertEqual(imp.joints[0].mass, 1.2)
        self.assertEqual(imp.joints[0].com, (0.0, 0.0, 0.05))

    def test_refusals(self):
        branched = ARM.replace("</robot>", '<link name="cam"/><joint name="c" type="fixed"><parent link="l1"/>'
                               '<child link="cam"/></joint></robot>')
        with self.assertRaises(U.UrdfError) as err:
            U.read(branched)
        self.assertIn("tip", err.exception.help)
        self.assertEqual([j.name for j in U.read(branched, tip="cam").joints], ["yaw", "c"])
        odd = ARM.replace('rpy="0 0 1.5707963267948966"', 'rpy="0 0 0.5"')
        with self.assertRaises(U.UrdfError):
            U.read(odd.replace('<axis xyz="0 0 1"/><limit lower="-2" upper="2"/>',
                               '<axis xyz="1 0 0"/><limit lower="-2" upper="2"/>'))
        with self.assertRaises(U.UrdfError):
            U.read(ARM.replace('type="revolute"', 'type="floating"', 1))
        with self.assertRaises(U.UrdfError):
            U.read("<robot><link name='a'")


class InTheLanguage(unittest.TestCase):
    def test_from_urdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "arm.urdf").write_text(ARM, encoding="utf-8")
            src = Path(tmp, "arm.dp")
            src.write_text("""module arm {
    frame world;
    export @mechanics module m {
        import std.mechanics as mech;
        export const robot = mech.from_urdf(file: "arm.urdf", base: world, tip: "tool0");
        export const reach = mech.max_reach(robot);
        export const tip = mech.fk(robot, [0.3 rad, -0.4 rad, 0.5 rad]);
    }
}
""", encoding="utf-8")
            r = check_file(src)
            self.assertTrue(r.ok, [d.render() for d in r.diags.items][:3])
            self.assertEqual(r.diags.codes(), ["URDF_AXIS_FLIPPED"])  # the elbow's -z
            ev = evaluate(r)
            v = {s.qualified.split(".")[-1]: x for s, x in ev.values}
            want = urdf_tip([0.3, -0.4, -0.5])  # the elbow's value is the URDF's negated
            for a, b in zip((c.n for c in v["tip"].xyz), want):
                self.assertAlmostEqual(a, b, places=12)
            sym = next(s for s in r.checker.symbols if s.qualified.endswith(".robot"))
            self.assertIn(str(Path(tmp, "arm.urdf").resolve()), r.checker.file_inputs.get(sym, set()))
            src.write_text(src.read_text(encoding="utf-8").replace('tip: "tool0"', 'tip: "nowhere"'),
                           encoding="utf-8")
            self.assertIn("URDF_INVALID", check_file(src).diags.codes())


if __name__ == "__main__":
    unittest.main()
