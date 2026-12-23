"""`choose`, `daponte resolve` and daponte.choices (spec 9.11; N11, N12)."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from helpers import codes, wrap

from daponte.cli import main
from daponte.driver import check_file, evaluate

ARM = """module arm {
    const payload = 0.3 kg;
    const g = 9.81 [m/s^2];
    export const reach_needed = REACH;
    export const upper = 160 mm;
    export const forearm: Length = choose in 150 mm .. 250 mm
        minimizing torque(payload * g * (upper + forearm))
        subject to [upper + forearm >= reach_needed]
        with (method: grid(step: 10 mm));
    export const total = upper + forearm;
    export const servo = choose in [1.5 [N*m], 2.5 [N*m], 3.5 [N*m]]
        minimizing servo
        subject to [servo >= torque(payload * g * total) * 1.5];
}
"""


class Project:
    """A throwaway project directory with arm.dp."""

    def __init__(self, reach: str = "330 mm"):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.file = self.dir / "arm.dp"
        self.write(reach)

    def write(self, reach: str) -> None:
        self.file.write_text(ARM.replace("REACH", reach), encoding="utf-8")

    def run(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main([*args, str(self.file)])
        return rc, out.getvalue()

    def choices(self) -> dict:
        return json.loads((self.dir / "daponte.choices").read_text(encoding="utf-8"))["choices"]

    def close(self) -> None:
        self.tmp.cleanup()


class Resolve(unittest.TestCase):
    def setUp(self):
        self.p = Project()

    def tearDown(self):
        self.p.close()

    def test_unresolved_until_resolved(self):
        r = check_file(self.p.file)
        self.assertEqual(sorted(set(r.diags.codes())), ["CHOICE_UNRESOLVED"])
        self.assertIn("daponte resolve", r.diags.items[0].help)
        rc, text = self.p.run("resolve")
        self.assertEqual(rc, 0, text)
        self.assertIn("forearm = 170 mm", text)  # the shortest forearm that still reaches 330 mm
        self.assertIn("servo = 1.5 N·m", text)  # 0.3 kg * g * 330 mm * 1.5 = 1.457 N·m: the smallest servo is enough
        self.assertIn("does not establish an optimum between its points", text)
        r = check_file(self.p.file)
        self.assertEqual(r.diags.codes(), [])
        v = {s.qualified: x for s, x in evaluate(r).values}
        self.assertAlmostEqual(v["forearm"].n, 0.17)
        self.assertAlmostEqual(v["total"].n, 0.33)

    def test_record_holds_the_evidence(self):
        self.p.run("resolve")
        c = self.p.choices()["forearm"]
        self.assertEqual(c["value"]["display"], "170 mm")
        self.assertEqual(c["settings"], {"method": "grid", "step": "10 mm"})
        self.assertEqual(c["direction"], "minimizing")
        self.assertEqual(c["constraints"], ["upper + forearm >= reach_needed"])
        self.assertEqual(len(c["candidates"]), 11)
        self.assertEqual(sum(1 for x in c["candidates"] if x["feasible"]), 9)
        self.assertIn("reach_needed", c["inputs"])
        self.assertNotIn("forearm", c["inputs"])  # the chosen value is not its own input
        self.assertIsNone(c["seed"])

    def test_N11_changed_input_is_stale_and_source_unchanged(self):
        self.p.run("resolve")
        before = self.p.file.read_text(encoding="utf-8").replace("330 mm", "345 mm")
        self.p.write("345 mm")
        r = check_file(self.p.file)
        self.assertIn("CHOICE_STALE", r.diags.codes())
        stale = next(d for d in r.diags.items if d.code == "CHOICE_STALE")
        self.assertIn("reach_needed", stale.message)
        self.assertEqual(self.p.file.read_text(encoding="utf-8"), before)  # the value is never written back
        rc, _ = self.p.run("resolve")
        self.assertEqual(rc, 0)
        self.assertEqual(check_file(self.p.file).diags.codes(), [])
        self.assertEqual(self.p.choices()["forearm"]["value"]["display"], "190 mm")

    def test_keep_stale_is_exploratory_and_labeled(self):
        self.p.run("resolve")
        self.p.write("340 mm")
        rc, text = self.p.run("resolve", "--keep-stale")
        self.assertIn("exploratory policy", text)
        r = check_file(self.p.file)
        self.assertTrue(r.ok)
        warn = next(d for d in r.diags.items if d.code == "CHOICE_STALE")
        self.assertIn("exploratory", warn.message)
        self.assertEqual(self.p.choices()["forearm"]["value"]["display"], "170 mm")

    def test_N12_no_candidate_meets_the_constraints(self):
        self.p.write("600 mm")
        rc, text = self.p.run("resolve")
        self.assertEqual(rc, 1)
        self.assertIn("CHOICE_INFEASIBLE", text)
        self.assertIn("250 mm: fails upper + forearm >= reach_needed (off by 190 mm)", text)
        self.assertNotIn("forearm", self.p.choices())


class Impact(unittest.TestCase):
    """`daponte impact` follows a change into the `choose` it reaches and re-searches it in memory (spec 16.6, 9.11)."""

    def setUp(self):
        self.p = Project()
        self.assertEqual(self.p.run("resolve")[0], 0)  # forearm 170 mm, servo 1.5 N·m
        self.before = (self.p.dir / "daponte.choices").read_text(encoding="utf-8")

    def tearDown(self):
        self.p.close()

    def impact(self, *args: str) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            main(["impact", str(self.p.file), "reach_needed", *args])
        return out.getvalue()

    def test_choices_depend_on_their_constraints(self):
        text = self.impact()
        affected = text.split("unaffected")[0]
        for name in ("forearm", "total", "servo"):
            self.assertIn(name, affected)

    def test_a_change_re_searches_the_choices_it_reaches(self):
        text = self.impact("--to", "360 mm")
        self.assertRegex(text, r"forearm\s+170 mm → 200 mm")
        self.assertRegex(text, r"servo\s+1\.5 \[N\*m\] → 2\.5 \[N\*m\]")
        self.assertRegex(text, r"total\s+330 mm → 360 mm")
        self.assertIn("run `daponte resolve` to record the new picks", text)
        self.assertEqual((self.p.dir / "daponte.choices").read_text(encoding="utf-8"), self.before)  # not written

    def test_a_pick_that_no_longer_fits_is_reported_and_later_choices_keep_it(self):
        text = self.impact("--to", "600 mm")
        self.assertRegex(text, r"forearm\s+170 mm no longer feasible")
        self.assertIn("250 mm: fails upper + forearm >= reach_needed (off by 190 mm)", text)
        self.assertRegex(text, r"servo\s+1\.5 \[N\*m\] \(still the best\)")  # searched with forearm kept
        self.assertIn("needs more candidates or looser constraints", text)

    def test_json_reports_the_choices(self):
        report = json.loads(self.impact("--to", "360 mm", "--format", "json"))
        self.assertEqual(report["choices"]["forearm"], {"before": "170 mm", "after": "200 mm", "infeasible": None})


class Checking(unittest.TestCase):
    def test_placement(self):
        self.assertEqual(codes(wrap("const a = 1 m + choose in 1 m .. 2 m;")), ["CHOICE_PLACEMENT"])
        self.assertEqual(codes(wrap("fn f() -> Length = choose in 1 m .. 2 m;")), ["CHOICE_PLACEMENT"])

    def test_methods_and_types(self):
        self.assertEqual(codes(wrap("const a = choose in 1 m .. 2 m with (method: grid(step: 1 s));")),
                         ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap("const a = choose in 1 m .. 2 m with (method: random);")),
                         ["CHOICE_METHOD_INVALID"])
        self.assertEqual(codes(wrap("const a = choose in [1 m, 2 m] with (budget: 0);")), ["CHOICE_METHOD_INVALID"])
        self.assertEqual(codes(wrap("const a = choose in [1 m, 2 s];")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("const a = choose in 1 m .. 2 m minimizing true;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("const a = choose in 1 m .. 2 m subject to [a];")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("const a = choose in 1 m .. 2 m minimizing a ± 1 mm;")), ["TOLERANCE_DROPPED"])
        self.assertEqual(codes(wrap("const a = choose in 1 m .. 2 m with (speed: 3);")), ["ARGUMENT_UNKNOWN"])

    def test_self_reference_through_other_constants_is_not_a_cycle(self):
        src = wrap("const a: Length = choose in 1 m .. 2 m minimizing b;\nconst b = a * 2;")
        self.assertEqual(codes(src), ["CHOICE_UNRESOLVED"])

    def test_injected_choices_and_budget(self):
        from daponte import choices as ch
        from daponte.driver import check_text
        r = check_text(wrap("const a = choose in 1 .. 100000 with (method: grid(step: 1), budget: 50);"), resolving=True)
        self.assertTrue(r.ok)
        _, outcomes = ch.resolve(r)
        self.assertEqual(outcomes[0].diagnostic.code, "CHOICE_BUDGET_EXCEEDED")
        r = check_text(wrap("const a = choose in 1 .. 10;\nconst b = a + 1;"), resolving=True)
        recorded, outcomes = ch.resolve(r)
        self.assertTrue(outcomes[0].ok)
        self.assertEqual(recorded["a"]["settings"]["step"], "1 (default: 20 steps)")
        r2 = check_text(wrap("const a = choose in 1 .. 10;\nexport const b = a + 1;"), choices=recorded)
        self.assertEqual(r2.diags.codes(), [])
        self.assertEqual({s.qualified: x for s, x in evaluate(r2).values}["b"].n, 2)


if __name__ == "__main__":
    unittest.main()
