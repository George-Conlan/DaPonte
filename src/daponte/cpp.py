"""C++ backend: typed IR → a readable, header-only C++ file for microcontrollers (milestone M5 groundwork).

Design rules:
- No heap and no STL containers, so the output builds for AVR (Arduino Uno) as well as ESP32/ARM.
  Lists are fixed-size `daponte::Array<T, N>` values passed as `daponte::List<T>` views.
- Every quantity is a `double` in SI units; its meaning is written next to it as a comment.
- Int is `int64_t`. Int +, -, * and ^ are overflow-checked and call `daponte::fault(...)` on overflow.
- Division by zero and out-of-range indexing call `daponte::fault(...)`, which firmware may replace.
- Option<T> and Result<T, E> are small structs; `match` becomes an immediately-called lambda
  with one `if` per arm, in source order.
- Names keep their Da Ponte spelling, with module dots turned into double underscores.
"""

from __future__ import annotations

from pathlib import Path

from . import ir, units

RUNTIME_FILE = Path(__file__).resolve().parent / "runtime" / "daponte_runtime.hpp"
RUNTIME = RUNTIME_FILE.read_text(encoding="utf-8")  # one file, read by both compilers


def _comment_safe(words: str) -> str:
    """A message's words inside a C comment: quoted, and never closing the comment early."""
    return '"' + words.replace("*/", "* /").replace("\n", " ") + '"'


def messages_json(prog: ir.Program) -> str:
    """The host's table of message numbers and their words, as JSON."""
    import json

    return json.dumps({str(n): words for words, n in prog.messages.items()}, indent=2, ensure_ascii=False) + "\n"


def cname(qualified: str) -> str:
    return ir.safe_name(qualified.replace(".", "__"))


safe = ir.safe_name


def unit_comment(t: ir.IRType) -> str:
    if t.kind != "num" or (t.dim == units.DIMLESS and t.qkind is None):
        return ""
    name = units.type_name_for(t.dim, t.qkind)
    if t.qkind == units.ANGLE:
        si_text = "rad"
    elif t.qkind == units.ANGULAR_VELOCITY:
        si_text = "rad/s"
    else:
        si_text = "*".join(sym if e == 1 else f"{sym}^{e}" for sym, e in zip(units.BASE, t.dim) if e)
    return f" /* {name}, {si_text} */"


class CppGen:
    def __init__(self, prog: ir.Program):
        self.p = prog
        self.tmp = 0
        self.in_fn = False
        self.pre: list[str] = []  # helper functions a constant's initializer needs, emitted just before it

    def ctype(self, t: ir.IRType) -> str:
        if t.kind == "param":
            return safe(t.name)
        if t.kind == "record" and t.targs:
            return f"{cname(t.name)}<{', '.join(self.ctype(a) for a in t.targs)}>"
        if t.kind == "num":
            return "double"
        if t.kind == "int":
            return "int64_t"
        if t.kind == "bool":
            return "bool"
        if t.kind == "msg":
            return "uint16_t"
        if t.kind in ("record", "enum"):
            return cname(t.name)
        if t.kind == "array":
            return f"daponte::List<{self.ctype(t.elem)}>"  # type: ignore[arg-type]
        if t.kind == "option":
            return f"daponte::Option<{self.ctype(t.elem)}>"  # type: ignore[arg-type]
        if t.kind == "result":
            return f"daponte::Result<{self.ctype(t.elem)}, {self.ctype(t.err)}>"  # type: ignore[arg-type]
        raise AssertionError(t)

    # ---- expressions

    def e(self, x: ir.IRExpr) -> str:
        if isinstance(x, ir.Lit):
            if isinstance(x.value, bool):
                return "true" if x.value else "false"
            if x.type.kind == "msg":
                words = next((t for t, n in self.p.messages.items() if n == int(x.value)), "")
                return f"UINT16_C({int(x.value)}) /* {_comment_safe(words)} */"
            if x.type.kind == "int":
                n = int(x.value)  # Int's least value has no literal of its own in C++
                return "(-INT64_C(9223372036854775807) - 1)" if n == -(2 ** 63) else f"INT64_C({n})"
            v = repr(float(x.value))
            return v if ("." in v or "e" in v or "inf" in v) else v + ".0"
        if isinstance(x, ir.Local):
            return safe(x.name)
        if isinstance(x, ir.Global):
            return cname(x.qualified)
        if isinstance(x, ir.CallFn):
            ta = f"<{', '.join(self.ctype(a) for a in x.targs)}>" if x.targs else ""
            return f"{cname(x.qualified)}{ta}(" + ", ".join(self.e(a) for a in x.args) + ")"
        if isinstance(x, ir.Builtin):
            fn = {"sqrt": "daponte::fsqrt", "abs": "fabs", "sin": "sin", "cos": "cos", "pow": "daponte::fpow",
                  "tan": "daponte::ftan", "asin": "daponte::fasin", "acos": "daponte::facos", "atan": "atan", "atan2": "atan2",
                  "exp": "daponte::fexp", "ln": "daponte::fln", "log": "daponte::fln", "log10": "daponte::flog10", "cbrt": "cbrt",
                  "ipow": "daponte::ipow", "round": "daponte::iround", "floor": "daponte::ifloor",
                  "ceil": "daponte::iceil", "shift_left": "daponte::ishl", "shift_right": "daponte::ishr"}.get(x.name)
            if x.name in ("bit_and", "bit_or", "bit_xor"):
                op = {"bit_and": "&", "bit_or": "|", "bit_xor": "^"}[x.name]
                return f"({self.e(x.args[0])} {op} {self.e(x.args[1])})"
            if x.name == "abs" and x.type.kind == "int":
                fn = "daponte::iabs"
            if x.name in ("min", "max"):  # in the result's type, so an Int and a number compare as numbers
                fn = f"daponte::v{x.name}<{self.ctype(x.type)}>"
            return f"{fn}(" + ", ".join(self.e(a) for a in x.args) + ")"
        if isinstance(x, ir.BinOp):
            if x.op == "/":
                return f"daponte::div({self.e(x.left)}, {self.e(x.right)})"
            if x.op == "%":
                fn = "imod" if x.type.kind == "int" else "mod"
                return f"daponte::{fn}({self.e(x.left)}, {self.e(x.right)})"
            if x.type.kind == "int" and x.op in ("+", "-", "*"):
                fn = {"+": "iadd", "-": "isub", "*": "imul"}[x.op]
                return f"daponte::{fn}({self.e(x.left)}, {self.e(x.right)})"
            return f"({self.e(x.left)} {x.op} {self.e(x.right)})"
        if isinstance(x, ir.UnOp):
            if x.op == "-" and x.type.kind == "int":
                return f"daponte::ineg({self.e(x.operand)})"
            return f"({x.op}{self.e(x.operand)})"
        if isinstance(x, ir.Cond):
            return f"({self.e(x.cond)} ? {self.e(x.then)} : {self.e(x.otherwise)})"
        if isinstance(x, ir.MakeRecord):
            return f"{self.ctype(x.type)}{{" + ", ".join(self.e(v) for _, v in x.fields) + "}"
        if isinstance(x, ir.GetField):
            return f"{self.e(x.obj)}.{safe(x.field)}"
        if isinstance(x, ir.MakeArray):
            elem = self.ctype(x.type.elem)  # type: ignore[arg-type]
            return (f"daponte::List<{elem}>(daponte::Array<{elem}, {len(x.items)}>{{{{"
                    + ", ".join(self.item(i, x) for i in x.items) + "}})")
        if isinstance(x, ir.GetIndex):
            return f"daponte::at({self.e(x.obj)}, {self.e(x.index)})"
        if isinstance(x, ir.Variant):
            return f"{cname(x.type.name)}::{safe(x.variant)}"
        if isinstance(x, ir.MakeOption):
            elem = self.ctype(x.type.elem)  # type: ignore[arg-type]
            if x.value is None:
                return f"{self.ctype(x.type)}{{false, {elem}{{}}}}"
            return f"{self.ctype(x.type)}{{true, {self.e(x.value)}}}"
        if isinstance(x, ir.MakeResult):
            ok_t, err_t = self.ctype(x.type.elem), self.ctype(x.type.err)  # type: ignore[arg-type]
            if x.ok:
                return f"{self.ctype(x.type)}{{true, {self.e(x.value)}, {err_t}{{}}}}"
            return f"{self.ctype(x.type)}{{false, {ok_t}{{}}, {self.e(x.value)}}}"
        if isinstance(x, ir.MatchExpr):
            return self.match(x)
        raise AssertionError(x)

    def match(self, x: ir.MatchExpr) -> str:
        """match -> [&]() -> T { const auto m = subject; if (case) { ... return arm; } ... }()"""
        self.tmp += 1
        m = f"daponte_m{self.tmp}"
        if self.in_fn:
            parts = [f"[&]() -> {self.ctype(x.type)} {{ const auto {m} = {self.e(x.subject)}; (void){m};"]
        else:
            # Outside a function, a named helper instead of a lambda: g++ 13 (MinGW) miscompiles a
            # namespace-scope lambda that reads another dynamically initialized global.
            parts = [f"const auto {m} = {self.e(x.subject)}; (void){m};"]
        for i, (kind, bind, variant, body) in enumerate(x.arms):
            bound = ""
            if bind is not None:
                src = "error" if kind == "err" else "value"
                bound = f"const auto {safe(bind)} = {m}.{src}; (void){safe(bind)}; "
            ret = f"{bound}return {self.e(body)};"
            if i == len(x.arms) - 1 or kind == "wild":
                parts.append(ret)  # the match is exhaustive, so the last arm needs no test
                break
            cond = {"some": f"{m}.has", "none": f"!{m}.has", "ok": f"{m}.ok", "err": f"!{m}.ok"}.get(kind)
            if cond is None:
                cond = f"{m} == {cname(x.subject.type.name)}::{safe(variant)}"
            parts.append(f"if ({cond}) {{ {ret} }}")
        if self.in_fn:
            parts.append("}()")
            return " ".join(parts)
        helper = f"daponte_match{self.tmp}"
        self.pre.append(f"inline {self.ctype(x.type)} {helper}() {{ " + " ".join(parts) + " }")
        return f"{helper}()"

    def storage(self, name: str, x: ir.MakeArray, prefix: str = "const ") -> str:
        """Fixed-size storage for a list literal, so a List view never points at a temporary."""
        elem = self.ctype(x.type.elem)  # type: ignore[arg-type]
        items = ", ".join(self.item(i, x) for i in x.items)
        return f"{prefix}daponte::Array<{elem}, {len(x.items)}> {name} = {{{{{items}}}}};"

    def item(self, i: ir.IRExpr, arr: ir.MakeArray) -> str:
        """A list item; an Int in a list of Scalars is converted explicitly (no narrowing in braces)."""
        if i.type.kind == "int" and arr.type.elem is not None and arr.type.elem.kind == "num":
            return f"(double){self.e(i)}"
        return self.e(i)

    # ---- statements

    def stmts(self, ss: list, ind: str) -> list[str]:
        out = []
        for s in ss:
            if isinstance(s, ir.Let):
                q = "" if s.mutable else "const "
                name = safe(s.name)
                if isinstance(s.value, ir.MakeArray):
                    out.append(f"{ind}{self.storage(name + '_items', s.value)}")
                    out.append(f"{ind}{q}{self.ctype(s.type)} {name} = {name}_items;")
                else:
                    out.append(f"{ind}{q}{self.ctype(s.type)} {name}{unit_comment(s.type)} = {self.e(s.value)};")
            elif isinstance(s, ir.Set):
                out.append(f"{ind}{safe(s.name)} = {self.e(s.value)};")
            elif isinstance(s, ir.ForRange):
                self.tmp += 1
                k = f"daponte_i{self.tmp}"
                out.append(f"{ind}for (int64_t {k} = {self.e(s.low)}; {k} < {self.e(s.high)}; ++{k}) {{")
                out.append(f"{ind}    const int64_t {safe(s.var)} = {k};")
                out += self.stmts(s.body, ind + "    ")
                out.append(f"{ind}}}")
            elif isinstance(s, ir.ForEach):
                self.tmp += 1
                k, lst = f"daponte_k{self.tmp}", f"daponte_list{self.tmp}"
                if isinstance(s.items, ir.MakeArray):
                    out.append(f"{ind}{self.storage(lst + '_items', s.items)}")
                    out.append(f"{ind}const {self.ctype(s.items.type)} {lst} = {lst}_items;")
                else:
                    out.append(f"{ind}const {self.ctype(s.items.type)} {lst} = {self.e(s.items)};")
                out.append(f"{ind}for (size_t {k} = 0; {k} < {lst}.len; ++{k}) {{")
                out.append(f"{ind}    const {self.ctype(s.type)} {safe(s.var)} = {lst}.data[{k}];")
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
                out.append(f"{ind}return {self.e(s.value)};")
            elif isinstance(s, ir.Break):
                out.append(f"{ind}break;")
            elif isinstance(s, ir.Continue):
                out.append(f"{ind}continue;")
        return out

    # ---- file

    def header(self, title: str) -> str:
        out = [
            f"// {title}: generated by Da Ponte from the .dp source. Edit the source, not this file.",
            "// Quantities are doubles in SI units (m, kg, s, rad); comments give each one's meaning.",
            "// Int is int64_t with overflow-checked arithmetic.",
            "#pragma once",
            '#include "daponte_runtime.hpp"',
            "",
            "namespace daponte_gen {",
            "",
        ]
        if self.p.messages:  # the words stay on the host: the board holds only their numbers
            out.append("// Messages: a Text is its message number here; the host keeps the words (<name>.messages.json).")
            for words, n in self.p.messages.items():
                out.append(f"//   {n}: {_comment_safe(words)}")
            out.append("")
        for name, et in self.p.enums.items():
            out.append(f"enum class {cname(name)} {{ {', '.join(safe(v) for v in et.variants)} }};")
            out.append("")
        for name, rt in _record_order(self.p.records):
            if rt.tparams:
                out.append("template <" + ", ".join(f"typename {safe(p)}" for p in rt.tparams) + ">")
            out.append(f"struct {cname(name)} {{")
            for f, ft in rt.fields:
                out.append(f"    {self.ctype(ft)} {safe(f)};{unit_comment(ft)}")
            out.append("};")
            out.append("")
        for name, fn in self.p.functions.items():
            params = ", ".join(f"{self.ctype(t)} {safe(n)}{unit_comment(t)}" for n, t in fn.params)
            out.append(f"{_template(fn)}inline {self.ctype(fn.ret)} {cname(name)}({params});")
        if self.p.functions:
            out.append("")
        for name, c in _constant_order(self.p.constants):
            if isinstance(c.value, ir.MakeArray):
                out.append(self.storage(cname(name) + "_items", c.value, prefix="static const "))
                out.append(f"static const {self.ctype(c.type)} {cname(name)} = {cname(name)}_items;")
            else:
                init = self.e(c.value)
                out += self.pre
                self.pre = []
                out.append(f"static const {self.ctype(c.type)} {cname(name)}{unit_comment(c.type)} = {init};")
        if self.p.constants:
            out.append("")
        self.in_fn = True
        for name, fn in self.p.functions.items():
            params = ", ".join(f"{self.ctype(t)} {safe(n)}" for n, t in fn.params)
            out += [f"/// {line}".rstrip() for line in fn.doc.splitlines()]  # the Da Ponte doc comment, kept
            out.append(f"{_template(fn)}inline {self.ctype(fn.ret)} {cname(name)}({params}) {{")
            used = _locals_used(fn)
            for n, _ in fn.params:
                if n not in used:
                    out.append(f"    (void){safe(n)};  // not used by the Da Ponte source")
            out += self.stmts(fn.body, "    ")
            if fn.result is not None:
                out.append(f"    return {self.e(fn.result)};")
            else:  # every path has returned (the checker makes sure)
                out.append("    __builtin_unreachable();")
            out.append("}")
            out.append("")
        self.in_fn = False
        for c in self.p.controllers:
            tick = self.p.functions[c.tick.qualified]
            st = self.ctype(self.p.constants[c.initial.qualified].type)
            step, inp = self.ctype(tick.ret), self.ctype(tick.params[1][1])
            out.append(f"/// Controller {c.module}: declared rate {c.rate:g} Hz. The rate is a request to the target;")
            out.append("/// timing on the target must be measured before it is relied on (spec 11.2).")
            out.append(f"struct {c.module}_controller {{")
            out.append(f"    static constexpr double rate_hz = {c.rate!r};")
            out.append(f"    static constexpr double period_s = {1.0 / c.rate!r};")
            if c.max_age is not None:
                out.append(f"    static constexpr double max_input_age_s = {c.max_age!r};")
            out.append(f"    {st} state = {cname(c.initial.qualified)};")
            out.append(f"    {step} step(const {inp}& input) {{")
            if c.max_age is not None:
                out.append(f"        {step} s = input.age > max_input_age_s ? {cname(c.on_stale.qualified)}(state)")
                out.append(f"                                                : {cname(c.tick.qualified)}(state, input);")
            else:
                out.append(f"        {step} s = {cname(c.tick.qualified)}(state, input);")
            out.append("        state = s.state;")
            out.append("        return s;")
            out.append("    }")
            out.append("};")
            out.append("")
        for name, (reason, span) in self.p.skipped.items():
            out.append(f"// not compiled (host only): {name}: {reason} [{span.location()}]")
        out.append("}  // namespace daponte_gen")
        return "\n".join(out) + "\n"


def _depth_first(items: dict, needs) -> list:
    """items in an order where each comes after everything it needs (needs(value) -> names); input order kept
    otherwise. A cycle cannot occur: records cannot contain themselves and constants cannot depend on themselves."""
    out: list = []
    done: set = set()

    def visit(name):
        if name in done or name not in items:
            return
        done.add(name)
        for dep in needs(items[name]):
            visit(dep)
        out.append((name, items[name]))

    for name in items:
        visit(name)
    return out


def _record_order(records: dict) -> list:
    def needs(rt) -> list:
        found: list = []

        def walk(t):
            if t is None:
                return
            if t.kind == "record":
                found.append(t.name)
            for x in (t.elem, t.err):
                walk(x)
            for _, ft in getattr(t, "fields", ()) if t.kind != "record" else ():
                walk(ft)
            for a in t.targs:
                if isinstance(a, ir.IRType):
                    walk(a)

        for _, ft in rt.fields:
            walk(ft)
        return found

    return _depth_first(records, needs)


def _constant_order(constants: dict) -> list:
    from dataclasses import fields, is_dataclass

    def needs(c) -> list:
        found: list = []

        def walk(x):
            if isinstance(x, ir.Global):
                found.append(x.qualified)
            if isinstance(x, (list, tuple)):
                for i in x:
                    walk(i)
            elif is_dataclass(x) and not isinstance(x, type) and not isinstance(x, ir.IRType):
                for f in fields(x):
                    walk(getattr(x, f.name))

        walk(c.value)
        return found

    return _depth_first(constants, needs)


def _template(fn: ir.Function) -> str:
    """`template <typename T> ` for a generic function (spec 5.6), else nothing."""
    return ("template <" + ", ".join(f"typename {safe(p)}" for p in fn.tparams) + "> ") if fn.tparams else ""


def _locals_used(fn: ir.Function) -> set[str]:
    """Names of parameters/locals that the function body actually reads."""
    used: set[str] = set()

    def ex(x):
        if isinstance(x, ir.Local):
            used.add(x.name)
        for attr in ("args", "items"):
            for a in getattr(x, attr, None) or []:
                ex(a)
        for attr in ("left", "right", "operand", "cond", "then", "otherwise", "obj", "index", "value", "subject"):
            sub = getattr(x, attr, None)
            if isinstance(sub, ir.IRExpr):
                ex(sub)
        if isinstance(x, ir.MatchExpr):
            for arm in x.arms:
                ex(arm[3])
        if isinstance(x, ir.MakeRecord):
            for _, v in x.fields:
                ex(v)

    def st(ss):
        for s in ss:
            for attr in ("value", "low", "high", "items", "cond"):
                sub = getattr(s, attr, None)
                if isinstance(sub, ir.IRExpr):
                    ex(sub)
            for attr in ("body", "then", "otherwise"):
                sub = getattr(s, attr, None)
                if isinstance(sub, list):
                    st(sub)

    st(fn.body)
    if fn.result is not None:
        ex(fn.result)
    return used


def generate(prog: ir.Program, title: str) -> str:
    return CppGen(prog).header(title)


def harness(prog: ir.Program, header_name: str) -> str:
    """A tiny program that prints every numeric/Bool/enum constant, for comparing against Da Ponte."""
    lines = [f'#include "{header_name}"', "#include <stdio.h>", "using namespace daponte_gen;", "",
             "[[maybe_unused]] static void flat(const char* name, double v) { printf(\"%s=%.17g\\n\", name, v); }", "",
             "int main() {"]

    def emit(path: str, expr: str, t: ir.IRType) -> None:
        if t.kind in ("num", "int"):
            lines.append(f'    flat("{path}", (double){expr});')
        elif t.kind == "bool":
            lines.append(f'    flat("{path}", {expr} ? 1.0 : 0.0);')
        elif t.kind == "enum":
            lines.append(f'    flat("{path}", (double)(int){expr});')
        elif t.kind == "record":
            for f, ft in t.fields:
                emit(f"{path}.{f}", f"{expr}.{safe(f)}", ft)
        elif t.kind == "option":
            lines.append(f'    flat("{path}.has", {expr}.has ? 1.0 : 0.0);')
            lines.append(f"    if ({expr}.has) {{")
            emit(f"{path}.value", f"{expr}.value", t.elem)  # type: ignore[arg-type]
            lines.append("    }")
        elif t.kind == "result":
            lines.append(f'    flat("{path}.ok", {expr}.ok ? 1.0 : 0.0);')
            lines.append(f"    if ({expr}.ok) {{")
            emit(f"{path}.value", f"{expr}.value", t.elem)  # type: ignore[arg-type]
            lines.append("    } else {")
            emit(f"{path}.error", f"{expr}.error", t.err)  # type: ignore[arg-type]
            lines.append("    }")

    for name, c in prog.constants.items():
        if c.type.kind != "array":
            emit(name, cname(name), c.type)
    lines += ["    return 0;", "}"]
    return "\n".join(lines) + "\n"
