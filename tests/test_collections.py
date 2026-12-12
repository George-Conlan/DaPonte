"""Collection tools (roadmap item 171): list comprehensions over a list or a range, with a filter; sum (tolerances
stack as in `+`), min and max (of a list or of several values), any and all; first(xs) and get(xs, i) give an
Option, so an empty list or an index past the end is handled, not a fault. Each misuse names the fix."""

import unittest

from helpers import check_text, evaluate, values, wrap


def codes(body: str) -> list:
    r = check_text(wrap(body))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Comprehensions(unittest.TestCase):
    def test_lists_and_ranges(self):
        v = values(wrap("""    const xs = [10 mm, 20 mm, 30 mm, 40 mm];
    export const doubled = [2 * x for x in xs];
    export const long_ones = [x for x in xs if x > 15 mm];
    export const squares = [i * i for i in 0..5];
    export const even = [i for i in 0..10 if i % 2 == 0];"""))
        self.assertEqual([q.n for q in v["doubled"]], [0.02, 0.04, 0.06, 0.08])
        self.assertEqual([round(q.n, 9) for q in v["long_ones"]], [0.02, 0.03, 0.04])
        self.assertEqual([q.n for q in v["squares"]], [0, 1, 4, 9, 16])
        self.assertEqual([q.n for q in v["even"]], [0, 2, 4, 6, 8])

    def test_in_a_function(self):
        v = values(wrap("""    fn widths(xs: Array<Length>, gap: Length) -> Array<Length> = [x + gap for x in xs];
    export const w = widths([1 mm, 2 mm], gap: 0.5 mm);"""))
        self.assertEqual([round(q.n * 1000, 9) for q in v["w"]], [1.5, 2.5])

    def test_scope(self):
        # the loop variable is gone after the comprehension; it may not reuse a name in scope
        self.assertIn("NAME_UNDEFINED", codes("    const a = [x for x in [1, 2]];\n    const b = x;"))
        self.assertEqual(codes("    fn f(x: Int) -> Array<Int> = [x for x in [1, 2]];"), ["DUPLICATE_DECLARATION"])
        self.assertEqual(codes("    const a = [x for x in 3 mm];"), ["TYPE_MISMATCH"])
        self.assertEqual(codes("    const a = [x for x in [1, 2] if x];"), ["TYPE_MISMATCH"])
        self.assertEqual(codes("    const a = [i for i in 0..2.5];"), ["LOOP_BOUND_INVALID"])


class Reductions(unittest.TestCase):
    def test_sum_min_max(self):
        v = values(wrap("""    const xs = [12 mm, 7 mm, 30 mm];
    export const total = sum(xs);
    export const least = min(xs);
    export const most = max(xs);
    export const of_two = max(3 N, 5 N);
    export const counts = sum([1, 2, 3]);
    export const nothing = sum([x for x in xs if x > 1 m]);"""))
        self.assertAlmostEqual(v["total"].n, 0.049, places=12)
        self.assertAlmostEqual(v["least"].n, 0.007, places=12)
        self.assertAlmostEqual(v["most"].n, 0.030, places=12)
        self.assertEqual(v["of_two"].n, 5)
        self.assertEqual(v["counts"].n, 6)
        self.assertEqual(v["nothing"].n, 0)  # nothing to add: zero

    def test_sum_stacks_tolerances(self):
        v = values(wrap("""    export const stack = sum([10 mm ± 0.1 mm, 20 mm ± 0.2 mm]);
    export const plus = (10 mm ± 0.1 mm) + (20 mm ± 0.2 mm);"""))
        a, b = v["stack"], v["plus"]  # the same rules as +: the same value and the same deviations
        self.assertAlmostEqual(a.n, b.n, places=12)
        self.assertEqual(sorted(a.c.values()), sorted(b.c.values()))

    def test_any_all(self):
        v = values(wrap("""    const xs = [12 mm, 7 mm, 30 mm];
    export const some_long = any([x > 25 mm for x in xs]);
    export const all_long = all([x > 25 mm for x in xs]);"""))
        self.assertTrue(v["some_long"])
        self.assertFalse(v["all_long"])

    def test_misuse(self):
        self.assertEqual(codes("    const a = sum([true, false]);"), ["TYPE_MISMATCH"])
        self.assertEqual(codes("    const a = max(3 N, 5 mm);"), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes("    const a = any([1, 2]);"), ["TYPE_MISMATCH"])
        self.assertEqual(codes("    const a = sum(3 mm);"), ["TYPE_MISMATCH"])
        self.assertEqual(codes("    const a = min();"), ["ARGUMENT_COUNT"])
        self.assertEqual(codes("    const a = max([x for x in [1 mm] if x > 1 m]);"), ["EMPTY_LIST"])


class Options(unittest.TestCase):
    def test_first_and_get(self):
        v = values(wrap("""    const xs = [12 mm, 7 mm];
    const none_left = [x for x in xs if x > 1 m];
    fn or_zero(o: Option<Length>) -> Length = match o { some(x) => x, none => 0 mm };
    export const a = or_zero(first(xs));
    export const b = or_zero(first(none_left));
    export const c = or_zero(get(xs, 1));
    export const d = or_zero(get(xs, 5));"""))
        self.assertAlmostEqual(v["a"].n, 0.012, places=12)
        self.assertEqual(v["b"].n, 0)
        self.assertAlmostEqual(v["c"].n, 0.007, places=12)
        self.assertEqual(v["d"].n, 0)
        self.assertEqual(codes("    const a = get([1, 2], 1 mm);"), ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
