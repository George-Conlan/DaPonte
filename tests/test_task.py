"""@task with std.task (roadmap item 52; spec 4.1): sequences with required failure transitions,
retries, recovery steps, timeouts and checks, simulated deterministically."""

import unittest

from helpers import check_text, evaluate, values, wrap


def model(task_body: str) -> str:
    return wrap(f"""frame base;
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -170 deg, upper: 170 deg),
        mech.revolute("elbow", axis: "z", offset: [200 mm, 0 mm, 0 mm], lower: -160 deg, upper: 160 deg)
    ], tool: [150 mm, 0 mm, 0 mm]);
    const lifter = mech.chain(base: base, joints: [
        mech.revolute("lift", axis: "y", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg,
                      mass: 0.3 kg, com: [100 mm, 0 mm, 0 mm])
    ], tool: [150 mm, 0 mm, 0 mm]);
    export const unsure = mech.torque_check(lifter, [0 deg]);  // no motor model: unknown
}}
@motion module mo {{
    import std.motion as motion;
    export const to_cup = motion.joint_path(m.arm, start: [0 deg, 0 deg], goal: [40 deg, 30 deg], duration: 2 s);
    export const to_home = motion.joint_path(m.arm, start: [40 deg, 30 deg], goal: [0 deg, 0 deg], duration: 1.5 s);
    export const clear = motion.collision_check(to_cup);
}}
@task module job {{
    import std.task as task;
    const home = task.step("home", path: mo.to_home, on_fail: "abort");
    const reach = task.step("reach", path: mo.to_cup, check: mo.clear, timeout: 3 s, on_fail: home);
    const grip = task.step("grip", wait: 0.5 s, on_fail: "retry", retries: 2);
    export const pick = task.sequence("pick", [reach, grip]);
    {task_body}
}}""")


def run(body: str):
    v = values(model(body))
    return v["job.r"]


class Tasks(unittest.TestCase):
    def test_everything_works(self):
        r = run("export const r = task.simulate(pick);")
        self.assertEqual(r.outcome, "completed")
        self.assertAlmostEqual(r.duration.n, 2.5)
        self.assertEqual(r.steps_done.n, 2)

    def test_retry_recovers_from_one_failure(self):
        r = run("export const r = task.simulate(pick, failing: [\"grip\"]);")
        self.assertEqual(r.outcome, "completed")
        self.assertIn("grip: retry 1 of 2", r.log)
        self.assertAlmostEqual(r.duration.n, 3.0)

    def test_retries_run_out_and_abort(self):
        r = run("export const r = task.simulate(pick, failing: [\"grip\"], fail_times: 3);")
        self.assertEqual(r.outcome, "aborted")
        self.assertIn("grip: abort", r.log)

    def test_failure_runs_the_recovery_step(self):
        r = run("export const r = task.simulate(pick, failing: [\"reach\"]);")
        self.assertEqual(r.outcome, "recovered")
        self.assertIn("reach: recovering with home", r.log)
        self.assertIn("home: done", r.log)
        self.assertAlmostEqual(r.duration.n, 3.5)

    def test_timeout_is_a_failure(self):
        src = model("export const r = task.simulate(pick);").replace("timeout: 3 s", "timeout: 1 s")
        r = values(src)["job.r"]
        self.assertEqual(r.outcome, "recovered")
        self.assertIn("timed out (2 s > 1 s)", r.log)

    def test_an_unknown_check_is_not_a_pass(self):
        src = model("export const r = task.simulate(pick);").replace("check: mo.clear", "check: m.unsure")
        r = values(src)["job.r"]
        self.assertEqual(r.outcome, "recovered")
        self.assertIn("reach: its check is unknown", r.log)

    def test_failure_transition_is_required(self):
        r = check_text(model("const bad = task.step(\"wave\", wait: 1 s);"))
        self.assertEqual(r.diags.codes(), ["TASK_FAILURE_UNHANDLED"])
        self.assertIn('on_fail: "abort"', r.diags.items[0].help)

    def test_retry_needs_a_count(self):
        self.assertEqual(check_text(model("const bad = task.step(\"wave\", on_fail: \"retry\");")).diags.codes(),
                         ["ARGUMENT_MISSING"])
        self.assertEqual(check_text(model("const bad = task.step(\"wave\", on_fail: \"abort\", retries: 2);")).diags.codes(),
                         ["TYPE_MISMATCH"])

    def test_steps_in_a_sequence_are_unique(self):
        r = check_text(model("const twice = task.sequence(\"x\", [grip, grip]);"))
        self.assertEqual(r.diags.codes(), ["DUPLICATE_DECLARATION"])

    def test_task_is_supported(self):
        r = check_text(model("export const r = task.simulate(pick);"))
        self.assertTrue(r.ok, r.diags.codes())


if __name__ == "__main__":
    unittest.main()
