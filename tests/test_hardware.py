"""std.hardware (roadmap item 177a): bought parts as solids at their makers' sizes and masses."""

import math
import unittest

from helpers import check_text, evaluate

try:
    import cadquery  # noqa: F401

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False

SRC = '''module t { export @cad module c {
    import std.hardware as hw;
    import std.cad as cad;
    import std.material as mat;
    export const ds3218 = hw.ds3218mg();
    export const mg996r = hw.mg996r();
    export const mg90s = hw.mg90s();
    export const sts = hw.sts3032();
    export const scs = hw.scs0009();
    export const xl430 = hw.xl430_w250();
    export const b608 = hw.bearing_608();
    export const b625 = hw.bearing_625();
    export const pulley = hw.gt2_pulley(20);
    export const belt = hw.gt2_belt(20, 60, 120 mm);
    export const length = hw.belt_length(20, 60, 120 mm);
    export const pd = hw.gt2_pitch_diameter(20);
    export const screw = hw.m3_screw(12 mm);
    export const m6 = hw.m6_screw(20 mm);
    export const flat = hw.m3_flat_screw(10 mm);
    export const nut = hw.m3_nut();
    export const flat_block = cad.translate(cad.box([20 mm, 20 mm, 10 mm]), z: -5 mm);
    export const flat_plate = cad.hole(flat_block, x: 0 mm, y: 0 mm, diameter: 3.4 mm, countersink: 6.72 mm,
                                       name: "csk");
    export const esp = hw.esp32_s3_devkitc_1();
    export const pi5 = hw.raspberry_pi_5();
    export const sg90 = hw.sg90();
    export const pico = hw.raspberry_pi_pico();
    export const uno = hw.arduino_uno_r3();
    export const pca = hw.pca9685_board();
    export const servo_mass = mat.mass(ds3218);
} }'''


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Hardware(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = check_text(SRC)
        assert r.ok, [d.render() for d in r.diags.items]
        cls.v = {s.qualified: v for s, v in evaluate(r).values}

    def size(self, name):
        bb = self.v[name].shape.val().BoundingBox()
        return round(bb.xlen, 2), round(bb.ylen, 2), round(bb.zlen, 2)

    def test_every_part_is_a_valid_solid(self):
        for k in ("ds3218", "mg996r", "mg90s", "sts", "scs", "b608", "b625", "pulley", "belt", "screw", "esp", "pi5",
                  "sg90", "pico", "uno", "pca"):
            self.assertTrue(self.v[f"c.{k}"].shape.val().isValid(), k)

    def test_makers_sizes(self):
        self.assertEqual(self.size("c.b608"), (22.0, 22.0, 7.0))  # ISO 15
        self.assertEqual(self.size("c.b625"), (16.0, 16.0, 5.0))
        x, y, z = self.size("c.ds3218")
        self.assertEqual((x, y), (54.5, 20.0))  # across the flange; the case 20 wide
        self.assertEqual(self.size("c.esp")[:2], (63.74, 25.4))  # the 62.74 mm board, its USB sockets 1 mm proud
        self.assertAlmostEqual(self.v["c.pd"].n * 1000, 40 / math.pi, places=6)

    def test_makers_masses_not_densities(self):
        self.assertAlmostEqual(self.v["c.servo_mass"].n, 0.060, places=6)  # the datasheet's 60 g

    def test_feetech_bus_servos(self):
        for k, height, grams in (("sts", 28.5, 20.0), ("scs", 25.25, 13.2)):
            bb = self.v[f"c.{k}"].shape.val().BoundingBox()
            self.assertAlmostEqual(bb.ylen, 12.1, places=6)  # the case's width
            self.assertAlmostEqual(bb.zmin, -height, places=6)  # the case top at z = 0, its bottom the case's height down
            mat_ = self.v[f"c.{k}"].material
            self.assertAlmostEqual(mat_.density.n * self.v[f"c.{k}"].shape.val().Volume() * 1e-9, grams / 1000, places=6)

    def test_dynamixel_xl430(self):
        p = self.v["c.xl430"]
        bb = p.shape.val().BoundingBox()
        self.assertTrue(p.shape.val().isValid())
        self.assertEqual((round(bb.xlen, 6), round(bb.ylen, 6), round(bb.zmin, 6)), (46.5, 28.5, -34.0))  # the case
        self.assertAlmostEqual(bb.zmax, 5.0, places=6)  # the horn above the case top
        self.assertAlmostEqual(p.material.density.n * p.shape.val().Volume() * 1e-9, 0.0572, places=6)
        # tapped mounts: four each side and four underneath, M2.5, and the horn's four M2
        names = [n for n in p.features if n.split("_")[0] in ("left", "right", "under", "horn")]
        self.assertEqual(len([n for n in names if not n.startswith("horn")]), 12)
        self.assertEqual({p.features[n].thread[0] for n in names if n != "horn_screw"}, {"M2.5", "M2"})
        for n in ("left_1", "right_1"):  # drilled into the sides, square to them
            self.assertAlmostEqual(abs(float(p.features[n].axis[1])), 1.0)

    def test_raspberry_pi_5(self):
        # the board and its holes as Raspberry Pi's drawing gives them: 85 x 56 mm, 2.7 mm on 58 x 49 mm
        f = self.v["c.pi5"].features
        xs = sorted({round(f[f"mount_{i}"].x.n * 1000, 6) for i in (1, 2, 3, 4)})
        ys = sorted({round(f[f"mount_{i}"].y.n * 1000, 6) for i in (1, 2, 3, 4)})
        self.assertEqual(xs[1] - xs[0], 58.0)
        self.assertEqual(ys[1] - ys[0], 49.0)
        self.assertAlmostEqual(f["mount_1"].diameter.n * 1000, 2.7, places=6)
        bb = self.v["c.pi5"].shape.val().BoundingBox()
        self.assertAlmostEqual(bb.ylen, 56.0, places=6)
        self.assertAlmostEqual(bb.xlen, 87.0, places=6)  # 85 mm, the sockets 2 mm proud of the +x edge

    def holes(self, name):
        f = self.v[name].features
        return sorted((round(f[f"mount_{i}"].x.n * 1000, 6), round(f[f"mount_{i}"].y.n * 1000, 6),
                       round(f[f"mount_{i}"].diameter.n * 1000, 6)) for i in (1, 2, 3, 4))

    def mass(self, name):
        return self.v[name].material.density.n * self.v[name].shape.val().Volume() * 1e-9

    def test_raspberry_pi_pico(self):
        # the Pico datasheet: 51 x 21 mm, four 2.1 mm holes on 47 x 11.4 mm
        h = self.holes("c.pico")
        self.assertEqual({(x, y) for x, y, _ in h}, {(-23.5, -5.7), (-23.5, 5.7), (23.5, -5.7), (23.5, 5.7)})
        self.assertEqual({d for *_, d in h}, {2.1})
        bb = self.v["c.pico"].shape.val().BoundingBox()
        self.assertAlmostEqual(bb.ylen, 21.0, places=6)
        self.assertAlmostEqual(bb.xmax, 25.5, places=6)

    def test_arduino_uno(self):
        # Arduino's hole positions, from the corner by the power jack
        h = self.holes("c.uno")
        corner = (-34.3, -26.7)
        got = sorted((round(x - corner[0], 2), round(y - corner[1], 2)) for x, y, _ in h)
        self.assertEqual(got, [(13.97, 2.54), (15.24, 50.8), (66.04, 7.62), (66.04, 35.56)])
        self.assertEqual({d for *_, d in h}, {3.2})
        self.assertAlmostEqual(self.mass("c.uno"), 0.025, places=6)
        bb = self.v["c.uno"].shape.val().BoundingBox()
        self.assertAlmostEqual(bb.xmax, 34.3, places=6)
        self.assertLess(bb.xmin, -34.3)  # the USB socket and jack stand proud of the -x edge

    def test_sg90_and_pca9685(self):
        bb = self.v["c.sg90"].shape.val().BoundingBox()
        self.assertAlmostEqual(bb.ylen, 11.8, places=6)
        self.assertAlmostEqual(self.mass("c.sg90"), 0.009, places=6)
        bb = self.v["c.pca"].shape.val().BoundingBox()
        self.assertAlmostEqual(bb.xlen, 62.5, places=6)
        self.assertAlmostEqual(bb.ylen, 25.4, places=6)
        self.assertAlmostEqual(self.mass("c.pca"), 0.0055, places=6)

    def test_cap_screws(self):
        # ISO 4762: M3 head 5.5 x 3 mm, M6 10 x 6 mm; the shank under the head the length sold
        for name, head, k, d, length in (("c.screw", 5.5, 3, 3, 12), ("c.m6", 10, 6, 6, 20)):
            bb = self.v[name].shape.val().BoundingBox()
            self.assertAlmostEqual(bb.xlen, head, places=6)
            self.assertAlmostEqual(bb.zmax, k, places=6)
            self.assertAlmostEqual(bb.zmin, -length, places=6)
        # the socket: 2.5 mm across flats, 1.3 mm deep (a 2 mm-deep probe finds the floor)
        import cadquery as cq
        s = self.v["c.screw"].shape.val()
        self.assertFalse(s.isInside(cq.Vector(1.2, 0, 2.0)))
        self.assertTrue(s.isInside(cq.Vector(1.2, 0, 1.5)))
        self.assertTrue(s.isInside(cq.Vector(0, 1.3, 2.5)))  # beyond the flats

    def test_flat_screw_fits_its_countersink(self):
        import cadquery as cq
        s = self.v["c.flat"].shape.val()
        bb = s.BoundingBox()
        self.assertAlmostEqual(bb.xlen, 6.72, places=6)
        self.assertAlmostEqual(bb.zmax, 0.0, places=6)  # flush
        self.assertAlmostEqual(bb.zmin, -10.0, places=6)  # sold by overall length
        # in a plate countersunk for it, it fills the countersink exactly: no overlap, no gap round the head
        plate = self.v["c.flat_plate"].shape.val()
        self.assertAlmostEqual(s.intersect(plate).Volume(), 0.0, places=4)
        # what is left between them is the clearance round the shank, below where head and countersink meet
        hole, cone = (6.72 - 3.4) / 2, (6.72 - 3) / 2
        gap = math.pi * 1.7 ** 2 * (10 - hole) - (math.pi * (cone - hole) / 3 * (1.7 ** 2 + 1.7 * 1.5 + 1.5 ** 2)
                                                 + math.pi * 1.5 ** 2 * (10 - cone))
        gap += 2 * math.sqrt(3) * 1.0 ** 2 * 1.1  # and the socket, 2 mm across flats and 1.1 mm deep
        block = self.v["c.flat_block"].shape.val().Volume()
        self.assertAlmostEqual(block - plate.Volume() - s.Volume(), gap, places=3)

    def test_nut(self):
        import cadquery as cq
        bb = self.v["c.nut"].shape.val().BoundingBox()
        self.assertAlmostEqual(bb.zlen, 2.4, places=6)
        self.assertAlmostEqual(bb.ylen, 5.5, places=6)  # across flats
        s = self.v["c.nut"].shape.val()
        self.assertFalse(s.isInside(cq.Vector(3.1, 0, 1.15)))  # the corner chamfered off at the face
        self.assertTrue(s.isInside(cq.Vector(3.1, 0, 0)))  # and whole in the middle
        self.assertFalse(s.isInside(cq.Vector(1.4, 0, 0)))  # the bore

    def test_belt_length(self):
        ra, rb, c = 20 / math.pi, 60 / math.pi, 120.0
        phi = math.asin((rb - ra) / c)
        want = 2 * c * math.cos(phi) + math.pi * (ra + rb) + 2 * phi * (rb - ra)
        self.assertAlmostEqual(self.v["c.length"].n * 1000, want, places=6)

    def test_pulleys_that_touch(self):
        r = check_text(SRC.replace("hw.gt2_belt(20, 60, 120 mm)", "hw.gt2_belt(20, 60, 20 mm)"))
        self.assertTrue(r.ok)
        evaluate(r)
        self.assertIn("CAD_INVALID", r.diags.codes())
        self.assertIn("would touch", " ".join(d.message for d in r.diags.items))

if __name__ == "__main__":
    unittest.main()
