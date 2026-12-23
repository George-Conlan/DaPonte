"""Continuum and snake robots (roadmap item 161). Checked against closed forms: a quarter-circle bend puts the tip at
(2L / pi, 0, 2L / pi); tendon length changes sum to zero; inverse kinematics returns the tip it was given; a bend
held by one tendon in line with it takes E I theta / (L d); and a serpenoid's joints move at 2 pi f A at most."""

import math
import random
import unittest

from helpers import check_text, evaluate, values, wrap

BODY = """@mechanics module m {
    import std.continuum as cont;
    const seg = cont.segment(length: 120 mm, backbone: 1 mm, modulus: 70 GPa, strain: 0.02, tendons: 8 mm);
    export const one = cont.robot(segments: [seg]);
    export const trunk = cont.robot(segments: [seg, seg]);
    BODY
}"""


def src(body: str) -> str:
    return wrap(BODY.replace("BODY", body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Kinematics(unittest.TestCase):
    def test_quarter_circle(self):
        v = values(src("export const t = cont.tip(one, bends: [[90 deg, 0 deg]]);").replace("strain: 0.02", "strain: 0.02"))
        p = [c.n for c in v["m.t"]]
        for got, want in zip(p, (2 * 0.12 / math.pi, 0.0, 2 * 0.12 / math.pi)):
            self.assertAlmostEqual(got, want, places=12)

    def test_straight_and_direction(self):
        v = values(src("export const s = cont.tip(one, bends: [[0 deg, 0 deg]]);\n"
                       "export const y = cont.tip(one, bends: [[90 deg, 90 deg]]);"))
        self.assertAlmostEqual(v["m.s"][2].n, 0.12, places=12)
        self.assertAlmostEqual(v["m.y"][1].n, 2 * 0.12 / math.pi, places=12)  # bending toward +y
        self.assertAlmostEqual(v["m.y"][0].n, 0.0, places=12)

    def test_tendon_lengths_sum_to_zero(self):
        v = values(src("export const l = cont.tendons(trunk, bends: [[60 deg, 20 deg], [30 deg, 150 deg]]);"))
        dl = [x.n for x in v["m.l"]]
        self.assertAlmostEqual(sum(dl[:3]), 0.0, places=12)
        self.assertAlmostEqual(sum(dl[3:]), 0.0, places=12)
        self.assertAlmostEqual(dl[0], -0.008 * math.radians(60) * math.cos(math.radians(20)), places=12)

    def test_ik_round_trip(self):
        random.seed(11)
        rob = values(src("export const z = 1;"))["m.trunk"]
        from daponte.std_continuum import solve_ik

        for _ in range(8):
            bends = [[random.uniform(0.2, 1.0), random.uniform(-3, 3)] for _ in range(2)]
            target = rob.tip(bends)
            got, err = solve_ik(rob, target)
            self.assertLess(err, 1e-6)
            self.assertLess(math.dist(rob.tip(got), target), 1e-6)
        v = values(src("export const k = cont.ik(trunk, target: [60 mm, 30 mm, 200 mm]);\n"
                       "export const far = cont.ik(trunk, target: [0 mm, 0 mm, 400 mm]);"))
        self.assertTrue(v["m.k"].daponte_member("reached"))
        self.assertFalse(v["m.far"].daponte_member("reached"))  # longer than the robot


class Statics(unittest.TestCase):
    def test_one_tendon_in_line(self):
        # bending toward 0 deg is the first tendon's own direction: it alone pulls, E I theta / (L d)
        v = values(src("export const c = cont.tension_check(one, bends: [[40 deg, 0 deg]], max_tension: 100 N);"))
        want = 70e9 * math.pi * 0.001 ** 4 / 4 * math.radians(40) / 0.12 / 0.008
        self.assertIn(f"{want:.3g}, 0, 0 N", v["m.c"].message)
        self.assertEqual(v["m.c"].status, "pass")

    def test_two_tendons_share(self):
        from daponte.std_continuum import SegmentVal, tensions_for

        seg = SegmentVal(0.12, 0.001, 70e9, 0.02, 0.008, 3)
        M = (0.0, 0.05)  # about +y: bending toward +x... rotated to 60 deg: between tendons 0 and 1
        ang = math.radians(60) - math.pi / 2
        t = tensions_for(seg, (0.05 * math.cos(ang + math.pi / 2), 0.05 * math.sin(ang + math.pi / 2)))
        psis = seg.tendon_angles()
        mx = sum(seg.d * ti * -math.sin(p) for ti, p in zip(t, psis))
        my = sum(seg.d * ti * math.cos(p) for ti, p in zip(t, psis))
        self.assertAlmostEqual(math.hypot(mx, my), 0.05, places=12)
        self.assertTrue(all(x >= 0 for x in t))

    def test_load_and_limits(self):
        v = values(src("export const ok = cont.tension_check(trunk, bends: [[40 deg, 0 deg], [20 deg, 0 deg]], "
                       "load: [0 N, 0 N, -2 N], max_tension: 60 N);\n"
                       "export const weak = cont.tension_check(trunk, bends: [[40 deg, 0 deg], [20 deg, 0 deg]], "
                       "load: [0 N, 0 N, -20 N], max_tension: 60 N);"))
        self.assertEqual((v["m.ok"].status, v["m.weak"].status), ("pass", "fail"))
        self.assertIn("CONTINUUM_LIMIT", codes(src("export const t = cont.tip(one, bends: [[200 deg, 0 deg]]);")))
        self.assertIn("CONTINUUM_INVALID", codes(src("export const t = cont.tip(trunk, bends: [[20 deg, 0 deg]]);")))


class Snakes(unittest.TestCase):
    def test_serpenoid(self):
        v = values(src("export const ok = cont.serpenoid(joints: 12, amplitude: 40 deg, phase: 50 deg, frequency: 0.5 Hz, "
                       "limit: 60 deg, max_speed: 180 [deg/s]);\n"
                       "export const fast = cont.serpenoid(joints: 12, amplitude: 40 deg, phase: 50 deg, frequency: 2 Hz, "
                       "limit: 60 deg, max_speed: 180 [deg/s]);"))
        self.assertEqual((v["m.ok"].status, v["m.fast"].status), ("pass", "fail"))
        self.assertIn(f"{math.degrees(2 * math.pi * 0.5 * math.radians(40)):.4g} deg/s", v["m.ok"].message)
        self.assertIn("1.7 waves", v["m.ok"].message)


if __name__ == "__main__":
    unittest.main()
