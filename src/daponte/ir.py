"""Typed intermediate representation (spec 8.2, "typed language IR").

Lowered from a checked program. Everything a backend needs is explicit:
- every name is resolved to a local, a parameter, or a qualified global;
- every expression carries its type;
- quantities are plain SI numbers, and their dimension and unit are kept as documentation;
- default arguments are filled in, named arguments are put in order;
- record construction, field access and enum variants are explicit nodes.

Only the core language lowers (numbers, quantities, Bool, records, enums, arrays, functions,
statements). Domain values such as parts, robots and CNC jobs live on the host and are reported
as IR_UNSUPPORTED if device code tries to use them.

Tolerances are not carried: device code computes with nominal values (spec 6.8, "use by other
domains"); the analysis stays on the host.

Text is a message number on the device (roadmap item 172): every text literal device code uses gets one, the same
text the same number, so `==` and `!=` mean what they mean on the host; the numbers and their words are a table the
host keeps (Program.messages, written next to the generated code), so a board sends 3 and the brain prints "joint
jammed". Joining texts and text(...) stay on the host.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import generics
from . import typesys as T
from . import units
from .checker import BUILTINS, Checker, GEOM_BUILTINS, Symbol
from .diagnostics import DiagnosticBag
from .source import Span
from .syntax import (
    Assign, Binary, Block, BoolLit, Call, Const, Expr, Fn, ForStmt, IfExpr, IfStmt, Index, LocalConst, Member,
    WhileStmt, ReturnStmt, BreakStmt, ContinueStmt,
    Match, Name, NoneLit, NumberLit, QuantityLit, TextLit, Toleranced, Unary, ArrayLit,
)

from .reserved import RESERVED, safe_name  # noqa: E402,F401  (the names every backend writes)

# ------------------------------------------------------------------ types


@dataclass(frozen=True)
class IRType:
    """kind: 'num' | 'int' | 'bool' | 'msg' | 'array' | 'record' | 'enum' | 'option' | 'result'. 'msg' is a text's
    message number (see the module's note).
    'int' is a signed 64-bit Int. 'option' uses elem; 'result' uses elem (ok) and err."""

    kind: str
    dim: tuple = units.DIMLESS  # for 'num'
    qkind: str | None = None  # semantic kind, e.g. 'torque', 'angle'
    elem: "IRType | None" = None  # for 'array'
    name: str = ""  # qualified record/enum name
    fields: tuple = ()  # for 'record': ((name, IRType), ...)
    variants: tuple = ()  # for 'enum'
    err: "IRType | None" = None  # for 'result'
    targs: tuple = ()  # for an instance of a generic record: its type arguments
    tparams: tuple = ()  # for a generic record's declaration: its parameter names

    def describe(self) -> str:
        if self.kind == "param":
            return f"type parameter {self.name}"
        if self.kind == "int":
            return "Int (64-bit, overflow checked)"
        if self.kind == "num":
            if self.dim == units.DIMLESS and self.qkind is None:
                return "number"
            u = units.display_unit(self.dim, self.qkind)
            base = units.type_name_for(self.dim, self.qkind)
            return f"{base} [SI{', shown as ' + u.text if u.text else ''}]"
        if self.kind == "array":
            return f"list of {self.elem.describe()}"  # type: ignore[union-attr]
        if self.kind == "option":
            return f"optional {self.elem.describe()}"  # type: ignore[union-attr]
        if self.kind == "result":
            return f"result of {self.elem.describe()} or error {self.err.describe()}"  # type: ignore[union-attr]
        if self.kind in ("record", "enum"):
            return self.name
        if self.kind == "msg":
            return "message (a number on the device; its text stays on the host)"
        return self.kind


NUMBER = IRType("num")
INT = IRType("int")
BOOL = IRType("bool")
MSG = IRType("msg")


# ------------------------------------------------------------------ expressions


@dataclass
class IRExpr:
    type: IRType


@dataclass
class Lit(IRExpr):
    value: float | bool


@dataclass
class Local(IRExpr):
    name: str


@dataclass
class Global(IRExpr):
    qualified: str


@dataclass
class CallFn(IRExpr):
    qualified: str
    args: list
    targs: list = field(default_factory=list)  # type arguments of a generic function


@dataclass
class Builtin(IRExpr):
    name: str  # sqrt, abs, sin, cos
    args: list


@dataclass
class BinOp(IRExpr):
    op: str
    left: IRExpr
    right: IRExpr


@dataclass
class UnOp(IRExpr):
    op: str
    operand: IRExpr


@dataclass
class Cond(IRExpr):
    cond: IRExpr
    then: IRExpr
    otherwise: IRExpr


@dataclass
class MakeRecord(IRExpr):
    fields: list  # [(name, IRExpr)] in declaration order


@dataclass
class GetField(IRExpr):
    obj: IRExpr
    field: str


@dataclass
class MakeArray(IRExpr):
    items: list


@dataclass
class GetIndex(IRExpr):
    obj: IRExpr
    index: IRExpr


@dataclass
class Variant(IRExpr):
    variant: str


@dataclass
class MakeOption(IRExpr):
    value: "IRExpr | None"  # None for `none`


@dataclass
class MakeResult(IRExpr):
    ok: bool
    value: IRExpr


@dataclass
class MatchExpr(IRExpr):
    subject: IRExpr
    arms: list  # [(kind, bound name or None, enum variant or None, body IRExpr)]; exhaustive, in order


# ------------------------------------------------------------------ statements and declarations


@dataclass
class Let:
    name: str
    type: IRType
    value: IRExpr
    mutable: bool


@dataclass
class Set:
    name: str
    value: IRExpr


@dataclass
class ForRange:
    var: str
    low: IRExpr
    high: IRExpr
    body: list


@dataclass
class ForEach:
    var: str
    type: IRType
    items: IRExpr
    body: list


@dataclass
class IfThen:
    cond: IRExpr
    then: list
    otherwise: list | None


@dataclass
class While:
    cond: IRExpr
    body: list


@dataclass
class Return:
    """`return e;` before the end of a function's body."""

    value: IRExpr


@dataclass
class Break:
    pass


@dataclass
class Continue:
    pass


@dataclass
class Function:
    qualified: str
    params: list  # [(name, IRType)]
    ret: IRType
    body: list
    result: IRExpr | None  # None: the body returns on every path before its end
    doc: str = ""
    tparams: list = field(default_factory=list)  # names of a generic function's type parameters


@dataclass
class Constant:
    qualified: str
    type: IRType
    value: IRExpr


@dataclass
class Program:
    records: dict = field(default_factory=dict)  # qualified -> IRType
    enums: dict = field(default_factory=dict)
    constants: dict = field(default_factory=dict)  # qualified -> Constant
    functions: dict = field(default_factory=dict)  # qualified -> Function
    skipped: dict = field(default_factory=dict)  # qualified -> reason (host-only declarations)
    controllers: list = field(default_factory=list)  # std_control.ControlInfo whose tick and initial were lowered
    messages: dict = field(default_factory=dict)  # text -> its message number (1, 2, ...), for the host's table

    def message(self, text: str) -> int:
        if text not in self.messages:
            self.messages[text] = len(self.messages) + 1
        return self.messages[text]


# ------------------------------------------------------------------ lowering


class Unsupported(Exception):
    def __init__(self, message: str, span: Span):
        super().__init__(message)
        self.span = span


class Lowerer:
    def __init__(self, checker: Checker, check_only: bool = False):
        self.ck = checker
        self.check_only = check_only  # checking compilability: host-computed numbers are not evaluated
        self.prog = Program()
        self.diags = DiagnosticBag()

    # ---- types

    def irtype(self, t: T.Type, span: Span) -> IRType:
        if isinstance(t, T.TypeParam):
            return IRType("param", name=t.pname)
        if isinstance(t, T.OptionType):
            if t.elem is None:
                raise Unsupported("the type of this `none` is not known here; declare it, "
                                  "e.g. const x: Option<Length> = none;", span)
            return IRType("option", elem=self.irtype(t.elem, span))
        if isinstance(t, T.ResultType):
            if t.ok is None or t.err is None:
                raise Unsupported("the full type of this ok(...)/err(...) is not known here; declare it, "
                                  "e.g. const r: Result<Length, Fault> = ok(1 mm);", span)
            return IRType("result", elem=self.irtype(t.ok, span), err=self.irtype(t.err, span))
        if isinstance(t, T.QType):
            if t.integer:
                return INT
            return IRType("num", t.dim, t.kind)
        if isinstance(t, T.BoolType):
            return BOOL
        if isinstance(t, T.TextType):
            return MSG
        if isinstance(t, T.ArrayType):
            return IRType("array", elem=self.irtype(t.elem, span))
        if isinstance(t, T.RecordType):
            sym: Symbol = t.decl  # type: ignore[assignment]
            tps = sym.tparams or []
            if any(isinstance(p, T.FrameParam) for p in tps):
                raise Unsupported(f"record {sym.name} is generic over a frame; frames exist only on the host", span)
            if sym.qualified not in self.prog.records:
                self.prog.records[sym.qualified] = None  # reserve against recursion
                try:
                    fields = tuple((n, self.irtype(ft, span)) for n, ft in (sym.fields or []))
                except Unsupported:
                    del self.prog.records[sym.qualified]  # left on the host: each use of it says why
                    raise
                self.prog.records[sym.qualified] = IRType("record", name=sym.qualified, fields=fields,
                                                          tparams=tuple(p.pname for p in tps))
            if tps:  # an instance such as Pair<Length>: concrete fields, plus the type arguments
                return IRType("record", name=sym.qualified,
                              fields=tuple((n, self.irtype(ft, span)) for n, ft in t.fields),
                              targs=tuple(self.irtype(a, span) for a in t.targs))
            rec = self.prog.records[sym.qualified]
            return rec if rec is not None else IRType("record", name=sym.qualified)
        if isinstance(t, T.EnumType):
            sym = t.decl  # type: ignore[assignment]
            if any(v.fields for v in sym.node.variants):  # type: ignore[attr-defined]
                raise Unsupported(f"enum {sym.name} carries data, which exists only on the host (a board has no "
                                  "heap); device code uses an enum without data", span)
            if sym.qualified not in self.prog.enums:
                self.prog.enums[sym.qualified] = IRType(
                    "enum", name=sym.qualified, variants=tuple(v.name for v in sym.node.variants))  # type: ignore[attr-defined]
            return self.prog.enums[sym.qualified]
        raise Unsupported(f"{t} values exist only on the host and cannot be used in device code", span)

    def type_of(self, e: Expr, want: IRType | None = None) -> IRType:
        t = self.ck.node_types.get(id(e))
        if t is None:  # an empty [] or [:] takes its type from where it is used (item 179g-6)
            if want is not None:
                return want
            raise Unsupported(f"{type(e).__name__} is not available in device code", e.span)
        if want is not None and _partial(t):
            return want  # a bare none/ok/err takes its full type from where it is used
        return self.irtype(t, e.span)

    # ---- declarations

    def lower_all(self, syms: list[Symbol]) -> Program:
        for s in syms:
            try:
                if s.kind == "fn":
                    if s.node.body is None:  # type: ignore[attr-defined]
                        continue  # an interface operation: nothing to lower
                    self.function(s)
                elif s.kind == "const":
                    if s.qualified in self.prog.constants:
                        continue  # already lowered where device code uses it (global_ref)
                    node: Const = s.node  # type: ignore[assignment]
                    ct = self.irtype(s.type, node.span)
                    self.prog.constants[s.qualified] = Constant(s.qualified, ct, self.expr(node.value, set(), ct))
            except Unsupported as err:
                self.prog.skipped[s.qualified] = (str(err), err.span)
        for info in getattr(self.ck, "controllers", {}).values():
            if info.tick.qualified in self.prog.functions and info.initial.qualified in self.prog.constants \
                    and (info.on_stale is None or info.on_stale.qualified in self.prog.functions):
                self.prog.controllers.append(info)
        return self.prog

    def host_value(self, s: Symbol, ct: IRType):
        """For a constant device code refers to whose expression runs only on the host (a design's gain): its
        evaluated value, when it is a number, a truth value or an array of numbers; None otherwise. Constants no
        device code refers to stay host-only."""
        foldable = ct.kind in ("num", "int", "bool") or (ct.kind == "array" and ct.elem is not None
                                                         and ct.elem.kind == "num")
        if self.check_only:  # checking: whether the tick could run, not with what value (nothing is evaluated)
            return (Lit(ct, False) if ct.kind == "bool" else Lit(ct, 0.0)) if foldable and ct.kind != "array"                 else (MakeArray(ct, []) if foldable else None)
        if not foldable:
            return None
        if s not in getattr(self.ck, "host_values", {}):
            try:  # not evaluated yet (daponte compile): evaluate this constant and what it needs
                from .evaluator import Evaluator

                ev = getattr(self.ck, "host_evaluator", None) or Evaluator(self.ck)
                self.ck.host_evaluator = ev
                ev.const(s)
            except Exception:  # noqa: BLE001 - a failure leaves it host-only, reported as before
                return None
        v = self.ck.host_values.get(s)
        if isinstance(v, bool) and ct.kind == "bool":
            return Lit(ct, v)
        if hasattr(v, "n") and ct.kind in ("num", "int"):
            return Lit(ct, v.n)
        if isinstance(v, list) and ct.kind == "array" and ct.elem is not None and ct.elem.kind == "num" \
                and all(hasattr(x, "n") for x in v):
            return MakeArray(ct, [Lit(ct.elem, x.n) for x in v])
        return None

    def function(self, s: Symbol) -> Function:
        if s.qualified in self.prog.functions:
            return self.prog.functions[s.qualified]
        node: Fn = s.node  # type: ignore[assignment]
        if node.body is None:  # a C function (item 178j): only the native compiler's host programs call one
            raise Unsupported(f"{s.name} is a C function of an @native module", node.name_span)
        params = [(n, self.irtype(t, node.span)) for n, t, _ in s.params]
        ret = self.irtype(s.ret, node.ret.span)  # type: ignore[arg-type]
        local_names = {n for n, _ in params}
        self.local_ir = dict(params)
        if isinstance(node.body, Block):
            saved_ret, self.ret_ir = getattr(self, "ret_ir", None), ret
            try:
                body = self.stmts(node.body.stmts, local_names)
            finally:
                self.ret_ir = saved_ret
            result = self.expr(node.body.result, local_names, ret) if node.body.result is not None else None
        else:
            body, result = [], self.expr(node.body, local_names, ret)
        tps = s.tparams or []
        if any(isinstance(p, T.FrameParam) for p in tps):
            raise Unsupported(f"{s.name} is generic over a frame; frames exist only on the host", node.span)
        fn = Function(s.qualified, params, ret, body, result, doc=getattr(node, "doc", ""),
                      tparams=[p.pname for p in tps])
        self.prog.functions[s.qualified] = fn
        return fn

    def stmts(self, stmts: list, local_names: set[str]) -> list:
        out = []
        for st in stmts:
            if type(st).__name__ == "Fn":
                continue  # a local function: lifted to the module by the checker, run as its own function
            if isinstance(st, LocalConst):
                lt = self.ck.local_types.get(id(st))
                want = self.irtype(lt, st.span) if lt is not None and not _partial(lt) else None
                value = self.expr(st.value, local_names, want)
                local_names.add(st.name)
                self.local_ir[st.name] = value.type
                out.append(Let(st.name, value.type, value, st.mutable))
            elif isinstance(st, Assign):
                out.append(Set(st.name, self.expr(st.value, local_names, self.local_ir.get(st.name))))
            elif isinstance(st, ForStmt):
                local_names.add(st.var)
                if st.items is not None:
                    items = self.expr(st.items, local_names)
                    out.append(ForEach(st.var, items.type.elem, items, self.stmts(st.body, local_names)))  # type: ignore[arg-type]
                else:
                    out.append(ForRange(st.var, self.expr(st.low, local_names), self.expr(st.high, local_names),  # type: ignore[arg-type]
                                        self.stmts(st.body, local_names)))
            elif type(st).__name__ == "Require":
                raise Unsupported("require runs on the host; device code reports faults with its fault policy", st.span)
            elif type(st).__name__ == "CallStmt":
                raise Unsupported("a call made for what it does (its value dropped) runs on the host", st.span)
            elif isinstance(st, IfStmt):
                out.append(IfThen(self.expr(st.cond, local_names), self.stmts(st.then, local_names),
                                  self.stmts(st.otherwise, local_names) if st.otherwise is not None else None))
            elif isinstance(st, WhileStmt):
                out.append(While(self.expr(st.cond, local_names), self.stmts(st.body, local_names)))
            elif isinstance(st, ReturnStmt):
                out.append(Return(self.expr(st.value, local_names, self.ret_ir)))
            elif isinstance(st, BreakStmt):
                out.append(Break())
            elif isinstance(st, ContinueStmt):
                out.append(Continue())
        return out

    # ---- expressions

    def expr(self, e: Expr, local_names: set[str], want: IRType | None = None) -> IRExpr:
        t = self.type_of(e, want)
        if isinstance(e, NoneLit):
            return MakeOption(t, None)
        if isinstance(e, Match):
            subject = self.expr(e.subject, local_names)
            arms = []
            for arm in e.arms:
                p = arm.pattern
                if p.sub is not None and p.sub.kind not in ("bind", "wild"):
                    raise Unsupported("nested patterns are not available in device code yet: match the outer "
                                      "value, then match what is inside it in the arm", p.span)
                variant = self.ck.variants[id(p.variant)][1] if p.kind == "variant" else None
                if p.bind is not None:
                    local_names.add(p.bind)
                arms.append((p.kind, p.bind, variant, self.expr(arm.body, local_names, t)))
            return MatchExpr(t, subject, arms)
        if isinstance(e, NumberLit):
            return Lit(t, e.value)
        if isinstance(e, QuantityLit):
            return Lit(t, units.to_si(e.value, e.unit))
        if isinstance(e, BoolLit):
            return Lit(t, e.value)
        if isinstance(e, TextLit):
            return Lit(MSG, self.prog.message(e.value))
        if isinstance(e, Toleranced):
            return self.expr(e.nominal, local_names)  # device code uses nominal values
        if isinstance(e, Name):
            if e.ident in local_names:
                return Local(t, e.ident)
            return self.global_ref(e, t)
        if isinstance(e, Member):
            variant = self.ck.variants.get(id(e))
            if variant is not None:
                return Variant(t, variant[1])
            if id(e) in self.ck.resolved:
                return self.global_ref(e, t)
            if id(e) in self.ck.member_calls:
                raise Unsupported(f"'{e.attr}' is a computed member, worked out on the host; device code reads only "
                                  "a record's fields", e.span)
            return GetField(t, self.expr(e.obj, local_names), e.attr)
        if isinstance(e, Unary):
            if e.op == "-" and isinstance(e.operand, QuantityLit):  # a negative literal, offset units included
                return Lit(t, units.to_si(-e.operand.value, e.operand.unit))
            if e.op == "-" and isinstance(e.operand, NumberLit) and e.operand.is_int and e.operand.value == 2 ** 63:
                return Lit(t, -(2 ** 63))  # Int's least value, written down
            return UnOp(t, e.op, self.expr(e.operand, local_names))
        if isinstance(e, Binary) and e.op == "+" and t.kind == "msg":
            raise Unsupported("joining text runs on the host; on the device a text is the number of a message the "
                              "host keeps, so write each message out whole", e.span)
        if isinstance(e, Binary) and e.op == "+" and t.kind == "array":
            raise Unsupported("joining lists runs on the host; device code uses arrays of a fixed size", e.span)
        if isinstance(e, Binary):
            if e.op == "^":
                base = self.expr(e.left, local_names)
                literal = isinstance(e.right, NumberLit) or (isinstance(e.right, Unary) and e.right.op == "-"
                                                             and isinstance(e.right.operand, NumberLit))
                if not literal:  # a computed exponent: only on a plain number, so a real power
                    return Builtin(t, "pow", [base, self.expr(e.right, local_names)])
                n = e.right.value if isinstance(e.right, NumberLit) else -e.right.operand.value  # type: ignore[union-attr]
                if t.kind == "int":
                    return Builtin(t, "ipow", [base, Lit(INT, n)])
                return Builtin(t, "pow", [base, Lit(NUMBER, n)])
            left, right = self.expr(e.left, local_names), self.expr(e.right, local_names)
            if e.op in ("==", "!=") and left.type.kind == "record":  # records compare field by field
                same = _fields_equal(left, right)
                return same if e.op == "==" else UnOp(BOOL, "!", same)
            return BinOp(t, e.op, left, right)
        if isinstance(e, IfExpr):
            return Cond(t, self.expr(e.cond, local_names), self.expr(e.then, local_names, t),
                        self.expr(e.otherwise, local_names, t))
        if isinstance(e, ArrayLit):
            if (want is not None and want.kind == "array" and t.elem is not None and want.elem is not None
                    and t.elem.kind == "int" and want.elem.kind == "num"):
                t = want  # [1, 2, 3] where a list of Scalars is expected: store doubles (Int widens)
            return MakeArray(t, [self.expr(i, local_names, t.elem) for i in e.items])
        if isinstance(e, Index):
            return GetIndex(t, self.expr(e.obj, local_names), self.expr(e.index, local_names))
        if isinstance(e, Call):
            return self.call(e, t, local_names)
        raise Unsupported(f"{type(e).__name__} is not available in device code", e.span)

    def global_ref(self, e: Expr, t: IRType) -> IRExpr:
        sym = self.ck.resolved.get(id(e))
        if sym is None or sym.kind != "const":
            raise Unsupported("only constants and functions can be referenced in device code", e.span)
        if sym.qualified not in self.prog.constants:
            node: Const = sym.node  # type: ignore[assignment]
            self.prog.constants[sym.qualified] = None  # type: ignore[assignment]  # guard against cycles
            ct = self.irtype(sym.type, node.span)
            try:
                value = self.expr(node.value, set(), ct)  # a bare none or [] takes the declared type
            except Unsupported:
                value = self.host_value(sym, ct)  # computed on the host (a design's gain): its value
                if value is None:
                    del self.prog.constants[sym.qualified]  # host-only: the referring declaration is skipped too
                    raise
            self.prog.constants[sym.qualified] = Constant(sym.qualified, ct, value)
            self.prog.skipped.pop(sym.qualified, None)  # host-only as a declaration, but device code needs its value
        return Global(t, sym.qualified)

    def call(self, e: Call, t: IRType, local_names: set[str]) -> IRExpr:
        if id(e) in self.ck.std_calls or id(e) in self.ck.methods:
            raise Unsupported("domain operations (CAD, mechanics, motion, simulation, CNC) run on the host, "
                              "not in device code", e.span)
        rec = self.ck.record_ctors.get(id(e))
        if rec is not None:
            ftypes = dict(t.fields)
            args = list(e.args)
            base = None
            if id(e) in getattr(self.ck, "record_bases", ()):  # R(base, field: v): the rest read from base
                base = self.expr(args[0].value, local_names, t)
                args = args[1:]
            given = {a.name: self.expr(a.value, local_names, ftypes.get(a.name)) for a in args}
            return MakeRecord(t, [(n, given[n] if n in given else GetField(ftypes[n], base, n))
                                  for n, _ in (rec.fields or [])])
        if isinstance(e.callee, Name) and id(e.callee) not in self.ck.resolved and e.callee.ident in BUILTINS:
            name = e.callee.ident
            if name in GEOM_BUILTINS:
                raise Unsupported(f"{name}() (frames and geometry) is host-only in this build", e.span)
            if name in ("upper", "lower"):
                raise Unsupported(f"{name}() is tolerance analysis; it runs on the host, and device code "
                                  "computes with nominal values", e.span)
            if name in ("some", "ok", "err"):
                inner_want = t.err if name == "err" else t.elem
                inner = self.expr(e.args[0].value, local_names, inner_want)
                return MakeOption(t, inner) if name == "some" else MakeResult(t, name == "ok", inner)
            if name == "len":
                raise Unsupported("len() runs on the host in this build; device arrays have a fixed size", e.span)
            if name == "text":
                raise Unsupported("text(...) writes a number out as words, which runs on the host; a device sends "
                                  "the number itself, or a fixed message", e.span)
            if name in ("put", "remove"):
                raise Unsupported(f"{name}() on a map runs on the host; device code has no maps", e.span)
            values = [a.value for a in e.args if a.name is None]
            if name in ("min", "max") and len(values) >= 2:  # of values, not of a list: taken a pair at a time
                out = self.expr(values[0], local_names)
                for v in values[1:]:
                    out = Builtin(t, name, [out, self.expr(v, local_names)])
                return out
            if name in ("sum", "min", "max", "any", "all", "first", "get"):
                raise Unsupported(f"{name}() over a list runs on the host in this build; device code loops over "
                                  "its fixed-size arrays", e.span)
            if name == "verdict":
                raise Unsupported("verdict() makes a test result, which exists only on the host", e.span)
            if name in ("code", "char", "slice", "find", "starts_with", "ends_with", "split", "join", "trim",
                        "parse_int", "parse_number"):
                raise Unsupported(f"{name}() works on text, which exists only on the host", e.span)
            if name in ("bit_and", "bit_or", "bit_xor", "shift_left", "shift_right"):
                return Builtin(t, name, [self.expr(e.args[0].value, local_names),
                                         self.expr(e.args[1].value, local_names)])
            if name == "atan2":
                return Builtin(t, "atan2", [self.expr(e.args[0].value, local_names),
                                            self.expr(e.args[1].value, local_names)])
            arg = self.expr(e.args[0].value, local_names)
            if name in ("synthetic", "catalog", "measured", "fitted", "inferred", "unwrap_provenance"):
                value = next(a for a in e.args if a.name is None)
                return self.expr(value.value, local_names)
            if name in ("nominal", "radians", "torque", "energy", "frequency", "angular_velocity"):
                return arg  # same number on the device; only the static type changes
            return Builtin(t, name, [arg])
        sym = self.ck.resolved.get(id(e.callee))
        if sym is None or sym.kind != "fn":
            raise Unsupported("this call cannot be compiled for the device", e.span)
        fn = self.function(sym)
        names = [p[0] for p in sym.params]
        slots: dict[str, IRExpr] = {}
        ptypes = dict(fn.params)
        targs = []
        if fn.tparams:
            bindings = self.ck.generic_calls[id(e)]
            b = dict(zip(sym.tparams or [], bindings))
            ptypes = {n: self.irtype(generics.subst(pt, b), e.span) for n, pt, _ in sym.params}
            targs = [self.irtype(x, e.span) for x in bindings]
        pos = 0
        for a in e.args:
            key = a.name or names[pos]
            if a.name is None:
                pos += 1
            if id(a.value) in self.ck.option_lifts:  # a plain value for an optional parameter: some(value)
                want = ptypes.get(key)
                inner = self.expr(a.value, local_names, getattr(want, "elem", None))
                slots[key] = MakeOption(want, inner)
                continue
            slots[key] = self.expr(a.value, local_names, ptypes.get(key))
        args = []
        for pname, _, default in sym.params:
            args.append(slots[pname] if pname in slots else self.expr(default, set()))  # type: ignore[arg-type]
        return CallFn(t, fn.qualified, args, targs)


def _partial(t) -> bool:
    """True for an Option/Result type with a part not known yet (from a bare none, ok(x) or err(e))."""
    if isinstance(t, T.OptionType):
        return t.elem is None or _partial(t.elem)
    if isinstance(t, T.ResultType):
        return t.ok is None or t.err is None or _partial(t.ok) or _partial(t.err)
    if isinstance(t, T.ArrayType):
        return _partial(t.elem)
    return False


def lower(checker: Checker, symbols: list[Symbol], check_only: bool = False) -> Program:
    return Lowerer(checker, check_only).lower_all(symbols)


# ------------------------------------------------------------------ readable dump (`daponte ir`)


def show_expr(e: IRExpr) -> str:
    if isinstance(e, Lit):
        if isinstance(e.value, bool):
            return "true" if e.value else "false"
        return f"{e.value:.12g}"
    if isinstance(e, (Local,)):
        return e.name
    if isinstance(e, Global):
        return "@" + e.qualified
    if isinstance(e, CallFn):
        ta = f"<{', '.join(a.describe() for a in e.targs)}>" if e.targs else ""
        return f"call @{e.qualified}{ta}(" + ", ".join(show_expr(a) for a in e.args) + ")"
    if isinstance(e, Builtin):
        return f"{e.name}(" + ", ".join(show_expr(a) for a in e.args) + ")"
    if isinstance(e, BinOp):
        return f"({show_expr(e.left)} {e.op} {show_expr(e.right)})"
    if isinstance(e, UnOp):
        return f"{e.op}{show_expr(e.operand)}"
    if isinstance(e, Cond):
        return f"(if {show_expr(e.cond)} then {show_expr(e.then)} else {show_expr(e.otherwise)})"
    if isinstance(e, MakeRecord):
        return f"{e.type.name}{{" + ", ".join(f"{n}: {show_expr(v)}" for n, v in e.fields) + "}"
    if isinstance(e, GetField):
        return f"{show_expr(e.obj)}.{e.field}"
    if isinstance(e, MakeArray):
        return "[" + ", ".join(show_expr(i) for i in e.items) + "]"
    if isinstance(e, GetIndex):
        return f"{show_expr(e.obj)}[{show_expr(e.index)}]"
    if isinstance(e, Variant):
        return f"{e.type.name}.{e.variant}"
    if isinstance(e, MakeOption):
        return "none" if e.value is None else f"some({show_expr(e.value)})"
    if isinstance(e, MakeResult):
        return f"{'ok' if e.ok else 'err'}({show_expr(e.value)})"
    if isinstance(e, MatchExpr):
        arms = []
        for kind, bind, variant, body in e.arms:
            pat = variant if kind == "variant" else "_" if kind == "wild" else (
                kind if kind == "none" else f"{kind}({bind or '_'})")
            arms.append(f"{pat} => {show_expr(body)}")
        return f"(match {show_expr(e.subject)} {{ " + ", ".join(arms) + " })"
    return "?"


def _fields_equal(a: IRExpr, b: IRExpr) -> IRExpr:
    """a == b for two records: each field equal, a record field compared the same way."""
    out: IRExpr | None = None
    for name, ft in a.type.fields:
        fa, fb = GetField(ft, a, name), GetField(ft, b, name)
        one = _fields_equal(fa, fb) if ft.kind == "record" else BinOp(BOOL, "==", fa, fb)
        out = one if out is None else BinOp(BOOL, "&&", out, one)
    return out if out is not None else Lit(BOOL, True)


def show_stmts(stmts: list, indent: str) -> list[str]:
    out = []
    for s in stmts:
        if isinstance(s, Let):
            out.append(f"{indent}{'var' if s.mutable else 'let'} {s.name}: {s.type.describe()} = {show_expr(s.value)}")
        elif isinstance(s, Set):
            out.append(f"{indent}{s.name} := {show_expr(s.value)}")
        elif isinstance(s, ForRange):
            out.append(f"{indent}for {s.var} in {show_expr(s.low)} ..< {show_expr(s.high)}:")
            out += show_stmts(s.body, indent + "    ")
        elif isinstance(s, ForEach):
            out.append(f"{indent}for {s.var} in {show_expr(s.items)}:")
            out += show_stmts(s.body, indent + "    ")
        elif isinstance(s, IfThen):
            out.append(f"{indent}if {show_expr(s.cond)}:")
            out += show_stmts(s.then, indent + "    ")
            if s.otherwise is not None:
                out.append(f"{indent}else:")
                out += show_stmts(s.otherwise, indent + "    ")
        elif isinstance(s, While):
            out.append(f"{indent}while {show_expr(s.cond)}:")
            out += show_stmts(s.body, indent + "    ")
        elif isinstance(s, Return):
            out.append(f"{indent}return {show_expr(s.value)}")
        elif isinstance(s, Break):
            out.append(f"{indent}break")
        elif isinstance(s, Continue):
            out.append(f"{indent}continue")
    return out


def dump(prog: Program) -> str:
    out = ["; Da Ponte typed IR. Numbers are in SI units (m, kg, s, rad); each type says what a number means",
           "; and how Da Ponte displays it. @name is a global; plain names are parameters and locals.", ""]
    for name, rt in prog.records.items():
        out.append(f"record {name}:")
        out += [f"    {f}: {ft.describe()}" for f, ft in rt.fields]
    for name, et in prog.enums.items():
        out.append(f"enum {name}: {', '.join(et.variants)}")
    if prog.records or prog.enums:
        out.append("")
    for name, c in prog.constants.items():
        out.append(f"const @{name}: {c.type.describe()} = {show_expr(c.value)}")
    if prog.constants:
        out.append("")
    for name, f in prog.functions.items():
        params = ", ".join(f"{p}: {t.describe()}" for p, t in f.params)
        generic = f"<{', '.join(f.tparams)}>" if f.tparams else ""
        out += [f"; {line}" for line in f.doc.splitlines()]
        out.append(f"fn @{name}{generic}({params}) -> {f.ret.describe()}:")
        out += show_stmts(f.body, "    ")
        if f.result is not None:
            out.append(f"    return {show_expr(f.result)}")
        out.append("")
    for name, (reason, span) in prog.skipped.items():
        out.append(f"; host only (not lowered): @{name}: {reason}  [{span.location()}]")
    return "\n".join(out).rstrip() + "\n"
