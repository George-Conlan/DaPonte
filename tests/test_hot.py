"""Hot-section structures (roadmap item 98): a spinning bar in CalculiX against the closed-form centrifugal
stretch, creep rupture by Larson-Miller, and low-cycle fatigue by Manson's universal slopes."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import hot, std_fea

OK, WHY = std_fea.available()
RHO, E = 4430.0, 113.8e9  # Ti-6Al-4V
A, B, W = 0.020, 0.120, 3000.0  # bar from 20 mm to 120 mm off the axis, 3000 rad/s


def model(study: str) -> str:
    return wrap(f"""export @cad module parts {{
    import std.cad as cad;
    import std.material as mat;
    export const blade = mat.assign(cad.translate(cad.box(size: [100 mm, 10 mm, 10 mm]), x: 70 mm),
                                    mat.named("ti-6al-4v"));
}}
export @test module check {{
    import std.fea as fea;
    {study}
}}""")


SPIN = ('export const s = fea.static(part: parts.blade, supports: ["-x"], '
        'loads: [fea.spin(rpm: {rpm} rpm, axis: [0, 0, 1])], mesh: 5 mm, levels: 2);')
RPM = W * 60 / (2 * math.pi)


class Life(unittest.TestCase):
    def test_larson_miller(self):
        curve = hot.ALLOYS["inconel-718"][0]
        # on a tabulated point the life is exact: P = 21200 at 700 MPa
        self.assertAlmostEqual(hot.rupture_hours(curve, 700, 923.15), 10 ** (21200 / 923.15 - 20), places=6)
        # hotter or more stressed means shorter
        self.assertGreater(hot.rupture_hours(curve, 500, 923.15), hot.rupture_hours(curve, 600, 923.15))
        self.assertGreater(hot.rupture_hours(curve, 500, 900), hot.rupture_hours(curve, 500, 950))

    def test_universal_slopes(self):
        su, e, ra = 1241e6, 200e9, 0.3
        n = hot.lcf_cycles(0.006, su, e, ra)
        d = math.log(1 / (1 - ra))
        self.assertAlmostEqual(3.5 * su / e * n ** -0.12 + d ** 0.6 * n ** -0.6, 0.006, places=9)
        self.assertGreater(hot.lcf_cycles(0.004, su, e, ra), n)

    def test_language_without_fea(self):
        v = values(wrap("""    import std.fea as fea;
    export const life = fea.creep_life(stress: 700 MPa, temperature: 650 degC, alloy: "inconel-718");""")
                   .replace("module t {", "@test module t {"))
        self.assertAlmostEqual(v["life"].n / 3600, 10 ** (21200 / 923.15 - 20), places=6)
        r = check_text(wrap("""    import std.fea as fea;
    const life = fea.creep_life(stress: 700 MPa, temperature: 650 degC, alloy: "unobtanium");""")
                       .replace("module t {", "@test module t {"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])


@unittest.skipUnless(OK, WHY)
class Spinning(unittest.TestCase):
    def test_centrifugal_stretch_matches_theory(self):
        v = values(model(SPIN.format(rpm=f"{RPM:.10g}")))
        s = v["check.s"]
        tip = RHO * W * W / E * (B * B * (B - A) / 2 - (B ** 3 - A ** 3) / 6)
        self.assertAlmostEqual(s.daponte_member("max_displacement").n, tip, delta=0.03 * tip, msg=s.report())
        # the root carries the whole bar's pull: rho w^2 (b^2 - a^2) / 2 on average, more at the clamped edges
        root = RHO * W * W * (B * B - A * A) / 2
        self.assertGreater(s.max_stress(), 0.95 * root)

    def test_creep_and_lcf_checks(self):
        v = values(model(SPIN.format(rpm=f"{RPM:.10g}") + """
    export const hot = fea.creep(s, temperature: 450 degC, hours: 1000 h);
    export const cool = fea.creep(s, temperature: 300 degC, hours: 1000 h);
    export const starts = fea.lcf(s, cycles: 10000);"""))
        for k in ("hot", "cool", "starts"):
            self.assertIn(v[f"check.{k}"].status, ("pass", "fail", "unknown"))
        if v["check.s"].converged:
            self.assertEqual(v["check.cool"].status, "pass", v["check.cool"].message)
            self.assertIn("above 673", v["check.hot"].message)
            self.assertEqual(v["check.starts"].status, "pass", v["check.starts"].message)
        else:
            self.assertEqual(v["check.cool"].status, "unknown")


if __name__ == "__main__":
    unittest.main()
