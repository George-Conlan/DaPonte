"""Java backend (roadmap item 121): the typed IR as one Java 8 class, for the FTC SDK and other JVM robots.

Records become static nested classes with final fields, enums become Java enums, constants become static finals
and functions static methods; @control modules get a `<module>_controller` class with `state` and `step(input)`,
like the C++ backend. Lists are Java arrays. Int is `long` with overflow checked: an overflow, a division by zero
or an index out of range calls `DaPonte.fault(...)`, which records the fault and lets the caller continue with a
safe value (an exception would stop the robot's OpMode); robot code should check `DaPonte.lastFault`.
Generic functions and records, Option/Result values and `match` are not translated yet; declarations that use
them are listed as skipped in the generated file, never silently dropped.
"""

from __future__ import annotations

from . import ir


class JavaUnsupported(Exception):
    pass


def jname(qualified: str) -> str:
    return ir.safe_name(qualified.replace(".", "__"))


safe = ir.safe_name


RUNTIME = """    /** Faults: generated code never throws; it records the fault and continues with a safe value. */
    public static final class DaPonte {
        public static volatile String lastFault = null;
        public static volatile long faults = 0;
        static void fault(String what) { lastFault = what; faults++; }
        static double div(double a, double b) { if (b == 0.0) { fault("division by zero"); return 0.0; } return a / b; }
        // floored remainder (the divisor's sign), as Da Ponte's `%`; Java's % truncates
        static long imod(long a, long b) { if (b == 0) { fault("remainder of a division by zero"); return 0; } return Math.floorMod(a, b); }
        static double mod(double a, double b) { if (b == 0.0) { fault("remainder of a division by zero"); return 0.0; } double r = a % b; return (r != 0.0 && ((r < 0) != (b < 0))) ? r + b : r; }
        static long iadd(long a, long b) { try { return Math.addExact(a, b); } catch (ArithmeticException e) { fault("Int overflow"); return 0; } }
        static long isub(long a, long b) { try { return Math.subtractExact(a, b); } catch (ArithmeticException e) { fault("Int overflow"); return 0; } }
        static long imul(long a, long b) { try { return Math.multiplyExact(a, b); } catch (ArithmeticException e) { fault("Int overflow"); return 0; } }
        static long ineg(long a) { try { return Math.negateExact(a); } catch (ArithmeticException e) { fault("Int overflow"); return 0; } }
        static long iabs(long a) { return a < 0 ? ineg(a) : a; }
        static long ipow(long b, long e) { long r = 1; for (long i = 0; i < e; i++) r = imul(r, b); return r; }
        static long ishl(long a, long n) { if (n < 0 || n > 63) { fault("shift out of range"); return 0; } long r = a; for (long k = 0; k < n; k++) r = imul(r, 2); return r; }
        static long ishr(long a, long n) { if (n < 0 || n > 63) { fault("shift out of range"); return 0; } return a >> n; }
        static long toInt(double x) {
            if (!(x >= -9223372036854775808.0 && x < 9223372036854775808.0)) { fault("Int overflow"); return 0; }
            return (long) x;
        }
        static long iround(double x) { double a = Math.abs(x), w = Math.floor(a); double r = a - w >= 0.5 ? w + 1 : w; return toInt(x < 0 ? -r : r); }
        static long ifloor(double x) { return toInt(Math.floor(x)); }
        static long iceil(double x) { return toInt(Math.ceil(x)); }
        static int idx(int len, long i) { if (i < 0 || i >= len) { fault("index out of range"); return -1; } return (int) i; }
        static double at(double[] a, long i) { int k = idx(a.length, i); return k < 0 ? 0.0 : a[k]; }
        static long at(long[] a, long i) { int k = idx(a.length, i); return k < 0 ? 0L : a[k]; }
        static boolean at(boolean[] a, long i) { int k = idx(a.length, i); return k >= 0 && a[k]; }
        static <T> T at(T[] a, long i) { int k = idx(a.length, i); return k < 0 ? (a.length > 0 ? a[0] : null) : a[k]; }
    }
"""


class JavaGen:
    def __init__(self, prog: ir.Program):
        self.p = prog
        self.tmp = 0

    def jtype(self, t: ir.IRType) -> str:
        if t.kind == "num":
            return "double"
        if t.kind == "int":
            return "long"
        if t.kind == "bool":
            return "boolean"
        if t.kind == "msg":
            return "int"  # a message number: the host keeps the words (roadmap item 172)
        if t.kind in ("record", "enum"):
            if t.targs:
                raise JavaUnsupported("generic records are not translated to Java yet")
            return jname(t.name)
        if t.kind == "array":
            return self.jtype(t.elem) + "[]"  # type: ignore[arg-type]
        raise JavaUnsupported(f"{t.kind} values are not translated to Java yet")

    def lit(self, x: ir.Lit) -> str:
        if isinstance(x.value, bool):
            return "true" if x.value else "false"
        if x.type.kind == "msg":
            return str(int(x.value))
        if x.type.kind == "int":
            return f"{int(x.value)}L"
        v = float(x.value)
        if v != v:
            return "Double.NaN"
        if v in (float("inf"), float("-inf")):
            return "Double.POSITIVE_INFINITY" if v > 0 else "Double.NEGATIVE_INFINITY"
        r = repr(v)
        return r if ("." in r or "e" in r) else r + ".0"

    def e(self, x: ir.IRExpr) -> str:
        if isinstance(x, ir.Lit):
            return self.lit(x)
        if isinstance(x, ir.Local):
            return safe(x.name)
        if isinstance(x, ir.Global):
            return jname(x.qualified)
        if isinstance(x, ir.CallFn):
            if x.targs:
                raise JavaUnsupported("generic functions are not translated to Java yet")
            return f"{jname(x.qualified)}(" + ", ".join(self.e(a) for a in x.args) + ")"
        if isinstance(x, ir.Builtin):
            fn = {"sqrt": "Math.sqrt", "abs": "Math.abs", "sin": "Math.sin", "cos": "Math.cos", "pow": "Math.pow",
                  "tan": "Math.tan", "asin": "Math.asin", "acos": "Math.acos", "atan": "Math.atan",
                  "atan2": "Math.atan2", "exp": "Math.exp", "ln": "Math.log", "log": "Math.log", "log10": "Math.log10",
                  "cbrt": "Math.cbrt",
                  "ipow": "DaPonte.ipow", "round": "DaPonte.iround", "floor": "DaPonte.ifloor", "ceil": "DaPonte.iceil",
                  "shift_left": "DaPonte.ishl", "shift_right": "DaPonte.ishr", "min": "Math.min", "max": "Math.max"}.get(x.name)
            if x.name in ("bit_and", "bit_or", "bit_xor"):
                op = {"bit_and": "&", "bit_or": "|", "bit_xor": "^"}[x.name]
                return f"({self.e(x.args[0])} {op} {self.e(x.args[1])})"
            if x.name == "abs" and x.type.kind == "int":
                fn = "DaPonte.iabs"
            return f"{fn}(" + ", ".join(self.e(a) for a in x.args) + ")"
        if isinstance(x, ir.BinOp):
            if x.op == "/":
                return f"DaPonte.div({self.e(x.left)}, {self.e(x.right)})"
            if x.op == "%":
                fn = "imod" if x.type.kind == "int" else "mod"
                return f"DaPonte.{fn}({self.e(x.left)}, {self.e(x.right)})"
            if x.type.kind == "int" and x.op in ("+", "-", "*"):
                fn = {"+": "iadd", "-": "isub", "*": "imul"}[x.op]
                return f"DaPonte.{fn}({self.e(x.left)}, {self.e(x.right)})"
            return f"({self.e(x.left)} {x.op} {self.e(x.right)})"
        if isinstance(x, ir.UnOp):
            if x.op == "-" and x.type.kind == "int":
                return f"DaPonte.ineg({self.e(x.operand)})"
            return f"({x.op}{self.e(x.operand)})"
        if isinstance(x, ir.Cond):
            return f"({self.e(x.cond)} ? {self.e(x.then)} : {self.e(x.otherwise)})"
        if isinstance(x, ir.MakeRecord):
            return f"new {self.jtype(x.type)}(" + ", ".join(self.e(v) for _, v in x.fields) + ")"
        if isinstance(x, ir.GetField):
            return f"{self.e(x.obj)}.{safe(x.field)}"
        if isinstance(x, ir.MakeArray):
            elem = x.type.elem
            items = ", ".join(f"(double) {self.e(i)}" if i.type.kind == "int" and elem.kind == "num" else self.e(i)
                              for i in x.items)
            return f"new {self.jtype(elem)}[]{{{items}}}"  # type: ignore[arg-type]
        if isinstance(x, ir.GetIndex):
            return f"DaPonte.at({self.e(x.obj)}, {self.e(x.index)})"
        if isinstance(x, ir.Variant):
            return f"{jname(x.type.name)}.{safe(x.variant)}"
        raise JavaUnsupported(f"{type(x).__name__} is not translated to Java yet")

    def stmts(self, ss: list, ind: str) -> list[str]:
        out = []
        for s in ss:
            if isinstance(s, ir.Let):
                q = "" if s.mutable else "final "
                out.append(f"{ind}{q}{self.jtype(s.type)} {safe(s.name)} = {self.e(s.value)};")
            elif isinstance(s, ir.Set):
                out.append(f"{ind}{safe(s.name)} = {self.e(s.value)};")
            elif isinstance(s, ir.ForRange):
                self.tmp += 1
                k = f"daponte_i{self.tmp}"
                out.append(f"{ind}for (long {k} = {self.e(s.low)}; {k} < {self.e(s.high)}; ++{k}) {{")
                out.append(f"{ind}    final long {safe(s.var)} = {k};")
                out += self.stmts(s.body, ind + "    ")
                out.append(f"{ind}}}")
            elif isinstance(s, ir.ForEach):
                out.append(f"{ind}for (final {self.jtype(s.type)} {safe(s.var)} : {self.e(s.items)}) {{")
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

    def generate(self, class_name: str, package: str | None, title: str) -> str:
        out = []
        if package:
            out += [f"package {package};", ""]
        out += [f"// {title}: generated by Da Ponte from the .dp source. Edit the source, not this file.",
                "// Quantities are doubles in SI units (m, kg, s, rad); Int is long with overflow checked.",
                f"public final class {class_name} {{", f"    private {class_name}() {{}}", "", RUNTIME]
        skipped = dict(self.p.skipped)
        for name, et in self.p.enums.items():
            out += [f"    public enum {jname(name)} {{ {', '.join(safe(v) for v in et.variants)} }}", ""]
        for name, rt in self.p.records.items():
            if rt is None:  # a record whose fields were not lowered: what used it is listed as not compiled
                continue
            try:
                if rt.tparams:
                    raise JavaUnsupported("generic records are not translated to Java yet")
                fields = [(safe(f), self.jtype(ft)) for f, ft in rt.fields]
            except JavaUnsupported as err:
                skipped[name] = (str(err), None)
                continue
            out.append(f"    public static final class {jname(name)} {{")
            out += [f"        public final {t} {f};" for f, t in fields]
            out.append(f"        public {jname(name)}(" + ", ".join(f"{t} {f}" for f, t in fields) + ") {")
            out += [f"            this.{f} = {f};" for f, _ in fields]
            out += ["        }", "    }", ""]
        for name, c in self.p.constants.items():
            try:
                out.append(f"    public static final {self.jtype(c.type)} {jname(name)} = {self.e(c.value)};")
            except JavaUnsupported as err:
                skipped[name] = (str(err), None)
        out.append("")
        for name, fn in self.p.functions.items():
            try:
                if fn.tparams:
                    raise JavaUnsupported("generic functions are not translated to Java yet")
                params = ", ".join(f"final {self.jtype(t)} {safe(n)}" for n, t in fn.params)
                body = self.stmts(fn.body, "        ")
                result = self.e(fn.result) if fn.result is not None else None
                head = f"    public static {self.jtype(fn.ret)} {jname(name)}({params}) {{"
            except JavaUnsupported as err:
                skipped[name] = (str(err), None)
                continue
            out += [f"    /** {line} */" for line in fn.doc.splitlines()[:1]]
            out += [head] + body + ([f"        return {result};"] if result is not None else []) + ["    }", ""]
        for c in self.p.controllers:
            tick = self.p.functions.get(c.tick.qualified)
            if tick is None or c.tick.qualified in skipped:
                continue
            st, step, inp = (self.jtype(self.p.constants[c.initial.qualified].type), self.jtype(tick.ret),
                             self.jtype(tick.params[1][1]))
            out += [f"    /** Controller {c.module}: declared rate {c.rate:g} Hz (a request; measure it on the robot). */",
                    f"    public static final class {c.module}_controller {{",
                    f"        public static final double RATE_HZ = {c.rate!r};",
                    f"        public static final double PERIOD_S = {1.0 / c.rate!r};"]
            if c.max_age is not None:
                out.append(f"        public static final double MAX_INPUT_AGE_S = {c.max_age!r};")
            out += [f"        public {st} state = {jname(c.initial.qualified)};",
                    f"        public {step} step(final {inp} input) {{"]
            if c.max_age is not None:
                out.append(f"            final {step} s = input.age > MAX_INPUT_AGE_S ? {jname(c.on_stale.qualified)}(state)"
                           f" : {jname(c.tick.qualified)}(state, input);")
            else:
                out.append(f"            final {step} s = {jname(c.tick.qualified)}(state, input);")
            out += ["            state = s.state;", "            return s;", "        }", "    }", ""]
        for name, (reason, span) in skipped.items():
            where = f" [{span.location()}]" if span is not None else ""
            out.append(f"    // not translated: {name}: {reason}{where}")
        out.append("}")
        self.skipped = skipped
        return "\n".join(out) + "\n"


def generate(prog: ir.Program, class_name: str, package: str | None = None, title: str = "") -> tuple[str, dict]:
    g = JavaGen(prog)
    text = g.generate(class_name, package, title or class_name)
    return text, g.skipped


def harness(prog: ir.Program, class_name: str, skipped: dict) -> str:
    """A main class that prints every numeric/Bool/enum constant, for comparing against Da Ponte."""
    lines = [f"public final class {class_name}Check {{",
             "    static void flat(String n, double v) { System.out.println(n + \"=\" + Double.toString(v)); }",
             "    public static void main(String[] args) {"]

    def emit(path: str, expr: str, t: ir.IRType) -> None:
        if t.kind in ("num", "int"):
            lines.append(f'        flat("{path}", (double) {expr});')
        elif t.kind == "bool":
            lines.append(f'        flat("{path}", {expr} ? 1.0 : 0.0);')
        elif t.kind == "enum":
            lines.append(f'        flat("{path}", (double) {expr}.ordinal());')
        elif t.kind == "record":
            for f, ft in t.fields:
                emit(f"{path}.{f}", f"{expr}.{safe(f)}", ft)

    for name, c in prog.constants.items():
        if name not in skipped and c.type.kind in ("num", "int", "bool", "enum", "record"):
            emit(name, f"{class_name}.{jname(name)}", c.type)
    lines += ["    }", "}"]
    return "\n".join(lines) + "\n"
