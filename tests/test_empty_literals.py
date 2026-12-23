"""An empty list `[]` or map `[:]` takes its type from where it is written, as a bare `none` does (found writing the
parser in Da Ponte, item 178f): a parameter, a record or variant field, a function's result, an assignment to a typed
variable, or the other branch of an `if` or `match`. Where nothing says what it holds, it is still an error."""

import unittest

from helpers import check_text, codes, evaluate


def run(body: str) -> dict:
    r = check_text("module t {\n" + body + "\n}")
    assert r.ok, [d.render() for d in r.diags.items]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags.items]
    return {s.qualified.split(".")[-1]: v for s, v in ev.values}


class EmptyLiterals(unittest.TestCase):
    def test_where_the_type_is_known(self):
        v = run('''
    export record Bag { items: Array<Int>; names: Map<Text, Int>; }
    export enum Tree { node(children: Array<Tree>), leaf }
    fn count(xs: Array<Int>, m: Map<Text, Int>) -> Int = len(xs) + len(m);
    fn nothing() -> Array<Text> = [];
    fn nothing_either() -> Map<Text, Int> { return [:]; }
    fn grow(n: Int) -> Array<Int> {
        var xs = [1];
        xs = [];
        for i in 0..n { xs = xs + [i]; }
        return xs;
    }
    fn pick(b: Bool) -> Array<Int> = if b { [] } else { [7] };
    fn pick2(o: Option<Int>) -> Array<Int> = match o { none => [], some(x) => [x] };
    export const a = count([], [:]);
    export const b = Bag(items: [], names: [:]);
    export const c = Tree.node(children: []);
    export const d = len(nothing()) + len(nothing_either());
    export const e = len(grow(3));
    export const f = len(pick(true)) + len(pick(false)) + len(pick2(none)) + len(pick2(some(1)));
''')
        self.assertEqual([v[k].n for k in "adef"], [0, 0, 3, 2])
        self.assertEqual(v["b"].fields["items"], [])

    def test_where_nothing_says_what_it_holds(self):
        self.assertIn("TYPE_INVALID", codes("module t { export const a = []; }"))
        self.assertIn("TYPE_INVALID", codes("module t { export const m = [:]; }"))
        self.assertIn("TYPE_INVALID", codes("module t { fn f<T>(xs: Array<T>) -> Int = len(xs); export const n = f([]); }"))

    def test_the_type_it_takes_is_checked(self):
        self.assertIn("TYPE_INVALID", codes("module t { fn f(xs: Array<Int>) -> Int = len(xs); "
                                             "export const n = f([:]); }"))


if __name__ == "__main__":
    unittest.main()
