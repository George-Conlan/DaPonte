"""@measure (roadmap item 57; spec 9.8): offline calibration with an identifiability check and fitted
provenance, and inspection against design tolerances with an explicit decision rule."""

import math
import random
import tempfile
import unittest
from pathlib import Path

from helpers import evaluate, wrap

from daponte import provenance, std_cad
from daponte.driver import check_file

ARM = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("elbow", axis: "z", offset: [200 mm, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
    export const twin = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("elbow", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
}
"""
TRUE = (math.radians(1.5), math.radians(-0.8))


def tip(q1, q2, link=0.2):
    a, b = q1, q1 + q2
    return (link * math.cos(a) + 0.15 * math.cos(b), link * math.sin(a) + 0.15 * math.sin(b), 0.0)


def dataset(link=0.2, noise=2e-5, n=12) -> str:
    rng = random.Random(4)
    rows = ["# bench calibration, measured with a dial gauge rig", "q_shoulder_rad,q_elbow_rad,x_m,y_m,z_m"]
    for _ in range(n):
        q1, q2 = rng.uniform(-1.2, 1.2), rng.uniform(-1.5, 1.5)
        x, y, z = tip(q1 + TRUE[0], q2 + TRUE[1], link)
        rows.append(",".join(f"{v:.9g}" for v in (q1, q2, x + rng.gauss(0, noise), y + rng.gauss(0, noise), z)))
    return "\n".join(rows) + "\n"


class Calibration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_src(self, body: str, data: str):
        (self.dir / "cal.csv").write_text(data, encoding="utf-8")
        f = self.dir / "cal.dp"
        f.write_text(wrap(ARM + "@measure module cal {\nimport std.measure as meas;\n" + body + "\n}"), encoding="utf-8")
        r = check_file(str(f))
        return r, (evaluate(r) if r.ok else None)

    def test_fit_recovers_the_offsets(self):
        r, ev = self.run_src("export const c = meas.fit_offsets(m.arm, data: \"cal.csv\", joints: [\"shoulder\", \"elbow\"]);\n"
                             "export const offs = c.offsets;\nexport const rms = c.rms;", dataset())
        self.assertTrue(ev.ok, r.diags.codes())
        v = {s.qualified: x for s, x in ev.values}
        for got, want in zip(v["cal.offs"], TRUE):
            self.assertAlmostEqual(got.n, want, delta=math.radians(0.02))
            self.assertTrue(got.c)  # each offset carries its ±2σ band
        self.assertLess(v["cal.rms"].n, 1e-4)
        sym = next(s for s in r.checker.symbols if s.qualified == "cal.c")
        self.assertIn("fitted", [s.kind for s in provenance.sources_of(r.checker, sym)])

    def test_calibrated_robot_lands_where_measured(self):
        r, ev = self.run_src("const c = meas.fit_offsets(m.arm, data: \"cal.csv\", joints: [\"shoulder\", \"elbow\"]);\n"
                             "export const better = meas.apply(m.arm, c);", dataset(noise=0.0))
        self.assertTrue(ev.ok, r.diags.codes())
        from daponte.std_mechanics import fk_float
        from daponte import std_measure
        v = {s.qualified: x for s, x in ev.values}
        robot = v["cal.better"]
        self.assertIsNot(robot, std_measure.apply(v["m.arm"], std_measure.fit_offsets(
            v["m.arm"], self.dir / "cal.csv", ["shoulder", "elbow"])))
        q = (0.3, -0.4)
        want = tip(q[0] + TRUE[0], q[1] + TRUE[1])
        for a, b in zip(fk_float(robot, list(q)), want):
            self.assertAlmostEqual(a, b, places=7)

    def test_offsets_that_act_alike_are_refused(self):
        data = dataset(link=0.0)
        r, ev = self.run_src("export const c = meas.fit_offsets(m.twin, data: \"cal.csv\", "
                             "joints: [\"shoulder\", \"elbow\"]);", data)
        self.assertFalse(ev.ok)
        self.assertEqual(r.diags.codes(), ["MEASURE_NOT_IDENTIFIABLE"])
        self.assertIn("shoulder and elbow move the tool the same way", r.diags.items[0].message)

    def test_missing_column_is_named(self):
        data = dataset().replace("q_elbow_rad", "q_wrist_rad")
        r, ev = self.run_src("export const c = meas.fit_offsets(m.arm, data: \"cal.csv\", joints: [\"shoulder\"]);", data)
        self.assertEqual(r.diags.codes(), ["REPLAY_STREAM_MISSING"])


INSPECT = """export @cad module parts {{
    import std.cad as cad;
    export const p = cad.hole(cad.box(size: [60 mm, 30 mm, 8 mm]), x: 0 mm, y: 0 mm,
                              diameter: {diameter}, name: "bore");
}}
@measure module qc {{
    import std.measure as meas;
    export const r = meas.inspect(parts.p.features.bore, dimension: "diameter",
                                  measured: measured({measured}, source: "bore gauge"), rule: "{rule}");
}}"""


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Inspection(unittest.TestCase):
    def outcome(self, measured: str, rule: str = "guard_band", diameter: str = "8 mm ± 0.02 mm"):
        from helpers import check_text
        r = check_text(wrap(INSPECT.format(diameter=diameter, measured=measured, rule=rule)))
        if not r.ok:
            return r.diags.codes(), None
        ev = evaluate(r)
        if not ev.ok:
            return r.diags.codes(), None
        return [], {s.qualified: x for s, x in ev.values}["qc.r"]

    def test_guard_band_decisions(self):
        self.assertEqual(self.outcome("8.005 mm ± 0.004 mm")[1].status, "pass")
        unsure = self.outcome("8.018 mm ± 0.004 mm")[1]
        self.assertEqual(unsure.status, "unknown")
        self.assertIn("straddles the limit", unsure.message)
        self.assertEqual(self.outcome("8.03 mm ± 0.004 mm")[1].status, "fail")

    def test_simple_acceptance_says_what_it_ignores(self):
        r = self.outcome("8.018 mm ± 0.004 mm", rule="simple")[1]
        self.assertEqual(r.status, "pass")
        self.assertIn("uncertainty is not taken into account", r.message)

    def test_a_feature_without_tolerance_cannot_be_inspected(self):
        self.assertEqual(self.outcome("8.01 mm ± 0.004 mm", diameter="8 mm")[0], ["INSPECTION_NO_TOLERANCE"])

    def test_rule_is_required_and_checked(self):
        self.assertEqual(self.outcome("8.01 mm ± 0.004 mm", rule="close_enough")[0], ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
