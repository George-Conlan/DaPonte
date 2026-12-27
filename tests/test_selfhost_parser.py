"""The parser written in Da Ponte (roadmap item 178f, compiler/src/parser.dp) against the Python parser: on every .dp
file in the repository and on hand-made cases, the same syntax tree (every node, place and field, printed one way
by compiler/src/show.dp and by `printed` here) or the same first mistake. The Da Ponte parser runs natively, built by
the host C++ backend; a small file also runs on the Python evaluator."""

import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte import syntax as S
from daponte.cli import main
from daponte.cpp_host import build_program
from daponte.diagnostics import DaPonteError
from daponte.driver import check_file
from daponte.parser import parse_source
from daponte.source import SourceFile

ROOT = Path(__file__).resolve().parents[1]
SHOW = ROOT / "compiler" / "src" / "show.dp"
HAVE_GXX = shutil.which("g++") is not None

CASES = {
    "everything.dp": '''/// The root.
@test(rate: 50 Hz) export module m {
    import std.cad as cad;
    export import a.b.c as d;
    frame base;
    clock board;
    /// A constant
    const a: Length = 180 mm ± 0.15 mm;
    const b = 12 mm + 0.018 mm - 0 mm tol;
    const c = [1 [m/s^2], 2 [1/K], 3 [N*m], 4 [rad/s], 5 degC, 6 [kg*m^-2]];
    const d2 = [x * 2 for x in 0..10 if x % 2 == 0];
    const e: Map<Text, Int> = ["a": 1, "b": 2,];
    const f = [:];
    const g = if a > 1 mm { -a } else if !true { a ^ 2 } else { a };
    const h = choose in 1 m .. 2 m minimizing h subject to [h > 1 m,] with (method: grid(step: 1 cm));
    const i = choose in [1, 2, 3] maximizing i;
    const j = match o { some(x) => x, none => 0, ok(some(y)) => y, E.v(a, b: c) => 1, E.w() => 2, _ => 3 };
    const k = f(1, 2, z: 3).w[0].v;
    const l = 1_000 + 2.5e-3 + 0x;
    /// A record
    export record R<T, Q: quantity> {
        /// field doc
        x: T;
        y: Fitted<Scalar, from: bench>;
        z: Array<Length, 3>;
    }
    record P { x: Length; fn twice(self) -> Length = self.x * 2; /// member
        fn half(self) -> Length { return self.x / 2; } }
    enum E { /// first
        v(a: Int, b: Text,), w, }
    fn op(a: Int) -> Int;
    export fn go<T>(a: Int, b: Text = "x\\ty") -> Int {
        const c = 1;
        var d = c;
        d = d + 1;
        for i in 0..3 { if i > 1 { d = d * 2; } else if i == 0 { d = 0; } else { } }
        for x in [1, 2] { }
        require(d > 0, "positive", code: "SOME_CODE");
        require(true, "fine");
        io.print("x");
        return d;
    }
    /// detached
}
''',
    "local_functions.dp": '''module m {
    fn outer(a: Int) -> Int {
        const b = 2;
        fn twice(x: Int) -> Int = x * b;
        fn both(x: Int, y: Int = 1) -> Int {
            fn inner(z: Int) -> Int = twice(z) + a;
            return inner(x) + y;
        }
        if a > 0 { fn pos() -> Int = 1; }
        return both(a);
    }
}
''',
    "local_fn_no_body.dp": "module m { fn f() -> Int { fn g() -> Int } }\n",
    "export_inside.dp": "module m { fn f() -> Int { export fn g() -> Int = 1; return 0; } }\n",
    "chained.dp": "module m { const a = 1 < 2 < 3; }\n",
    # item 179g-2: the outer pattern of some(some(x)) keeps the inner name's place, as Python's parser gives it
    "nested_pattern.dp": "module m { fn f(o: Option<Option<Int>>) -> Int = match o { some(some(x)) => x, some(none) => 1, none => 0 }; }\n",
    "two_pm.dp": "module m { const a = 1 ± 2 ± 3; }\n",
    "unknown_unit.dp": "module m { const a = 3 furlongs; }\n",
    "var_module.dp": "module m { var a = 1; }\n",
    "no_return.dp": "module m { fn f() -> Int { const a = 1; } }\n",
    "early_return.dp": "module m { fn f() -> Int { return 1; const a = 2; } }\n",
    "two_roots.dp": "module m { } module n { }\n",
    "keyword_import.dp": "module m { import std.record; }\n",
    "bad_bound.dp": "module m { fn f<T: bigger>(a: T) -> T = a; }\n",
    "empty_enum.dp": "module m { enum E { } }\n",
    "positional_after.dp": "module m { const a = f(x: 1, 2); }\n",
    "lost_value.dp": "module m { fn f() -> Int { 1 + 2; return 0; } }\n",
    "bad_pattern.dp": "module m { const a = match x { 3 => 1 }; }\n",
    "unclosed.dp": "module m { const a = 1;\n",
    "lex_error.dp": "module m { const a = 1 $ 2; }\n",
    "unit_exponent.dp": "module m { const a = 1 [m^2.5]; }\n",
    "member_not_self.dp": "module m { record R { fn f(me) -> Int = 1; } }\n",
    "control_flow.dp": '''module m {
    fn f(xs: Array<Int>, g: fn(Int, Int) -> Bool, h: fn() -> Int) -> Int {
        var i = 0;
        while i < len(xs) { if xs[i] < 0 { break; } else if xs[i] == 0 { i = i + 1; continue; } i = i + 1; }
        for x in xs { if x > 9 { return x; } }
        if i > 2 { return i; } else { return 0; }
    }
    const flat = [x * y for row in grid if len(row) > 0 for x in row for y in 0..x if y > 1];
    const deep = [[x for x in row] for row in grid];
}
''',
    "break_no_semicolon.dp": "module m { fn f() -> Int { while true { break } return 1; } }\n",
    "fn_type_no_arrow.dp": "module m { fn f(g: fn(Int)) -> Int = 1; }\n",
}


def esc(t: str) -> str:
    return '"' + t.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r") + '"'


def sp(s) -> str:
    return f"{s.start} {s.end}"


def num(x: float) -> str:
    return repr(float(x))


def many(xs) -> str:
    return "(" + " ".join(xs) + ")"


def opt(x, f) -> str:
    return "-" if x is None else f(x)


def doc(node) -> str:
    d = getattr(node, "doc", None)
    return "-" if d is None else esc(d)


def unit(u) -> str:
    return f"[{u.text}|{num(u.scale)}|{','.join(str(x) for x in u.dim)}|{u.kind or ''}|{num(u.offset)}]"


def arg(a) -> str:
    return f"(arg {sp(a.span)} {opt(a.name, esc)} {expr(a.value)})"


def expr(e) -> str:
    if isinstance(e, S.NumberLit):
        v = f"int:{e.value}" if e.is_int else f"float:{num(e.value)}"
        return f"(number {sp(e.span)} {v})"
    if isinstance(e, S.QuantityLit):
        return f"(quantity {sp(e.span)} {num(e.value)} {unit(e.unit)})"
    if isinstance(e, S.BoolLit):
        return f"(bool {sp(e.span)} {'true' if e.value else 'false'})"
    if isinstance(e, S.TextLit):
        return f"(text {sp(e.span)} {esc(e.value)})"
    if isinstance(e, S.Name):
        return f"(name {sp(e.span)} {e.ident})"
    if isinstance(e, S.Member):
        return f"(member {sp(e.span)} {e.attr} {sp(e.attr_span)} {expr(e.obj)})"
    if isinstance(e, S.Call):
        return f"(call {sp(e.span)} {expr(e.callee)} {many(arg(a) for a in e.args)})"
    if isinstance(e, S.Index):
        return f"(index {sp(e.span)} {expr(e.obj)} {expr(e.index)})"
    if isinstance(e, S.ArrayLit):
        return f"(array {sp(e.span)} {many(expr(x) for x in e.items)})"
    if isinstance(e, S.MapLit):
        return f"(map {sp(e.span)} {many(f'(entry {expr(k)} {expr(v)})' for k, v in e.entries)})"
    if isinstance(e, S.Comprehension):
        return (f"({'forflat' if e.flat else 'for'} {sp(e.span)} {e.var} {sp(e.var_span)} {expr(e.elem)} {opt(e.low, expr)} {opt(e.high, expr)} "
                f"{opt(e.items, expr)} {opt(e.cond, expr)})")
    if isinstance(e, S.Unary):
        return f"(unary {sp(e.span)} {e.op} {expr(e.operand)})"
    if isinstance(e, S.Binary):
        return f"(binary {sp(e.span)} {e.op} {expr(e.left)} {expr(e.right)})"
    if isinstance(e, S.Toleranced):
        return (f"(tol {sp(e.span)} {'true' if e.symmetric else 'false'} {expr(e.nominal)} {expr(e.minus)} "
                f"{expr(e.plus)})")
    if isinstance(e, S.NoneLit):
        return f"(none {sp(e.span)})"
    if isinstance(e, S.Match):
        return f"(match {sp(e.span)} {expr(e.subject)} {many(f'(arm {sp(a.span)} {pattern(a.pattern)} {expr(a.body)})' for a in e.arms)})"
    if isinstance(e, S.IfExpr):
        return f"(if {sp(e.span)} {expr(e.cond)} {expr(e.then)} {expr(e.otherwise)})"
    if isinstance(e, S.Choose):
        options = "-" if e.options is None else many(expr(x) for x in e.options)
        return (f"(choose {sp(e.span)} {opt(e.low, expr)} {opt(e.high, expr)} {options} {opt(e.direction, esc)} "
                f"{opt(e.objective, expr)} {many(expr(x) for x in e.constraints)} {many(arg(a) for a in e.settings)})")
    raise AssertionError(type(e))


def pattern(p) -> str:
    fields = "-" if p.fields is None else many(f"(field {n} {sp(s)} {pattern(q)})" for n, s, q in p.fields)
    return (f"(pattern {sp(p.span)} {p.kind} {opt(p.bind, esc)} {opt(p.bind_span, sp)} {opt(p.variant, expr)} "
            f"{opt(p.sub, pattern)} {fields})")


def type_expr(t) -> str:
    args = many(type_expr(a) if isinstance(a, S.TypeExpr) else expr(a) for a in t.args)
    return f"(type {sp(t.span)} {t.name} {args} {many(f'{k}={v}' for k, v in t.named.items())})"


def stmts(ss) -> str:
    return many(stmt(s) for s in ss)


def stmt(s) -> str:
    kind = type(s).__name__
    if isinstance(s, S.LocalConst):
        return f"(local {sp(s.span)} {s.name} {'true' if s.mutable else 'false'} {opt(s.type_expr, type_expr)} {expr(s.value)})"
    if isinstance(s, S.Assign):
        return f"(assign {sp(s.span)} {s.name} {sp(s.name_span)} {expr(s.value)})"
    if isinstance(s, S.ForStmt):
        return (f"(loop {sp(s.span)} {s.var} {sp(s.var_span)} {opt(s.low, expr)} {opt(s.high, expr)} "
                f"{opt(s.items, expr)} {stmts(s.body)})")
    if isinstance(s, S.IfStmt):
        return f"(branch {sp(s.span)} {expr(s.cond)} {stmts(s.then)} {opt(s.otherwise, stmts)})"
    if kind == "Require":
        return f"(require {sp(s.span)} {expr(s.cond)} {expr(s.why)} {opt(s.code, esc)} {opt(s.code_span, sp)})"
    if kind == "CallStmt":
        return f"(callstmt {sp(s.span)} {expr(s.call)})"
    if isinstance(s, S.Fn):
        return f"(localfn {decl(s)})"
    if isinstance(s, S.WhileStmt):
        return f"(while {sp(s.span)} {expr(s.cond)} {stmts(s.body)})"
    if isinstance(s, S.ReturnStmt):
        return f"(return {sp(s.span)} {expr(s.value)})"
    if isinstance(s, S.BreakStmt):
        return f"(break {sp(s.span)})"
    if isinstance(s, S.ContinueStmt):
        return f"(continue {sp(s.span)})"
    raise AssertionError(kind)


def body(b) -> str:
    if b is None:
        return "-"
    if isinstance(b, S.Block):
        return f"(block {sp(b.span)} {stmts(b.stmts)} {opt(b.result, expr)})"
    return f"(exprbody {expr(b)})"


def field(f) -> str:
    return f"(field {sp(f.span)} {f.name} {type_expr(f.type_expr)} {doc(f)})"


def tparam(p) -> str:
    return f"(tparam {sp(p.span)} {p.name} {p.bound})"


def head(d) -> str:
    return f"{sp(d.span)} {d.name} {sp(d.name_span)} {'true' if d.exported else 'false'} {doc(d)}"


def decl(d) -> str:
    if isinstance(d, S.Module):
        anns = many(f"(annotation {sp(a.span)} {a.name} {many(arg(x) for x in a.args)})" for a in d.annotations)
        return f"(module {head(d)} {anns} {many(decl(x) for x in d.decls)})"
    if isinstance(d, S.Import):
        return f"(import {head(d)} {many(d.path)})"
    if isinstance(d, S.Const):
        return f"(const {head(d)} {opt(d.type_expr, type_expr)} {expr(d.value)})"
    if isinstance(d, S.Fn):
        params = many(f"(param {sp(p.span)} {p.name} {type_expr(p.type_expr)} {opt(p.default, expr)})" for p in d.params)
        return f"(fn {head(d)} {params} {type_expr(d.ret)} {body(d.body)} {many(tparam(p) for p in d.tparams)})"
    if isinstance(d, S.RecordDecl):
        return (f"(record {head(d)} {many(field(f) for f in d.fields)} {many(tparam(p) for p in d.tparams)} "
                f"{many(decl(m) for m in d.members)})")
    if isinstance(d, S.EnumDecl):
        vs = many(f"(variant {sp(v.span)} {v.name} {doc(v)} {many(field(f) for f in v.fields)})" for v in d.variants)
        return f"(enum {head(d)} {vs})"
    if isinstance(d, S.FrameDecl):
        return f"(frame {head(d)} {d.kind})"
    raise AssertionError(type(d))


def printed(path: Path) -> list[str]:
    """The Python parser's tree of a file, printed as show.dp prints the Da Ponte parser's."""
    text = path.read_text(encoding="utf-8")
    try:
        mod = parse_source(SourceFile(str(path), text))
    except DaPonteError as err:
        d = err.diagnostic
        return [f"FILE {path}", f"ERROR {d.code} {d.span.start} {d.span.end} {esc(d.message)}"]
    detached = [f"(detached {w.span.start} {w.span.end})" for w in mod.warnings]
    return [f"FILE {path}"] + (decl(mod) + "\n" + "\n".join(detached)).split("\n")


def all_vey_files() -> list[Path]:
    skip = {"build", ".git", "node_modules"}
    return sorted(p for p in ROOT.rglob("*.dp") if not (set(p.relative_to(ROOT).parts) & skip))


@unittest.skipUnless(HAVE_GXX, "needs g++")
class ParserInDaPonte(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        r = check_file(str(SHOW))
        assert r.ok, [d.render() for d in r.diags.items]
        cls.exe = build_program(r, Path(cls.tmp) / "build", "show")
        cls.cases = []
        for name, text in CASES.items():
            p = Path(cls.tmp) / name
            p.write_bytes(text.encode("utf-8"))
            cls.cases.append(p)

    def native(self, files: list[Path]) -> list[str]:
        out = Path(self.tmp) / "trees.txt"
        got = []
        for k in range(0, len(files), 200):  # a batch at a time: Windows caps a command line at 32767 characters
            subprocess.run([str(self.exe), str(out), *map(str, files[k:k + 200])], check=True)
            got += out.read_text(encoding="utf-8").split("\n")[:-1]
        return got

    def assert_same(self, files: list[Path]):
        want = [line for f in files for line in printed(f)]
        got = self.native(files)
        for k, (a, b) in enumerate(zip(want, got)):
            if a != b:
                at = next(i for i in range(min(len(a), len(b)) + 1) if a[i:i + 1] != b[i:i + 1])
                self.fail(f"line {k}, character {at}:\nPython ...{a[max(0, at - 150):at + 150]}\n"
                          f"Da Ponte  ...{b[max(0, at - 150):at + 150]}")
        self.assertEqual(len(got), len(want))

    def test_hand_made_cases(self):
        self.assert_same(self.cases)

    def test_every_vey_file_in_the_repository(self):
        files = all_vey_files()
        self.assertGreater(len(files), 50)
        self.assert_same(files)

    def test_on_the_python_evaluator_too(self):
        out = Path(self.tmp) / "py_trees.txt"
        small = next(p for p in self.cases if p.name == "chained.dp")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = main(["run", str(SHOW), str(out), str(small), str(ROOT / "examples" / "controller_math.dp")])
        self.assertEqual(rc, 0)
        self.assertEqual(out.read_text(encoding="utf-8").split("\n")[:-1],
                         printed(small) + printed(ROOT / "examples" / "controller_math.dp"))


if __name__ == "__main__":
    unittest.main()
