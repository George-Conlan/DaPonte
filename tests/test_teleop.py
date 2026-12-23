"""@teleop with std.teleop (roadmap item 79; spec 11.5, 9.12): calibrated glove channels, explicit
retargeting conventions, a clutch, and an explicitly chosen infeasible-target policy, rehearsed in
simulation; a rehearsal builds into a run log that `daponte teach` accepts."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import runlog
from daponte.cli import main


def model(policy: str = "hold", frames: str = "[[500, 180, 1000], [900, 520, 1000], [500, 860, 1000]]",
          joints: str = 'tp.follow("shoulder", channel: "wrist_yaw", scale: 1, offset: 0 deg), '
                        'tp.follow("elbow", channel: "index", scale: -1, offset: 0 deg)',
          keepouts: str = "") -> str:
    return wrap(f"""frame base;
export @mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -50 deg, upper: 50 deg),
        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
}}
export @motion module cell {{
    import std.motion as motion;
    export const wall = motion.keepout(center: point(350 mm, 0 mm, 0 mm, frame: base), size: [40 mm, 400 mm, 400 mm]);
}}
export @teleop module glove {{
    import std.teleop as tp;
    export const hand = tp.glove(name: "flex glove v1", calibration: "glove-2026-11-20", channels: [
        tp.channel("wrist_yaw", raw: [100, 900], value: [-60 deg, 60 deg]),
        tp.channel("index", raw: [180, 860], value: [0 deg, 90 deg]),
        tp.channel("clutch", raw: [0, 1000], value: [0, 1])]);
    export const map = tp.retarget(glove: hand, robot: m.arm, clutch: "clutch", infeasible: "{policy}",
        joints: [{joints}]{keepouts});
    export const run = tp.rehearse(map, frames: {frames}, rate: 50 Hz);
}}""")


def codes(src: str) -> list:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Teleop(unittest.TestCase):
    def test_calibrated_targets_and_hold_policy(self):
        run = values(model(frames="[[500, 180, 1000], [900, 520, 1000], [500, 690, 1000]]"))["glove.run"]
        # frame 2: the wrist at 60 deg is beyond the shoulder's 50 deg limit -> frame 1's target is held
        self.assertEqual([r[1] for r in run.rows], ["sent", "held", "sent"])
        self.assertAlmostEqual(run.rows[0][2][0], 0.0)
        self.assertEqual(run.rows[1][2], run.rows[0][2])
        self.assertIn("shoulder 60 deg outside its limits", run.report())
        self.assertAlmostEqual(run.rows[2][2][1], -1.1780972450961724)  # index 67.5 deg, scale -1

    def test_policies(self):
        clamp = values(model("clamp"))["glove.run"]
        self.assertEqual([r[1] for r in clamp.rows], ["sent", "projected", "projected"])
        self.assertAlmostEqual(clamp.rows[1][2][0], 0.8726646259971648)  # 50 deg
        reject = values(model("reject", frames="[[500, 180, 1000], [900, 180, 1000], [500, 180, 1000], "
                                               "[500, 180, 0], [500, 180, 1000]]"))["glove.run"]
        self.assertEqual([r[1] for r in reject.rows], ["sent", "rejected", "rejected", "disengaged", "sent"])

    def test_invalid_readings_and_keepouts(self):
        run = values(model(frames="[[500, 180, 1000], [950, 180, 1000]]"))["glove.run"]
        self.assertEqual(run.rows[1][1], "invalid")  # 950 is outside the calibrated 100..900
        # at q = 0 the tool is inside the wall; turning the shoulder 40 deg takes it out
        run = values(model(frames="[[500, 180, 1000], [767, 180, 1000]]",
                           keepouts=", keepouts: [cell.wall]"))["glove.run"]
        self.assertEqual([r[1] for r in run.rows], ["held", "sent"])
        self.assertIsNone(run.rows[0][2])  # nothing valid was ever sent before
        self.assertIn("tool inside keep-out", run.report())

    def test_mapping_is_complete_and_explicit(self):
        self.assertEqual(codes(model(joints='tp.follow("shoulder", channel: "wrist_yaw", scale: 1, offset: 0 deg)')),
                         ["TELEOP_MAPPING_INVALID"])
        fixed = model(joints='tp.follow("shoulder", channel: "wrist_yaw", scale: 1, offset: 0 deg), '
                             'tp.fixed("elbow", at: 10 deg)')
        self.assertEqual(codes(fixed), [])
        self.assertEqual(codes(model(joints='tp.follow("shoulder", channel: "thumb", scale: 1, offset: 0 deg), '
                                            'tp.fixed("elbow", at: 0 deg)')), ["TELEOP_MAPPING_INVALID"])
        self.assertEqual(check_text(model("ignore")).diags.codes(), ["TELEOP_MAPPING_INVALID"])

    def test_rehearsal_builds_a_log_that_teach_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "glove.dp"
            f.write_text(model(), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["build", str(f), "--out", tmp]), 0)
            log = runlog.read(Path(tmp) / "glove_run.vlog")
            self.assertEqual(len(log.streams["target_shoulder"].values), 3)  # the held frame repeats the target
            self.assertEqual(log.revisions["calibration"], "glove-2026-11-20")


if __name__ == "__main__":
    unittest.main()
