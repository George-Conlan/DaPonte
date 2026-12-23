"""L10 (spec 18.1): arithmetic around an eventual runtime failure keeps its defined behavior. Nothing is
folded away: 0 * (1 / z) still divides, 0 * (n * n) still overflows, and && / || short-circuit as defined,
both in the interpreter and in the generated C++."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte.cli import main

FNS = """fn scaled(z: Scalar) -> Scalar = 0 * (1 / z);
fn squared(n: Int) -> Int = 0 * (n * n);
"""


def codes(src: str) -> list:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class L10(unittest.TestCase):
    def test_L10_failures_are_not_folded_away(self):
        self.assertEqual(codes(wrap(FNS + "const a = scaled(0);")), ["NUMERIC_DIVISION_BY_ZERO"])
        self.assertEqual(codes(wrap(FNS + "const b = squared(4000000000);")), ["INT_OVERFLOW"])
        v = values(wrap(FNS + "export const ok = scaled(4); export const n = squared(3);"))
        self.assertEqual(v["ok"].n, 0)

    def test_L10_short_circuit_is_defined(self):
        v = values(wrap("const z = 0;\nexport const c = false && (1 / z > 0);\n"
                        "export const d = true || (1 / z > 0);"))
        self.assertIs(v["c"], False)
        self.assertIs(v["d"], True)
        self.assertEqual(codes(wrap("const z = 0;\nconst e = true && (1 / z > 0);")), ["NUMERIC_DIVISION_BY_ZERO"])

    def test_L10_generated_code_keeps_the_checked_operations(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "p.dp"
            f.write_text("module p {\nexport " + FNS.replace("\nfn", "\nexport fn") + "}", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["compile", str(f), "--out", tmp]), 0)
            text = (Path(tmp) / "p.hpp").read_text(encoding="utf-8")
        self.assertIn("daponte::div(", text)  # reports division by zero through daponte::fault
        self.assertIn("daponte::imul(n, n)", text)  # overflow-checked, not simplified to 0


if __name__ == "__main__":
    unittest.main()
