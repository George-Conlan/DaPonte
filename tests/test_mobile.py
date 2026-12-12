"""Mobile manipulators and shared workspaces (roadmap item 122d): tip-over with base acceleration against a hand
calculation, base placement to bring a target into reach, and two arms' paths checked for contact over time."""

import math
import unittest

from helpers import check_text, values, wrap

ARM = """mech.chain(base: floor, joints: [
        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg, mass: 1 kg,
                      com: [200 mm, 0 mm, 0 mm], radius: 20 mm),
        mech.revolute("elbow", axis: "y", offset: [400 mm, 0 mm, 0 mm], lower: -150 deg, upper: 150 deg, mass: 0.5 kg,
                      com: [150 mm, 0 mm, 0 mm], radius: 20 mm)
    ], tool: [300 mm, 0 mm, 0 mm])"""


def model(body: str) -> str:
    return wrap(f"""frame floor;
export @mechanics module m {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    export const arm = {ARM};
    export const base = kin.drive(kind: "mecanum", wheel_radius: 50 mm, track: 400 mm, wheelbase: 500 mm, mass: 20 kg);
    export const picker = kin.mobile(drive: base, arm: arm, mount: [0 mm, 0 mm, 300 mm], base_com_height: 150 mm);
    {body}
}}""")


class Mobile(unittest.TestCase):
    def test_tip_over_by_hand(self):
        v = values(model("export const light = kin.tip_check(picker, [0 deg, 0 deg], payload: 1 kg, accel: 0 [m/s^2]);\n"
                         "    export const heavy = kin.tip_check(picker, [0 deg, 0 deg], payload: 15 kg, accel: 0 [m/s^2]);\n"
                         "    export const brake = kin.tip_check(picker, [0 deg, 0 deg], payload: 1 kg, accel: 3 [m/s^2]);"))
        # arm straight forward: masses at x = 200, 550, 700 (payload) mm, base at 0; wheels at x = +-250 mm
        cx = (1 * 0.2 + 0.5 * 0.55 + 1 * 0.7) / (20 + 1 + 0.5 + 1)
        self.assertEqual(v["m.light"].status, "pass")
        self.assertIn(f"{(0.25 - cx) * 1000:.3g} mm away", v["m.light"].message)
        self.assertEqual(v["m.heavy"].status, "fail")  # over 10.9 kg at 700 mm puts the centre of mass past the front wheels
        cz = (20 * 0.15 + 2.5 * 0.3) / 22.5
        self.assertEqual(v["m.brake"].status, "pass" if 0.25 - cx - cz * 3 / 9.80665 > 0 else "fail")

    def test_base_drives_until_the_arm_reaches(self):
        v = values(model("export const where = kin.place_base(picker, target: [1.5 m, 0 m, 300 mm]);"))
        r = v["m.where"]
        self.assertTrue(r.ok, r.value)
        self.assertAlmostEqual(r.value.travel, 1.5 - 0.7, delta=0.011)  # arm reach 700 mm, base steps of 10 mm
        far = values(model("export const where = kin.place_base(picker, target: [1.5 m, 0 m, 2 m]);"))["m.where"]
        self.assertFalse(far.ok)


class SharedWorkspace(unittest.TestCase):
    def two(self, gap: str, yaw: str = "180 deg") -> str:
        return model(f"""}}
@motion module work {{
    import std.motion as motion;
    export const reach = motion.joint_path(robot: m.arm, start: [0 deg, 0 deg], goal: [0 deg, 30 deg], duration: 2 s);
    export const check = motion.conflict(paths: [reach, reach],
        placements: [motion.at(x: 0 m), motion.at(x: {gap}, yaw: {yaw})]);""")

    def test_facing_arms_collide_and_spread_arms_do_not(self):
        hit = values(self.two("1 m"))["work.check"]  # each reaches 700 mm toward the other
        self.assertEqual(hit.status, "fail")
        self.assertIn("collide at t = ", hit.message)
        clear = values(self.two("2 m"))["work.check"]
        self.assertEqual(clear.status, "pass", clear.message)
        self.assertIn("pass (bounded)", clear.message)

    def test_inputs(self):
        self.assertEqual(check_text(self.two("1 m").replace("placements: [motion.at(x: 0 m), ", "placements: [3 m, "))
                         .diags.codes(), ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
