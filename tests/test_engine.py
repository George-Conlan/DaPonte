"""Engine kinematics, firing and balance (roadmap item 92), against the textbook results: a single cylinder's
primary force m r w^2, an inline-4's secondary 4 m r w^2 (r/l), a cross-plane V8 with only a rotating primary
couple, and a flat-plane V8 with a free secondary force."""

import math
import unittest

from helpers import check_text, values, wrap

M, R, L, RPM = 0.5, 0.04, 0.14, 6000
W = RPM * 2 * math.pi / 60


def engine(cylinders: str, banks: str = "[0 deg]", order: str = "") -> str:
    fo = f", firing_order: {order}" if order else ""
    return wrap(f"""module e {{
    import std.engine as eng;
    export const motor = eng.engine(name: "test", bore: 80 mm, stroke: 80 mm, rod: 140 mm, reciprocating: 500 g,
                                    banks: {banks}, spacing: 100 mm, cylinders: [{cylinders}]{fo});
    export const shake = eng.balance(motor, rpm: 6000 rpm);
    export const free = shake.free_force;
}}""")


def v8(pins: list, order: str = "") -> str:
    cyl = []
    n = 1
    for t, p in enumerate(pins):
        cyl.append(f"eng.cylinder({n}, bank: 0, pin: {p} deg, throw: {t})")
        cyl.append(f"eng.cylinder({n + 1}, bank: 1, pin: {p} deg, throw: {t})")
        n += 2
    return engine(", ".join(cyl), "[-45 deg, 45 deg]", order)


class Balance(unittest.TestCase):
    def test_single_cylinder_primary(self):
        b = values(engine("eng.cylinder(1, bank: 0, pin: 0 deg)"))["e.shake"]
        primary = next(r for r in b.rows if r[0] == "force" and r[1] == 1)
        self.assertEqual(primary[2], "free")
        self.assertAlmostEqual(primary[3], M * R * W * W, delta=1e-6 * M * R * W * W)

    def test_inline_four(self):
        b = values(engine(", ".join(f"eng.cylinder({i + 1}, bank: 0, pin: {p} deg)" for i, p in enumerate([0, 180, 180, 0]))))["e.shake"]
        rows = {(w, o): (c, p) for w, o, c, p in b.rows}
        self.assertEqual(rows[("force", 1)][0], "none")
        self.assertEqual(rows[("couple", 1)][0], "none")
        self.assertEqual(rows[("force", 2)][0], "free")
        # textbook value keeps only the first r/l term; the exact crank-slider adds a little more
        self.assertAlmostEqual(rows[("force", 2)][1], 4 * M * R * W * W * R / L, delta=0.03 * 4 * M * R * W * W * R / L)

    def test_cross_plane_v8_only_a_rotating_couple(self):
        b = values(v8([0, 90, 270, 180]))["e.shake"]
        rows = {(w, o): (c, p) for w, o, c, p in b.rows}
        self.assertEqual([rows[k][0] for k in (("force", 1), ("force", 2), ("couple", 2))], ["none", "none", "none"])
        self.assertEqual(rows[("couple", 1)][0], "rotating")
        self.assertIn("counterweights can cancel it", b.report())

    def test_flat_plane_v8_free_secondary(self):
        v = values(v8([0, 180, 180, 0]))
        rows = {(w, o): (c, p) for w, o, c, p in v["e.shake"].rows}
        self.assertEqual(rows[("force", 2)][0], "free")
        expect = math.sqrt(2) * 4 * M * R * W * W * R / L
        self.assertAlmostEqual(v["e.free"].n, rows[("force", 2)][1])
        self.assertAlmostEqual(rows[("force", 2)][1], expect, delta=0.03 * expect)


class Firing(unittest.TestCase):
    def test_even_firing_for_a_cross_plane_v8(self):
        # crank angles of each cylinder's top dead centre: pin + bank; fire them in that order over 720 degrees
        pins = [0, 90, 270, 180]
        tdc = {}
        n = 1
        for p in pins:
            tdc[n] = (p - 45) % 360
            tdc[n + 1] = (p + 45) % 360
            n += 2
        seen, first, second = set(), [], []
        for cyl in sorted(tdc, key=lambda c: (tdc[c], c)):
            (second if tdc[cyl] in seen else first).append(cyl)
            seen.add(tdc[cyl])
        order = "[" + ", ".join(str(c) for c in first + second) + "]"
        src = v8(pins, order).replace("export const free = shake.free_force;", "export const gaps = eng.firing(motor);")
        gaps = [round(math.degrees(g.n), 6) for g in values(src)["e.gaps"]]
        self.assertEqual(gaps, [90.0] * 8)

    def test_inputs(self):
        self.assertEqual(check_text(engine("3 mm")).diags.codes(), ["TYPE_MISMATCH"])


V8 = """module c {
    import std.engine as eng;
    export const v8 = eng.engine(name: "5.7 V8", bore: 101.6 mm, stroke: 88.4 mm, rod: 154.9 mm, reciprocating: 850 g,
        banks: [-45 deg, 45 deg], spacing: 111.8 mm,
        cylinders: [eng.cylinder(1, bank: 0, pin: 0 deg), eng.cylinder(2, bank: 1, pin: 0 deg),
                    eng.cylinder(3, bank: 0, pin: 90 deg), eng.cylinder(4, bank: 1, pin: 90 deg),
                    eng.cylinder(5, bank: 0, pin: 270 deg), eng.cylinder(6, bank: 1, pin: 270 deg),
                    eng.cylinder(7, bank: 0, pin: 180 deg), eng.cylinder(8, bank: 1, pin: 180 deg)]);
    export const run = eng.cycle(v8, rpm: 4000 rpm, compression: 10, CYCLE);
}"""


def cycle(extra: str = "intake_temp: 47 degC"):
    return values(V8.replace("CYCLE", extra))["run"].c


class Cycle(unittest.TestCase):
    def test_reaches_the_otto_limit_without_losses(self):
        # instant combustion at top dead centre, no wall heat, every bit of fuel burned: the ideal Otto cycle
        c = cycle("gamma: 1.35, heat_loss: false, spark: -0.5 deg, burn: 1 deg, ve: 1, intake: 1 bar, exhaust: 1 bar")
        self.assertAlmostEqual(c.efficiency, 1 - 10 ** (1 - 1.35), delta=0.01)

    def test_realistic_v8_and_heat_loss(self):
        c = cycle()
        self.assertTrue(10e5 < c.imep < 16e5, c.report())  # a naturally aspirated petrol engine
        self.assertTrue(40e5 < c.peak < 90e5, c.report())
        self.assertTrue(0.05 < c.heat_loss / c.fuel_energy < 0.25)
        adiabatic = cycle("intake_temp: 47 degC, heat_loss: false")
        self.assertGreater(adiabatic.efficiency, c.efficiency)  # wall heat costs efficiency

    def test_rod_compression_is_the_gas_force_less_inertia(self):
        import math
        from daponte.std_engine import piston
        c = cycle()
        area = math.pi * 0.1016 ** 2 / 4
        k = c.pressures.index(c.peak)
        th = c.thetas[k]
        omega = 4000 * 2 * math.pi / 60
        _, _, ddx = piston(th, 0.0442, 0.1549)
        s = 0.0442 * math.sin(th) / 0.1549
        at_peak = ((c.peak - 101325) * area + 0.85 * omega * omega * ddx) / math.sqrt(1 - s * s)
        self.assertGreaterEqual(c.rod_force[0], at_peak - 1e-6)
        self.assertLess(c.rod_force[0], 1.2 * at_peak)

    def test_inputs(self):
        self.assertEqual(check_text(V8.replace("CYCLE", 'fuel: "coal"')).diags.codes(), ["TYPE_MISMATCH"])
        self.assertEqual(check_text(V8.replace("CYCLE", "intake_temp: 300 mm")).diags.codes(), ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
