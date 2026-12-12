"""Motors, transmissions and the torque-feasibility check (roadmap item 43; spec 9.4, B06)."""

import unittest

from helpers import check_text, evaluate, values, wrap


def arm(shoulder_extra: str = "", elbow_extra: str = "", body: str = "") -> str:
    return wrap(f"""frame base;
@mechanics module m {{
    import std.mechanics as mech;
    export const servo = mech.motor(continuous: catalog(0.4 [N*m], source: "servo datasheet"),
                                    peak: catalog(1.0 [N*m], source: "servo datasheet"));
    export const gear = mech.transmission(ratio: 3, efficiency: 0.8);
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                      mass: 0.2 kg, com: [100 mm, 0 mm, 0 mm]{shoulder_extra}),
        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                      mass: 0.1 kg, com: [75 mm, 0 mm, 0 mm]{elbow_extra})
    ], tool: [150 mm, 0 mm, 0 mm]);
    export const out = [0 deg, 0 deg];
{body}
}}""")


BOTH = (", motor: servo, transmission: gear", ", motor: servo")


def check(src: str) -> tuple[str, str]:
    v = values(src)
    return v["m.c"].status, v["m.c"].message


class TorqueCheck(unittest.TestCase):
    # Horizontal arm: shoulder holds 0.2 kg at 100 mm + 0.1 kg at 275 mm = 0.4658 N·m; elbow 0.1 kg at 75 mm = 0.0735 N·m.

    def test_passes_with_geared_shoulder(self):
        status, msg = check(arm(*BOTH, body="export const c = mech.torque_check(arm, out);"))
        self.assertEqual(status, "pass", msg)
        self.assertIn("shoulder: needs 0.4658 N·m, has 0.96 N·m (continuous 0.4 N·m × ratio 3 × efficiency 0.8)", msg)
        self.assertIn("assumes a static pose, rigid links", msg)

    def test_fails_without_the_gearbox(self):
        status, msg = check(arm(", motor: servo", ", motor: servo", body="export const c = mech.torque_check(arm, out);"))
        self.assertEqual(status, "fail")
        self.assertIn("✗ shoulder", msg)

    def test_peak_duty_uses_peak_torque(self):
        status, _ = check(arm(", motor: servo", ", motor: servo",
                              body="export const c = mech.torque_check(arm, out, duty: \"peak\");"))
        self.assertEqual(status, "pass")

    def test_B06_missing_motor_model_is_unknown_not_pass(self):
        status, msg = check(arm(BOTH[0], "", body="export const c = mech.torque_check(arm, out);"))
        self.assertEqual(status, "unknown")
        self.assertIn("? elbow: needs 0.07355 N·m but has no motor model (unknown, not a pass)", msg)

    def test_unloaded_joint_without_motor_is_fine(self):
        status, _ = check(arm(BOTH[0], "", body="export const c = mech.torque_check(arm, [0 deg, 0 deg], "
                                               "payload: 0 kg);").replace("mass: 0.1 kg", "mass: 0 kg"))
        self.assertEqual(status, "pass")

    def test_peak_without_a_peak_value_is_unknown(self):
        src = arm(*BOTH, body="export const c = mech.torque_check(arm, out, duty: \"peak\");").replace(
            ",\n                                    peak: catalog(1.0 [N*m], source: \"servo datasheet\")", "")
        status, msg = check(src)
        self.assertEqual(status, "unknown")
        self.assertIn("no peak torque value", msg)

    def test_band_straddling_the_limit_is_unknown(self):
        src = arm(", motor: servo, transmission: mech.transmission(ratio: 1.1645, efficiency: 1)", ", motor: servo",
                  body="export const c = mech.torque_check(arm, out);").replace("mass: 0.2 kg", "mass: 0.2 kg ± 0.02 kg")
        status, _ = check(src)
        self.assertEqual(status, "unknown")

    def test_impossible_values(self):
        r = check_text(arm(body="export const bad = mech.transmission(ratio: 3, efficiency: 1.2);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["ACTUATOR_INVALID"])
        r = check_text(arm(body="export const bad = mech.motor(continuous: 1 [N*m], peak: 0.5 [N*m]);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["ACTUATOR_INVALID"])

    def test_types_are_checked(self):
        self.assertEqual(check_text(arm(body="const b = mech.motor(continuous: 1 J);")).diags.codes(),
                         ["TYPE_KIND_MISMATCH"])
        self.assertEqual(check_text(arm(", motor: gear")).diags.codes(), ["TYPE_MISMATCH"])
        self.assertEqual(check_text(arm(body="const c = mech.torque_check(arm, out, duty: \"burst\");")).diags.codes(),
                         ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
