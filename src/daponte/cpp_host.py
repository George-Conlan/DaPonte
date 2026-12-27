"""Host C++ backend (roadmap item 178d): a whole Da Ponte program as one C++17 file, built into a native program.

The device backend (cpp.py) writes heap-free code for boards. This one is for programs that run on the host
computer, such as a compiler: text, lists that grow, maps, enums with data, nested matches, recursion and
`std.io`, with the standard library. The rules that keep it the same program as `daponte run` runs:

- Text is UTF-32 (`std::u32string`), so a position counts characters, as Da Ponte's do; files, the console and the
  command line are UTF-8.
- Lists, maps, records and Options are values: assigning one copies it, so nothing is shared by accident, as in
  Da Ponte. `xs = xs + [x]`, `s = s + t` and `m = put(m, k, v)` grow the variable where it is.
- An enum with data is a tag and a shared, never-changed node, so a tree is cheap to pass around.
- Int is int64_t with overflow checked; Scalars and quantities are doubles in SI units.
- A failure Da Ponte reports while running (an index out of range, a `require`) stops the program with the same code,
  `error[CODE]: message` on stderr and exit status 1, as `daponte run` does.
- Numbers are written as Da Ponte writes them: text(x) with up to 6 significant digits, text(x, exact: true) as the
  shortest decimal that reads back the same (Python's repr).

Names are prefixed (vf_ functions, vc_ constants, vr_ records, ve_/vd_ enums, v_ locals, f_ fields, k_ variants),
so no Da Ponte name can collide with C++ or the runtime.
"""

from __future__ import annotations

from pathlib import Path

from . import ir
from .ir_host import (TEXT, CallValue, Check, Do, FnValue, HostMatch, ListFrom, MakeMap, MakeVariant, StdCall)

# The host runtime: one file, shared with the back end written in Da Ponte (compiler/src/emit.dp).
RUNTIME_FILE = Path(__file__).resolve().parent / "runtime" / "vy_host.hpp"
RUNTIME = RUNTIME_FILE.read_text(encoding="utf-8")


class NotCompiled(Exception):
    """Something the host backend cannot compile yet, with the reason."""


def cname(prefix: str, qualified: str) -> str:
    return prefix + qualified.replace(".", "__")


def text_literal(s: str) -> str:
    out = []
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif 0x20 <= o < 0x7F:
            out.append(ch)
        else:
            out.append(f"\\U{o:08X}")
    # a NUL would end a C string: a text holding one is given with its length
    return 'vy::Text(U"' + "".join(out) + ('", ' + str(len(s)) + ")" if "\0" in s else '")')


from .std_io import DEFAULT_LIMIT_S as DEFAULT_RUN_LIMIT  # noqa: E402  (io.run's limit when none is given)

# the functions of numbers are the runtime's (vy::m), the same to the last bit as the evaluator's (vy_host.hpp)
# (checked where the evaluator refuses: vy::fpow, vy::fsqrt ... fail with its code rather than give an inf or a nan)
BUILTIN_MATH = {"sqrt": "vy::fsqrt", "abs": "std::fabs", "sin": "vy::m::sin", "cos": "vy::m::cos", "pow": "vy::fpow",
                "tan": "vy::ftan", "asin": "vy::fasin", "acos": "vy::facos", "atan": "vy::m::atan",
                "atan2": "vy::m::atan2", "exp": "vy::fexp", "ln": "vy::fln", "log": "vy::fln",
                "log10": "vy::flog10", "cbrt": "vy::m::cbrt", "ipow": "vy::ipow",
                "round": "vy::iround", "floor": "vy::ifloor", "ceil": "vy::iceil"}


class HostGen:
    def __init__(self, prog):
        self.p = prog
        self.tmp = 0

    # ---- types

    def ctype(self, t: ir.IRType) -> str:
        k = t.kind
        if k == "num":
            return "double"
        if k == "int":
            return "int64_t"
        if k == "bool":
            return "bool"
        if k == "text":
            return "vy::Text"
        if k == "array":
            return f"vy::List<{self.ctype(t.elem)}>"  # type: ignore[arg-type]
        if k == "map":
            return f"vy::Map<{self.ctype(t.targs[0])}, {self.ctype(t.targs[1])}>"
        if k == "option":
            return f"std::optional<{self.ctype(t.elem)}>"  # type: ignore[arg-type]
        if k == "result":
            return f"vy::Res<{self.ctype(t.elem)}, {self.ctype(t.err)}>"  # type: ignore[arg-type]
        if k == "record":
            if t.targs:
                raise NotCompiled(f"the generic record {t.name} is not compiled for the host yet")
            return cname("vr_", t.name)
        if k == "enum":
            return cname("ve_", t.name)
        if k == "denum":
            return cname("vd_", t.name)
        if k == "fn":  # a function passed as a value
            *ps, r = t.targs
            return f"std::function<{self.ctype(r)}({', '.join(self.param_type(p) for p in ps)})>"
        raise NotCompiled(f"{t.describe()} values are not compiled for the host yet")

    def param_type(self, t: ir.IRType) -> str:
        c = self.ctype(t)
        return c if t.kind in ("num", "int", "bool", "enum") else f"const {c}&"

    # ---- expressions

    def num(self, x: ir.IRExpr) -> str:
        """An expression where a double is wanted: an Int is widened explicitly."""
        s = self.e(x)
        return f"(double)({s})" if x.type.kind == "int" else s

    def e(self, x) -> str:
        if isinstance(x, ir.Lit):
            if isinstance(x.value, bool):
                return "true" if x.value else "false"
            if x.type.kind == "text":
                return text_literal(x.value)  # type: ignore[arg-type]
            if x.type.kind == "int":
                n = int(x.value)
                return "(-INT64_C(9223372036854775807) - 1)" if n == -(2 ** 63) else f"INT64_C({n})"
            v = repr(float(x.value))
            if v in ("inf", "-inf", "nan"):
                return {"inf": "std::numeric_limits<double>::infinity()", "-inf": "(-std::numeric_limits<double>::infinity())", "nan": "std::numeric_limits<double>::quiet_NaN()"}[v]
            return v if ("." in v or "e" in v) else v + ".0"
        if isinstance(x, ir.Local):
            return "v_" + x.name
        if isinstance(x, ir.Global):
            return cname("vc_", x.qualified) + "()"
        if isinstance(x, ir.CallFn):
            if x.targs:
                raise NotCompiled(f"the generic function {x.qualified} is not compiled for the host yet")
            fn = self.p.functions.get(x.qualified)
            args = []
            for a, (_, pt) in zip(x.args, fn.params if fn else [(None, None)] * len(x.args)):
                args.append(self.num(a) if pt is not None and pt.kind == "num" else self.e(a))
            return cname("vf_", x.qualified) + "(" + ", ".join(args) + ")"
        if isinstance(x, FnValue):
            return cname("vf_", x.qualified)
        if isinstance(x, CallValue):
            ps = x.callee.type.targs[:-1]
            args = [self.num(a) if pt.kind == "num" else self.e(a) for a, pt in zip(x.args, ps)]
            return "(" + self.e(x.callee) + ")(" + ", ".join(args) + ")"
        if isinstance(x, ir.Builtin):
            return self.builtin(x)
        if isinstance(x, ir.BinOp):
            return self.binop(x)
        if isinstance(x, ir.UnOp):
            if x.op == "-" and x.type.kind == "int":
                return f"vy::ineg({self.e(x.operand)})"
            return f"({x.op}{self.e(x.operand)})"
        if isinstance(x, ir.Cond):
            a, b = (self.num(x.then), self.num(x.otherwise)) if x.type.kind == "num" else (self.e(x.then), self.e(x.otherwise))
            return f"({self.e(x.cond)} ? {self.ctype(x.type)}({a}) : {self.ctype(x.type)}({b}))"
        if isinstance(x, ir.MakeRecord):
            fields = dict((n, ft) for n, ft in (self.p.records[x.type.name].fields or ()))
            vals = [self.num(v) if fields.get(n) is not None and fields[n].kind == "num" else self.e(v)
                    for n, v in x.fields]
            return f"{self.ctype(x.type)}{{" + ", ".join(vals) + "}"
        if isinstance(x, ir.GetField):
            return f"{self.e(x.obj)}.f_{x.field}"
        if isinstance(x, ir.MakeArray):
            el = x.type.elem
            items = [self.num(i) if el is not None and el.kind == "num" else self.e(i) for i in x.items]
            return f"{self.ctype(x.type)}{{" + ", ".join(items) + "}"
        if isinstance(x, ir.GetIndex):
            if x.obj.type.kind == "text":
                return f"vy::char_at({self.e(x.obj)}, {self.e(x.index)})"
            return f"vy::at({self.e(x.obj)}, {self.e(x.index)})"
        if isinstance(x, ir.Variant):
            return f"{cname('ve_', x.type.name)}::k_{x.variant}"
        if isinstance(x, MakeVariant):
            enum = cname("vd_", x.type.name)
            idx = x.type.variants.index(x.variant)
            fields = next(fs for v, fs in self.p.data_enums[x.type.name] if v == x.variant)
            if not fields:
                return f"{enum}{{{idx}, nullptr}}"
            vals = [self.num(v) if ft.kind == "num" else self.e(v) for (_, ft), (_, v) in zip(fields, x.fields)]
            payload = f"{enum}_{x.variant}"
            return f"{enum}{{{idx}, vy::make_rc<const {payload}>({payload}{{" + ", ".join(vals) + "})}"
        if isinstance(x, ir.MakeOption):
            if x.value is None:
                return f"{self.ctype(x.type)}()"
            inner = self.num(x.value) if x.type.elem.kind == "num" else self.e(x.value)  # type: ignore[union-attr]
            return f"{self.ctype(x.type)}({inner})"
        if isinstance(x, ir.MakeResult):
            want = x.type.elem if x.ok else x.type.err
            inner = self.num(x.value) if want is not None and want.kind == "num" else self.e(x.value)
            return f"{self.ctype(x.type)}::{'Ok' if x.ok else 'Err'}({inner})"
        if isinstance(x, MakeMap):
            kt, vt = x.type.targs
            pairs = [f"std::pair<{self.ctype(kt)}, {self.ctype(vt)}>({self.e(k)}, "
                     f"{self.num(v) if vt.kind == 'num' else self.e(v)})" for k, v in x.entries]
            return f"vy::make_map<{self.ctype(kt)}, {self.ctype(vt)}>({{{', '.join(pairs)}}})"
        if isinstance(x, HostMatch):
            return self.match(x)
        if isinstance(x, ListFrom):
            return self.list_from(x)
        if isinstance(x, StdCall):
            if x.fn == "run":  # io.run: what is left out takes the runtime's default
                prog, args, given_input, limit, folder = x.args
                return (f"vy::run<{self.ctype(x.type.elem)}>({self.e(prog)}, "  # type: ignore[arg-type]
                        f"{self.e(args) if args is not None else 'vy::List<vy::Text>()'}, "
                        f"{self.e(given_input) if given_input is not None else 'vy::Text()'}, "
                        f"{self.num(limit) if limit is not None else repr(DEFAULT_RUN_LIMIT)}"
                        f"{', ' + self.e(folder) if folder is not None else ''})")
            if x.fn == "run_each":  # several at once, within `jobs` (1 when left out)
                prog, runs, limit, jobs = x.args
                return (f"vy::run_each<{self.ctype(x.type.elem.elem)}>({self.e(prog)}, {self.e(runs)}, "  # type: ignore[union-attr]
                        f"{self.num(limit) if limit is not None else repr(DEFAULT_RUN_LIMIT)}, "
                        f"(int64_t)({self.e(jobs) if jobs is not None else '1'}))")
            if x.fn == "run_attached":
                prog, args, folder = x.args
                return (f"vy::run_attached({self.e(prog)}, "
                        f"{self.e(args) if args is not None else 'vy::List<vy::Text>()'}"
                        f"{', ' + self.e(folder) if folder is not None else ''})")
            fn = {"list": "list_dir"}.get(x.fn, x.fn)
            return f"vy::{fn}(" + ", ".join(self.e(a) for a in x.args) + ")"
        raise NotCompiled(f"{type(x).__name__} is not compiled for the host yet")

    def binop(self, x: ir.BinOp) -> str:
        """Two operands that may both act (call a function of the program or std.io) are worked out left to right, as
        the evaluator does, each into a temporary first: C++ leaves the order of a call's arguments to the compiler."""
        lt, rt = x.left.type.kind, x.right.type.kind
        ordered = x.op not in ("&&", "||") and _may_act(x.left) and _may_act(x.right)
        l, r = ("vy_a", "vy_b") if ordered else (self.e(x.left), self.e(x.right))
        ln = f"(double)({l})" if lt == "int" else l
        rn = f"(double)({r})" if rt == "int" else r
        if x.op == "+" and x.type.kind == "text":
            body = f"vy::Text({l} + {r})"
        elif x.op == "+" and x.type.kind == "array":
            body = f"vy::concat({l}, {r})"
        elif x.op == "/":
            body = f"vy::div({ln}, {rn})"
        elif x.op == "%":
            body = f"vy::imod({l}, {r})" if x.type.kind == "int" else f"vy::mod({ln}, {rn})"
        elif x.type.kind == "int" and x.op in ("+", "-", "*"):
            body = f"vy::{dict(zip('+-*', ('iadd', 'isub', 'imul')))[x.op]}({l}, {r})"
        elif x.op in ("+", "-", "*"):
            body = f"vy::{dict(zip('+-*', ('fadd', 'fsub', 'fmul')))[x.op]}({ln}, {rn})"
        elif "int" in (lt, rt) and "num" in (lt, rt):
            body = f"({ln} {x.op} {rn})"
        else:
            body = f"({l} {x.op} {r})"
        if ordered:
            return f"[&]() {{ auto vy_a = {self.e(x.left)}; auto vy_b = {self.e(x.right)}; return {body}; }}()"
        return body

    def builtin(self, x: ir.Builtin) -> str:
        n, a = x.name, x.args
        s = [self.e(v) for v in a]
        if n in BUILTIN_MATH:
            if n == "abs" and x.type.kind == "int":
                return f"vy::iabs({s[0]})"
            if n in ("ipow",):
                return f"vy::ipow({s[0]}, {s[1]})"
            return f"{BUILTIN_MATH[n]}(" + ", ".join(self.num(v) for v in a) + ")"
        if n in ("bit_and", "bit_or", "bit_xor"):
            return f"({s[0]} {dict(bit_and=chr(38), bit_or=chr(124), bit_xor=chr(94))[n]} {s[1]})"
        if n in ("shift_left", "shift_right"):
            return f"vy::{'ishl' if n == 'shift_left' else 'ishr'}({s[0]}, {s[1]})"
        if n == "text":
            k = a[0].type.kind
            if k == "int":
                return f"vy::text_int({s[0]})"
            if k == "num":
                return f"vy::text_num({s[0]})"
            if k == "bool":
                return f"vy::text_bool({s[0]})"
            if k == "text":
                return s[0]
            if k == "enum":
                return f"{cname('vn_', a[0].type.name)}({s[0]})"
            if k == "denum":
                return f"{cname('vn_', a[0].type.name)}({s[0]}.tag)"
            raise NotCompiled(f"text() of {a[0].type.describe()} is not compiled for the host yet")
        if n == "text_exact":
            return f"vy::text_exact({s[0]})"
        if n in ("text_sig", "text_fixed"):  # the digits are a number written in the code
            return f"vy::{n}({self.num(a[0])}, {int(a[1].value)})"
        if n in ("len", "first", "any", "all", "keys", "values", "code", "slice", "find", "starts_with", "ends_with",
                 "split", "join", "trim", "parse_int", "parse_number"):
            return f"vy::{n}(" + ", ".join(s) + ")"
        if n == "char":
            return f"vy::chr({s[0]})"
        if n == "get":
            return f"vy::get({s[0]}, {s[1]})"
        if n == "has":
            return f"vy::has({s[0]}, {s[1]})"
        if n == "put":
            return f"vy::put({s[0]}, {s[1]}, {self.num(a[2]) if a[0].type.targs[1].kind == 'num' else s[2]})"
        if n == "remove":
            return f"vy::remove({s[0]}, {s[1]})"
        if n == "sum":
            el = a[0].type.elem
            if el is not None and el.kind == "int":
                return f"vy::sum({s[0]})"
            return f"vy::sum<double>({s[0]})"
        if n in ("min", "max"):
            if len(a) == 1:
                return f"vy::pick({s[0]}, {'true' if n == 'min' else 'false'}, \"{n}\")"
            if x.type.kind == "int":
                return f"vy::pick(vy::List<int64_t>{{{', '.join(s)}}}, {'true' if n == 'min' else 'false'}, \"{n}\")"
            return (f"vy::pick(vy::List<double>{{{', '.join(self.num(v) for v in a)}}}, "
                    f"{'true' if n == 'min' else 'false'}, \"{n}\")")
        raise NotCompiled(f"{n}() is not compiled for the host yet")

    def match(self, x: HostMatch) -> str:
        self.tmp += 1
        m = f"vy_m{self.tmp}"
        rt = self.ctype(x.type)
        ref = "&" if _lasting(x.subject) else ""  # a reference into a temporary would dangle: copy it
        parts = [f"[&]() -> {rt} {{ const auto{ref} {m} = {self.e(x.subject)}; (void){m};"]
        for pat, body in x.arms:
            ret = f"return {rt}({self.num(body) if x.type.kind == 'num' else self.e(body)});"
            parts.append(self.pattern(pat, m, x.subject.type, ret))
        parts.append("vy::unreachable(); }()")
        return " ".join(parts)

    def pattern(self, pat, s: str, t: ir.IRType, inner: str) -> str:
        """Code that runs `inner` (which returns) when the value `s` of type t fits the pattern."""
        k = pat[0]
        if k == "wild":
            return f"{{ {inner} }}"
        if k == "bind":
            return f"{{ const auto& v_{pat[1]} = {s}; (void)v_{pat[1]}; {inner} }}"
        if k == "none":
            return f"if (!{s}.has_value()) {{ {inner} }}"
        if k == "some":
            return f"if ({s}.has_value()) {{ {self.pattern(pat[1], f'(*{s})', t.elem, inner)} }}"  # type: ignore[arg-type]
        if k == "ok":
            return f"if ({s}.ok) {{ {self.pattern(pat[1], f'(*{s}.v)', t.elem, inner)} }}"  # type: ignore[arg-type]
        if k == "err":
            return f"if (!{s}.ok) {{ {self.pattern(pat[1], f'(*{s}.e)', t.err, inner)} }}"  # type: ignore[arg-type]
        name = pat[1]
        if t.kind == "enum":
            return f"if ({s} == {cname('ve_', t.name)}::k_{name}) {{ {inner} }}"
        idx = t.variants.index(name)
        fields = dict(next(fs for v, fs in self.p.data_enums[t.name] if v == name))
        self.tmp += 1
        node = f"vy_n{self.tmp}"
        code = inner
        for fname, sub in reversed(pat[2]):
            code = self.pattern(sub, f"{node}->f_{fname}", fields[fname], code)
        if pat[2]:
            payload = f"{cname('vd_', t.name)}_{name}"
            code = f"const {payload}* {node} = static_cast<const {payload}*>({s}.p.get()); (void){node}; {code}"
        return f"if ({s}.tag == {idx}) {{ {code} }}"

    def list_from(self, x: ListFrom) -> str:
        self.tmp += 1
        out, c = f"vy_out{self.tmp}", f"vy_c{self.tmp}"
        el = self.ctype(x.type.elem)  # type: ignore[arg-type]
        # a list that is not a name is held first: a range-for keeps only the outermost temporary alive
        held = "" if x.items is None or _lasting(x.items) else f"const auto {c} = {self.e(x.items)}; "
        items = "" if x.items is None else (self.e(x.items) if not held else c)
        head = (f"for (int64_t v_{x.var} = {self.e(x.low)}; v_{x.var} < {self.e(x.high)}; ++v_{x.var})"  # type: ignore[arg-type]
                if x.items is None else f"for (const auto& v_{x.var} : {items})")
        elem = self.num(x.elem) if x.type.elem.kind == "num" and not x.flat else self.e(x.elem)  # type: ignore[union-attr]
        push = f"vy::append({out}, {elem});" if x.flat else f"{out}.push_back({elem});"
        if x.cond is not None:
            push = f"if ({self.e(x.cond)}) {push}"
        return f"[&]() {{ vy::List<{el}> {out}; {held}{head} {{ {push} }} return {out}; }}()"

    # ---- statements

    def stmts(self, ss: list, ind: str) -> list[str]:
        out: list[str] = []
        for s in ss:
            if isinstance(s, ir.Let):
                q = "" if s.mutable else "const "
                v = self.num(s.value) if s.type.kind == "num" else self.e(s.value)
                out.append(f"{ind}{q}{self.ctype(s.type)} v_{s.name} = {v};")
            elif isinstance(s, ir.Set):
                out.append(ind + self.assign(s))
            elif isinstance(s, Do):
                out.append(f"{ind}(void)({self.e(s.expr)});")
            elif isinstance(s, Check):
                out.append(f"{ind}if (!({self.e(s.cond)})) vy::fail(\"{s.code}\", vy::utf8({self.e(s.why)}));")
            elif isinstance(s, ir.ForRange):
                self.tmp += 1
                k, hi = f"vy_i{self.tmp}", f"vy_hi{self.tmp}"
                out.append(f"{ind}for (int64_t {k} = {self.e(s.low)}, {hi} = {self.e(s.high)}; {k} < {hi}; ++{k}) {{")
                out.append(f"{ind}    const int64_t v_{s.var} = {k};")
                out += self.stmts(s.body, ind + "    ")
                out.append(f"{ind}}}")
            elif isinstance(s, ir.ForEach):
                self.tmp += 1
                lst = f"vy_l{self.tmp}"
                # a copy only when the loop may change the list it walks (Da Ponte walks the list as it was)
                ref = "&" if isinstance(s.items, ir.Local) and not _assigns(s.body, s.items.name) else ""
                out.append(f"{ind}const auto{ref} {lst} = {self.e(s.items)};")
                out.append(f"{ind}for (const auto& v_{s.var} : {lst}) {{")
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
                ret = getattr(self, "ret", None)
                out.append(f"{ind}return {self.num(s.value) if ret is not None and ret.kind == 'num' else self.e(s.value)};")
            elif isinstance(s, ir.Break):
                out.append(f"{ind}break;")
            elif isinstance(s, ir.Continue):
                out.append(f"{ind}continue;")
            else:
                raise NotCompiled(f"{type(s).__name__} statements are not compiled for the host yet")
        return out

    def assign(self, s: ir.Set) -> str:
        """x = ...; growing the variable where it is for xs = xs + more, s = s + t, m = put(m, ...) and
        m = remove(m, ...), since a C++ variable is never shared."""
        v = s.value
        same = lambda e: isinstance(e, ir.Local) and e.name == s.name  # noqa: E731
        if isinstance(v, ir.BinOp) and v.op == "+" and same(v.left) and v.type.kind == "array":
            return f"vy::append(v_{s.name}, {self.e(v.right)});"
        if isinstance(v, ir.BinOp) and v.op == "+" and same(v.left) and v.type.kind == "text":
            return f"v_{s.name} += {self.e(v.right)};"
        if isinstance(v, ir.Builtin) and v.name in ("put", "remove") and same(v.args[0]):
            if v.name == "put":
                val = self.num(v.args[2]) if v.type.targs[1].kind == "num" else self.e(v.args[2])
                return f"vy::put_in(v_{s.name}, {self.e(v.args[1])}, {val});"
            return f"vy::remove_in(v_{s.name}, {self.e(v.args[1])});"
        val = self.num(v) if v.type.kind == "num" else self.e(v)
        return f"v_{s.name} = {val};"

    # ---- the file

    def types(self) -> list[str]:
        out = []
        for q, t in self.p.enums.items():
            names = ", ".join(f"k_{v}" for v in t.variants)
            out.append(f"enum class {cname('ve_', q)} {{ {names} }};")
            cases = " ".join(f"case {cname('ve_', q)}::k_{v}: return U\"{v}\";" for v in t.variants)
            out.append(f"inline vy::Text {cname('vn_', q)}({cname('ve_', q)} e) {{ switch (e) {{ {cases} }} "
                       "return U\"?\"; }")
        for q, variants in self.p.data_enums.items():
            out.append(f"struct {cname('vd_', q)} {{ int tag; vy::rc<const void> p; }};")
            for v, fields in variants:
                if fields:
                    out.append(f"struct {cname('vd_', q)}_{v};")
            names = " ".join(f"case {i}: return U\"{v}\";" for i, (v, _) in enumerate(variants))
            out.append(f"inline vy::Text {cname('vn_', q)}(int tag) {{ switch (tag) {{ {names} }} return U\"?\"; }}")
        # records and the variants' fields, each after what it holds by value
        structs: dict[str, list] = {}
        for q, t in self.p.records.items():
            if t is None:
                continue
            if t.tparams:
                raise NotCompiled(f"the generic record {q} is not compiled for the host yet")
            structs[cname("vr_", q)] = list(t.fields)
        for q, variants in self.p.data_enums.items():
            for v, fields in variants:
                if fields:
                    structs[f"{cname('vd_', q)}_{v}"] = list(fields)
        done: set[str] = set()

        def needs(t: ir.IRType) -> set[str]:
            if t.kind == "record":
                return {cname("vr_", t.name)}
            if t.kind in ("array", "option"):
                return needs(t.elem)  # type: ignore[arg-type]
            if t.kind == "result":
                return needs(t.elem) | needs(t.err)  # type: ignore[arg-type]
            if t.kind == "map":
                return needs(t.targs[0]) | needs(t.targs[1])
            return set()

        def emit(name: str, stack: tuple = ()) -> None:
            if name in done or name not in structs:
                return
            if name in stack:
                raise NotCompiled(f"{name} holds itself by value")
            for _, ft in structs[name]:
                for dep in needs(ft):
                    emit(dep, stack + (name,))
            fields = " ".join(f"{self.ctype(ft)} f_{fn};" for fn, ft in structs[name])
            out.append(f"struct {name} {{ {fields} }};")
            done.add(name)

        for name in structs:
            emit(name)
        return out

    def shows(self) -> list[str]:
        """show() for the program's own types, declared first so each can use the others."""
        decl, body = ["using vy::show;"], []
        for q, t in self.p.enums.items():
            e = cname("ve_", q)
            short = q.split(".")[-1]
            decl.append(f"std::string show({e} x);")
            body.append(f'std::string show({e} x) {{ return "{short}." + vy::utf8({cname("vn_", q)}(x)); }}')
        for q, variants in self.p.data_enums.items():
            d = cname("vd_", q)
            short = q.split(".")[-1]
            decl.append(f"std::string show(const {d}& x);")
            cases = []
            for i, (v, fields) in enumerate(variants):
                if not fields:
                    cases.append(f'case {i}: return "{short}.{v}";')
                    continue
                parts = ' + ", " + '.join(f'"{f}: " + show(n->f_{f})' for f, _ in fields)
                cases.append(f"case {i}: {{ const auto* n = static_cast<const {d}_{v}*>(x.p.get()); "
                             f'return std::string("{short}.{v}(") + {parts} + ")"; }}')
            body.append(f'std::string show(const {d}& x) {{ switch (x.tag) {{ {" ".join(cases)} }} return "?"; }}')
        for q, t in self.p.records.items():
            if t is None:
                continue
            r = cname("vr_", q)
            short = q.split(".")[-1]
            decl.append(f"std::string show(const {r}& x);")
            parts = ' + ", " + '.join(f'"{f}: " + show(x.f_{f})' for f, _ in t.fields) or '""'
            body.append(f'std::string show(const {r}& x) {{ return std::string("{short}(") + {parts} + ")"; }}')
        return decl + body

    def program(self, entry: str | None) -> str:
        out = ["// Generated by Da Ponte (host C++ backend) from the .dp source. Edit the source, not this file.",
               '#include "vy_host.hpp"', ""]
        out += self.types()
        out.append("")
        funcs = list(self.p.functions.values())
        consts = [c for c in self.p.constants.values() if c is not None]
        for c in consts:
            out.append(f"inline const {self.ctype(c.type)}& {cname('vc_', c.qualified)}();")
        for f in funcs:
            if f.tparams:
                raise NotCompiled(f"the generic function {f.qualified} is not compiled for the host yet")
            params = ", ".join(f"{self.param_type(t)} v_{n}" for n, t in f.params)
            out.append(f"{self.ctype(f.ret)} {cname('vf_', f.qualified)}({params});")
        out.append("")
        for c in consts:
            v = self.num(c.value) if c.type.kind == "num" else self.e(c.value)
            out.append(f"inline const {self.ctype(c.type)}& {cname('vc_', c.qualified)}() {{ "
                       f"static const {self.ctype(c.type)} v = {v}; return v; }}")
        for f in funcs:
            params = ", ".join(f"{self.param_type(t)} v_{n}" for n, t in f.params)
            out.append(f"{self.ctype(f.ret)} {cname('vf_', f.qualified)}({params}) {{")
            self.ret = f.ret
            out += self.stmts(f.body, "    ")
            if f.result is not None:
                r = self.num(f.result) if f.ret.kind == "num" else self.e(f.result)
                out.append(f"    return {r};")
            else:  # every path has returned (the checker makes sure)
                out.append("    __builtin_unreachable();")
            out.append("}")
        if entry is None:  # the constants, each in the canonical form, for comparison
            out += [""] + self.shows() + ["", "int main() {"]
            for c in consts:
                out.append(f'    std::printf("%s = %s\\n", "{c.qualified}", show({cname("vc_", c.qualified)}()).c_str());')
            out += ["    return 0;", "}"]
        if entry is not None:
            out += ["", "int main(int argc, char** argv) {",
                    "    const vy::List<vy::Text> args = vy::arguments(argc, argv);",
                    f"    int64_t code = {cname('vf_', entry)}(args);",
                    "    std::fflush(stdout);",
                    "    return code >= 0 ? (int)(code & 0xFF) : 1;",
                    "}"]
        return "\n".join(out) + "\n"


def _may_act(x) -> bool:
    """Whether an expression calls a function that may act: one of the program's, or of std.io."""
    if isinstance(x, (ir.CallFn, StdCall, CallValue)):
        return True
    if isinstance(x, (list, tuple)):
        return any(_may_act(v) for v in x)
    if hasattr(x, "__dataclass_fields__"):
        return any(_may_act(getattr(x, f)) for f in x.__dataclass_fields__ if f != "type")
    return False


def _lasting(x) -> bool:
    """Whether an expression names something that outlives it (a local, a constant, or a field of one), so a reference
    to it can be kept; anything else is copied (a call's result is not copied: C++ builds it in place)."""
    from .ir import GetField, Global, Local

    return isinstance(x, (Local, Global)) or (isinstance(x, GetField) and _lasting(x.obj))


def _assigns(stmts: list, name: str) -> bool:
    for s in stmts:
        if isinstance(s, ir.Set) and s.name == name:
            return True
        for inner in (getattr(s, "body", None), getattr(s, "then", None), getattr(s, "otherwise", None)):
            if inner and _assigns(inner, name):
                return True
    return False


def reachable(prog, entry: str) -> set[str]:
    """The functions and constants `entry` needs, by name."""
    seen: set[str] = set()
    todo = [entry]
    while todo:
        q = todo.pop()
        if q in seen:
            continue
        seen.add(q)
        node = prog.functions.get(q) or prog.constants.get(q)
        if node is None:
            continue
        stack = [node]
        while stack:
            x = stack.pop()
            if isinstance(x, (ir.CallFn, ir.Global, FnValue)):
                todo.append(x.qualified)
            if isinstance(x, (list, tuple)):
                stack.extend(x)
            elif hasattr(x, "__dict__"):
                stack.extend(v for v in vars(x).values() if isinstance(v, (list, tuple)) or hasattr(v, "__dict__"))
    return seen


def compile_program(result, entry: str = "main"):
    """The C++ for a checked program whose top module exports `main`; (source, runtime). Raises NotCompiled with
    the reason when something main needs cannot be compiled."""
    from .ir_host import lower_host

    if not result.ok:
        raise NotCompiled("the program has errors; `daponte check` lists them")
    root = result.checker.root
    sym = root.members.get(entry) if root is not None else None
    if sym is None or sym.kind != "fn":
        raise NotCompiled(f"the program has no `export fn {entry}(args: Array<Text>) -> Int`")
    syms = [s for s in result.checker.symbols if s.kind in ("fn", "const")]
    native = {s.qualified for s in syms if s.kind == "fn" and getattr(s.node, "body", 0) is None
              and s.scope is not None and "native" in s.scope.annotations}
    prog = lower_host(result.checker, [s for s in syms if s.qualified not in native])
    need = reachable(prog, sym.qualified)
    called = sorted(native & set(need)) if native else []
    if called:
        raise NotCompiled(f"{called[0]} is a C function of an @native module: the native compiler builds programs "
                          "that call C functions (daponte compile --program, without --python)")
    for q, why in prog.skipped.items():
        if q in need or q == sym.qualified:
            reason, span = why
            raise NotCompiled(f"{q} cannot be compiled for the host: {reason} ({span.location()})")
    missing = [q for q in need if q not in prog.functions and q not in prog.constants]
    if missing:
        raise NotCompiled(f"{', '.join(sorted(missing))} cannot be compiled for the host")
    prog.functions = {q: f for q, f in prog.functions.items() if q in need}
    prog.constants = {q: c for q, c in prog.constants.items() if q in need}
    source = HostGen(prog).program(sym.qualified)
    if result.checker.limits.get("ieee_floats") == 1:  # [limits] ieee_floats = 1: numbers follow IEEE
        source = source.replace('#include "vy_host.hpp"', '#define VY_IEEE_FLOATS\n#include "vy_host.hpp"', 1)
    return source, RUNTIME


def compile_constants(result):
    """C++ that prints every constant of the checked program the host backend can compile, in the canonical form;
    (source, runtime, program, {qualified: why not} for the rest)."""
    from .ir_host import lower_host

    if not result.ok:
        raise NotCompiled("the program has errors; `daponte check` lists them")
    syms = [s for s in result.checker.symbols if s.kind in ("fn", "const")]
    prog = lower_host(result.checker, syms)
    skipped = {q: why[0] for q, why in prog.skipped.items()}
    prog.constants = {q: c for q, c in prog.constants.items() if c is not None}

    def drop(q: str, why: str) -> None:
        skipped[q] = why
        prog.constants.pop(q, None)

    changed = True
    while changed:  # a constant goes when it, or anything it needs, cannot be compiled
        changed = False
        for q in list(prog.constants):
            try:
                for dep in reachable(prog, q):
                    if dep in skipped or (dep not in prog.constants and dep not in prog.functions):
                        raise NotCompiled(f"needs {dep}, which cannot be compiled")
                    node = prog.functions.get(dep)
                    gen = HostGen(prog)
                    if node is not None:
                        gen.ret = node.ret
                        gen.stmts(node.body, "")
                        if node.result is not None:
                            gen.e(node.result)
                        gen.ctype(node.ret)
                        for _, pt in node.params:
                            gen.ctype(pt)
                    elif dep in prog.constants:
                        gen.e(prog.constants[dep].value)
                        gen.ctype(prog.constants[dep].type)
            except NotCompiled as err:
                drop(q, str(err))
                changed = True
    keep: set = set()
    for q in prog.constants:
        keep |= reachable(prog, q)
    prog.functions = {q: f for q, f in prog.functions.items() if q in keep}
    try:
        source = HostGen(prog).program(None)
    except NotCompiled as err:  # a type the backend does not do yet (a generic record): nothing to compare
        for q in list(prog.constants):
            drop(q, str(err))
        source = None
    return source, RUNTIME, prog, skipped


def canonical(v, t, prog) -> str:
    """A value from the Python evaluator in the canonical form the host backend's show() writes."""
    k = t.kind
    if k == "num":
        r = repr(float(v.n))
        return r if any(c in r for c in ".ena") else r + ".0"
    if k == "int":
        return str(int(v.n))
    if k == "bool":
        return "true" if v else "false"
    if k == "text":
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if k == "array":
        return "[" + ", ".join(canonical(x, t.elem, prog) for x in v) + "]"
    if k == "option":
        return f"some({canonical(v.value, t.elem, prog)})" if v.present else "none"
    if k == "result":
        return f"ok({canonical(v.value, t.elem, prog)})" if v.ok else f"err({canonical(v.value, t.err, prog)})"
    if k == "map":
        inner = ", ".join(f"{canonical(kv[0], t.targs[0], prog)}: {canonical(kv[1], t.targs[1], prog)}"
                          for kv in v.entries.values())
        return "[" + inner + ("]" if v.entries else ":]")
    short = t.name.split(".")[-1]
    if k == "enum":
        return f"{short}.{v.variant}"
    if k == "record":
        fields = prog.records[t.name].fields
        return f"{short}(" + ", ".join(f"{f}: {canonical(v.fields[f], ft, prog)}" for f, ft in fields) + ")"
    if k == "denum":
        ftypes = dict(dict(prog.data_enums[t.name])[v.variant])
        if not v.fields:
            return f"{short}.{v.variant}"
        return f"{short}.{v.variant}(" + ", ".join(f"{f}: {canonical(x, ftypes[f], prog)}" for f, x in v.fields) + ")"
    raise NotCompiled(f"no canonical form for {t.describe()}")


def build_cpp(source: str, runtime: str, out_dir, name: str = "program", compiler: str = "g++",
              optimize: str = "-O2") -> "Path":
    """Write generated C++ and its runtime into out_dir and build it; the executable's path."""
    import subprocess
    import sys
    from pathlib import Path

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "vy_host.hpp").write_text(runtime, encoding="utf-8")
    (out / f"{name}.cpp").write_text(source, encoding="utf-8")
    exe = out / (name + (".exe" if sys.platform == "win32" else ""))
    cmd = [compiler, "-std=c++17", optimize, "-o", str(exe), str(out / f"{name}.cpp")]
    if sys.platform == "win32":
        cmd.insert(1, "-static")  # no runtime DLLs to find
        cmd.append("-lshell32")  # CommandLineToArgvW: the command line as text
        # Windows gives a program 1 MB of stack; a checker that walks a long list by calling itself needs more
        cmd.append("-Wl,--stack,536870912")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise NotCompiled("the C++ compiler rejected the generated program:\n" + r.stderr[-4000:])
    return exe


def build_program(result, out_dir, name: str = "program", compiler: str = "g++") -> "Path":
    """Build a checked program whose top module exports `main` into a native executable; its path."""
    src, runtime = compile_program(result)
    return build_cpp(src, runtime, out_dir, name, compiler)


def compare_constants(path: str, out_dir) -> tuple[int, list, dict]:
    """Every constant of a .dp file the host backend can compile, worked out by the Python evaluator and by the
    native program: (how many agree, [(constant, python, native)] that differ, {constant: why not compiled})."""
    import subprocess

    from .driver import check_file, evaluate

    result = check_file(path)
    if not result.ok:
        raise NotCompiled(f"{path} has errors")
    ev = evaluate(result)
    py_values = {s.qualified: v for s, v in ev.values}
    source, runtime, prog, skipped = compile_constants(result)
    if source is None or not prog.constants:
        return 0, [], skipped
    exe = build_cpp(source, runtime, out_dir, "constants", optimize="-O0")
    run = subprocess.run([str(exe)], capture_output=True)
    if run.returncode != 0:
        raise NotCompiled("the constants program stopped: " + run.stderr.decode("utf-8", "replace")[-2000:])
    native = {}
    for line in run.stdout.decode("utf-8").splitlines():
        q, _, v = line.partition(" = ")
        native[q] = v
    same, differ = 0, []
    for q, c in prog.constants.items():
        if q not in py_values:  # the Python evaluator could not work it out either: nothing to compare
            skipped[q] = "not evaluated by Python"
            continue
        want = canonical(py_values[q], c.type, prog)
        if native.get(q) == want:
            same += 1
        else:
            differ.append((q, want, native.get(q)))
    return same, differ, skipped
