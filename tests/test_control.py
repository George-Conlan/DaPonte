"""@control (roadmap item 75; spec 11.1-11.2): controllers with explicit state and a tick at a declared
rate, the real-time profile on everything the tick reaches, a stated response to stale input, host trial
runs, and a generated C++ controller that steps exactly like the host run."""

import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "joint_controller.dp"
HAVE_CXX = shutil.which("g++")


def ctl(body: str, args: str = "rate: 500 Hz", extra: str = "") -> str:
    return wrap(extra + f"""@control({args}) module c {{
    import std.control as control;
    export record State {{ n: Int; }}
    export record Input {{ x: Scalar; }}
    export record Step {{ state: State; y: Scalar; }}
    export const initial = State(n: 0);
    {body}
}}""")


TICK = "export fn tick(state: State, input: Input) -> Step = Step(state: State(n: state.n + 1), y: input.x * 2);"


class Controllers(unittest.TestCase):
    def test_example_runs_on_the_host(self):
        v = values(EXAMPLE.read_text(encoding="utf-8"))
        steps = v["shoulder.trial"]
        self.assertEqual([s.fields["stale"] for s in steps], [False, False, True, False])
        self.assertAlmostEqual(v["shoulder.final_command"].n, 3 * 0.24 * 3.141592653589793 / 180)

    def test_run_checks_input_types(self):
        v = values(ctl(TICK + " export const t = control.run(inputs: [Input(x: 1), Input(x: 2)]);"))
        self.assertEqual([s.fields["state"].fields["n"].n for s in v["c.t"]], [1, 2])
        self.assertIn("TYPE_MISMATCH", check_text(ctl(TICK + " const t = control.run(inputs: [3 mm]);")).diags.codes())

    def test_tick_shape(self):
        self.assertEqual(check_text(ctl("")).diags.codes(), ["CONTROL_TICK_INVALID"])
        self.assertEqual(check_text(ctl("export fn tick(state: State, input: Input) -> Scalar = input.x;"))
                         .diags.codes(), ["CONTROL_TICK_INVALID"])

    def test_stale_input_needs_a_response(self):
        body = TICK.replace("Input) -> Step", "Input) -> Step").replace("record Input { x: Scalar; }", "")
        src = ctl(body, "rate: 500 Hz, max_input_age: 20 ms")
        self.assertEqual(check_text(src).diags.codes(), ["CONTROL_TICK_INVALID"])  # Input has no age field
        aged = src.replace("export record Input { x: Scalar; }", "export record Input { x: Scalar; age: Time; }")
        self.assertEqual(check_text(aged).diags.codes(), ["CONTROL_STALE_UNHANDLED"])
        ok = aged.replace(TICK, TICK + " export fn on_stale(state: State) -> Step = Step(state: state, y: 0);")
        self.assertEqual(check_text(ok).diags.codes(), [])

    def test_rate_is_a_literal(self):
        self.assertEqual(check_text(ctl(TICK, "rate: r", extra="const r = 500 Hz;\n")).diags.codes(),
                         ["CONTROL_INVALID"])


class RealTimeProfile(unittest.TestCase):
    def test_recursion_is_rejected(self):
        src = ctl("fn f(k: Int) -> Int = if k <= 0 { 0 } else { f(k - 1) };\n"
                  "export fn tick(state: State, input: Input) -> Step = Step(state: State(n: f(state.n)), y: 0);")
        self.assertEqual(check_text(src).diags.codes(), ["CONTROL_RECURSION"])

    def test_loops_need_constant_bounds(self):
        loop = ("fn total(k: Int) -> Int {{ var s = 0; for i in 0..{} {{ s = s + i; }} return s; }}\n"
                "export fn tick(state: State, input: Input) -> Step = Step(state: State(n: total(state.n)), y: 0);")
        self.assertEqual(check_text(ctl(loop.format("k"))).diags.codes(), ["CONTROL_LOOP_UNBOUNDED"])
        self.assertEqual(check_text(ctl("const N = 8;\n" + loop.format("N"))).diags.codes(), [])

    def test_host_operations_are_rejected(self):
        src = ctl("import std.signal as sig;\n"
                  "fn helper(x: Scalar) -> Scalar { const s = sig.source(\"x\", sample: x, rate: 10 Hz); return x; }\n"
                  "export fn tick(state: State, input: Input) -> Step = Step(state: state, y: helper(input.x));")
        r = check_text(src)
        self.assertEqual(r.diags.codes(), ["CONTROL_HOST_CALL"])
        self.assertIn("through helper", "\n".join(d.render() for d in r.diags))

    def test_code_the_device_cannot_run(self):
        src = ctl("fn label(x: Scalar) -> Text = text(x, digits: 2);\n"
                  "fn twice(x: Scalar) -> Scalar { const t = label(x); return x * 2; }\n"
                  "export fn tick(state: State, input: Input) -> Step = Step(state: state, y: twice(input.x));")
        r = check_text(src)
        self.assertEqual(set(r.diags.codes()), {"CONTROL_NOT_COMPILABLE"})  # label returns Text; twice holds one
        text = "\n".join(d.render() for d in r.diags)
        self.assertIn("label cannot run on a device: text(...) writes a number out as words", text)
        self.assertNotIn("tick cannot run", text)  # the cause is reported where it is, not in every caller

    def test_functions_outside_the_tick_are_free(self):
        src = ctl("fn f(k: Int) -> Int = if k <= 0 { 0 } else { f(k - 1) };\nexport const z = f(3);\n" + TICK)
        self.assertEqual(check_text(src).diags.codes(), [])


@unittest.skipUnless(HAVE_CXX, "needs g++")
class GeneratedController(unittest.TestCase):
    def test_cpp_controller_steps_like_the_host_run(self):
        v = values(EXAMPLE.read_text(encoding="utf-8"))
        host = [s.fields["command"].n for s in v["shoulder.trial"]]
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["compile", str(EXAMPLE), "--out", tmp]), 0)
            driver = Path(tmp) / "drive.cpp"
            driver.write_text(
                '#include "joint_controller.hpp"\n#include <stdio.h>\nusing namespace daponte_gen;\n'
                "int main() {\n    shoulder_controller c;\n"
                "    const double target = 10.0 * 3.141592653589793 / 180.0;\n"
                "    const double ages[] = {0.001, 0.001, 0.045, 0.002};\n"
                "    for (double age : ages) { shoulder__Step s = c.step(shoulder__Input{target, age});"
                ' printf("%.17g %d\\n", s.command, (int)s.stale); }\n    return 0;\n}\n', encoding="utf-8")
            exe = Path(tmp) / "drive.exe"
            subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", tmp, str(driver), "-o",
                            str(exe)], check=True, capture_output=True)
            out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout.split("\n")
        rows = [r.split() for r in out if r.strip()]
        self.assertEqual([int(r[1]) for r in rows], [0, 0, 1, 0])
        for (cmd, _), h in zip(rows, host):
            self.assertAlmostEqual(float(cmd), h, places=12)


if __name__ == "__main__":
    unittest.main()
