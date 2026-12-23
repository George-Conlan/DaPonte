"""Model views (roadmap item 40; spec 7.4, P06, P08): collision views with their source revision and
error bound, measured views beside the nominal design, and neither standing in for the design part.
Skipped without CadQuery."""

import json
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad
from daponte.cli import main

BASE = """import std.cad as cad;
const plate = cad.extrude(cad.rect(120 mm, 40 mm), 8 mm);
export const p = cad.hole(plate, x: 30 mm, y: 0 mm, diameter: 8 mm, name: "bore");
"""


def cad(body: str) -> str:
    return wrap("export @cad module parts {\n" + BASE + body + "\n}")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Collision(unittest.TestCase):
    def test_P06_collision_view_keeps_source_revision_and_error_bound(self):
        v = values(cad("export const c = cad.collision(p, tolerance: 0.2 mm);\n"
                       "export const b = c.error_bound;\nexport const src = c.source_revision;"))
        c = v["parts.c"]
        self.assertEqual(c.source_rev, std_cad.revision(v["parts.p"]))
        self.assertEqual(v["parts.src"], c.source_rev)
        self.assertIn("chordal deviation at most 0.2 mm", c.approximation)
        self.assertTrue(v["parts.b"].present)
        self.assertAlmostEqual(v["parts.b"].value.n, 0.0002)
        # the mesh is within its bound of the design volume, and the design part is untouched
        self.assertAlmostEqual(c.shape.val().Volume() / 1e9, v["parts.p"].volume_m3(), delta=1e-6)
        self.assertEqual(v["parts.p"].bbox_mm(), (120.0, 40.0, 8.0))

    def test_box_view_has_no_bound_and_says_so(self):
        v = values(cad("export const c = cad.collision(p, method: \"box\");\nexport const b = c.error_bound;"))
        self.assertFalse(v["parts.b"].present)
        self.assertIn("no distance bound", v["parts.c"].approximation)

    def test_P06_design_change_changes_the_source_revision(self):
        a = values(cad("export const c = cad.collision(p);"))["parts.c"].source_rev
        b = values(cad("export const c = cad.collision(p);").replace("diameter: 8 mm", "diameter: 9 mm"))["parts.c"]
        self.assertNotEqual(a, b.source_rev)

    def test_P06_view_cannot_stand_in_for_the_design(self):
        r = check_text(cad("const c = cad.collision(p);\nconst v = cad.volume(c);"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("collision view", r.diags.items[0].message)
        self.assertIn("spec 7.4", r.diags.items[0].notes[0])

    def test_unknown_method(self):
        self.assertEqual(check_text(cad("const c = cad.collision(p, method: \"hull\");")).diags.codes(),
                         ["TYPE_MISMATCH"])

    def test_build_writes_mesh_and_view_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "v.dp"
            f.write_text(cad("export const c = cad.collision(p, tolerance: 0.5 mm);"), encoding="utf-8")
            out = Path(tmp) / "out"
            self.assertEqual(main(["build", str(f), "--out", str(out)]), 0)
            info = json.loads((out / "parts_c.view.json").read_text(encoding="utf-8"))
            self.assertEqual(info["view"], "collision")
            self.assertEqual(info["error_bound_mm"], 0.5)
            self.assertTrue((out / "parts_c.stl").exists())


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Measured(unittest.TestCase):
    MEAS = ("export const m = cad.as_built(p, feature: p.features.bore, "
            "x: measured(30.12 mm ± 0.01 mm, source: \"CMM\"), source: \"CMM report 7\");\n")

    def test_P08_measured_and_nominal_stay_distinct(self):
        v = values(cad(self.MEAS + "export const mx = m.features.bore.x;\nexport const nx = p.features.bore.x;"))
        self.assertAlmostEqual(v["parts.mx"].n, 0.03012)
        self.assertAlmostEqual(v["parts.nx"].n, 0.030)  # the design is not overwritten
        m = v["parts.m"]
        self.assertNotEqual(m.rev, m.source_rev)
        self.assertEqual(m.source_rev, std_cad.revision(v["parts.p"]))
        self.assertEqual(m.measured_from, "CMM report 7")

    def test_P08_different_measurements_are_different_revisions(self):
        a = values(cad(self.MEAS))["parts.m"].rev
        b = values(cad(self.MEAS.replace("30.12 mm", "30.10 mm")))["parts.m"].rev
        self.assertNotEqual(a, b)

    def test_measurements_accumulate(self):
        v = values(cad(self.MEAS + "export const m2 = cad.as_built(m, feature: p.features.bore, "
                                   "diameter: measured(8.04 mm ± 0.005 mm, source: \"pin gauge\"), source: \"gauge\");\n"
                                   "export const x = m2.features.bore.x;\nexport const d = m2.features.bore.diameter;"))
        self.assertAlmostEqual(v["parts.x"].n, 0.03012)
        self.assertAlmostEqual(v["parts.d"].n, 0.00804)
        self.assertEqual(v["parts.m2"].measured_from, "CMM report 7, gauge")

    def test_measured_view_is_not_the_design(self):
        self.assertEqual(codes(cad(self.MEAS + "const v = cad.volume(m);")), ["TYPE_MISMATCH"])

    def test_dimension_the_feature_does_not_have(self):
        r = check_text(cad("const m = cad.as_built(p, feature: p.features.bore, width: 3 mm, source: \"x\");"))
        self.assertEqual(r.diags.codes(), ["MEMBER_UNDEFINED"])

    def test_feature_of_another_part(self):
        r = check_text(cad("const q = cad.hole(plate, x: 0 mm, y: 0 mm, diameter: 4 mm, name: \"pin\");\n"
                           "const m = cad.as_built(p, feature: q.features.pin, x: 1 mm, source: \"x\");"))
        self.assertEqual(r.diags.codes(), ["FEATURE_REFERENCE_INVALID"])


if __name__ == "__main__":
    unittest.main()
