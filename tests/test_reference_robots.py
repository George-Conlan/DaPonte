"""Reference robots (roadmap item 122): the spider and the FTC robot examples, exercised beyond eval: the
spider's gait walks in MuJoCo and it builds a ROS 2 package; the FTC robot builds a TeleOp that compiles."""

import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import values

from daponte import std_kinematics, std_sim
from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]
SPIDER = ROOT / "examples" / "spider.dp"
FTC = ROOT / "examples" / "ftc_robot.dp"


def build(path: Path, out: str) -> int:
    with contextlib.redirect_stdout(io.StringIO()):
        return main(["build", str(path), "--out", out])


class Spider(unittest.TestCase):
    def test_checks(self):
        v = values(SPIDER.read_text(encoding="utf-8"))
        self.assertTrue(v["legs.walks"])
        self.assertTrue(v["legs.balance"].stable)
        self.assertEqual(v["whole.ready"].status, "unknown")  # honest: no controllers or power yet

    @unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
    def test_it_walks(self):
        v = values(SPIDER.read_text(encoding="utf-8"))
        w = std_kinematics.walk(v["legs.tripod"], cycles=3)
        self.assertFalse(w.fell, w.report())
        self.assertGreater(w.distance, 0.8 * w.expected, w.report())

    def test_builds_its_ros_package_and_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(build(SPIDER, tmp), 0)
            self.assertTrue((Path(tmp) / "spider_description" / "urdf" / "spider_description.urdf").is_file())
            self.assertTrue((Path(tmp) / "legs_robot.xml").is_file())


class FtcRobot(unittest.TestCase):
    def test_checks(self):
        v = values(FTC.read_text(encoding="utf-8"))
        self.assertEqual(v["robot.sprint"].status, "pass", v["robot.sprint"].message)
        self.assertEqual(v["robot.reach_out"].status, "pass", v["robot.reach_out"].message)

    @unittest.skipUnless(shutil.which("javac"), "needs javac")
    def test_teleop_builds_and_compiles(self):
        import test_ftc

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(build(FTC, tmp), 0)
            src = Path(tmp) / "src"
            (src / "org/firstinspires/ftc/teamcode").mkdir(parents=True)
            shutil.copy(Path(tmp) / "DaPonteTeleOp.java", src / "org/firstinspires/ftc/teamcode/DaPonteTeleOp.java")
            for rel, text in test_ftc.STUBS.items():
                if rel != "Run.java":
                    (src / rel).parent.mkdir(parents=True, exist_ok=True)
                    (src / rel).write_text(text, encoding="utf-8")
            r = subprocess.run(["javac", "--release", "8", "-Xlint:-options", "-Werror", "-d", tmp,
                                *[str(p) for p in src.rglob("*.java")]], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
