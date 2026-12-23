"""Water and robots (roadmap item 162; std.naval written in Da Ponte since item 168). Checked against the formulas:
Lame's hoop stress, Windenburg and Trilling's buckling pressure and a clamped plate's edge stress give the collapse
pressures, the rated depth is the weakest over its safety factor; a tether drags 1/2 rho Cd d L v^2; and a box
hull's GM is T / 2 + B^2 cw / (12 T cb) - KG with T from its displacement."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte.evaluator import OptVal

G = 9.80665

BODY = """@mechanics module m {
    import std.naval as nav;
    export const tube = nav.housing(radius: 50 mm, wall: 5 mm, length: 300 mm, material: "aluminium", cap: 10 mm);
    export const cable = nav.tether(diameter: 8 mm, length: 50 m);
    export const boat = nav.boat(length: 1.2 m, beam: 0.5 m, mass: 25 kg, cg_height: 0.15 m);
    BODY
}"""


def src(body: str) -> str:
    return wrap(BODY.replace("BODY", body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def field(record, name):
    v = record.fields[name]
    return v.value if isinstance(v, OptVal) else v


class Housings(unittest.TestCase):
    def test_collapse_pressures(self):
        h = values(src("export const z = 1;"))["m.tube"]
        b, a, t, D, L = 0.05, 0.045, 0.005, 0.1, 0.3
        self.assertAlmostEqual(field(h, "yield_pressure").n, 276e6 * (b * b - a * a) / (2 * b * b), places=3)
        buck = 2.42 * 69e9 * (t / D) ** 2.5 / ((1 - 0.33 ** 2) ** 0.75 * (L / D - 0.45 * math.sqrt(t / D)))
        self.assertAlmostEqual(field(h, "buckle_pressure").n, buck, places=3)
        self.assertAlmostEqual(field(h, "cap_pressure").n, 276e6 * 4 * 0.01 ** 2 / (3 * a * a), places=3)

    def test_rated_depth(self):
        v = values(src("export const r = tube.rated_depth;"))
        h = v["m.tube"]
        limits = [(field(h, "yield_pressure").n, 1.5), (field(h, "buckle_pressure").n, 2.0),
                  (field(h, "cap_pressure").n, 1.5)]
        want = min(p / sf for p, sf in limits) / (1025 * G)
        self.assertAlmostEqual(v["m.r"].n, want, places=6)

    def test_depth_check(self):
        v = values(src('export const shallow = nav.depth_check(tube, depth: 100 m);\n'
                       'export const deep = nav.depth_check(tube, depth: 3000 m);'))
        self.assertEqual((v["m.shallow"].status, v["m.deep"].status), ("pass", "fail"))
        acrylic = values(src('export const t2 = nav.housing(radius: 50 mm, wall: 3 mm, length: 300 mm, '
                             'material: "acrylic");\nexport const d = nav.depth_check(t2, depth: 300 m);'))
        self.assertEqual(acrylic["m.d"].status, "fail")
        self.assertIn("no end cap given: its strength is not checked", acrylic["m.d"].message)


class Tethers(unittest.TestCase):
    def test_drag(self):
        v = values(src("export const ok = nav.tether_check(cable, current: 0.3 [m/s], thrust: 40 N);\n"
                       "export const swept = nav.tether_check(cable, current: 1 [m/s], thrust: 40 N);\n"
                       "export const f = nav.tether_drag(cable, 0.3 [m/s]);"))
        f = 0.5 * 1025 * 1.2 * 0.008 * 50 * 0.3 ** 2
        self.assertAlmostEqual(v["m.f"].n, f, places=12)
        self.assertIn(f"{f:.2f} N", v["m.ok"].message)
        self.assertEqual((v["m.ok"].status, v["m.swept"].status), ("pass", "fail"))


class Boats(unittest.TestCase):
    def test_draft_and_gm(self):
        v = values(src("export const d = boat.draft;\nexport const gm = boat.gm;"))
        T_ = 25 / (1025 * 1.2 * 0.5 * 0.5)
        self.assertAlmostEqual(v["m.d"].n, T_, places=12)
        self.assertAlmostEqual(v["m.gm"].n, T_ / 2 + 0.8 * 1.2 * 0.5 ** 3 / 12 / (25 / 1025) - 0.15, places=12)

    def test_stability(self):
        v = values(src("export const ok = nav.stability_check(boat, heel_moment: 5 [N*m], max_heel: 10 deg);\n"
                       "export const tall = nav.stability_check(nav.boat(length: 1.2 m, beam: 0.3 m, mass: 25 kg, "
                       "cg_height: 0.4 m), heel_moment: 5 [N*m]);"))
        gm = field(v["m.boat"], "gm").n
        heel = math.atan(5 / (25 * G * gm))
        self.assertIn(f"heels {math.degrees(heel):.2f} deg", v["m.ok"].message)
        self.assertEqual((v["m.ok"].status, v["m.tall"].status), ("pass", "fail"))

    def test_refusals(self):
        self.assertIn("NAVAL_INVALID", codes(src('export const t = nav.housing(radius: 5 mm, wall: 6 mm, length: 1 m, '
                                                 'material: "steel");')))
        self.assertIn("NAVAL_INVALID", codes(src('export const t = nav.housing(radius: 50 mm, wall: 5 mm, length: 1 m, '
                                                 'material: "cheese");')))
        self.assertIn("NAVAL_INVALID", codes(src('export const b = nav.boat(length: 1 m, beam: 0.5 m, mass: 5 kg, '
                                                 'cg_height: 0.1 m, water: "lava");')))


class WrittenInDaPonte(unittest.TestCase):
    def test_no_python_module(self):
        from daponte import domains
        from daponte.loader import STDLIB

        self.assertNotIn("std.naval", domains.REGISTRY)
        self.assertTrue((STDLIB / "naval.dp").is_file())

    def test_a_failed_requirement_points_at_the_call(self):
        text = src('export const t = nav.housing(radius: 5 mm, wall: 6 mm, length: 1 m, material: "steel");')
        r = check_text(text)
        evaluate(r)
        d = next(d for d in r.diags.items if d.code == "NAVAL_INVALID")
        self.assertEqual(d.span.source.name, "<input>")  # the user's line, not the library's
        self.assertIn("the wall thinner than the radius", d.message)


if __name__ == "__main__":
    unittest.main()
