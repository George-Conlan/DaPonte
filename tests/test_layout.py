"""Chip place and route (roadmap item 131): a counter through OpenROAD on the Nangate45 open cell library: routed
with no design-rule violations, timing met after routing at 1 GHz and failing at an impossible clock, and wire that
exists. Needs OpenROAD and the Nangate45 files (in WSL: ~/eda/env and ~/eda/nangate45). std.chip is written in
Da Ponte (item 178i): the core site, routing layers and clock buffer it reads from the LEF and Liberty files are what
OpenROAD is given, so a wrong one fails the run."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src on the path)

from daponte.driver import check_file, evaluate
from daponte.std_tool import found, run

FILES = ("NangateOpenCellLibrary_typical.lib", "NangateOpenCellLibrary.tech.lef", "NangateOpenCellLibrary.macro.mod.lef")
COUNTER = """module counter (input clk, input rst, input en, output reg [7:0] q);
  always @(posedge clk) if (rst) q <= 0; else if (en) q <= q + 1;
endmodule
"""


def fetch_pdk(dst: Path) -> bool:
    """Copy the Nangate45 files from WSL's ~/eda/nangate45 (or a Linux home) into dst."""
    pre = ["wsl", "--"] if sys.platform == "win32" else []
    for f in FILES:
        try:
            r = subprocess.run(pre + ["bash", "-c", f"cat ~/eda/nangate45/{f}"], capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if r.returncode != 0 or not r.stdout:
            return False
        (dst / f).write_bytes(r.stdout)
    return True


def openroad() -> bool:
    ok, r = run("bash", ["-c", "command -v openroad || ls ~/eda/env/bin/openroad 2>/dev/null"], [], {}, [], 60, True)
    return ok and r.output.strip() != ""


OK = all(found(t, True) for t in ("yosys", "iverilog", "vvp", "sta", "verilator")) and openroad()


@unittest.skipUnless(OK, "OpenROAD or the chip tools are not installed")
class Layout(unittest.TestCase):
    def test_counter_placed_and_routed(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            pdk = d / "pdk"
            pdk.mkdir()
            if not fetch_pdk(pdk):
                self.skipTest("the Nangate45 files are not in ~/eda/nangate45")
            (d / "counter.v").write_text(COUNTER, encoding="utf-8")
            src = d / "m.dp"
            lib = f"pdk/{FILES[0]}"
            lefs = f'["pdk/{FILES[1]}", "pdk/{FILES[2]}"]'
            src.write_text(f"""module m {{
    import std.chip as chip;
    export const fast = chip.design(name: "counter", sources: ["counter.v"], top: "counter", period: 1 ns,
                                    library: "{lib}", lefs: {lefs});
    export const routed = chip.layout(fast);
    export const ok = chip.layout_check(routed);
    export const impossible = chip.layout_check(chip.layout(chip.design(name: "counter", sources: ["counter.v"],
        top: "counter", period: 0.05 ns, library: "{lib}", lefs: {lefs})));
}}
""", encoding="utf-8")
            r = check_file(src)
            self.assertTrue(r.ok, [x.render() for x in r.diags])
            ev = evaluate(r)
            self.assertTrue(ev.ok, [x.render() for x in r.diags])
            v = {s.qualified: x for s, x in ev.values}
        lay = v["routed"].fields
        self.assertEqual(lay["violations"].n, 0, v["ok"].message)
        self.assertGreater(lay["wirelength"].n, 50e-6)  # the cells really are wired together
        self.assertTrue(0.1 < lay["utilization"].n < 0.6)
        self.assertEqual(v["ok"].status, "pass", v["ok"].message)
        self.assertEqual(v["impossible"].status, "fail")
        period = lay["design"].fields["period"].n
        self.assertAlmostEqual(lay["slack"].n, period - lay["setup"].n - lay["arrival"].n, places=15)
        self.assertIn("design-rule violations after detailed routing", v["ok"].message)


if __name__ == "__main__":
    unittest.main()
