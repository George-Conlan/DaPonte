"""Lists that grow (roadmap item 168b): `xs + ys` joins two lists of one element type, so a loop can build one with
`out = out + [x]`; `len` is a list's or a text's length; an empty `[]` takes its type from a declaration."""

import unittest

from helpers import codes, values, wrap


def v(src):
    return values(wrap(src))


class Lists(unittest.TestCase):
    def test_building_in_a_loop(self):
        r = v("export fn squares(n: Int) -> Array<Length> {\n    var out: Array<Length> = [];\n"
              "    for i in 0..n { out = out + [1 mm * i * i]; }\n    return out;\n}\n"
              "export const sq = squares(5);\nexport const count = len(sq);\n"
              "export const both = [1 deg] + [2 deg, 3 deg];\nexport const letters = len(\"robot\");\n"
              "export const none_yet: Array<Time> = [];\nexport const zero = len(none_yet);")
        for got, want in zip([x.n for x in r["sq"]], [0.0, 0.001, 0.004, 0.009, 0.016]):
            self.assertAlmostEqual(got, want, places=15)
        self.assertEqual((r["count"].n, r["letters"].n, r["zero"].n), (5, 5, 0))
        self.assertEqual(len(r["both"]), 3)

    def test_tolerances_ride_along(self):
        r = v("export const xs = [10 mm] + [20 mm ± 0.1 mm];")
        self.assertTrue(r["xs"][1].c)

    def test_errors(self):
        self.assertEqual(codes(wrap("const a = [1 mm] + [2 s];")), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap("const a = len(3 mm);")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("const a = [1 mm] - [2 mm];"))[:1], ["TYPE_MISMATCH"])

    def test_device_code_says_so(self):
        import shutil

        if not (shutil.which("g++") or shutil.which("clang++")):
            self.skipTest("needs g++ or clang++")
        from test_cpp import compile_check

        rc, text = compile_check("module p {\nexport fn grow(xs: Array<Length>) -> Array<Length> = xs + [1 mm];\n"
                                 "export const a = grow([2 mm]);\n}")
        self.assertIn("joining lists runs on the host", text)


if __name__ == "__main__":
    unittest.main()
