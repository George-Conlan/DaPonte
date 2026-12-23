"""Generic functions and records (spec 5.6): parameters keep physical meaning and are checked at each use."""

import unittest

from helpers import check_text, codes, values, wrap

from daponte import tolerance as tol

FNS = """
frame base;
frame other;
record Pair<T> { a: T; b: T; }
fn last<T>(xs: Array<T>, n: Int) -> T = xs[n - 1];
fn total<Q: quantity>(xs: Array<Q>) -> Q {
    var s = xs[0] * 0;
    for x in xs { s = s + x; }
    return s;
}
fn mean<Q: quantity>(xs: Array<Q>, n: Int) -> Q = total(xs) / n;
fn ratio<Q: quantity>(a: Q, b: Q) -> Scalar = a / b;
fn midpoint<F: frame>(a: Point<F>, b: Point<F>) -> Point<F> = a + (b - a) / 2;
fn swap<T>(p: Pair<T>) -> Pair<T> = Pair(a: p.b, b: p.a);
fn biggest<Q: quantity>(p: Pair<Q>) -> Q = if p.a > p.b { p.a } else { p.b };
fn or_else<T>(o: Option<T>, fallback: T) -> T = match o { some(x) => x, none => fallback };
"""


def typ(src: str, name: str) -> str:
    r = check_text(wrap(FNS + src))
    assert r.ok, [d.render() for d in r.diags]
    return str(next(s for s in r.checker.symbols if s.qualified == name).type)


class Inference(unittest.TestCase):
    def test_types_follow_the_arguments(self):
        self.assertEqual(typ("const a = last([1 mm, 2 mm], 2);", "a"), "Length")
        self.assertEqual(typ("const a = last([true, false], 1);", "a"), "Bool")
        self.assertEqual(typ("const a = total([1 s, 2 s]);", "a"), "Time")
        self.assertEqual(typ("const a = mean([10 deg, 20 deg], 2);", "a"), "Angle")
        self.assertEqual(typ("const a = ratio(3 N, 2 N);", "a"), "Scalar")
        self.assertEqual(typ("const a = or_else(none, 2 mm);", "a"), "Length")
        self.assertEqual(typ("const a = midpoint(point(0 mm, 0 mm, 0 mm, frame: base), "
                             "point(2 mm, 0 mm, 0 mm, frame: base));", "a"), "Point<base>")

    def test_int_argument_to_a_quantity_parameter_widens(self):
        self.assertEqual(typ("const a = total([1, 2, 3]);", "a"), "Scalar")
        self.assertEqual(typ("const a = last([1, 2, 3], 1);", "a"), "Int")

    def test_values(self):
        v = values(wrap(FNS + "export const a = total([1 s, 2 s, 3 s]);\nexport const b = mean([10 deg, 20 deg], 2);\n"
                        "export const c = swap(Pair(a: 1, b: 2));\nexport const d = biggest(Pair(a: 3 N, b: 5 N));\n"
                        "export const e = midpoint(point(0 mm, 0 mm, 0 mm, frame: base), "
                        "point(10 mm, 20 mm, 0 mm, frame: base));"))
        self.assertAlmostEqual(v["a"].n, 6)
        self.assertAlmostEqual(v["b"].n, 0.2617993877991494)
        self.assertEqual([v["c"].fields["a"].n, v["c"].fields["b"].n], [2, 1])
        self.assertAlmostEqual(v["d"].n, 5)
        self.assertAlmostEqual(v["e"].xyz[1].n, 0.010)

    def test_tolerance_passes_through(self):
        v = values(wrap(FNS + "export const k = total([1 m ± 1 mm, 2 m ± 2 mm]);"))["k"]
        self.assertAlmostEqual(tol.analyze(v.n, v.c).wc_upper, 0.003)
        self.assertEqual(typ("const k = total([1 m ± 1 mm, 2 m]);", "k"), "Toleranced<Length>")


class Records(unittest.TestCase):
    def test_declared_and_inferred(self):
        self.assertEqual(typ("const p = Pair(a: 1 m, b: 2 m);", "p"), "Pair<Length>")
        self.assertEqual(typ("const p: Pair<Time> = Pair(a: 1 s, b: 2 s);", "p"), "Pair<Time>")

    def test_mismatches(self):
        self.assertEqual(codes(wrap(FNS + "const p = Pair(a: 1 m, b: 2 s);")), ["GENERIC_MISMATCH"])
        self.assertEqual(codes(wrap(FNS + "const p: Pair<Time> = Pair(a: 1 m, b: 2 m);")), ["TYPE_UNIT_MISMATCH"])
        r = check_text(wrap(FNS + "const p: Pair = Pair(a: 1 m, b: 2 m);"))
        self.assertEqual(r.diags.codes(), ["TYPE_INVALID"])
        self.assertIn("Pair<T>", r.diags.items[0].message)
        self.assertEqual(codes(wrap("record Box<T> { size: Length; }")), ["GENERIC_PARAM_UNUSED"])


class Errors(unittest.TestCase):
    def test_conflicting_arguments(self):
        r = check_text(wrap(FNS + "const x = ratio(1 m, 2 s);"))
        self.assertEqual(r.diags.codes(), ["GENERIC_MISMATCH"])
        self.assertIn("Q is Length in one place but Time in another", r.diags.items[0].message)

    def test_frames_stay_frames(self):
        r = check_text(wrap(FNS + "const x = midpoint(point(0 mm, 0 mm, 0 mm, frame: base), "
                                  "point(0 mm, 0 mm, 0 mm, frame: other));"))
        self.assertEqual(r.diags.codes(), ["GENERIC_MISMATCH"])
        self.assertIn("frame F is 'base' in one place but 'other' in another", r.diags.items[0].message)

    def test_bodies_are_checked_for_every_type(self):
        r = check_text(wrap("fn twice<T>(x: T) -> T = x + x;"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("T: quantity", r.diags.items[0].help)
        self.assertEqual(codes(wrap("fn sq<Q: quantity>(x: Q) -> Q = x * x;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("fn f<Q: quantity>(x: Q) -> Q = x * 2 m;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("fn f<Q: quantity>(x: Q) -> Length = x;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("fn f<Q: quantity>(x: Q) -> Q = -abs(x) * 2 / 3;")), [])

    def test_bounds(self):
        self.assertEqual(codes(wrap("fn f<Q: quantity>(x: Q) -> Q = x;\nconst y = f(true);")), ["GENERIC_MISMATCH"])
        self.assertEqual(codes(wrap("fn f<T: number>(x: T) -> T = x;")), ["SYNTAX_ERROR"])

    def test_every_parameter_must_be_inferable(self):
        r = check_text(wrap("fn f<T>(x: Length) -> Length = x;"))
        self.assertEqual(r.diags.codes(), ["GENERIC_PARAM_UNUSED"])
        self.assertEqual(codes(wrap(FNS + "const x = or_else(none, none);")), ["GENERIC_MISMATCH"])

    def test_names(self):
        self.assertEqual(codes(wrap("fn f<Length>(x: Length) -> Length = x;")), ["TYPE_INVALID"])
        self.assertEqual(codes(wrap("fn f<T, T>(x: T) -> T = x;")), ["DUPLICATE_DECLARATION"])
        self.assertEqual(codes(wrap("frame base;\nfn f<F: frame>(x: F) -> Length = 1 m;")), ["TYPE_INVALID"])


class Robots(unittest.TestCase):
    """Robot<F>: a robot as a parameter, on a named base frame or generic over it."""

    ARM = ("frame base;\nframe bench;\n@mechanics module m {\n    import std.mechanics as mech;\n"
           "    export const arm = mech.chain(base: base, joints: [mech.revolute(\"yaw\", axis: \"z\", "
           "offset: [0 mm, 0 mm, 0 mm], lower: -180 deg, upper: 180 deg)], tool: [500 mm, 0 mm, 0 mm]);\n"
           "    BODY\n}")

    def test_generic_over_the_base(self):
        body = ("fn reach<F: frame>(robot: Robot<F>, q: Array<Angle>) -> Length {\n"
                "        const p = mech.fk(robot, q);\n        return sqrt(p.x * p.x + p.y * p.y);\n    }\n"
                "    export const r = reach(arm, [30 deg]);")
        self.assertAlmostEqual(values(wrap(self.ARM.replace("BODY", body)))["m.r"].n, 0.5, places=12)

    def test_a_named_base_must_match(self):
        ok = "fn f(robot: Robot<base>) -> Length = 1 m;\n    export const a = f(arm);"
        self.assertEqual(codes(wrap(self.ARM.replace("BODY", ok))), [])
        wrong = "fn f(robot: Robot<bench>) -> Length = 1 m;\n    export const a = f(arm);"
        self.assertEqual(codes(wrap(self.ARM.replace("BODY", wrong))), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(self.ARM.replace("BODY", "fn f(robot: Robot) -> Length = 1 m;"))), ["TYPE_INVALID"])


if __name__ == "__main__":
    unittest.main()
