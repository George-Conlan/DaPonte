"""Mass properties (roadmap item 39; spec 9.2, P03, P07, P10): inertia tensors from CAD and material,
the parallel-axis theorem, validation of supplied tensors, and links built from them.
Skipped without CadQuery."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad
from daponte.std_material import eigen_sym3

A, B, C = 0.100, 0.020, 0.010  # box size, m


def model(density_part: str = "mat.named(\"6061-t6\")", extra: str = "") -> str:
    return wrap(f"""export @cad module parts {{
import std.cad as cad;
import std.material as mat;
export const shape = cad.translate(cad.box(size: [100 mm, 20 mm, 10 mm]), x: 50 mm, y: 10 mm, z: 5 mm);
export const bar = mat.assign(shape, {density_part});
export const p = mat.properties(bar);
export const ic = p.inertia;
export const corner = mat.inertia_at(p, point: [0 mm, 0 mm, 0 mm]);
{extra}
}}
@mechanics module arm {{
import std.mechanics as mech;
export const robot = mech.chain(base: base, joints: [
    mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, link: parts.p)
], tool: [100 mm, 0 mm, 0 mm]);
export const hold = mech.gravity_torques(robot, [0 deg]);
}}""").replace("module t {", "module t {\nframe base;")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Inertia(unittest.TestCase):
    def test_P03_box_about_centre_and_shifted_to_a_corner(self):
        v = values(model())
        m = A * B * C * 2700
        self.assertAlmostEqual(v["parts.p"].mass.n, m, places=9)
        ic, corner = v["parts.ic"].m, v["parts.corner"].m
        # independent closed forms for a solid box
        self.assertAlmostEqual(ic[0][0].n, m / 12 * (B * B + C * C), places=12)
        self.assertAlmostEqual(ic[1][1].n, m / 12 * (A * A + C * C), places=12)
        self.assertAlmostEqual(ic[2][2].n, m / 12 * (A * A + B * B), places=12)
        self.assertAlmostEqual(ic[0][1].n, 0.0, places=15)
        self.assertAlmostEqual(corner[0][0].n, m / 3 * (B * B + C * C), places=12)
        self.assertAlmostEqual(corner[0][1].n, -m * A * B / 4, places=12)
        self.assertAlmostEqual(corner[1][2].n, -m * B * C / 4, places=12)

    def test_inertia_keeps_the_density_band(self):
        v = values(model())
        self.assertTrue(v["parts.ic"].m[0][0].c)

    def test_P07_density_change_updates_mass_and_dynamics_not_shape(self):
        al = values(model())
        steel = values(model("mat.named(\"1018\")"))
        ratio = 7870 / 2700
        self.assertAlmostEqual(steel["parts.p"].mass.n / al["parts.p"].mass.n, ratio, places=6)
        self.assertAlmostEqual(steel["parts.ic"].m[2][2].n / al["parts.ic"].m[2][2].n, ratio, places=6)
        self.assertAlmostEqual(steel["arm.hold"][0].n / al["arm.hold"][0].n, ratio, places=6)
        self.assertEqual(steel["parts.shape"].bbox_mm(), al["parts.shape"].bbox_mm())
        self.assertAlmostEqual(steel["parts.shape"].volume_m3(), al["parts.shape"].volume_m3())

    def test_link_from_mass_properties_reaches_mjcf(self):
        from daponte import std_sim

        if not std_sim.available():
            self.skipTest("MuJoCo is not installed")
        v = values(model())
        xml = std_sim.mjcf(v["arm.robot"])
        self.assertIn('fullinertia="', xml)
        self.assertIn('pos="0.05 0.01 0.005"', xml)

    def test_properties_need_a_material(self):
        self.assertEqual(codes(model("mat.named(\"pla\")").replace("mat.properties(bar)", "mat.properties(shape)")),
                         ["MATERIAL_MISSING"])

    def test_link_and_mass_together_conflict(self):
        src = model().replace("link: parts.p)", "link: parts.p, mass: 1 kg)")
        self.assertEqual(codes(src), ["ARGUMENT_CONFLICT"])


@unittest.skipUnless(std_cad.available(), "@cad needs CadQuery")
class Validation(unittest.TestCase):
    """P10: a supplied inertia that no real body could have is rejected."""

    def tensor(self, args: str) -> list[str]:
        return codes(model(extra=f"export const t = mat.inertia({args});"))

    def test_valid_tensor(self):
        self.assertEqual(self.tensor("ixx: 1 [kg*m^2], iyy: 1 [kg*m^2], izz: 1.5 [kg*m^2]"), [])

    def test_P10_negative_moment(self):
        self.assertEqual(self.tensor("ixx: -1 [kg*m^2], iyy: 1 [kg*m^2], izz: 1 [kg*m^2]"), ["INERTIA_INVALID"])

    def test_P10_triangle_inequality(self):
        self.assertEqual(self.tensor("ixx: 1 [kg*m^2], iyy: 1 [kg*m^2], izz: 3 [kg*m^2]"), ["INERTIA_INVALID"])

    def test_P10_products_too_large(self):
        self.assertEqual(self.tensor("ixx: 1 [kg*m^2], iyy: 1 [kg*m^2], izz: 1 [kg*m^2], ixy: 2 [kg*m^2]"),
                         ["INERTIA_INVALID"])

    def test_wrong_units(self):
        self.assertEqual(self.tensor("ixx: 1 kg, iyy: 1 [kg*m^2], izz: 1 [kg*m^2]"), ["TYPE_UNIT_MISMATCH"])

    def test_eigenvalues(self):
        ev = eigen_sym3([[2, 1, 0], [1, 2, 0], [0, 0, 5]])
        for got, want in zip(ev, [1, 3, 5]):
            self.assertAlmostEqual(got, want)


if __name__ == "__main__":
    unittest.main()
