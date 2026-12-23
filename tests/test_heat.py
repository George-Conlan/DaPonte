"""Heat exchangers and recuperated gas turbines (roadmap item 185; std.heat, written in Da Ponte). Checked against
independent working:

- gas properties against the real-gas module std.jet uses (realgas.py, the same GRI-Mech data, which the jet tests
  compare with Cantera) and Incropera's table for air;
- the effectiveness relations against Incropera's Table 11.3 written out again here, and their limits;
- channel flow against the Shah and London values, Hausen's entrance term and Gnielinski's correlation;
- a rated recuperator's film coefficients, NTU, energy balance and pressure drop, worked out again from the core's
  geometry;
- the microturbine cycle against the same cycle worked out with realgas.py, and against a Capstone C30's published
  figures (30 kW at 26 % on 0.31 kg/s)."""

import math
import unittest

from helpers import check_text, evaluate, values

from daponte import realgas
from daponte.evaluator import OptVal

T_TAB = [250, 300, 350, 400, 450, 500, 550, 600, 650, 700, 750, 800, 850, 900, 950, 1000, 1100, 1200, 1300, 1400,
         1500]
MU_TAB = [159.6, 184.6, 208.2, 230.1, 250.7, 270.1, 288.4, 305.8, 322.5, 338.8, 354.6, 369.8, 384.3, 398.1, 411.3,
          424.4, 449.0, 473.0, 496.0, 530.0, 557.0]
K_TAB = [22.3, 26.3, 30.0, 33.8, 37.3, 40.7, 43.9, 46.9, 49.7, 52.4, 54.9, 57.3, 59.6, 62.0, 64.3, 66.7, 71.5, 76.3,
         82.0, 91.0, 100.0]


def table(ys, t):
    for i in range(len(T_TAB) - 1):
        if T_TAB[i] < t <= T_TAB[i + 1]:
            return ys[i] + (ys[i + 1] - ys[i]) * (t - T_TAB[i]) / (T_TAB[i + 1] - T_TAB[i])
    return ys[0] if t <= T_TAB[0] else ys[-1]


def src(body: str) -> str:
    return "@mechanics module m {\n    import std.heat as heat;\n    " + body.replace("\n", "\n    ") + "\n}\n"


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
    return x.n if hasattr(x, "n") else x


def eps_ref(n, c, flow):
    """Incropera, Table 11.3."""
    if c == 0:
        return 1 - math.exp(-n)
    if flow == "counter":
        return n / (1 + n) if c == 1 else (1 - math.exp(-n * (1 - c))) / (1 - c * math.exp(-n * (1 - c)))
    if flow == "parallel":
        return (1 - math.exp(-n * (1 + c))) / (1 + c)
    if flow == "cross":
        return 1 - math.exp(n ** 0.22 / c * (math.exp(-c * n ** 0.78) - 1))
    if flow == "cross, cmax mixed":
        return (1 - math.exp(-c * (1 - math.exp(-n)))) / c
    if flow == "cross, cmin mixed":
        return 1 - math.exp(-(1 - math.exp(-c * n)) / c)
    r = math.sqrt(1 + c * c)
    return 2 / (1 + c + r * (1 + math.exp(-n * r)) / (1 - math.exp(-n * r)))


FLOWS = ["counter", "parallel", "cross", "cross, cmax mixed", "cross, cmin mixed", "shell"]

CORE = ('const core = heat.checkerboard(length: 220 mm, width: 260 mm, height: 260 mm, channel: 1.6 mm, '
        'wall: 0.25 mm);\n')
STREAMS = ('const cold = heat.stream(gas: heat.air(), flow: 0.31 [kg/s], temperature: 450 K, pressure: 3.65 bar);\n'
           'const hot = heat.stream(gas: heat.products(fuel_air: 0.012), flow: 0.3137 [kg/s], temperature: 880 K, '
           'pressure: 1.04 bar);\n')


class Gases(unittest.TestCase):
    def test_air_against_realgas_and_incropera(self):
        got = v("export const a = heat.properties(heat.air(), 300 K, 1 bar);\n"
                "export const b = heat.properties(heat.air(), 600 K, 1 bar);\n"
                "export const c = heat.properties(heat.air(), 1000 K, 1 bar);")
        for key, t, incropera in (("a", 300, 1007), ("b", 600, 1051), ("c", 1000, 1141)):
            cp = f(got[key], "cp")
            self.assertAlmostEqual(cp / realgas.cp(realgas.AIR_Y, t), 1, delta=2e-4)
            self.assertAlmostEqual(cp / incropera, 1, delta=4e-3)
            r_air = 8314.46261815324 / 28.965
            self.assertAlmostEqual(f(got[key], "density") / (1e5 / (r_air * t)), 1, delta=1e-3)
            self.assertAlmostEqual(f(got[key], "viscosity"), table(MU_TAB, t) * 1e-7, places=12)
            self.assertAlmostEqual(f(got[key], "prandtl"), table(MU_TAB, t) * 1e-7 * cp / (table(K_TAB, t) * 1e-3),
                                   places=9)

    def test_products_against_realgas(self):
        got = v("export const g = heat.products(fuel_air: 0.02);")["g"]
        want = dict(realgas.products(0.02))
        fs = f(got, "fractions")
        fractions = [num(x) for x in (fs if isinstance(fs, list) else fs.items)]
        for name, y in zip(("O2", "H2O", "CO2", "N2", "AR"), fractions):
            self.assertAlmostEqual(y, want[name], delta=2e-5, msg=name)
        self.assertAlmostEqual(sum(fractions), 1, places=12)


class Effectiveness(unittest.TestCase):
    def test_every_arrangement(self):
        cases = [(n, c, flow) for flow in FLOWS for n in (0.3, 1.0, 2.5, 6.0) for c in (0.0, 0.4, 1.0)]
        body = "\n".join(f'export const e{i} = heat.effectiveness({n}, {c}, flow: "{flow}");'
                         for i, (n, c, flow) in enumerate(cases))
        got = v(body)
        for i, (n, c, flow) in enumerate(cases):
            self.assertAlmostEqual(num(got[f"e{i}"]), eps_ref(n, c, flow), places=10, msg=(n, c, flow))

    def test_ntu_inverts(self):
        cases = [(0.6, 0.5, flow) for flow in FLOWS] + [(0.9, 1.0, "counter"), (0.95, 0.3, "cross")]
        got = v("\n".join(f'export const n{i} = heat.ntu({e}, {c}, flow: "{flow}");'
                          for i, (e, c, flow) in enumerate(cases)))
        for i, (e, c, flow) in enumerate(cases):
            self.assertAlmostEqual(eps_ref(num(got[f"n{i}"]), c, flow), e, places=9, msg=flow)
        self.assertAlmostEqual(num(got["n6"]), 0.9 / 0.1, places=6)  # balanced counterflow: NTU = e / (1 - e)

    def test_out_of_reach(self):
        # parallel flow at C* = 1 never passes 0.5, however long
        self.assertIn("HEAT_INVALID", codes('export const n = heat.ntu(0.6, 1.0, flow: "parallel");'))
        self.assertIn("HEAT_INVALID", codes('export const n = heat.effectiveness(1.0, 1.4);'))
        self.assertIn("HEAT_INVALID", codes('export const n = heat.effectiveness(1.0, 0.5, flow: "spiral");'))


class Channels(unittest.TestCase):
    def test_laminar_with_entrance(self):
        got = v("export const c = heat.channel(gas: heat.air(), flow: 0.0001 [kg/s], area: 1 [cm^2], "
                "temperature: 400 K, pressure: 1 bar, size: 10 mm, length: 0.5 m, shape: \"square\");")["c"]
        mu = table(MU_TAB, 400) * 1e-7
        k = table(K_TAB, 400) * 1e-3
        re = (0.0001 / 1e-4) * 0.01 / mu
        pr = mu * realgas.cp(realgas.AIR_Y, 400) / k
        gz = 0.01 * re * pr / 0.5
        nu = 3.608 + 0.0668 * gz / (1 + 0.04 * gz ** (2 / 3))
        self.assertAlmostEqual(f(got, "reynolds"), re, delta=re * 1e-9)
        self.assertAlmostEqual(f(got, "nusselt"), nu, delta=2e-4)
        self.assertAlmostEqual(f(got, "film"), nu * k / 0.01, delta=nu * k / 0.01 * 1e-3)
        self.assertAlmostEqual(f(got, "friction"), 56.91 / re, places=9)
        self.assertEqual(f(got, "regime"), "laminar")

    def test_turbulent_gnielinski(self):
        got = v("export const c = heat.channel(gas: heat.air(), flow: 0.03 [kg/s], area: 2 [cm^2], "
                "temperature: 300 K, pressure: 1 bar, size: 16 mm, length: 2 m);")["c"]
        mu = table(MU_TAB, 300) * 1e-7
        re = 0.03 / 2e-4 * 0.016 / mu
        pr = mu * realgas.cp(realgas.AIR_Y, 300) / (table(K_TAB, 300) * 1e-3)
        fr = (0.790 * math.log(re) - 1.64) ** -2
        nu = fr / 8 * (re - 1000) * pr / (1 + 12.7 * math.sqrt(fr / 8) * (pr ** (2 / 3) - 1))
        self.assertGreater(re, 4000)
        self.assertAlmostEqual(f(got, "nusselt") / nu, 1, delta=2e-4)
        self.assertAlmostEqual(f(got, "friction"), fr, places=12)
        # and near Dittus-Boelter, as it should be for air at this Reynolds number
        self.assertAlmostEqual(f(got, "nusselt") / (0.023 * re ** 0.8 * pr ** 0.4), 1, delta=0.12)


class Recuperators(unittest.TestCase):
    def setUp(self):
        self.got = v(CORE + STREAMS + "export const r = heat.recuperator(core: core, cold: cold, hot: hot);\n"
                     "export const c = heat.recuperator_check(r, effectiveness: 0.7);")

    def test_core_geometry(self):
        core = f(self.got["r"], "core")
        n = math.floor((260 - 0.25) / 1.85)
        self.assertEqual((f(core, "columns"), f(core, "rows")), (n, n))
        self.assertAlmostEqual(f(core, "area"), 2 * (n - 1) * n * 1.6e-3 * 0.22, places=9)
        solid = 0.26 * 0.26 - n * n * 1.6e-3 ** 2
        self.assertAlmostEqual(f(core, "mass"), solid * 0.22 * 8440, places=6)

    def test_energy_balance(self):
        r = self.got["r"]
        q = f(r, "duty")
        tco, tho = f(r, "cold_out"), f(r, "hot_out")
        hot_gas = realgas.products(0.012)
        self.assertAlmostEqual(0.31 * (realgas.h(realgas.AIR_Y, tco) - realgas.h(realgas.AIR_Y, 450)) / q, 1, delta=2e-4)
        self.assertAlmostEqual(0.3137 * (realgas.h(hot_gas, 880) - realgas.h(hot_gas, tho)) / q, 1, delta=2e-4)
        q_max = min(0.31 * (realgas.h(realgas.AIR_Y, 880) - realgas.h(realgas.AIR_Y, 450)),
                    0.3137 * (realgas.h(hot_gas, 880) - realgas.h(hot_gas, 450)))
        self.assertAlmostEqual(q / q_max, f(r, "effectiveness"), delta=2e-4)

    def test_conductance_from_the_films(self):
        """The films worked out again at each side's mean temperature, the wall's conduction between them."""
        r = self.got["r"]
        n = math.floor((260 - 0.25) / 1.85)
        area = 2 * (n - 1) * n * 1.6e-3 * 0.22
        films = []
        for side, flow, t_in, t_out, cold in (("cold_side", 0.31, 450, f(r, "cold_out"), True),
                                              ("hot_side", 0.3137, 880, f(r, "hot_out"), False)):
            t = (t_in + t_out) / 2
            mu, k = table(MU_TAB, t) * 1e-7, table(K_TAB, t) * 1e-3
            comp = realgas.AIR_Y if cold else realgas.products(0.012)
            channels = math.ceil(n * n / 2) if cold else n * n // 2
            re = flow / (channels * 1.6e-3 ** 2) * 1.6e-3 / mu
            pr = mu * realgas.cp(comp, t) / k
            gz = 1.6e-3 * re * pr / 0.22
            nu = 3.608 + 0.0668 * gz / (1 + 0.04 * gz ** (2 / 3))
            self.assertLess(re, 2300)
            self.assertAlmostEqual(f(f(r, side), "reynolds") / re, 1, delta=1e-3)
            self.assertAlmostEqual(f(f(r, side), "nusselt") / nu, 1, delta=1e-3)
            films.append(nu * k / 1.6e-3)
        ua = 1 / (1 / (films[0] * area) + 0.25e-3 / (16 * area) + 1 / (films[1] * area))
        self.assertAlmostEqual(f(r, "conductance") / ua, 1, delta=2e-3)

    def test_pressure_drop(self):
        r = self.got["r"]
        side = f(r, "hot_side")
        n = math.floor((260 - 0.25) / 1.85)
        g = 0.3137 / (n * n // 2 * 1.6e-3 ** 2)
        hot_r = sum(y * 8314.46261815324 / {"O2": 31.998, "H2O": 18.015, "CO2": 44.009, "N2": 28.014, "AR": 39.948}[s]
                    for s, y in realgas.products(0.012))
        v_in, v_out = hot_r * 880 / 1.04e5, hot_r * f(r, "hot_out") / 1.04e5
        dp = g * g / 2 * (f(side, "friction") * 0.22 / 1.6e-3 * (v_in + v_out) / 2 + 2 * (v_out - v_in))
        self.assertAlmostEqual(f(r, "hot_drop") / dp, 1, delta=2e-3)
        # the hot gas cools, so its acceleration term is a recovery: the drop is less than its friction alone
        self.assertLess(f(r, "hot_drop"), g * g / 2 * f(side, "friction") * 0.22 / 1.6e-3 * (v_in + v_out) / 2)
        self.assertGreater(f(r, "cold_drop"), 0)

    def test_check(self):
        c = self.got["c"]
        self.assertEqual(c.status, "pass")
        self.assertIn("effectiveness", c.message)

    def test_axial_conduction_costs_effectiveness(self):
        """A copper core: heat running along its walls lowers the effectiveness, as Kroeger found; on a short one
        (NTU under 1, where his large-NTU result does not hold) no reduction is made, and none is added."""
        got = v(STREAMS + 'export const cu = heat.recuperator(core: heat.checkerboard(length: 150 mm, width: 260 mm, '
                'height: 260 mm, channel: 1.6 mm, wall: 0.6 mm, material: "copper"), cold: cold, hot: hot);\n'
                'export const short = heat.recuperator(core: heat.checkerboard(length: 40 mm, width: 260 mm, '
                'height: 260 mm, channel: 1.6 mm, wall: 0.6 mm, material: "copper"), cold: cold, hot: hot);')
        r = got["cu"]
        self.assertGreater(f(r, "conduction"), 0.1)
        self.assertLess(f(r, "effectiveness"), eps_ref(f(r, "ntu"), f(r, "ratio"), "counter") - 0.02)
        s = got["short"]
        self.assertLess(f(s, "ntu"), 1)
        self.assertAlmostEqual(f(s, "effectiveness"), eps_ref(f(s, "ntu"), f(s, "ratio"), "counter"), places=9)

    def test_sized(self):
        got = v(STREAMS + "export const s = heat.sized(cold: cold, hot: hot, effectiveness: 0.85, width: 260 mm, "
                "height: 260 mm, channel: 1.6 mm, wall: 0.25 mm);\n"
                "export const shorter = heat.recuperator(core: heat.checkerboard(length: s.core.length - 1 mm, "
                "width: 260 mm, height: 260 mm, channel: 1.6 mm, wall: 0.25 mm), cold: cold, hot: hot);")
        self.assertGreaterEqual(f(got["s"], "effectiveness"), 0.85)
        self.assertLess(f(got["shorter"], "effectiveness"), 0.85)

    def test_mistakes(self):
        self.assertIn("HEAT_INVALID", codes('export const c = heat.checkerboard(length: 100 mm, width: 60 mm, '
                                            'height: 60 mm, channel: 1.5 mm, wall: 0.1 mm);'))
        self.assertIn("HEAT_INVALID", codes('export const c = heat.checkerboard(length: 100 mm, width: 60 mm, '
                                            'height: 60 mm, channel: 1.5 mm, wall: 0.3 mm, material: "brass");'))
        self.assertIn("HEAT_INVALID", codes('export const g = heat.products(fuel_air: 0.08);'))
        # 0.3 kg/s through a 90 mm face: the hot gas would run near Mach 0.5
        self.assertIn("HEAT_INVALID", codes(STREAMS + 'export const r = heat.recuperator(core: heat.checkerboard('
                                            'length: 150 mm, width: 90 mm, height: 90 mm, channel: 1.5 mm, '
                                            'wall: 0.3 mm), cold: cold, hot: hot);'))



# The gyroid flow data as the CFD runs printed it (Fanning f Re; Nu already at Pr 0.7), written out again here.
GY_LEVELS = [0.1, 0.2, 0.3, 0.4, 0.5]
GY_RE = [[0.0, 6.903, 19.405, 44.009, 73.073, 152.61, 280.26, 498.79],
         [0.0, 5.788, 16.813, 38.178, 63.130, 132.11, 252.24, 446.31],
         [0.0, 4.816, 14.434, 33.065, 54.193, 115.49, 222.93, 396.80],
         [0.0, 3.959, 12.228, 28.648, 46.857, 102.12, 193.35, 351.36],
         [0.0, 3.176, 10.072, 24.472, 40.093, 90.03, 165.58, 296.15]]
GY_FRE = [[46.879, 48.396, 57.385, 75.908, 91.433, 145.988, 238.708, 380.044],
          [46.392, 47.413, 54.409, 71.881, 86.940, 138.527, 217.718, 348.986],
          [45.871, 46.557, 51.782, 67.812, 82.750, 129.506, 201.339, 320.849],
          [45.435, 45.877, 49.508, 63.393, 77.517, 118.655, 188.053, 293.354],
          [45.464, 45.736, 48.080, 59.365, 72.469, 107.598, 175.558, 278.280]]
GY_NU = [[6.179, 6.158, 6.152, 6.855, 7.954, 11.440, 16.907, 24.105],
         [5.973, 5.956, 5.919, 6.459, 7.555, 10.598, 15.409, 22.358],
         [5.745, 5.730, 5.676, 6.052, 7.034, 9.908, 14.724, 20.936],
         [5.549, 5.537, 5.481, 5.709, 6.528, 9.335, 13.524, 19.671],
         [5.397, 5.388, 5.337, 5.429, 6.041, 8.970, 12.687, 17.883]]


def lerp(xs, ys, x):
    if x <= xs[0]:
        return ys[0]
    for i in range(len(xs) - 1):
        if xs[i] < x <= xs[i + 1]:
            return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i])
    return ys[-1]


def gy_figure(table, level, re):
    for i in range(len(GY_LEVELS) - 1):
        if GY_LEVELS[i] <= level <= GY_LEVELS[i + 1]:
            lo, hi = lerp(GY_RE[i], table[i], re), lerp(GY_RE[i + 1], table[i + 1], re)
            return lo + (hi - lo) * (level - GY_LEVELS[i]) / (GY_LEVELS[i + 1] - GY_LEVELS[i])
    raise ValueError(level)


def gyroid_cell(level, n=192):
    """Solid share and wetted area (both faces) of the sheet |g| <= level in a unit cell, measured on an n^3 grid:
    the area as the integral of |grad g| over a thin shell either side of each face, divided by its thickness.
    With a shell of 0.08 on a 192^3 grid this agrees with finer grids to about 0.2%; thinner shells are noisier."""
    import numpy as np
    x = (np.arange(n) + 0.5) / n * 2 * np.pi
    X, Y, Z = np.meshgrid(x, x, x, indexing="ij")
    g = np.sin(X) * np.cos(Y) + np.sin(Y) * np.cos(Z) + np.sin(Z) * np.cos(X)
    gx = np.cos(X) * np.cos(Y) - np.sin(Z) * np.sin(X)
    gy = -np.sin(X) * np.sin(Y) + np.cos(Y) * np.cos(Z)
    gz = -np.sin(Y) * np.sin(Z) + np.cos(Z) * np.cos(X)
    grad = 2 * np.pi * np.sqrt(gx * gx + gy * gy + gz * gz)    # per unit length of the cell
    eps, dv = 0.08, 1.0 / n ** 3
    area = sum(float((grad * (np.abs(g - c) < eps)).sum()) * dv / (2 * eps) for c in (level, -level))
    mid = float((grad * (np.abs(g) < eps)).sum()) * dv / (2 * eps)
    return float((np.abs(g) <= level).mean()), area, mid


GY_STREAMS = ('const cold = heat.stream(gas: heat.air(), flow: 0.08 [kg/s], temperature: 470 K, pressure: 3.6 bar);\n'
              'const hot = heat.stream(gas: heat.products(fuel_air: 0.012), flow: 0.081 [kg/s], temperature: 900 K, '
              'pressure: 1.05 bar);\n')
GY_CORE = 'const core = heat.gyroid(length: 150 mm, width: 300 mm, height: 300 mm, cell: 3 mm, wall: 0.3 mm);\n'


class Gyroids(unittest.TestCase):
    """A gyroid-sheet core (roadmap item 189): its geometry measured again from the gyroid's own equation, and a
    rating worked out again from the CFD data."""

    @classmethod
    def setUpClass(cls):
        cls.got = v(GY_CORE + GY_STREAMS + "export const core_out = core;\n"
                    "export const r = heat.recuperator(core: core, cold: cold, hot: hot);\n"
                    "export const ok = heat.gyroid_check(core);\n"
                    "export const big = heat.gyroid_check(heat.gyroid(length: 150 mm, width: 300 mm, height: 300 mm, "
                    "cell: 10 mm, wall: 1.0 mm));")

    def test_sheet_geometry_against_the_equation(self):
        for level, solid, wetted in ((0.1, 0.06429, 6.1723), (0.3, 0.19334, 6.0807), (0.5, 0.32346, 5.8897)):
            s, a, mid = gyroid_cell(level)
            self.assertAlmostEqual(s, solid, delta=2e-3)
            self.assertAlmostEqual(a / wetted, 1, delta=4e-3)
            self.assertAlmostEqual(mid / 3.0919, 1, delta=4e-3)

    def test_core_geometry(self):
        core = self.got["core_out"]
        share = 0.3 / 3
        thin = [s / 3.0919 for s in [0.03205, 0.06429, 0.09643, 0.12863, 0.16089, 0.19334, 0.22563, 0.25826,
                                     0.29087, 0.32346, 0.35624, 0.38915]]
        levels = [0.05 * (i + 1) for i in range(12)]
        level = lerp(thin, levels, share)
        phi, _, _ = gyroid_cell(level)
        self.assertAlmostEqual(f(core, "level"), level, places=9)
        volume = 0.15 * 0.3 * 0.3
        self.assertAlmostEqual(f(core, "mass") / (volume * phi * 8440), 1, delta=1e-2)    # Inconel 625
        self.assertAlmostEqual(f(core, "area"), volume * 3.0919 / 3e-3, places=6)
        self.assertAlmostEqual(f(core, "flow_area") / (0.09 * (1 - phi) / 2), 1, delta=1e-2)

    def test_rating_from_the_cfd(self):
        r, core = self.got["r"], self.got["core_out"]
        level, dh, wet, area = f(core, "level"), f(core, "channel"), f(core, "wetted"), f(core, "area")
        films = []
        for side, flow, t_in, t_out, comp in (("cold_side", 0.08, 470, f(r, "cold_out"), realgas.AIR_Y),
                                              ("hot_side", 0.081, 900, f(r, "hot_out"), realgas.products(0.012))):
            t = (t_in + t_out) / 2
            mu, k = table(MU_TAB, t) * 1e-7, table(K_TAB, t) * 1e-3
            re = flow / f(core, "flow_area") * dh / mu
            self.assertGreater(re, 70)                       # in the unsteady range the time-accurate runs cover
            nu = gy_figure(GY_NU, level, re)
            got = f(r, side)
            self.assertAlmostEqual(f(got, "reynolds") / re, 1, delta=2e-3)
            self.assertAlmostEqual(f(got, "nusselt") / nu, 1, delta=3e-3)
            self.assertAlmostEqual(f(got, "friction") / (4 * gy_figure(GY_FRE, level, re) / re), 1, delta=3e-3)
            self.assertEqual(f(got, "regime"), "unsteady laminar")
            films.append(nu * k / dh)
        kw = f(core, "conductivity")
        ua = 1 / (1 / (films[0] * wet) + 0.3e-3 / (kw * area) + 1 / (films[1] * wet))
        self.assertAlmostEqual(f(r, "conductance") / ua, 1, delta=4e-3)
        q, tco = f(r, "duty"), f(r, "cold_out")
        self.assertAlmostEqual(0.08 * (realgas.h(realgas.AIR_Y, tco) - realgas.h(realgas.AIR_Y, 470)) / q, 1, delta=2e-4)

    def test_printability(self):
        self.assertEqual(self.got["ok"].status, "pass")
        self.assertIn("Hao", self.got["ok"].message)
        self.assertEqual(self.got["big"].status, "unknown")        # 10 mm cells: not shown either way

    def test_mistakes(self):
        # a sheet 0.15 mm thick is 0.13 mm at its thinnest
        self.assertIn("HEAT_INVALID", codes('export const c = heat.gyroid(length: 100 mm, width: 60 mm, '
                                            'height: 60 mm, cell: 2 mm, wall: 0.15 mm);'))
        # a 1.5 mm sheet in 3 mm cells is past the thickest wall the flow data covers
        self.assertIn("HEAT_INVALID", codes('export const c = heat.gyroid(length: 100 mm, width: 60 mm, '
                                            'height: 60 mm, cell: 3 mm, wall: 1.5 mm);'))
        # 0.3 kg/s through 4 mm cells: Re near 900, past the data
        self.assertIn("HEAT_INVALID", codes(GY_STREAMS.replace("0.08 [kg/s]", "0.3 [kg/s]").replace("0.081", "0.303")
                                            + 'export const r = heat.recuperator(core: heat.gyroid(length: 150 mm, '
                                            'width: 260 mm, height: 260 mm, cell: 4 mm, wall: 0.4 mm), cold: cold, '
                                            'hot: hot);'))
        # gyroid_check takes only a gyroid core
        self.assertIn("HEAT_INVALID", codes(CORE + 'export const c = heat.gyroid_check(core);'))

def reference_cycle(m, pr, t4, ec=0.78, et=0.82, t1=288.15, p1=101325.0, bl=0.03, ex=1000.0, mech=0.98, gen=0.95,
                    lhv=43.1e6, eb=0.99):
    """A simple-cycle (no recuperator) gas turbine with realgas.py's properties, burning kerosene."""
    air = realgas.AIR_Y
    p2 = p1 * pr
    h1 = realgas.h(air, t1)
    h2 = h1 + (realgas.h(air, realgas.t_isentropic(air, t1, p1, p2)) - h1) / ec
    t2 = realgas.t_from_h(air, h2)
    far = 0.015
    for _ in range(12):
        g = realgas.products(far)
        far = (realgas.h(g, t4) - realgas.h(air, t2)) / (lhv * eb - realgas.h(g, t4))
    g = realgas.products(far)
    h4 = realgas.h(g, t4)
    h5 = h4 - et * (h4 - realgas.h(g, realgas.t_isentropic(g, t4, p2 * (1 - bl), p1 + ex)))
    shaft = (m * (1 + far) * (h4 - h5) - m * (h2 - h1)) * mech
    return shaft * gen / (m * far * lhv), t2, far


class Microturbines(unittest.TestCase):
    def test_simple_cycle_against_realgas(self):
        got = v('export const e = heat.microturbine(flow: 0.31 [kg/s], pressure_ratio: 3.6, turbine_inlet: 1120 K, '
                'fuel: "kerosene");')["e"]
        eff, t2, far = reference_cycle(0.31, 3.6, 1120)
        self.assertAlmostEqual(f(got, "efficiency") / eff, 1, delta=1e-3)
        self.assertAlmostEqual(f(got, "compressor_out"), t2, delta=0.05)
        self.assertAlmostEqual(f(got, "fuel_air") / far, 1, delta=1e-3)
        self.assertAlmostEqual(f(got, "efficiency"), f(got, "simple_efficiency"), places=12)

    def test_recuperated_against_a_capstone_c30(self):
        """Capstone's C30: 30 kW (net, ISO) at 26 % on natural gas, 0.31 kg/s of exhaust at 275 C. A cycle with
        textbook component efficiencies and this recuperator should land near it, and the recuperator should be
        what makes the difference."""
        got = v(CORE + 'export const e = heat.microturbine(flow: 0.31 [kg/s], pressure_ratio: 3.6, '
                'turbine_inlet: 1120 K, recuperator: some(core));')["e"]
        self.assertAlmostEqual(f(got, "power") / 1000, 32, delta=5)
        self.assertAlmostEqual(f(got, "efficiency"), 0.26, delta=0.02)
        self.assertLess(f(got, "simple_efficiency"), 0.17)
        rec = f(got, "recuperator")
        # the cycle and its recuperator agree: the burner takes the air at the recuperator's cold outlet
        self.assertAlmostEqual(f(got, "burner_in"), f(rec, "cold_out"), delta=0.5)
        self.assertAlmostEqual(f(got, "exhaust"), f(rec, "hot_out"), delta=0.5)
        # electric power over the fuel's heat
        self.assertAlmostEqual(f(got, "efficiency"),
                               f(got, "power") / (f(got, "fuel_flow") * 50.0e6), places=9)

    def test_mistakes(self):
        self.assertIn("HEAT_INVALID", codes('export const e = heat.microturbine(flow: 0.3 [kg/s], pressure_ratio: 3.6, '
                                            'turbine_inlet: 500 K);'))
        self.assertIn("HEAT_INVALID", codes('export const e = heat.microturbine(flow: 0.3 [kg/s], pressure_ratio: 3.6, '
                                            'turbine_inlet: 1100 K, fuel: "coal");'))


if __name__ == "__main__":
    unittest.main()
