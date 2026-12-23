"""std.sweep (item 196f): a design's parameters swept over a grid, each case run as a program of its own through
io.run_each, several at a time, and the answers gathered into a table in the order of the cases. The sweep must
give exactly what running each case one at a time in the same program gives (the numbers pass between the
programs written exactly), whatever the number of jobs; a case that fails is a row that says why, and the rest
are kept. Run by `daponte run` and as the program the C++ back end builds, with the same output; the compiler
written in Da Ponte is compared in test_native_check, and the parts that need no program (grid, steps, the table,
best) in tests/fixtures/eval_std/sweep.dp."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate
from test_host_cpp import both

HAVE_GXX = shutil.which("g++") is not None
SRC = Path(__file__).resolve().parents[1] / "src"

# runs a case: `daponte run FILE --python -- ARGS...` (a program's arguments go after --, and the case's first one
# names it as a case, so it cannot be taken for one of daponte's own)
RUNNER = f'''import sys
sys.path.insert(0, {str(SRC)!r})
from daponte.cli import main
sys.exit(main(["run", sys.argv[1], "--python", "--"] + sys.argv[2:]))
'''

# One file, both jobs: with "sweep-case" first it is one case, otherwise the sweep. args: the command that runs a case.
PROGRAM = '''module magnets {
    import std.io as io;
    import std.sweep as sw;

    // one case: a made-up motor's torque and mass from its magnet and slot (in mm); a slot of 0 divides by zero
    fn one(c: sw.Case) -> Array<sw.Answer> {
        const magnet = sw.value(c, "magnet_mm") * 1 mm;
        const slot = sw.value(c, "slot_mm") * 1 mm;
        const torque = 0.8 [N*m/mm] * magnet * (1.0 - exp(-slot / 6 mm)) / (1.0 + 0.1 * (magnet / slot));
        const mass = 7.5 [g/cm^3] * 40 mm * 30 mm * (magnet + 0.2 * slot);
        return [sw.answer("torque_Nm", torque / 1 [N*m]), sw.answer("mass_g", mass / 1 g),
                sw.answer("per_g", (torque / 1 [N*m]) / (mass / 1 g))];
    }

    export fn main(args: Array<Text>) -> Int {
        if sw.is_case(args) {
            io.print("working on " + sw.describe(sw.case_of(args)));   // passed over by the sweep
            io.print(sw.report(one(sw.case_of(args))));
        } else {
            const cases = sw.grid([sw.over("magnet_mm", [2.0, 3.1]), sw.over("slot_mm", sw.steps(8.0, 12.0, count: 3))]);
            const direct = [sw.row(c, one(c)) for c in cases];
            const side_by_side = sw.run(cases, command: args, jobs: 3, limit: 120 s);
            const one_at_a_time = sw.run(cases, command: args, limit: 120 s);
            io.print(sw.table(side_by_side));
            io.print("same as worked out here: " + text(sw.table(side_by_side) == sw.table(direct)));
            io.print("same one at a time: " + text(sw.table(one_at_a_time) == sw.table(direct)));
            var exact = 0;
            for i in 0..len(cases) {
                for name in ["torque_Nm", "mass_g", "per_g"] {
                    if sw.got(side_by_side[i], name) == sw.got(direct[i], name)
                       && sw.got(one_at_a_time[i], name) == sw.got(direct[i], name) { exact = exact + 1; }
                }
            }
            io.print("exact: " + text(exact) + " of " + text(3 * len(cases)));
            io.print("in order: " + text(all([sw.describe(side_by_side[i].case) == sw.describe(cases[i]) for i in 0..len(cases)])));
            io.print(match sw.best(side_by_side, by: "per_g", most: true) { some(r) => "best per gram: " + sw.describe(r.case), none => "none" });
            io.print(match sw.best(side_by_side, by: "mass_g") { some(r) => "lightest: " + sw.describe(r.case), none => "none" });
            const mixed = sw.run(sw.listed(["magnet_mm", "slot_mm"], [[2.0, 10.0], [2.0, 0.0], [3.0, 10.0]]), command: args, jobs: 2);
            io.print(sw.table(mixed));
            io.print(match sw.best(mixed, by: "torque_Nm", most: true) { some(r) => "most torque: " + sw.describe(r.case), none => "none" });
            const missing = sw.run(cases, command: ["no_such_program_daponte"], jobs: 2);
            io.print(text(len([r for r in missing if !r.ok])) + " did not start: " + missing[0].why);
        }
        return 0;
    }
}
'''


@unittest.skipUnless(HAVE_GXX, "needs g++")
class Sweep(unittest.TestCase):
    def test_the_sweep_is_each_case_one_at_a_time(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            runner = Path(d) / "case.py"
            runner.write_text(RUNNER, encoding="utf-8")
            py, native = both(PROGRAM, sys.executable, str(runner), "prog.dp")
        self.assertEqual(py, native)
        self.assertEqual(py[0], 0, py)
        lines = py[1].strip().split("\n")
        self.assertEqual(lines[0].split(), ["magnet_mm", "slot_mm", "torque_Nm", "mass_g", "per_g"])
        self.assertEqual([ln.split()[:2] for ln in lines[1:7]],
                         [["2", "8"], ["2", "10"], ["2", "12"], ["3.1", "8"], ["3.1", "10"], ["3.1", "12"]])
        for want in ("same as worked out here: true", "same one at a time: true", "exact: 18 of 18", "in order: true",
                     "best per gram: magnet_mm 3.1, slot_mm 10", "lightest: magnet_mm 2, slot_mm 8",
                     "most torque: magnet_mm 3, slot_mm 10",
                     "6 did not start: no_such_program_daponte: cannot be started"):
            self.assertIn(want, lines)
        failed = [ln for ln in lines if "did not finish" in ln]
        self.assertEqual(len(failed), 1)
        self.assertIn("exit status 1: error[NUMERIC_DIVISION_BY_ZERO]", failed[0])
        self.assertEqual(failed[0].split()[:2], ["2", "0"])


class Refusals(unittest.TestCase):
    def error(self, body: str) -> str:
        r = check_text("module t {\n    import std.sweep as sw;\n" + body + "\n}")
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        evaluate(r)
        return "\n".join(d.render() for d in r.diags)

    def test_refused(self):
        for body, why in (('export const c = sw.grid([sw.over("a", [1.0]), sw.over("a", [2.0])]);', "each parameter appears once"),
                          ('export const c = sw.over("two words", [1.0]);', "letters, digits"),
                          ('export const c = sw.over("a", []);', "at least one value"),
                          ('export const c = sw.steps(1.0, 2.0, count: 1);', "at least 2"),
                          ('export const c = sw.value(sw.grid([sw.over("a", [1.0])])[0], "b");', "no parameter 'b'"),
                          ('export const c = sw.listed(["a", "b"], [[1.0]]);', "a value for each"),
                          ('export const c = sw.case_of(["a=1"]);', "not a sweep case"),
                          ('export const c = sw.case_of(["sweep-case", "a=x"]);', "name=number"),
                          ('export const c = sw.got(sw.row(sw.grid([sw.over("a", [1.0])])[0], []), "torque");', "gave no 'torque'")):
            with self.subTest(body):
                self.assertIn(why, self.error(body))


if __name__ == "__main__":
    unittest.main()
