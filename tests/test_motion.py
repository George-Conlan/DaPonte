"""@motion / std.motion: joint trajectories and keep-out zones (spec 9.3, 9.12; N14)."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

# A two-joint arm in the x-z plane, standing on a 50 mm pedestal; links along +z at zero angles.
ROBOT = """
frame base;
frame other;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute(name: "elbow", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg)
    ], tool: [0 mm, 0 mm, 150 mm]);
}
"""


def motion(body: str) -> str:
    return wrap(ROBOT + "@motion module mv {\nimport std.motion as motion;\n" + body + "\n}")


SWING = ("export const swing = motion.joint_path(m.arm, start: [0 deg, 0 deg], goal: [90 deg, 0 deg], "
         "duration: 2 s, max_speed: 60 [deg/s]);\n")
# The swing sweeps the arm through the +x, +z quadrant; this box sits in its way.
WALL = ("export const wall = motion.keepout(center: point(200 mm, 0 mm, 200 mm, frame: base), "
        "size: [40 mm, 100 mm, 40 mm]);\n")
FAR = ("export const far = motion.keepout(center: point(-300 mm, 0 mm, 200 mm, frame: base), "
       "size: [40 mm, 100 mm, 40 mm]);\n")


def run_errors(src):
    r = check_text(src)
    evaluate(r)
    return r


class Motion(unittest.TestCase):
    def test_tool_at_matches_endpoints(self):
        v = values(motion(SWING + "export const p0 = motion.tool_at(swing, 0 s);\n"
                                  "export const p1 = motion.tool_at(swing, 2 s);"))
        self.assertAlmostEqual(v["mv.p0"].xyz[2].n, 0.05 + 0.2 + 0.15)
        self.assertAlmostEqual(v["mv.p1"].xyz[0].n, 0.35)
        self.assertAlmostEqual(v["mv.p1"].xyz[2].n, 0.05)

    def test_speed_limit(self):
        src = motion("const fast = motion.joint_path(m.arm, start: [0 deg, 0 deg], goal: [90 deg, 0 deg], "
                     "duration: 0.5 s, max_speed: 60 [deg/s]);")
        r = run_errors(src)
        self.assertIn("MOTION_LIMIT", r.diags.codes())
        self.assertIn("1.5 s", r.diags.items[-1].help)

    def test_clear_of_and_clearance(self):
        v = values(motion(SWING + WALL + FAR + "export const hits = motion.clear_of(swing, wall);\n"
                          "export const misses = motion.clear_of(swing, far);\n"
                          "export const gap = motion.min_clearance(swing, far);"))
        self.assertIs(v["mv.hits"], False)
        self.assertIs(v["mv.misses"], True)
        self.assertGreater(v["mv.gap"].n, 0.1)

    # covers: B05 (a sampled check reports its resolution instead of claiming universal clearance)
    def test_N14_verify_reports_time_body_and_angles(self):
        r = run_errors(motion(SWING + WALL + "const checked = motion.verify(swing, zones: [wall]);"))
        self.assertIn("KEEPOUT_VIOLATION", r.diags.codes())
        d = r.diags.items[-1]
        self.assertIn("t = ", d.message)
        self.assertIn("body '", d.message)
        self.assertTrue(any("joint angles" in n for n in d.notes))
        self.assertTrue(any("sampled" in n for n in d.notes))

    def test_verify_passes_and_returns_path(self):
        v = values(motion(SWING + FAR + "export const checked = motion.verify(swing, zones: [far]);"))
        self.assertEqual(v["mv.checked"].duration, 2.0)

    def test_pedestal_must_be_ignored_explicitly(self):
        table = ("export const table = motion.keepout(center: point(0 mm, 0 mm, -50 mm, frame: base), "
                 "size: [1000 mm, 1000 mm, 100 mm], margin: 5 mm{ign});\n"
                 "export const ok = motion.clear_of(swing, table);")
        # The pedestal stands inside the table's 5 mm margin: flagged until the zone says it is mounted there.
        self.assertIs(values(motion(SWING + table.format(ign="")))["mv.ok"], False)
        self.assertIs(values(motion(SWING + table.format(ign=', ignore: ["pedestal"]')))["mv.ok"], True)

    def test_unknown_ignored_body(self):
        src = motion(SWING + 'const z = motion.keepout(center: point(0 mm, 0 mm, -50 mm, frame: base), '
                     'size: [1 m, 1 m, 0.1 m], ignore: ["pedestl"]);\nconst c = motion.clear_of(swing, z);')
        r = check_text(src)
        evaluate(r)
        self.assertIn("MOTION_INVALID", r.diags.codes())
        self.assertIn("pedestal", r.diags.items[-1].help)

    def test_link_thickness_counts(self):
        # Clearance is measured to the link's surface, so 40 mm-radius links get exactly 40 mm closer.
        def wall_clear(radius):
            src = wrap(ROBOT.replace("upper: 150 deg)", f"upper: 150 deg, radius: {radius})")
                       .replace("lower: -120 deg, upper: 120 deg)", f"lower: -120 deg, upper: 120 deg, radius: {radius})")
                       + "@motion module mv {\nimport std.motion as motion;\n" + SWING
                       + "export const wall = motion.keepout(center: point(0 mm, 0 mm, 500 mm, frame: base), "
                         "size: [100 mm, 100 mm, 40 mm]);\nexport const gap = motion.min_clearance(swing, wall);\n}")
            return values(src)["mv.gap"].n
        thin, thick = wall_clear("0 mm"), wall_clear("40 mm")
        self.assertAlmostEqual(thin - thick, 0.040, places=6)

    def test_zone_frame_must_match(self):
        src = motion(SWING + "const z = motion.keepout(center: point(0 mm, 0 mm, 0 mm, frame: other), "
                     "size: [1 mm, 1 mm, 1 mm]);\nconst c = motion.clear_of(swing, z);")
        self.assertEqual(codes(src), ["FRAME_MISMATCH"])

    def test_angle_count_checked(self):
        src = motion("const p = motion.joint_path(m.arm, start: [0 deg], goal: [0 deg, 0 deg], duration: 1 s);")
        self.assertEqual(codes(src), ["JOINT_COUNT_MISMATCH"])

    def test_speed_must_be_angular_velocity(self):
        src = motion("const p = motion.joint_path(m.arm, start: [0 deg, 0 deg], goal: [1 deg, 0 deg], "
                     "duration: 1 s, max_speed: 2 Hz);")
        self.assertEqual(codes(src), ["TYPE_KIND_MISMATCH"])

    def test_std_motion_needs_motion_module(self):
        self.assertEqual(codes(wrap("import std.motion as motion;")), ["DOMAIN_CAPABILITY_REQUIRED"])


if __name__ == "__main__":
    unittest.main()
