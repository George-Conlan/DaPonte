"""std.deploy and `daponte deploy` (roadmap item 77; spec 11.6, 7.7): bundles name the controller revision,
robot revision, bindings, calibration and driver requirements; targets name what is installed; a mismatch
or a provenance violation stops deployment before anything is written; build, install and activate are
separate steps, and nothing is sent to hardware."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values

from daponte.cli import main
from daponte.std_cad import revision

GAIN = "120 [deg/s]"


def program(target_rev: str = "ROBOT", calib: str = "bench-1", pwm: str = "1.3.0", extra_driver: str = "",
            gain: str = GAIN, tick_extra: str = "") -> str:
    return f"""module arm {{
frame base;
export @mechanics module m {{
    import std.mechanics as mech;
    export const robot = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
}}
export @control(rate: 500 Hz) module behavior {{
    import std.control as control;
    export record State {{ command: Angle; }}
    export record Input {{ target: Angle; }}
    export record Step {{ state: State; command: Angle; }}
    const max_speed = {gain};
    export const initial = State(command: 0 deg);
    export fn tick(state: State, input: Input) -> Step {{
        const lim = max_speed * 2 ms;
        var next = input.target;
        if input.target - state.command > lim {{ next = state.command + lim; }}
        if state.command - input.target > lim {{ next = state.command - lim; }}{tick_extra}
        return Step(state: State(command: next), command: next);
    }}
    export const artifact = control.controller();
}}
export @device module bus {{
    import std.driver as drv;
    import std.device as device;
    export const servo = drv.pwm_servo(name: "MG996R", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg], rate: 50 Hz);
    export const system = device.system(robot: m.robot,
        bindings: [device.bind(joint: "shoulder", actuator: servo, channel: 0, zero: 0 deg)],
        faults: device.fault_policy(disconnected: "stop", stale: "hold", rejected: "hold", driver_error: "stop"));
}}
export @device module deployment {{
    import std.deploy as deploy;
    export const bench = deploy.bundle(name: "arm-bench", controller: behavior.artifact, system: bus.system,
        calibration: "bench-1", drivers: [deploy.driver("pwm", version: "^1.2"){extra_driver}]);
    export const desk = deploy.target(name: "desk-arm", board: "esp32-devkitc", robot_revision: "{target_rev}",
        calibration: "{calib}", drivers: [deploy.driver("pwm", version: "{pwm}")]);
    export const fit = deploy.compatible(bench, desk);
}}
}}"""


def robot_rev() -> str:
    return revision(values(program())["m.robot"])


def codes(src: str) -> list:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Bundles(unittest.TestCase):
    def test_compatible_bundle_and_target(self):
        v = values(program(robot_rev()))
        self.assertTrue(v["deployment.fit"].ok, v["deployment.fit"].value)
        b = v["deployment.bench"]
        m = b.manifest()
        self.assertEqual(m["controller"]["rate_hz"], 500)
        self.assertEqual(m["bindings"][0]["channel"], 0)
        self.assertEqual(m["fault_policy"]["stale"], "hold")
        self.assertIn("arm-bench", b.report())

    def test_mismatches_are_named(self):
        v = values(program("0000aaaa1111", calib="bench-0", pwm="2.0.0"))
        why = v["deployment.fit"].value
        self.assertFalse(v["deployment.fit"].ok)
        self.assertIn("robot model revision", why)
        self.assertIn("needs calibration bench-1, but desk-arm has bench-0", why)
        self.assertIn("pwm driver 2.0.0, but bundle arm-bench needs ^1.2", why)

    def test_driver_requirements(self):
        self.assertEqual(codes(program().replace('deploy.driver("pwm", version: "^1.2")', 'deploy.driver("bus", '
                                                 'version: "^1.0")')), ["DEPLOY_DRIVER_MISSING"])
        self.assertEqual(codes(program(pwm="latest")), ["DEPLOY_INVALID"])
        self.assertEqual(codes(program(extra_driver=', deploy.driver("pwm", version: "^1.3")')), ["DEPLOY_INVALID"])

    def test_controller_revision_follows_the_tick(self):
        a = values(program())["behavior.artifact"].revision
        self.assertEqual(a, values(program(calib="other"))["behavior.artifact"].revision)
        self.assertNotEqual(a, values(program(gain="90 [deg/s]"))["behavior.artifact"].revision)


class DeployCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def run_deploy(self, src: str, *extra) -> tuple[int, str]:
        f = self.tmp / "arm.dp"
        f.write_text(src, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["deploy", str(f), "--bundle", "deployment.bench", "--target", "deployment.desk",
                       "--out", str(self.tmp / "bundle"), *extra])
        return rc, out.getvalue()

    def test_mismatch_stops_before_anything_is_written(self):
        rc, text = self.run_deploy(program("0000aaaa1111"))
        self.assertEqual(rc, 1)
        self.assertIn("DEPLOY_ROBOT_MISMATCH", text)
        self.assertFalse((self.tmp / "bundle").exists())

    def test_build_install_activate_are_separate(self):
        src = program(robot_rev())
        dev = self.tmp / "device"
        rc, text = self.run_deploy(src)
        self.assertEqual(rc, 0, text)
        manifest = json.loads((self.tmp / "bundle" / "bundle.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["target"]["name"], "desk-arm")
        self.assertIn("not installed", text)
        rc, text = self.run_deploy(src, "--install", str(dev))
        self.assertEqual(rc, 0, text)
        self.assertTrue((dev / "bundles" / manifest["id"] / "bundle.json").is_file())
        self.assertFalse((dev / "active.json").exists())  # installing never activates
        rc, text = self.run_deploy(src, "--install", str(dev), "--activate")
        self.assertEqual(rc, 0, text)
        self.assertEqual(json.loads((dev / "active.json").read_text(encoding="utf-8"))["bundle"], manifest["id"])
        self.assertIn("nothing was sent to hardware", text)
        rc, text = self.run_deploy(src, "--activate")
        self.assertEqual(rc, 1)

    def test_synthetic_data_is_refused_on_hardware(self):
        rc, text = self.run_deploy(program(robot_rev(), gain="synthetic(120 [deg/s])"))
        self.assertEqual(rc, 1)
        self.assertIn("PROVENANCE_POLICY_VIOLATION", text)
        self.assertFalse((self.tmp / "bundle").exists())


if __name__ == "__main__":
    unittest.main()
