"""Aircraft aerodynamics (roadmap item 108): the vortex lattice against Bertin's textbook example, Helmbold's
lift slope, thin-airfoil zero-lift angles, induced drag, and a two-surface aircraft through the language."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import vlm

FLAT = vlm.naca("0012")


class Aero(unittest.TestCase):
    def test_bertin_swept_wing(self):
        # Bertin & Cummings, "Aerodynamics for Engineers", the 45-degree swept, aspect-ratio-5 wing with four
        # spanwise panels per side and one chordwise: CL_alpha = 3.443 per radian
        from pathlib import Path
        src = Path(vlm.__file__).read_text(encoding="utf-8")
        src = src.replace("s0 = math.sin(math.pi / 2 * i / self.spanwise)", "s0 = i / self.spanwise")
        src = src.replace("s1 = math.sin(math.pi / 2 * (i + 1) / self.spanwise)", "s1 = (i + 1) / self.spanwise")
        import sys
        import types
        mod = types.ModuleType("vlm_uniform")
        sys.modules["vlm_uniform"] = mod
        exec(compile(src, "vlm_uniform", "exec"), mod.__dict__)
        ns = mod.__dict__
        w = ns["Surface"]("w", FLAT, 1.0, 0.2, 0.2, math.radians(45), 0, 0, 0, (0, 0, 0), False, 4, 1)
        r = ns["forces"](ns["Lattice"]((w,)).build(), 0.1, w.area, 0.2, (0, 0, 0))
        self.assertAlmostEqual(r["cl"] / 0.1, 3.443, delta=0.01 * 3.443)

    def test_lift_slope_and_induced_drag(self):
        for ar in (4, 8, 12):
            w = vlm.Surface("w", FLAT, ar, 1.0, 1.0, 0, 0, 0, 0, (0, 0, 0), False, 30, 4)
            r = vlm.forces(vlm.Lattice((w,)).build(), math.radians(4), w.area, 1.0, (0.25, 0, 0))
            helmbold = 2 * math.pi * ar / (2 + math.sqrt(ar * ar + 4))
            self.assertAlmostEqual(r["cl"] / math.radians(4), helmbold, delta=0.07 * helmbold)
            e = r["cl"] ** 2 / (math.pi * ar * r["cdi"])
            # a rectangular wing is a little worse than elliptic; the discrete Trefftz sum carries ~1% error
            self.assertTrue(0.9 < e < 1.02, e)
            self.assertAlmostEqual(r["cm"], 0.0, delta=0.01)  # a flat wing's lift acts near its quarter chord

    def test_camber_shifts_zero_lift(self):
        af = vlm.naca("2412")
        self.assertAlmostEqual(math.degrees(af.zero_lift_angle()), -2.08, delta=0.03)  # thin-airfoil theory
        w = vlm.Surface("w", af, 20, 1, 1, 0, 0, 0, 0, (0, 0, 0), False, 24, 8)
        lat = vlm.Lattice((w,)).build()
        r0, r1 = (vlm.forces(lat, a, w.area, 1, (0.25, 0, 0)) for a in (0.0, math.radians(2)))
        slope = (r1["cl"] - r0["cl"]) / math.radians(2)
        self.assertAlmostEqual(-r0["cl"] / slope, af.zero_lift_angle(), delta=math.radians(0.1))
        self.assertLess(r0["cm"], 0)  # camber pitches nose-down about the quarter chord

    def test_aircraft_in_the_language(self):
        v = values(wrap("""    import std.aircraft as ac;
    export const wing = ac.surface(name: "wing", airfoil: ac.naca("2412"), span: 10 m, root_chord: 1.6 m,
                                   tip_chord: 1.0 m, dihedral: 3 deg, twist: -2 deg, incidence: 2 deg, at: [0 m, 0 m, 0 m]);
    export const tail = ac.surface(name: "tail", airfoil: ac.naca("0012"), span: 3.2 m, root_chord: 0.9 m,
                                   tip_chord: 0.6 m, incidence: -1 deg, at: [5 m, 0 m, 0.3 m]);
    export const plane = ac.aircraft(name: "trainer", surfaces: [wing, tail], mass: 900 kg, cg: [0.45 m, 0 m, 0 m]);
    export const low = ac.aero(plane, alpha: 0 deg, speed: 55 [m/s]);
    export const high = ac.aero(plane, alpha: 6 deg, speed: 55 [m/s]);
    export const ar = wing.aspect_ratio;"""))
        lo, hi = v["low"], v["high"]
        self.assertGreater(hi.r["cl"], lo.r["cl"])
        self.assertLess(hi.r["cm"], lo.r["cm"])  # nose-down moment grows with alpha: the tail makes it stable
        self.assertAlmostEqual(v["ar"].n, 100 / 13, places=9)
        self.assertIn("vortex lattice", hi.report())

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(wrap('    import std.aircraft as ac;\n    const a = ac.naca("24120");')))
        r = check_text(wrap('''    import std.aircraft as ac;
    const w = ac.surface(name: "w", airfoil: ac.naca("0012"), span: 0 m, root_chord: 1 m, tip_chord: 1 m,
                         at: [0 m, 0 m, 0 m]);'''))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["AIRCRAFT_INVALID"])


if __name__ == "__main__":
    unittest.main()
