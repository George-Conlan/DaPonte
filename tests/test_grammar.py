"""Grammar freeze (roadmap item 22): the published grammar (spec 5.5) and the parser agree.

- every keyword, punctuation token and contextual word of the lexer appears in the grammar;
- every grammar rule has examples here that parse, so a rule cannot be added without them;
- precedence and associativity are checked by tree shape;
- malformed inputs are rejected with a diagnostic, never parsed into something else.
"""

import re
import unittest
from pathlib import Path

import helpers  # noqa: F401  (adds src to sys.path)

from daponte import lexer
from daponte.diagnostics import DaPonteError
from daponte.parser import parse_expression, parse_source
from daponte.source import SourceFile
from daponte.syntax import (Binary, Call, Choose, IfExpr, Index, Match, Member, Name, NoneLit, NumberLit, QuantityLit,
                          TextLit, Toleranced, Unary)

ROOT = Path(__file__).resolve().parents[1]
MARK = "(* daponte-grammar: robotics-1 *)"


def grammar_text() -> str:
    spec = (ROOT / "DaPonte_Unified_Robotics_Specification.md").read_text(encoding="utf-8")
    start = spec.index(MARK)
    return spec[start:spec.index("```", start)]


def rules(text: str) -> list[str]:
    return re.findall(r"^([a-z_]+)\s+=", text, flags=re.M)


def terminals(text: str) -> set[str]:
    return set(re.findall(r'"([^"]+)"', text)) | set(re.findall(r"'([^']+)'", text))


def expr(src: str):
    return parse_expression(SourceFile("<expr>", src))


def module(body: str):
    return parse_source(SourceFile("<test>", "module m {\n" + body + "\n}\n"))


def stmt(body: str):
    return module("fn f() -> Int {\n" + body + "\nreturn 0;\n}")


def sx(e) -> str:
    """A compact tree for precedence checks."""
    if isinstance(e, Binary):
        return f"({e.op} {sx(e.left)} {sx(e.right)})"
    if isinstance(e, Unary):
        return f"({e.op} {sx(e.operand)})"
    if isinstance(e, Toleranced):
        return f"(± {sx(e.nominal)} +{sx(e.plus)} -{sx(e.minus)})"
    if isinstance(e, NumberLit):
        return str(e.value)
    if isinstance(e, QuantityLit):
        return f"{e.value:g}{e.unit.text}"
    if isinstance(e, Name):
        return e.ident
    if isinstance(e, Member):
        return f"(. {sx(e.obj)} {e.attr})"
    if isinstance(e, Index):
        return f"([] {sx(e.obj)} {sx(e.index)})"
    if isinstance(e, Call):
        return f"(call {sx(e.callee)}" + "".join(" " + (f"{a.name}=" if a.name else "") + sx(a.value) for a in e.args) + ")"
    return type(e).__name__


# Examples for every rule: how to parse them, and source that must be accepted.
EXAMPLES = {
    "comment": ("module", "// a comment\n# another\nconst a = 1; // trailing"),
    "doc_comment": ("module", "/// The reach.\nconst a = 1 mm;"),
    "block_comment": ("module", ["/* off */ const a = 1;", "/* off /* nested */ still off */\nconst a = 1;"]),
    "identifier": ("expr", ["_x", "µm2", "forearm_length"]),
    "ident_start": ("expr", ["_a", "µ", "Z"]),
    "keyword": ("expr", ["true", "false", "none"]),
    "contextual": ("module", "frame tool;\nclock board;\nconst tol = 1;\nconst in = 2;\nconst with = tol + in;"),
    "int_literal": ("expr", ["0", "1_000", "42"]),
    "real_literal": ("expr", ["1.5", "1e3", "2.5E-3", "1_000.000_1"]),
    "fraction": ("expr", ["0.25"]),
    "exponent": ("expr", ["1e+6", "3E2"]),
    "text_literal": ("expr", ['"hello"', '""', '"with \\"quotes\\""']),
    "escape": ("expr", ['"a\\nb\\tc\\\\d"', '"a\\rb"', '"caf\\u{e9}"']),
    "hex_digit": ("expr", ['"\\u{1F44D}"', '"\\u{aB0}"']),
    "file": ("file", "/// Docs.\nexport @library module lib { export const a = 1; }"),
    "module_decl": ("module", "module inner { }\nexport @mechanics module mech { }"),
    "annotation": ("file", "@fabricate(process: cnc) module mill { }"),
    "declaration": ("module", "export const a = 1;\nimport std.cad as cad;"),
    "import_decl": ("module", "import self.parts as p;\nimport std.cad;"),
    "const_decl": ("module", "const a = 1;\nconst b: Length = 2 mm;"),
    "frame_decl": ("module", "frame base;\nexport clock board;"),
    "function_decl": ("module", "fn f(x: Length) -> Length = x;\nfn g<T>(xs: Array<T>) -> T { return xs[0]; }\nfn h(x: Length) -> Length;"),
    "record_decl": ("module", "record Pair<T> { a: T; b: T; }\nrecord Empty { }"),
    "field": ("module", "record R { /// docs\n x: Length; }"),
    "enum_decl": ("module", "enum Mode { hold, track, }\nenum One { only }"),
    "variant": ("module", "enum E { /// first\n a, b }\nenum X { n(v: Scalar), pair(a: X, b: X,), z }"),
    "variant_field": ("module", "enum X { n(v: Scalar, w: Array<X>), z }"),
    "generic_params": ("module", "fn f<T, Q: quantity, F: frame,>(a: T, b: Q, p: Point<F>) -> T = a;"),
    "generic_param": ("module", "fn f<Q: quantity>(a: Q) -> Q = a;"),
    "parameters": ("module", "fn f(a: Int, b: Int = 2,) -> Int = a + b;"),
    "parameter": ("module", "fn f(a: Length = 3 mm) -> Length = a;"),
    "type": ("module", "const a: Array<Option<Result<Length, Text>>> = [];\nconst b: Fitted<Scalar, from: bench> = 1;"),
    "type_arg": ("module", "const a: Point<base> = p;\nconst b: Fitted<Scalar, from: sim> = 1;"),
    "qualified_name": ("module", "import a.b.c as d;\nconst x: m.Inner.T = y;"),
    "word_path": ("module", "import std.record as rec;\n@record module r { }"),
    "word": ("module", "@test module t { }\n@record module r { }"),
    "block": ("module", "fn f() -> Int {\n const a = 1;\n return a;\n}"),
    "nested_block": ("stmt", "if true { const a = 1; }"),
    "statement": ("stmt", "var a = 1;\na = 2;"),
    "local_decl": ("stmt", "const a: Int = 1;\nvar b = 2;"),
    "local_fn": ("stmt", "fn twice(x: Int) -> Int = x * 2;\nfn sum(a: Int, b: Int) -> Int { return a + b; }"),
    "assignment": ("stmt","var a = 1;\na = a + 1;"),
    "call_stmt": ("stmt", "io.print(\"x\");\nf(1, 2);"),
    "if_stmt": ("stmt", "if a { } else if b { } else { }"),
    "for_stmt": ("stmt", "for i in 0..3 { }\nfor x in xs { }"),
    "while_stmt": ("stmt", "while a < 3 { }\nwhile true { break; }"),
    "return_stmt": ("stmt", "if a { return 1; }"),
    "loop_control": ("stmt", "for i in 0..3 { if i == 1 { continue; } if i == 2 { break; } }"),
    "fn_type": ("module", "fn twice(f: fn(Length) -> Length, x: Length) -> Length = f(f(x));\n"
                          "record R { pick: fn() -> Int; both: fn(Int, Text) -> Bool; }"),
    "comp_for": ("expr", ["[x for row in grid for x in row if x > 0]", "[i for i in 0..3]"]),
    "expression": ("expr", ["a || b && c"]),
    "or_expr": ("expr", ["a || b || c"]),
    "and_expr": ("expr", ["a && b"]),
    "equality": ("expr", ["a == b", "a != b"]),
    "comparison": ("expr", ["a < b", "a <= b", "a > b", "a >= b"]),
    "toleranced": ("expr", ["180 mm ± 0.15 mm", "180 mm +/- 0.15 mm", "12 mm + 0.018 mm - 0 mm tol"]),
    "additive": ("expr", ["a + b - c"]),
    "multiplicative": ("expr", ["a * b / c", "a % b * c"]),
    "unary": ("expr", ["-a", "!b", "--a"]),
    "power": ("expr", ["a ^ 2", "(2 m) ^ 3", "a ^ -1"]),
    "postfix": ("expr", ["a.b.c(1)[2]", "f(x)(y)"]),
    "arguments": ("expr", ["f(1, 2, z: 3,)"]),
    "argument": ("expr", ["f(x: 1)"]),
    "named_args": ("file", "@control(rate: 500 Hz, profile: rt,) module c { }"),
    "primary": ("expr", ["(a)", "[1, 2,]", "[]", "none", "true"]),
    "list_literal": ("expr", ["[1 mm, 2 mm]", "[]", "[[i * j for j in 0..3] for i in 0..3]"]),
    "number": ("expr", ["180 mm", "50 [mm/s]", "3"]),
    "unit": ("expr", ["90 deg", "9.81 [m/s^2]", "0.5 [N*m]"]),
    "unit_factor": ("expr", ["1 [m*s^-2]"]),
    "if_expr": ("expr", ["if a { 1 } else if b { 2 } else { 3 }"]),
    "match_expr": ("expr", ["match o { some(x) => x, none => 0, }", "match m { Mode.hold => 1, _ => 2 }"]),
    "arm": ("expr", ["match r { ok(v) => v, err(_) => 0 }"]),
    "pattern": ("expr", ["match x { none => 1, _ => 2 }", "match x { a.B.c => 1, _ => 2 }",
                         "match x { E.pair(a, b: E.n(v),) => 1, E.n() => 2, _ => 3 }"]),
    "field_pattern": ("expr", ["match x { E.pair(a, b: y) => 1, E.pair(a: some(_)) => 2, _ => 3 }"]),
    "choose_expr": ("module", "const a = choose in 1 m .. 2 m minimizing a subject to [a > 1 m,] "
                              "with (method: grid(step: 1 cm));\nconst b = choose in [1, 2] maximizing b;"),
}

REJECTED = [
    ("expr", "a < b < c"),                          # chained comparison
    ("expr", "1 m ± 1 mm ± 1 mm"),                  # second ± needs parentheses
    ("expr", "1 mm + 2 mm tol"),                    # malformed asymmetric tolerance
    ("expr", "if a { 1 }"),                         # an if expression needs else
    ("expr", "3 furlongs"),                         # unknown unit
    ("expr", "f(a: 1, 2)"),                         # positional after named
    ("expr", '"unterminated'),
    ("expr", '"\\q"'),                              # unknown escape (item 179d)
    ("expr", '"\\u{D800}"'),                        # a surrogate is not a character
    ("expr", '"\\u{1234567}"'),                     # seven hex digits
    ("expr", "1e400"),                              # does not fit a double
    ("expr", "1e-400"),                             # nonzero, but would be 0
    ("module", "var a = 1;"),                       # var only in function bodies
    ("stmt", "while a { break }"),                 # break needs its semicolon
    ("module", "fn f(g: fn(Int) Int) -> Int = 1;"),  # a function type needs its ->
    ("module", "fn f<>() -> Int = 1;"),
    ("module", "fn f<T: number>(x: T) -> T = x;"),
    ("module", "enum E { }"),
    ("file", "module a { } module b { }"),
    ("file", "/* never closed */ /* module a { }"),
]


def parse(kind: str, src: str):
    if kind == "expr":
        return expr(src)
    if kind == "stmt":
        return stmt(src)
    if kind == "file":
        return parse_source(SourceFile("<test>", src))
    return module(src)


class Grammar(unittest.TestCase):
    def setUp(self):
        self.text = grammar_text()
        self.rules = rules(self.text)
        self.terms = terminals(self.text)

    def test_every_token_is_in_the_grammar(self):
        missing = [k for k in lexer.KEYWORDS if k not in self.terms]
        self.assertEqual(missing, [], "keywords missing from the published grammar")
        missing = [p for p in lexer.PUNCT if p not in self.terms]
        self.assertEqual(missing, [], "punctuation missing from the published grammar")
        for word in ("frame", "clock", "quantity", "in", "tol", "to", "minimizing", "maximizing", "subject", "with",
                     "some", "ok", "err", "_"):
            self.assertIn(word, self.terms)

    def test_rules_are_defined_once_and_used(self):
        self.assertEqual(len(self.rules), len(set(self.rules)), "a rule is defined twice")
        body = self.text
        for r in self.rules:
            if r in ("file",):
                continue
            uses = len(re.findall(rf"\b{r}\b", body))
            self.assertGreaterEqual(uses, 2, f"rule '{r}' is defined but never used")

    def test_every_rule_has_examples_that_parse(self):
        self.assertEqual(sorted(set(self.rules) - set(EXAMPLES)), [], "rules without examples")
        self.assertEqual(sorted(set(EXAMPLES) - set(self.rules)), [], "examples for rules that do not exist")
        for rule, (kind, srcs) in EXAMPLES.items():
            for src in ([srcs] if isinstance(srcs, str) else srcs):
                try:
                    parse(kind, src)
                except DaPonteError as err:
                    self.fail(f"{rule}: {src!r} did not parse: {err.diagnostic.message}")

    def test_precedence_and_associativity(self):
        cases = {
            "a || b && c == d": "(|| a (&& b (== c d)))",
            "a == b < c": "(== a (< b c))",
            "a < b + c * d": "(< a (+ b (* c d)))",
            "a - b - c": "(- (- a b) c)",
            "a / b * c": "(* (/ a b) c)",
            "-a ^ 2": "(- (^ a 2))",
            "a ^ b ^ c": "(^ a (^ b c))",
            "-a.b[1](c)": "(- (call ([] (. a b) 1) c))",
            "a + b ± c": "(± (+ a b) +c -c)",
            "a ± b < c": "(< (± a +b -b) c)",
            "1 + 2 - 3 tol": "(± 1 +2 -3)",
            "!a && b": "(&& (! a) b)",
            "2 * 3 mm": "(* 2 3mm)",
        }
        for src, want in cases.items():
            self.assertEqual(sx(expr(src)), want, src)

    def test_expression_forms(self):
        self.assertIsInstance(expr("if a { 1 } else { 2 }"), IfExpr)
        self.assertIsInstance(expr("match a { _ => 1 }"), Match)
        self.assertIsInstance(expr("none"), NoneLit)
        self.assertIsInstance(expr('"x"'), TextLit)
        self.assertIsInstance(expr("3"), NumberLit)
        self.assertTrue(expr("3").is_int)
        self.assertFalse(expr("3.0").is_int)
        m = module("const a = choose in 1 m .. 2 m;").decls[0]
        self.assertIsInstance(m.value, Choose)

    def test_rejected(self):
        for kind, src in REJECTED:
            with self.assertRaises(DaPonteError, msg=src):
                parse(kind, src)


if __name__ == "__main__":
    unittest.main()
