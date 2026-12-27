"""@test modules, std.test / std.analysis and `daponte test` (spec 9.5, 6.8)."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes, wrap

from daponte import testing
from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]


def outcomes(body: str) -> dict[str, tuple[str, str]]:
    r = check_text(wrap("@test module checks {\nimport std.test as t;\n" + body + "\n}"))
    assert r.ok, [d.render() for d in r.diags]
    return {o.name.split(".")[-1]: (o.status, o.message) for o in testing.run(r)}


class Outcomes(unittest.TestCase):
    def test_plain_values(self):
        o = outcomes("const a = t.expect(1 > 0, \"one is positive\");\n"
                     "const b = t.expect(1 < 0, \"one is negative\");\n"
                     "const c = t.near(10.2 mm, 10 mm, within: 0.5 mm);\n"
                     "const d = t.near(11 mm, 10 mm, within: 0.5 mm);\n"
                     "const e = t.at_most(3 N, 5 N);\nconst f = t.at_least(3 N, 5 N);\n"
                     "const g = t.margin(required: 1 [N*m], available: 1.6 [N*m], at_least: 1.5);")
        self.assertEqual({k: v[0] for k, v in o.items()},
                         {"a": "pass", "b": "fail", "c": "pass", "d": "fail", "e": "pass", "f": "fail", "g": "pass"})
        self.assertIn("1 mm from 10 mm; allowed 0.5 mm", o["d"][1])
        self.assertIn("margin 1.6 (needs at least 1.5)", o["g"][1])

    def test_toleranced_bands_can_be_unknown(self):
        o = outcomes('const x = 10 mm ± 1 mm;\n'
                     'const inside = t.at_most(x, 12 mm, method: "worst_case_linear");\n'
                     'const outside = t.at_most(x, 8 mm, method: "worst_case_linear");\n'
                     'const straddle = t.at_most(x, 10.5 mm, method: "worst_case_linear");\n'
                     'const near_band = t.near(x, 10 mm, within: 0.5 mm, method: "worst_case_linear");')
        self.assertEqual(o["inside"][0], "pass")
        self.assertEqual(o["outside"][0], "fail")
        self.assertEqual(o["straddle"][0], "unknown")
        self.assertIn("straddles the limit 10.5 mm", o["straddle"][1])
        self.assertEqual(o["near_band"][0], "unknown")

    def test_methods_differ(self):
        # Two ±1 mm sources: worst case ±2 mm, RSS ±1.41 mm. A 1.8 mm limit separates them.
        o = outcomes('const s = (10 mm ± 1 mm) + (10 mm ± 1 mm);\n'
                     'const worst = t.at_most(s, 21.8 mm, method: "worst_case_linear");\n'
                     'const stat = t.at_most(s, 21.8 mm, method: "rss");\n'
                     'const iv = t.at_most(s, 22 mm, method: "interval");')
        self.assertEqual([o["worst"][0], o["stat"][0], o["iv"][0]], ["unknown", "pass", "pass"])

    def test_inconclusive_evaluation_is_unknown_and_errors_fail(self):
        o = outcomes("fn forever(n: Int) -> Int = forever(n);\n"
                     "const budget = t.expect(forever(1) > 0, \"never decided\");\n"
                     "const zero = t.expect(1 mm / (1 mm - 1 mm) > 0, \"divides by zero\");")
        self.assertEqual(o["budget"][0], "unknown")
        self.assertIn("EVAL_BUDGET_EXCEEDED", o["budget"][1])
        self.assertEqual(o["zero"][0], "fail")
        self.assertIn("NUMERIC_DIVISION_BY_ZERO", o["zero"][1])


class Checking(unittest.TestCase):
    def test_a_toleranced_check_names_its_method(self):
        src = wrap('@test module c {\nimport std.test as t;\nconst x = 10 mm ± 1 mm;\nconst a = t.at_most(x, 12 mm);\n}')
        r = check_text(src)
        self.assertEqual(r.diags.codes(), ["TEST_METHOD_REQUIRED"])
        self.assertIn('method: "worst_case_linear"', r.diags.items[0].help)
        bad = src.replace("t.at_most(x, 12 mm)", 't.at_most(x, 12 mm, method: "average")')
        self.assertEqual(codes(bad), ["TEST_METHOD_INVALID"])

    def test_units_and_limits(self):
        self.assertEqual(codes(wrap('@test module c {\nimport std.test as t;\nconst a = t.near(1 mm, 1 s, within: 1 mm);\n}')),
                         ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap('@test module c {\nimport std.test as t;\n'
                                    'const a = t.at_most(1 mm, 2 mm ± 1 mm, method: "rss");\n}')), ["TOLERANCE_DROPPED"])

    def test_std_test_needs_a_test_module(self):
        self.assertEqual(codes(wrap("import std.test as t;")), ["DOMAIN_CAPABILITY_REQUIRED"])
        self.assertEqual(codes(wrap('@test module c {\nimport std.analysis as a;\n'
                                    'const m = a.margin(required: 1 N, available: 2 N, at_least: 1.5);\n}')), [])


class Command(unittest.TestCase):
    def run_cli(self, *args) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(list(args))
        return rc, out.getvalue()

    def test_example_passes(self):
        rc, text = self.run_cli("test", str(ROOT / "examples/arm_reach_tests.dp"), "-v")
        self.assertEqual(rc, 0, text)
        self.assertIn("4 tests: 4 passed, 0 failed, 0 unknown", text)

    def test_package_folder_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "tests").mkdir()
            (root / "daponte.toml").write_text('[package]\nname = "p"\nversion = "0.1.0"\nentry = "src/lib.dp"\n',
                                             encoding="utf-8")
            (root / "src/lib.dp").write_text("module lib {\n    export const reach = 10 mm ± 1 mm;\n}\n",
                                              encoding="utf-8")
            (root / "tests/reach.dp").write_text(
                'module reach_tests {\n    @test module c {\n        import std.test as t;\n'
                '        import self.lib as lib;\n'
                '        const ok = t.at_most(lib.reach, 20 mm, method: "worst_case_linear");\n'
                '        const unsure = t.at_most(lib.reach, 10.5 mm, method: "worst_case_linear");\n    }\n}\n',
                encoding="utf-8")
            rc, text = self.run_cli("test", str(root))
            self.assertEqual(rc, 1)
            self.assertIn("2 tests: 1 passed, 0 failed, 1 unknown", text)
            self.assertIn("unknown is not a pass", text)
            self.assertNotIn("PASS", text)  # passing tests are listed only with -v


class EveryCheckCounts(unittest.TestCase):
    """A failing check must never vanish: Bools, lists and records of checks are tests too (user report)."""

    SOURCE = ('module m {\n    @test module checks {\n        import std.test as t;\n'
              '        record Pair { clear: TestResult; seen: Bool; size: Length; }\n'
              '        export const ok = 3 < 2;\n'
              '        export const all = [t.expect(1 > 0, "one is positive"), t.expect(2 < 1, "parts overlap")];\n'
              '        export const pair = Pair(clear: t.expect(true, "never shown"), seen: false, size: 2 mm);\n'
              '        export const load = 5 N;\n    }\n}\n')

    def test_bools_lists_and_records_are_tests(self):
        r = check_text(self.SOURCE)
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        got = {o.name.split("checks.")[-1]: (o.status, o.message) for o in testing.run(r)}
        self.assertEqual(got, {"ok": ("fail", "is false"), "all[0]": ("pass", ""), "all[1]": ("fail", "parts overlap"),
                               "pair.clear": ("pass", ""), "pair.seen": ("fail", "is false")})
        self.assertEqual([n.split(".")[-1] for n, _ in testing.not_tests(r)], ["load"])

    def run_cli(self, *args) -> tuple[int, str]:
        return Command.run_cli(self, *args)

    def file(self, tmp: str, text: str) -> str:
        path = Path(tmp) / "t.dp"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_command_fails_on_a_false_bool(self):
        for engine in ([], ["--python"]):
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as tmp:
                rc, text = self.run_cli("test", self.file(tmp, self.SOURCE), "-v", *engine)
                self.assertEqual(rc, 1, text)
                self.assertIn("5 tests: 2 passed, 3 failed, 0 unknown", text)
                self.assertIn("FAIL    checks.all[1]: parts overlap", text)
                self.assertIn("PASS    checks.all[0]\n", text)  # a pass does not print the failure's reason
                self.assertIn("note: not tests, so left out: checks.load (Force)", text)

    def test_a_test_module_with_no_tests_is_an_error(self):
        for engine in ([], ["--python"]):
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as tmp:
                path = self.file(tmp, "module m {\n    @test module checks {\n        export const load = 5 N;\n    }\n}\n")
                rc, text = self.run_cli("test", path, *engine)
                self.assertEqual(rc, 1, text)
                self.assertIn("error: no tests found, though the @test modules of " + path, text)
                self.assertIn("0 tests: 0 passed, 0 failed, 0 unknown", text)


if __name__ == "__main__":
    unittest.main()
