"""Nested patterns (roadmap item 170): some(some(x)), ok(none), err(Fault.jam) match at any depth; coverage is checked
through every level, so a match that misses a nested value is MATCH_NOT_EXHAUSTIVE (naming one it misses) and an arm
already covered is MATCH_ARM_UNREACHABLE; names bind at the depth they appear."""

import unittest

from helpers import check_text, evaluate, values, wrap

FAULT = "    enum Fault { jam, stall, cold }\n"


def run(body: str) -> dict:
    return values(wrap(FAULT + body))


def diags(body: str):
    r = check_text(wrap(FAULT + body))
    if r.ok:
        evaluate(r)
    return r.diags


class Nested(unittest.TestCase):
    def test_option_of_option(self):
        v = run("""    fn depth(o: Option<Option<Length>>) -> Length = match o {
        some(some(x)) => x, some(none) => 1 mm, none => 2 mm };
    export const a = depth(some(some(5 mm)));
    export const b = depth(some(none));
    export const c = depth(none);""")
        self.assertAlmostEqual(v["a"].n, 0.005)
        self.assertAlmostEqual(v["b"].n, 0.001)
        self.assertAlmostEqual(v["c"].n, 0.002)

    def test_result_with_enum_errors(self):
        v = run("""    fn speed(r: Result<Length, Fault>) -> Length = match r {
        ok(x) => x, err(Fault.jam) => 0 mm, err(_) => -1 mm };
    export const ran = speed(ok(3 mm));
    export const jammed = speed(err(Fault.jam));
    export const cold = speed(err(Fault.cold));""")
        self.assertAlmostEqual(v["ran"].n, 0.003)
        self.assertEqual(v["jammed"].n, 0)
        self.assertAlmostEqual(v["cold"].n, -0.001)

    def test_missing_names_the_value(self):
        d = diags("""    fn f(o: Option<Option<Length>>) -> Length = match o { some(some(x)) => x, none => 0 mm };""")
        self.assertEqual(d.codes(), ["MATCH_NOT_EXHAUSTIVE"])
        self.assertIn("some(none)", d.items[0].message)
        d = diags("""    fn f(r: Result<Length, Fault>) -> Length = match r {
        ok(x) => x, err(Fault.jam) => 0 mm, err(Fault.stall) => 0 mm };""")
        self.assertEqual(d.codes(), ["MATCH_NOT_EXHAUSTIVE"])
        self.assertIn("err(Fault.cold)", d.items[0].message)

    def test_unreachable(self):
        d = diags("""    fn f(o: Option<Option<Length>>) -> Length = match o {
        some(_) => 1 mm, some(none) => 2 mm, none => 0 mm };""")
        self.assertEqual(d.codes(), ["MATCH_ARM_UNREACHABLE"])
        d = diags("""    fn f(o: Option<Fault>) -> Length = match o {
        some(Fault.jam) => 1 mm, some(Fault.stall) => 1 mm, some(Fault.cold) => 1 mm, some(x) => 2 mm,
        none => 0 mm };""")
        self.assertEqual(d.codes(), ["MATCH_ARM_UNREACHABLE"])  # every Fault is already covered

    def test_types_checked_inside(self):
        self.assertEqual(diags("""    fn f(o: Option<Length>) -> Length = match o {
        some(some(x)) => x, _ => 0 mm };""").codes(), ["TYPE_MISMATCH"])
        self.assertEqual(diags("""    fn f(o: Option<Length>) -> Length = match o {
        some(Fault.jam) => 1 mm, _ => 0 mm };""").codes(), ["TYPE_MISMATCH"])

    def test_flat_patterns_unchanged(self):
        v = run("""    fn g(o: Option<Length>) -> Length = match o { some(x) => x, none => 0 mm };
    export const a = g(some(4 mm));""")
        self.assertAlmostEqual(v["a"].n, 0.004)
        self.assertEqual(diags("    fn g(o: Option<Length>) -> Length = match o { some(x) => x };").codes(),
                         ["MATCH_NOT_EXHAUSTIVE"])


if __name__ == "__main__":
    unittest.main()
