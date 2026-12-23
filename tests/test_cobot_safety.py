"""Collaborative-robot safety (roadmap item 159). Checked against ISO/TS 15066 Annex A's relation: the highest speed
is v = F / sqrt(mu k) with F twice the region's quasi-static force and mu the reduced mass of the body region and
half the robot's moving mass plus its payload; a move's tool speed is the Jacobian times the joint speeds; and a
body board wired to an emergency-stop button stops on it and stays stopped while it is open."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

# ISO/TS 15066 tables A.2 and A.3: quasi-static force (N), spring constant (N/m), effective mass (kg)
REGIONS = {"hand": (140, 75e3, 0.6), "chest": (140, 25e3, 40), "skull": (130, 150e3, 4.4)}


def speed_limit(region, robot_mass, payload):
    f, k, m_h = REGIONS[region]
    return 2 * f / math.sqrt(k / (1 / m_h + 1 / (robot_mass / 2 + payload)))
from daponte.body_firmware import body_project
from test_body import model as body_model

ARM = """frame base;
@mechanics module m {
    import std.mechanics as mech;
    import std.safety as safe;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("yaw", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg)
    ], tool: [500 mm, 0 mm, 0 mm]);
    BODY
}"""


def src(body: str) -> str:
    return wrap(ARM.replace("BODY", body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class PowerAndForce(unittest.TestCase):
    def test_speed_limit_formula(self):
        f, k, m_h = REGIONS["hand"]
        mu = 1 / (1 / m_h + 1 / (12 / 2 + 1))
        self.assertAlmostEqual(speed_limit("hand", 12, 1), 2 * f / math.sqrt(mu * k), places=12)
        v = values(src('export const v = safe.speed_limit(region: "hand", robot_mass: 12 kg, payload: 1 kg);'))
        self.assertAlmostEqual(v["m.v"].n, 2 * f / math.sqrt(mu * k), places=12)

    def test_regions_differ(self):
        # the hand (light, so little of the robot's energy goes into it) takes the most speed of the three; the skull
        # (stiff, and with a low force limit) the least
        hand, chest, skull = (speed_limit(r, 20, 2) for r in ("hand", "chest", "skull"))
        self.assertGreater(hand, chest)
        self.assertGreater(chest, skull)

    def test_contact_and_clamp(self):
        v = values(src('export const slow = safe.contact_check(region: "lower_arm", speed: 0.2 [m/s], robot_mass: 12 kg);\n'
                       'export const fast = safe.contact_check(region: "lower_arm", speed: 2 [m/s], robot_mass: 12 kg);\n'
                       'export const pinch = safe.clamp_check(region: "hand", force: 120 N);\n'
                       'export const crush = safe.clamp_check(region: "face", force: 120 N);'))
        self.assertEqual([v[f"m.{k}"].status for k in ("slow", "fast", "pinch", "crush")],
                         ["pass", "fail", "pass", "fail"])
        self.assertIn("not a certification", v["m.fast"].message)

    def test_move_speed_through_the_jacobian(self):
        # a 500 mm arm swung 90 deg in 2 s on a quintic: peak joint speed 1.875 x 90 deg / 2 s, tool 0.5 m times that
        v = values(src('export const m1 = safe.move_check(arm, poses: [[0 deg], [90 deg]], time: 2 s, region: "hand", '
                       'robot_mass: 8 kg);\n'
                       'export const m2 = safe.move_check(arm, poses: [[0 deg], [90 deg]], time: 0.3 s, region: "chest", '
                       'robot_mass: 8 kg);'))
        peak = 0.5 * 1.875 * (math.pi / 2) / 2
        self.assertIn(f"{peak:.3g} m/s", v["m.m1"].message)
        self.assertEqual((v["m.m1"].status, v["m.m2"].status), ("pass", "fail"))
        self.assertIn("would keep within it", v["m.m2"].message)

    def test_refusals(self):
        # std.safety is Da Ponte source (item 168): its region names are checked when it runs
        self.assertIn("SAFETY_INVALID", codes(src('export const v = safe.speed_limit(region: "elbow", robot_mass: 8 kg);')))
        self.assertIn("SAFETY_INVALID", codes(src('export const v = safe.speed_limit(region: "hand", robot_mass: 0 kg);')))


class EmergencyStop(unittest.TestCase):
    def test_the_button_is_read_first_and_latches(self):
        src_ = body_model().replace('protocol: "feetech_scs")]);', 'protocol: "feetech_scs")], estop: fw.estop(pin: 4));')
        r = check_text(src_)
        ev = evaluate(r)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        fw = {s.qualified: x for s, x in ev.values}["d.body"]
        main = body_project(fw, r.checker)["src/main.cpp"]
        self.assertIn("pinMode(4, INPUT_PULLUP);", main)
        loop = main[main.index("void loop() {"):]
        self.assertLess(loop.index("button_stop()"), loop.index("reader.feed"))  # before anything else in the loop
        self.assertIn("estop = button_stop();", main)  # a torque-off reset cannot clear a button that is still open

    def test_no_button_no_pin(self):
        r = check_text(body_model())
        fw = {s.qualified: x for s, x in evaluate(r).values}["d.body"]
        main = body_project(fw, r.checker)["src/main.cpp"]
        self.assertIn("return false; }  // no emergency-stop button wired", main)

    def test_the_button_needs_a_free_pin(self):
        src_ = body_model().replace('protocol: "feetech_scs")]);', 'protocol: "feetech_scs")], estop: fw.estop(pin: 17));')
        self.assertIn("FIRMWARE_PIN_INVALID", codes(src_))  # GPIO 17 is a bus's TX


if __name__ == "__main__":
    unittest.main()
