"""std.estimate (roadmap item 66; spec 9.7): Kalman filters over sensor streams with fusion, typed process
noise, clock checks, predicted uncertainty, and refusal of unobservable models."""

import random
import tempfile
import unittest
from pathlib import Path

from helpers import evaluate

from daponte.driver import check_file


def write_log(path: Path, sigma: float, seed: int, rate: float = 100.0, column: str = "angle_rad"):
    rng = random.Random(seed)
    rows = ["t_s," + column]
    n = int(rate * 2)
    for k in range(n + 1):
        t = k / rate
        rows.append(f"{t:.4f},{0.5 * t + rng.gauss(0, sigma)!r}")  # true motion: 0.5 rad/s
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


class Estimate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        write_log(self.dir / "enc.csv", 0.01, 1)
        write_log(self.dir / "imu.csv", 0.03, 2, rate=50)

    def run_src(self, body: str):
        f = self.dir / "e.dp"
        f.write_text(f"""module robot {{
clock board;
clock other;
@sensor module joint {{
    import std.sensor as sensor;
    import std.estimate as est;
    const enc = sensor.define(name: "encoder", range: [-10 rad, 10 rad], clock: board, rate: 100 Hz,
                              sigma: 0.01 rad, calibration: "enc-1");
    const imu = sensor.define(name: "imu", range: [-10 rad, 10 rad], clock: board, rate: 50 Hz,
                              sigma: 0.03 rad, calibration: "imu-2");
    const odd = sensor.define(name: "odd", range: [-10 rad, 10 rad], clock: other, rate: 50 Hz,
                              sigma: 0.03 rad, calibration: "x");
    const gauge = sensor.define(name: "gauge", range: [0 mm, 10 mm], clock: board, rate: 50 Hz, sigma: 1 mm,
                             calibration: "x");
    const e_log = sensor.recording(enc, file: "enc.csv", column: "angle_rad");
    const i_log = sensor.recording(imu, file: "imu.csv", column: "angle_rad");
    {body}
}}
}}
""", encoding="utf-8")
        r = check_file(str(f))
        ev = evaluate(r) if r.ok else None
        return r, ({s.qualified: v for s, v in ev.values} if ev and ev.ok else {})

    def test_constant_velocity_tracks_the_motion(self):
        _, v = self.run_src("const k = est.kalman(streams: [e_log], model: \"constant_velocity\", "
                            "process_noise: 0.1 [rad/s^2]);\n"
                            "export const m = est.at(k, timestamp(1.5 s, clock: board));")
        m = v["joint.m"]
        self.assertTrue(m.ok)
        self.assertLess(abs(m.value.value.n - 0.75), 3 * m.value.sigma.n + 0.002)
        self.assertLess(m.value.sigma.n, 0.01)  # better than any single reading
        self.assertEqual(m.value.calibration, "kalman constant_velocity")

    def test_fusion_and_prediction_uncertainty(self):
        _, v = self.run_src("const k = est.kalman(streams: [e_log, i_log], model: \"constant_velocity\", "
                            "process_noise: 0.1 [rad/s^2]);\n"
                            "export const now = est.at(k, timestamp(2 s, clock: board));\n"
                            "export const later = est.at(k, timestamp(3 s, clock: board));\nexport const kk = k;")
        self.assertEqual(v["joint.kk"].sensors, ["encoder", "imu"])
        self.assertGreater(v["joint.later"].value.sigma.n, v["joint.now"].value.sigma.n)  # predicting ahead grows it
        self.assertAlmostEqual(v["joint.later"].value.value.n, 1.5, delta=0.05)

    def test_before_any_reading(self):
        _, v = self.run_src("const k = est.kalman(streams: [e_log], model: \"constant\", process_noise: 0.1 [rad/s]);\n"
                            "export const m = est.at(k, timestamp(-1 s, clock: board));")
        self.assertFalse(v["joint.m"].ok)
        self.assertIn("no estimate yet", v["joint.m"].value)

    def test_streams_must_agree(self):
        r, _ = self.run_src("const k = est.kalman(streams: [e_log, sensor.recording(odd, file: \"imu.csv\", "
                            "column: \"angle_rad\")], model: \"constant\", process_noise: 0.1 [rad/s]);")
        self.assertEqual(r.diags.codes(), ["CLOCK_MISMATCH"])
        r, _ = self.run_src("const k = est.kalman(streams: [e_log, sensor.recording(gauge, file: \"imu.csv\", "
                            "column: \"angle_rad\")], model: \"constant\", process_noise: 0.1 [rad/s]);")
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])

    def test_process_noise_units_follow_the_model(self):
        r, _ = self.run_src("const k = est.kalman(streams: [e_log], model: \"constant_velocity\", "
                            "process_noise: 0.1 [rad/s]);")
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])
        self.assertIn("an acceleration", r.diags.items[0].message)

    def test_unobservable_states_are_refused(self):
        r, _ = self.run_src("export const m = est.linear_model(states: [\"angle\", \"rate\", \"bias\"], "
                            "F: [[1, 0.01, 0], [0, 1, 0], [0, 0, 1]], H: [[1, 0, 1]]);")
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["ESTIMATE_UNOBSERVABLE"])
        self.assertIn("angle, bias", r.diags.items[0].message)
        r, v = self.run_src("export const m = est.linear_model(states: [\"angle\", \"rate\"], "
                            "F: [[1, 0.01], [0, 1]], H: [[1, 0]]);")
        self.assertEqual(r.diags.codes(), [])
        self.assertEqual(v["joint.m"].states, ["angle", "rate"])


if __name__ == "__main__":
    unittest.main()
