"""FTC robots (roadmap item 121): catalog parts with recorded provenance, and a generated TeleOp whose wheel
mixing comes from the drivetrain's kinematics. The FTC SDK is not installed, so the test compiles the OpMode
against minimal stand-ins for the SDK classes it uses and drives it with a fake gamepad."""

import contextlib
import io
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte.cli import main

HAVE_JAVA = shutil.which("javac") and shutil.which("java")


def model(extra: str = "", motors: str = '["frontLeft", "frontRight", "backLeft", "backRight"]') -> str:
    return wrap(f"""export @mechanics module robot {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    import std.ftc as ftc;
    export const drive_motor = ftc.motor("gobilda_5203_312");
    export const counts = ftc.encoder("gobilda_5203_312");
    export const chassis = kin.drive(kind: "mecanum", wheel_radius: ftc.wheel("gobilda_mecanum_104"),
                                     track: 380 mm, wheelbase: 330 mm, mass: 12 kg, motor: drive_motor);
    export const teleop = ftc.opmode(name: "Da Ponte Drive", drive: chassis, motors: {motors},
                                     reversed: ["frontLeft", "backLeft"]);
    export const ready = kin.drive_check(chassis, accel: 2 [m/s^2], speed: 1.5 [m/s]);
    {extra}
}}""")


STUBS = {
    "com/qualcomm/robotcore/eventloop/opmode/TeleOp.java":
        "package com.qualcomm.robotcore.eventloop.opmode;\npublic @interface TeleOp { String name() default \"\"; String group() default \"\"; }\n",
    "com/qualcomm/robotcore/hardware/DcMotorSimple.java":
        "package com.qualcomm.robotcore.hardware;\npublic interface DcMotorSimple { enum Direction { FORWARD, REVERSE }\n"
        "  void setDirection(Direction d); void setPower(double p); }\n",
    "com/qualcomm/robotcore/hardware/DcMotor.java":
        "package com.qualcomm.robotcore.hardware;\npublic interface DcMotor extends DcMotorSimple { enum ZeroPowerBehavior { BRAKE, FLOAT }\n"
        "  void setZeroPowerBehavior(ZeroPowerBehavior b); }\n",
    "com/qualcomm/robotcore/hardware/HardwareMap.java":
        "package com.qualcomm.robotcore.hardware;\npublic class HardwareMap { public java.util.Map<String, Object> devices = new java.util.HashMap<>();\n"
        "  public <T> T get(Class<? extends T> c, String name) { return c.cast(devices.get(name)); } }\n",
    "com/qualcomm/robotcore/hardware/Gamepad.java":
        "package com.qualcomm.robotcore.hardware;\npublic class Gamepad { public float left_stick_x, left_stick_y, right_stick_x; }\n",
    "org/firstinspires/ftc/robotcore/external/Telemetry.java":
        "package org.firstinspires.ftc.robotcore.external;\npublic class Telemetry { public void addData(String c, String f, Object... a) {}\n"
        "  public void update() {} }\n",
    "com/qualcomm/robotcore/eventloop/opmode/LinearOpMode.java":
        "package com.qualcomm.robotcore.eventloop.opmode;\nimport com.qualcomm.robotcore.hardware.*;\n"
        "import org.firstinspires.ftc.robotcore.external.Telemetry;\npublic abstract class LinearOpMode {\n"
        "  public HardwareMap hardwareMap = new HardwareMap(); public Gamepad gamepad1 = new Gamepad();\n"
        "  public Telemetry telemetry = new Telemetry(); int loops = 0;\n"
        "  public void waitForStart() {} public boolean opModeIsActive() { return loops++ < 1; }\n"
        "  public abstract void runOpMode() throws InterruptedException; }\n",
    "Run.java":
        "import com.qualcomm.robotcore.hardware.*;\nimport org.firstinspires.ftc.teamcode.DaPonteDrive;\npublic class Run {\n"
        "  static class Motor implements DcMotor { String n; double p; Direction d; Motor(String n) { this.n = n; }\n"
        "    public void setDirection(Direction d) { this.d = d; } public void setPower(double p) { this.p = p; }\n"
        "    public void setZeroPowerBehavior(ZeroPowerBehavior b) {} }\n"
        "  public static void main(String[] a) throws Exception { DaPonteDrive op = new DaPonteDrive();\n"
        "    String[] names = {\"frontLeft\", \"frontRight\", \"backLeft\", \"backRight\"}; Motor[] ms = new Motor[4];\n"
        "    for (int i = 0; i < 4; i++) { ms[i] = new Motor(names[i]); op.hardwareMap.devices.put(names[i], ms[i]); }\n"
        "    op.gamepad1.left_stick_y = -0.5f; op.gamepad1.left_stick_x = -0.3f; op.gamepad1.right_stick_x = 0.2f;\n"
        "    op.runOpMode(); for (Motor m : ms) System.out.println(m.n + \" \" + Double.toString(m.p) + \" \" + m.d); } }\n",
}


class Catalog(unittest.TestCase):
    def test_parts_carry_their_numbers_and_provenance(self):
        r = check_text(model())
        self.assertTrue(r.ok)
        v = values(model())
        m = v["robot.drive_motor"]
        self.assertAlmostEqual(m.peak.n, 24.3 * 0.0980665)
        self.assertAlmostEqual(m.continuous.n, 0.3 * 24.3 * 0.0980665)
        self.assertAlmostEqual(m.max_speed.n, 312 * 2 * math.pi / 60)
        self.assertEqual(v["robot.counts"].n, 537.7)
        self.assertAlmostEqual(v["robot.chassis"].radius, 0.052)
        kinds = {k for k, _, _ in r.checker.provenance[next(s for s in r.checker.symbols if s.qualified == "robot.drive_motor")]}
        self.assertEqual(kinds, {"catalog", "inferred"})  # datasheet numbers, and the 30%-of-stall rule

    def test_drive_check_uses_the_catalog_motor(self):
        v = values(model())
        self.assertEqual(v["robot.ready"].status, "pass", v["robot.ready"].message)  # 312 rpm x 52 mm = 1.70 m/s

    def test_unknown_parts_suggest(self):
        r = check_text(model().replace("gobilda_5203_312", "gobilda_5203_321"))
        self.assertIn("FTC_PART_UNKNOWN", r.diags.codes())
        self.assertIn("did you mean", "\n".join(d.render() for d in r.diags))

    def test_motor_names_match_the_wheels(self):
        r = check_text(model(motors='["frontLeft", "frontRight"]'))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["FTC_PART_UNKNOWN"])


@unittest.skipUnless(HAVE_JAVA, "needs javac and java")
class TeleOp(unittest.TestCase):
    def test_generated_teleop_mixes_like_the_kinematics(self):
        v = values(model())
        op = v["robot.teleop"]
        d = op.drive
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "robot.dp"
            f.write_text(model(), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["build", str(f), "--out", tmp]), 0)
            src = Path(tmp) / "src"
            (src / "org/firstinspires/ftc/teamcode").mkdir(parents=True)
            shutil.copy(Path(tmp) / "DaPonteDrive.java", src / "org/firstinspires/ftc/teamcode/DaPonteDrive.java")
            for rel, text in STUBS.items():
                (src / rel).parent.mkdir(parents=True, exist_ok=True)
                (src / rel).write_text(text, encoding="utf-8")
            files = [str(p) for p in src.rglob("*.java")]
            subprocess.run(["javac", "--release", "8", "-Xlint:-options", "-Werror", "-d", tmp, *files], check=True,
                           capture_output=True)
            out = subprocess.run(["java", "-cp", tmp, "Run"], capture_output=True, text=True, check=True).stdout
        rows = [r.split() for r in out.splitlines()]
        top = d.top_speed()
        vx, vy, wz = 0.5 * top, 0.3 * top, -0.2 * top / ((d.wheelbase + d.track) / 2)
        w = d.inverse(vx, vy, wz)
        wmax = top / d.radius
        expect = [x / wmax for x in w]
        scale = max(1.0, max(abs(x) for x in expect))
        for (name, p, direction), e, rev in zip(rows, expect, [True, False, True, False]):
            self.assertAlmostEqual(float(p), e / scale, places=6, msg=name)
            self.assertEqual(direction, "REVERSE" if rev else "FORWARD")


if __name__ == "__main__":
    unittest.main()
