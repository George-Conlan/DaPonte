"""JavaScript backend: the typed IR as one ES module, for web pages, dashboards and simulators in the browser.

Like the C++ and Java backends it takes the device subset (`daponte compile --target js`): records become plain
objects, enums frozen objects of numbers, constants `export const`, functions `export function`, and each @control
module a `<module>_controller` class with `state` and `step(input)`. Quantities are numbers in SI units (m, kg, s,
rad). Int is a BigInt kept to 64 bits: an overflow, a division by zero, an index out of range or a function of a
number outside its domain calls `fault(...)`, which records it in `DaPonte.lastFault` (and calls `DaPonte.onFault` if
the page set one) and carries on with a safe value, the same as the C++ runtime on a board. JavaScript needs no
types, so generic functions and records, Option, Result and `match` are all translated.
"""

from __future__ import annotations

from . import ir


def jname(qualified: str) -> str:
    return ir.safe_name(qualified.replace(".", "__"))


safe = ir.safe_name


RUNTIME = """// ---- runtime: faults never throw; they are recorded and the code carries on with a safe value
export const DaPonte = { lastFault: null, faults: 0, onFault: null };
function fault(what) {
    DaPonte.lastFault = what;
    DaPonte.faults += 1;
    if (DaPonte.onFault) DaPonte.onFault(what);
}
const I_MIN = -(2n ** 63n), I_MAX = 2n ** 63n - 1n;
function ichk(r) { if (r < I_MIN || r > I_MAX) { fault("Int overflow"); return 0n; } return r; }
function iadd(a, b) { return ichk(a + b); }
function isub(a, b) { return ichk(a - b); }
function imul(a, b) { return ichk(a * b); }
function ineg(a) { return ichk(-a); }
function iabs(a) { return a < 0n ? ineg(a) : a; }
function ipow(a, n) { let r = 1n; for (let k = 0n; k < n; k++) r = imul(r, a); return r; }
function ishl(a, n) { if (n < 0n || n > 63n) { fault("shift out of range"); return 0n; } let r = a; for (let k = 0n; k < n; k++) r = imul(r, 2n); return r; }
function ishr(a, n) { if (n < 0n || n > 63n) { fault("shift out of range"); return 0n; } return a >> n; }
function toInt(x) { if (!(x >= -9223372036854775808 && x < 9223372036854775808)) { fault("Int overflow"); return 0n; } return BigInt(Math.trunc(x)); }
function iround(x) { const a = Math.abs(x), w = Math.floor(a), r = a - w >= 0.5 ? w + 1 : w; return toInt(x < 0 ? -r : r); }
function ifloor(x) { return toInt(Math.floor(x)); }
function iceil(x) { return toInt(Math.ceil(x)); }
function imod(a, b) { if (b === 0n) { fault("remainder of a division by zero"); return 0n; } const r = a % b; return (r !== 0n && ((r < 0n) !== (b < 0n))) ? r + b : r; }
function mod(a, b) { if (b === 0) { fault("remainder of a division by zero"); return 0; } const r = a % b; return (r !== 0 && ((r < 0) !== (b < 0))) ? r + b : r; }
function vmax(a, b) { return a > b ? a : b; }
function vmin(a, b) { return a < b ? a : b; }
function div(a, b) { if (b === 0) { fault("division by zero"); return 0; } return a / b; }
function at(list, i) {
    if (i < 0n || i >= BigInt(list.length)) { fault("list index out of range"); return list.length > 0 ? list[0] : undefined; }
    return list[Number(i)];
}
function finite(r, what) { if (!Number.isFinite(r)) { fault(what); return 0; } return r; }
function fsqrt(x) { if (x < 0) { fault("sqrt of a negative value"); return 0; } return Math.sqrt(x); }
function fpow(x, k) {
    if ((x === 0 && k < 0) || (x < 0 && k !== Math.floor(k))) { fault("power with no finite real result"); return 0; }
    return finite(Math.pow(x, k), "power produced a non-finite result");
}
function ftan(x) { if (Math.abs(Math.cos(x)) < 1e-12) { fault("tan of an odd multiple of 90 deg is infinite"); return 0; } return Math.tan(x); }
function fasin(x) { if (x < -1 || x > 1) { fault("asin of a value outside -1 to 1"); return 0; } return Math.asin(x); }
function facos(x) { if (x < -1 || x > 1) { fault("acos of a value outside -1 to 1"); return 0; } return Math.acos(x); }
function fexp(x) { return finite(Math.exp(x), "exp produced a non-finite result"); }
function fln(x) { if (x <= 0) { fault("ln of a value that is not positive"); return 0; } return Math.log(x); }
"""

NUM_FNS = {"sqrt": "fsqrt", "sin": "Math.sin", "cos": "Math.cos", "pow": "fpow", "tan": "ftan", "asin": "fasin",
           "acos": "facos", "atan": "Math.atan", "atan2": "Math.atan2", "exp": "fexp", "ln": "fln",
           "log": "fln", "log10": "Math.log10", "cbrt": "Math.cbrt", "round": "iround", "floor": "ifloor", "ceil": "iceil"}
INT_FNS = {"ipow": "ipow", "shift_left": "ishl", "shift_right": "ishr"}


class JsGen:
    def __init__(self, prog: ir.Program):
        self.p = prog
        self.tmp = 0
        self.locals: dict = {}

    # ---- values of one kind where another is wanted: an Int where a Scalar is expected becomes a Number

    def to(self, x: ir.IRExpr, want: ir.IRType | None) -> str:
        s = self.e(x)
        if want is not None and want.kind == "num" and x.type.kind == "int":
            return f"Number({s})"
        return s

    def lit(self, x: ir.Lit) -> str:
        if isinstance(x.value, bool):
            return "true" if x.value else "false"
        if x.type.kind == "msg":
            return str(int(x.value))
        if x.type.kind == "int":
            return f"{int(x.value)}n"
        v = float(x.value)
        if v != v:
            return "NaN"
        if v in (float("inf"), float("-inf")):
            return "Infinity" if v > 0 else "-Infinity"
        return repr(v)

    def e(self, x: ir.IRExpr) -> str:
        if isinstance(x, ir.Lit):
            return self.lit(x)
        if isinstance(x, ir.Local):
            return safe(x.name)
        if isinstance(x, ir.Global):
            return jname(x.qualified)
        if isinstance(x, ir.CallFn):
            fn = self.p.functions.get(x.qualified)
            params = [t for _, t in fn.params] if fn is not None else [None] * len(x.args)
            return f"{jname(x.qualified)}(" + ", ".join(self.to(a, t) for a, t in zip(x.args, params)) + ")"
        if isinstance(x, ir.Builtin):
            if x.name in ("bit_and", "bit_or", "bit_xor"):
                op = {"bit_and": "&", "bit_or": "|", "bit_xor": "^"}[x.name]
                return f"({self.e(x.args[0])} {op} {self.e(x.args[1])})"
            if x.name in INT_FNS:
                return f"{INT_FNS[x.name]}(" + ", ".join(self.e(a) for a in x.args) + ")"
            if x.name == "abs":
                return f"iabs({self.e(x.args[0])})" if x.type.kind == "int" else f"Math.abs({self.to(x.args[0], ir.NUMBER)})"
            if x.name in ("min", "max"):  # in the result's type, so an Int and a number compare as numbers
                return f"v{x.name}(" + ", ".join(self.to(v, x.type) for v in x.args) + ")"
            return f"{NUM_FNS[x.name]}(" + ", ".join(self.to(a, ir.NUMBER) for a in x.args) + ")"
        if isinstance(x, ir.BinOp):
            lt, rt = x.left.type.kind, x.right.type.kind
            if x.op == "/":
                return f"div({self.to(x.left, ir.NUMBER)}, {self.to(x.right, ir.NUMBER)})"
            if x.type.kind == "int" and x.op in ("+", "-", "*", "%"):
                fn = {"+": "iadd", "-": "isub", "*": "imul", "%": "imod"}[x.op]
                return f"{fn}({self.e(x.left)}, {self.e(x.right)})"
            mixed = ir.NUMBER if {lt, rt} == {"int", "num"} or x.type.kind == "num" else None
            a, b = self.to(x.left, mixed), self.to(x.right, mixed)
            if x.op == "%":
                return f"mod({a}, {b})"
            op = {"==": "===", "!=": "!=="}.get(x.op, x.op)
            return f"({a} {op} {b})"
        if isinstance(x, ir.UnOp):
            if x.op == "-" and x.type.kind == "int":
                return f"ineg({self.e(x.operand)})"
            return f"({x.op}{self.e(x.operand)})"
        if isinstance(x, ir.Cond):
            return f"({self.e(x.cond)} ? {self.to(x.then, x.type)} : {self.to(x.otherwise, x.type)})"
        if isinstance(x, ir.MakeRecord):  # each field as its record declares it
            decl = self.p.records.get(x.type.name)
            types = dict(decl.fields) if decl is not None else {}
            return "{ " + ", ".join(f"{safe(n)}: {self.to(v, types.get(n))}" for n, v in x.fields) + " }"
        if isinstance(x, ir.GetField):
            return f"{self.e(x.obj)}.{safe(x.field)}"
        if isinstance(x, ir.MakeArray):
            return "[" + ", ".join(self.to(i, x.type.elem) for i in x.items) + "]"
        if isinstance(x, ir.GetIndex):
            return f"at({self.e(x.obj)}, {self.e(x.index)})"
        if isinstance(x, ir.Variant):
            return f"{jname(x.type.name)}.{safe(x.variant)}"
        if isinstance(x, ir.MakeOption):
            if x.value is None:
                return "{ has: false, value: undefined }"
            return f"{{ has: true, value: {self.to(x.value, x.type.elem)} }}"
        if isinstance(x, ir.MakeResult):
            if x.ok:
                return f"{{ ok: true, value: {self.to(x.value, x.type.elem)}, error: undefined }}"
            return f"{{ ok: false, value: undefined, error: {self.to(x.value, x.type.err)} }}"
        if isinstance(x, ir.MatchExpr):
            return self.match(x)
        raise AssertionError(x)

    def match(self, x: ir.MatchExpr) -> str:
        """match -> (() => { const m = subject; if (case) { return arm; } ... })()"""
        self.tmp += 1
        m = f"daponte_m{self.tmp}"
        parts = [f"(() => {{ const {m} = {self.e(x.subject)};"]
        for i, (kind, bind, variant, body) in enumerate(x.arms):
            bound = ""
            if bind is not None:
                bound = f"const {safe(bind)} = {m}.{'error' if kind == 'err' else 'value'}; "
            ret = f"{bound}return {self.to(body, x.type)};"
            if i == len(x.arms) - 1 or kind == "wild":
                parts.append(ret)  # the match is exhaustive, so the last arm needs no test
                break
            cond = {"some": f"{m}.has", "none": f"!{m}.has", "ok": f"{m}.ok", "err": f"!{m}.ok"}.get(kind)
            if cond is None:
                cond = f"{m} === {jname(x.subject.type.name)}.{safe(variant)}"
            parts.append(f"if ({cond}) {{ {ret} }}")
        parts.append("})()")
        return " ".join(parts)

    # ---- statements

    def stmts(self, ss: list, ind: str) -> list[str]:
        out = []
        for s in ss:
            if isinstance(s, ir.Let):
                self.locals[s.name] = s.type
                q = "let" if s.mutable else "const"
                out.append(f"{ind}{q} {safe(s.name)} = {self.to(s.value, s.type)};")
            elif isinstance(s, ir.Set):
                out.append(f"{ind}{safe(s.name)} = {self.to(s.value, self.locals.get(s.name))};")
            elif isinstance(s, ir.ForRange):
                self.tmp += 1
                k = f"daponte_i{self.tmp}"
                out.append(f"{ind}for (let {k} = {self.e(s.low)}; {k} < {self.e(s.high)}; ++{k}) {{")
                out.append(f"{ind}    const {safe(s.var)} = {k};")
                out += self.stmts(s.body, ind + "    ")
                out.append(f"{ind}}}")
            elif isinstance(s, ir.ForEach):
                out.append(f"{ind}for (const {safe(s.var)} of {self.e(s.items)}) {{")
                out += self.stmts(s.body, ind + "    ")
                out.append(f"{ind}}}")
            elif isinstance(s, ir.IfThen):
                out.append(f"{ind}if ({self.e(s.cond)}) {{")
                out += self.stmts(s.then, ind + "    ")
                if s.otherwise is not None:
                    out.append(f"{ind}}} else {{")
                    out += self.stmts(s.otherwise, ind + "    ")
                out.append(f"{ind}}}")
            elif isinstance(s, ir.While):
                out.append(f"{ind}while ({self.e(s.cond)}) {{")
                out += self.stmts(s.body, ind + "    ")
                out.append(f"{ind}}}")
            elif isinstance(s, ir.Return):
                out.append(f"{ind}return {self.to(s.value, self.ret)};")
            elif isinstance(s, ir.Break):
                out.append(f"{ind}break;")
            elif isinstance(s, ir.Continue):
                out.append(f"{ind}continue;")
        return out

    def generate(self, title: str) -> str:
        out = [f"// {title}: generated by Da Ponte from the .dp source. Edit the source, not this file.",
               "// Quantities are numbers in SI units (m, kg, s, rad); Int is a BigInt, kept to 64 bits.",
               "", RUNTIME]
        for name, et in self.p.enums.items():
            items = ", ".join(f"{safe(v)}: {i}" for i, v in enumerate(et.variants))
            out += [f"export const {jname(name)} = Object.freeze({{ {items} }});"]
        if self.p.enums:
            out.append("")
        for name, fn in self.p.functions.items():
            self.locals = {n: t for n, t in fn.params}
            params = ", ".join(safe(n) for n, _ in fn.params)
            self.ret = fn.ret
            body = self.stmts(fn.body, "    ")
            out += [f"/** {line} */" for line in fn.doc.splitlines()[:1]]
            out += [f"export function {jname(name)}({params}) {{"] + body
            out += ([f"    return {self.to(fn.result, fn.ret)};"] if fn.result is not None else []) + ["}", ""]
        self.locals = {}
        for name, c in self.p.constants.items():
            out.append(f"export const {jname(name)} = {self.to(c.value, c.type)};")
        out.append("")
        for c in self.p.controllers:
            if c.tick.qualified not in self.p.functions:
                continue
            out += [f"/** Controller {c.module}: declared rate {c.rate:g} Hz (a request; the page sets the timing). */",
                    f"export class {c.module}_controller {{",
                    f"    static RATE_HZ = {c.rate!r};",
                    f"    static PERIOD_S = {1.0 / c.rate!r};"]
            if c.max_age is not None:
                out.append(f"    static MAX_INPUT_AGE_S = {c.max_age!r};")
            out += [f"    state = {jname(c.initial.qualified)};",
                    "    step(input) {"]
            if c.max_age is not None:
                out.append(f"        const s = input.age > {c.module}_controller.MAX_INPUT_AGE_S"
                           f" ? {jname(c.on_stale.qualified)}(this.state) : {jname(c.tick.qualified)}(this.state, input);")
            else:
                out.append(f"        const s = {jname(c.tick.qualified)}(this.state, input);")
            out += ["        this.state = s.state;", "        return s;", "    }", "}", ""]
        for name, (reason, span) in self.p.skipped.items():
            where = f" [{span.location()}]" if span is not None else ""
            out.append(f"// not compiled (host only): {name}: {reason}{where}")
        return "\n".join(out).rstrip("\n") + "\n"


def generate(prog: ir.Program, title: str) -> str:
    return JsGen(prog).generate(title)


def harness(prog: ir.Program, module_file: str) -> str:
    """A script that prints every numeric/Bool/enum constant, for comparing against Da Ponte."""
    lines = [f'import * as m from "./{module_file}";',
             "const flat = (n, v) => console.log(n + \"=\" + String(v));"]

    def emit(path: str, expr: str, t: ir.IRType) -> None:
        if t.kind in ("num", "int", "enum"):
            lines.append(f'flat("{path}", {expr});')
        elif t.kind == "bool":
            lines.append(f'flat("{path}", {expr} ? 1 : 0);')
        elif t.kind == "record":
            for f, ft in t.fields:
                emit(f"{path}.{f}", f"{expr}.{safe(f)}", ft)

    for name, c in prog.constants.items():
        if name not in prog.skipped and c.type.kind in ("num", "int", "bool", "enum", "record"):
            emit(name, f"m.{jname(name)}", c.type)
    return "\n".join(lines) + "\n"
