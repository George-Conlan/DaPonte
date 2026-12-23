"""sim.run (roadmap item 53; spec 9.6): a controller in the loop following a trajectory in MuJoCo, with
joint friction, contacts against obstacles, stated assumptions, and a trace artifact.
Skipped without MuJoCo."""

import tempfile
import unittest
from pathlib import Path

from helpers import check_text, values, wrap

from daponte import std_sim
from daponte.cli import main


def model(sim_body: str) -> str:
    return wrap(f"""frame base;
frame other;
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg,
                      mass: 0.4 kg, com: [100 mm, 0 mm, 0 mm], radius: 10 mm),
        mech.revolute("elbow", axis: "z", offset: [200 mm, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg,
                      mass: 0.2 kg, com: [75 mm, 0 mm, 0 mm], radius: 10 mm)
    ], tool: [150 mm, 0 mm, 0 mm]);
}}
@motion module mo {{
    import std.motion as motion;
    const raw = motion.joint_path(m.arm, start: [0 deg, 0 deg], goal: [80 deg, 40 deg], duration: 1 s);
    export const sweep = motion.retime(raw, max_speed: 90 [deg/s], max_accel: 300 [deg/s^2]);
    export const post = motion.keepout(center: point(0 mm, 300 mm, 0 mm, frame: base), size: [40 mm, 40 mm, 100 mm]);
    export const far = motion.keepout(center: point(0 mm, 900 mm, 0 mm, frame: base), size: [40 mm, 40 mm, 100 mm]);
    export const elsewhere = motion.keepout(center: point(0 mm, 0 mm, 0 mm, frame: other), size: [1 mm, 1 mm, 1 mm]);
}}
export @sim module s {{
    import std.sim as sim;
    {sim_body}
}}""")


@unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
class SimRun(unittest.TestCase):
    def test_stiff_servos_track_the_plan(self):
        v = values(model("export const r = sim.run(mo.sweep, kp: 200 [N*m/rad]);\n"
                         "export const err = r.tracking_error;\nexport const eff = r.max_effort;"))
        r = v["s.r"]
        self.assertLess(v["s.err"].n, 0.005)  # within 5 mm while moving
        self.assertLess(r.final_error, 0.0005)  # settled within 0.5 mm
        self.assertEqual(r.contact, "none")
        self.assertEqual(len(v["s.eff"]), 2)
        self.assertIn("no contacts", r.approximations)

    def test_soft_servos_lag_more(self):
        stiff = values(model("export const r = sim.run(mo.sweep, kp: 200 [N*m/rad]);"))["s.r"].tracking_error
        soft = values(model("export const r = sim.run(mo.sweep, kp: 2 [N*m/rad]);"))["s.r"].tracking_error
        self.assertGreater(soft, stiff * 3)

    def test_friction_is_stated_and_felt(self):
        free = values(model("export const r = sim.run(mo.sweep, kp: 5 [N*m/rad]);"))["s.r"]
        sticky = values(model("export const r = sim.run(mo.sweep, kp: 5 [N*m/rad], friction: 0.3 [N*m]);"))["s.r"]
        self.assertIn("joint friction 0.3 N·m (Coulomb, MuJoCo frictionloss)", sticky.approximations)
        self.assertGreater(sticky.final_error, free.final_error)

    def test_contact_with_an_obstacle_is_reported(self):
        r = values(model("export const r = sim.run(mo.sweep, kp: 200 [N*m/rad], obstacles: [mo.post]);"))["s.r"]
        self.assertIn("touched", r.contact)
        self.assertIn("mo.post", r.contact)
        r2 = values(model("export const r = sim.run(mo.sweep, kp: 200 [N*m/rad], obstacles: [mo.far]);"))["s.r"]
        self.assertEqual(r2.contact, "none")

    def test_obstacle_frame_must_match(self):
        r = check_text(model("const r = sim.run(mo.sweep, kp: 200 [N*m/rad], obstacles: [mo.elsewhere]);"))
        self.assertEqual(r.diags.codes(), ["FRAME_MISMATCH"])

    def test_build_writes_the_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "run.dp"
            f.write_text(model("export const r = sim.run(mo.sweep, kp: 200 [N*m/rad]);"), encoding="utf-8")
            out = Path(tmp) / "out"
            self.assertEqual(main(["build", str(f), "--out", str(out)]), 0)
            text = (out / "s_r.trace.csv").read_text(encoding="utf-8")
            self.assertIn("# daponte simulation trace; engine: MuJoCo", text)
            self.assertIn("# assumption: no contacts", text)
            self.assertIn("t_s,q_shoulder_rad,q_elbow_rad,tool_x_m", text)
            self.assertGreater(len(text.splitlines()), 100)


if __name__ == "__main__":
    unittest.main()
