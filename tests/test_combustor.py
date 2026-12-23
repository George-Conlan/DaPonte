"""Gas turbine combustors (roadmap item 187; std.combustor and std.heat's flames, written in Da Ponte). Checked against
independent working:

- the adiabatic flame at chemical equilibrium against Cantera (GRI-Mech 3.0, its full set of species) for methane
  and propane, lean, stoichiometric and rich, from 1 to 20 bar;
- the casing's size against Lefebvre's two rules worked out again here: the pressure-loss rule at the design point
  and the loading parameter, 73e6 at the low-power point;
- the air budget: every zone's air, the swirler's and the cooling air add up to the air in, and the primary and
  secondary zones burn at the equivalence ratios asked;
- each row of holes passes its air: Cd A sqrt(2 rho dP) over the row is its air, with Kaddah's discharge
  coefficient;
- the pattern factor from Lefebvre's correlation at the liner's length."""

import math
import unittest

from helpers import check_text, evaluate, values

from daponte.evaluator import OptVal

try:
    import cantera
    HAVE_CANTERA = True
except ImportError:
    HAVE_CANTERA = False

R_AIR = 287.05


def src(body: str) -> str:
    return ("@mechanics module m {\n    import std.combustor as comb;\n    import std.heat as heat;\n    "
            + body.replace("\n", "\n    ") + "\n}\n")


def v(body: str) -> dict:
    return values(src(body))


def codes(body: str) -> list:
    r = check_text(src(body))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def f(record, name):
    x = record.fields[name]
    x = x.value if isinstance(x, OptVal) else x
    return x.n if hasattr(x, "n") else x


def num(x):
    x = x.value if isinstance(x, OptVal) else x
    return x.n if hasattr(x, "n") else x


CAN = "export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, outlet: 1100 K);"
RING = ("export const c = comb.annular(air: 2.5 [kg/s], inlet: 600 K, pressure: 8 bar, outlet: 1300 K, "
        "mean_diameter: 250 mm, low_pressure: 1.2 bar, low_inlet: 420 K);")


@unittest.skipUnless(HAVE_CANTERA, "needs Cantera")
class Flames(unittest.TestCase):
    CASES = [("natural gas", "CH4", 4.0, 50.0e6, 450, 3e5, 1.0), ("natural gas", "CH4", 4.0, 50.0e6, 300, 1e5, 0.6),
             ("natural gas", "CH4", 4.0, 50.0e6, 700, 20e5, 1.3), ("propane", "C3H8", 8 / 3, 46.35e6, 500, 5e5, 0.9)]

    def test_against_cantera(self):
        gas = cantera.Solution("gri30.yaml")
        air = "O2:0.2095, N2:0.7809, AR:0.0093, CO2:0.0004"
        body = []
        want = []
        for i, (fuel, species, n_h, lhv, t3, p, phi) in enumerate(self.CASES):
            gas.TP = 298.15, p
            gas.set_equivalence_ratio(phi, species, air)
            yf = gas.Y[gas.species_index(species)]
            far = float(yf / (1 - yf))
            # Cantera's fuel at 25 degC and air at the inlet, mixed: the enthalpy std.heat starts from. Da Ponte takes
            # the fuel's heat of formation from its lower heating value, so give Cantera's fuel the same.
            a = cantera.Solution("gri30.yaml")
            a.TPX = t3, p, air
            fl = cantera.Solution("gri30.yaml")
            fl.TPX = 298.15, p, species + ":1"
            gas.HP = (1 - yf) * a.enthalpy_mass + yf * fl.enthalpy_mass, p
            gas.equilibrate("HP")
            body.append(f'export const b{i} = heat.burnt(inlet: {t3} K, fuel_air: {far!r}, pressure: {p} Pa, '
                        f'fuel: "{fuel}");')
            want.append((gas.T, gas["CO"].X[0], gas["OH"].X[0], gas["NO"].X[0], lhv, species))
        got = v("\n".join(body))
        for i, (t, co, oh, no, lhv, species) in enumerate(want):
            b = got[f"b{i}"]
            # the lower heating values Da Ponte uses (50.0 and 46.35 MJ/kg) differ from GRI-Mech's by under 0.2 %
            self.assertAlmostEqual(f(b, "temperature"), t, delta=6, msg=self.CASES[i])
            moles = [num(x) for x in f(b, "moles")]
            names = [str(num(x)) for x in f(b, "species")]
            self.assertAlmostEqual(moles[names.index("CO")], co, delta=max(0.05 * co, 2e-5), msg=self.CASES[i])
            self.assertAlmostEqual(moles[names.index("OH")], oh, delta=max(0.05 * oh, 2e-5), msg=self.CASES[i])
            self.assertAlmostEqual(moles[names.index("NO")], no, delta=max(0.05 * no, 2e-5), msg=self.CASES[i])
            self.assertAlmostEqual(sum(moles), 1, places=9)

    def test_dissociation_cools_the_flame(self):
        """Burnt completely (no CO, H2, OH...), stoichiometric kerosene would be some 150 K hotter."""
        got = v("export const t = heat.flame(inlet: 450 K, fuel_air: heat.stoichiometric(), pressure: 3 bar);\n"
                "export const lean = heat.flame(inlet: 450 K, fuel_air: 0.3 * heat.stoichiometric(), pressure: 3 bar);")
        self.assertLess(num(got["t"]), 2400)
        self.assertGreater(num(got["t"]), 2250)
        self.assertLess(num(got["lean"]), 1300)


class Can(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.got = v(CAN + "\nexport const ok = comb.check(c);\nexport const far = heat.fuel_air(inlet: 450 K, "
                    "outlet: 1100 K);\nexport const st = heat.stoichiometric();")

    def test_size_by_both_rules(self):
        c = self.got["c"]
        m, t3, p3 = 0.3, 450.0, 3e5
        a_aero = math.sqrt(R_AIR / 2 * (m * math.sqrt(t3) / p3) ** 2 * 37 / 0.06)
        d_aero = math.sqrt(4 * a_aero / math.pi)
        d_chem = (73e6 * m / (p3 ** 1.75 * math.exp(t3 / 300)) * 4 / math.pi) ** (1 / 2.75)
        self.assertAlmostEqual(f(c, "casing"), max(d_aero, d_chem), places=9)
        a_ref = math.pi * f(c, "casing") ** 2 / 4
        self.assertAlmostEqual(f(c, "liner"), math.sqrt(4 * 0.7 * a_ref / math.pi), places=9)
        theta = p3 ** 1.75 * a_ref * f(c, "casing") ** 0.75 * math.exp(t3 / 300) / m
        self.assertGreaterEqual(theta, 73e6 * (1 - 1e-9))
        self.assertAlmostEqual(f(c, "loading"), theta, delta=1)

    def test_air_budget(self):
        c = self.got["c"]
        far, st = num(self.got["far"]), num(self.got["st"])
        zones = [f(c, k) for k in ("primary", "secondary", "dilution")]
        air = [f(z, "air") for z in zones]
        swirl, cool = f(c, "swirler"), f(c, "cooling")
        self.assertAlmostEqual(sum(air) + swirl + cool, 0.3, places=12)
        self.assertAlmostEqual(0.3 * far / (air[0] + swirl), 1.0 * st, places=12)  # primary zone at phi = 1
        self.assertAlmostEqual(0.3 * far / (air[0] + swirl + air[1]), 0.8 * st, places=12)
        self.assertAlmostEqual(cool, 0.25 * 0.3, places=12)
        self.assertAlmostEqual(swirl, 0.1 * 0.3, places=12)
        self.assertAlmostEqual(f(c, "fuel_flow"), 0.3 * far, places=12)

    def test_holes_pass_their_air(self):
        c = self.got["c"]
        m, t3, p3 = 0.3, 450.0, 3e5
        rho3 = p3 / (R_AIR * t3)
        a_ref = math.pi * f(c, "casing") ** 2 / 4
        a_l = math.pi * f(c, "liner") ** 2 / 4
        dp_l = 0.8 * 0.06 * p3
        q_an = (m / (a_ref - a_l)) ** 2 / (2 * rho3)
        k = 1 + dp_l / q_an
        # the air in the annulus as each row draws on it: all but the swirler's, then less each row's
        m_sw, m_pz, m_sz = f(c, "swirler"), f(f(c, "primary"), "air"), f(f(c, "secondary"), "air")
        an = [m - m_sw, m - m_sw - m_pz, m - m_sw - m_pz - m_sz]
        for z, m_an in zip(("primary", "secondary", "dilution"), an):
            row = f(c, z)
            m_h = f(row, "air")
            alpha = m_h / m_an
            cd = 1.25 * (k - 1) / math.sqrt(4 * k * k - k * (2 - alpha) ** 2)
            self.assertAlmostEqual(f(row, "discharge"), cd, places=12, msg=z)
            area = f(row, "holes") * math.pi * f(row, "diameter") ** 2 / 4
            self.assertAlmostEqual(cd * area * math.sqrt(2 * rho3 * dp_l) / m_h, 1, places=9, msg=z)

    def test_pattern_factor(self):
        c = self.got["c"]
        m, t3, p3 = 0.3, 450.0, 3e5
        rho3 = p3 / (R_AIR * t3)
        a_ref = math.pi * f(c, "casing") ** 2 / 4
        q_ref = (m / a_ref) ** 2 / (2 * rho3)
        pf = 1 - math.exp(-1 / (0.070 * f(c, "length") / f(c, "liner") * 0.8 * 0.06 * p3 / q_ref))
        self.assertAlmostEqual(f(c, "pattern_factor"), pf, places=12)
        self.assertLessEqual(pf, 0.25 + 1e-12)

    def test_burns_well(self):
        c = self.got["c"]
        self.assertGreater(f(c, "flame"), 2200)
        self.assertGreaterEqual(f(f(c, "primary"), "reach"), 0.35)
        self.assertEqual(self.got["ok"].status, "pass")


class Annular(unittest.TestCase):
    def test_sized_at_the_low_power_point(self):
        """At 8 bar the pressure-loss rule alone gives a casing some 20 mm deep; at 1.2 bar and 420 K, where it must
        still burn, the loading rule needs about 85 mm."""
        got = v(RING + "\nexport const small = comb.annular(air: 2.5 [kg/s], inlet: 600 K, pressure: 8 bar, "
                "outlet: 1300 K, mean_diameter: 250 mm);\nexport const ok = comb.check(c);")
        c, small = got["c"], got["small"]
        m_low = 2.5 * (1.2 / 8) * math.sqrt(600 / 420)
        need = 73e6 * m_low / (1.2e5 ** 1.75 * math.exp(420 / 300))
        h = (need / (math.pi * 0.25)) ** (1 / 1.75)
        self.assertAlmostEqual(f(c, "casing"), h, places=9)
        self.assertGreater(f(c, "casing"), 3 * f(small, "casing"))
        self.assertAlmostEqual(f(c, "liner"), 0.7 * h, places=9)
        self.assertEqual(got["ok"].status, "pass")

    def test_the_inner_wall_is_spaced_as_the_outer(self):
        """Each row's holes are the same size in both walls and as far apart, so the inner wall, smaller round, has
        fewer: the nearest whole number to the outer's times the ratio of the circumferences. The holes take at most
        half of each wall, and the row's area passes its air."""
        c = v(RING)["c"]
        dm, h = 0.25, f(c, "liner")
        for z in ("primary", "secondary", "dilution"):
            row = f(c, z)
            n, ni, d = f(row, "holes"), f(row, "inner_holes"), f(row, "diameter")
            self.assertEqual(ni, round(n * (dm - h) / (dm + h)), z)
            self.assertLessEqual(n * d, 0.5 * math.pi * (dm + h) * (1 + 1e-9), z)
            self.assertLessEqual(ni * d, 0.5 * math.pi * (dm - h) * (1 + 0.5 * d / (math.pi * (dm - h)) + 1e-9), z)

    def test_crowded_holes_fail_the_check(self):
        """Holes asked for that leave too little metal between them fail, and say how much of each wall they take; a
        can is judged round its one wall."""
        got = v("export const c = comb.annular(air: 0.25 [kg/s], inlet: 420 K, pressure: 2.5 bar, outlet: 1100 K, "
                "mean_diameter: 80 mm, holes: [0, 0, 120]);\nexport const ok = comb.check(c);")
        self.assertEqual(got["ok"].status, "fail")
        self.assertIn("dilution holes take", got["ok"].message)
        self.assertIn("each wall's circumference", got["ok"].message)
        got = v(CAN + "\nexport const ok = comb.check(c);")
        self.assertNotIn("holes take", got["ok"].message)
        got = v("export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, outlet: 1100 K, "
                "holes: [0, 0, 200]);\nexport const ok = comb.check(c);")
        self.assertIn("of the liner's circumference", got["ok"].message)


class Mistakes(unittest.TestCase):
    def test_codes(self):
        for body in ('export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, outlet: 1100 K, loss: 0.01);',
                     'export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, outlet: 1100 K, cooling: 0.6);',
                     'export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, outlet: 1100 K, holes: [1, 4, 4]);',
                     'export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, outlet: 1100 K, primary: 0.4);',
                     'export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, outlet: 1100 K, '
                     'low_pressure: some(5 bar));'):
            self.assertIn("COMBUSTOR_INVALID", codes(body), body)
        # too hot an outlet for any dilution: the energy balance's own check, in std.heat
        self.assertIn("HEAT_INVALID", codes('export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, '
                                            'outlet: 1700 K);'))

    def test_a_poor_layout_fails_its_check(self):
        got = v('export const c = comb.can(air: 0.3 [kg/s], inlet: 450 K, pressure: 3 bar, outlet: 1100 K, '
                'holes: [40, 40, 40]);\nexport const ok = comb.check(c);')
        self.assertEqual(got["ok"].status, "fail")
        self.assertIn("jets reach", got["ok"].message)


if __name__ == "__main__":
    unittest.main()
