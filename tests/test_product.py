"""Consumer products (roadmap item 123): vessel capacity exact for frustums, moldability checks that catch straight
walls, thin and uneven walls and undercuts, and the drop estimate's energy balance."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import product as P
from daponte import std_cad

CAD = std_cad.available()


class Vessels(unittest.TestCase):
    def test_capacity_is_exact(self):
        # a cylinder and a cone frustum, by hand
        v = P.Vessel("c", ((0.04, 0.0), (0.04, 0.2)), 0.002, 0.003)
        self.assertAlmostEqual(v.capacity(), math.pi * 0.038 ** 2 * 0.197, places=15)
        f = P.Vessel("f", ((0.05, 0.0), (0.03, 0.1)), 0.002, 0.002)
        r0, r1 = 0.048 - 0.002 * 0.02 / 0.1 * 0 - 0.0004, 0.028
        del r0, r1
        inner = f.inner()
        h = inner[1][1] - inner[0][1]
        expect = math.pi * h / 3 * (inner[0][0] ** 2 + inner[0][0] * inner[1][0] + inner[1][0] ** 2)
        self.assertAlmostEqual(f.capacity(), expect, places=15)

    def test_language(self):
        v = values(wrap("""    import std.product as prod;
    export const bottle = prod.vessel(name: "bottle", radii: [36 mm, 36 mm, 15 mm, 15 mm],
                                      heights: [0 mm, 190 mm, 220 mm, 240 mm], wall: 1.5 mm, base: 2 mm);
    export const holds = bottle.capacity;"""))
        self.assertAlmostEqual(v["holds"].n, v["bottle"].v.capacity(), places=15)
        self.assertIn("mL", v["bottle"].report())
        r = check_text(wrap("""    import std.product as prod;
    const bad = prod.vessel(name: "b", radii: [5 mm, 5 mm], heights: [0 mm, 10 mm], wall: 6 mm, base: 1 mm);"""))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["PRODUCT_INVALID"])


@unittest.skipUnless(CAD, "CadQuery is not installed")
class Molding(unittest.TestCase):
    def check(self, radii: str, heights: str, wall: str = "1.2 mm", base: str = "1.5 mm", extra: str = "") -> object:
        return values(wrap(f"""    import std.product as prod;
    export const cap = prod.part(prod.vessel(name: "cap", radii: {radii}, heights: {heights}, wall: {wall}, base: {base}));
    export const c = prod.mold_check(cap, pull: [0, 0, 1], min_draft: 1 deg, min_wall: 0.8 mm{extra});"""))["c"]

    def test_drafted_cap_passes_and_straight_fails(self):
        # a cup molded opening upward: walls widen toward the opening so the core lifts out and the cavity drops away
        good = self.check("[16.4 mm, 17 mm]", "[0 mm, 15 mm]")
        self.assertEqual(good.status, "pass", good.message)
        straight = self.check("[17 mm, 17 mm]", "[0 mm, 15 mm]")
        self.assertEqual(straight.status, "fail")
        self.assertIn("draft", straight.message)

    def test_walls(self):
        thin = self.check("[16.4 mm, 17 mm]", "[0 mm, 15 mm]", wall="0.5 mm", base="0.6 mm")
        self.assertIn("thinnest wall", thin.message)
        uneven = self.check("[16.4 mm, 17 mm]", "[0 mm, 15 mm]", wall="1 mm", base="5 mm")
        narrowing = self.check("[17 mm, 16.4 mm]", "[0 mm, 15 mm]")
        self.assertIn("undercuts", narrowing.message)  # narrowing toward the opening traps the core
        self.assertIn("more than 3:1", uneven.message)
        blow = self.check("[17 mm, 17 mm]", "[0 mm, 15 mm]", extra=', process: "blow"')
        self.assertEqual(blow.status, "pass", blow.message)  # blow molding has no draft rule here

    def test_undercut_found(self):
        import cadquery as cq
        box = cq.Workplane("XY").box(50, 50, 20).cut(cq.Workplane("XY").box(60, 10, 6))
        r = P.mold_checks(box.val().wrapped, (0, 0, 1), math.radians(1))
        self.assertGreater(len(r["undercut"]), 0)
        plain = cq.Workplane("XY").box(50, 50, 20)
        self.assertEqual(len(P.mold_checks(plain.val().wrapped, (0, 0, 1), math.radians(1))["undercut"]), 0)


class WaterBottle(unittest.TestCase):
    def test_reference_project(self):
        from pathlib import Path

        from daponte import std_fea
        ok, why = std_fea.available()
        if not ok:
            self.skipTest(why)
        v = values((Path(__file__).resolve().parents[1] / "examples" / "water_bottle.dp").read_text(encoding="utf-8"))
        self.assertTrue(0.75e-3 < v["design.holds"].n < 0.8e-3)  # 750 mL with headspace below the rim
        for k in ("checks.body_moldable", "checks.cap_moldable"):
            self.assertEqual(v[k].status, "pass", v[k].message)
        drop = v["checks.full_drop"]
        self.assertIn("screening estimate", drop.report())
        self.assertGreater(drop.f, 0)


class Drop(unittest.TestCase):
    def test_energy_balance(self):
        f, s = P.drop(10e6, 0.001, 500.0, 0.8, 1.5)
        k = 500 / 0.001
        self.assertAlmostEqual(0.5 * f * f / k, 0.8 * 9.80665 * 1.5, places=9)  # all the drop energy stored
        self.assertAlmostEqual(s, 10e6 * f / 500, places=6)


if __name__ == "__main__":
    unittest.main()
