"""Spur, helical, planetary, cycloidal and strain-wave gears (roadmap item 196e; std.gear, written in Da Ponte). Checked against:

- KHK's gear technical reference worked example (m 3, 12 and 24 teeth, shifts 0.6 and 0.36): working pressure angle
  26.0886 deg, centre distance 56.4999 mm, tip diameters 44.840 and 79.400 mm;
- every quantity worked out again here, independently, in Python: involute function and its inverse (by bisection,
  not Newton), tip thickness, contact ratio, ISO 6336-2 ZH, ZE and Ze, Lewis stress;
- textbook facts: 17 teeth is the least an unshifted 20 deg gear has without undercut (12 at 25 deg), a 20 and 40
  tooth pair's contact ratio about 1.64, steel's ZE 189.8 sqrt(MPa);
- each check made to fail on purpose (undercut, pointed tip, interference, low contact ratio, planets that do not
  assemble, do not fit, or touch), and a good design passing all of them."""

import math
import unittest

from helpers import check_text, evaluate, values

from daponte.evaluator import OptVal


def src(body: str) -> str:
    return "@mechanics module m {\n    import std.gear as gear;\n    " + body.replace("\n", "\n    ") + "\n}\n"


def v(body: str) -> dict:
    return values(src(body))


def codes(body: str) -> list:
    r = check_text(src(body))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def f(record, *names):
    x = record
    for n in names:
        x = x.fields[n]
        x = x.value if isinstance(x, OptVal) else x
    return x.n if hasattr(x, "n") else x


def texts(record, name):
    return [str(getattr(t, "s", t)) for t in f(record, name).items] if hasattr(f(record, name), "items") \
        else [str(t) for t in f(record, name)]


# ------------------------------------------------------------------------------------------ independent working

def inv(a):
    return math.tan(a) - a


def inv_inverse(target):
    lo, hi = 0.0, 1.5
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if inv(mid) < target else (lo, mid)
    return (lo + hi) / 2


def pair(m, z1, z2, x1=0.0, x2=0.0, alpha=20.0, face=10.0, torque=1.0, ka=1.0, e=206000.0, nu=0.3):
    al = math.radians(alpha)
    aw = inv_inverse(inv(al) + 2 * math.tan(al) * (x1 + x2) / (z1 + z2))
    y = (z1 + z2) / 2 * (math.cos(al) / math.cos(aw) - 1)
    a = (z1 + z2) * m / 2 + y * m
    da1 = m * z1 + 2 * (1 + y - x2) * m
    da2 = m * z2 + 2 * (1 + y - x1) * m
    db1, db2 = m * z1 * math.cos(al), m * z2 * math.cos(al)

    def tip_thick(z, x, da, db):
        aa = math.acos(db / da)
        return da * (math.pi / (2 * z) + 2 * x * math.tan(al) / z + inv(al) - inv(aa))

    g1 = math.sqrt((da1 / 2) ** 2 - (db1 / 2) ** 2)
    g2 = math.sqrt((da2 / 2) ** 2 - (db2 / 2) ** 2)
    ea = (g1 + g2 - a * math.sin(aw)) / (math.pi * m * math.cos(al))
    ft = torque * 1000 / (m * z1 / 2)
    zh = math.sqrt(2 * math.cos(aw) / (math.cos(al) ** 2 * math.sin(aw)))
    ze = math.sqrt(1 / (math.pi * 2 * (1 - nu ** 2) / e))
    zeps = math.sqrt((4 - min(ea, 2)) / 3)
    u = z2 / z1
    sh = zh * ze * zeps * math.sqrt(ft * ka / (m * z1 * face) * (u + 1) / u)
    return {"aw": math.degrees(aw), "a": a, "da1": da1, "da2": da2, "s1": tip_thick(z1, x1, da1, db1),
            "s2": tip_thick(z2, x2, da2, db2), "ea": ea, "ft": ft, "sh": sh, "ze": ze}


def helical(mn, z1, z2, beta, x1=0.0, x2=0.0, alpha=20.0, face=10.0, torque=1.0, e=206000.0, nu=0.3):
    """ISO 21771's normal system, worked again: transverse angles, overlap, ISO 6336-2 with Zbeta and the helical Ze."""
    an, b = math.radians(alpha), math.radians(beta)
    at = math.atan(math.tan(an) / math.cos(b))
    mt = mn / math.cos(b)
    aw = inv_inverse(inv(at) + 2 * math.tan(an) * (x1 + x2) / (z1 + z2))
    y = (z1 + z2) / (2 * math.cos(b)) * (math.cos(at) / math.cos(aw) - 1)
    a = (z1 + z2) * mt / 2 + y * mn
    da1, da2 = mt * z1 + 2 * (1 + y - x2) * mn, mt * z2 + 2 * (1 + y - x1) * mn
    db1, db2 = mt * z1 * math.cos(at), mt * z2 * math.cos(at)
    ea = (math.sqrt(da1 ** 2 / 4 - db1 ** 2 / 4) + math.sqrt(da2 ** 2 / 4 - db2 ** 2 / 4) - a * math.sin(aw)) \
        / (math.pi * mt * math.cos(at))
    eb = face * math.sin(b) / (math.pi * mn)
    ft = torque * 1000 / (mt * z1 / 2)
    bb = math.atan(math.tan(b) * math.cos(at))
    zh = math.sqrt(2 * math.cos(bb) * math.cos(aw) / (math.cos(at) ** 2 * math.sin(aw)))
    ze = math.sqrt(1 / (math.pi * 2 * (1 - nu ** 2) / e))
    zeps = math.sqrt(1 / ea) if eb >= 1 else math.sqrt((4 - min(ea, 2)) / 3 * (1 - eb) + eb / ea)
    u = z2 / z1
    sh = zh * ze * zeps * math.sqrt(1 / math.cos(b)) * math.sqrt(ft / (mt * z1 * face) * (u + 1) / u)
    return {"at": math.degrees(at), "aw": math.degrees(aw), "a": a, "y": y, "d1": mt * z1, "db1": db1,
            "da1": da1, "ea": ea, "eb": eb, "ft": ft, "sh": sh}


class KhkExample(unittest.TestCase):
    """KHK, 'Gear technical reference', profile shifted spur gears: m 3, z 12 / 24, x 0.6 / 0.36, 20 deg."""

    @classmethod
    def setUpClass(cls):
        cls.p = v('export const p = gear.pair(m: 3 mm, pinion: 12, wheel: 24, face: 20 mm, torque: 50 [N*m], '
                  'pinion_shift: 0.6, wheel_shift: 0.36);')["p"]
        cls.ref = pair(3, 12, 24, 0.6, 0.36, face=20, torque=50)

    def test_published_figures(self):
        self.assertAlmostEqual(math.degrees(f(self.p, "working_angle")), 26.0886, places=3)
        self.assertAlmostEqual(f(self.p, "center") * 1000, 56.4999, places=3)
        self.assertAlmostEqual(f(self.p, "pinion", "tip") * 1000, 44.840, places=2)
        self.assertAlmostEqual(f(self.p, "wheel", "tip") * 1000, 79.400, places=2)

    def test_worked_again(self):
        self.assertAlmostEqual(f(self.p, "pinion", "tip_thickness") * 1000, self.ref["s1"], places=6)
        self.assertAlmostEqual(f(self.p, "wheel", "tip_thickness") * 1000, self.ref["s2"], places=6)
        self.assertAlmostEqual(f(self.p, "contact_ratio"), self.ref["ea"], places=6)
        self.assertAlmostEqual(f(self.p, "tangential_force"), self.ref["ft"], places=4)
        self.assertAlmostEqual(f(self.p, "contact_stress") / 1e6, self.ref["sh"], places=3)

    def test_shifted_bending_is_not_rated(self):
        self.assertIsNone(self.p.fields["pinion_bending"].value if isinstance(self.p.fields["pinion_bending"], OptVal)
                          else self.p.fields["pinion_bending"])
        self.assertTrue(any("not rated" in n for n in texts(self.p, "notes")))


class Facts(unittest.TestCase):

    def test_steel_elastic_factor(self):
        self.assertAlmostEqual(pair(1, 20, 40)["ze"], 189.8, places=1)

    def test_standard_pair(self):
        q = v('export const q = gear.pair(m: 1 mm, pinion: 20, wheel: 40, face: 10 mm, torque: 5 [N*m]);')["q"]
        ref = pair(1, 20, 40, face=10, torque=5)
        self.assertAlmostEqual(f(q, "contact_ratio"), ref["ea"], places=6)
        self.assertAlmostEqual(f(q, "contact_ratio"), 1.64, delta=0.01)
        self.assertAlmostEqual(f(q, "center") * 1000, 30.0, places=9)
        self.assertAlmostEqual(f(q, "contact_stress") / 1e6, ref["sh"], places=3)
        # Lewis, Shigley Table 14-2: Y(20) = 0.322, Y(40) between 0.384 (38) and 0.397 (43)
        self.assertAlmostEqual(f(q, "pinion_bending") / 1e6, 500 / (10 * 1 * 0.322), places=3)
        y40 = 0.384 + (0.397 - 0.384) * 2 / 5
        self.assertAlmostEqual(f(q, "wheel_bending") / 1e6, 500 / (10 * 1 * y40), places=3)
        self.assertTrue(f(q, "ok"))

    def test_least_teeth_without_undercut(self):
        for z, under in ((16, True), (17, False)):
            g = v(f'export const g = gear.pair(m: 1 mm, pinion: {z}, wheel: 40, face: 10 mm, torque: 1 [N*m]);')["g"]
            self.assertEqual(f(g, "pinion", "undercut"), under, z)
        g = v('export const g = gear.pair(m: 1 mm, pinion: 12, wheel: 40, face: 10 mm, torque: 1 [N*m], '
              'pressure_angle: 25 deg);')["g"]
        self.assertFalse(f(g, "pinion", "undercut"))     # 2 / sin^2(25 deg) = 11.2


class ChecksFail(unittest.TestCase):
    """Each check made to fail, by the design it is meant to catch."""

    def problems(self, body):
        r = v("export const g = " + body)["g"]
        return f(r, "ok"), " | ".join(texts(r, "problems"))

    def test_undercut(self):
        ok, why = self.problems('gear.pair(m: 1 mm, pinion: 12, wheel: 40, face: 10 mm, torque: 1 [N*m]);')
        self.assertFalse(ok)
        self.assertIn("undercut", why)
        self.assertIn("0.298", why)                       # 1 - 12 sin^2(20 deg) / 2

    def test_pointed_tip(self):
        ok, why = self.problems('gear.pair(m: 1 mm, pinion: 12, wheel: 40, face: 10 mm, torque: 1 [N*m], '
                                'pinion_shift: 0.9);')
        self.assertFalse(ok)
        self.assertIn("nearly pointed", why)
        self.assertLess(pair(1, 12, 40, 0.9)["s1"], 0.25)

    def test_low_contact_ratio(self):
        ok, why = self.problems('gear.pair(m: 1 mm, pinion: 14, wheel: 14, face: 10 mm, torque: 1 [N*m], '
                                'pinion_shift: 0.8, wheel_shift: 0.8);')
        self.assertFalse(ok)
        self.assertIn("contact ratio", why)
        self.assertLess(pair(1, 14, 14, 0.8, 0.8)["ea"], 1.2)

    def test_interference(self):
        # a 10 tooth pinion with a large wheel: the wheel's tip runs inside the pinion's base circle
        ok, why = self.problems('gear.pair(m: 1 mm, pinion: 10, wheel: 80, face: 10 mm, torque: 1 [N*m]);')
        self.assertIn("involute interference", why)
        ref = pair(1, 10, 80)
        al = math.radians(20)
        self.assertGreater(math.sqrt((ref["da2"] / 2) ** 2 - (80 * math.cos(al) / 2) ** 2), ref["a"] * math.sin(al))

    def test_good_design_passes(self):
        ok, why = self.problems('gear.pair(m: 1 mm, pinion: 12, wheel: 40, face: 10 mm, torque: 1 [N*m], '
                                'pinion_shift: 0.35);')
        self.assertTrue(ok, why)

    def test_invalid_input(self):
        self.assertIn("GEAR_INVALID", codes('export const g = gear.pair(m: 1 mm, pinion: 4, wheel: 30, face: 8 mm, '
                                            'torque: 1 [N*m]);'))
        self.assertIn("GEAR_INVALID", codes('export const g = gear.pair(m: 1 mm, pinion: 14, wheel: 30, face: 8 mm, '
                                            'torque: 1 [N*m], pressure_angle: 40 deg);'))
        self.assertIn("GEAR_INVALID", codes('export const g = gear.pair(m: 1 mm, pinion: 14, wheel: 30, face: 8 mm, '
                                            'torque: 1 [N*m], pinion_material: "wood");'))


class Planetary(unittest.TestCase):

    def box(self, sun, planet, ring, n, m="1 mm"):
        r = v(f'export const b = gear.planetary(m: {m}, sun: {sun}, planet: {planet}, ring: {ring}, planets: {n}, '
              'face: 10 mm, torque: 3 [N*m]);')["b"]
        return r, " | ".join(texts(r, "problems"))

    def test_good_set(self):
        b, why = self.box(18, 27, 72, 3)
        self.assertTrue(f(b, "ok"), why)
        self.assertAlmostEqual(f(b, "ratio"), 5.0, places=12)
        self.assertAlmostEqual(f(b, "center") * 1000, 22.5, places=9)
        gap = 2 * 22.5 * math.sin(math.pi / 3) - 29
        self.assertAlmostEqual(f(b, "planet_gap") * 1000, gap, places=6)
        # the planet and ring, internal: (g_planet - g_ring + a sin a) / pb
        al = math.radians(20)
        gp = math.sqrt(14.5 ** 2 - (13.5 * math.cos(al)) ** 2)
        gr = math.sqrt(35 ** 2 - (36 * math.cos(al)) ** 2)
        er = (gp - gr + 22.5 * math.sin(al)) / (math.pi * math.cos(al))
        self.assertAlmostEqual(f(b, "ring_contact_ratio"), er, places=9)
        # each planet's sun mesh carries a third of the torque
        self.assertAlmostEqual(f(b, "sun_torque_per_planet"), 1.0, places=12)

    def test_teeth_that_do_not_fit(self):
        b, why = self.box(18, 27, 73, 3)
        self.assertIn("do not fit", why)

    def test_planets_that_do_not_assemble(self):
        b, why = self.box(18, 27, 72, 4)
        self.assertIn("do not assemble", why)

    def test_planets_that_touch(self):
        # 7 planets of 27 teeth around an 18 tooth sun: (18 + 72) / 7 is not whole either, so use 6 planets, 90 / 6
        b, why = self.box(18, 27, 72, 6)
        self.assertIn("tips are", why)
        self.assertLess(2 * 22.5 * math.sin(math.pi / 6) - 29, 0.5)

    def test_ring_too_close_to_planet(self):
        b, why = self.box(20, 30, 38, 2)
        self.assertIn("internal tip interference", why)

    def test_names_the_sun(self):
        b, why = self.box(15, 21, 57, 3, m="0.8 mm")
        self.assertIn("the sun's 15 teeth are undercut", why)



class Helical(unittest.TestCase):
    """KHK's helical example in the normal system (mn 3, 12 and 60 teeth, beta 30 deg, xn 0.09809 and 0: centre
    distance 125 mm), every quantity worked again, and the checks a helical pair adds."""

    @classmethod
    def setUpClass(cls):
        cls.p = v('export const p = gear.pair(m: 3 mm, pinion: 12, wheel: 60, face: 30 mm, torque: 40 [N*m], '
                  'pinion_shift: 0.09809, helix: 30 deg);')["p"]
        cls.ref = helical(3, 12, 60, 30, 0.09809, face=30, torque=40)

    def test_published_figures(self):
        self.assertAlmostEqual(f(self.p, "center") * 1000, 125.000, places=3)
        self.assertAlmostEqual(math.degrees(f(self.p, "pressure_angle")), 22.79588, places=4)
        self.assertAlmostEqual(math.degrees(f(self.p, "working_angle")), 23.1126, places=3)
        self.assertAlmostEqual(f(self.p, "pinion", "pitch") * 1000, 41.569, places=3)
        self.assertAlmostEqual(f(self.p, "pinion", "base") * 1000, 38.322, places=3)

    def test_worked_again(self):
        self.assertAlmostEqual(f(self.p, "pinion", "tip") * 1000, self.ref["da1"], places=6)
        self.assertAlmostEqual(f(self.p, "contact_ratio"), self.ref["ea"], places=6)
        self.assertAlmostEqual(f(self.p, "overlap_ratio"), self.ref["eb"], places=9)
        self.assertAlmostEqual(f(self.p, "overlap_ratio"), 30 * 0.5 / (math.pi * 3), places=9)
        self.assertAlmostEqual(f(self.p, "total_contact_ratio"), self.ref["ea"] + self.ref["eb"], places=6)
        self.assertAlmostEqual(f(self.p, "tangential_force"), self.ref["ft"], places=4)
        self.assertAlmostEqual(f(self.p, "axial_force"), self.ref["ft"] * math.tan(math.radians(30)), places=4)
        self.assertAlmostEqual(f(self.p, "contact_stress") / 1e6, self.ref["sh"], places=3)
        self.assertTrue(any("virtual tooth count" in n for n in texts(self.p, "notes")))

    def test_no_helix_is_the_spur_pair(self):
        a = v('export const a = gear.pair(m: 1 mm, pinion: 20, wheel: 40, face: 10 mm, torque: 5 [N*m]);')["a"]
        b = v('export const b = gear.pair(m: 1 mm, pinion: 20, wheel: 40, face: 10 mm, torque: 5 [N*m], helix: 0 deg);')["b"]
        for name in ("center", "contact_ratio", "contact_stress", "pinion_bending", "wheel_bending"):
            self.assertEqual(f(a, name), f(b, name), name)
        self.assertEqual((f(b, "overlap_ratio"), f(b, "axial_force")), (0, 0))

    def test_low_transverse_contact(self):
        self.assertLess(helical(1, 8, 9, 45)["ea"], 1)
        g = v('export const g = gear.pair(m: 1 mm, pinion: 8, wheel: 9, face: 10 mm, torque: 1 [N*m], '
              'pinion_shift: 0.6, wheel_shift: 0.6, helix: 45 deg);')["g"]
        self.assertTrue(any("transverse contact ratio" in w for w in texts(g, "problems")), texts(g, "problems"))
        ok = v('export const k = gear.pair(m: 1 mm, pinion: 20, wheel: 40, face: 10 mm, torque: 1 [N*m], helix: 20 deg);')["k"]
        self.assertTrue(f(ok, "ok"), texts(ok, "problems"))

    def test_helix_out_of_range(self):
        self.assertIn("GEAR_INVALID", codes('export const g = gear.pair(m: 1 mm, pinion: 20, wheel: 40, face: 10 mm, '
                                            'torque: 1 [N*m], helix: 50 deg);'))

    def test_fewer_teeth_without_undercut(self):
        # the virtual tooth count: at 30 deg an unshifted 14 tooth helical pinion is clear where a spur one is not
        g = v('export const g = gear.pair(m: 1 mm, pinion: 14, wheel: 40, face: 10 mm, torque: 1 [N*m], helix: 30 deg);')["g"]
        self.assertFalse(f(g, "pinion", "undercut"))
        at = math.atan(math.tan(math.radians(20)) / math.cos(math.radians(30)))
        self.assertLess(1 - 14 * math.sin(at) ** 2 / (2 * math.cos(math.radians(30))), 0.02)



class Cycloidal(unittest.TestCase):
    """gear.cycloidal: 21 pins on an 80 mm circle, 6 mm pins, 1.5 mm eccentricity, 20 N m out. The disc's profile
    must touch every pin as the drive turns (the disc's centre on the eccentric, the disc turned back by the
    eccentric's angle over 20); the largest pin force against the closed form 4 T / (K1 z R) and the torque balance;
    the undercut limit against the pin path's curvature worked here; and each check made to fail."""

    SRC = ('export const c = gear.cycloidal(pins: 21, pin_circle: 80 mm, pin: {pin}, eccentricity: {e}, width: 8 mm, '
           'torque: 20 [N*m]);')

    @classmethod
    def setUpClass(cls):
        cls.c = v(cls.SRC.format(pin="6 mm", e="1.5 mm"))["c"]

    def test_every_pin_touches_the_disc_as_it_turns(self):
        pts = [(p[0].n * 1000, p[1].n * 1000) for p in self.c.fields["profile"]]
        self.assertEqual(len(pts), 360 * 20)

        def gap(px, py):  # the least distance from a point to the closed profile
            best = 1e9
            for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                dx, dy = bx - ax, by - ay
                s = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
                best = min(best, math.hypot(ax + s * dx - px, ay + s * dy - py))
            return best

        r, e, n = 40.0, 1.5, 21
        for turn in (0.0, 0.7, 2.0):  # the eccentric's angle, radians
            cx, cy, th = e * math.cos(turn), e * math.sin(turn), -turn / (n - 1)
            for i in range(0, n, 4):
                x, y = r * math.cos(2 * math.pi * i / n) - cx, r * math.sin(2 * math.pi * i / n) - cy
                lx, ly = x * math.cos(th) + y * math.sin(th), -x * math.sin(th) + y * math.cos(th)  # into the disc's frame
                self.assertAlmostEqual(gap(lx, ly), 3.0, delta=0.005, msg=f"pin {i} at {turn} rad")

    def test_the_load(self):
        r, e, n, torque = 40.0, 1.5, 21, 20000.0
        k1 = e * n / r
        arms = [e * (n - 1) * math.sin(2 * math.pi * i / n) / math.sqrt(1 + k1 * k1 - 2 * k1 * math.cos(2 * math.pi * i / n))
                for i in range(n)]
        loaded = [a for a in arms if a > 1e-9]
        fmax = f(self.c, "max_pin_force")
        self.assertAlmostEqual(sum(fmax * a / max(loaded) * a for a in loaded), torque, delta=1e-6 * torque)  # balance
        self.assertAlmostEqual(fmax, 4 * torque / (k1 * (n - 1) * r), delta=0.01 * fmax)  # the closed form
        self.assertEqual(f(self.c, "loaded_pins"), 10)
        self.assertEqual((f(self.c, "ratio"), f(self.c, "lobes")), (20, 20))
        self.assertTrue(f(self.c, "ok"))

    def test_the_contact_stress(self):
        """Hertz line contact at the most loaded pin, worked again from a circle through the profile's own points
        about that pin's contact (the disc convex there when the circle's centre lies beyond the contact, away from
        the pin; here it lies on the pin's side, so the pin sits in a hollow of the profile)."""
        pts = [(p[0].n * 1000, p[1].n * 1000) for p in self.c.fields["profile"]]
        r, e, n, rr = 40.0, 1.5, 21, 3.0
        k1 = e * n / r
        arms = [math.sin(2 * math.pi * i / n) / math.sqrt(1 + k1 * k1 - 2 * k1 * math.cos(2 * math.pi * i / n)) for i in range(n)]
        at = max(range(n), key=lambda i: arms[i])
        px, py = r * math.cos(2 * math.pi * at / n) - e, r * math.sin(2 * math.pi * at / n)
        # the pin centres' path (rr = 0) through this pin at parameter -angle: its centre of curvature, exactly
        ph = -2 * math.pi * at / n
        tx, ty = -r * math.sin(ph) + e * n * math.sin(n * ph), -r * math.cos(ph) + e * n * math.cos(n * ph)
        ddx, ddy = -r * math.cos(ph) + e * n * n * math.cos(n * ph), r * math.sin(ph) - e * n * n * math.sin(n * ph)
        kt = (tx * ddy - ty * ddx) / (tx * tx + ty * ty) ** 1.5
        ln = math.hypot(tx, ty)
        ux, uy = px + (-ty / ln) / kt, py + (tx / ln) / kt
        # the profile is parallel to that path, rr from it, so it has the same centre: its contact point is the
        # profile's point nearest the pin, and its radius is rr more or less than the path's
        k = min(range(len(pts)), key=lambda j: math.hypot(pts[j][0] - px, pts[j][1] - py))
        bx, by = pts[k]
        rho_path = 1 / abs(kt)
        outside = math.hypot(ux - bx, uy - by) > rho_path    # the contact farther from the centre than the pin
        rho = rho_path + rr if outside else rho_path - rr
        convex = not outside                                  # the centre on the disc's side of the contact
        inv_r = 1 / rr + (1 / rho if convex else -1 / rho)
        estar = 1 / (2 * (1 - 0.3 ** 2) / 206000)
        want = math.sqrt(f(self.c, "max_pin_force") * estar * inv_r / (math.pi * 8))
        self.assertAlmostEqual(f(self.c, "contact_stress") / 1e6, want, delta=0.005 * want)

    def test_the_undercut_limit(self):
        r, e, n = 40.0, 1.5, 21
        worst = 0.0
        for k in range(200000):
            a = 2 * math.pi * k / 200000
            tx, ty = -r * math.sin(a) + e * n * math.sin(n * a), -r * math.cos(a) + e * n * math.cos(n * a)
            ddx, ddy = -r * math.cos(a) + e * n * n * math.cos(n * a), r * math.sin(a) - e * n * n * math.sin(n * a)
            worst = min(worst, (tx * ddy - ty * ddx) / (tx * tx + ty * ty) ** 1.5)
        self.assertAlmostEqual(f(self.c, "largest_pin") * 1000, 2 / -worst, delta=0.002)
        fine = v(self.SRC.format(pin="11 mm", e="1.5 mm"))["c"]
        self.assertTrue(f(fine, "ok"), texts(fine, "problems"))
        loops = v(self.SRC.format(pin="11.3 mm", e="1.5 mm"))["c"]
        self.assertTrue(any("loops back" in w for w in texts(loops, "problems")))

    def test_cusps_and_crowded_pins(self):
        cusp = v(self.SRC.format(pin="2 mm", e="2 mm"))["c"]   # 2 x 21 / 40 = 1.05
        self.assertTrue(any("cusps" in w for w in texts(cusp, "problems")))
        crowded = v(self.SRC.format(pin="12.5 mm", e="0.5 mm"))["c"]   # 2 x 40 x sin(pi / 21) = 11.93 mm apart
        self.assertTrue(any("pins overlap" in w for w in texts(crowded, "problems")))


if __name__ == "__main__":
    unittest.main()


class StrainWave(unittest.TestCase):
    """gear.strain_wave: a 200 and 202 tooth drive of module 0.3 mm (about a size-25 harmonic drive), a 0.6 mm wall,
    100 N m. The ratio as a catalogue gives it (100); the ring bending against the curvature of the deformed ring
    worked here from the polar curve itself; the shear against the exact torsion of the annulus; Goodman worked
    again; and each check made to fail."""

    SRC = ("export const s = gear.strain_wave(flex_teeth: {zf}, circular_teeth: {zc}, gear_module: 0.3 mm, "
           "wall: {t}, torque: {tq} [N*m]{more});")

    def run_one(self, zf=200, zc=202, t="0.6 mm", tq=100, more=""):
        return v(self.SRC.format(zf=zf, zc=zc, t=t, tq=tq, more=more))["s"]

    @classmethod
    def setUpClass(cls):
        cls.s = cls.run_one(cls)

    def test_ratio_and_deflection(self):
        self.assertAlmostEqual(f(self.s, "ratio"), 100.0)
        self.assertAlmostEqual(f(self.s, "deflection") * 1000, 0.3, places=9)
        self.assertTrue(f(self.s, "ok"))

    def test_bending_is_the_deformed_rings_curvature(self):
        rm = 0.3 * 200 / 2 - 1.25 * 0.3 - 0.3
        self.assertAlmostEqual(f(self.s, "neutral_radius") * 1000, rm, places=9)
        # the ring bent into an ellipse keeping its length: radial w0 cos 2p and tangential -w0/2 sin 2p; its
        # curvature at p = 0, from the deformed curve's own points, against the round ring's
        w0, h = 0.3 * 1e-3, 1e-4  # a small deflection, so the linear theory the library uses applies; scaled after

        def pt(p):
            w, u = w0 * math.cos(2 * p), -w0 / 2 * math.sin(2 * p)
            return ((rm + w) * math.cos(p) - u * math.sin(p), (rm + w) * math.sin(p) + u * math.cos(p))
        (ax, ay), (bx, by), (cx, cy) = pt(-h), pt(0), pt(h)
        vx, vy = (cx - ax) / (2 * h), (cy - ay) / (2 * h)
        qx, qy = (cx - 2 * bx + ax) / h ** 2, (cy - 2 * by + ay) / h ** 2
        kappa = (vx * qy - vy * qx) / (vx * vx + vy * vy) ** 1.5
        dk = abs(kappa - 1 / rm) * (0.3 / w0)  # per 0.3 mm of deflection
        want = 206000 * 0.6 / 2 * dk
        self.assertAlmostEqual(f(self.s, "bending_stress") / 1e6 / want, 1, delta=2e-3)

    def test_shear_is_the_tubes(self):
        rm, t = 0.3 * 200 / 2 - 1.25 * 0.3 - 0.3, 0.6
        ro, ri = rm + t / 2, rm - t / 2
        exact = 100e3 * ro / (math.pi / 2 * (ro ** 4 - ri ** 4))  # the outside of the annulus
        self.assertAlmostEqual(f(self.s, "shear_stress") / 1e6 / exact, 1, delta=t / rm)

    def test_goodman(self):
        sb, tau = f(self.s, "bending_stress") / 1e6, f(self.s, "shear_stress") / 1e6
        self.assertAlmostEqual(f(self.s, "safety"), 1 / (sb / (0.4 * 1080) + math.sqrt(3) * tau / 1080), places=9)

    def test_each_check_fails_on_its_own(self):
        for kw, why in (({"zc": 203}, "not a multiple"), ({"zf": 40, "zc": 42}, "too far"),
                        ({"t": "4 mm", "tq": 900}, "fails in fatigue")):
            s = self.run_one(**kw)
            self.assertFalse(f(s, "ok"), kw)
            msgs = " ".join(getattr(x, "s", x) for x in s.fields["problems"])
            self.assertIn(why, msgs, kw)
        self.assertIn("GEAR_INVALID", codes("export const s = gear.strain_wave(flex_teeth: 200, circular_teeth: 198, "
                                            "gear_module: 0.3 mm, wall: 0.6 mm, torque: 10 [N*m]);"))
