"""Maps (roadmap item 171): `["pla": 1.24 [g/cm^3], "petg": 1.27 [g/cm^3]]` is a Map<Text, Density>; get gives an
Option (a missing key is handled, not a fault), has, keys and values work, len counts; keys are Text, Int or an
enum; an empty `[:]` takes its types from a declaration; keys written twice and mixed value units are refused."""

import unittest

from helpers import check_text, evaluate, values, wrap


def codes(body: str) -> list:
    r = check_text(wrap(body))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Maps(unittest.TestCase):
    def test_lookup(self):
        v = values(wrap("""    const density = ["pla": 1.24 [g/cm^3], "petg": 1.27 [g/cm^3], "abs": 1.05 [g/cm^3]];
    fn of(name: Text) -> Density = match get(density, name) { some(d) => d, none => 1 [g/cm^3] };
    export const petg = of("petg");
    export const unknown = of("unobtainium");
    export const known = has(density, "abs");
    export const names = keys(density);
    export const n = len(density);
    export const heaviest = max(values(density));"""))
        self.assertAlmostEqual(v["petg"].n, 1270)
        self.assertAlmostEqual(v["unknown"].n, 1000)
        self.assertTrue(v["known"])
        self.assertEqual(v["names"], ["pla", "petg", "abs"])  # in the order written
        self.assertEqual(v["n"].n, 3)
        self.assertAlmostEqual(v["heaviest"].n, 1270)

    def test_int_and_enum_keys(self):
        v = values(wrap("""    enum Side { left, right }
    const offset = [Side.left: -250 mm, Side.right: 250 mm];
    const teeth = [20: 6 mm, 40: 12 mm];
    export const l = match get(offset, Side.left) { some(x) => x, none => 0 mm };
    export const t = match get(teeth, 40) { some(x) => x, none => 0 mm };"""))
        self.assertAlmostEqual(v["l"].n, -0.25)
        self.assertAlmostEqual(v["t"].n, 0.012)

    def test_empty_and_declared(self):
        v = values(wrap("""    const none_yet: Map<Text, Length> = [:];
    export const n = len(none_yet);
    export const found = has(none_yet, "x");
    const typed: Map<Text, Length> = ["a": 1 mm];
    export const a = match get(typed, "a") { some(x) => x, none => 0 mm };"""))
        self.assertEqual(v["n"].n, 0)
        self.assertFalse(v["found"])
        self.assertAlmostEqual(v["a"].n, 0.001)

    def test_misuse(self):
        self.assertEqual(codes('    const m = ["a": 1 mm, "a": 2 mm];'), ["DUPLICATE_DECLARATION"])
        self.assertEqual(codes('    const m = ["a": 1 mm, "b": 2 kg];'), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes('    const m = [1.5: 1 mm];'), ["TYPE_INVALID"])  # a Scalar is no key
        self.assertEqual(codes('    const m = [:];'), ["TYPE_INVALID"])
        self.assertEqual(codes('    const m = ["a": 1 mm];\n    const x = get(m, 3);'), ["TYPE_MISMATCH"])
        self.assertEqual(codes('    const m: Map<Text, Mass> = ["a": 1 mm];'), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes('    const xs = [1, 2];\n    const k = keys(xs);'), ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
