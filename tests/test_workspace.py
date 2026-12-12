"""Workspace analysis (roadmap item 46; spec 6.8, 9.12): sampled reach and tolerance bands with their
coverage stated, and keep-out reachability that is only 'unreachable' when proven."""

import unittest

from helpers import check_text, evaluate, values, wrap


def model(mech_body: str = "", motion_body: str = "") -> str:
    return wrap(f"""frame base;
frame other;
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),
        mech.revolute("elbow", axis: "z", offset: [200 mm ± 0.1 mm, 0 mm, 0 mm], lower: -150 deg, upper: 150 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
    {mech_body}
}}
@motion module mo {{
    import std.motion as motion;
    {motion_body}
}}""")


def outcome(motion_body: str):
    v = values(model(motion_body=motion_body))
    return v["mo.r"].status, v["mo.r"].message


class Workspace(unittest.TestCase):
    def test_sampled_extents_and_tolerance_band(self):
        v = values(model("export const w = mech.workspace(arm, samples: 400, seed: 7);\n"
                         "export const reach = w.max_reach;\nexport const bound = w.reach_bound;\n"
                         "export const dev = w.worst_deviation;\nexport const cov = w.coverage;"))
        self.assertAlmostEqual(v["m.bound"].n, 0.350, places=9)
        self.assertLessEqual(v["m.reach"].n, 0.350 + 1e-12)
        self.assertGreater(v["m.reach"].n, 0.33)
        self.assertGreater(v["m.dev"].n, 0.00009)  # the ±0.1 mm link shows up as up to ~0.1 mm at the tool
        self.assertLessEqual(v["m.dev"].n, 0.0001 + 1e-12)
        self.assertIn("400 seeded random configurations (seed 7)", v["m.cov"])
        self.assertIn("not exhaustive", v["m.cov"])

    def test_same_seed_same_answer(self):
        a = values(model("export const w = mech.workspace(arm, samples: 50, seed: 3);"))["m.w"]
        b = values(model("export const w = mech.workspace(arm, samples: 50, seed: 3);"))["m.w"]
        self.assertEqual((a.max_reach.n, a.worst_deviation.n), (b.max_reach.n, b.worst_deviation.n))

    def test_budget(self):
        r = check_text(model("export const w = mech.workspace(arm, samples: 0, seed: 1);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["EVAL_BUDGET_EXCEEDED"])

    def test_unknown_member(self):
        self.assertEqual(check_text(model("const w = mech.workspace(arm, samples: 5, seed: 1);\n"
                                          "const x = w.volume;")).diags.codes(), ["MEMBER_UNDEFINED"])


class KeepoutReach(unittest.TestCase):
    def test_far_zone_is_proven_unreachable(self):
        status, msg = outcome("const z = motion.keepout(center: point(0 mm, 0 mm, 500 mm, frame: base), "
                              "size: [50 mm, 50 mm, 50 mm]);\nexport const r = motion.keepout_reach(m.arm, z);")
        self.assertEqual(status, "pass")
        self.assertIn("unreachable (proven)", msg)

    def test_zone_in_reach_is_reachable_with_an_example(self):
        status, msg = outcome("const z = motion.keepout(center: point(250 mm, 0 mm, 0 mm, frame: base), "
                              "size: [80 mm, 80 mm, 20 mm]);\nexport const r = motion.keepout_reach(m.arm, z);")
        self.assertEqual(status, "fail")
        self.assertIn("is reachable: the", msg)
        self.assertIn("shoulder", msg)

    def test_rarely_hit_zone_is_unknown_not_safe(self):
        status, msg = outcome("const z = motion.keepout(center: point(-300 mm, 40 mm, 0 mm, frame: base), "
                              "size: [2 mm, 2 mm, 2 mm]);\n"
                              "export const r = motion.keepout_reach(m.arm, z, samples: 3, seed: 1);")
        self.assertEqual(status, "unknown")
        self.assertIn("not a proof", msg)

    def test_frames_must_agree(self):
        r = check_text(model(motion_body="const z = motion.keepout(center: point(0 mm, 0 mm, 0 mm, frame: other), "
                                         "size: [1 mm, 1 mm, 1 mm]);\nconst r = motion.keepout_reach(m.arm, z);"))
        self.assertEqual(r.diags.codes(), ["FRAME_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
