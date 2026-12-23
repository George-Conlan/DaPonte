"""@sim / std.sim with MuJoCo (milestone M3 slice; spec 9.6, B01-B03). Skipped without MuJoCo."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values, wrap

from daponte import std_sim

ROOT = Path(__file__).resolve().parents[1]

ROBOT = """
frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, upper: 120 deg,
                      mass: 0.2 kg, com: [0 mm, 0 mm, 100 mm]),
        mech.revolute(name: "elbow", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg,
                      mass: 0.1 kg, com: [0 mm, 0 mm, 75 mm])
    ], tool: [0 mm, 0 mm, 150 mm]);
}
"""


def sim(body: str) -> str:
    return wrap(ROBOT + "@sim module s {\nimport std.sim as sim;\n" + body + "\n}")


def run_errors(src: str) -> list[str]:
    r = check_text(src)
    evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
class Sim(unittest.TestCase):
    # covers: B02 (angle-valued fields: MJCF is written in radians and agrees at non-zero angles)
    def test_B03_simulator_and_daponte_kinematics_agree(self):
        v = values(sim("export const e1 = sim.fk_agreement(m.arm, [0 deg, 0 deg]);\n"
                       "export const e2 = sim.fk_agreement(m.arm, [40 deg, -75 deg]);"))
        self.assertLess(v["s.e1"].n, 1e-9)
        self.assertLess(v["s.e2"].n, 1e-9)

    def test_strong_servos_hold_weak_servos_sag(self):
        v = values(sim(
            "export const strong = sim.hold(m.arm, [90 deg, 0 deg], duration: 1 s, kp: 200 [N*m/rad],\n"
            "                               max_torque: [2 [N*m], 2 [N*m]]);\n"
            "export const weak = sim.hold(m.arm, [90 deg, 0 deg], duration: 1 s, kp: 200 [N*m/rad],\n"
            "                             max_torque: [0.1 [N*m], 2 [N*m]]);"))
        # Shoulder gravity torque ≈ 9.81 * (0.2*0.1 + 0.1*0.275) ≈ 0.47 N·m: 2 N·m holds, 0.1 N·m cannot.
        self.assertLess(v["s.strong"].n, 0.005)
        self.assertGreater(v["s.weak"].n, 0.05)

    def test_payload_increases_sag(self):
        v = values(sim(
            "export const empty = sim.hold(m.arm, [90 deg, 0 deg], duration: 1 s, kp: 100 [N*m/rad]);\n"
            "export const loaded = sim.hold(m.arm, [90 deg, 0 deg], duration: 1 s, kp: 100 [N*m/rad], "
            "payload: 0.5 kg);"))
        self.assertGreater(v["s.loaded"].n, v["s.empty"].n)

    def test_torque_list_length_checked(self):
        src = sim("const x = sim.hold(m.arm, [0 deg, 0 deg], duration: 1 s, kp: 10 [N*m/rad], max_torque: [1 [N*m]]);")
        self.assertEqual(codes(src), ["JOINT_COUNT_MISMATCH"])

    def test_units_checked(self):
        src = sim("const x = sim.hold(m.arm, [0 deg, 0 deg], duration: 1 m, kp: 10 [N*m/rad]);")
        self.assertEqual(codes(src), ["TYPE_UNIT_MISMATCH"])

    def test_negative_duration(self):
        self.assertIn("SIM_INVALID", run_errors(sim(
            "const x = sim.hold(m.arm, [0 deg, 0 deg], duration: -1 s, kp: 10 [N*m/rad]);")))

    def test_std_sim_needs_sim_module(self):
        self.assertEqual(codes(wrap("import std.sim as sim;")), ["DOMAIN_CAPABILITY_REQUIRED"])

    def test_mjcf_states_conventions(self):
        from daponte.driver import evaluate as ev_
        r = check_text(wrap(ROBOT))
        robot = dict((s.qualified, v) for s, v in ev_(r).values)["m.arm"]
        xml = std_sim.mjcf(robot)
        self.assertIn('angle="radian"', xml)
        self.assertIn('gravity="0 0 -9.80665"', xml)

    def test_build_writes_loadable_mjcf(self):
        import mujoco

        from daponte.cli import main
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()):
            rc = main(["build", str(ROOT / "examples/forearm/src/arm.dp"), "--out", out, "--format", "stl"])
            self.assertEqual(rc, 0)
            model = mujoco.MjModel.from_xml_path(str(Path(out) / "robot_arm.xml"))
            self.assertEqual(model.njnt, 5)


if __name__ == "__main__":
    unittest.main()
