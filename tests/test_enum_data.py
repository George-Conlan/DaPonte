"""Enums with data (roadmap item 178a): variants that carry fields, recursive through them, built by name and
taken apart by match with nested patterns, checked exhaustive; host only."""

import unittest

from helpers import check_text, codes, evaluate

EXPR = '''
    export enum Expr {
        number(value: Scalar),
        negate(inner: Expr),
        binary(op: Text, left: Expr, right: Expr),
        empty,
    }
'''


def run(body: str) -> dict:
    r = check_text("module t {" + EXPR + body + "\n}")
    assert r.ok, [d.render() for d in r.diags.items]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags.items]
    return {s.qualified.split(".")[-1]: v for s, v in ev.values}


def errs(body: str) -> list[str]:
    return codes("module t {" + EXPR + body + "\n}")


class Building(unittest.TestCase):
    def test_a_tree_built_by_name_and_shown(self):
        v = run('''
    export const tree = Expr.binary(op: "+", left: Expr.number(value: 1.0),
                                    right: Expr.negate(inner: Expr.number(value: 2.0)));
    export const none_yet = Expr.empty;
''')
        from daponte.evaluator import fmt_value

        self.assertEqual(fmt_value(v["tree"]), "Expr.binary(op: '+', left: Expr.number(value: 1), "
                                               "right: Expr.negate(inner: Expr.number(value: 2)))")
        self.assertEqual(v["tree"].variant, "binary")
        self.assertEqual(dict(v["tree"].fields)["op"], "+")
        self.assertEqual(fmt_value(v["none_yet"]), "Expr.empty")

    def test_fields_are_given_by_name_every_one_once(self):
        self.assertIn("ARGUMENT_UNNAMED", errs("export const a = Expr.number(1.0);"))
        self.assertIn("ARGUMENT_MISSING", errs('export const a = Expr.binary(op: "+", left: Expr.empty);'))
        self.assertIn("ARGUMENT_UNKNOWN", errs("export const a = Expr.number(val: 1.0);"))
        self.assertIn("ARGUMENT_DUPLICATE", errs("export const a = Expr.number(value: 1.0, value: 2.0);"))
        self.assertIn("TYPE_MISMATCH", errs('export const a = Expr.number(value: "one");'))

    def test_a_variant_with_data_needs_it_and_one_without_takes_none(self):
        self.assertIn("ARGUMENT_MISSING", errs("export const a = Expr.number;"))
        self.assertIn("ARGUMENT_COUNT", errs("export const a = Expr.empty();"))

    def test_an_enum_that_only_contains_itself_cannot_be_built(self):
        self.assertIn("ENUM_NO_BASE", codes("module t { export enum Loop { more(next: Loop) } }"))
        self.assertIn("ENUM_NO_BASE", codes("module t { export enum A { a(b: B) } export enum B { b(a: A) } }"))
        # a list or an Option of itself is fine: it can be empty
        self.assertEqual(codes("module t { export enum Tree { node(children: Array<Tree>) } }"), [])
        self.assertEqual(codes("module t { export enum Chain { link(next: Option<Chain>) } }"), [])

    def test_compared_only_by_match(self):
        self.assertIn("TYPE_MISMATCH", errs("export const a = Expr.empty == Expr.empty;"))
        self.assertEqual(codes("module t { export enum Mode { a, b } export const x = Mode.a == Mode.b; }"), [])


class Matching(unittest.TestCase):
    def test_a_recursive_evaluator(self):
        v = run('''
    export fn value(e: Expr) -> Scalar = match e {
        Expr.number(value) => value,
        Expr.negate(inner) => -value(inner),
        Expr.binary(op, left, right) => if op == "+" { value(left) + value(right) } else { value(left) * value(right) },
        Expr.empty => 0.0,
    };
    export const sum = value(Expr.binary(op: "+", left: Expr.number(value: 1.5),
                                         right: Expr.negate(inner: Expr.number(value: 2.0))));
    export const product = value(Expr.binary(op: "*", left: Expr.number(value: 3.0),
                                             right: Expr.number(value: 4.0)));
''')
        self.assertAlmostEqual(v["sum"].n, -0.5)
        self.assertAlmostEqual(v["product"].n, 12.0)

    def test_nested_patterns_renaming_and_fields_left_out(self):
        v = run('''
    export fn shape(e: Expr) -> Text = match e {
        Expr.negate(inner: Expr.negate(inner: x)) => "double negation",
        Expr.negate(inner: Expr.number) => "negative number",
        Expr.binary(op: o, left: Expr.empty) => "missing left of " + o,
        Expr.binary => "binary",
        _ => "other",
    };
    export const a = shape(Expr.negate(inner: Expr.negate(inner: Expr.empty)));
    export const b = shape(Expr.negate(inner: Expr.number(value: 1.0)));
    export const c = shape(Expr.binary(op: "-", left: Expr.empty, right: Expr.empty));
    export const d = shape(Expr.binary(op: "-", left: Expr.number(value: 1.0), right: Expr.empty));
    export const e = shape(Expr.number(value: 1.0));
''')
        self.assertEqual([v[k] for k in "abcde"],
                         ["double negation", "negative number", "missing left of -", "binary", "other"])

    def test_coverage_names_what_is_missing_through_the_fields(self):
        r = check_text("module t {" + EXPR + '''
    export fn f(e: Expr) -> Scalar = match e {
        Expr.number(value) => value,
        Expr.negate(inner: Expr.number) => 1.0,
        Expr.binary => 2.0,
        Expr.empty => 0.0,
    };
}''')
        d = next(d for d in r.diags.items if d.code == "MATCH_NOT_EXHAUSTIVE")
        self.assertIn("Expr.negate(inner: Expr.negate)", d.message)

    def test_an_arm_already_covered_is_unreachable(self):
        self.assertIn("MATCH_ARM_UNREACHABLE", errs('''
    export fn f(e: Expr) -> Scalar = match e {
        Expr.negate => 1.0,
        Expr.negate(inner: Expr.empty) => 2.0,
        _ => 0.0,
    };'''))

    def test_pattern_mistakes(self):
        self.assertIn("ARGUMENT_UNKNOWN", errs('''
    export fn f(e: Expr) -> Scalar = match e { Expr.number(val) => val, _ => 0.0 };'''))
        self.assertIn("ARGUMENT_COUNT", errs('''
    export fn f(e: Expr) -> Scalar = match e { Expr.empty(x) => 1.0, _ => 0.0 };'''))
        self.assertIn("TYPE_MISMATCH", errs('''
    export fn f(e: Expr) -> Scalar = match e { Expr.number(value: some(x)) => 1.0, _ => 0.0 };'''))


class HostOnly(unittest.TestCase):
    def test_left_out_of_device_code(self):
        from daponte import ir

        r = check_text("module t {" + EXPR + """
    export enum Mode { idle, run }
    export fn size(e: Expr) -> Int = match e { Expr.binary => 2, _ => 1 };
    export fn next(m: Mode) -> Mode = match m { Mode.idle => Mode.run, Mode.run => Mode.idle };
}""")
        assert r.ok, [d.render() for d in r.diags.items]
        prog = ir.lower(r.checker, r.checker.symbols)
        self.assertIn("next", prog.functions)  # an enum without data still goes to the board
        self.assertIn("carries data, which exists only on the host", prog.skipped["size"][0])

    def test_not_a_map_key(self):
        self.assertIn("TYPE_INVALID", errs("export const m: Map<Expr, Scalar> = [:];")
                      + errs("export const m = [Expr.empty: 1.0];"))

    def test_lists_and_records_hold_them(self):
        v = run('''
    export record Named { name: Text; body: Expr; }
    export const items = [Expr.empty, Expr.number(value: 2.0)];
    export const named = Named(name: "x", body: Expr.number(value: 5.0));
    export fn total(xs: Array<Expr>) -> Scalar {
        var s = 0.0;
        for x in xs {
            s = s + match x { Expr.number(value) => value, _ => 0.0 };
        }
        return s;
    }
    export const t = total(items);
''')
        self.assertAlmostEqual(v["t"].n, 2.0)
        self.assertEqual(dict(v["named"].fields["body"].fields)["value"].n, 5.0)


if __name__ == "__main__":
    unittest.main()
