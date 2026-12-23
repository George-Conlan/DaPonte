"""@record and the run-log format (roadmap item 67; spec 9.10): versioned, incrementally readable logs with
revisions, clocks, per-stream sequence numbers and explicit missing intervals."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from helpers import evaluate

from daponte import runlog, std_sim
from daponte.cli import main
from daponte.driver import check_file

HEADER = {"run_id": "bench-7", "revisions": {"model": "arm-4f2c", "controller": "pid-91ab", "device": "esp32-fw-12",
                                             "calibration": "cal-2026-11-20"},
          "clocks": ["board"],
          "streams": [{"name": "q_shoulder", "kind": "measured", "unit": "rad", "clock": "board"},
                      {"name": "q_elbow", "kind": "measured", "unit": "rad", "clock": "board"},
                      {"name": "cmd_shoulder", "kind": "commanded", "unit": "rad", "clock": "board"}]}


def records(n=11, skip_seq=None, missing=None):
    out = []
    for k in range(n):
        if skip_seq is not None and k == skip_seq:
            continue
        t = 10 + 0.1 * k
        out += [{"s": "q_shoulder", "seq": k, "t": t, "v": 0.1 * k}, {"s": "q_elbow", "seq": k, "t": t, "v": 0.05 * k},
                {"s": "cmd_shoulder", "seq": k, "t": t, "v": 0.1 * k + 0.01}]
    if missing:
        out.append({"s": "q_elbow", "missing_from": missing[0], "missing_to": missing[1], "reason": "encoder unplugged"})
    return out


class Record(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, header=HEADER, recs=None, tail=""):
        runlog.write(self.dir / "bench.vlog", header, records() if recs is None else recs)
        if tail:
            with (self.dir / "bench.vlog").open("a", encoding="utf-8") as f:
                f.write(tail)

    def run_src(self, body: str):
        f = self.dir / "r.dp"
        f.write_text(f"""module robot {{
frame base;
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("elbow", axis: "z", offset: [200 mm, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
}}
@record module rec {{
    import std.record as rlog;
    export const bench = rlog.load(file: "bench.vlog");
    {body}
}}
}}
""", encoding="utf-8")
        r = check_file(str(f))
        ev = evaluate(r) if r.ok else None
        return r, ({s.qualified: v for s, v in ev.values} if ev and ev.ok else {})

    def test_log_identity_and_replay(self):
        self.write()
        r, v = self.run_src("export const traj = rlog.trajectory(bench, m.arm);\n"
                            "export const model = bench.model_revision;\nexport const cal = bench.calibration;\n"
                            "export const d = bench.duration;")
        self.assertEqual(r.diags.codes(), [])
        self.assertEqual(v["rec.model"], "arm-4f2c")
        self.assertEqual(v["rec.cal"], "cal-2026-11-20")
        self.assertAlmostEqual(v["rec.d"].n, 1.0)
        traj = v["rec.traj"]
        self.assertEqual(traj.timing, "recorded")
        self.assertAlmostEqual(traj.duration, 1.0)  # recorded 10.0..11.0 s, replayed from 0
        self.assertAlmostEqual(traj.q_at(0.5)[0], 0.5)

    def test_missing_interval_is_never_bridged(self):
        self.write(recs=records(missing=(10.3, 10.5)))
        r, _ = self.run_src("export const traj = rlog.trajectory(bench, m.arm);")
        self.assertEqual(r.diags.codes(), ["REPLAY_STREAM_MISSING"])
        self.assertIn("q_elbow is missing from 10.3 s to 10.5 s (encoder unplugged)", r.diags.items[0].message)

    def test_lost_records_are_counted(self):
        self.write(recs=records(skip_seq=4))
        log = runlog.read(self.dir / "bench.vlog")
        self.assertEqual(log.streams["q_shoulder"].lost, 1)
        self.assertIn("1 lost record(s)", log.report())
        r, _ = self.run_src("export const traj = rlog.trajectory(bench, m.arm);")
        self.assertEqual(r.diags.codes(), ["REPLAY_STREAM_MISSING"])

    def test_interrupted_writer_is_tolerated_and_reported(self):
        self.write(tail='{"s": "q_shoulder", "seq": 99, "t"')
        log = runlog.read(self.dir / "bench.vlog")
        self.assertTrue(log.truncated)
        self.assertEqual(len(log.streams["q_shoulder"].times), 11)
        self.assertIn("incomplete", log.report())

    def test_header_is_checked_statically(self):
        self.write(header={k: v for k, v in HEADER.items() if k != "revisions"})
        r, _ = self.run_src("")
        self.assertEqual(r.diags.codes(), ["RECORD_INVALID"])
        self.assertIn("does not record the revisions", r.diags.items[0].message)

    def test_missing_joint_stream_is_static(self):
        hdr = dict(HEADER, streams=[s for s in HEADER["streams"] if s["name"] != "q_elbow"])
        self.write(header=hdr, recs=[r for r in records() if r["s"] != "q_elbow"])
        r, _ = self.run_src("const traj = rlog.trajectory(bench, m.arm);")
        self.assertEqual(r.diags.codes(), ["REPLAY_STREAM_MISSING"])
        self.assertIn("q_elbow", r.diags.items[0].message)

    def test_reserved_word_import_needs_a_name(self):
        from helpers import check_text
        r = check_text("module m {\n@record module r {\nimport std.record;\n}\n}")
        self.assertEqual(r.diags.codes(), ["SYNTAX_ERROR"])
        self.assertIn("import std.record as rec;", r.diags.items[0].help)

    def test_incremental_header_read(self):
        self.write()
        self.assertEqual(runlog.read_header(self.dir / "bench.vlog")["run_id"], "bench-7")

    @unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
    def test_simulation_runs_are_written_as_logs(self):
        f = self.dir / "sim.dp"
        f.write_text("""module robot {
frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg,
                      mass: 0.3 kg, com: [100 mm, 0 mm, 0 mm])
    ], tool: [150 mm, 0 mm, 0 mm]);
}
@motion module mo {
    import std.motion as motion;
    export const p = motion.joint_path(m.arm, start: [0 deg], goal: [30 deg], duration: 1 s);
}
export @sim module s {
    import std.sim as sim;
    export const r = sim.run(mo.p, kp: 100 [N*m/rad]);
}
}
""", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["build", str(f), "--out", str(self.dir / "out")]), 0)
        log = runlog.read(self.dir / "out" / "s_r.vlog")
        self.assertEqual(log.streams["q_shoulder"].kind, "simulated")
        self.assertNotEqual(log.revisions["model"], "unknown")
        self.assertIn("MuJoCo", log.revisions["device"])
        self.assertGreater(len(log.streams["q_shoulder"].times), 50)


if __name__ == "__main__":
    unittest.main()
