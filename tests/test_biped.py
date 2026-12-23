"""Two-legged walking (roadmap item 122a): ZMP preview control on a linear inverted pendulum, flat-foot leg IK,
the ZMP checked inside its support polygon at every sample, and the walk played in MuJoCo."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_biped, std_sim

LEG = """fn leg(name: Text, y: Length) -> Branch = kin.branch(name, mount: [0 mm, y, -40 mm], joints: [
            mech.revolute("hip_yaw", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -30 deg, upper: 30 deg, mass: 30 g),
            mech.revolute("hip_roll", axis: "x", offset: [0 mm, 0 mm, 0 mm], lower: -30 deg, upper: 30 deg, mass: 30 g),
            mech.revolute("hip_pitch", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 60 deg, mass: 80 g,
                          com: [0 mm, 0 mm, -60 mm]),
            mech.revolute("knee", axis: "y", offset: [0 mm, 0 mm, -120 mm], lower: -5 deg, upper: 130 deg, mass: 60 g,
                          com: [0 mm, 0 mm, -60 mm]),
            mech.revolute("ankle_pitch", axis: "y", offset: [0 mm, 0 mm, -120 mm], lower: -70 deg, upper: 70 deg, mass: 20 g),
            mech.revolute("ankle_roll", axis: "x", offset: [0 mm, 0 mm, 0 mm], lower: -30 deg, upper: 30 deg, mass: 40 g,
                          com: [0 mm, 0 mm, -20 mm])],
        tool: [0 mm, 0 mm, -30 mm]);"""


def model(body: str) -> str:
    return wrap(f"""frame body;
export @mechanics module bot {{
    import std.mechanics as mech;
    import std.kinematics as kin;
    {LEG}
    export const robot = kin.tree(base: body, body_mass: 1 kg, body_com: [0 mm, 0 mm, 20 mm],
                                  branches: [leg("left", 50 mm), leg("right", -50 mm)]);
    const bent = [0 deg, 0 deg, -20 deg, 40 deg, -20 deg, 0 deg];
    const stand = [0 deg, 0 deg, -20 deg, 40 deg, -20 deg, 0 deg, 0 deg, 0 deg, -20 deg, 40 deg, -20 deg, 0 deg];
    {body}
}}""")


def walk_call(length: str = "40 mm", foot: str = "[100 mm, 60 mm]") -> str:
    return (f'kin.zmp_walk(robot, stand: stand, feet: ["left", "right"], steps: 4, step_length: {length}, '
            f"step_time: 0.8 s, lift: 20 mm, foot: {foot})")


class Preview(unittest.TestCase):
    def test_zmp_tracks_a_shift_and_the_centre_of_mass_settles(self):
        pref = [0.0] * 200 + [0.05] * 300
        com, zmp = std_biped.track(pref, 0.01, 0.25)
        self.assertAlmostEqual(com[-1], 0.05, places=4)
        self.assertLess(max(abs(z - p) for z, p in zip(zmp[250:], pref[250:])), 1e-3)


class Biped(unittest.TestCase):
    def test_walk_is_planned_and_checked(self):
        v = values(model(f"export const plan = {walk_call()};"))
        p = v["bot.plan"]
        self.assertTrue(p.feasible, p.report())
        self.assertGreater(min(p.margins), 0.005)
        self.assertAlmostEqual(p.distance, 0.12, places=9)  # three steps of 40 mm, then the last closes the stance
        self.assertIn("linear inverted pendulum", p.report())

    def test_small_feet_cannot_hold_the_zmp(self):
        p = values(model(f"export const plan = {walk_call(foot='[20 mm, 12 mm]')};"))["bot.plan"]
        self.assertFalse(p.feasible)
        self.assertTrue(any("ZMP" in x for x in p.problems))

    def test_feet_must_be_two_branches(self):
        self.assertEqual(check_text(model(walk_call().replace('["left", "right"]', '["left"]')
                                          .join(["const plan = ", ";"]))).diags.codes(), ["GAIT_INVALID"])

    @unittest.skipUnless(std_sim.available(), "MuJoCo is not installed")
    def test_it_walks_in_mujoco(self):
        v = values(model(f"export const plan = {walk_call()};\n    export const w = kin.walk(plan, kp: 200 [N*m/rad]);"))
        w = v["bot.w"]
        self.assertFalse(w.fell, w.report())
        self.assertGreater(w.distance, 0.8 * w.expected, w.report())
        self.assertLess(w.max_tilt, 0.1, w.report())


if __name__ == "__main__":
    unittest.main()
