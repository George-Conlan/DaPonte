"""Bits of an Int (item 178g, for hashing in the compiler; registers on a device): bit_and, bit_or, bit_xor,
shift_left and shift_right on 64-bit two's complement. The Python evaluator, the native host program and device
C++ give the same answers; a shift outside 0..63 and a shift_left that overflows stop as Int arithmetic does."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes
from test_host_cpp import both
from test_text_tools import plain, run, run_failure

HAVE_GXX = shutil.which("g++") is not None

CASES = [("bit_and(12, 10)", 8), ("bit_or(12, 10)", 14), ("bit_xor(12, 10)", 6), ("bit_and(-1, 255)", 255),
         ("bit_xor(-1, 0)", -1), ("shift_left(1, 62)", 1 << 62), ("shift_left(-1, 63)", -(1 << 63)),
         ("shift_right(256, 4)", 16), ("shift_right(-17, 2)", -5), ("shift_right(-1, 63)", -1),
         ("bit_and(shift_left(4275878552, 7), 4294967295)", (4275878552 << 7) & 0xFFFFFFFF)]


class Values(unittest.TestCase):
    def test_on_the_evaluator(self):
        body = "\n".join(f"    export const c{k} = {expr};" for k, (expr, _) in enumerate(CASES))
        v = run(body)
        self.assertEqual([plain(v[f"c{k}"]) for k in range(len(CASES))], [want for _, want in CASES])

    def test_a_rotation(self):
        # the shape a hash takes: a 32-bit word rotated right
        v = run('''
    fn rotr(x: Int, n: Int) -> Int = bit_and(bit_or(shift_right(x, n), shift_left(x, 32 - n)), 4294967295);
    export const r = rotr(1, 1);
    export const s = rotr(2882400018, 8);
''')
        self.assertEqual((plain(v["r"]), plain(v["s"])), (1 << 31, ((2882400018 >> 8) | (2882400018 << 24)) & 0xFFFFFFFF))

    def test_mistakes(self):
        self.assertIn("INT_OVERFLOW", run_failure("export const n = shift_left(1, 63);"))
        self.assertIn("INDEX_OUT_OF_RANGE", run_failure("export const n = shift_right(1, 64);"))
        self.assertIn("INDEX_OUT_OF_RANGE", run_failure("export const n = shift_left(1, -1);"))
        self.assertIn("TYPE_MISMATCH", codes("module t { export const n = bit_and(1.5, 2); }"))
        self.assertIn("ARGUMENT_COUNT", codes("module t { export const n = bit_or(1); }"))


@unittest.skipUnless(HAVE_GXX, "needs g++")
class Backends(unittest.TestCase):
    def test_native_host_program(self):
        prints = " + \" \" + ".join(f"text({expr})" for expr, _ in CASES)
        src = ("module p { import std.io as io;\n    export fn main(args: Array<Text>) -> Int {\n"
               f"        io.print({prints});\n        return 0;\n    }}\n}}\n")
        py, native = both(src)
        self.assertEqual(py, native)
        self.assertEqual(py[1].split(), [str(want) for _, want in CASES])

    def test_a_failure_natively(self):
        src = ("module p { import std.io as io;\n    export fn main(args: Array<Text>) -> Int {\n"
               "        io.print(text(shift_right(1, len(args) + 70)));\n        return 0;\n    }\n}\n")
        py, native = both(src)
        self.assertEqual(py[2], "INDEX_OUT_OF_RANGE")
        self.assertEqual(native[2], py[2])

    def test_device_cpp(self):
        from daponte import cpp, ir

        r = check_text("module t {\n    export fn mix(a: Int, b: Int) -> Int = bit_xor(bit_and(a, b), shift_left(a, 3))"
                       " + shift_right(b, 2) + bit_or(a, 1);\n}")
        self.assertTrue(r.ok, [d.render() for d in r.diags.items])
        syms = [s for s in r.checker.symbols if s.kind == "fn"]
        header = cpp.generate(ir.lower(r.checker, syms), "t.hpp")
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "daponte_runtime.hpp").write_text(cpp.RUNTIME, encoding="utf-8")
            (Path(d) / "t.hpp").write_text(header, encoding="utf-8")
            (Path(d) / "main.cpp").write_text(
                '#include <cstdio>\n#include "t.hpp"\nint main() { printf("%lld\\n", (long long)daponte_gen::mix(-77, 300)); }\n',
                encoding="utf-8")
            exe = Path(d) / "m.exe"
            subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", "-I", d, str(Path(d) / "main.cpp"), "-o", str(exe)],
                           check=True, capture_output=True, text=True)
            out = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.strip()
        a, b = -77, 300
        self.assertEqual(int(out), ((a & b) ^ (a << 3)) + (b >> 2) + (a | 1))


if __name__ == "__main__":
    unittest.main()
