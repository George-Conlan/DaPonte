"""std.analysis with model fidelity (roadmap item 55; spec 9.5): beam deflection and stress from a stated
structural model, recorded as inferred provenance; a rigid-body model is refused for deflection."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import provenance, std_cad

PARTS = """export @cad module parts {
    import std.material as mat;
    export const al = mat.named("6061-t6");
    export const foam = mat.material(name: "foam", density: 0.03 [g/cm^3]);
}
"""


def model(body: str) -> str:
    return wrap(PARTS + "@test module checks {\nimport std.analysis as an;\n" + body + "\n}")


@unittest.skipUnless(std_cad.available(), "materials live in @cad, which needs CadQuery")
class Beams(unittest.TestCase):
    def test_cantilever_deflection_and_stress(self):
        v = values(model("export const d = an.beam_deflection(length: 200 mm, width: 20 mm, height: 5 mm, "
                         "material: parts.al, load: 10 N);\n"
                         "export const s = an.beam_stress(length: 200 mm, width: 20 mm, height: 5 mm, load: 10 N);"))
        i = 0.020 * 0.005 ** 3 / 12
        self.assertAlmostEqual(v["checks.d"].n, 10 * 0.2 ** 3 / (3 * 68.9e9 * i), places=9)
        self.assertAlmostEqual(v["checks.s"].n, 10 * 0.2 * 0.0025 / i, delta=1)
        self.assertAlmostEqual(v["checks.s"].n / 1e6, 24.0, places=6)

    def test_simply_supported(self):
        v = values(model("export const d = an.beam_deflection(length: 200 mm, width: 20 mm, height: 5 mm, "
                         "material: parts.al, load: 10 N, support: \"simply_supported\");"))
        i = 0.020 * 0.005 ** 3 / 12
        self.assertAlmostEqual(v["checks.d"].n, 10 * 0.2 ** 3 / (48 * 68.9e9 * i), places=10)

    def test_the_answer_states_its_model(self):
        r = check_text(model("export const d = an.beam_deflection(length: 200 mm, width: 20 mm, height: 5 mm, "
                             "material: parts.al, load: 10 N);"))
        sym = next(s for s in r.checker.symbols if s.qualified == "checks.d")
        labels = [s.label for s in provenance.sources_of(r.checker, sym) if s.kind == "inferred"]
        self.assertTrue(any("Euler-Bernoulli cantilever beam" in lb and "small deflection" in lb for lb in labels))

    def test_tolerances_carry_through(self):
        v = values(model("export const d = an.beam_deflection(length: 200 mm, width: 20 mm, height: 5 mm ± 0.1 mm, "
                         "material: parts.al, load: 10 N);"))
        self.assertTrue(v["checks.d"].c)

    def test_margin_against_strength(self):
        v = values(model("const s = an.beam_stress(length: 200 mm, width: 20 mm, height: 5 mm, load: 10 N);\n"
                         "export const ok = an.margin(required: s, available: mat_strength, at_least: 2, method: \"worst_case_linear\");\n"
                         "const mat_strength = 276 MPa;"))
        self.assertEqual(v["checks.ok"].status, "pass")

    def test_needs_stiffness(self):
        r = check_text(model("const d = an.beam_deflection(length: 200 mm, width: 20 mm, height: 5 mm, "
                             "material: parts.foam, load: 10 N);"))
        self.assertEqual(r.diags.codes(), ["MATERIAL_PROPERTY_MISSING"])

    def test_inputs_are_checked(self):
        self.assertEqual(check_text(model("const s = an.beam_stress(length: 200 mm, width: 20 mm, height: 5 mm, "
                                          "load: 10 kg);")).diags.codes(), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(check_text(model("const s = an.beam_stress(length: 200 mm, width: 20 mm, height: 5 mm, "
                                          "load: 10 N, support: \"fixed\");")).diags.codes(), ["TYPE_MISMATCH"])
        r = check_text(model("export const s = an.beam_stress(length: 200 mm, width: 20 mm, height: 0 mm, load: 10 N);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["ANALYSIS_INVALID"])


class Fidelity(unittest.TestCase):
    def test_rigid_robot_cannot_answer_deflection(self):
        src = wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("a", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg)
    ], tool: [100 mm, 0 mm, 0 mm]);
}
@test module checks {
    import std.analysis as an;
    const sag = an.deflection(m.arm, [0 deg]);
}""")
        r = check_text(src)
        self.assertEqual(r.diags.codes(), ["ANALYSIS_MODEL_INSUFFICIENT"])
        self.assertIn("an.beam_deflection", r.diags.items[0].help)


if __name__ == "__main__":
    unittest.main()
