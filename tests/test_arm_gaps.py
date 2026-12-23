"""Language gaps the arm's mechanics found (roadmap item 134): a function returning a Part keeps its features for its
callers; Motor and Transmission can be named in a signature; a rotational stiffness has a type; self-collision
treats bodies joined through a zero-length segment as neighbours; simulated servos take a stiffness per joint."""

import math
import unittest

from helpers import check_text, codes, values, wrap, needs_cad

from daponte import std_cad
from daponte.std_motion import self_pairs


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class PartFunctions(unittest.TestCase):
    SRC = """export @cad module parts {
    import std.cad as cad;
    import std.material as mat;
    fn link(pitch: Length) -> Part {
        const blank = cad.translate(cad.box(size: [pitch + 30 mm, 30 mm, 8 mm]), x: pitch / 2);
        return cad.hole(cad.hole(blank, x: 0 mm, y: 0 mm, diameter: 8 mm, name: "near"),
                        x: pitch, y: 0 mm, diameter: 8 mm, name: "far");
    }
    export const upper = mat.assign(link(200 mm), mat.named("petg"));
}
@mechanics module m {
    import std.mechanics as mech;
    export const l = mech.link_from(parts.upper, joint: parts.upper.features.near, next: parts.upper.features.FAR);
}"""

    def test_callers_see_the_features_the_body_makes(self):
        v = values(wrap(self.SRC.replace("FAR", "far")))
        self.assertAlmostEqual(v["m.l"].to_next[0].n, 0.200, places=9)

    def test_a_feature_the_body_does_not_make_is_still_an_error(self):
        self.assertIn("FEATURE_REFERENCE_INVALID", codes(wrap(self.SRC.replace("FAR", "middle"))))


class NamedDomainTypes(unittest.TestCase):
    def test_motor_and_transmission_in_a_signature(self):
        src = wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    fn servo(stall: Torque) -> Motor = mech.motor(continuous: stall / 2, peak: stall);
    fn belt(ratio: Scalar) -> Transmission = mech.transmission(ratio: ratio, efficiency: 0.92);
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                      mass: 0.3 kg, com: [100 mm, 0 mm, 0 mm], motor: servo(2 [N*m]), transmission: belt(3))
    ], tool: [200 mm, 0 mm, 0 mm]);
    export const holds = mech.torque_check(arm, [0 deg]);
}""")
        self.assertEqual(values(src)["m.holds"].status, "pass")

    def test_rotational_stiffness(self):
        r = values(wrap("fn k(stall: Torque, ratio: Scalar) -> RotationalStiffness = stall / (3 deg / 1 rad) / 1 rad "
                        "* ratio * ratio;\nexport const kp = k(2 [N*m], 3);"))
        self.assertAlmostEqual(r["kp"].n, 2 / math.radians(3) * 9, places=6)
        self.assertIn("TYPE_UNIT_MISMATCH", codes(wrap("export const bad: RotationalStiffness = 3 mm;")))


class SelfCollisionNeighbours(unittest.TestCase):
    def test_zero_length_segments_do_not_separate_neighbours(self):
        o, a, b = (0.0, 0.0, 0.0), (0.2, 0.0, 0.0), (0.4, 0.0, 0.0)
        segs = [("upper", o, a, 0.01), ("drive", a, a, 0.0), ("fore", a, b, 0.01), ("hand", b, (0.5, 0, 0), 0.01)]
        pairs = self_pairs(segs)
        self.assertNotIn((0, 2), pairs)  # upper and fore meet at the elbow: neighbours
        self.assertIn((0, 3), pairs)     # upper and hand are not

    def test_without_zero_length_segments_nothing_changes(self):
        segs = [(str(k), (k, 0, 0), (k + 1, 0, 0), 0.0) for k in range(4)]
        self.assertEqual(self_pairs(segs), [(0, 2), (0, 3), (1, 3)])


class StiffnessPerJoint(unittest.TestCase):
    def test_mjcf_takes_one_stiffness_per_joint(self):
        src = wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("a", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, mass: 0.1 kg),
        mech.revolute("b", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg, mass: 0.1 kg)
    ], tool: [100 mm, 0 mm, 0 mm]);
}""")
        from daponte.std_sim import mjcf

        xml = mjcf(values(src)["m.arm"], [40.0, 360.0])
        self.assertIn('joint="a" kp="40"', xml)
        self.assertIn('joint="b" kp="360"', xml)

    @needs_cad
    def test_kp_must_be_a_stiffness_or_a_list_of_them(self):
        src = wrap("""frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("a", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, mass: 0.1 kg)
    ], tool: [100 mm, 0 mm, 0 mm]);
}
@sim module s {
    import std.sim as sim;
    export const sag = sim.hold(m.arm, [0 deg], duration: 1 s, kp: KP);
}""")
        self.assertIn("TYPE_MISMATCH", codes(src.replace("KP", "[40 mm]")))
        self.assertNotIn("TYPE_MISMATCH", codes(src.replace("KP", "[40 [N*m/rad]]")))


if __name__ == "__main__":
    unittest.main()
