"""std.thermal's pressed-joint conductance (roadmap item 196c): th.joint against the published formulas worked
here by hand, against measured joints, and a planted fault the measurements must catch.

Measured: Milanez, Culham and Yovanovich, "Experimental study on thermal contact conductance of bead blasted SS 304
at light loads" (AIAA 2002-0787; J. Thermophysics and Heat Transfer, 2003): a lapped SS 304 face against a bead
blasted one in vacuum, sigma 0.72 um and m 0.041 (pair a), sigma 1.31 um and m 0.050 (pair b), their own Vickers
fit c1 = 10.6 GPa, c2 = -0.40, and k = 17.7 + 0.028 T (degC), here at 40 degC. The first-loading points are read
off the paper's Figure 1 (log axes, so each within about 10%). The paper finds the plastic model good at high
pressures and 40% (a) to 70% (b) low at its lightest, 15.8 kPa.

Gases: Incropera and DeWitt's Table 3.1(b), an aluminium joint at 1e5 Pa with air in it, 2.75e-4 m^2K/W, and with
helium, 1.05e-4."""

import math
import unittest

from helpers import values, wrap


def num(x) -> float:
    """A plain number from a test's value (a Scalar comes back as a quantity without units)."""
    return getattr(x, "n", x)

PAIR_A = (0.72, 0.041, [(16, 14), (47, 34), (90, 68), (190, 125), (370, 220), (740, 380), (1200, 580), (2000, 1150),
                        (2400, 1600), (2700, 1900)])
PAIR_B = (1.31, 0.050, [(16, 24), (37, 33), (60, 41), (115, 62), (230, 112), (470, 215), (950, 400), (1900, 750),
                        (2700, 1000)])
HEAVY = 150  # kPa: above this the plastic model should hold
BAND = 0.25  # each point, model against measured


def measured_pairs(exponent: float = 0.95) -> list:
    """(pressure kPa, measured h, th.joint's h) for both pairs; `exponent` other than 0.95 plants a fault in the
    pressure exponent of the touching spots' conductance, h_c ~ (P/Hc)^exponent."""
    out = []
    for sigma, slope, points in (PAIR_A, PAIR_B):
        ps = ", ".join(f"{float(p)!r}" for p, _ in points)
        src = f"""    import std.thermal as th;
    const ss = th.Metal(name: "SS 304", k: 18.82 [W/m/K], c1: 10.6 GPa, c2: -0.40);
    const lapped = th.surface(ss, roughness: 0.000001 um, slope: 0.000000001);
    export const js = [th.joint(th.surface(ss, roughness: {sigma!r} um, slope: {slope!r}), lapped, pressure: p * 1 kPa,
                                gas: "vacuum") for p in [{ps}]];"""
        for (p, h), j in zip(points, values(wrap(src))["js"]):
            got = j.fields["h"].n * num(j.fields["relative"]) ** (exponent - 0.95)
            out.append((p, h, got))
    return out


def by_hand(k1, k2, c1a, c2a, c1b, c2b, s1, s2, p, gas_k, lam0, mass, gamma, pr, pg=101325.0, t=300.0):
    """The joint's h (W/m^2/K) from the published formulas, written out again here."""
    sigma = math.hypot(s1, s2)
    m = 0.125 * (sigma * 1e6) ** 0.402
    rel = max((p / (c1 * (1.62 * sigma * 1e6 / m) ** c2)) ** (1 / (1 + 0.071 * c2)) for c1, c2 in ((c1a, c2a), (c1b, c2b)))
    hc = 1.25 * (2 * k1 * k2 / (k1 + k2)) * m / sigma * rel ** 0.95
    y = 1.53 * sigma * rel ** -0.097
    a = mass / (6.8 + mass)
    jump = 2 * (2 - a) / a * 2 * gamma / (1 + gamma) / pr * lam0 * (t / 288) * (101325 / pg)
    return hc + gas_k / (y + jump)


class Joint(unittest.TestCase):
    def test_formulas(self):
        """Aluminium on stainless in air and in helium at half an atmosphere and 350 K, against the formulas."""
        v = values(wrap("""    import std.thermal as th;
    const al = th.surface(th.metal("aluminium"), roughness: 1.6 um);
    const ss = th.surface(th.metal("stainless"), roughness: 0.8 um);
    export const air = th.joint(al, ss, pressure: 2 MPa);
    export const he = th.joint(al, ss, pressure: 2 MPa, gas: "helium", gas_pressure: 50 kPa, temperature: 350 K);
    export const steel = th.metal("steel");"""))
        base = (167, 16.2, 1.05e9, 0.0, 1427e6 * 387 ** 0.26, -0.26, 1.6e-6, 0.8e-6, 2e6)  # Song and Yovanovich's SS 304
        self.assertAlmostEqual(v["air"].fields["h"].n, by_hand(*base, 0.0263, 0.064e-6, 1.4 * 28.97, 1.4, 0.707), delta=1e-6)
        self.assertAlmostEqual(v["he"].fields["h"].n,
                               by_hand(*base, 0.152, 0.186e-6, 4.003, 5 / 3, 0.68, pg=5e4, t=350.0), delta=1e-6)
        # the Brinell fit: steel at 1.67 GPa
        x = 1.67 / 3.178
        c1 = 3.178 * (4.0 - 5.77 * x + 4.0 * x * x - 0.61 * x ** 3)
        self.assertAlmostEqual(v["steel"].fields["c1"].n, c1 * 1e9, delta=1.0)
        self.assertAlmostEqual(num(v["steel"].fields["c2"]), -0.37 + 0.442 * 1.67 / c1, places=12)

    def test_measured_ss304(self):
        """Above 150 kPa every first-loading point within 25% (the worst 20%), and their geometric mean within 5%;
        at lighter loads the model is low, as the paper finds, never high."""
        rows = measured_pairs()
        heavy = [got / h for p, h, got in rows if p > HEAVY]
        self.assertLess(max(abs(r - 1) for r in heavy), BAND)
        self.assertLess(abs(math.exp(sum(map(math.log, heavy)) / len(heavy)) - 1), 0.05)
        self.assertTrue(all(got < h for p, h, got in rows if p < HEAVY))

    def test_planted_fault(self):
        """The pressure exponent 0.85 or 1.05 instead of 0.95 puts the heavy points outside the band."""
        for exponent in (0.85, 1.05):
            heavy = [got / h for p, h, got in measured_pairs(exponent) if p > HEAVY]
            self.assertGreater(max(abs(r - 1) for r in heavy), BAND, exponent)

    def test_gases(self):
        """Incropera's aluminium joint at 1e5 Pa: helium's resistance 2.62 times less than air's; th.joint gives
        2.7 to 2.9 times over roughness 1 to 10 um a side."""
        v = values(wrap("""    import std.thermal as th;
    fn h(rough: Scalar, gas: Text) -> Scalar = th.joint(th.surface(th.metal("aluminium"), roughness: rough * 1 um),
        th.surface(th.metal("aluminium"), roughness: rough * 1 um), pressure: 100 kPa, gas: gas).h / 1 [W/m^2/K];
    export const ratios = [h(r, "helium") / h(r, "air") for r in [1.0, 3.0, 10.0]];
    export const gain = h(3.0, "air") / h(3.0, "vacuum");"""))
        for r in map(num, v["ratios"]):
            self.assertAlmostEqual(r, 2.75 / 1.05, delta=0.15 * 2.75 / 1.05)
        self.assertGreater(num(v["gain"]), 1.5)  # the air carries most of a lightly pressed joint's heat

    def test_refused(self):
        from test_thermal import refused

        self.assertIn("the metals known", refused('    export const brass = th.metal("brass");'))
        self.assertIn("the gas is", refused("""    const face = th.surface(th.metal("steel"), roughness: 1 um);
    export const j = th.joint(face, face, pressure: 1 MPa, gas: "steam");"""))


if __name__ == "__main__":
    unittest.main()
