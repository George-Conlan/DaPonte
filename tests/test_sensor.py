"""@sensor with std.sensor (roadmap item 64; spec 9.7, 6.6): sensor interfaces with clock, rate, latency and
explicit dropout, stale and saturated states."""

import math
import tempfile
import unittest
from pathlib import Path

from helpers import evaluate

from daponte.driver import check_file


def log() -> str:
    rows = ["# wrist IMU on the bench", "t_s,pitch_rad"]
    t = 0.0
    while t < 1.0001:
        if not 0.395 < t < 0.495:  # samples 0.40-0.49 lost: a 110 ms gap from 0.39 to 0.50
            v = 0.1 * t
            if abs(t - 0.70) < 1e-9:
                v = math.radians(90)  # pinned at the top of its range
            rows.append(f"{t:.2f},{'' if abs(t - 0.80) < 1e-9 else repr(v)}")  # one value recorded as missing
        t += 0.01
    return "\n".join(rows) + "\n"


class Sensor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "imu.csv").write_text(log(), encoding="utf-8")

    def run_src(self, body: str):
        f = self.dir / "s.dp"
        f.write_text(f"""module robot {{
clock board;
clock camera;
@sensor module imu {{
    import std.sensor as sensor;
    export const pitch = sensor.define(name: "wrist IMU pitch", range: [-90 deg, 90 deg], clock: board,
                                       rate: 100 Hz, latency: 4 ms, sigma: 0.2 deg, calibration: "imu-cal-3");
    export const rec = sensor.recording(pitch, file: "imu.csv", column: "pitch_rad");
    {body}
}}
}}
""", encoding="utf-8")
        r = check_file(str(f))
        ev = evaluate(r) if r.ok else None
        return r, ({s.qualified: v for s, v in ev.values} if ev and ev.ok else {})

    def at(self, t: str, max_age: str = "20 ms"):
        _, v = self.run_src(f"export const m = sensor.at(rec, timestamp({t}, clock: board), max_age: {max_age});")
        return v["imu.m"]

    def test_fresh_reading_is_a_measurement(self):
        m = self.at("0.255 s")
        self.assertTrue(m.ok)
        meas = m.value
        self.assertAlmostEqual(meas.at.t.n, 0.25)  # 0.255 s minus the 4 ms latency: the 0.25 s sample
        self.assertAlmostEqual(meas.value.n, 0.025)
        self.assertEqual((meas.sensor, meas.calibration), ("wrist IMU pitch", "imu-cal-3"))
        self.assertAlmostEqual(meas.sigma.n, math.radians(0.2))

    def test_latency_hides_the_newest_sample(self):
        m = self.at("0.252 s")
        self.assertAlmostEqual(m.value.at.t.n, 0.24)

    def test_dropout_makes_readings_stale(self):
        m = self.at("0.47 s")
        self.assertFalse(m.ok)
        self.assertIn("stale: the newest reading from wrist IMU pitch was taken at 0.39 s", m.value)

    def test_nothing_before_the_first_sample(self):
        m = self.at("0.002 s")
        self.assertFalse(m.ok)
        self.assertIn("dropout: no reading", m.value)

    def test_saturation_is_a_state_not_a_value(self):
        m = self.at("0.705 s")
        self.assertFalse(m.ok)
        self.assertIn("saturated", m.value)

    def test_missing_value_falls_back_to_the_previous_reading(self):
        m = self.at("0.805 s")
        self.assertTrue(m.ok)
        self.assertAlmostEqual(m.value.at.t.n, 0.79)

    def test_health_reports_dropouts_and_saturation(self):
        _, v = self.run_src("export const h = sensor.health(rec);")
        h = v["imu.h"]
        self.assertEqual(h.status, "fail")
        self.assertIn("1 dropout(s), longest 110 ms", h.message)
        self.assertIn("1 saturated sample(s)", h.message)
        self.assertIn("1 sample(s) recorded as missing", h.message)

    def test_clock_must_match(self):
        r, _ = self.run_src("const m = sensor.at(rec, timestamp(0.2 s, clock: camera), max_age: 20 ms);")
        self.assertEqual(r.diags.codes(), ["CLOCK_MISMATCH"])

    def test_result_must_be_handled(self):
        r, _ = self.run_src("const m = sensor.at(rec, timestamp(0.2 s, clock: board), max_age: 20 ms);\n"
                            "const bad = m + 1 deg;")
        self.assertTrue(r.diags.codes())

    def test_definition_is_checked(self):
        r, _ = self.run_src("const bad = sensor.define(name: \"x\", range: [0 deg, 1 deg], clock: board, rate: 10 m, "
                            "calibration: \"c\");")
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])
        r, _ = self.run_src("const bad = sensor.define(name: \"x\", range: [0 deg, 1 deg], clock: board, rate: 10 Hz, "
                            "sigma: 1 mm, calibration: \"c\");")
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
