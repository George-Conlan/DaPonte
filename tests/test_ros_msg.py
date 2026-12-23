"""ROS 2 messages as records (roadmap item 174): .msg files become a Da Ponte module that checks and evaluates: fields
with their types (integers Int, floats Scalar, strings Text, times Time), lists fixed and unbounded, constants,
messages used by others (the given ones, and the common ones built in: Header, Vector3, Pose, Twist ...), each
record named with Msg after its message's name."""

import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate

from daponte import ros_msg as R

JOINT_STATE = """# The state of a set of joints.
std_msgs/Header header
string[] name
float64[] position   # rad or m
float64[] velocity
float64[] effort
"""

ARM_STATUS = """uint8 IDLE=0
uint8 MOVING=1
uint8 mode
bool estop
geometry_msgs/Pose tool
float32[3] temperatures
JointState joints
builtin_interfaces/Duration uptime
"""


class RosMsg(unittest.TestCase):
    def test_records(self):
        src = R.to_daponte([R.parse("JointState", JOINT_STATE), R.parse("ArmStatus", ARM_STATUS)])
        self.assertIn("export record JointStateMsg {", src)
        self.assertIn("position: Array<Scalar>;  // rad or m", src)
        self.assertIn("temperatures: Array<Scalar>;  // 3 of them", src)
        self.assertIn("export const armstatus_moving: Int = 1;", src)
        # dependencies first: Time-stamped Header, Point and Quaternion, Pose, then the messages
        for before, after in (("record HeaderMsg", "record JointStateMsg"), ("record PointMsg", "record PoseMsg"),
                              ("record PoseMsg", "record ArmStatusMsg"), ("record JointStateMsg", "record ArmStatusMsg")):
            self.assertLess(src.index(before), src.index(after), (before, after))
        self.assertIn("stamp: Time;", src)
        r = check_text(src)
        self.assertTrue(r.ok, [d.render() for d in r.diags][:3])
        self.assertTrue(evaluate(r).ok)

    def test_used_in_daponte(self):
        src = R.to_daponte([R.parse("JointState", JOINT_STATE)]).replace(
            "\n}\n", '''
    export const s = JointStateMsg(header: HeaderMsg(stamp: 1.5 s, frame_id: "base"), name: ["shoulder", "elbow"],
                                position: [0.1, 0.2], velocity: [0.0, 0.0], effort: [1.0, 2.0]);
    export const second = s.position[1];
}
''')
        r = check_text(src)
        self.assertTrue(r.ok, [d.render() for d in r.diags][:3])
        ev = evaluate(r)
        v = {s.qualified.split(".")[-1]: x for s, x in ev.values}
        self.assertAlmostEqual(v["second"].n, 0.2)

    def test_errors(self):
        with self.assertRaises(R.MsgError):
            R.to_daponte([R.parse("A", "my_pkg/Unknown thing\n")])
        with self.assertRaises(R.MsgError):
            R.parse("B", "float64\n")  # a type with no name
        with self.assertRaises(R.MsgError):
            R.to_daponte([R.parse("Loop", "Loop next\n")])

    def test_convert_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "JointState.msg"
            p.write_text(JOINT_STATE, encoding="utf-8")
            self.assertIn("record JointStateMsg", R.convert([p], module="robot_msgs"))


if __name__ == "__main__":
    unittest.main()
