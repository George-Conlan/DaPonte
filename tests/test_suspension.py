"""Suspension kinematics (roadmap item 103): a double wishbone solved in 3D, checked against a parallelogram's
closed form, an independent planar four-bar for camber, and link lengths that must not change."""

import math
import unittest

import numpy as np

from helpers import check_text, evaluate, values, wrap

from daponte import suspension as S

PAR = S.Corner((0.15, 0.35, 0.45), (-0.15, 0.35, 0.45), (0, 0.70, 0.45), (0.15, 0.35, 0.15), (-0.15, 0.35, 0.15),
               (0, 0.70, 0.15), (-0.12, 0.35, 0.30), (-0.12, 0.70, 0.30), (0, 0.78, 0.30), (0, 0.78, 0.0))
# short upper arm, long lower arm; pivot axes along x so the front view is a planar four-bar
SLA = S.Corner((0.15, 0.45, 0.48), (-0.15, 0.45, 0.48), (0, 0.68, 0.46), (0.15, 0.30, 0.14), (-0.15, 0.30, 0.14),
               (0, 0.72, 0.12), (-0.12, 0.32, 0.28), (-0.12, 0.70, 0.28), (0, 0.78, 0.30), (0, 0.80, 0.0))


def four_bar_lean(c: S.Corner, lift: float) -> float:
    """The upright's front-view lean (deg, + when its top moves outward) from planar geometry alone: the lower
    ball raised by `lift` on its circle, the upper ball where the upper arm's circle meets the upright's."""
    ly, lz = c.lower_front[1], c.lower_front[2]
    rl = math.dist(c.lower_front[1:], c.lower_ball[1:])
    a = math.asin((c.lower_ball[2] + lift - lz) / rl)
    lb = np.array([ly + rl * math.cos(a), lz + rl * math.sin(a)])
    uc, ru = np.array(c.upper_front[1:]), math.dist(c.upper_front[1:], c.upper_ball[1:])
    d0 = math.dist(c.upper_ball[1:], c.lower_ball[1:])
    d = np.linalg.norm(lb - uc)
    x = (d * d + ru * ru - d0 * d0) / (2 * d)
    h = math.sqrt(ru * ru - x * x)
    base = uc + x * (lb - uc) / d
    perp = np.array([-(lb - uc)[1], (lb - uc)[0]]) / d
    ub = min((base + h * perp, base - h * perp), key=lambda p: np.linalg.norm(p - np.array(c.upper_ball[1:])))
    k0 = np.array(c.upper_ball[1:]) - np.array(c.lower_ball[1:])
    k1 = ub - lb
    return math.degrees(math.atan2(k1[0], k1[1]) - math.atan2(k0[0], k0[1]))


class Suspension(unittest.TestCase):
    def test_parallelogram_keeps_the_wheel_upright(self):
        for t in (-0.05, 0.05):
            s = PAR.at(t)
            self.assertAlmostEqual(s["camber"], 0.0, places=6)
            self.assertAlmostEqual(s["toe"], 0.0, places=6)
            # the contact patch swings on the arm's arc: track shrinks by r (1 - cos)
            arc = 0.35 * (1 - math.cos(math.asin(t / 0.35)))
            self.assertAlmostEqual(s["contact"][1], 0.78 - arc, places=6)
        self.assertAlmostEqual(PAR.roll_centre(), 0.0, places=9)

    def test_links_keep_their_lengths(self):
        for t in (-0.06, 0.04):
            for rack in (0.0, 0.01):
                s = SLA.at(t, rack)
                r, tr = SLA.pose(0.0)  # design pose is identity
                self.assertTrue(np.allclose(r, np.eye(3)) and np.allclose(tr, 0))
                lb, ub = s["lower_ball"], s["upper_ball"]
                self.assertAlmostEqual(np.linalg.norm(lb - SLA.p("lower_front")),
                                       np.linalg.norm(SLA.p("lower_ball") - SLA.p("lower_front")), places=9)
                self.assertAlmostEqual(np.linalg.norm(ub - SLA.p("upper_rear")),
                                       np.linalg.norm(SLA.p("upper_ball") - SLA.p("upper_rear")), places=9)
                self.assertAlmostEqual(np.linalg.norm(ub - lb),
                                       np.linalg.norm(SLA.p("upper_ball") - SLA.p("lower_ball")), places=6)

    def test_camber_matches_a_planar_four_bar(self):
        for t in (-0.05, 0.06):
            s = SLA.at(t)
            k = s["upper_ball"] - s["lower_ball"]
            lean = math.degrees(math.atan2(k[1], k[2]) - math.atan2(SLA.upper_ball[1] - SLA.lower_ball[1],
                                                                    SLA.upper_ball[2] - SLA.lower_ball[2]))
            self.assertAlmostEqual(lean, four_bar_lean(SLA, s["lower_ball"][2] - SLA.lower_ball[2]), places=6)
            # camber is the lean, give or take the small coupling with bump steer (toe)
            self.assertAlmostEqual(s["camber"], lean, delta=0.02)
        self.assertLess(SLA.at(-0.05)["camber"], -0.5)  # this geometry loses camber in rebound

    def test_language(self):
        pts = {"upper_front": (150, 450, 480), "upper_rear": (-150, 450, 480), "upper_ball": (0, 680, 460),
               "lower_front": (150, 300, 140), "lower_rear": (-150, 300, 140), "lower_ball": (0, 720, 120),
               "tie_inner": (-120, 320, 280), "tie_outer": (-120, 700, 280), "wheel_centre": (0, 780, 300),
               "contact": (0, 800, 0)}
        args = ", ".join(f"{k}: [{x} mm, {y} mm, {z} mm]" for k, (x, y, z) in pts.items())
        v = values(wrap(f"""    import std.vehicle as veh;
    export const corner = veh.double_wishbone({args});
    export const bump = veh.corner_at(corner, travel: 40 mm);
    export const camber = bump.camber;
    export const rc = veh.corner_at(corner, travel: 0 mm).roll_centre;"""))
        self.assertAlmostEqual(math.degrees(v["camber"].n), SLA.at(0.04)["camber"], places=6)
        self.assertTrue(v["rc"].present)
        self.assertIn("double wishbone", v["corner"].report())
        r = check_text(wrap(f"""    import std.vehicle as veh;
    const corner = veh.double_wishbone({args});
    const far = veh.corner_at(corner, travel: 900 mm);"""))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["VEHICLE_INVALID"])


if __name__ == "__main__":
    unittest.main()
