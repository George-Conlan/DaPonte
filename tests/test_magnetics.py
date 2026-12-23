"""2D magnetic FEA of motor sections (roadmap item 129): the slotless gap flux density against the magnetic-circuit
formula, torque against 1.5 p psi I from the FEA's own flux linkage, no saliency in a surface-magnet machine,
balanced phases, and an FEA-built motor through std.motor. Needs Gmsh."""

import math

import numpy as np
import unittest

from helpers import check_text, evaluate, values, wrap

try:
    import gmsh  # noqa: F401
    OK = True
except ImportError:
    OK = False

from daponte import magnetics as M

SLOTTED = M.Machine(4, 24, 3, 0.06, 0.035, 0.012, 0.004, 0.001, 0.004, 0.85, 1.2, 1.05, 20, 0.05)


@unittest.skipUnless(OK, "Gmsh is not installed")
class Magnetics(unittest.TestCase):
    def test_slotless_gap_flux(self):
        m = M.Machine(4, 24, 3, 0.06, 0.035, 0.012, 0.004, 0.001, 0.004, 0.85, 1.2, 1.05, 20, 0.05, slotless=True)
        f = M.solve(m, 0.0, 0, 0, 0, 0.004)
        circuit = 1.2 * 0.004 / (0.004 + 1.05 * 0.001)  # Br hm / (hm + mu_r g), infinitely permeable iron
        self.assertAlmostEqual(M.gap_flux_density(f), circuit, delta=0.07 * circuit)  # leakage and curvature
        self.assertAlmostEqual(M.torque(m, f), 0.0, delta=1e-3)  # nothing to pull against: no slots, no current

    def test_torque_matches_flux_linkage(self):
        r = M.analyze(SLOTTED, 10.0, 6, 0.005)
        expect = 1.5 * SLOTTED.pole_pairs * r["psi"] * 10.0
        self.assertAlmostEqual(r["torque"], expect, delta=0.03 * expect)
        self.assertAlmostEqual(r["ld"], r["lq"], delta=0.05 * r["ld"])  # surface magnets: no saliency
        self.assertAlmostEqual(r["ke"], SLOTTED.pole_pairs * r["psi"], places=12)
        # balanced phases: b is a delayed by a third of an electrical period (their sum is not zero: triplen
        # harmonics of a non-sinusoidal flux linkage add up)
        shift = 2 * math.pi / (3 * SLOTTED.pole_pairs)
        psi_b = M.psi_abc(SLOTTED, M.solve(SLOTTED, 0.3, 0, 0, 0, 0.005))[1]
        psi_a = M.psi_abc(SLOTTED, M.solve(SLOTTED, 0.3 - shift, 0, 0, 0, 0.005))[0]
        self.assertAlmostEqual(psi_b, psi_a, delta=0.03 * r["psi"])

    def test_fractional_slot_inductances(self):
        """A 24-slot, 28-pole surface-magnet motor (fractional slot, as in robot joints): d and q inductances equal,
        and the same as a working independent of the FEA, the air gap's energy from the
        winding's MMF with every space harmonic (Carter's factor for the open slots) plus the open slots' leakage.
        Before phases b and c were laid out by the star of slots they landed on the same coils here, and Ld and Lq
        came out 14 times apart (0.009 against 0.13 mH)."""
        m = M.Machine(14, 24, 3, 0.046, 0.036, 0.0075, 0.00603, 0.0005, 0.0025, 0.85, 0.05, 1.05, 11, 0.015)
        r = M.analyze(m, 2.0, 6, 0.0045)
        self.assertAlmostEqual(r["ld"], r["lq"], delta=0.03 * r["lq"])
        self.assertAlmostEqual(r["ld"], independent_inductance(m), delta=0.12 * r["ld"])

    def test_outer_rotor(self):
        """An outer-rotor joint motor (36 slots, 42 poles, an 80 mm stator inside the magnets, as in AK80-class
        actuators): with weak magnets, Ld = Lq and both within 12 % of the independent working; with N42 magnets, the
        torque at 1.5 p psi I on the rotor (Arkkio's band gives the torque on what is inside it, so the outer rotor
        takes the reaction) and the gap's flux density near the magnet circuit's."""
        weak = M.Machine(21, 36, 3, 0.040, 0.026, 0.008, 0.0035, 0.0006, 0.003, 0.85, 0.05, 1.05, 9, 0.010,
                         outer_rotor=True, back_iron=0.004)
        r = M.analyze(weak, 2.0, 6, 0.004)
        self.assertAlmostEqual(r["ld"], r["lq"], delta=0.03 * r["lq"])
        self.assertAlmostEqual(r["ld"], independent_inductance(weak), delta=0.12 * r["ld"])
        m = M.Machine(21, 36, 3, 0.040, 0.026, 0.008, 0.0035, 0.0006, 0.003, 0.85, 1.25, 1.05, 9, 0.010,
                      outer_rotor=True, back_iron=0.004)
        r = M.analyze(m, 15.0, 6, 0.004)
        expect = 1.5 * m.pole_pairs * r["psi"] * 15.0
        self.assertAlmostEqual(r["torque"], expect, delta=0.03 * expect)
        circuit = 1.25 * 0.003 / (0.003 + 1.05 * 0.0006)
        self.assertAlmostEqual(r["gap"], circuit, delta=0.06 * circuit)
        for body, why in (("outer_rotor: true", "needs its back_iron"), ("back_iron: 3 mm", "inner rotor is solid")):
            with self.subTest(why):
                bad = check_text(wrap(f"""    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 21, slots: 36, outer: 40 mm, bore: 26 mm, slot_depth: 8 mm,
                                   slot_width: 3.5 mm, airgap: 0.6 mm, magnet: 3 mm, remanence: 1.25 T, turns: 9,
                                   length: 10 mm, {body});"""))
                evaluate(bad)
                self.assertEqual(bad.diags.codes(), ["MOTOR_INVALID"])
                self.assertIn(why, bad.diags.items[0].message)
        v = values(wrap("""    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 21, slots: 36, outer: 40 mm, bore: 26 mm, slot_depth: 8 mm,
                                   slot_width: 3.5 mm, airgap: 0.6 mm, magnet: 3 mm, remanence: 1.25 T, turns: 9,
                                   length: 10 mm, outer_rotor: true, back_iron: 4 mm);"""))
        got = v["sec"].m
        self.assertTrue(got.outer_rotor)
        self.assertAlmostEqual(got.back_iron, 0.004, places=12)
        self.assertAlmostEqual(got.boundary, 0.040 + 0.0006 + 0.003 + 0.004, places=12)
        self.assertIn("outer rotor, stator 80 mm, back iron 4 mm", v["sec"].daponte_fmt())

    def test_iron_loss(self):
        """Stator iron loss from the no-load sweep against the textbook estimate (the gap field from the magnet
        circuit with Carter's factor, the teeth's flux density by flux conservation at each radius, the back iron's
        half a pole's flux, each a sine at the electrical frequency, priced with the same steel): within 15 % from
        1000 to 10000 rpm. Through the language: the build factor scales it, from_fea's iron_at sets the motor's iron
        coefficient to give the same loss at that speed, and fewer than 12 positions (6 gave 11 % too little) or a
        build factor below 1 are refused."""
        src = """    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 4, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,
                                   slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20,
                                   length: 50 mm);
    export const fea = mot.analyze(sec, current: 10 A, positions: 12, mesh: 5 mm);
    export const slow = mot.iron_loss(fea, speed: 1000 rpm);
    export const mid = mot.iron_loss(fea, speed: 3000 rpm);
    export const fast = mot.iron_loss(fea, speed: 10000 rpm);
    export const built = mot.iron_loss(fea, speed: 3000 rpm, build_factor: 1.5);
    export const m = mot.from_fea(fea, name: "fea motor", resistance: 50 mohm, max_current: 15 A, iron_at: 3000 rpm);"""
        v = values(wrap(src))
        r = v["fea"].r
        for rpm, name in ((1000, "slow"), (3000, "mid"), (10000, "fast")):
            book = textbook_iron_loss(SLOTTED, rpm)
            self.assertAlmostEqual(v[name].n, book, delta=0.15 * book, msg=name)
        self.assertAlmostEqual(v["built"].n, 1.5 * v["mid"].n, places=9)
        w = 3000 * 2 * math.pi / 60
        self.assertAlmostEqual(v["m"].m.iron * w ** 1.5 * r["psi"] ** 2, v["mid"].n, places=9)
        for body, why in (("mot.analyze(sec, current: 10 A, positions: 6, mesh: 5 mm), speed: 3000 rpm", "at least 12 rotor positions"),
                          ("fea, speed: 3000 rpm, build_factor: 0.8", "at least 1")):
            with self.subTest(why):
                bad = check_text(wrap(src.replace("mot.iron_loss(fea, speed: 1000 rpm)", "mot.iron_loss(" + body + ")")))
                evaluate(bad)
                self.assertEqual(bad.diags.codes(), ["MOTOR_INVALID"])
                self.assertIn(why, bad.diags.items[0].message)

    def test_park_round_trip(self):
        i = M.currents(3.0, 4.0, 0.7)
        d, q = M.park(i, 0.7)
        self.assertAlmostEqual(d, 3.0, places=12)
        self.assertAlmostEqual(q, 4.0, places=12)

    def test_solves_side_by_side(self):
        """jobs: 2 solves the same fields in two processes: every number the same to the bit as one at a time,
        skewed slices too; and jobs below 1 is refused."""
        for skew, steps in ((0.0, 1), (math.radians(7.5), 2)):
            with self.subTest(steps=steps):
                one = M.analyze(SLOTTED, 10.0, 4, 0.006, skew, steps, jobs=1)
                two = M.analyze(SLOTTED, 10.0, 4, 0.006, skew, steps, jobs=2)
                self.assertEqual(sorted(one), sorted(two))
                import pickle
                for k in one:
                    self.assertEqual(pickle.dumps(one[k]), pickle.dumps(two[k]), k)
        bad = check_text(wrap("""    import std.motor as mot;
    const sec = mot.section(pole_pairs: 4, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,
                            slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20, length: 50 mm);
    const fea = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm, jobs: 0);"""))
        evaluate(bad)
        self.assertEqual(bad.diags.codes(), ["MOTOR_INVALID"])

    def test_language(self):
        v = values(wrap("""    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 4, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,
                                   slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20,
                                   length: 50 mm);
    export const fea = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm);
    export const m = mot.from_fea(fea, name: "fea motor", resistance: 50 mohm, max_current: 15 A);
    export const peak = mot.envelope(m, dc_voltage: 48 V, max_speed: 3000 rpm).peak_torque;"""))
        r = v["fea"].r
        self.assertAlmostEqual(v["peak"].n, 1.5 * 4 * r["psi"] * 15, delta=0.02 * 1.5 * 4 * r["psi"] * 15)
        self.assertIn("2D magnetostatic FEA", v["fea"].report())
        bad = check_text(wrap("""    import std.motor as mot;
    const sec = mot.section(pole_pairs: 4, slots: 24, outer: 40 mm, bore: 35 mm, slot_depth: 12 mm,
                            slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20, length: 50 mm);"""))
        evaluate(bad)
        self.assertEqual(bad.diags.codes(), ["MOTOR_INVALID"])



def textbook_iron_loss(m: "M.Machine", rpm: float) -> float:
    """The textbook stator iron loss (W) at a speed, with M.STEEL's prices, and no FEA."""
    st = M.STEEL

    def per_kg(b, f):
        return st["kh"] * f * b ** st["alpha"] + st["kc"] * f ** 2 * b ** 2 + st["ke"] * (f * b) ** 1.5
    f = m.pole_pairs * rpm / 60
    g = m.airgap + m.magnet_thickness / m.magnet_mu_r
    tau, b0 = 2 * math.pi * m.bore / m.slots, m.slot_width
    gam = (b0 / g) ** 2 / (5 + b0 / g)
    carter = tau / (tau - gam * g)
    bg = m.remanence * m.magnet_thickness / (m.magnet_thickness + m.magnet_mu_r * m.airgap * carter)
    back = m.stator_outer - m.bore - m.slot_depth
    by = bg * m.magnet_arc * (math.pi * m.bore / m.pole_pairs) / (2 * back)
    teeth = 0.0
    k = 200
    for i in range(k):
        r = m.bore + (i + 0.5) * m.slot_depth / k
        wt = 2 * math.pi * r / m.slots - b0
        teeth += m.slots * wt * (m.slot_depth / k) * st["density"] * m.length * per_kg(bg * tau / wt, f)
    yoke = st["density"] * m.length * math.pi * (m.stator_outer ** 2 - (m.stator_outer - back) ** 2) * per_kg(by, f)
    return teeth + yoke


def independent_inductance(m: "M.Machine") -> float:
    """Synchronous inductance with no FEA: balanced currents (i_a = I, i_b = i_c = -I/2) store (3/4) L I^2, in
    the air gap (the slot MMF steps, mean removed; the gap the magnet's and air's, times Carter's factor) and in
    the open slots (a coil side's MMF rising evenly over the slot's depth)."""
    import numpy as np
    mu0 = 4e-7 * math.pi
    ph = M.phases(m)
    cur = {"a": 1.0, "b": -0.5, "c": -0.5}
    n = m.slots
    mmf = [sum(cur[k] * m.turns_per_coil * ph[k][s].sum() for k in "abc") for s in range(n)]
    th = np.linspace(0, 2 * math.pi, 20000, endpoint=False)
    f = sum(mmf[s] * (th >= 2 * math.pi * (s + 0.5) / n) for s in range(n))
    f = f - f.mean()
    g = m.airgap + m.magnet_thickness / m.magnet_mu_r
    tau, b0 = 2 * math.pi * m.gap_radius / n, m.slot_width
    gam = (b0 / g) ** 2 / (5 + b0 / g)
    carter = tau / (tau - gam * g)
    radius = m.gap_radius + (m.airgap if m.outer_rotor else -m.airgap) / 2
    w_gap = mu0 * radius * m.length / (2 * g * carter) * float((f ** 2).mean()) * 2 * math.pi
    w_slot = sum(mu0 * m.length * x ** 2 * m.slot_depth / (6 * b0) for x in mmf)
    return 4 * (w_gap + w_slot) / 3


class Windings(unittest.TestCase):
    """The phase layout, with no FEA: every coil side in exactly one phase, the three phases alike and a third of
    an electrical period apart, and the winding factors the textbooks give."""

    def phasors(self, m):
        ph = M.phases(m)
        z = {}
        for k in "abc":
            z[k] = sum(ph[k][s, lay] * complex(math.cos(m.pole_pairs * 2 * math.pi * s / m.slots),
                                              math.sin(m.pole_pairs * 2 * math.pi * s / m.slots))
                       for s in range(m.slots) for lay in (0, 1))
        return ph, z

    def test_balanced(self):
        for pp, slots in [(1, 6), (2, 12), (2, 24), (2, 36), (4, 24), (4, 36), (4, 48), (3, 18), (5, 12), (7, 12),
                          (4, 9), (5, 9), (14, 24), (10, 24), (8, 18), (11, 24), (4, 6), (10, 12)]:
            with self.subTest(f"{slots} slots, {2 * pp} poles"):
                m = M.Machine(pp, slots, 3, .05, .03, .01, .004, .0005, .002, .8, 1.2, 1.05, 10, .02)
                ph, z = self.phasors(m)
                total = sum(abs(ph[k]) for k in "abc")
                self.assertTrue((total == 1).all(), "every coil side in exactly one phase")
                counts = {k: int(abs(ph[k]).sum()) for k in "abc"}
                self.assertEqual(len(set(counts.values())), 1, counts)
                for k, angle in (("b", 120.0), ("c", -120.0)):
                    got = math.degrees(math.atan2((z[k] / z["a"]).imag, (z[k] / z["a"]).real))
                    self.assertAlmostEqual(got, angle, places=6, msg=k)
                    self.assertAlmostEqual(abs(z[k]), abs(z["a"]), places=9)

    def test_winding_factors(self):
        # Hanselman, Brushless PM Motor Design, and the usual tables: 12/10 and 12/14 0.933, 9/8 0.945,
        # 9/6 0.866, 24 slots 4 poles (q = 2, full pitch here) 0.966, 36/4 (q = 3) 0.960
        for pp, slots, kw in [(5, 12, 0.933), (7, 12, 0.933), (14, 24, 0.933), (4, 9, 0.945), (3, 9, 0.866),
                              (2, 24, 0.966), (2, 36, 0.960), (2, 12, 1.0)]:
            with self.subTest(f"{slots} slots, {2 * pp} poles"):
                m = M.Machine(pp, slots, 3, .05, .03, .01, .004, .0005, .002, .8, 1.2, 1.05, 10, .02)
                ph, z = self.phasors(m)
                self.assertAlmostEqual(abs(z["a"]) / abs(ph["a"]).sum(), kw, delta=0.0015)



def carter(m) -> float:
    """Carter's coefficient: how much the slot openings lengthen the magnetic gap (the textbook working, from the
    conformal map of one opening). In a surface-magnet motor the magnet is nearly air to the field, so the gap it
    applies to is the air gap plus the magnet over its relative permeability."""
    b = m.slot_opening if m.tip_depth > 0 else m.slot_width
    g = m.airgap + m.magnet_thickness / m.magnet_mu_r
    x = b / (2 * g)
    gamma = 4 / math.pi * (x * math.atan(x) - math.log(math.sqrt(1 + x * x)))
    pitch = 2 * math.pi * m.gap_radius / m.slots
    return pitch / (pitch - gamma * g)


@unittest.skipUnless(OK, "Gmsh is not installed")
class ToothTips(unittest.TestCase):
    def test_carter(self):
        """Narrowing the slot openings with tooth tips raises the magnet flux as Carter's coefficient says: the
        flux ratio between open slots and tipped slots, against the ratio of their Carter
        coefficients. A ratio, so leakage and curvature, which both share, cancel."""
        import dataclasses
        thin = dataclasses.replace(SLOTTED, magnet_thickness=0.002)
        tipped = dataclasses.replace(thin, slot_opening=0.0015, tip_depth=0.0015)
        def flux(m):
            return M.analyze(m, 0.0, 6, 0.004)["psi"]
        gain = flux(tipped) / flux(thin) - 1
        expect = carter(thin) / carter(tipped) - 1  # the flux goes as one over the lengthened gap: about 8.3%
        self.assertGreater(expect, 0.05)
        self.assertAlmostEqual(gain, expect, delta=0.1 * expect)

    def test_regions(self):
        """The coil fills only the slot's body: the opening between the tips is air, the tips are steel."""
        import dataclasses
        tipped = dataclasses.replace(SLOTTED, slot_opening=0.0015, tip_depth=0.0015)
        import numpy as np
        for m in (tipped, dataclasses.replace(tipped, outer_rotor=True, back_iron=0.003, bore=0.01,
                                              stator_outer=0.035)):
            xy, tris, kind, coil, layer, _ = M._mesh(m, 0.0, 0.004)
            u, w = xy[tris[:, 1]] - xy[tris[:, 0]], xy[tris[:, 2]] - xy[tris[:, 0]]
            area = 0.5 * np.abs(u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0])
            c0, c1 = m.coil_span
            body = m.slots * m.slot_width * (c1 - c0)
            self.assertAlmostEqual(area[kind == 5].sum(), body, delta=0.02 * body)
            for side in (0, 1):  # two layers, each half the body
                self.assertAlmostEqual(area[(kind == 5) & (layer == side)].sum(), body / 2, delta=0.03 * body)

    def test_language(self):
        src = """    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 2, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,
                                   slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20,
                                   length: 50 mm, slot_opening: 1.5 mm, tip_depth: 1.5 mm);"""
        v = values(wrap(src))
        self.assertIn("24 slots (openings 1.5 mm)", v["sec"].daponte_fmt())
        for bad, says in (("slot_opening: 1.5 mm", "both slot_opening"),
                          ("slot_opening: 5 mm, tip_depth: 1 mm", "between zero"),
                          ("slot_opening: 1 mm, tip_depth: 7 mm", "half the slot depth")):
            d = check_text(wrap(src.replace("slot_opening: 1.5 mm, tip_depth: 1.5 mm", bad)))
            evaluate(d)
            said = " ".join(x.message for x in d.diags.items)
            self.assertIn(says, said, bad)


TEETH = M.Machine(4, 24, 3, 0.06, 0.035, 0.012, 0.0, 0.001, 0.004, 0.85, 1.2, 1.05, 20, 0.05, tooth_width=0.0045)


def tooth_field(m, f, radius):
    """|B| in the stator iron across the tooth between slots 0 and 1, at a radius."""
    import numpy as np
    cen = f.xy[f.tris].mean(axis=1)
    r, th = np.hypot(cen[:, 0], cen[:, 1]), np.arctan2(cen[:, 1], cen[:, 0])
    phi = math.pi / m.slots
    sel = (np.abs(r - radius) < 0.0003) & (np.abs(th - phi) <= phi) & (f.kind == 1)
    return np.hypot(f.b[sel, 0], f.b[sel, 1])


def gap_over_pitch(m, f) -> float:
    """The gap's radial flux density averaged over the slot pitch centred on that tooth."""
    import numpy as np
    sel = f.kind == 6
    cen = f.xy[f.tris[sel]].mean(axis=1)
    th = np.arctan2(cen[:, 1], cen[:, 0])
    br = f.b[sel, 0] * np.cos(th) + f.b[sel, 1] * np.sin(th)
    near = np.abs(th - math.pi / m.slots) <= math.pi / m.slots
    return float(abs((br[near] * f.area[sel][near]).sum() / f.area[sel][near].sum()))


@unittest.skipUnless(OK, "Gmsh is not installed")
class ParallelTeeth(unittest.TestCase):
    def test_tooth_field(self):
        """A parallel-sided tooth carries one flux density along and across it, the textbook gap flux over the slot
        pitch divided by the tooth's width; between parallel-sided slots the tooth widens and its flux density
        falls. The teeth here saturate (1.6 T), so this also needs the nonlinear solve converged: the fixed-point
        iteration it replaced stopped at its limit with 1.16 T at the tooth's sides and 2.0 T in its middle."""
        f = M.solve(TEETH, 0.0, 0, 0, 0, 0.0015)
        self.assertLess(f.iterations, 20)
        pitch = 2 * math.pi * (TEETH.bore - TEETH.airgap / 2) / TEETH.slots
        expect = gap_over_pitch(TEETH, f) * pitch / TEETH.tooth_width
        for radius in (0.038, 0.040, 0.043):
            b = tooth_field(TEETH, f, radius)
            self.assertLess(b.max() - b.min(), 0.03 * b.mean(), radius)
            self.assertAlmostEqual(b.mean(), expect, delta=0.05 * expect)
        g = M.solve(SLOTTED, 0.0, 0, 0, 0, 0.0015)
        self.assertLess(tooth_field(SLOTTED, g, 0.044).mean(), 0.9 * tooth_field(SLOTTED, g, 0.038).mean())

    def test_regions(self):
        """The coil fills the trapezoid between the teeth, inner and outer rotor, with and without tooth tips."""
        import dataclasses
        import numpy as np
        for m in (TEETH, dataclasses.replace(TEETH, slot_opening=0.0015, tip_depth=0.0015),
                  dataclasses.replace(TEETH, outer_rotor=True, back_iron=0.003, bore=0.01, stator_outer=0.035,
                                      tooth_width=0.003)):
            xy, tris, kind, coil, layer, _ = M._mesh(m, 0.0, 0.004)
            u, w = xy[tris[:, 1]] - xy[tris[:, 0]], xy[tris[:, 2]] - xy[tris[:, 0]]
            area = 0.5 * np.abs(u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0])
            c0, c1 = m.coil_span
            body = m.slots * (m.half_width(c0) + m.half_width(c1)) * (c1 - c0)
            self.assertAlmostEqual(area[kind == 5].sum(), body, delta=0.02 * body)

    def test_language(self):
        src = """    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 2, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,
                                   tooth_width: 4.5 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20,
                                   length: 50 mm, slot_opening: 1.5 mm, tip_depth: 1.5 mm);"""
        v = values(wrap(src))
        self.assertIn("24 slots (parallel teeth 4.5 mm, openings 1.5 mm)", v["sec"].daponte_fmt())
        for bad, says in (("", "one way"), ("tooth_width: 4.5 mm, slot_width: 4 mm, ", "one way"),
                          ("tooth_width: 9.5 mm, ", "teeth do not fit")):
            d = check_text(wrap(src.replace("tooth_width: 4.5 mm, ", bad)))
            evaluate(d)
            said = " ".join(x.message for x in d.diags.items)
            self.assertIn(says, said, bad)


if __name__ == "__main__":
    unittest.main()


class MagnetLossModel(unittest.TestCase):
    """The eddy-loss model against closed forms: a uniform changing field (sigma w^2 (dB/dt)^2 / 12 a unit volume),
    a travelling wave (its flux integrated exactly), and the finite plate's factor against Timoshenko's table of
    torsion constants (Theory of Elasticity, the k in J = k a^3 b)."""

    def test_uniform_field(self):
        import numpy as np
        k, j, w, om, s, b = 64, 48, 0.01, 2000.0, 6.67e5, 0.05
        t = np.arange(k) / k * 2 * math.pi
        br = np.repeat((b * np.cos(t))[:, None], j, axis=1) + 0.9
        want = s * w ** 3 * om ** 2 * b ** 2 / 24 * (1 - 1 / j ** 2)  # the midpoint rule's sum of (x - w/2)^2, exactly
        self.assertAlmostEqual(M.strip_loss(br, w, om, s) / want, 1, delta=1e-9)

    def test_travelling_wave(self):
        import numpy as np
        k, j, w, om, s, b = 64, 48, 0.01, 2000.0, 6.67e5, 0.05
        t = np.arange(k) / k * 2 * math.pi
        kx = 2 * math.pi / (0.6 * w)
        x = (np.arange(j) + 0.5) * w / j
        br = b * np.cos(kx * x[None, :] - t[:, None])
        xs = np.linspace(0, w, 200001)
        ph = b / kx * np.exp(1j * kx * xs)
        ph = ph - ph.mean()
        exact = s * om ** 2 / 2 * np.trapezoid(np.abs(ph) ** 2, xs)
        self.assertAlmostEqual(M.strip_loss(br, w, om, s) / exact, 1, delta=0.01)

    def test_plate_factor_against_timoshenko(self):
        for ratio, k in ((1, 0.141), (1.5, 0.196), (2, 0.229), (3, 0.263), (5, 0.291), (10, 0.312)):
            self.assertAlmostEqual(M.plate_factor(1.0, ratio) / 3, k, delta=0.0015, msg=ratio)
        self.assertAlmostEqual(M.plate_factor(1.0, 1e6), 1, delta=1e-6)  # a long strip
        self.assertAlmostEqual(M.plate_factor(2.0, 1.0), M.plate_factor(1.0, 2.0) / 4, delta=1e-12)  # turned

    # ---- the plate's loss (plate_loss) against an independent finite-difference solution of the same problem

    @staticmethod
    def field(shape, w, j=96, k=16):
        """br[k, j] for a field B(x) e^(i t) across a w-wide plate: "uniform", or a wave travelling across it."""
        import numpy as np
        x = (np.arange(j) + 0.5) * w / j
        t = np.arange(k) / k * 2 * math.pi
        b = {"uniform": 0.1 + 0 * x, "wave": 0.1 * np.exp(-2j * math.pi * x / (0.6 * w)),
             "ramp": 0.1 * (x / w) ** 2}[shape]
        return np.real(b[None, :] * np.exp(1j * t)[:, None]), x, b

    @staticmethod
    def finite_difference(x, b, w, length, sigma, omega, nx=120):
        """The resistance-limited loss per metre of thickness of a w by length plate by finite differences: the
        stream function solves lap psi = i omega sigma B on a cell-centred grid, zero on the edges, and the loss is
        -Re(sum psi* source) / 2 sigma. B(x) is taken at the grid's own points (linear between the samples)."""
        import numpy as np
        import scipy.sparse as sp
        import scipy.sparse.linalg as spl
        ny = max(24, int(nx * length / w))
        dx, dy = w / nx, length / ny

        def lap(n, d):
            main = -2 * np.ones(n)
            main[0] = main[-1] = -3
            return sp.diags([np.ones(n - 1), main, np.ones(n - 1)], [-1, 0, 1]) / d ** 2

        a = sp.kron(sp.identity(ny), lap(nx, dx)) + sp.kron(lap(ny, dy), sp.identity(nx))
        xs = (np.arange(nx) + 0.5) * dx
        bx = np.interp(xs, x, b.real) + 1j * np.interp(xs, x, b.imag)
        rhs = np.tile(1j * omega * sigma * bx, ny)
        psi = spl.spsolve(a.tocsc(), rhs)
        return -0.5 / sigma * float(np.real(np.vdot(psi, rhs))) * dx * dy

    def test_plate_loss_against_finite_differences(self):
        """A uniform field, a wave 0.6 w long crossing the plate (a slot harmonic) and a field growing to one edge,
        plates from a quarter to four times as long as wide: within 1% of the finite differences (whose own grid
        error is a few tenths of a percent here)."""
        w, sigma, om = 0.01, 1 / 1.5e-6, 2 * math.pi * 1000
        for shape in ("uniform", "wave", "ramp"):
            br, x, b = self.field(shape, w)
            for ratio in (0.25, 1.0, 4.0):
                with self.subTest(shape=shape, ratio=ratio):
                    fd = self.finite_difference(x, b, w, ratio * w, sigma, om)
                    self.assertAlmostEqual(M.plate_loss(br, w, ratio * w, om, sigma) / fd, 1, delta=0.01)

    def test_planted_fault(self):
        """The model this replaced: a long strip's loss times the uniform field's plate factor. Right for a uniform
        field, it leaves a slot harmonic's loss in a short piece at under half of the finite differences' (the
        harmonic's eddies close across it, not at the ends), so the same comparison fails."""
        w, sigma, om = 0.01, 1 / 1.5e-6, 2 * math.pi * 1000
        br, x, b = self.field("wave", w)
        for ratio in (0.25, 1.0):
            fd = self.finite_difference(x, b, w, ratio * w, sigma, om)
            old = M.strip_loss(br, w, om, sigma) * ratio * w * M.plate_factor(w, ratio * w)
            self.assertLess(old / fd, 0.6, ratio)
        br, x, b = self.field("uniform", w)
        fd = self.finite_difference(x, b, w, w, sigma, om)
        self.assertAlmostEqual(M.strip_loss(br, w, om, sigma) * w * M.plate_factor(w, w) / fd, 1, delta=0.01)

    def test_thin_block_closed_form(self):
        """A long thin block in a uniform field B sin(2 pi f t): P = pi^2 B^2 f^2 w^2 / (6 rho) times its volume."""
        w, rho, f, b = 0.01, 1.5e-6, 1000.0, 0.1
        br, _, _ = self.field("uniform", w)
        length = 1000 * w
        thick = 0.004
        want = math.pi ** 2 * b ** 2 * f ** 2 * w ** 2 / (6 * rho) * w * length * thick
        self.assertAlmostEqual(M.plate_loss(br, w, length, 2 * math.pi * f, 1 / rho) * thick / want, 1, delta=1e-3)

    def test_segments_scale_as_one_over_n_squared(self):
        """Resistance-limited, a uniform field: n pieces across a magnet's width give 1/n^2 of the loss (times the
        pieces' own plate factors), and n pieces along it tend to 1/n^2 once they are shorter than it is wide. A
        slot harmonic shorter than the pieces gains less."""
        import numpy as np
        k = 32
        t = np.arange(k) / k * 2 * math.pi
        uniform = {"br": np.repeat((0.1 * np.cos(t))[:, None], M.MAGNET_ACROSS, axis=1), "t": 1}
        om = 2 * math.pi * 1000
        one = M.magnet_loss(SLOTTED, uniform, om)
        w = one["width"]
        for n in (2, 3, 4, 6, 8):
            got = M.magnet_loss(SLOTTED, uniform, om, across=n)["loss"] / one["loss"]
            want = M.plate_factor(w / n, SLOTTED.length) / M.plate_factor(w, SLOTTED.length) / n ** 2
            self.assertAlmostEqual(got / want, 1, delta=1e-4, msg=n)
        a, b = (M.magnet_loss(SLOTTED, uniform, om, segments=n)["loss"] for n in (40, 80))
        self.assertAlmostEqual(a / b, 4, delta=0.1)
        x = (np.arange(M.MAGNET_ACROSS) + 0.5) / M.MAGNET_ACROSS
        wave = {"br": 0.1 * np.cos(2 * math.pi * x[None, :] / 0.25 - t[:, None]), "t": 1}
        gain = M.magnet_loss(SLOTTED, wave, om)["loss"] / M.magnet_loss(SLOTTED, wave, om, across=2)["loss"]
        self.assertLess(gain, 1.5)  # against about 3.4 for the uniform field


@unittest.skipUnless(OK, "Gmsh is not installed")
class MagnetLoss(unittest.TestCase):
    """The magnets' eddy loss from the FEA. Each magnet's field is followed in the rotor's frame over one period of
    the machine: with no current it changes only as the slots pass (every harmonic a multiple of the slots in that
    period) and not at all in a slotless machine; a sweep of a whole turn gives the same loss; and through the
    language it scales with the speed squared, the conductivity and the segments as the model says, and refuses an
    analysis without current."""

    def test_no_load_field_changes_only_as_the_slots_pass(self):
        import numpy as np
        r = dict(M.analyze(SLOTTED, 10.0, 12, 0.005))
        r["current"] = 0.0
        sw = M.magnet_sweep(SLOTTED, r, 0.005, 6)
        self.assertEqual(sw["t"], 4)
        f = np.abs(np.fft.rfft(sw["br"], axis=0)).mean(axis=1)
        per = SLOTTED.slots // sw["t"]
        off = max(f[h] for h in range(1, len(f)) if h % per)
        on = max(f[h] for h in range(1, len(f)) if h % per == 0)
        # one triangle sampled a point on a mesh remade at each position: a floor of about 3 % (3.1 % at 5 mm)
        self.assertLess(off, 0.05 * on)
        slotless = M.Machine(4, 24, 3, 0.06, 0.035, 0.012, 0.004, 0.001, 0.004, 0.85, 1.2, 1.05, 20, 0.05, slotless=True)
        r2 = dict(M.analyze(slotless, 10.0, 12, 0.005))
        r2["current"] = 0.0
        w = 3000 * 2 * math.pi / 60
        quiet = M.magnet_loss(slotless, M.magnet_sweep(slotless, r2, 0.005, 6), w)["loss"]
        # the mesh remade at each position leaves a little loss that is not there: 2.4 % of the slotted machine's
        # at 5 mm since the gap's curves are meshed at a third of the gap (under 1 % before); meshing the rotor
        # once and turning it would remove it (roadmap 196h)
        self.assertLess(quiet, 0.03 * M.magnet_loss(SLOTTED, sw, w)["loss"])

    def test_one_period_is_enough(self):
        r = M.analyze(SLOTTED, 10.0, 12, 0.005)
        w = 3000 * 2 * math.pi / 60
        part = M.magnet_loss(SLOTTED, M.magnet_sweep(SLOTTED, r, 0.005, 6), w)["loss"]
        whole = M.magnet_loss(SLOTTED, M.magnet_sweep(SLOTTED, r, 0.005, 6, whole=True), w)["loss"]
        self.assertAlmostEqual(part / whole, 1, delta=0.03)

    def test_through_the_language(self):
        src = """    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 4, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,
                                   slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20,
                                   length: 50 mm);
    export const fea = mot.analyze(sec, current: 10 A, positions: 12, mesh: 5 mm);
    export const a = mot.magnet_loss(fea, speed: 3000 rpm, steps_per_slot: 6);
    export const b = mot.magnet_loss(fea, speed: 6000 rpm, steps_per_slot: 6);
    export const c = mot.magnet_loss(fea, speed: 3000 rpm, steps_per_slot: 6, segments: 5);
    export const d = mot.magnet_loss(fea, speed: 3000 rpm, steps_per_slot: 6, resistivity: 3.0e-6 [ohm*m]);
    export const e = mot.magnet_loss(fea, speed: 3000 rpm, steps_per_slot: 6, across: 2);"""
        v = values(wrap(src))
        a, b, c, d, e = (v[k].n for k in "abcde")
        self.assertGreater(a, 0)
        self.assertAlmostEqual(b / a, 4, delta=1e-9)
        self.assertAlmostEqual(d / a, 0.5, delta=1e-9)
        # cut into pieces: less, but less than a uniform field's plate factors would say (the slot harmonics'
        # eddies close within each piece)
        w = 0.85 * math.pi / 4 * (0.035 - 0.001 - 0.002)  # the magnet's width at its middle radius
        self.assertLess(c, a)
        self.assertGreater(c / a, M.plate_factor(w, 0.01) / M.plate_factor(w, 0.05))
        self.assertLess(e, a)
        for body, code, why in (("mot.magnet_loss(mot.analyze(sec, current: 0 A, positions: 12, mesh: 5 mm), speed: 3000 rpm)",
                                 "MOTOR_INVALID", "needs the analysis's current"),
                                ("mot.magnet_loss(fea, speed: 3000 rpm, steps_per_slot: 2)", "MOTOR_INVALID", "at least 4 steps"),
                                ("mot.magnet_loss(fea, speed: 3000 rpm, across: 5)", "MOTOR_INVALID", "pieces across"),
                                ("mot.magnet_loss(fea, speed: 3000 rpm, resistivity: 2 ohm)", "TYPE_MISMATCH", "resistivity is like")):
            with self.subTest(why):
                bad = check_text(wrap(src.split("    export const a")[0] + f"    export const x = {body};"))
                if bad.ok:
                    evaluate(bad)
                self.assertIn(code, bad.diags.codes())
                self.assertIn(why, " ".join(d.message for d in bad.diags.items))


@unittest.skipUnless(OK, "Gmsh is not installed")
class Waveforms(unittest.TestCase):
    """The torque and cogging waveforms, the step skew and the demagnetising field (gaps found validating a robot-joint motor)."""

    def test_cogging_period(self):
        # 24 slots, 28 poles: lcm 168, so cogging repeats every 2.14 deg, 12 times an electrical period (the old
        # electrical-period sweep aliased it); 24 slots, 8 poles: every slot pitch
        joint = M.Machine(14, 24, 3, 0.046, 0.036, 0.0075, 0.00603, 0.0005, 0.0025, 0.85, 1.37, 1.05, 11, 0.015)
        self.assertAlmostEqual(M.cogging_period(joint), 2 * math.pi / 168, delta=1e-15)
        self.assertAlmostEqual(M.cogging_period(SLOTTED), 2 * math.pi / 24, delta=1e-15)
        self.assertEqual(M.skew_offsets(0.0, 1), [0.0])
        offs = M.skew_offsets(1.0, 4)
        self.assertAlmostEqual(sum(offs), 0.0, delta=1e-15)
        self.assertAlmostEqual(offs[-1] - offs[0], 0.75, delta=1e-15)  # spread (steps - 1) / steps of the skew

    def test_convergence(self):
        """A robot-joint motor's section (24 slots, 28 poles, a 0.5 mm gap): torque, ripple, cogging and the worst field
        settle as the mesh is refined and as rotor positions are added. Before, cogging grew from 2 to 17 mN*m
        between 4 and 1.5 mm meshes (the mesh's smallest size held a thin gap's elements several gaps long) and
        ripple changed with positions (cogging sampled over an electrical period, 12 cogging periods, aliased)."""
        joint = M.Machine(14, 24, 3, 0.046, 0.036, 0.0075, 0.00603, 0.0005, 0.0025, 0.85, 1.37, 1.05, 11, 0.015)
        coarse, fine = M.analyze(joint, 15.0, 8, 0.003), M.analyze(joint, 15.0, 8, 0.002)
        self.assertAlmostEqual(coarse["torque"], fine["torque"], delta=0.005 * fine["torque"])
        self.assertAlmostEqual(coarse["ripple"], fine["ripple"], delta=0.003)
        self.assertAlmostEqual(coarse["cogging"], fine["cogging"], delta=0.06 * fine["cogging"])
        self.assertAlmostEqual(coarse["min_h"], fine["min_h"], delta=0.02 * abs(fine["min_h"]))
        more = M.analyze(joint, 15.0, 16, 0.003)
        self.assertAlmostEqual(more["torque"], coarse["torque"], delta=0.002 * coarse["torque"])
        self.assertAlmostEqual(more["ripple"], coarse["ripple"], delta=0.002)
        self.assertAlmostEqual(more["cogging"], coarse["cogging"], delta=0.03 * coarse["cogging"])

    def test_waveforms_and_skew(self):
        cp = M.cogging_period(SLOTTED)
        plain = M.analyze(SLOTTED, 10.0, 8, 0.005)
        self.assertEqual(len(plain["torques"]), 8)
        self.assertEqual(len(plain["cogs"]), 8)
        self.assertAlmostEqual(plain["torque"], sum(plain["torques"]) / 8, delta=1e-12)
        self.assertAlmostEqual(plain["cogging"], (max(plain["cogs"]) - min(plain["cogs"])) / 2, delta=1e-12)
        self.assertGreater(plain["cogging"], 0.01)  # 24 slots, 8 poles, open slots: strong cogging
        # four slices over one cogging period, eight positions: slice j of position k sits at cogging position
        # k + 2 j - 3, so the skewed wave is the mean of four of the unskewed one's points (an independent sum)
        sk = M.analyze(SLOTTED, 10.0, 8, 0.005, skew=cp, steps=4)
        for k in range(8):
            want = sum(plain["cogs"][(k + 2 * j - 3) % 8] for j in range(4)) / 4
            self.assertAlmostEqual(sk["cogs"][k], want, delta=0.05 * plain["cogging"])
        self.assertLess(sk["cogging"], 0.25 * plain["cogging"])  # the fundamental cancels; only every 4th harmonic stays
        self.assertAlmostEqual(sk["torque"], plain["torque"], delta=0.05 * plain["torque"])  # skew costs little torque

    def test_demagnetising_field(self):
        # slotless, full-arc magnets: the bulk of each magnet sees the curved magnetic circuit's field. With
        # infinitely permeable iron and radial flux B = k / r, Ampere's law over magnet (r1..r2) and gap (r2..r3)
        # gives k = Br hm / (ln(r2/r1) + mu_r ln(r3/r2)), H = (k/r - Br) / (mu0 mu_r), taken at the radius that
        # halves the magnet's area. The median is area-weighted: the gap's finer mesh crowds small elements at
        # the magnet's face, so a count median drifts with the mesh (-211, -209, -203 kA/m at 4, 3, 1.5 mm)
        # while the area median holds (-172.7, -173.1, -174.1 against -177.2)
        m = M.Machine(4, 24, 3, 0.06, 0.035, 0.012, 0.004, 0.001, 0.004, 1.0, 1.2, 1.05, 20, 0.05, slotless=True)
        h, w = M.h_along(m, M.solve(m, 0.0, 0, 0, 0, 0.003))
        r1, r2, r3 = 0.0125, 0.0165, 0.0175
        k = 1.2 * 0.004 / (math.log(r2 / r1) + 1.05 * math.log(r3 / r2))
        circuit = (k / math.sqrt((r1 * r1 + r2 * r2) / 2) - 1.2) / (4e-7 * math.pi * 1.05)
        import numpy as np
        o = np.argsort(h)
        cw = np.cumsum(w[o])
        median = float(h[o][np.searchsorted(cw, cw[-1] / 2)])
        self.assertAlmostEqual(median, circuit, delta=0.05 * abs(circuit))
        # the reported field: below it lies 1 % of the area, so it is no worse than the median and no better
        # than the single worst element
        q = M.worst_h(h, w)
        self.assertLessEqual(q, median)
        self.assertGreaterEqual(q, float(h.min()))
        # the quantile by itself: 99 elements of area 1 at 0 and one of area 1 at -5: the worst 1 % is the -5
        self.assertEqual(M.worst_h(np.array([0.0] * 99 + [-5.0]), np.ones(100)), -5.0)
        self.assertEqual(M.worst_h(np.array([0.0] * 98 + [-5.0, -7.0]), np.ones(100)), -7.0)
        # more current demagnetises further: the worst field at twice the q current is lower
        a = M.analyze(SLOTTED, 10.0, 4, 0.006)
        b = M.analyze(SLOTTED, 40.0, 4, 0.006)
        self.assertLess(b["min_h"], a["min_h"])

    def test_language(self):
        src = """    import std.motor as mot;
    export const sec = mot.section(pole_pairs: 4, slots: 24, outer: 60 mm, bore: 35 mm, slot_depth: 12 mm,
                                   slot_width: 4 mm, airgap: 1 mm, magnet: 4 mm, remanence: 1.2 T, turns: 20,
                                   length: 50 mm);
    export const fea = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm);
    export const sk = mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm, skew: 15 deg, skew_steps: 2);
    export const cold = mot.demag(fea, hcj: 955 [kA/m], temperature: 20 degC);
    export const hot = mot.demag(fea, hcj: 955 [kA/m], temperature: 100 degC);
    export const waves = len(fea.torque_wave) + len(fea.cogging_wave);"""
        v = values(wrap(src))
        r = v["fea"].r
        self.assertEqual(v["waves"].n, 8)
        self.assertAlmostEqual(v["cold"].n, max(0.0, -r["min_h"]) / 955e3, delta=1e-12)
        self.assertAlmostEqual(v["hot"].n / v["cold"].n, 1 / (1 - 0.006 * 80), delta=1e-9)
        self.assertIn("2-step skew over 15 deg", v["sk"].report())
        head = src.split("    export const sk")[0]
        for body, code, why in (("mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm, skew_steps: 3)", "MOTOR_INVALID", "skew_steps needs the skew"),
                                ("mot.analyze(sec, current: 10 A, positions: 4, mesh: 6 mm, skew: 15 deg, skew_steps: 1)", "MOTOR_INVALID", "at least 2 steps"),
                                ("mot.demag(mot.analyze(sec, current: 0 A, positions: 4, mesh: 6 mm), hcj: 955 [kA/m], temperature: 20 degC)",
                                 "MOTOR_INVALID", "needs the analysis's current"),
                                ("mot.demag(fea, hcj: 955 [kA/m], temperature: 200 degC, coefficient: -0.006)", "MOTOR_INVALID", "coercivity is positive"),
                                ("mot.demag(fea, hcj: 1.2 T, temperature: 20 degC)", "TYPE_MISMATCH", "hcj is a field strength")):
            with self.subTest(why):
                bad = check_text(wrap(head + f"    export const x = {body};"))
                if bad.ok:
                    evaluate(bad)
                self.assertIn(code, bad.diags.codes())
                self.assertIn(why, " ".join(d.message for d in bad.diags.items))


@unittest.skipUnless(OK, "Gmsh is not installed")
class MovingBand(unittest.TestCase):
    """Only the air gap made again as the rotor turns (roadmap 196f): the rotor's side and the stator's side of the
    section each meshed once, the rotor's nodes turned with it, and a band of triangles in the middle of the gap
    joining the two (magnetics._banded). The old way, the whole section meshed again at each angle, stays as
    band=False (std.motor's remesh: true)."""

    OUTER = M.Machine(21, 36, 3, 0.040, 0.026, 0.008, 0.0035, 0.0006, 0.003, 0.85, 1.25, 1.05, 9, 0.010,
                      outer_rotor=True, back_iron=0.004)

    def test_band_fills_the_gap(self):
        """The band is n quadrilaterals cut in two, filling the ring between its two circles exactly once (its
        triangles' areas add to the area between the two n-sided polygons, so none overlaps and none is missing),
        every node of the turning side where the meshed-once side put it, turned by the angle."""
        for m in (SLOTTED, self.OUTER):
            steps = M.turn_steps(m, 4)
            n = M.band_nodes(m, steps)
            self.assertEqual(n % steps, 0)  # every angle of a 4-position analysis is a whole number of node steps
            r1, r2 = M._gap_radii(m)
            (xa, _, ra), (xb, _, rb) = M._parts(m, 0.006, n)
            for k in (0, 1, 7):
                angle = 2 * math.pi * k / steps
                self.assertTrue(M.band_fits(m, angle, steps))
                xy, tris, kind, _, _, gap = M._mesh(m, angle, 0.006, steps)
                self.assertEqual(gap, (r1, r2))
                band = tris[-2 * n:]
                p = xy[band]
                area = 0.5 * np.abs((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1])
                                    - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1]))
                want = n / 2 * math.sin(2 * math.pi / n) * (r2 ** 2 - r1 ** 2)
                self.assertAlmostEqual(area.sum(), want, delta=1e-9 * want)
                self.assertGreater(area.min(), 0.2 * want / (2 * n))  # no sliver: every triangle near its share
                self.assertTrue((kind[-2 * n:] == 6).all())
                c, s = math.cos(angle), math.sin(angle)
                turned, still = (xa, xb) if not m.outer_rotor else (xb, xa)
                at = xy[:len(xa)] if not m.outer_rotor else xy[len(xa):]
                np.testing.assert_allclose(at[:, 0], turned[:, 0] * c - turned[:, 1] * s, atol=1e-15)
                np.testing.assert_allclose(at[:, 1], turned[:, 0] * s + turned[:, 1] * c, atol=1e-15)
                np.testing.assert_array_equal(xy[len(xa):] if not m.outer_rotor else xy[:len(xa)], still)
            # an angle between the band's steps is meshed again whole (a band joined there would lean)
            self.assertFalse(M.band_fits(m, 0.3 * 2 * math.pi / n, steps))

    def test_agrees_with_the_whole_mesh_made_again(self):
        """Torque, ripple, cogging, flux linkage and Ld, Lq from the moving band against the whole section meshed
        again at each angle. The tolerances (torque, flux linkage, Ld and Lq 0.2 %, ripple 0.005 of the mean, cogging
        2 % plus 0.01 % of the torque) are a third or less of test_convergence's for refining the mesh from 3 to 2 mm,
        which is the old method's own error: the band changes the answers less than the mesh does. The cogging's
        allowance in torque is for cogging at the solver's noise: the outer-rotor motor's (36 slots, 42 poles, lcm
        252) is 0.03 % of its torque, and the whole mesh made again moves it by a quarter between 5 and 3 mm. Found:
        24 slots 8 poles at 6 mm, torque 0.08 %, cogging 0.5 %, ripple 0.0026, psi 0.003 %, Ld 0.02 %; the outer
        rotor at 5 mm, torque 0.1 %, cogging 0.05 mN*m of 1.78 N*m, Ld 0.02 %; a 24-slot 28-pole joint motor at 3 mm
        (8 positions), torque 0.02 %, cogging 0.6 %, psi 0.015 %, Ld 0.01 %."""
        for m, current, positions, size in ((SLOTTED, 10.0, 4, 0.006), (self.OUTER, 15.0, 4, 0.005)):
            old = M.analyze(m, current, positions, size, band=False)
            new = M.analyze(m, current, positions, size)
            for k in ("torque", "psi", "ld", "lq"):
                self.assertAlmostEqual(new[k], old[k], delta=0.002 * abs(old[k]), msg=k)
            self.assertAlmostEqual(new["ripple"], old["ripple"], delta=0.005)
            self.assertAlmostEqual(new["cogging"], old["cogging"], delta=0.02 * old["cogging"] + 1e-4 * old["torque"])
            self.assertEqual(len(new["torques"]), len(old["torques"]))

    def test_a_band_joined_a_step_off_is_caught(self):
        """Planted fault: the band joined as if the rotor had turned one of its steps further (0.54 deg on 24 slots,
        8 poles), the rotor's nodes where they are, so the band leans. The torque moves by a quarter, far past the
        0.2 % the band is held to against the whole mesh; joined right, it is the whole mesh's within that."""
        m, size = SLOTTED, 0.006
        steps = M.turn_steps(m, 4)
        n = M.band_nodes(m, steps)
        angle = 3 * 2 * math.pi / steps
        ia, ib, ic = M.currents(0.0, 10.0, m.pole_pairs * angle)
        whole = M.torque(m, M.solve(m, angle, ia, ib, ic, size, band=0))
        right = M.torque(m, M.solve(m, angle, ia, ib, ic, size, band=steps))
        self.assertAlmostEqual(right, whole, delta=0.01 * abs(whole))
        key = (m, float(angle), float(size), steps)
        try:
            for slip in (2 * math.pi / n, -2 * math.pi / n):
                M._MESHES[key] = M._banded(m, angle, size, steps, slip=slip)
                wrong = M.torque(m, M.solve(m, angle, ia, ib, ic, size, band=steps))
                self.assertGreater(abs(wrong - right), 0.1 * abs(right))
        finally:
            M._MESHES.pop(key, None)
