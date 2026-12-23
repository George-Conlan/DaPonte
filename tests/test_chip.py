"""The chip flow (roadmap item 124; std.chip written in Da Ponte, item 178i): a counter and a small RISC-V core
through Verilator lint, Icarus simulation, Yosys synthesis and OpenSTA timing, with results that agree with each
other and failures that are named. Needs yosys, iverilog, verilator and opensta (in WSL on Windows)."""

import tempfile
import unittest
from pathlib import Path


import helpers  # noqa: F401  (puts src on the path)
from daponte.driver import check_file, evaluate
from daponte.std_tool import found

TOOLS = ("yosys", "iverilog", "vvp", "sta", "verilator")
OK = all(found(t, True) for t in TOOLS)
WHY = "the chip tools are not installed (apt install yosys iverilog verilator opensta, in WSL on Windows)"
ROOT = Path(__file__).resolve().parents[1]

COUNTER = """module counter #(parameter W = 8) (input clk, input rst, input en, output reg [W-1:0] q);
  always @(posedge clk) if (rst) q <= 0; else if (en) q <= q + 1;
endmodule
"""
BAD_TB = """module tb; reg clk = 0, rst = 1, en = 0; wire [7:0] q;
  counter dut(.clk(clk), .rst(rst), .en(en), .q(q)); always #5 clk = ~clk;
  initial begin @(negedge clk); rst = 0; en = 1; repeat (10) @(negedge clk);
    if (q == 11) $display("PASS"); else $display("FAIL q=%0d", q); $finish; end
endmodule
"""


GOOD_TB = """module tb; reg clk = 0, rst = 1, en = 0; wire [7:0] q;
  counter dut(.clk(clk), .rst(rst), .en(en), .q(q)); always #5 clk = ~clk;
  initial begin @(negedge clk); rst = 0; en = 1; repeat (10) @(negedge clk);
    if (q == 10) $display("PASS counter"); else $display("FAIL q=%0d", q); $finish; end
endmodule
"""


def n(q) -> float:
    return q.n


def run_file(folder: Path, body: str) -> dict:
    src = folder / "m.dp"
    src.write_text("module m {\n    import std.chip as chip;\n" + body + "\n}\n", encoding="utf-8")
    r = check_file(src)
    assert r.ok, [d.render() for d in r.diags]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags]
    return {s.qualified: v for s, v in ev.values}


def counts(im) -> dict:
    return {k: int(v.n) for k, v in im.fields["cell_counts"].entries.values()}


@unittest.skipUnless(OK, WHY)
class Flow(unittest.TestCase):
    def test_counter_through_the_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "counter.v").write_text(COUNTER, encoding="utf-8")
            (d / "bad_tb.v").write_text(BAD_TB, encoding="utf-8")
            (d / "good_tb.v").write_text(GOOD_TB, encoding="utf-8")
            v = run_file(d, """    export const c = chip.design(name: "counter", sources: ["counter.v"], top: "counter", period: 1 ns);
    export const lint = chip.lint(c);
    export const wrong = chip.simulate(c, testbench: "bad_tb.v", top: "tb");
    export const right = chip.simulate(c, testbench: "good_tb.v", top: "tb");
    export const fast = chip.implement(c);
    export const tight = chip.implement(chip.design(name: "counter", sources: ["counter.v"], top: "counter",
                                                    period: 0.2 ns));
    export const fast_ok = chip.timing_check(fast);
    export const tight_ok = chip.timing_check(tight);
    export const fast_fmax = fast.fmax;
    export const tight_fmax = tight.fmax;
    export const fast_report = fast.report;""")
        self.assertEqual(v["lint"].status, "pass", v["lint"].message)
        self.assertEqual(v["wrong"].status, "fail")  # the testbench expects 11 after 10 cycles
        self.assertEqual(v["right"].status, "pass", v["right"].message)
        self.assertEqual(v["right"].message, "PASS counter")  # a line ending in "r" is kept whole
        f, t = v["fast"].fields, v["tight"].fields
        self.assertEqual(counts(v["fast"]).get("DFF_X1"), 8)  # one flip-flop per counter bit
        self.assertAlmostEqual(n(f["area"]), n(t["area"]), places=18)  # same netlist: only the clock changed
        # slack and the critical path agree: slack = period - setup - arrival; fmax = 1 / (arrival + setup)
        period = n(f["design"].fields["period"])
        self.assertAlmostEqual(n(f["slack"]), period - n(f["setup"]) - n(f["arrival"]), places=15)
        self.assertAlmostEqual(n(v["fast_fmax"]), n(v["tight_fmax"]), delta=1e-6 * n(v["fast_fmax"]))
        self.assertEqual(v["fast_ok"].status, "pass")
        self.assertEqual(v["tight_ok"].status, "fail")
        self.assertIn("NOT a real process", v["fast_report"])

    def test_riscv_reference(self):
        r = check_file(ROOT / "examples" / "riscv_chip.dp")
        self.assertTrue(r.ok, [d.render() for d in r.diags])
        vals = {s.qualified: x for s, x in evaluate(r).values}
        self.assertEqual(vals["clean"].status, "pass", vals["clean"].message)
        self.assertEqual(vals["runs"].status, "pass", vals["runs"].message)
        self.assertIn("55", vals["runs"].message)
        self.assertEqual(vals["closes"].status, "pass", vals["closes"].message)
        self.assertGreater(counts(vals["built"]).get("DFF_X1", 0), 32 * 31)  # the register file

    def test_missing_source_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "m.dp"
            src.write_text('module m {\n    import std.chip as chip;\n    const c = chip.design(name: "x", '
                           'sources: ["nope.v"], top: "x", period: 1 ns);\n}\n', encoding="utf-8")
            self.assertIn("ASSET_NOT_FOUND", check_file(src).diags.codes())


if __name__ == "__main__":
    unittest.main()
