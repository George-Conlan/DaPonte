"""@component with std.component (roadmap item 70; spec 13.1-13.2): one component with several views,
consumers rejected statically when a view is missing, and the cross-view invariants checked when it is built.
The CAD-backed tests are skipped without CadQuery."""

import unittest

from helpers import check_text, evaluate, values, wrap, needs_cad

from daponte import std_cad

PARTS = """export @cad module parts {
import std.cad as cad;
import std.material as mat;
export const shape = cad.extrude(cad.rect(60 mm, 20 mm), 5 mm);
export const other = cad.extrude(cad.rect(70 mm, 20 mm), 5 mm);
export const bracket = mat.assign(shape, mat.named("6061-t6"));
export const coll = cad.collision(bracket, tolerance: 0.5 mm);
export const coll_other = cad.collision(mat.assign(other, mat.named("6061-t6")), tolerance: 0.5 mm);
export const props = mat.properties(bracket);
export const props_other = mat.properties(mat.assign(other, mat.named("6061-t6")));
}
"""


def model(define: str, use: str = "", arm: str = "80 mm") -> str:
    return wrap(PARTS + f"""export @component module servo {{
import std.component as comp;
const arm_length = {arm};
export const bracket = {define};
{use}
}}""")


FULL = ('comp.define(name: "bracket", revision: "r3", design: parts.bracket, collision: parts.coll, '
        'mechanical: comp.mechanical(parts.props, source: "design"), '
        'params: [comp.param("arm_length", value: arm_length, min: 40 mm, max: 120 mm, calibrated: [60 mm, 100 mm])])')


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Views(unittest.TestCase):
    def test_a_missing_view_is_a_compile_time_error(self):
        r = check_text(wrap("""@component module servo {
import std.component as comp;
export const c = comp.define(name: "bare", revision: "r1");
export const d = c.collision;
}"""))
        self.assertEqual(r.diags.codes(), ["COMPONENT_VIEW_MISSING"])
        self.assertIn("it provides: no views", r.diags.render() if hasattr(r.diags, "render")
                      else "\n".join(d.render() for d in r.diags))

    def test_only_component_modules_may_import_it(self):
        r = check_text(wrap("""@mechanics module m {
import std.component as comp;
}"""))
        self.assertTrue(r.diags.codes())

    @needs_cad
    def test_mechanical_source_must_be_stated(self):
        self.assertIn("TYPE_MISMATCH", check_text(model(FULL.replace('source: "design"', 'source: "guess"')))
                      .diags.codes())

    @needs_cad
    def test_parameter_units_are_checked(self):
        self.assertEqual(check_text(model(FULL.replace("max: 120 mm", "max: 120 g"))).diags.codes(),
                         ["TYPE_UNIT_MISMATCH"])


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Invariants(unittest.TestCase):
    def test_consistent_component_builds_and_exposes_its_views(self):
        v = values(model(FULL, use="export const m = bracket.mechanical; export const r = bracket.report;"))
        c = v["servo.bracket"]
        self.assertEqual(sorted(c.views), ["collision", "design", "mechanical"])
        self.assertEqual(v["servo.r"], "bracket r3: views design, collision, mechanical")
        self.assertEqual(v["servo.m"].source, "design")

    def test_collision_view_of_another_revision_is_rejected(self):
        self.assertEqual(codes(model(FULL.replace("collision: parts.coll", "collision: parts.coll_other"))),
                         ["COMPONENT_INVARIANT_VIOLATED"])

    def test_computed_mass_must_match_the_design(self):
        self.assertEqual(codes(model(FULL.replace("comp.mechanical(parts.props", "comp.mechanical(parts.props_other"))),
                         ["COMPONENT_INVARIANT_VIOLATED"])
        # the same numbers labelled as measured are the user's claim, not a computed view
        values(model(FULL.replace('comp.mechanical(parts.props, source: "design")',
                                  'comp.mechanical(parts.props_other, source: "measured")')))

    def test_parameter_outside_bounds(self):
        self.assertEqual(codes(model(FULL, arm="130 mm")), ["COMPONENT_PARAMETER_OUT_OF_RANGE"])

    def test_no_silent_extrapolation(self):
        self.assertEqual(codes(model(FULL, arm="110 mm")), ["COMPONENT_PARAMETER_OUT_OF_RANGE"])
        v = values(model(FULL.replace("calibrated: [60 mm, 100 mm]", "calibrated: [60 mm, 100 mm], extrapolate: true"),
                         arm="110 mm"))
        self.assertIn("arm_length extrapolated beyond its calibrated range", v["servo.bracket"].report())

    def test_duplicate_parameter_names(self):
        self.assertEqual(check_text(model(FULL[:-2] + (", comp.param(\"arm_length\", value: arm_length, "
                                                       "min: 40 mm, max: 120 mm)])"))).diags.codes(),
                         ["DUPLICATE_DECLARATION"])


if __name__ == "__main__":
    unittest.main()
