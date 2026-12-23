"""Collision checks with their method stated (roadmap item 50; spec 9.3, 9.12, B05): self-collision of
link capsules, keep-outs from CAD parts, and pass (bounded) vs pass (sampled)."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad


def model(motion_body: str, cad: str = "") -> str:
    return wrap(f"""frame base;
{cad}
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("a", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg, radius: 10 mm),
        mech.revolute("b", axis: "z", offset: [100 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg, radius: 10 mm),
        mech.revolute("c", axis: "z", offset: [100 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg, radius: 10 mm)
    ], tool: [100 mm, 0 mm, 0 mm]);
}}
@motion module mo {{
    import std.motion as motion;
    {motion_body}
}}""")


def result(motion_body: str, cad: str = ""):
    v = values(model(motion_body, cad))
    return v["mo.r"].status, v["mo.r"].message


class SelfCollision(unittest.TestCase):
    def test_folding_back_hits_the_first_link(self):
        status, msg = result("const p = motion.joint_path(m.arm, start: [0 deg, 0 deg, 0 deg], "
                             "goal: [0 deg, 150 deg, 150 deg], duration: 1 s);\n"
                             "export const r = motion.collision_check(p);")
        self.assertEqual(status, "fail")
        self.assertIn("self-collision at t =", msg)
        self.assertIn(" and c overlap", msg)

    def test_small_move_with_room_is_proven(self):
        status, msg = result("const p = motion.joint_path(m.arm, start: [0 deg, 30 deg, 30 deg], "
                             "goal: [5 deg, 35 deg, 35 deg], duration: 1 s);\n"
                             "export const r = motion.collision_check(p);")
        self.assertEqual(status, "pass")
        self.assertIn("pass (bounded)", msg)

    def test_B05_coarse_sampling_only_claims_what_it_sampled(self):
        status, msg = result("const p = motion.joint_path(m.arm, start: [0 deg, 30 deg, 30 deg], "
                             "goal: [90 deg, 100 deg, 100 deg], duration: 1 s);\n"
                             "export const r = motion.collision_check(p, step: 0.25 s);")
        self.assertEqual(status, "pass")
        self.assertIn("pass (sampled)", msg)
        self.assertIn("5 samples every 250 ms", msg)
        self.assertIn("not a guarantee", msg)

    def test_self_collision_can_be_left_out(self):
        status, _ = result("const p = motion.joint_path(m.arm, start: [0 deg, 0 deg, 0 deg], "
                           "goal: [0 deg, 150 deg, 150 deg], duration: 1 s);\n"
                           "export const r = motion.collision_check(p, self_collision: false);")
        self.assertEqual(status, "pass")


class Zones(unittest.TestCase):
    def test_box_zone_violation_names_body_and_time(self):
        status, msg = result("const wall = motion.keepout(center: point(0 mm, 250 mm, 0 mm, frame: base), "
                             "size: [400 mm, 40 mm, 100 mm]);\n"
                             "const p = motion.joint_path(m.arm, start: [0 deg, 0 deg, 0 deg], "
                             "goal: [90 deg, 0 deg, 0 deg], duration: 1 s);\n"
                             "export const r = motion.collision_check(p, zones: [wall], self_collision: false);")
        self.assertEqual(status, "fail")
        self.assertIn("keep-out zone 'mo.wall' entered at t =", msg)

    @unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
    def test_keepout_from_a_cad_part(self):
        cad = """export @cad module parts {
    import std.cad as cad;
    export const block = cad.translate(cad.box(size: [60 mm, 60 mm, 60 mm]), x: 200 mm, y: 150 mm);
}"""
        status, msg = result("const z = motion.keepout_of(parts.block, frame: base, margin: 5 mm);\n"
                             "const p = motion.joint_path(m.arm, start: [0 deg, 0 deg, 0 deg], "
                             "goal: [60 deg, 0 deg, 0 deg], duration: 1 s);\n"
                             "export const r = motion.collision_check(p, zones: [z], self_collision: false);", cad)
        self.assertEqual(status, "fail")
        self.assertIn("box containing the part", msg)


if __name__ == "__main__":
    unittest.main()
