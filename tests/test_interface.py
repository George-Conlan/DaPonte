"""@interface (roadmap item 71; spec 13.4): operations declared without bodies, modules that say which
interfaces they implement, structural checking of names, parameter names and types, and nested
interfaces as optional capabilities."""

import unittest

from helpers import check_text, evaluate, values, wrap

API = """@interface module joint_api {
    /// A position-controlled joint.
    export record Feedback { position: Angle; age: Time; }
    export fn submit_target(target: Angle) -> Bool;
    export fn feedback() -> Feedback;
    /// helper functions with bodies are ordinary functions of the interface module
    export fn fresh(f: Feedback, limit: Time) -> Bool = f.age <= limit;
    /// an optional capability: implementing it also requires the base operations
    export @interface module torque_sensing {
        export fn torque() -> Torque;
    }
}
"""

GOOD = """@library(implements: joint_api) module sim_joint {
    export fn submit_target(target: Angle) -> Bool = target <= 90 deg;
    export fn feedback() -> joint_api.Feedback = joint_api.Feedback(position: 10 deg, age: 2 ms);
}
"""


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Interfaces(unittest.TestCase):
    def test_a_matching_implementation_checks_and_runs(self):
        v = values(wrap(API + GOOD + """module use {
    export const ok = sim_joint.submit_target(target: 45 deg);
    export const fresh = joint_api.fresh(sim_joint.feedback(), limit: 5 ms);
}"""))
        self.assertTrue(v["use.ok"])
        self.assertTrue(v["use.fresh"])

    def test_missing_operation(self):
        src = wrap(API + GOOD.replace("    export fn feedback() -> joint_api.Feedback = "
                                      "joint_api.Feedback(position: 10 deg, age: 2 ms);\n", ""))
        r = check_text(src)
        self.assertEqual(r.diags.codes(), ["INTERFACE_MEMBER_MISSING"])
        text = "\n".join(d.render() for d in r.diags)
        self.assertIn("does not provide feedback", text)
        self.assertIn("required: fn feedback() -> Feedback", text)

    def test_unexported_operation_does_not_count(self):
        r = check_text(wrap(API + GOOD.replace("export fn feedback", "fn feedback")))
        self.assertEqual(r.diags.codes(), ["INTERFACE_MEMBER_MISSING"])
        self.assertIn("exists but is not exported", "\n".join(d.render() for d in r.diags))

    def test_signature_mismatches(self):
        self.assertEqual(check_text(wrap(API + GOOD.replace("submit_target(target: Angle)", "submit_target(target: Length)")
                                         .replace("target <= 90 deg", "target <= 90 mm"))).diags.codes(),
                         ["INTERFACE_SIGNATURE_MISMATCH"])
        self.assertEqual(check_text(wrap(API + GOOD.replace("submit_target(target: Angle)", "submit_target(goal: Angle)")
                                         .replace("target <= 90 deg", "goal <= 90 deg"))).diags.codes(),
                         ["INTERFACE_SIGNATURE_MISMATCH"])
        self.assertEqual(check_text(wrap(API + GOOD.replace("-> Bool = target <= 90 deg", "-> Int = 1"))).diags.codes(),
                         ["INTERFACE_SIGNATURE_MISMATCH"])

    def test_optional_capability_requires_its_own_and_the_base_operations(self):
        cap = GOOD.replace("implements: joint_api", "implements: [joint_api, joint_api.torque_sensing]")
        self.assertEqual(check_text(wrap(API + cap)).diags.codes(), ["INTERFACE_MEMBER_MISSING"])
        values(wrap(API + cap.replace("module sim_joint {", "module sim_joint {\n    export fn torque() -> Torque = 0.2 [N*m];")))
        only_cap = GOOD.replace("implements: joint_api", "implements: joint_api.torque_sensing") \
                       .replace("export fn feedback", "fn feedback")
        only_cap = only_cap.replace("module sim_joint {", "module sim_joint {\n    export fn torque() -> Torque = 0.2 [N*m];")
        self.assertEqual(check_text(wrap(API + only_cap)).diags.codes(), ["INTERFACE_MEMBER_MISSING"])

    def test_interface_operations_cannot_be_called(self):
        self.assertEqual(check_text(wrap(API + "module use { const t = joint_api.submit_target(target: 1 deg); }"))
                         .diags.codes(), ["INTERFACE_OPERATION_CALLED"])

    def test_bodies_are_required_elsewhere(self):
        self.assertEqual(check_text(wrap("module m { fn f(x: Length) -> Length; }")).diags.codes(),
                         ["FUNCTION_BODY_MISSING"])

    def test_implements_must_name_an_interface(self):
        self.assertEqual(check_text(wrap("module plain { }\n@library(implements: plain) module m { }")).diags.codes(),
                         ["INTERFACE_NOT_AN_INTERFACE"])


if __name__ == "__main__":
    unittest.main()
