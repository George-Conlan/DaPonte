"""std.visualize (roadmap item 68; spec 9.10): plots with units, kinds marked by style, revision labels,
and a note that a drawn plan is not evidence of executability."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from helpers import evaluate

from daponte import runlog
from daponte.cli import main
from daponte.driver import check_file


class Visualize(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "imu.csv").write_text("t_s,pitch_rad\n" + "".join(f"{k / 10},{0.05 * k}\n" for k in range(11)),
                                          encoding="utf-8")
        runlog.write(self.dir / "bench.vlog",
                     {"run_id": "b1", "revisions": {"model": "arm-4f2c", "controller": "pid-9", "device": "esp32",
                                                    "calibration": "cal-3"},
                      "clocks": ["board"], "streams": [{"name": "q_shoulder", "kind": "measured", "unit": "rad",
                                                        "clock": "board"}]},
                     [{"s": "q_shoulder", "seq": k, "t": k / 10, "v": 0.04 * k} for k in range(11)])

    def run_src(self, plot: str):
        f = self.dir / "v.dp"
        f.write_text(f"""module robot {{
frame base;
clock board;
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
}}
@motion module mo {{
    import std.motion as motion;
    export const reach = motion.joint_path(m.arm, start: [0 deg], goal: [30 deg], duration: 1 s);
}}
@sensor module imu {{
    import std.sensor as sensor;
    const pitch = sensor.define(name: "IMU", range: [-90 deg, 90 deg], clock: board, rate: 10 Hz, calibration: "imu-7");
    export const log = sensor.recording(pitch, file: "imu.csv", column: "pitch_rad");
}}
@record module rec {{
    import std.record as rlog;
    export const bench = rlog.load(file: "bench.vlog");
}}
export module plots {{
    import std.visualize as viz;
    {plot}
}}
}}
""", encoding="utf-8")
        return f, check_file(str(f))

    PLOT = ("export const p = viz.plot(title: \"shoulder\", unit: \"deg\", series: [\n"
            "    viz.joint(mo.reach, \"shoulder\", kind: \"commanded\"), viz.stream(imu.log), viz.log(rec.bench, \"q_shoulder\")]);")

    def test_plot_marks_units_kinds_and_revisions(self):
        f, r = self.run_src(self.PLOT)
        self.assertEqual(r.diags.codes(), [])
        out = self.dir / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["build", str(f), "--out", str(out)]), 0)
        svg = (out / "plots_p.svg").read_text(encoding="utf-8")
        self.assertIn("value (deg)", svg)
        self.assertIn("time (s)", svg)
        self.assertIn("[commanded]", svg)
        self.assertIn("[measured]", svg)
        self.assertIn('stroke-dasharray="6 3"', svg)  # commanded is dashed
        self.assertIn("IMU calibration imu-7", svg)
        self.assertIn("model arm-4f2c", svg)
        self.assertIn("robot rev ", svg)
        self.assertIn("a drawn plan is not evidence", svg)

    def test_series_values_are_in_si_and_scaled_for_the_axis(self):
        _, r = self.run_src(self.PLOT)
        v = {s.qualified: x for s, x in evaluate(r).values}
        series = v["plots.p"].series[0]
        self.assertAlmostEqual(series.values[-1], 0.5235987756, places=8)  # 30 deg, stored in rad

    def test_units_must_agree(self):
        _, r = self.run_src("const p = viz.plot(title: \"x\", unit: \"mm\", series: [viz.joint(mo.reach, \"shoulder\", "
                            "kind: \"commanded\")]);")
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])
        _, r = self.run_src("const p = viz.plot(title: \"x\", unit: \"degreez\", series: [viz.stream(imu.log)]);")
        self.assertEqual(r.diags.codes(), ["UNIT_UNKNOWN"])

    def test_kind_must_be_stated(self):
        _, r = self.run_src("const p = viz.plot(title: \"x\", unit: \"deg\", series: [viz.joint(mo.reach, \"shoulder\", "
                            "kind: \"whatever\")]);")
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])

    def test_unknown_log_stream(self):
        _, r = self.run_src("const p = viz.plot(title: \"x\", unit: \"deg\", series: [viz.log(rec.bench, \"q_elbow\")]);")
        self.assertEqual(r.diags.codes(), ["REPLAY_STREAM_MISSING"])


if __name__ == "__main__":
    unittest.main()
