"""Host IR (roadmap item 178d): a whole host program, lowered for the host C++ backend.

The device IR (ir.py) is for boards: no heap, fixed-size arrays, text as message numbers. A program that runs on
the host computer (a compiler, a tool) needs the rest of the language: text, lists that grow, maps, enums with
data, nested patterns, calls made for what they do, `require`, and `std.io`. HostLowerer extends the device
Lowerer with exactly those, so the device path is unchanged; what still cannot be compiled (domain operations such
as CAD or simulation, tolerance analysis, frames) is reported with its reason, as for the device.

Patterns are kept as trees, since host matches nest: ("wild",), ("bind", name), ("none",), ("some", p),
("ok", p), ("err", p), ("variant", name, [(field, p), ...]).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import typesys as T
from . import units
from .checker import BUILTINS, GEOM_BUILTINS, Symbol
from .ir import (BOOL, INT, NUMBER, BinOp, Builtin, IRExpr, IRType, Let, Lit, Local, Lowerer, MakeArray, Set,
                 Unsupported, ForEach, ForRange, IfThen, While, Return, Break, Continue, _partial)
from .syntax import Assign, Binary, Call, ForStmt, IfStmt, LocalConst, Match, Member, Name, TextLit

TEXT = IRType("text")
RUN_RECORD = "std.io.ProgramRun"  # io.run's result; the runtime defines it (vy::ProgramRun)


@dataclass
class MakeVariant(IRExpr):
    variant: str
    fields: list  # [(name, IRExpr)] in declaration order


@dataclass
class MakeMap(IRExpr):
    entries: list  # [(key IRExpr, value IRExpr)]


@dataclass
class HostMatch(IRExpr):
    subject: IRExpr
    arms: list  # [(pattern tree, body IRExpr)], in order; the checker has proven them exhaustive


@dataclass
class StdCall(IRExpr):
    fn: str  # a std.io operation
    args: list


@dataclass
class ListFrom(IRExpr):
    """[elem for var in items if cond] or [elem for var in low..high if cond]."""

    var: str
    var_type: IRType
    items: "IRExpr | None"
    low: "IRExpr | None"
    high: "IRExpr | None"
    cond: "IRExpr | None"
    elem: IRExpr
    flat: bool = False  # elem is a list (an inner comprehension), joined to the others


@dataclass
class FnValue(IRExpr):
    """A named function used as a value (its type is kind 'fn': targs are the parameters, then the result)."""

    qualified: str


@dataclass
class CallValue(IRExpr):
    """A call of a function held as a value: a parameter, a constant or a field of type fn(A, B) -> R."""

    callee: IRExpr
    args: list


@dataclass
class Do:
    """A call made for what it does; its value is dropped."""

    expr: IRExpr


@dataclass
class Check:
    """require(cond, why, code: CODE): stop the program with the diagnostic when cond is false."""

    cond: IRExpr
    why: IRExpr
    code: str


HOST_BUILTINS = ("len", "text", "sum", "min", "max", "any", "all", "first", "get", "has", "keys", "values", "put",
                 "remove", "code", "char", "slice", "find", "starts_with", "ends_with", "split", "join", "trim",
                 "parse_int", "parse_number")


class HostLowerer(Lowerer):
    def __init__(self, checker):
        super().__init__(checker)
        self.data_enums: dict = {}  # qualified -> [(variant, [(field, IRType)])], in declaration order

    # ---- types

    def irtype(self, t: T.Type, span) -> IRType:
        if isinstance(t, T.TextType):
            return TEXT
        if isinstance(t, T.FnType):
            return IRType("fn", targs=tuple(self.irtype(p, span) for p in t.params) + (self.irtype(t.ret, span),))
        if isinstance(t, T.DictType):
            if t.key is None or t.value is None:
                raise Unsupported("the type of this empty map is not known here; declare it, e.g. "
                                  "const m: Map<Text, Int> = [:];", span)
            return IRType("map", targs=(self.irtype(t.key, span), self.irtype(t.value, span)))
        if isinstance(t, T.ArrayType) and t.elem is None:
            raise Unsupported("the type of this empty list is not known here; declare it", span)
        if isinstance(t, T.OpaqueType) and t.kind == "ProgramRun":  # io.run's result: a record of the runtime's
            rec = IRType("record", name=RUN_RECORD, fields=(("status", INT), ("output", TEXT), ("errors", TEXT)))
            self.prog.records[RUN_RECORD] = rec
            return rec
        if isinstance(t, T.EnumType) and any(v.fields for v in t.decl.node.variants):  # type: ignore[attr-defined]
            sym: Symbol = t.decl  # type: ignore[assignment]
            out = IRType("denum", name=sym.qualified,
                         variants=tuple(v.name for v in sym.node.variants))  # type: ignore[attr-defined]
            if sym.qualified not in self.data_enums:
                self.data_enums[sym.qualified] = []  # reserved first: a variant may hold this enum
                fields = sym.variant_fields or {}
                self.data_enums[sym.qualified] = [
                    (v.name, [(f, self.irtype(ft, span)) for f, ft in fields.get(v.name, [])])
                    for v in sym.node.variants]  # type: ignore[attr-defined]
            return out
        return super().irtype(t, span)

    def type_of(self, e, want: IRType | None = None) -> IRType:
        if id(e) not in self.ck.node_types and want is not None:
            return want  # an empty [] or [:] takes its type from its declaration, which the checker read instead
        return super().type_of(e, want)

    # ---- declarations

    def function(self, s: Symbol):
        """As the device's, but a function may call itself (a parser is recursive): it is registered, with its
        parameters and result type, before its body is lowered, and the caller's locals are kept."""
        from .ir import Function

        if s.qualified in self.prog.functions:
            return self.prog.functions[s.qualified]
        node = s.node
        if getattr(node, "body", 0) is None:  # a C function (item 178j): only the native compiler calls one
            raise Unsupported(f"{s.name} is a C function of an @native module", node.name_span)
        params = [(n, self.irtype(t, node.span)) for n, t, _ in s.params]
        ret = self.irtype(s.ret, node.ret.span)  # type: ignore[attr-defined]
        tps = s.tparams or []
        fn = Function(s.qualified, params, ret, [], None, doc=getattr(node, "doc", ""),  # type: ignore[arg-type]
                      tparams=[getattr(p, "pname", "") for p in tps])
        self.prog.functions[s.qualified] = fn
        saved = getattr(self, "local_ir", {})
        self.local_ir = dict(params)
        try:
            local_names = {n for n, _ in params}
            from .syntax import Block

            if isinstance(node.body, Block):
                saved_ret, self.ret_ir = getattr(self, "ret_ir", None), ret
                try:
                    fn.body = self.stmts(node.body.stmts, local_names)
                finally:
                    self.ret_ir = saved_ret
                fn.result = self.expr(node.body.result, local_names, ret) if node.body.result is not None else None
            else:
                fn.result = self.expr(node.body, local_names, ret)
        except Unsupported:
            del self.prog.functions[s.qualified]
            raise
        finally:
            self.local_ir = saved
        return fn

    # ---- statements

    def stmts(self, stmts: list, local_names: set[str]) -> list:
        out = []
        for st in stmts:
            if type(st).__name__ == "Fn":
                continue  # a local function: lifted to the module by the checker, run as its own function
            kind = type(st).__name__
            if kind == "CallStmt":
                out.append(Do(self.expr(st.call, local_names)))
            elif kind == "Require":
                out.append(Check(self.expr(st.cond, local_names), self.expr(st.why, local_names),
                                 st.code or "REQUIREMENT_FAILED"))
            elif isinstance(st, LocalConst):
                lt = self.ck.local_types.get(id(st))
                want = self.irtype(lt, st.span) if lt is not None and not _partial(lt) else None
                value = self.expr(st.value, local_names, want)
                local_names.add(st.name)
                self.local_ir[st.name] = value.type
                out.append(Let(st.name, value.type, value, st.mutable))
            elif isinstance(st, Assign):
                out.append(Set(st.name, self.expr(st.value, local_names, self.local_ir.get(st.name))))
            elif isinstance(st, ForStmt):
                inner = set(local_names) | {st.var}
                if st.items is not None:
                    items = self.expr(st.items, local_names)
                    out.append(ForEach(st.var, items.type.elem, items, self.stmts(st.body, inner)))  # type: ignore[arg-type]
                else:
                    out.append(ForRange(st.var, self.expr(st.low, local_names), self.expr(st.high, local_names),  # type: ignore[arg-type]
                                        self.stmts(st.body, inner)))
            elif isinstance(st, IfStmt):
                out.append(IfThen(self.expr(st.cond, local_names), self.stmts(st.then, set(local_names)),
                                  self.stmts(st.otherwise, set(local_names)) if st.otherwise is not None else None))
            elif kind == "WhileStmt":
                out.append(While(self.expr(st.cond, local_names), self.stmts(st.body, set(local_names))))
            elif kind == "ReturnStmt":
                out.append(Return(self.expr(st.value, local_names, self.ret_ir)))
            elif kind == "BreakStmt":
                out.append(Break())
            elif kind == "ContinueStmt":
                out.append(Continue())
            else:
                raise Unsupported(f"{kind} statements are not compiled for the host yet", st.span)
        return out

    # ---- expressions

    def expr(self, e, local_names: set[str], want: IRType | None = None) -> IRExpr:
        if isinstance(e, TextLit):
            return Lit(TEXT, e.value)  # type: ignore[arg-type]
        if isinstance(e, (Name, Member)) and not (isinstance(e, Name) and e.ident in local_names):
            sym = self.ck.resolved.get(id(e))
            if sym is not None and sym.kind == "fn":  # a named function passed as a value
                ft = IRType("fn", targs=tuple(self.irtype(pt, e.span) for _, pt, _ in sym.params)
                            + (self.irtype(sym.ret, e.span),))
                return FnValue(ft, sym.qualified)
        t = self.type_of(e, want)
        if isinstance(e, Binary) and e.op == "+" and t.kind in ("text", "array"):
            return BinOp(t, "+", self.expr(e.left, local_names, t), self.expr(e.right, local_names, t))
        if isinstance(e, Match):
            return self.match(e, t, local_names)
        if t.kind == "denum" and id(e) in self.ck.variants:  # Tree.empty: a variant of an enum with data
            return MakeVariant(t, self.ck.variants[id(e)][1], [])
        kind = type(e).__name__
        if kind == "MapLit":
            kt, vt = t.targs
            return MakeMap(t, [(self.expr(k, local_names, kt), self.expr(v, local_names, vt)) for k, v in e.entries])
        if kind == "Comprehension":
            inner = set(local_names) | {e.var}
            if e.items is not None:
                items = self.expr(e.items, local_names)
                vt, low, high = items.type.elem, None, None
            else:
                items, vt = None, INT
                low, high = self.expr(e.low, local_names), self.expr(e.high, local_names)
            cond = self.expr(e.cond, inner) if e.cond is not None else None
            if e.flat:
                return ListFrom(t, e.var, vt, items, low, high, cond, self.expr(e.elem, inner, t), True)
            return ListFrom(t, e.var, vt, items, low, high, cond, self.expr(e.elem, inner, t.elem))
        return super().expr(e, local_names, want)

    def pattern(self, p, t: IRType, local_names: set[str]):
        if p.kind == "wild":
            return ("wild",)
        if p.kind == "bind":
            local_names.add(p.bind)
            return ("bind", p.bind)
        if p.kind == "none":
            return ("none",)
        if p.kind in ("some", "ok", "err"):
            inner = t.err if p.kind == "err" else t.elem
            return (p.kind, self.pattern(p.sub, inner, local_names))
        sym, name = self.ck.variants[id(p.variant)]
        if t.kind != "denum":
            return ("variant", name, [])
        ftypes = dict(next(fs for v, fs in self.data_enums[sym.qualified] if v == name))
        return ("variant", name, [(f, self.pattern(sub, ftypes[f], local_names)) for f, _, sub in (p.fields or [])])

    def match(self, e: Match, t: IRType, local_names: set[str]) -> IRExpr:
        subject = self.expr(e.subject, local_names)
        arms = []
        for arm in e.arms:
            names = set(local_names)
            pat = self.pattern(arm.pattern, subject.type, names)
            arms.append((pat, self.expr(arm.body, names, t)))
        return HostMatch(t, subject, arms)

    def call(self, e: Call, t: IRType, local_names: set[str]) -> IRExpr:
        if isinstance(self.ck.node_types.get(id(e.callee)), T.FnType):
            callee = self.expr(e.callee, local_names)
            return CallValue(t, callee, [self.expr(a.value, local_names, pt)
                                         for a, pt in zip(e.args, callee.type.targs)])
        variant = self.ck.variant_ctors.get(id(e))
        if variant is not None:
            sym, name = variant
            ftypes = next(fs for v, fs in self.data_enums[sym.qualified] if v == name)
            given = {a.name: a.value for a in e.args}
            return MakeVariant(t, name, [(f, self.expr(given[f], local_names, ft)) for f, ft in ftypes])
        std = self.ck.std_calls.get(id(e))
        if std is not None and std[0] == "std.io":
            from .std_io import SIGNATURES

            names = [p[0] for p in SIGNATURES[std[1]]]
            given = {}
            pos = 0
            for a in e.args:
                given[a.name or names[pos]] = a.value
                pos += a.name is None
            # an optional argument left out is None: the runtime has its default (io.run's args, input and limit)
            wants = {"args": IRType("array", elem=TEXT),  # so that an empty [] is a list of Text
                     "runs": IRType("array", elem=IRType("array", elem=TEXT))}
            return StdCall(t, std[1], [self.expr(given[n], local_names, wants.get(n)) if n in given else None
                                       for n in names])
        if (isinstance(e.callee, Name) and id(e.callee) not in self.ck.resolved and e.callee.ident in BUILTINS
                and e.callee.ident in HOST_BUILTINS):
            name = e.callee.ident
            if name == "text":
                named = {a.name: a.value for a in e.args if a.name is not None}
                value = next(a.value for a in e.args if a.name is None)
                arg = self.expr(value, local_names)
                static = self.type_of(value)  # radians(a) is a plain number though its IR is the angle's
                if static.kind == "num" and static.dim == units.DIMLESS and not static.qkind:
                    arg.type = static
                if "exact" in named:
                    return Builtin(t, "text_exact", [arg])
                plain = arg.type.kind == "int" or (arg.type.kind == "num" and arg.type.dim == units.DIMLESS
                                                   and not arg.type.qkind)
                if plain and set(named) in ({"significant"}, {"digits"}):
                    (which, n), = named.items()
                    if which == "significant" and arg.type.kind == "int":
                        return Builtin(t, "text", [arg])  # an Int is written whole, whatever the digits
                    return Builtin(t, "text_sig" if which == "significant" else "text_fixed", [arg, Lit(INT, n.value)])
                if named or (arg.type.kind == "num" and (arg.type.dim != units.DIMLESS or arg.type.qkind)):
                    raise Unsupported("text() of a quantity with units, or with digits or a unit given, is not "
                                      "compiled for the host yet; write the number out with text(x)", e.span)
                return Builtin(t, "text", [arg])
            args = []
            for i, a in enumerate(e.args):
                want = None
                if name in ("put", "remove", "get", "has") and i > 0 and t.kind in ("map", "option", "bool"):
                    m = self.expr(e.args[0].value, local_names)
                    if m.type.kind == "map":
                        want = m.type.targs[0] if i == 1 else m.type.targs[1]
                args.append(self.expr(a.value, local_names, want))
            return Builtin(t, name, args)
        return super().call(e, t, local_names)


def lower_host(checker, symbols: list[Symbol]):
    """The whole program for the host: every function and constant that can be compiled, the rest skipped with the
    reason (as Program.skipped), and the data enums' variants and fields."""
    lw = HostLowerer(checker)
    prog = lw.lower_all(symbols)
    prog.data_enums = lw.data_enums  # type: ignore[attr-defined]
    return prog
