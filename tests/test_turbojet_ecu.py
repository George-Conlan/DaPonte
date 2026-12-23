"""The turbojet's engine controller (roadmap item 193c, examples/turbojet_ecu.dp): every bench check passes; each
mistake found while writing it, planted back into a copy, is caught by a check; and the controller compiled to C++
runs the same bench to the same numbers as the Python evaluator."""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "turbojet_ecu.dp"


def run(src: str) -> dict:
    """Every value of the file, by name, and the bench checks' statuses."""
    res = check_text(src, str(EXAMPLE), path=EXAMPLE)
    assert res.ok, "\n\n".join(d.render() for d in res.diags)
    ev = evaluate(res)
    assert ev.ok, "\n\n".join(d.render() for d in res.diags)
    return {s.qualified: v for s, v in ev.values}


def failing(vals: dict) -> list:
    return sorted(k.split(".")[-1] for k, v in vals.items() if k.startswith("checks.") and getattr(v, "status", None) == "fail")


def field(vals: dict, run_name: str, name: str) -> float:
    x = vals[f"bench.{run_name}"].fields[name]
    return float(x.n if hasattr(x, "n") else x)


def checks(vals: dict) -> list:
    return [k for k, v in vals.items() if k.startswith("checks.") and getattr(v, "status", None) in ("pass", "fail")]


SOURCE = EXAMPLE.read_text(encoding="utf-8")

# Each planted mistake (a real one, made and caught while the controller was written), the line it changes, and a
# check that must fail because of it.
PLANTS = (
    ("no deceleration schedule: a chop blows the flame out",
     "fn decel_fuel(n: Scalar) -> MassFlow = design_fuel * 0.35 * n;", "fn decel_fuel(n: Scalar) -> MassFlow = design_fuel * 0.0 * n;",
     "no_blowout"),
    ("no fault latch: the engine restarts after a flameout with the switch still on",
     "if input.run && st.fault == 0 {", "if input.run {", "pump_safe"),
    ("no back-calculation: the governor winds up behind the EGT limiter",
     "else { fuel / design_fuel - kp * err }", "else { st.integral + ki * err * (dt / 1 s) }", "worn_answers"),
    ("no EGT limiter: a worn engine is run hot",
     "return min(asked, st.fuel + design_fuel", "return min(asked, 1.0e9 * design_fuel + st.fuel + design_fuel", "worn_held"),
    ("no rate test for flameout: a pump failure is found late",
     "st.dropping >= 10", "st.dropping >= 100000", "pump_found"),
    ("no overspeed trip",
     "&& n > overspeed {", "&& n > 2.0 * overspeed {", "overspeed_trips"),
    ("no latch on stale sensors: the fuel stays on",
     "const out = shut(state, 5);", "const out = Step(state: state, fuel: state.fuel, starter: false, igniter: false, stale: false);",
     "stale_trips"),
)


class TurbojetEcu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vals = run(SOURCE)

    def test_bench_passes(self):
        self.assertGreaterEqual(len(checks(self.vals)), 16)
        self.assertEqual(failing(self.vals), [])
        # the worn engine is derated by the limiter (slower, cooler than the trip), not tripped
        self.assertLess(field(self.vals, "worn", "peak_n"), 0.9)
        self.assertGreater(field(self.vals, "worn", "peak_run_egt"), 960.0)  # the limiter really was what held it

    def test_planted_mistakes_are_caught(self):
        for why, good, bad, check in PLANTS:
            with self.subTest(why):
                self.assertEqual(SOURCE.count(good), 1, good)
                self.assertIn(check, failing(run(SOURCE.replace(good, bad))))

    @unittest.skipUnless(shutil.which("g++"), "g++ is not installed")
    def test_compiled_controller_runs_the_same_bench(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            subprocess.run(["python", "-m", "daponte", "compile", "--python", str(EXAMPLE), "--out", str(out)], cwd=ROOT,
                           check=True, capture_output=True, env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")})
            fields = ("first_fault", "peak_n", "peak_egt", "peak_run_egt", "idle_at", "full_at", "fault_at", "fuel_used", "down_at")
            runs = ("flight", "pump", "no_light", "abort", "worn")
            lines = "\n".join(f'    std::printf("{r} {f} %.12g\\n", (double)bench__{r}.{f});' for r in runs for f in fields)
            (out / "main.cpp").write_text('#include <cstdio>\n#include "turbojet_ecu.hpp"\nusing namespace daponte_gen;\n'
                                          "int main() {\n" + lines + "\n}\n", encoding="utf-8", newline="\n")
            subprocess.run(["g++", "-std=c++17", "-O1", "-o", str(out / "bench"), str(out / "main.cpp")], cwd=out, check=True)
            got = subprocess.run([str(out / "bench")], cwd=out, check=True, capture_output=True, text=True).stdout
        for line in got.strip().splitlines():
            r, f, x = line.split()
            want = field(self.vals, r, f)
            with self.subTest(run=r, field=f):
                self.assertAlmostEqual(float(x), want, delta=1e-9 * max(1.0, abs(want)))


if __name__ == "__main__":
    unittest.main()
