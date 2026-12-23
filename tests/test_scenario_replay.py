"""std.scenario sweeps and std.replay (roadmap item 54; spec 9.6, 9.10)."""

import math
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import std_sim
from daponte.cli import main

ROBOT = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg,
                      mass: 0.4 kg, com: [100 mm, 0 mm, 0 mm]),
        mech.revolute("elbow", axis: "z", offset: [200 mm, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg,
                      mass: 0.2 kg, com: [75 mm, 0 mm, 0 mm])
    ], tool: [150 mm, 0 mm, 0 mm]);
}
"""

CSV = """# recorded on the bench
t_s,q_shoulder_rad,q_elbow_rad,extra
10.0,0,0,1
10.5,0.2,0.1,1
11.0,0.4,0.2,1
"""


def sweep_model(body: str) -> str:
    return wrap(ROBOT + """@motion module mo {
    import std.motion as motion;
    const raw = motion.joint_path(m.arm, start: [0 deg, 0 deg], goal: [60 deg, 30 deg], duration: 1 s);
    export const reach = motion.retime(raw, max_speed: 90 [deg/s], max_accel: 300 [deg/s^2]);
}
@sim module s {
    import std.scenario as scn;
""" + body + "\n}")


@unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
class Sweeps(unittest.TestCase):
    def test_sweep_records_what_it_sampled(self):
        v = values(sweep_model("export const w = scn.sweep(mo.reach, kp: 20 [N*m/rad], samples: 12, seed: 3, "
                               "payload: scn.uniform(0 g, 200 g), start_offset: scn.normal(0 deg, 1 deg));\n"
                               "export const worst = w.worst;\nexport const mean = w.mean;\nexport const p95 = w.p95;\n"
                               "export const rec = w.sampled;"))
        self.assertGreaterEqual(v["s.worst"].n, v["s.p95"].n)
        self.assertGreaterEqual(v["s.p95"].n, v["s.mean"].n)
        rec = v["s.rec"]
        self.assertIn("12 samples, seed 3", rec)
        self.assertIn("payload ~ uniform(0 g, 200 g)", rec)
        self.assertIn("start offset (each joint) ~ normal(mean 0", rec)
        self.assertIn("no correlations modelled", rec)
        self.assertIn("sample", v["s.w"].worst_case)

    def test_same_seed_same_sweep(self):
        body = ("export const w = scn.sweep(mo.reach, kp: 20 [N*m/rad], samples: 5, seed: 9, "
                "friction: scn.uniform(0 [N*m], 0.05 [N*m]));")
        self.assertEqual(values(sweep_model(body))["s.w"].errors, values(sweep_model(body))["s.w"].errors)

    def test_distribution_units_are_checked(self):
        r = check_text(sweep_model("const w = scn.sweep(mo.reach, kp: 20 [N*m/rad], samples: 5, seed: 1, "
                                   "payload: scn.uniform(0 deg, 5 deg));"))
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])
        r = check_text(sweep_model("const d = scn.uniform(0 g, 5 mm);"))
        self.assertEqual(r.diags.codes(), ["TYPE_UNIT_MISMATCH"])


def replay_model(file: str, extra: str = "") -> str:
    return wrap(ROBOT + f"""@motion module mo {{
    import std.motion as motion;
    import std.replay as replay;
    export const bench = replay.load(m.arm, file: "{file}");
    export const mid = motion.tool_at(bench, 0.5 s);
    {extra}
}}""")


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "runs").mkdir()
        (self.dir / "runs" / "bench.csv").write_text(CSV, encoding="utf-8")

    def check(self, src: str):
        f = self.dir / "replay.dp"
        f.write_text(src, encoding="utf-8")
        from daponte.driver import check_file
        r = check_file(str(f))
        return r

    def test_recorded_timing_is_kept(self):
        r = self.check(replay_model("runs/bench.csv"))
        self.assertTrue(r.ok, r.diags.codes())
        ev = evaluate(r)
        v = {s.qualified: x for s, x in ev.values}
        path = v["mo.bench"]
        self.assertAlmostEqual(path.duration, 1.0)  # 10.0 s to 11.0 s on the recording's clock
        self.assertEqual(path.timing, "recorded")
        q = path.q_at(0.25)
        self.assertAlmostEqual(q[0], 0.1)
        x, y, _ = (c.n for c in v["mo.mid"].xyz)
        expect_x = 0.2 * math.cos(0.2) + 0.15 * math.cos(0.3)
        self.assertAlmostEqual(x, expect_x, places=9)

    def test_missing_stream_is_named(self):
        (self.dir / "runs" / "bench.csv").write_text(CSV.replace("q_elbow_rad", "q_wrist_rad"), encoding="utf-8")
        r = self.check(replay_model("runs/bench.csv"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["REPLAY_STREAM_MISSING"])
        self.assertIn("elbow", r.diags.items[0].message)

    def test_file_must_exist_and_stay_inside(self):
        self.assertEqual(self.check(replay_model("runs/nope.csv")).diags.codes(), ["ASSET_NOT_FOUND"])
        self.assertEqual(self.check(replay_model("../outside.csv")).diags.codes(), ["ASSET_OUTSIDE_ROOTS"])

    def test_time_must_increase(self):
        (self.dir / "runs" / "bench.csv").write_text(CSV.replace("10.5,", "9.5,"), encoding="utf-8")
        r = self.check(replay_model("runs/bench.csv"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["REPLAY_INVALID"])

    def test_path_must_be_literal(self):
        src = replay_model("runs/bench.csv").replace('file: "runs/bench.csv"', "file: name").replace(
            "import std.replay as replay;", "import std.replay as replay;\n    const name = \"runs/bench.csv\";")
        self.assertEqual(self.check(src).diags.codes(), ["TYPE_MISMATCH"])

    def test_changing_the_recording_rebuilds(self):
        from daponte import buildcache
        r1 = self.check(replay_model("runs/bench.csv"))
        sym = next(s for s in r1.checker.symbols if s.qualified == "mo.mid")
        k1 = buildcache.inputs_of(r1.checker, [sym])
        (self.dir / "runs" / "bench.csv").write_text(CSV.replace("0.4,0.2", "0.5,0.2"), encoding="utf-8")
        r2 = self.check(replay_model("runs/bench.csv"))
        sym2 = next(s for s in r2.checker.symbols if s.qualified == "mo.mid")
        self.assertNotEqual(k1, buildcache.inputs_of(r2.checker, [sym2]))


if __name__ == "__main__":
    unittest.main()
