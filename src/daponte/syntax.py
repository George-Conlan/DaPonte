"""Abstract syntax tree for Da Ponte source."""

from __future__ import annotations

from dataclasses import dataclass, field

from .source import Span
from .units import Unit


@dataclass(eq=False)
class Node:
    span: Span


# ---------------------------------------------------------------- types


@dataclass(eq=False)
class TypeExpr(Node):
    name: str
    args: list["TypeExpr | Expr"] = field(default_factory=list)
    named: dict = field(default_factory=dict)  # e.g. Fitted<Scalar, from: bench> -> {"from": "bench"}


# ---------------------------------------------------------------- expressions


@dataclass(eq=False)
class Expr(Node):
    pass


@dataclass(eq=False)
class NumberLit(Expr):
    value: float  # a Python int for integer literals (written without "." or an exponent)

    @property
    def is_int(self) -> bool:
        return isinstance(self.value, int) and not isinstance(self.value, bool)


@dataclass(eq=False)
class QuantityLit(Expr):
    value: float
    unit: Unit


@dataclass(eq=False)
class BoolLit(Expr):
    value: bool


@dataclass(eq=False)
class TextLit(Expr):
    value: str


@dataclass(eq=False)
class Name(Expr):
    ident: str


@dataclass(eq=False)
class Member(Expr):
    obj: Expr
    attr: str
    attr_span: Span


@dataclass(eq=False)
class Arg:
    name: str | None
    value: Expr
    span: Span


@dataclass(eq=False)
class Call(Expr):
    callee: Expr
    args: list[Arg]


@dataclass(eq=False)
class Index(Expr):
    obj: Expr
    index: Expr


@dataclass(eq=False)
class ArrayLit(Expr):
    items: list[Expr]


@dataclass(eq=False)
class MapLit(Expr):
    """`[key: value, ...]` (or `[:]`, empty, its types from a declaration): a Map (roadmap item 171)."""

    entries: list  # [(key Expr, value Expr)]


@dataclass(eq=False)
class Comprehension(Expr):
    """`[elem for var in items if cond]` or `[elem for var in lo..hi if cond]`: a new list (roadmap item 171)."""

    elem: Expr
    var: str
    var_span: Span
    low: Expr | None  # range form
    high: Expr | None
    items: Expr | None  # list form
    cond: Expr | None = None
    # `[e for row in grid for x in row]`: elem is the inner comprehension, and the lists it makes are joined
    flat: bool = False


@dataclass(eq=False)
class Unary(Expr):
    op: str
    operand: Expr


@dataclass(eq=False)
class Binary(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass(eq=False)
class Toleranced(Expr):
    """nominal ± dev, or nominal + plus - minus tol."""

    nominal: Expr
    minus: Expr
    plus: Expr
    symmetric: bool


@dataclass(eq=False)
class NoneLit(Expr):
    """`none`: the empty Option (spec 5.4). Its element type comes from context."""


@dataclass(eq=False)
class Pattern(Node):
    """A match pattern: some(p), none, ok(p), err(p), Enum.variant, _ (anything), or a name (anything, bound
    to it) inside some/ok/err. Patterns nest: some(some(x)), ok(none), err(Fault.jam)."""

    kind: str  # "some" | "none" | "ok" | "err" | "variant" | "wild" | "bind"
    bind: str | None = None  # "bind": the name; some/ok/err: the name when the inner pattern is just a name
    bind_span: Span | None = None
    variant: "Expr | None" = None  # for "variant": the Member expression Enum.variant
    sub: "Pattern | None" = None  # some/ok/err: the pattern inside
    # for "variant" of an enum with data, `Expr.binary(op, left: l)`: the fields looked at, as (field name, its span,
    # the pattern for it); a bare field name binds the field to that name, and a field left out matches anything.
    # None when the pattern has no parentheses (`Expr.binary` alone matches any binary).
    fields: "list | None" = None


@dataclass(eq=False)
class MatchArm(Node):
    pattern: Pattern
    body: "Expr"


@dataclass(eq=False)
class Match(Expr):
    """match subject { pattern => expr, ... }: exhaustive over Option, Result and enums."""

    subject: "Expr"
    arms: list


@dataclass(eq=False)
class IfExpr(Expr):
    """if cond { then } else { otherwise }: an expression; both branches are required."""

    cond: Expr
    then: Expr
    otherwise: Expr


@dataclass(eq=False)
class Choose(Expr):
    """choose in <range> [minimizing|maximizing e] [subject to [...]] [with (...)]."""

    low: Expr | None
    high: Expr | None
    options: list[Expr] | None
    direction: str | None
    objective: Expr | None
    constraints: list[Expr]
    settings: list[Arg]


# ---------------------------------------------------------------- declarations


@dataclass(eq=False)
class Annotation(Node):
    name: str
    args: list[Arg]


@dataclass(eq=False)
class Decl(Node):
    name: str
    name_span: Span
    exported: bool


@dataclass(eq=False)
class Import(Decl):
    path: list[str]


@dataclass(eq=False)
class Const(Decl):
    type_expr: TypeExpr | None
    value: Expr


@dataclass(eq=False)
class Param(Node):
    name: str
    type_expr: TypeExpr
    default: Expr | None


@dataclass(eq=False)
class LocalConst(Node):
    """`const x = e;` or, when mutable, `var x = e;` inside a function body."""

    name: str
    type_expr: TypeExpr | None
    value: Expr
    mutable: bool = False


@dataclass(eq=False)
class Assign(Node):
    """`x = e;` — only for `var` locals (spec 5.1: no module-level mutable state)."""

    name: str
    name_span: Span
    value: Expr


@dataclass(eq=False)
class ForStmt(Node):
    """`for i in 0..n { ... }` (integers, end exclusive) or `for x in list { ... }`. Always bounded."""

    var: str
    var_span: Span
    low: Expr | None  # range form
    high: Expr | None
    items: Expr | None  # list form
    body: list


@dataclass(eq=False)
class IfStmt(Node):
    cond: Expr
    then: list
    otherwise: list | None


@dataclass(eq=False)
class Require(Node):
    """`require(cond, "why");` or `require(cond, "why", code: "NAVAL_INVALID");`: stop with a diagnostic when cond is
    false. A library's precondition, reported where the library is called."""

    cond: Expr
    why: Expr
    code: str | None
    code_span: Span | None = None


@dataclass(eq=False)
class WhileStmt(Node):
    """`while cond { ... }`: runs the body while cond holds. The evaluator counts its steps against loop_steps, and a
    control tick may not use one (CONTROL_LOOP_UNBOUNDED)."""

    cond: Expr
    body: list


@dataclass(eq=False)
class ReturnStmt(Node):
    """`return e;` anywhere in a function body but its end (there it is the Block's result)."""

    value: Expr


@dataclass(eq=False)
class BreakStmt(Node):
    """`break;` leaves the innermost loop."""


@dataclass(eq=False)
class ContinueStmt(Node):
    """`continue;` goes on to the innermost loop's next step."""


Stmt = LocalConst | Assign | ForStmt | WhileStmt | IfStmt | Require | ReturnStmt | BreakStmt | ContinueStmt


@dataclass(eq=False)
class Block(Node):
    stmts: list
    result: Expr | None  # the final `return e;`; None when the body ends otherwise (every path returns earlier)


@dataclass(eq=False)
class TParam(Node):
    """A generic parameter: `T` (any type), `Q: quantity` or `F: frame` (spec 5.6)."""

    name: str
    bound: str  # "any" | "quantity" | "frame"


@dataclass(eq=False)
class Fn(Decl):
    params: list[Param]
    ret: TypeExpr
    body: Expr | Block | None  # None: a required operation of an @interface module
    tparams: list = field(default_factory=list)  # [TParam]


@dataclass(eq=False)
class Field(Node):
    name: str
    type_expr: TypeExpr


@dataclass(eq=False)
class RecordDecl(Decl):
    fields: list[Field]
    tparams: list = field(default_factory=list)  # [TParam]
    members: list = field(default_factory=list)  # [Fn]: computed members, `fn name(self) -> T`, read as r.name


@dataclass(eq=False)
class CallStmt(Node):
    """A call made for what it does, its value dropped: `io.print(line);` (item 178c). A dropped Result is an
    error: a failure must be handled."""

    call: "Expr"


@dataclass(eq=False)
class Variant(Node):
    name: str
    fields: list = field(default_factory=list)  # [Field]: an enum with data, `binary(op: Text, left: Expr)`


@dataclass(eq=False)
class EnumDecl(Decl):
    variants: list[Variant]


@dataclass(eq=False)
class FrameDecl(Decl):
    """frame base;  declares a named coordinate frame (spec 6.3). clock board; declares a clock (spec 6.6)."""

    kind: str = "frame"  # "frame" | "clock"


@dataclass(eq=False)
class Module(Decl):
    annotations: list[Annotation]
    decls: list[Decl]
