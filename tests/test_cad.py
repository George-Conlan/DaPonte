"""@cad / std.cad (milestone M2; spec 7.3, 9.2, P04/P05 in 18.3). Skipped without CadQuery."""

import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values, wrap

from daponte import std_cad
from daponte import tolerance as tol

ROOT = Path(__file__).resolve().parents[1]


def cad(body: str) -> str:
    return wrap("@cad module parts {\nimport std.cad as cad;\n" + body + "\n}")


BAR = ("const bar = cad.box(size: [100 mm, 20 mm, 5 mm]);\n"
       "export const p = cad.hole(bar, x: 30 mm, y: 0 mm, diameter: 6 mm, name: \"bore\");\n")


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Cad(unittest.TestCase):
    def test_box_volume(self):
        v = values(cad("export const b = cad.box(size: [100 mm, 20 mm, 5 mm]);\nexport const vol = cad.volume(b);"))
        self.assertAlmostEqual(v["parts.vol"].n, 100e-3 * 20e-3 * 5e-3)

    def test_hole_removes_material_and_names_feature(self):
        v = values(cad(BAR + "export const vol = cad.volume(p);\nexport const d = p.features.bore.diameter;"))
        import math
        expect = 100 * 20 * 5 - math.pi * 3**2 * 5  # mm^3
        self.assertAlmostEqual(v["parts.vol"].n * 1e9, expect, places=2)
        self.assertAlmostEqual(v["parts.d"].n, 0.006)
        self.assertEqual(list(v["parts.p"].features), ["bore"])

    def test_P05_missing_feature_is_a_compile_error(self):
        r = check_text(cad(BAR + "const d = p.features.bearing.diameter;"))
        self.assertEqual(r.diags.codes(), ["FEATURE_REFERENCE_INVALID"])
        self.assertIn("bore", r.diags.items[0].notes[0])

    def test_P04_feature_survives_parameter_change(self):
        for length in ("100 mm", "140 mm"):
            src = cad(f"const bar = cad.box(size: [{length}, 20 mm, 5 mm]);\n"
                      "export const p = cad.hole(bar, x: 30 mm, y: 0 mm, diameter: 6 mm, name: \"bore\");\n"
                      "export const x = p.features.bore.x;")
            self.assertAlmostEqual(values(src)["parts.x"].n, 0.030)

    def test_duplicate_feature_name(self):
        src = cad(BAR + "const q = cad.hole(p, x: -30 mm, y: 0 mm, diameter: 6 mm, name: \"bore\");")
        self.assertEqual(codes(src), ["FEATURE_DUPLICATE"])

    def test_feature_name_must_be_literal(self):
        src = cad("const bar = cad.box(size: [100 mm, 20 mm, 5 mm]);\nconst nm = \"bore\";\n"
                  "const p = cad.hole(bar, x: 0 mm, y: 0 mm, diameter: 6 mm, name: nm);")
        self.assertEqual(codes(src), ["FEATURE_NAME_INVALID"])

    def test_hole_outside_part(self):
        r = check_text(cad("const bar = cad.box(size: [100 mm, 20 mm, 5 mm]);\n"
                           "const p = cad.hole(bar, x: 500 mm, y: 0 mm, diameter: 6 mm, name: \"far\");"))
        evaluate(r)
        self.assertIn("FEATURE_INVALID", r.diags.codes())

    def test_hole_breaking_through_edge(self):
        # A 20 mm-wide box spans y -10..10, so a hole centered at y = 10 cuts a half-moon notch.
        r = check_text(cad("const bar = cad.box(size: [100 mm, 20 mm, 5 mm]);\n"
                           "const p = cad.hole(bar, x: 0 mm, y: 10 mm, diameter: 6 mm, name: \"edge\");"))
        evaluate(r)
        self.assertIn("FEATURE_INVALID", r.diags.codes())
        self.assertIn("centered on the origin", r.diags.items[-1].help)

    def test_overlapping_holes(self):
        r = check_text(cad(BAR + "const q = cad.hole(p, x: 33 mm, y: 0 mm, diameter: 6 mm, name: \"overlap\");"))
        evaluate(r)
        self.assertIn("FEATURE_INVALID", r.diags.codes())

    def test_part_returning_function(self):
        src = cad("fn plate(l: Length, w: Length) -> Part =\n"
                  "    cad.translate(cad.box(size: [l, w, 5 mm]), x: l / 2, y: w / 2);\n"
                  "export const p = cad.hole(plate(100 mm, 20 mm), x: 10 mm, y: 10 mm, diameter: 6 mm, name: \"a\");\n"
                  "export const vol = cad.volume(p);")
        v = values(src)
        import math
        self.assertAlmostEqual(v["parts.vol"].n * 1e9, 100 * 20 * 5 - math.pi * 9 * 5, places=2)

    def test_impossible_fillet(self):
        r = check_text(cad("const bar = cad.box(size: [100 mm, 20 mm, 5 mm]);\n"
                           "const p = cad.fillet_edges(bar, radius: 15 mm);"))
        evaluate(r)
        self.assertIn("CAD_OPERATION_FAILED", r.diags.codes())

    def test_units_checked(self):
        self.assertEqual(codes(cad("const b = cad.box(size: [1 m, 2 s, 3 m]);")), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(cad("const b = cad.box(size: [1 m, 2 m]);")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(cad("const c = cad.cylinder(radius: 1 kg, height: 1 m);")), ["TYPE_UNIT_MISMATCH"])

    def test_std_cad_needs_cad_module(self):
        self.assertEqual(codes(wrap("import std.cad as cad;")), ["DOMAIN_CAPABILITY_REQUIRED"])

    def test_mass_from_geometry(self):
        v = values(cad("const b = cad.box(size: [100 mm, 10 mm, 10 mm]);\n"
                       "export const mass = cad.mass(b, density: 1000 [kg/m^3]);"))
        self.assertAlmostEqual(v["parts.mass"].n, 0.010)

    def test_translate_moves_features(self):
        v = values(cad(BAR + "export const q = cad.translate(p, x: 10 mm);\nexport const x = q.features.bore.x;"))
        self.assertAlmostEqual(v["parts.x"].n, 0.040)

    def test_feature_tolerance_flows_into_checks(self):
        src = wrap("const span = 100 mm ± 0.2 mm;\n@cad module parts {\nimport std.cad as cad;\n"
                   "const bar = cad.box(size: [span + 20 mm, 20 mm, 5 mm]);\n"
                   "const a = cad.hole(bar, x: -span / 2, y: 0 mm, diameter: 6 mm, name: \"left\");\n"
                   "export const b = cad.hole(a, x: span / 2, y: 0 mm, diameter: 6 mm, name: \"right\");\n"
                   "export const pitch = b.features.right.x - b.features.left.x;\n}")
        v = values(src)["parts.pitch"]
        self.assertAlmostEqual(v.n, 0.100)
        self.assertAlmostEqual(tol.analyze(v.n, v.c).wc_upper, 0.0002)

    def test_forearm_example_builds(self):
        import contextlib
        import io

        from daponte.cli import main
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()):
            rc = main(["build", str(ROOT / "examples/forearm/src/forearm.dp"), "--out", out])
            self.assertEqual(rc, 0)
            stl = Path(out) / "parts_forearm.stl"
            self.assertTrue(stl.is_file() and stl.stat().st_size > 1000)
            self.assertTrue((Path(out) / "parts_forearm.step").is_file())


if __name__ == "__main__":
    unittest.main()
