"""`daponte teach` and `daponte diff` (roadmap item 80; spec 11.7, 16.7, N15-N18): demonstrations become new,
reviewable source with stated fit and checks; traces are compared joint by joint with explicit alignment,
revisions and missing streams."""

import contextlib
import io
import math
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, values

from daponte import runlog
from daponte.cli import main
from daponte.driver import check_file
from daponte.std_cad import revision

ROBOT = """module arm {
frame base;
export @mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),
        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
}
}"""


def demo(elbow_peak_deg: float = -30.0, rate: float = 100.0, delay: float = 0.0, offset_deg: float = 0.0):
    """Shoulder 0 -> 60 deg in 1 s, pause 1 s, elbow 0 -> peak in 1 s: (times, shoulder, elbow) in rad."""
    ts, sh, el = [], [], []
    n = int(3 * rate) + 1
    for i in range(n):
        t = i / rate
        u = t - delay
        s = 60 * min(max(u, 0), 1) ** 2 * (3 - 2 * min(max(u, 0), 1))  # smooth, not piecewise linear
        e = elbow_peak_deg * min(max(u - 2, 0), 1)
        ts.append(t)
        sh.append(math.radians(s + offset_deg))
        el.append(math.radians(e))
    return ts, sh, el


def write_log(path: Path, model_rev: str, streams: dict, prefix: str = "q_", kind: str = "simulated",
              controller: str = "servo-1"):
    names = list(streams)
    header = {"run_id": path.stem, "revisions": {"model": model_rev, "controller": controller,
                                                 "device": "test", "calibration": "cal-1"},
              "clocks": ["sim"], "streams": [{"name": prefix + n, "kind": kind, "unit": "rad", "clock": "sim"}
                                             for n in names]}
    records = []
    for n in names:
        ts, vs = streams[n]
        records += [{"s": prefix + n, "seq": i, "t": t, "v": v} for i, (t, v) in enumerate(zip(ts, vs))]
    runlog.write(path, header, records)


class Teach(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.src = self.tmp / "arm.dp"
        self.src.write_text(ROBOT, encoding="utf-8")
        self.rev = revision(values(ROBOT)["m.arm"])

    def log(self, name="demo.vlog", rev=None, **kw) -> Path:
        ts, sh, el = demo(**kw)
        p = self.tmp / name
        write_log(p, rev or self.rev, {"shoulder": (ts, sh), "elbow": (ts, el)}, prefix="target_", kind="commanded")
        return p

    def teach(self, *extra, into="taught.dp", log=None) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["teach", str(self.src), "--input", str(log or self.log()), "--robot", "m.arm",
                       "--into", str(self.tmp / into), *extra])
        return rc, out.getvalue()

    def test_demonstration_becomes_checked_source(self):
        rc, text = self.teach("--tolerance-deg", "1")
        self.assertEqual(rc, 0, text)
        gen = (self.tmp / "taught.dp").read_text(encoding="utf-8")
        self.assertIn("segment 2:", gen)  # the pause split the demonstration in two
        self.assertNotIn("segment 3:", gen)
        self.assertIn("measured([", gen)
        self.assertIn("Checks: joint limits pass", gen)
        r = check_file(self.tmp / "taught.dp")
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        for line in gen.splitlines():
            if "max deviation" in line:
                self.assertLessEqual(float(line.split("max deviation ")[1].split(" deg")[0]), 1.0)
        # the waypoints are ordinary data: a path can be built from them
        body = gen.replace("@motion module taught", "export @motion module taught")
        use = ("\nexport @motion module use {\n    import std.motion as motion;\n"
               "    export const p = motion.joint_waypoints(robot: m.arm, waypoints: taught.segment_1, "
               "times: taught.segment_1_times);\n}\n}")
        v = values(ROBOT[:-2] + "\n" + body + use)
        self.assertAlmostEqual(v["use.p"].duration, 1.0, places=6)

    def test_N15_never_overwrites(self):
        target = self.tmp / "taught.dp"
        target.write_text("// mine\n", encoding="utf-8")
        rc, text = self.teach()
        self.assertEqual(rc, 1)
        self.assertIn("TEACH_OUTPUT_EXISTS", text)
        self.assertEqual(target.read_text(encoding="utf-8"), "// mine\n")

    def test_N16_joint_limit_stops_generation_unless_draft(self):
        bad = self.log("bad.vlog", elbow_peak_deg=-95)
        rc, text = self.teach(log=bad)
        self.assertEqual(rc, 1)
        self.assertIn("TEACH_CHECK_FAILED", text)
        self.assertIn("elbow -95 deg is outside -80..80 deg", text)
        self.assertFalse((self.tmp / "taught.dp").exists())
        rc, text = self.teach("--draft", log=bad)
        self.assertEqual(rc, 0, text)
        gen = (self.tmp / "taught.dp").read_text(encoding="utf-8")
        self.assertTrue(gen.startswith("// DRAFT"))
        self.assertIn("joint limits FAILED", gen)

    def test_recording_of_another_revision(self):
        rc, text = self.teach(log=self.log("old.vlog", rev="0123456789ab"))
        self.assertEqual(rc, 1)
        self.assertIn("MODEL_REVISION_MISMATCH", text)
        rc, text = self.teach("--cross-revision", log=self.log("old2.vlog", rev="0123456789ab"))
        self.assertEqual(rc, 0, text)
        self.assertIn("CROSS-REVISION", (self.tmp / "taught.dp").read_text(encoding="utf-8"))


class Diff(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def logs(self, rec_rev="rev-a", drop_elbow=False, delay=0.03, offset=0.0):
        ts, sh, el = demo()
        write_log(self.tmp / "sim.vlog", "rev-a", {"shoulder": (ts, sh), "elbow": (ts, el)})
        ts2, sh2, el2 = demo(delay=delay, offset_deg=offset)
        rec = {"shoulder": (ts2, sh2)} if drop_elbow else {"shoulder": (ts2, sh2), "elbow": (ts2, el2)}
        write_log(self.tmp / "rec.vlog", rec_rev, rec, kind="measured")

    def diff(self, *extra) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(["diff", str(self.tmp / "sim.vlog"), str(self.tmp / "rec.vlog"), *extra])
        return rc, out.getvalue()

    def test_joint_by_joint_with_lag(self):
        self.logs()
        rc, text = self.diff("--tolerance-deg", "5")
        self.assertEqual(rc, 0, text)
        row = next(r for r in text.splitlines() if r.startswith("shoulder"))
        self.assertIn("30 ms", row)  # the recording lags by 30 ms
        self.assertIn("✓", row)
        self.assertIn("hypotheses: not computed", text)
        rc, text = self.diff("--tolerance-deg", "0.5")
        self.assertEqual(rc, 1)
        self.assertIn("exceeds tolerance 0.5°", text)

    def test_N17_different_revisions(self):
        self.logs(rec_rev="rev-b")
        rc, text = self.diff()
        self.assertEqual(rc, 1)
        self.assertIn("MODEL_REVISION_MISMATCH", text)
        rc, text = self.diff("--cross-revision", "--tolerance-deg", "5")
        self.assertIn("CROSS-REVISION COMPARISON: robot model rev-a vs rev-b", text)

    def test_N18_missing_stream_is_not_zero_difference(self):
        self.logs(drop_elbow=True)
        rc, text = self.diff("--tolerance-deg", "5")
        self.assertEqual(rc, 1)
        row = next(r for r in text.splitlines() if r.startswith("elbow"))
        self.assertIn("missing in recording (not a zero difference)", row)


if __name__ == "__main__":
    unittest.main()
