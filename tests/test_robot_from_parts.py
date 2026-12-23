"""Robots built from CAD parts (roadmap item 45; spec 7.3, 9.2, 9.4): link mass properties about the
joint bore, offsets between bores, and bore tolerances flowing into kinematics. Skipped without CadQuery."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad
from daponte import tolerance as tol


def model(bore_tol: str = "", extra: str = "") -> str:
    return wrap(f"""frame base;
export @cad module parts {{
    import std.cad as cad;
    import std.material as mat;
    const bar = cad.translate(cad.extrude(cad.rect(240 mm, 30 mm), 6 mm), x: 100 mm);
    const one = cad.hole(bar, x: 0 mm, y: 0 mm, diameter: 8 mm, name: "shoulder");
    export const upper = mat.assign(cad.hole(one, x: 200 mm{bore_tol}, y: 0 mm, diameter: 8 mm, name: "elbow"),
                                    mat.named("6061-t6"));
    export const fore = mat.assign(cad.hole(bar, x: 0 mm, y: 0 mm, diameter: 8 mm, name: "elbow"),
                                   mat.named("pla"));
}}
@mechanics module m {{
    import std.mechanics as mech;
    export const l1 = mech.link_from(parts.upper, joint: parts.upper.features.shoulder,
                                     next: parts.upper.features.elbow);
    export const l2 = mech.link_from(parts.fore, joint: parts.fore.features.elbow);
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, link: l1),
        mech.revolute("elbow", axis: "z", offset: l1.to_next, lower: -150 deg, upper: 150 deg, link: l2)
    ], tool: [150 mm, 0 mm, 0 mm]);
    export const tip = mech.fk(arm, [30 deg, 0 deg]);
    {extra}
}}""")


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class FromParts(unittest.TestCase):
    def test_link_mass_properties_about_the_bore(self):
        v = values(model())
        l1 = v["m.l1"]
        bar_vol = 240 * 30 * 6 - 2 * math.pi * 16 * 6  # mm^3
        self.assertAlmostEqual(l1.props.mass.n, bar_vol * 2.70e-6, places=6)
        # the bar spans x -20..220 around the shoulder bore; both bores remove equal material symmetrically
        self.assertAlmostEqual(l1.props.com[0].n, 0.100, places=6)
        self.assertAlmostEqual(l1.props.com[2].n, 0.0, places=9)  # measured from mid-thickness
        self.assertAlmostEqual(l1.to_next[0].n, 0.200, places=9)

    def test_kinematics_follow_the_bores(self):
        v = values(model())
        x, y, _ = (c.n for c in v["m.tip"].xyz)
        reach = 0.200 + 0.150
        self.assertAlmostEqual(x, reach * math.cos(math.radians(30)), places=9)
        self.assertAlmostEqual(y, reach * math.sin(math.radians(30)), places=9)

    def test_bore_tolerance_reaches_the_tool(self):
        v = values(model(bore_tol=" ± 0.1 mm"))
        tip_x = v["m.tip"].xyz[0]
        self.assertTrue(tip_x.c)
        r = tol.analyze(tip_x.n, tip_x.c)
        self.assertAlmostEqual(r.wc_upper, 0.0001 * math.cos(math.radians(30)), places=9)

    def test_changing_the_part_changes_the_robot(self):
        a = values(model())["m.arm"].joints[0].mass.n
        b = values(model().replace('mat.named("6061-t6")', 'mat.named("1018")'))["m.arm"].joints[0].mass.n
        self.assertAlmostEqual(b / a, 7870 / 2700, places=6)

    def test_gravity_and_dynamics_use_the_part_inertia(self):
        v = values(model(extra="export const mm = mech.gravity_torques(arm, [0 deg, 0 deg]);"))
        self.assertEqual(len(v["m.mm"]), 2)
        arm = v["m.arm"]
        self.assertIsNotNone(arm.joints[0].inertia)

    def test_link_needs_bores_of_that_part(self):
        # both parts have a bore named "elbow": the name passes the static check, the actual feature does not
        src = model().replace("next: parts.upper.features.elbow", "next: parts.fore.features.elbow")
        r = check_text(src)
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["FEATURE_REFERENCE_INVALID"])
        self.assertIn("belongs to a different part", r.diags.items[0].message)

    def test_link_without_next_has_no_offset(self):
        r = check_text(model(extra="const bad = l2.to_next;"))
        self.assertEqual(r.diags.codes(), ["MEMBER_UNDEFINED"])

    def test_link_needs_a_material(self):
        src = model().replace('mat.assign(cad.hole(bar, x: 0 mm, y: 0 mm, diameter: 8 mm, name: "elbow"),\n'
                              '                                   mat.named("pla"))',
                              'cad.hole(bar, x: 0 mm, y: 0 mm, diameter: 8 mm, name: "elbow")')
        r = check_text(src)
        self.assertEqual(r.diags.codes(), ["MATERIAL_MISSING"])


if __name__ == "__main__":
    unittest.main()
