"""Elaboration of pure constants (spec Section 3.6, stage 1).

Evaluates constants and pure functions on the host. Values are
SI-normalized; quantities carry their display unit and tolerance
contributions. Division by zero and non-finite results are errors
(spec 5.1); tolerance propagation through a non-differentiable point is an
error rather than a silent drop (spec 6.8).
"""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass, field, replace

from . import domains
from . import tolerance as tol
from . import units
from .std_cad import FeatureVal, PartVal, SketchVal
from .std_mechanics import JointVal, RobotVal
from .checker import GEOM_BUILTINS, KIND_CONSTRUCTORS, SPATIAL_BUILTINS, Checker, Symbol
from .diagnostics import Diagnostic, Severity, DaPonteError
from .source import Span
from .syntax import (
    ArrayLit, Assign, Binary, Block, BoolLit, Call, Choose, Const, Expr, Fn, ForStmt, WhileStmt, ReturnStmt, BreakStmt, ContinueStmt, IfExpr, IfStmt, Index, LocalConst, Match, Member, Name, NoneLit, NumberLit,
    QuantityLit, TextLit, Toleranced, Unary,
)
from .typesys import INT_MAX, INT_MIN, QType

MAX_CALL_DEPTH = 200
MAX_LOOP_STEPS = 1_000_000

# DAPONTE_PROFILE=1: time spent in each Da Ponte function (inclusive), printed to stderr at exit; a tool for
# finding slow library code, not part of any result.
import os as _os
_PROF = {} if _os.environ.get("DAPONTE_PROFILE") else None
from time import perf_counter as _PROF_CLOCK


def _prof_add(name, dt):
    c = _PROF.get(name)
    if c is None:
        _PROF[name] = [1, dt]
    else:
        c[0] += 1
        c[1] += dt


def _prof_dump():
    import sys as _sys
    rows = sorted(_PROF.items(), key=lambda kv: -kv[1][1])[:40]
    _sys.stderr.write("DAPONTE_PROFILE (inclusive seconds, calls)\n")
    for name, (n, s) in rows:
        _sys.stderr.write(f"{s:10.2f} s {n:10d}  {name}\n")


if _PROF is not None:
    import atexit as _atexit
    _atexit.register(_prof_dump)


@dataclass


class Q:
    n: float  # SI value
    dim: units.Dim
    kind: str | None = None
    unit: units.Unit | None = None  # display unit, if known
    c: tol.Contribs = field(default_factory=dict)
    # Interval method: an enclosure of every value the source bands can produce (SI units).
    # Only meaningful when c is non-empty; None there means no interval rule covered the way here.
    iv: tol.Interval = None

    @property
    def toleranced(self) -> bool:
        return bool(self.c)


@dataclass
class Source:
    label: str
    minus: float
    plus: float
    unit: units.Unit
    span: Span


@dataclass
class RecordVal:
    decl: Symbol
    fields: dict[str, "Value"]


@dataclass
class MapVal:
    """A Map (roadmap item 171): its entries in the order written, by key."""

    entries: dict  # normalised key -> (key, value)

    def daponte_fmt(self) -> str:
        if not self.entries:
            return "[:]"
        return "[" + ", ".join(f"{fmt_value(k)}: {fmt_value(v)}" for k, v in self.entries.values()) + "]"


def _equal(a, b) -> bool:
    """`==`: quantities by value (a tolerance does not count), records field by field."""
    if isinstance(a, Q):
        return a.n == b.n  # type: ignore[union-attr]
    if isinstance(a, RecordVal):
        return all(_equal(v, b.fields[k]) for k, v in a.fields.items())  # type: ignore[union-attr]
    return a == b


def _map_key(k):
    """A map key as something hashable: a text, a whole number, or an enum variant."""
    if isinstance(k, Q):
        return ("int", int(k.n))
    if isinstance(k, EnumVal):
        return ("enum", k.decl.qualified, k.variant)
    return ("text", k)


@dataclass(frozen=True)
class OptVal:
    """An Option value: some(value) when present, none otherwise (spec 5.4)."""

    present: bool
    value: "Value | None" = None


@dataclass(frozen=True)
class ResVal:
    """A Result value: ok(value) or err(value) (spec 5.4)."""

    ok: bool
    value: "Value"


def _sole() -> int:
    """sys.getrefcount of a value held only by one variable, seen as Evaluator._grow sees it (the environment's
    entry and the local `cur`): measured, since Python 3.14 no longer counts getrefcount's own argument, and a
    value thought unshared when it is shared would be changed under another variable."""
    env = {"x": []}
    cur = env.get("x")
    return sys.getrefcount(cur)


_SOLE = _sole()

TEXT_TOOLS = ("code", "char", "slice", "find", "starts_with", "ends_with", "split", "join", "trim", "parse_int",
              "parse_number",  # item 178b
              "bit_and", "bit_or", "bit_xor", "shift_left", "shift_right")  # bits of an Int


def exact_number(q) -> str:
    """A plain number written so that parse_number reads back the same number: an Int's digits, otherwise the
    shortest decimal that rounds to it (always with a point or an exponent)."""
    if isinstance(q.n, int) or (isinstance(q.n, float) and q.n.is_integer() and abs(q.n) < 2 ** 53
                                and getattr(q, "integer", False)):
        return str(int(q.n))
    r = repr(float(q.n))
    return r if any(c in r for c in ".en") else r + ".0"


@dataclass(frozen=True)
class EnumVal:
    decl: Symbol
    variant: str
    fields: tuple = ()  # a variant with data: ((field, value), ...) in declared order


@dataclass
class Vec3:
    """A Point, Vector or Direction in a named frame. Components are Q values (with tolerances)."""

    geo: str  # "Point" | "Vector" | "Direction"
    frame: Symbol
    xyz: tuple[Q, Q, Q]


@dataclass
class Rot:
    """3x3 rotation matrix of dimensionless Q entries (row-major)."""

    m: tuple[tuple[Q, Q, Q], ...]


@dataclass
class Xform:
    """Transform<src, dst>: p_dst = R * p_src + t, with t expressed in dst (spec 6.4)."""

    src: Symbol
    dst: Symbol
    r: Rot
    t: tuple[Q, Q, Q]


@dataclass
class FeaturesVal:
    part: PartVal


Value = Q | bool | str | list | RecordVal | EnumVal | OptVal | ResVal | Vec3 | Rot | Xform | PartVal | FeaturesVal | FeatureVal


# ------------------------------------------------------------------ quantity arithmetic
# Linearized tolerance propagation lives here: every operation also combines the
# per-source contribution maps (spec 6.8).


def _plain(q: Q) -> bool:
    return q.dim == units.DIMLESS and q.kind is None


def _ivq(q: Q) -> tol.Interval:
    """The enclosure of q: its interval if it has one; a single point when it has no tolerance at all;
    None (unknown) when it has linear contributions but no interval rule produced an enclosure."""
    if q.iv is not None:
        return q.iv
    return None if q.c else (q.n, q.n)


def _iv(rule, *qs: Q) -> tol.Interval:
    """Apply an interval rule, only when some operand depends on a tolerance source. The enclosure
    is kept even where the linear contributions cancel or vanish (e.g. cos at 0), since that is
    exactly where the linearized methods under-report."""
    if not any(q.c or q.iv is not None for q in qs):
        return None
    return rule(*(_ivq(q) for q in qs))


def _kind_unit(op: str, a: Q, b: Q):
    """Kind and display unit of a + or - result. Temperatures follow spec 6.2: absolute - absolute
    is a difference, absolute ± difference is absolute (the checker has rejected the rest)."""
    if a.kind in units.TEMP_KINDS or b.kind in units.TEMP_KINDS:
        kind, _ = units.temperature_rule(op, a.kind, b.kind)
        if kind == units.TEMPERATURE:
            return kind, (a.unit if a.kind == units.TEMPERATURE else b.unit)
        if kind == units.TEMP_DIFF:
            return kind, units.difference_unit(a.unit or b.unit)
        return kind, None
    return a.kind or b.kind, a.unit or b.unit


def qadd(a: Q, b: Q) -> Q:
    kind, unit = _kind_unit("+", a, b)
    return Q(a.n + b.n, a.dim, kind, unit, tol.add(a.c, b.c), _iv(tol.iv_add, a, b))


def qsub(a: Q, b: Q) -> Q:
    kind, unit = _kind_unit("-", a, b)
    return Q(a.n - b.n, a.dim, kind, unit, tol.add(a.c, tol.scale(b.c, -1)), _iv(tol.iv_sub, a, b))


def qneg(a: Q) -> Q:
    return Q(-a.n, a.dim, a.kind, a.unit, tol.scale(a.c, -1), _iv(tol.iv_neg, a))


def qmul(a: Q, b: Q) -> Q:
    kind = b.kind if _plain(a) else a.kind if _plain(b) else None
    if units.ANGULAR_VELOCITY in (a.kind, b.kind) and units.dim(T=1) in (a.dim, b.dim):
        kind = units.ANGLE  # angular velocity × time = angle
    unit = b.unit if _plain(a) else a.unit if _plain(b) else None
    d = units.dim_mul(a.dim, b.dim)
    if unit is None and kind is None and d == units.ENERGY_DIM and not _force_by_length(a, b):
        unit = units.JOULE  # m c^2, P t, V I t: an energy, shown in J; a force times a length stays N·m
    c = tol.add(tol.scale(a.c, b.n), tol.scale(b.c, a.n))
    return Q(a.n * b.n, d, kind, unit, c, _iv(tol.iv_mul, a, b))


def _force_by_length(a: Q, b: Q) -> bool:
    """A force times a length (or a torque scaled): a torque or work, shown in N·m as before."""
    force, length = units.dim(M=1, L=1, T=-2), units.dim(L=1)
    return {a.dim, b.dim} == {force, length} or units.TORQUE in (a.kind, b.kind)


def qdiv(a: Q, b: Q, span: Span) -> Q:
    if b.n == 0:
        raise _fail("NUMERIC_DIVISION_BY_ZERO", "division by zero", span,
                    notes=["the divisor evaluated to exactly zero"])
    kind = a.kind if _plain(b) else None
    if a.kind == units.ANGLE and b.dim == units.dim(T=1):
        kind = units.ANGULAR_VELOCITY
    unit = a.unit if _plain(b) else None
    if b.c and b.n * b.n == 0:  # a subnormal divisor: its square, in the tolerance term, is 0 (item 179a)
        raise _fail("NUMERIC_NONFINITE", "result is not a finite number", span)
    c = tol.add(tol.scale(a.c, 1 / b.n), tol.scale(b.c, -a.n / (b.n * b.n)) if b.c else {})
    return Q(a.n / b.n, units.dim_div(a.dim, b.dim), kind, unit, c, _iv(tol.iv_div, a, b))


def qmod(a: Q, b: Q, span: Span) -> Q:
    """Floored remainder (the divisor's sign): -10 % 360 is 350. Exact for Ints."""
    if b.n == 0:
        raise _fail("NUMERIC_DIVISION_BY_ZERO", "remainder of a division by zero", span,
                    notes=["the divisor evaluated to exactly zero"])
    kind = a.kind if a.kind is not None else b.kind
    return Q(a.n % b.n, a.dim, kind, a.unit or b.unit)


def qsqrt(a: Q, span: Span) -> Q:
    if a.n < 0:
        raise _fail("NUMERIC_NONFINITE", "sqrt of a negative value", span)
    if a.n == 0 and a.c:
        raise _fail("TOLERANCE_PROPAGATION_UNSUPPORTED", "sqrt() is not differentiable at 0", span)
    r = math.sqrt(a.n)
    half = units.dim_half(a.dim)
    assert half is not None
    return Q(r, half, None, None, tol.scale(a.c, 0.5 / r) if a.c else {}, _iv(tol.iv_sqrt, a))


def qcbrt(a: Q, span: Span) -> Q:
    """The cube root: of a volume, a length. Negative values have one (cbrt(-8) is -2)."""
    if a.n == 0 and a.c:
        raise _fail("TOLERANCE_PROPAGATION_UNSUPPORTED", "cbrt() is not differentiable at 0", span)
    r = math.cbrt(a.n)
    third = units.dim_third(a.dim)
    assert third is not None
    return Q(r, third, None, None, tol.scale(a.c, 1 / (3 * r * r)) if a.c else {}, _mono(math.cbrt, a))


def qsin(a: Q) -> Q:
    return Q(math.sin(a.n), units.DIMLESS, None, None, tol.scale(a.c, math.cos(a.n)), _iv(tol.iv_sin, a))


def _mono(f, a):
    """An interval rule for a function increasing (or, with f decreasing, swapped) over the interval."""
    def rule(i):
        if i is None:
            return None
        lo, hi = f(i[0]), f(i[1])
        return (min(lo, hi), max(lo, hi))
    return _iv(rule, a)


def qmath(name: str, a: Q, span=None) -> Q:
    """tan, asin, acos, atan, exp, ln (log is ln) and log10, propagating tolerances through the derivative."""
    name = "ln" if name == "log" else name
    x = a.n
    if name in ("asin", "acos") and abs(x) > 1:
        raise _fail("NUMERIC_DOMAIN", f"{name}({x:g}): the argument must be between -1 and 1", span)
    if name in ("ln", "log10") and x <= 0:
        raise _fail("NUMERIC_DOMAIN", f"{name}({x:g}): the argument must be positive", span)
    if name == "tan" and abs(math.cos(x)) < 1e-12:
        raise _fail("NUMERIC_DOMAIN", f"tan of {math.degrees(x):g} deg is infinite", span)
    f, d = {"tan": (math.tan, lambda v: 1 / math.cos(v) ** 2),
            "asin": (math.asin, lambda v: 1 / math.sqrt(1 - v * v) if abs(v) < 1 else math.inf),
            "acos": (math.acos, lambda v: -1 / math.sqrt(1 - v * v) if abs(v) < 1 else -math.inf),
            "atan": (math.atan, lambda v: 1 / (1 + v * v)),
            "exp": (math.exp, math.exp),
            "ln": (math.log, lambda v: 1 / v),
            "log10": (math.log10, lambda v: 1 / (v * math.log(10.0)))}[name]
    kind = units.ANGLE if name in ("asin", "acos", "atan") else None
    unit = units.lookup("deg") if kind else None
    try:
        if name == "tan":
            iv = _iv(lambda i: None if i is None or math.floor(i[0] / math.pi + 0.5) != math.floor(i[1] / math.pi + 0.5)
                     else (math.tan(i[0]), math.tan(i[1])), a)
        elif name in ("asin", "acos"):
            iv = _mono(lambda v: f(max(-1.0, min(1.0, v))), a)
        elif name in ("ln", "log10"):
            iv = _iv(lambda i: None if i is None or i[0] <= 0 else (f(i[0]), f(i[1])), a)
        else:
            iv = _mono(f, a)
        n = f(x)
        c = tol.scale(a.c, d(x)) if a.c else {}
    except OverflowError:  # exp of more than about 709 (item 179a)
        raise _fail("NUMERIC_NONFINITE", "result is not a finite number", span) from None
    return Q(n, units.DIMLESS, kind, unit, c, iv)


def qatan2(y: Q, x: Q) -> Q:
    r2 = y.n * y.n + x.n * x.n
    if r2 == 0:
        c = {}
    else:
        c = tol.add(tol.scale(y.c, x.n / r2), tol.scale(x.c, -y.n / r2))
    return Q(math.atan2(y.n, x.n), units.DIMLESS, units.ANGLE, units.lookup("deg"), c, None)


def qcos(a: Q) -> Q:
    return Q(math.cos(a.n), units.DIMLESS, None, None, tol.scale(a.c, -math.sin(a.n)), _iv(tol.iv_cos, a))


ZERO = Q(0.0, units.DIMLESS)
ONE = Q(1.0, units.DIMLESS)


def _sum(terms: list[Q]) -> Q:
    out = terms[0]
    for t in terms[1:]:
        out = qadd(out, t)
    return out


def rot_apply(r: Rot, v: tuple[Q, Q, Q]) -> tuple[Q, Q, Q]:
    return tuple(_sum([qmul(r.m[i][j], v[j]) for j in range(3)]) for i in range(3))  # type: ignore[return-value]


def rot_compose(first: Rot, second: Rot) -> Rot:
    """Rotation applying `first`, then `second`:  M = second * first."""
    a, b = second.m, first.m
    return Rot(tuple(tuple(_sum([qmul(a[i][k], b[k][j]) for k in range(3)]) for j in range(3))
                     for i in range(3)))


def rot_transpose(r: Rot) -> Rot:
    return Rot(tuple(tuple(r.m[j][i] for j in range(3)) for i in range(3)))


def rot_axis(axis: str, angle: Q) -> Rot:
    c, s_ = qcos(angle), qsin(angle)
    ns = qneg(s_)
    if axis == "x":
        m = ((ONE, ZERO, ZERO), (ZERO, c, ns), (ZERO, s_, c))
    elif axis == "y":
        m = ((c, ZERO, s_), (ZERO, ONE, ZERO), (ns, ZERO, c))
    else:
        m = ((c, ns, ZERO), (s_, c, ZERO), (ZERO, ZERO, ONE))
    return Rot(m)


def _extreme(v) -> str:
    if isinstance(v, Q):
        n = v.n
        if isinstance(n, bool) or not isinstance(n, float) or n == 0.0 or not math.isfinite(n):
            return ""
        return "large" if abs(n) > 1e100 else "small" if abs(n) < 1e-100 else ""
    if isinstance(v, Vec3):
        return next((h for h in map(_extreme, v.xyz) if h), "")
    if isinstance(v, (list, tuple)):
        return next((h for h in map(_extreme, v) if h), "")
    return ""


def _too_long(v) -> bool:
    if isinstance(v, Q):
        return v.dim == units.dim(L=1) and abs(v.n) > 1e6
    if isinstance(v, Vec3):
        return any(abs(c.n) > 1e6 for c in v.xyz)
    if isinstance(v, (list, tuple)):
        return any(_too_long(x) for x in v)
    return False


def _length(cs: list, span) -> Q:
    """sqrt(x² + y² + z²), its components scaled by a power of two first when they are huge or tiny, so the squares
    neither overflow nor underflow (item 179c-6). The scaling is exact: other results are unchanged."""
    m = max(abs(c.n) for c in cs)
    s = 2.0 ** math.frexp(m)[1] if math.isfinite(m) and m > 0 and not 1e-150 < m < 1e150 else 1.0
    if s == 1.0:
        return qsqrt(_sum([qmul(c, c) for c in cs]), span)
    scaled = [qmul(c, Q(1.0 / s, units.DIMLESS)) for c in cs]
    return qmul(qsqrt(_sum([qmul(c, c) for c in scaled]), span), Q(s, units.DIMLESS))


def std_extremes(args: dict, span, cad: bool = False) -> None:
    """An argument no standard operation can work with (item 179b): a magnitude past 1e100 or below 1e-100 in SI
    units, which overflows or underflows in the module's arithmetic. Named in the order the arguments are written."""
    for name, v in args.items():
        how = _extreme(v)
        if how:
            raise _fail("NUMERIC_DOMAIN", f"the argument {name} is too {how} to work with: a standard operation takes "
                        "magnitudes from 1e-100 to 1e100 (in SI units), or zero", span)
        if cad and _too_long(v):  # past this the CAD kernel's tolerance (1e-7 of a model unit) is lost
            raise _fail("NUMERIC_DOMAIN", f"the argument {name} is too large for the CAD kernel: a length is at most "
                        "1000 km", span)


class DependencyFailed(Exception):
    """A constant could not be evaluated because one it depends on failed."""

    def __init__(self, sym: Symbol) -> None:
        super().__init__(sym.qualified)
        self.sym = sym


class _Return(BaseException):
    """`return e;` before a function body's end: carries the value out to the call."""

    def __init__(self, value) -> None:
        super().__init__()
        self.value = value


class _Break(BaseException):
    """`break;`: leaves the innermost loop."""


class _Continue(BaseException):
    """`continue;`: goes on to the innermost loop's next step."""


def _fail(code: str, msg: str, span: Span, **kw) -> DaPonteError:
    return DaPonteError(Diagnostic(code, Severity.ERROR, msg, span, **kw))


class Evaluator:
    def __init__(self, checker: Checker) -> None:
        if checker.diags.has_errors:
            raise ValueError("cannot evaluate a program with check errors")
        self.ck = checker
        self.values: dict[Symbol, Value] = {}
        if not hasattr(checker, "host_values"):  # the first (nominal) evaluation: device code may use a number
            checker.host_values = self.values      # only the host can compute (ir.py); not a Monte Carlo sample
        self.sources: dict[str, Source] = {}
        self._in_progress: list[Symbol] = []
        self.failed: dict[Symbol, Diagnostic | None] = {}
        self._loop_steps = 0
        self._library_sources: dict[int, bool] = {}
        self._depth = 0
        self._calls: list = []  # the spans of the calls being evaluated, outermost first
        # Monte Carlo (spec 6.8): when set, each tolerance source evaluates to nominal + sampler(label, minus, plus)
        self.sampler = None
        # daponte resolve: id(Choose) -> the candidate value being tried (spec 9.11)
        self.choice_override: dict = {}

    # ------------------------------------------------------------ public

    def const(self, sym: Symbol) -> Value:
        if sym in self.values:
            return self.values[sym]
        node: Const = sym.node  # type: ignore[assignment]
        if sym in self._in_progress:
            chain = self._in_progress[self._in_progress.index(sym):] + [sym]
            raise _fail("CONST_CYCLE", "constant evaluation cycle: " + " → ".join(s.qualified for s in chain),
                        node.name_span)
        if sym in self.failed:
            raise DependencyFailed(sym)
        self._in_progress.append(sym)
        try:
            v = self.eval(node.value, {}, sym)
        except DaPonteError as err:
            self.failed[sym] = err.diagnostic
            raise
        except DependencyFailed:
            self.failed.setdefault(sym, None)  # type: ignore[arg-type]
            raise
        finally:
            self._in_progress.pop()
        declared = sym.type
        if isinstance(v, Q) and isinstance(declared, QType) and declared.kind:
            v = replace(v, kind=declared.kind)
        te = getattr(node, "type_expr", None)
        if (isinstance(v, Q) and te is not None and te.name.startswith("[") and te.args
                and isinstance(te.args[0], QuantityLit) and te.args[0].unit.dim == v.dim):
            v = replace(v, unit=te.args[0].unit)  # declared in a unit: shown in it (`const d: [N*m/kg] = ...`)
        self.values[sym] = v
        return v

    def all_consts(self) -> list[tuple[Symbol, Value]]:
        return [(s, self.const(s)) for s in self.ck.symbols if s.kind == "const"]

    def all_consts_tolerant(self) -> tuple[list[tuple[Symbol, Value]], dict[Symbol, Diagnostic | None]]:
        """Evaluate every constant, recording failures instead of stopping at the first.

        Returns (values, failures). A failure maps to its diagnostic, or to None when the
        constant was not evaluated because something it depends on failed.
        """
        out = []
        for s in self.ck.symbols:
            if s.kind != "const":
                continue
            try:
                out.append((s, self.const(s)))
            except (DaPonteError, DependencyFailed):
                pass
        return out, dict(self.failed)

    # ------------------------------------------------------------ expressions

    def eval(self, e: Expr, env: dict[str, Value], owner: Symbol | None) -> Value:
        return getattr(self, "_e_" + type(e).__name__)(e, env, owner)

    def _e_NumberLit(self, e: NumberLit, env, owner) -> Value:
        # Int literals stay Python ints, so Int arithmetic is exact; Int / Int gives a float (spec 5.1)
        return Q(e.value if e.is_int else float(e.value), units.DIMLESS)

    def _e_QuantityLit(self, e: QuantityLit, env, owner) -> Value:
        return Q(units.to_si(e.value, e.unit), e.unit.dim, e.unit.kind, e.unit)

    def _e_BoolLit(self, e: BoolLit, env, owner) -> Value:
        return e.value

    def _e_Choose(self, e: Choose, env, owner) -> Value:
        """A `choose` reads its recorded value; elaboration never searches (spec 9.11)."""
        if id(e) in self.choice_override:
            return self.choice_override[id(e)]
        rec = self.ck.choice_values.get(id(e))
        if rec is None:
            raise _fail("CHOICE_UNRESOLVED", "this `choose` has no recorded resolution", e.span,
                        help="run `daponte resolve` on this file")
        v = rec["value"]
        if e.options is not None:
            return self.eval(e.options[v["index"]], env, owner)
        lo = self.eval(e.low, env, owner)  # type: ignore[arg-type]
        assert isinstance(lo, Q)
        si = v["si"]
        return Q(si if isinstance(si, int) else float(si), lo.dim, lo.kind, lo.unit)

    def _e_NoneLit(self, e: NoneLit, env, owner) -> Value:
        return OptVal(False)

    def _matches(self, p, v, binds: dict) -> bool:
        """Does the value fit the pattern? Names it binds go into binds."""
        if p.kind == "wild":
            return True
        if p.kind == "bind":
            binds[p.bind] = v
            return True
        if p.kind == "variant":
            if not (isinstance(v, EnumVal) and v.variant == self.ck.variants[id(p.variant)][1]):
                return False
            if p.fields:
                have = dict(v.fields)
                return all(self._matches(sub, have[f], binds) for f, _, sub in p.fields)
            return True
        if p.kind in ("some", "none"):
            if not (isinstance(v, OptVal) and v.present == (p.kind == "some")):
                return False
        elif not (isinstance(v, ResVal) and v.ok == (p.kind == "ok")):
            return False
        return p.kind == "none" or self._matches(p.sub, v.value, binds)

    def _e_Match(self, e: Match, env, owner) -> Value:
        v = self.eval(e.subject, env, owner)
        for arm in e.arms:
            binds: dict = {}
            if not self._matches(arm.pattern, v, binds):
                continue
            if not binds:
                return self.eval(arm.body, env, owner)
            env.update(binds)
            try:
                return self.eval(arm.body, env, owner)
            finally:
                for name in binds:
                    env.pop(name, None)
        raise AssertionError("match is exhaustive by checking")  # pragma: no cover

    def _e_TextLit(self, e: TextLit, env, owner) -> Value:
        path = self.ck.file_lits.get(id(e))
        if path is not None:  # a file the source names, given where a File is expected (item 178i)
            from .std_tool import FileVal

            return FileVal(path)
        return e.value

    def _e_MapLit(self, e, env, owner) -> Value:
        m = MapVal({})
        for k, v in e.entries:
            key = self.eval(k, env, owner)
            norm = _map_key(key)
            if norm in m.entries:
                raise _fail("DUPLICATE_DECLARATION", f"key {fmt_value(key)} is given twice in this map", k.span)
            m.entries[norm] = (key, self.eval(v, env, owner))
        return m

    def _e_Comprehension(self, e, env, owner) -> Value:
        if e.items is not None:
            values = list(self.eval(e.items, env, owner))  # type: ignore[arg-type]
        else:
            lo = self.eval(e.low, env, owner)
            hi = self.eval(e.high, env, owner)
            for b, x in ((lo, e.low), (hi, e.high)):
                if b.n != int(b.n):  # type: ignore[union-attr]
                    raise _fail("LOOP_BOUND_INVALID", f"range bounds must be whole numbers, got {b.n:g}",  # type: ignore[union-attr]
                                x.span)
            values = [Q(i, units.DIMLESS) for i in range(int(lo.n), int(hi.n))]  # type: ignore[union-attr]
        if not self._in_library(e.span):
            self._loop_steps += len(values)
        limit = self.ck.limits.get("loop_steps", MAX_LOOP_STEPS)
        if self._loop_steps > limit:
            raise _fail("EVAL_BUDGET_EXCEEDED", f"loops ran more than {limit:,} iterations", e.span,
                        notes=["the result is incomplete, not wrong: evaluation stopped at the budget (spec 20.4)"],
                        help="check the list or range, or raise loop_steps under [limits] in daponte.toml")
        missing = object()
        old = env.get(e.var, missing)
        out = []
        try:
            for v in values:
                env[e.var] = v
                if e.cond is not None and not self.eval(e.cond, env, owner):
                    continue
                if e.flat:  # a `for` inside: its list joins the others
                    out.extend(self.eval(e.elem, env, owner))  # type: ignore[arg-type]
                else:
                    out.append(self.eval(e.elem, env, owner))
        finally:
            if old is missing:
                env.pop(e.var, None)
            else:
                env[e.var] = old
        return out

    def _grow(self, st, env: dict, owner) -> bool:
        """`xs = xs + more` and `m = put(m, k, v)` / `m = remove(m, k)` grow the value in place when nothing but this
        variable holds it, so a list or map built up in a loop costs no more than its size. Values keep their
        meaning: a value anything else holds (another variable, a record, a constant, a caller) is copied first,
        exactly as without this. Returns False when the statement is not of that shape."""
        v = st.value
        cur = env.get(st.name)
        if isinstance(v, Binary) and v.op == "+" and isinstance(v.left, Name) and v.left.ident == st.name \
                and isinstance(cur, list):
            more = self.eval(v.right, env, owner)
            assert isinstance(more, list)
            if sys.getrefcount(cur) <= _SOLE and more is not cur:
                cur.extend(more)
            else:
                env[st.name] = cur + more
            return True
        if (isinstance(v, Call) and isinstance(v.callee, Name) and v.callee.ident in ("put", "remove")
                and v.callee.ident not in env and id(v.callee) not in self.ck.resolved and v.args
                and isinstance(v.args[0].value, Name) and v.args[0].value.ident == st.name
                and isinstance(cur, MapVal)):
            rest = [self.eval(a.value, env, owner) for a in v.args[1:]]
            target = cur if sys.getrefcount(cur) <= _SOLE else MapVal(dict(cur.entries))
            key = _map_key(rest[0])
            if v.callee.ident == "put":
                target.entries[key] = (rest[0], rest[1])
            else:
                target.entries.pop(key, None)
            env[st.name] = target
            return True
        return False

    def _text_tool(self, e, env, owner) -> Value:
        """Text for a compiler (item 178b). Positions count characters (code points) from 0."""
        fn = e.callee.ident
        args = [self.eval(a.value, env, owner) for a in e.args]
        span = e.span

        def whole(q, what: str) -> int:
            if q.n != int(q.n):
                raise _fail("TYPE_MISMATCH", f"{fn}(): {what} must be a whole number, found {q.n:g}", span)
            return int(q.n)

        def count(n: int) -> Q:
            return Q(n, units.DIMLESS)

        if fn in ("bit_and", "bit_or", "bit_xor", "shift_left", "shift_right"):
            a, b = whole(args[0], "the value"), whole(args[1], "the second value")
            if fn.startswith("shift") and not 0 <= b <= 63:
                raise _fail("INDEX_OUT_OF_RANGE", f"{fn}() shifts by 0 to 63 bits, not {b}", span)
            n = {"bit_and": lambda: a & b, "bit_or": lambda: a | b, "bit_xor": lambda: a ^ b,
                 "shift_left": lambda: a << b, "shift_right": lambda: a >> b}[fn]()
            return self._finite(count(n), e)  # shift_left out of range is an overflow, as Int arithmetic is
        if fn == "code":
            if len(args[0]) != 1:
                raise _fail("TEXT_INVALID", f"code() takes one character, found {len(args[0])}: "
                            f"{args[0]!r}", span)
            return count(ord(args[0]))
        if fn == "char":
            n = whole(args[0], "the character's number")
            if not 0 <= n <= 0x10FFFF or 0xD800 <= n <= 0xDFFF:
                raise _fail("TEXT_INVALID", f"char(): {n} is not a character's number", span)
            return chr(n)
        if fn == "slice":
            t, a, b = args[0], whole(args[1], "start"), whole(args[2], "end")
            if not 0 <= a <= b <= len(t):
                raise _fail("INDEX_OUT_OF_RANGE", f"slice({a}, {b}) is outside the text's 0..{len(t)}", span)
            return t[a:b]
        if fn == "find":
            start = whole(args[2], "start") if len(args) > 2 else 0
            if not 0 <= start <= len(args[0]):
                raise _fail("INDEX_OUT_OF_RANGE", f"find() from {start} is outside the text's 0..{len(args[0])}",
                            span)
            at = args[0].find(args[1], start)
            return OptVal(True, count(at)) if at >= 0 else OptVal(False)
        if fn == "starts_with":
            return args[0].startswith(args[1])
        if fn == "ends_with":
            return args[0].endswith(args[1])
        if fn == "split":
            if args[1] == "":
                raise _fail("TEXT_INVALID", "split() needs a separator that is not empty; for the "
                            "characters, index the text: t[i]", span)
            return args[0].split(args[1])
        if fn == "join":
            return args[1].join(args[0])
        if fn == "trim":
            return args[0].strip(" \t\r\n")
        if fn == "parse_int":
            s = args[0]
            if not re.fullmatch(r"[+-]?[0-9]+", s):
                return OptVal(False)
            n = int(s)
            return OptVal(True, count(n)) if INT_MIN <= n <= INT_MAX else OptVal(False)
        # parse_number: a decimal number as Da Ponte writes one, with an exponent or not
        s = args[0]
        if not re.fullmatch(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?", s):
            return OptVal(False)
        x = float(s)
        return OptVal(True, Q(x, units.DIMLESS)) if math.isfinite(x) else OptVal(False)

    def _collection(self, e, env, owner) -> Value:
        """sum, min, max, any, all, first and get (roadmap item 171)."""
        fn = e.callee.ident
        args = [self.eval(a.value, env, owner) for a in e.args]
        if fn in ("any", "all"):
            return (any if fn == "any" else all)(bool(x) for x in args[0])
        if fn == "first":
            return OptVal(True, args[0][0]) if args[0] else OptVal(False)
        if fn in ("put", "remove"):
            new = MapVal(dict(args[0].entries))
            if fn == "put":
                new.entries[_map_key(args[1])] = (args[1], args[2])
            else:
                new.entries.pop(_map_key(args[1]), None)
            return new
        if isinstance(args[0], MapVal):
            m = args[0]
            if fn == "get":
                hit = m.entries.get(_map_key(args[1]))
                return OptVal(True, hit[1]) if hit is not None else OptVal(False)
            if fn == "has":
                return _map_key(args[1]) in m.entries
            return [kv[0] if fn == "keys" else kv[1] for kv in m.entries.values()]
        if fn == "get":
            xs, k = args[0], int(args[1].n)
            return OptVal(True, xs[k]) if 0 <= k < len(xs) else OptVal(False)
        if fn == "sum":
            xs = args[0]
            if not xs:  # nothing to add: zero, in the list's unit
                t = self.ck.node_types.get(id(e))
                return Q(0.0, t.dim if isinstance(t, QType) else units.DIMLESS)
            total = xs[0]
            for x in xs[1:]:
                total = qadd(total, x)
            return self._finite(total, e)
        xs = args[0] if len(args) == 1 else args
        if not xs:
            raise _fail("EMPTY_LIST", f"{fn}() of an empty list has no value", e.span,
                        help=f"check len(xs) > 0 first, or take first(xs), which is an Option")
        pick = xs[0]
        for x in xs[1:]:
            if (x.n < pick.n) if fn == "min" else (x.n > pick.n):
                pick = x
        return pick

    def _e_ArrayLit(self, e: ArrayLit, env, owner) -> Value:
        return [self.eval(i, env, owner) for i in e.items]

    def _e_Index(self, e: Index, env, owner) -> Value:
        arr = self.eval(e.obj, env, owner)
        idx = self.eval(e.index, env, owner)
        assert isinstance(arr, (list, str)) and isinstance(idx, Q)
        if idx.n != int(idx.n) or not 0 <= int(idx.n) < len(arr):
            raise _fail("INDEX_OUT_OF_RANGE", f"index {idx.n:g} is outside 0..{len(arr) - 1}", e.index.span)
        return arr[int(idx.n)]

    def _resolve(self, e: Expr, env, owner) -> Value:
        sym = self.ck.resolved.get(id(e))
        if sym is None:
            raise AssertionError(f"unresolved name at {e.span.location()}")  # pragma: no cover
        if sym.kind == "const":
            return self.const(sym)
        return sym  # type: ignore[return-value]  # fn/module symbols are handled by callers

    def _e_Name(self, e: Name, env, owner) -> Value:
        if e.ident in env:
            return env[e.ident]
        return self._resolve(e, env, owner)

    def _e_Member(self, e: Member, env, owner) -> Value:
        variant = self.ck.variants.get(id(e))
        if variant is not None:
            return EnumVal(variant[0], variant[1])
        if id(e) in self.ck.resolved:
            return self._resolve(e, env, owner)
        obj = self.eval(e.obj, env, owner)
        if isinstance(obj, Vec3):
            return obj.xyz["xyz".index(e.attr)]
        from . import std_electrical as _el
        if isinstance(obj, _el.ElecPart):
            return ("pins", obj)  # type: ignore[return-value]
        if isinstance(obj, tuple) and obj and obj[0] == "pins":
            if e.attr not in obj[1].pins:
                raise _fail("ELEC_PIN_UNKNOWN", f"{obj[1].name} has no pin named '{e.attr}'", e.attr_span,
                            notes=[f"pins: {', '.join(obj[1].pins)}"])
            return _el.PinRef(obj[1], e.attr)  # type: ignore[return-value]
        if isinstance(obj, PartVal):
            return FeaturesVal(obj)
        from .std_assembly import InstanceVal
        if isinstance(obj, InstanceVal):
            return FeaturesVal(obj.placed)
        from .std_cad import ViewVal
        if isinstance(obj, ViewVal):
            if e.attr == "features":
                return FeaturesVal(PartVal(obj.shape, obj.features))
            if e.attr == "error_bound":
                return OptVal(obj.error_bound is not None, obj.error_bound)
            return {"revision": obj.rev, "source_revision": obj.source_rev, "approximation": obj.approximation}[e.attr]
        from . import std_mechanics as _mech
        if isinstance(obj, (_mech.LinkVal, _mech.WorkspaceVal)):
            return getattr(obj, e.attr)
        if hasattr(obj, "daponte_member"):
            try:
                v = obj.daponte_member(e.attr)
            except (AttributeError, KeyError):
                raise
            except Exception as err:  # a domain's own error (it carries a diagnostic code): report it at the member
                code = getattr(err, "code", None)
                if isinstance(code, str) and code.isupper() and not isinstance(err, DaPonteError):
                    raise _fail(code, str(err), e.span, help=getattr(err, "help", None)) from None
                raise
            if isinstance(v, int) and not isinstance(v, bool):
                return Q(v, units.DIMLESS)  # a count from a domain value is an Int, as the language holds Ints
            return v
        from . import std_component as _cmp
        if isinstance(obj, _cmp.ComponentVal):
            return obj.report() if e.attr == "report" else obj.views[e.attr]
        from . import std_vision as _vis
        if isinstance(obj, _vis.MarkerVal):
            frame = self.ck.node_types.get(id(e.obj)).frame  # type: ignore[union-attr]
            if e.attr == "position":
                return Vec3("Point", frame, tuple(Q(c, units.dim(L=1), None, units.lookup("mm")) for c in obj.position))
            if e.attr == "normal":
                return Vec3("Direction", frame, tuple(Q(c, units.DIMLESS) for c in obj.normal))
            if e.attr == "distance":
                return Q(math.sqrt(sum(c * c for c in obj.position)), units.dim(L=1), None, units.lookup("mm"))
            if e.attr == "reprojection_error":
                return Q(obj.reprojection, units.DIMLESS)
            return Q(obj.score if obj.score is not None else math.nan, units.DIMLESS)  # score / probability
        from . import std_task as _task
        if isinstance(obj, _task.TaskRunVal):
            return getattr(obj, e.attr)
        from . import std_material as _mt
        if isinstance(obj, _mt.MassPropsVal):
            return getattr(obj, e.attr)
        if isinstance(obj, _mt.InertiaVal):
            i, j = {"ixx": (0, 0), "iyy": (1, 1), "izz": (2, 2), "ixy": (0, 1), "ixz": (0, 2), "iyz": (1, 2)}[e.attr]
            return obj.m[i][j]
        if isinstance(obj, FeaturesVal):
            return obj.part.features[e.attr]
        if isinstance(obj, FeatureVal):
            return getattr(obj, e.attr)
        from . import spatial as sp
        if isinstance(obj, sp.QuatVal):
            return getattr(obj, e.attr)
        from . import timing as tm
        if isinstance(obj, tm.TimeVal):
            return obj.t
        if isinstance(obj, tm.MeasVal):
            if e.attr in ("sigma", "bound"):
                u = getattr(obj, e.attr)
                return OptVal(u is not None, u)
            return getattr(obj, e.attr)
        if isinstance(obj, sp.SpatialVal):
            if e.attr == "about":
                return obj.about
            return list(obj.angular if e.attr in ("moment", "angular") else obj.linear)
        if isinstance(obj, list):  # joint angles by joint name (the names are in the static type)
            jt = self.ck.node_types[id(e.obj)]
            return obj[jt.names.index(e.attr)]  # type: ignore[attr-defined]
        assert isinstance(obj, RecordVal), obj
        member = self.ck.member_calls.get(id(e))
        if member is not None:  # a computed member: its function of the record, worked out when it is read
            return self._invoke(member, {"self": obj}, e)
        return obj.fields[e.attr]

    def _e_Unary(self, e: Unary, env, owner) -> Value:
        if e.op == "-" and isinstance(e.operand, QuantityLit):  # a negative literal: -20 degC is 253.15 K, not -293.15 K
            u = e.operand.unit
            return self._finite(Q(units.to_si(-e.operand.value, u), u.dim, u.kind, u), e)
        v = self.eval(e.operand, env, owner)
        if e.op == "!":
            return not v
        if isinstance(v, Vec3):
            return Vec3(v.geo, v.frame, tuple(qneg(x) for x in v.xyz))  # type: ignore[arg-type]
        assert isinstance(v, Q)
        return self._finite(qneg(v), e)

    def _e_IfExpr(self, e: IfExpr, env, owner) -> Value:
        branch = e.then if self.eval(e.cond, env, owner) else e.otherwise
        return self.eval(branch, env, owner)

    def _e_Toleranced(self, e: Toleranced, env, owner) -> Value:
        nom = self.eval(e.nominal, env, owner)
        plus = self.eval(e.plus, env, owner)
        minus = self.eval(e.minus, env, owner)
        assert isinstance(nom, Q) and isinstance(plus, Q) and isinstance(minus, Q)
        for dev, x in ((plus, e.plus), (minus, e.minus)):
            if dev.n < 0:
                raise _fail("TOLERANCE_INVALID", "tolerance deviations are magnitudes and cannot be negative", x.span)
        if plus.n == 0 and minus.n == 0:
            return Q(nom.n, nom.dim, nom.kind, nom.unit)
        label = self._source_label(e, owner)
        self.sources[label] = Source(label, minus.n, plus.n, nom.unit or units.display_unit(nom.dim, nom.kind), e.span)
        if self.sampler is not None:  # Monte Carlo run: this source takes one sampled value from its band
            return Q(nom.n + self.sampler(label, minus.n, plus.n), nom.dim, nom.kind, nom.unit)
        return Q(nom.n, nom.dim, nom.kind, nom.unit, {label: (-minus.n, plus.n)}, (nom.n - minus.n, nom.n + plus.n))

    def _source_label(self, e: Toleranced, owner: Symbol | None) -> str:
        base = owner.qualified if owner else "<annotation>"
        nodes = self.ck.tol_nodes.get(base, [])
        if len(nodes) <= 1:
            return base
        line, col = e.span.source.line_col(e.span.start)
        return f"{base}@{line}:{col}"

    def _e_Binary(self, e: Binary, env, owner) -> Value:
        if e.op == "&&":
            return bool(self.eval(e.left, env, owner)) and bool(self.eval(e.right, env, owner))
        if e.op == "||":
            return bool(self.eval(e.left, env, owner)) or bool(self.eval(e.right, env, owner))
        a = self.eval(e.left, env, owner)
        if e.op == "^":
            return self._power(e, a, env, owner)
        b = self.eval(e.right, env, owner)
        if not (type(a) is Q and type(b) is Q):  # two plain quantities, by far the most common, skip these
            from . import spatial as sp
            from . import timing as tm
            if isinstance(a, sp.SpatialVal):
                return sp.add(a, b, e.span)  # type: ignore[arg-type]
            if isinstance(a, tm.TimeVal) or isinstance(b, tm.TimeVal):
                return tm.binary(e.op, a, b, e.span)
            if isinstance(a, Vec3) or isinstance(b, Vec3):
                return self._geom_binary(e, a, b)
        if e.op == "==":
            return _equal(a, b)
        if e.op == "!=":
            return not _equal(a, b)
        if isinstance(a, str):
            return a + b  # type: ignore[operator]  # joining Text (checked statically)
        if isinstance(a, list):
            return list(a) + list(b)  # type: ignore[arg-type]  # joining lists (checked statically)
        assert isinstance(a, Q) and isinstance(b, Q)
        # One set of arithmetic rules (qadd/qsub/qmul/qdiv) serves expressions, geometry and mechanics.
        if e.op == "+":
            return self._finite(qadd(a, b), e)
        if e.op == "-":
            return self._finite(qsub(a, b), e)
        if e.op == "*":
            return self._finite(qmul(a, b), e)
        if e.op == "/":
            return self._finite(qdiv(a, b, e.span), e)
        if e.op == "%":
            return qmod(a, b, e.span)
        # comparisons
        return {"<": a.n < b.n, "<=": a.n <= b.n, ">": a.n > b.n, ">=": a.n >= b.n}[e.op]

    def _geom_binary(self, e: Binary, a: Value, b: Value) -> Value:
        if isinstance(a, Vec3) and isinstance(b, Vec3):
            geo = {("+", "Point", "Vector"): "Point", ("+", "Vector", "Point"): "Point",
                   ("+", "Vector", "Vector"): "Vector", ("-", "Point", "Point"): "Vector",
                   ("-", "Point", "Vector"): "Point", ("-", "Vector", "Vector"): "Vector"}[(e.op, a.geo, b.geo)]
            f = qadd if e.op == "+" else qsub
            return Vec3(geo, a.frame, tuple(f(x, y) for x, y in zip(a.xyz, b.xyz)))  # type: ignore[arg-type]
        v, q = (a, b) if isinstance(a, Vec3) else (b, a)
        assert isinstance(v, Vec3) and isinstance(q, Q)
        if e.op == "/":
            return Vec3(v.geo, v.frame, tuple(qdiv(x, q, e.span) for x in v.xyz))  # type: ignore[arg-type]
        geo = "Vector" if v.geo == "Direction" else v.geo
        return Vec3(geo, v.frame, tuple(qmul(x, q) for x in v.xyz))  # type: ignore[arg-type]

    def _power(self, e: Binary, a: Value, env, owner) -> Value:
        assert isinstance(a, Q)
        exp = self.eval(e.right, env, owner)
        assert isinstance(exp, Q)
        k = exp.n
        lit = e.right.operand if isinstance(e.right, Unary) and e.right.op == "-" else e.right
        base = a.n
        if not isinstance(lit, NumberLit) and isinstance(base, int):
            # a computed exponent gives a Number, as the checker types it (2 ^ 3 ^ 2 is 512.0, not the Int 512)
            base, k = float(base), float(k)
        if exp.c:  # a computed exponent (on a plain number) carrying a tolerance of its own
            raise _fail("TOLERANCE_PROPAGATION_UNSUPPORTED", "cannot propagate a tolerance through the exponent of "
                        "x^k", e.span, help="give the exponent without a tolerance, or bound the result by hand")
        if a.n == 0 and k < 1 and a.c:
            raise _fail("TOLERANCE_PROPAGATION_UNSUPPORTED", "cannot propagate a tolerance through x^k at x = 0",
                        e.span)
        if isinstance(base, int) and isinstance(k, int) and k > 4096 and abs(a.n) > 1:
            # too large to work out (or to write) exactly: an Int overflow, its size given as the Da Ponte compiler gives it
            ten = math.log(10.0)
            digits = math.floor(math.log(1.0) / ten + float(k) * math.log(abs(float(a.n))) / ten) + 1
            negative = a.n < 0 and k % 2 == 1
            raise _fail("INT_OVERFLOW", "Int arithmetic overflowed: the result does not fit in a signed 64-bit integer",
                        e.span, notes=[f"the exact result would be a {'negative ' if negative else ''}number of {digits} digits"])
        try:
            n = base**k
        except (ZeroDivisionError, OverflowError):
            raise _fail("NUMERIC_NONFINITE", "power produced a non-finite result", e.span) from None
        if isinstance(n, complex):
            raise _fail("NUMERIC_NONFINITE", "power of a negative value has no real result", e.span)
        d = units.DIMLESS if a.dim == units.DIMLESS else units.dim_pow(a.dim, int(k))
        deriv = k * a.n ** (k - 1) if a.c else 0.0
        return self._finite(Q(n, d, a.kind if k == 1 else None, a.unit if k == 1 else None,
                              tol.scale(a.c, deriv), _iv(lambda i: tol.iv_pow(i, k), a)), e)

    def _finite(self, q: Q, e: Expr) -> Q:
        if isinstance(q.n, int):
            if not INT_MIN <= q.n <= INT_MAX:
                raise _fail("INT_OVERFLOW", "Int arithmetic overflowed: the result does not fit in a signed "
                            "64-bit integer", e.span, notes=[f"the exact result would be {q.n}"])
            return q
        if not math.isfinite(q.n):
            raise _fail("NUMERIC_NONFINITE", "result is not a finite number", e.span)
        if q.kind == units.TEMPERATURE and q.n < 0:  # item 179d
            raise _fail("NUMERIC_DOMAIN", "a temperature below absolute zero (0 K)", e.span)
        return q

    # ------------------------------------------------------------ calls

    def _e_Call(self, e: Call, env, owner) -> Value:
        std = self.ck.std_calls.get(id(e))
        if std is not None:
            return domains.REGISTRY[std[0]].module.call(self, std[1], e, env, owner)
        method = self.ck.methods.get(id(e))
        if method is not None:
            assert isinstance(e.callee, Member)
            obj = self.eval(e.callee.obj, env, owner)
            args = [self.eval(a.value, env, owner) for a in e.args]
            return self._method(obj, method, args, e.span)
        if (isinstance(e.callee, Name) and e.callee.ident in ("synthetic", "catalog", "measured", "fitted", "inferred",
                                                               "unwrap_provenance")
                and e.callee.ident not in env and id(e.callee) not in self.ck.resolved):
            value = next(a for a in e.args if a.name is None)
            return self.eval(value.value, env, owner)  # provenance is tracked statically (provenance.py)
        if (isinstance(e.callee, Name) and e.callee.ident in GEOM_BUILTINS and e.callee.ident not in env
                and id(e.callee) not in self.ck.resolved):
            params = GEOM_BUILTINS[e.callee.ident]
            bound: dict[str, Value] = {}
            pos = 0
            for a in e.args:
                key = a.name or params[pos]
                if a.name is None:
                    pos += 1
                bound[key] = self.eval(a.value, env, owner)
            return self._geom_builtin(e.callee.ident, bound, e)
        record = self.ck.record_ctors.get(id(e))
        if record is not None:
            declared = dict(record.fields or [])
            fields: dict[str, Value] = {}
            args = list(e.args)
            if id(e) in self.ck.record_bases:  # R(base, field: v): base with those fields changed
                base = self.eval(args[0].value, env, owner)
                assert isinstance(base, RecordVal)
                fields.update(base.fields)
                args = args[1:]
            for arg in args:
                assert arg.name is not None
                v = self.eval(arg.value, env, owner)
                ft = declared.get(arg.name)
                if isinstance(v, Q) and isinstance(ft, QType) and ft.kind and not v.kind:
                    v = replace(v, kind=ft.kind)
                fields[arg.name] = v
            return RecordVal(record, {name: fields[name] for name in declared})
        variant = self.ck.variant_ctors.get(id(e))
        if variant is not None:  # Expr.binary(op: ..., left: ..., right: ...)
            sym, name = variant
            declared = dict(sym.variant_fields[name])
            given: dict[str, Value] = {}
            for arg in e.args:
                v = self.eval(arg.value, env, owner)
                ft = declared.get(arg.name)
                if isinstance(v, Q) and isinstance(ft, QType) and ft.kind and not v.kind:
                    v = replace(v, kind=ft.kind)
                given[arg.name] = v  # type: ignore[index]
            return EnumVal(sym, name, tuple((f, given[f]) for f in declared))
        if isinstance(e.callee, Name) and e.callee.ident not in env and id(e.callee) not in self.ck.resolved:
            if e.callee.ident in SPATIAL_BUILTINS:
                return self._spatial(e, env, owner)
            if e.callee.ident == "text":
                value, digits, sig = None, None, None
                for a in e.args:
                    if a.name is None:
                        value = self.eval(a.value, env, owner)
                    elif a.name == "digits":
                        digits = int(a.value.value)  # type: ignore[attr-defined]
                    elif a.name == "significant":
                        sig = int(a.value.value)  # type: ignore[attr-defined]
                    elif a.name == "exact":
                        return exact_number(self.eval(e.args[0].value, env, owner))
                return text_of(value, self.ck.text_units.get(id(e)), digits, sig)
            if e.callee.ident == "len":
                seq = self.eval(e.args[0].value, env, owner)
                return Q(len(seq.entries if isinstance(seq, MapVal) else seq), units.DIMLESS)  # type: ignore
            if e.callee.ident in ("sum", "min", "max", "any", "all", "first", "get", "has", "keys", "values", "put",
                                  "remove"):
                return self._collection(e, env, owner)
            if e.callee.ident in TEXT_TOOLS:
                return self._text_tool(e, env, owner)
            if e.callee.ident == "verdict":
                from .std_test import TestVal

                ok = self.eval(e.args[0].value, env, owner)
                if isinstance(ok, OptVal):  # an Option<Bool>: none is a check that cannot be decided
                    status = ("pass" if ok.value else "fail") if ok.present else "unknown"
                else:
                    status = "pass" if ok else "fail"
                return TestVal(status, str(self.eval(e.args[1].value, env, owner)))
            if e.callee.ident == "atan2":
                y = self.eval(e.args[0].value, env, owner)
                x = self.eval(e.args[1].value, env, owner)
                return qatan2(y, x)  # type: ignore[arg-type]
            arg = self.eval(e.args[0].value, env, owner)
            if e.callee.ident == "some":
                return OptVal(True, arg)
            if e.callee.ident in ("ok", "err"):
                return ResVal(e.callee.ident == "ok", arg)
            return self._builtin(e.callee.ident, arg, e)
        fn_sym = self.eval(e.callee, env, owner)
        assert isinstance(fn_sym, Symbol) and fn_sym.kind == "fn"
        node: Fn = fn_sym.node  # type: ignore[assignment]
        names = [p.name for p in node.params]
        call_env: dict[str, Value] = {}
        pos = 0
        for arg in e.args:
            v = self.eval(arg.value, env, owner)
            if id(arg.value) in self.ck.option_lifts:
                v = OptVal(True, v)
            if arg.name is None:
                call_env[names[pos]] = v
                pos += 1
            else:
                call_env[arg.name] = v
        for p, (pname, ptype, _) in zip(node.params, fn_sym.params):
            if pname not in call_env:
                assert p.default is not None
                call_env[pname] = self.eval(p.default, {}, fn_sym)
            v = call_env[pname]
            if isinstance(v, Q) and isinstance(ptype, QType) and ptype.kind and not v.kind:
                call_env[pname] = replace(v, kind=ptype.kind)
        return self._invoke(fn_sym, call_env, e)

    def _invoke(self, fn_sym: Symbol, call_env: dict, e) -> Value:
        """Run a user function's body with its parameters bound (a call, or a record's computed member)."""
        node: Fn = fn_sym.node  # type: ignore[assignment]
        if node.body is None:  # a C function of an @native module (item 178j)
            return self._c_call(fn_sym, call_env, e)
        self._depth += 1
        self._calls.append(e.span)
        limit = self.ck.limits.get("call_depth", MAX_CALL_DEPTH)
        if self._depth > limit:
            self._depth = 0
            raise _fail("EVAL_BUDGET_EXCEEDED", f"call depth exceeded {limit:,} (unbounded recursion?)", e.span,
                        notes=["the result is incomplete, not wrong: evaluation stopped at the budget (spec 20.4)"],
                        help="if the recursion is intended, raise call_depth under [limits] in daponte.toml")
        t0 = _PROF_CLOCK() if _PROF is not None else 0.0
        try:
            result = self.run_body(node, call_env, fn_sym)
        finally:
            self._depth -= 1
            self._calls.pop()
            if _PROF is not None:
                _prof_add(fn_sym.name, _PROF_CLOCK() - t0)
        if isinstance(result, Q) and isinstance(fn_sym.ret, QType) and fn_sym.ret.kind:
            result = replace(result, kind=fn_sym.ret.kind)
        return result

    def run_body(self, node: Fn, env: dict, fn_sym: Symbol) -> Value:
        """What a function's body gives: its expression, or its block's statements run until a `return`."""
        if not isinstance(node.body, Block):
            return self.eval(node.body, env, fn_sym)
        try:
            self._exec(node.body.stmts, env, fn_sym, keep=True)
        except _Return as r:
            return r.value
        assert node.body.result is not None  # the checker makes sure every other path returns
        return self.eval(node.body.result, env, fn_sym)

    def _loop_body(self, body: list, env: dict, owner: Symbol) -> bool:
        """One step of a loop; False when a `break` leaves it."""
        try:
            self._exec(body, env, owner)
        except _Continue:
            pass
        except _Break:
            return False
        return True

    def _c_call(self, fn_sym: Symbol, call_env: dict, e) -> Value:
        """A C function of an @native module, called through the library built from the module (native_ffi)."""
        from . import native_ffi
        from .typesys import INT, ArrayType, QType as QT, RecordType

        def plain(v):
            return [plain(x) for x in v] if isinstance(v, list) else (v.n if isinstance(v, Q) else v)

        def value(t, v):
            if isinstance(t, ArrayType):
                return [value(t.elem, x) for x in v]
            if isinstance(t, QT):
                return Q(int(v) if t == INT else float(v), units.DIMLESS)
            return v

        try:
            r = native_ffi.call(fn_sym, [plain(call_env[p]) for p, _, _ in fn_sym.params])
        except native_ffi.BuildFailed as why:
            raise _fail("NATIVE_BUILD_FAILED", f"C function {fn_sym.name} cannot be called: {why}", e.span,
                        help="a native program built with `daponte compile --program` calls it the same way") from None
        ret = fn_sym.ret
        if isinstance(ret, RecordType):
            return RecordVal(ret.decl, {name: value(ft, v) for (name, ft), v in zip(ret.fields, r)})
        return value(ret, r[0])

    def _in_library(self, span) -> bool:
        """Whether code is a standard library module's: its loops are bounded by what it is given, and the loop
        budget (spec 20.4) counts only the program's own."""
        got = self._library_sources.get(id(span.source))
        if got is None:
            from pathlib import Path

            from .loader import STDLIB

            got = str(Path(span.source.name).resolve()).startswith(str(STDLIB.resolve()))
            self._library_sources[id(span.source)] = got
        return got

    def _user_call_site(self):
        """The outermost call made from outside the Da Ponte standard library: where a library's require failed."""
        from pathlib import Path

        from .loader import STDLIB

        lib = str(STDLIB.resolve())
        outside = [s for s in self._calls if not str(Path(s.source.name).resolve()).startswith(lib)]
        return outside[-1] if outside else None

    def _spatial(self, e: Call, env, owner) -> Value:
        from . import spatial as sp

        name = e.callee.ident  # type: ignore[attr-defined]
        names = [p for p, _ in SPATIAL_BUILTINS[name]]
        b: dict[str, Value] = {}
        pos = 0
        for a in e.args:
            key = a.name or names[pos]
            if a.name is None:
                pos += 1
            b[key] = self.eval(a.value, env, owner)
        if name in ("timestamp", "clock_map", "measurement"):
            from . import timing as tm
            if name == "timestamp":
                return tm.TimeVal(b["clock"], b["time"])  # type: ignore[arg-type]
            if name == "clock_map":
                return tm.ClockMapVal(b["from"], b["to"], b["offset"], b.get("drift") or Q(0.0, units.DIMLESS))  # type: ignore[arg-type]
            return tm.MeasVal(b["value"], b["at"], b["sensor"], b["calibration"], b.get("sigma"), b.get("bound"))  # type: ignore[arg-type]
        if name == "quaternion":
            return sp.quaternion(b["w"], b["x"], b["y"], b["z"], bool(b.get("normalize", False)), e.span)  # type: ignore[arg-type]
        if name == "euler":
            axes, intrinsic = sp.parse_convention(b["convention"])  # type: ignore[arg-type,misc]
            angles = b["angles"]
            if len(angles) != 3:  # type: ignore[arg-type]
                raise _fail("EULER_CONVENTION_INVALID", f"an Euler rotation takes 3 angles, found {len(angles)}",  # type: ignore[arg-type]
                            e.span)
            return sp.euler(axes, intrinsic, list(angles))  # type: ignore[arg-type]
        ang_key, lin_key = ("moment", "force") if name == "wrench" else ("angular", "linear")
        for key in (ang_key, lin_key):
            if len(b[key]) != 3:  # type: ignore[arg-type]
                raise _fail("TYPE_MISMATCH", f"{name}(): '{key}' needs exactly 3 values (x, y, z)", e.span)
        about = b["about"]
        assert isinstance(about, Vec3)
        return sp.SpatialVal(name.capitalize(), about.frame, tuple(b[ang_key]), tuple(b[lin_key]), about)  # type: ignore[arg-type]

    def _bind_std(self, sig, e: Call, env, owner) -> dict[str, Value]:
        names = [p[0] for p in sig]
        args: dict[str, Value] = {}
        pos = 0
        for a in e.args:
            key = a.name or names[pos]
            if a.name is None:
                pos += 1
            args[key] = self.eval(a.value, env, owner)
        std_extremes(args, e.span)
        return args

    def _geom_builtin(self, name: str, b: dict[str, Value], e: Call) -> Value:
        if name in ("point", "vector", "direction"):
            xyz = (b["x"], b["y"], b["z"])
            frame = b["frame"]
            assert isinstance(frame, Symbol)
            if name == "direction":
                n = qsqrt(_sum([qmul(c, c) for c in xyz]), e.span)  # type: ignore[arg-type]
                if n.n < 1e-12:
                    raise _fail("DIRECTION_ZERO", "a direction cannot be the zero vector", e.span)
                xyz = tuple(qdiv(c, n, e.span) for c in xyz)  # type: ignore[arg-type,assignment]
            return Vec3(name.capitalize(), frame, xyz)  # type: ignore[arg-type]
        if name in ("rot_x", "rot_y", "rot_z"):
            return rot_axis(name[-1], b["angle"])  # type: ignore[arg-type]
        if name == "transform":
            tr = b["translation"]
            assert isinstance(tr, Vec3)
            return Xform(b["from"], b["to"], b["rotation"], tr.xyz)  # type: ignore[arg-type]
        if name == "norm":
            v = b["v"]
            assert isinstance(v, Vec3)
            n = _length(list(v.xyz), e.span)
            return replace(n, unit=v.xyz[0].unit)  # display in the components' unit
        va, vb = b["a"], b["b"]
        assert isinstance(va, Vec3) and isinstance(vb, Vec3)
        if name == "distance":
            d = [qsub(x, y) for x, y in zip(va.xyz, vb.xyz)]
            n = _length(d, e.span)
            return replace(n, unit=va.xyz[0].unit or vb.xyz[0].unit)
        return _sum([qmul(x, y) for x, y in zip(va.xyz, vb.xyz)])  # dot

    def _method(self, obj: Value, method: str, args: list[Value], span=None) -> Value:
        from . import spatial as sp

        from . import timing as tm
        if isinstance(obj, tm.ClockMapVal):
            return tm.inverse(obj, span) if method == "inverse" else tm.apply(obj, args[0])  # type: ignore[arg-type]
        if isinstance(obj, tm.MeasVal):  # age
            return tm.binary("-", args[0], obj.at, span)
        if isinstance(obj, sp.QuatVal):
            return sp.quat_to_rot(obj)
        if isinstance(obj, sp.SpatialVal):  # moved_to
            return sp.moved_to(obj, args[0])  # type: ignore[arg-type]
        if isinstance(obj, Rot):
            if method == "inverse":
                return rot_transpose(obj)
            if method == "to_quaternion":
                return sp.rot_to_quat(obj, span)
            other = args[0]
            assert isinstance(other, Rot)
            return rot_compose(obj, other)
        assert isinstance(obj, Xform)
        if method == "inverse":
            rt = rot_transpose(obj.r)
            t = tuple(qneg(x) for x in rot_apply(rt, obj.t))
            return Xform(obj.dst, obj.src, rt, t)  # type: ignore[arg-type]
        other = args[0]
        if method == "then":
            assert isinstance(other, Xform)
            r = rot_compose(obj.r, other.r)
            t = tuple(qadd(x, y) for x, y in zip(rot_apply(other.r, obj.t), other.t))
            return Xform(obj.src, other.dst, r, t)  # type: ignore[arg-type]
        if isinstance(other, sp.SpatialVal):
            about = self._method(obj, "apply", [other.about])
            return sp.transformed(obj.r, other, obj.dst, about)  # type: ignore[arg-type]
        assert isinstance(other, Vec3)
        rotated = rot_apply(obj.r, other.xyz)
        if other.geo == "Point":
            rotated = tuple(qadd(x, y) for x, y in zip(rotated, obj.t))  # type: ignore[assignment]
        return Vec3(other.geo, obj.dst, rotated)

    def _exec(self, stmts: list, env: dict, owner: Symbol, keep: bool = False) -> None:
        """Run function-body statements. Names declared in a nested block disappear when it ends."""
        declared: list = []
        try:
            self._run_stmts(stmts, env, owner, declared)
        finally:
            if not keep:
                for name in declared:
                    env.pop(name, None)

    def _run_stmts(self, stmts: list, env: dict, owner: Symbol, declared: list) -> None:
        for st in stmts:
            if type(st).__name__ == "Fn":
                continue  # a local function: lifted to the module by the checker, run as its own function
            if isinstance(st, LocalConst):
                env[st.name] = self.eval(st.value, env, owner)
                declared.append(st.name)
            elif isinstance(st, Assign) and self._grow(st, env, owner):
                pass  # xs = xs + [x] or m = put(m, k, v) on a value nothing else holds: grown where it is
            elif type(st).__name__ == "CallStmt":
                self.eval(st.call, env, owner)
            elif isinstance(st, Assign):
                old = env[st.name]
                new = self.eval(st.value, env, owner)
                if isinstance(old, Q) and isinstance(new, Q) and old.kind and not new.kind:
                    new = replace(new, kind=old.kind)
                env[st.name] = new
            elif isinstance(st, ForStmt):
                if st.items is not None:
                    seq = self.eval(st.items, env, owner)
                    assert isinstance(seq, list)
                    values = list(seq)
                else:
                    lo = self.eval(st.low, env, owner)  # type: ignore[arg-type]
                    hi = self.eval(st.high, env, owner)  # type: ignore[arg-type]
                    for b, x in ((lo, st.low), (hi, st.high)):
                        if b.n != int(b.n):  # type: ignore[union-attr]
                            raise _fail("LOOP_BOUND_INVALID", f"loop bounds must be whole numbers, got {b.n:g}",  # type: ignore[union-attr]
                                        x.span)  # type: ignore[union-attr]
                    values = [Q(i, units.DIMLESS) for i in range(int(lo.n), int(hi.n))]  # type: ignore[union-attr]
                if not self._in_library(st.span):
                    self._loop_steps += len(values)
                limit = self.ck.limits.get("loop_steps", MAX_LOOP_STEPS)
                if self._loop_steps > limit:
                    raise _fail("EVAL_BUDGET_EXCEEDED", f"loops ran more than {limit:,} iterations", st.span,
                                notes=["the result is incomplete, not wrong: evaluation stopped at the budget "
                                       "(spec 20.4)"],
                                help="check the loop bounds, or raise loop_steps under [limits] in daponte.toml")
                for v in values:
                    env[st.var] = v
                    if not self._loop_body(st.body, env, owner):
                        break
                env.pop(st.var, None)
            elif isinstance(st, WhileStmt):
                limit = self.ck.limits.get("loop_steps", MAX_LOOP_STEPS)
                counted = not self._in_library(st.span)
                while self.eval(st.cond, env, owner):
                    if counted:
                        self._loop_steps += 1
                    if self._loop_steps > limit:
                        raise _fail("EVAL_BUDGET_EXCEEDED", f"loops ran more than {limit:,} iterations", st.span,
                                    notes=["the result is incomplete, not wrong: evaluation stopped at the budget "
                                           "(spec 20.4)"],
                                    help="check the loop's condition, or raise loop_steps under [limits] in "
                                         "daponte.toml")
                    if not self._loop_body(st.body, env, owner):
                        break
            elif isinstance(st, ReturnStmt):
                raise _Return(self.eval(st.value, env, owner))
            elif isinstance(st, BreakStmt):
                raise _Break()
            elif isinstance(st, ContinueStmt):
                raise _Continue()
            elif type(st).__name__ == "Require":
                if not self.eval(st.cond, env, owner):
                    why = self.eval(st.why, env, owner)
                    raise _fail(st.code or "REQUIREMENT_FAILED", str(why), self._user_call_site() or st.span)
            elif isinstance(st, IfStmt):
                if self.eval(st.cond, env, owner):
                    self._exec(st.then, env, owner)
                elif st.otherwise is not None:
                    self._exec(st.otherwise, env, owner)

    def _builtin(self, name: str, a: Value, e: Call) -> Value:
        assert isinstance(a, Q)
        if name == "nominal":
            return Q(a.n, a.dim, a.kind, a.unit)
        if name in ("upper", "lower"):
            r = tol.analyze(a.n, a.c)
            return Q(a.n + (r.wc_upper if name == "upper" else r.wc_lower), a.dim, a.kind, a.unit)
        if name in ("round", "floor", "ceil"):
            if not math.isfinite(a.n):
                raise _fail("NUMERIC_NONFINITE", f"{name}() of a non-finite number", e.span)
            if name == "round":  # halves round away from zero: round(2.5) = 3, round(-2.5) = -3
                whole = math.floor(abs(a.n))  # not floor(x + 0.5): that sum can round up (item 179c)
                n = int(math.copysign(whole + 1 if abs(a.n) - whole >= 0.5 else whole, a.n))
            else:
                n = math.floor(a.n) if name == "floor" else math.ceil(a.n)
            return self._finite(Q(n, units.DIMLESS), e)
        if name == "abs":
            if a.n == 0 and a.c:
                raise _fail("TOLERANCE_PROPAGATION_UNSUPPORTED", "abs() is not differentiable at 0", e.span)
            sign = 1.0 if a.n >= 0 else -1.0
            return self._finite(Q(abs(a.n), a.dim, a.kind, a.unit, tol.scale(a.c, sign), _iv(tol.iv_abs, a)), e)  # item 179c
        if name == "sqrt":
            return qsqrt(a, e.span)
        if name == "sin":
            return qsin(a)
        if name == "cos":
            return qcos(a)
        if name in ("tan", "asin", "acos", "atan", "exp", "ln", "log", "log10"):
            return self._finite(qmath(name, a, e.span), e)
        if name == "cbrt":
            return self._finite(qcbrt(a, e.span), e)
        if name == "radians":
            return Q(a.n, units.DIMLESS, None, None, dict(a.c), a.iv)
        if name in KIND_CONSTRUCTORS:
            return Q(a.n, a.dim, KIND_CONSTRUCTORS[name], a.unit, dict(a.c), a.iv)
        raise AssertionError(name)  # pragma: no cover


# ------------------------------------------------------------------ formatting


def fmt_num(x: float, sig: int = 6) -> str:
    if isinstance(x, int) and not isinstance(x, bool):
        return str(x)  # Ints print exactly
    if x == 0:
        return "0"
    s = f"{x:.{sig}g}"
    if "e" in s:
        mant, exp = s.split("e")
        return f"{mant}e{int(exp)}"
    return s


def unit_for(q: Q) -> units.Unit:
    if q.unit is not None and q.unit.dim == q.dim and (q.unit.offset == 0 or q.kind == units.TEMPERATURE) \
            and not (q.kind == units.TORQUE and q.unit.kind == units.ENERGY):  # a torque is never shown in J
        return q.unit
    return units.display_unit(q.dim, q.kind)


def _noise(n: float, r) -> bool:
    """A band no wider than 1e-12 of a nominal that is not zero is rounding, not a tolerance (item 179h-4: p / p
    printed 1 ± 5.55e-17)."""
    return n != 0 and max(r.wc_upper, -r.wc_lower) <= 1e-12 * abs(n)


def fmt_quantity(q: Q, with_tol: bool = True) -> str:
    u = unit_for(q)
    text = fmt_num(q.n if isinstance(q.n, int) and u.scale == 1 else units.from_si(q.n, u))  # Ints print exactly
    suffix = f" {u.text}" if u.text else ""
    if not (with_tol and q.c):
        return text + suffix
    r = tol.analyze(q.n, q.c)
    if _noise(q.n, r):
        return text + suffix
    up, lo = r.wc_upper / u.scale, -r.wc_lower / u.scale
    if math.isclose(up, lo, rel_tol=1e-9, abs_tol=1e-15):
        return f"{text}{suffix} ± {fmt_num(up, 3)}{suffix}"
    return f"{text}{suffix} +{fmt_num(up, 3)}/-{fmt_num(lo, 3)}{suffix}"


def text_of(v: Value, unit: units.Unit | None = None, digits: int | None = None, significant: int | None = None) -> str:
    """text(...): a value written out as Text. A quantity is shown in `unit` (default: its display
    unit) with `digits` decimals (default: up to 6 significant digits); its tolerance comes along."""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, EnumVal):
        return v.variant
    assert isinstance(v, Q)
    if unit is None and digits is None and significant is None:
        return fmt_quantity(v)
    if v.kind == units.TEMP_DIFF:  # a difference asked for in degC or degF is written as a difference (item 179c)
        unit = units.difference_unit(unit)
    u = unit or unit_for(v)

    def num(x: float, sig: int = significant or 6) -> str:
        x = 0.0 if x == 0 else x  # never print "-0"
        s = f"{x:.{digits}f}" if digits is not None else fmt_num(x, sig)
        return s[1:] if s.startswith("-") and float(s) == 0 else s

    if isinstance(v.n, int) and u.scale == 1 and digits is None:
        text = str(v.n)
    else:
        text = num(units.from_si(v.n, u))
    sfx = f" {u.text}" if u.text else ""
    if not v.c:
        return text + sfx
    r = tol.analyze(v.n, v.c)
    if _noise(v.n, r):
        return text + sfx
    up, lo = r.wc_upper / u.scale, -r.wc_lower / u.scale
    if math.isclose(up, lo, rel_tol=1e-9, abs_tol=1e-15):
        return f"{text}{sfx} ± {num(up, 3)}{sfx}"
    return f"{text}{sfx} +{num(up, 3)}/-{num(lo, 3)}{sfx}"


def fmt_value(v: Value) -> str:
    if isinstance(v, Q):
        return fmt_quantity(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return repr(v)
    if hasattr(v, "daponte_fmt"):  # extension values (spec 14) describe themselves
        return v.daponte_fmt()
    if isinstance(v, list):
        return "[" + ", ".join(fmt_value(x) for x in v) + "]"
    if isinstance(v, RecordVal):
        inner = ", ".join(f"{k}: {fmt_value(x)}" for k, x in v.fields.items())
        return f"{v.decl.name}({inner})"
    if isinstance(v, EnumVal):
        inner = ", ".join(f"{k}: {fmt_value(x)}" for k, x in v.fields)
        return f"{v.decl.name}.{v.variant}" + (f"({inner})" if v.fields else "")
    if isinstance(v, OptVal):
        return f"some({fmt_value(v.value)})" if v.present else "none"
    if isinstance(v, ResVal):
        return f"{'ok' if v.ok else 'err'}({fmt_value(v.value)})"
    if isinstance(v, Vec3):
        return f"{v.geo}<{v.frame.name}>(" + ", ".join(fmt_quantity(c, with_tol=False) for c in v.xyz) + ")"
    if isinstance(v, PartVal):
        vol = fmt_quantity(Q(v.volume_m3(), units.dim(L=3)))
        x, y, z = v.bbox_mm()
        feats = ", ".join(v.features) or "none"
        return f"Part(volume {vol}, size {fmt_num(x, 4)} × {fmt_num(y, 4)} × {fmt_num(z, 4)} mm, features: {feats})"
    from .std_cad import ViewVal
    if isinstance(v, ViewVal):
        src = f", measured by {v.measured_from}" if v.measured_from else ""
        return f"{v.view.capitalize()}View(rev {v.rev}, from part rev {v.source_rev}: {v.approximation}{src})"
    from . import std_component as _cmp
    if isinstance(v, _cmp.ComponentVal):
        return f"Component({v.report()})"
    if isinstance(v, (_cmp.MechViewVal, _cmp.ParamVal)):
        return f"{type(v).__name__.replace('Val', '')}({getattr(v, 'name', getattr(v, 'source', ''))})"
    from . import std_navigate as _nav
    if isinstance(v, _nav.MapVal):
        return (f"OccupancyMap({v.revision}: {v.nx} × {v.ny} cells of {v.resolution * 1000:g} mm, "
                f"{len(v.occupied)} occupied)")
    if isinstance(v, _nav.RouteVal):
        return f"Route({v.report()})"
    if isinstance(v, _nav.DriveVal):
        return f"DriveRun({v.time:.3g} s, final error {v.final_error * 1000:.3g} mm)"
    if isinstance(v, (_nav.BaseVal, _nav.BoxVal)):
        return f"{type(v).__name__.replace('Val', '')}({', '.join(f'{k}: {x}' for k, x in vars(v).items())})"
    from . import std_visualize as _viz
    if isinstance(v, _viz.PlotVal):
        return f"Plot({v.title}: {len(v.series)} series in {v.unit})"
    if isinstance(v, _viz.SeriesVal):
        return f"Series({v.label}, {len(v.times)} points)"
    from . import runlog as _rl
    if isinstance(v, _rl.RunLog):
        return f"RunLog({v.path.name}: {len(v.streams)} streams over {v.duration():g} s, model {v.revisions.get('model')})"
    from . import std_estimate as _est
    if isinstance(v, _est.EstimateVal):
        return (f"Estimate({v.model} Kalman over {' + '.join(v.sensors)}: {v.used} readings used, "
                f"{v.skipped} skipped)")
    if isinstance(v, _est.LinearModelVal):
        return f"LinearModel({', '.join(v.states)}: observable)"
    from . import std_vision as _vis
    if isinstance(v, _vis.CameraVal):
        return f"Camera({v.name}: {v.width} × {v.height} px, f {v.fx:g}/{v.fy:g}, centre ({v.cx:g}, {v.cy:g}))"
    if isinstance(v, _vis.MarkerVal):
        return (f"MarkerPose(at ({', '.join(f'{c * 1000:.4g}' for c in v.position)}) mm, reprojection "
                f"{v.reprojection:.3g} px" + (f", {v.meaning} {v.score:g}" if v.score is not None else "") + ")")
    from . import std_sensor as _sn
    if isinstance(v, _sn.SensorVal):
        return (f"Sensor({v.name}: {fmt_quantity(v.lo)} to {fmt_quantity(v.hi)}, {v.rate:g} Hz, "
                f"latency {v.latency * 1000:g} ms, calibration {v.calibration})")
    if isinstance(v, _sn.StreamVal):
        return f"SensorStream({v.sensor.name} from {v.source}: {len(v.times)} samples)"
    from . import std_pcb as _pcb
    if isinstance(v, _pcb.ViewVal):
        return (f"BoardView({v.board_id}, mapping {v.revision}: "
                + ", ".join(f"{k} -> {p['component']} {'/'.join(p['pads'])} ({p['net']})" for k, p in v.ports.items()) + ")")
    if isinstance(v, _pcb.PortVal):
        return f"BoardPort({v.name}: {v.component} {'/'.join(v.pads)})"
    if isinstance(v, _pcb.BindingVal):
        return f"DeviceBinding({v.signal} = {v.mcu} pad {v.pad}, port {v.port}, net {v.net})"
    if isinstance(v, _pcb.SnapshotVal):
        return (f"BoardSnapshot({v.board_id}, rev {v.revision}, {v.currency}; {len(v.mounting())} mounting holes, "
                f"{len(v.components())} components)")
    from . import std_electrical as _el2
    if isinstance(v, _el2.BudgetVal):
        return "PowerBudget(" + v.report().splitlines()[0] + ")"
    if isinstance(v, _el2.PhaseVal):
        return f"PowerPhase({v.name}: {v.duration:g} s, active {', '.join(p.name for p in v.active) or 'none'})"
    from . import std_laser as _lz
    if isinstance(v, _lz.LaserJobVal):
        return f"LaserJob({v.report})"
    if isinstance(v, (_lz.CutterVal, _lz.SheetVal)):
        return f"{type(v).__name__.replace('Val', '')}({', '.join(f'{k}: {x}' for k, x in vars(v).items())})"
    from . import std_print3d as _p3
    if isinstance(v, _p3.PrintJobVal):
        return f"PrintJob({v.report})"
    if isinstance(v, _p3.PrintBuildVal):
        return f"PrintBuild({v.report})"
    if isinstance(v, _p3.PrinterVal):
        return f"Printer({v.name}: {' × '.join(f'{x:g}' for x in v.bed)} mm, {v.nozzle:g} mm nozzle)"
    if isinstance(v, _p3.SettingsVal):
        return f"PrintSettings({v.material}, {v.layer:g} mm layers, {v.walls} walls, {v.infill * 100:g}% infill)"
    from . import std_measure as _meas
    if isinstance(v, _meas.CalibrationVal):
        return ("Calibration(" + ", ".join(f"{n} {fmt_quantity(o)}" for n, o in zip(v.names, v.offsets))
                + f"; RMS residual {fmt_num(v.rms * 1000, 3)} mm over {v.samples} poses)")
    from . import std_scenario as _scn
    if isinstance(v, _scn.DistVal):
        return v.describe()
    if isinstance(v, _scn.SweepVal):
        w = v.daponte_member("worst")
        return f"Sweep({v.samples} samples, worst tracking error {fmt_quantity(w)}; {v.record})"
    from . import std_sim as _sim
    if isinstance(v, _sim.SimRunVal):
        return (f"SimRun({fmt_num(v.duration, 4)} s, tracking error {fmt_num(v.tracking_error * 1000, 3)} mm, "
                f"final {fmt_num(v.final_error * 1000, 3)} mm, contact: {v.contact}; {v.engine})")
    from . import std_task as _task
    if isinstance(v, _task.TaskRunVal):
        return v.log.splitlines()[0]
    if isinstance(v, _task.StepVal):
        return f"TaskStep({v.name})"
    if isinstance(v, _task.TaskVal):
        return f"Task({v.name}: {', '.join(s.name for s in v.steps)})"
    from . import std_mechanics as _mech
    if isinstance(v, _mech.WorkspaceVal):
        return (f"Workspace({int(v.samples.n)} samples: reach {fmt_quantity(v.max_reach)} "
                f"(bound {fmt_quantity(v.reach_bound)}), worst band {fmt_quantity(v.worst_deviation)})")
    if isinstance(v, _mech.LinkVal):
        nxt = (" to next " + ", ".join(fmt_quantity(c) for c in v.to_next)) if v.to_next else ""
        return f"Link(mass {fmt_quantity(v.props.mass, with_tol=False)}{nxt})"
    from . import std_material as _mat
    if isinstance(v, _mat.InertiaVal):
        return ("Inertia(" + ", ".join(f"{k} {fmt_quantity(v.m[i][j], with_tol=False)}" for k, (i, j) in
                (("ixx", (0, 0)), ("iyy", (1, 1)), ("izz", (2, 2)), ("ixy", (0, 1)), ("ixz", (0, 2)), ("iyz", (1, 2))))
                + ")")
    if isinstance(v, _mat.MassPropsVal):
        return (f"MassProperties(mass {fmt_quantity(v.mass, with_tol=False)}, com "
                f"({', '.join(fmt_quantity(c, with_tol=False) for c in v.com)}))")
    if isinstance(v, _mat.MaterialVal):
        extra = "".join(f", {k} {fmt_quantity(getattr(v, k))}" for k in ("stiffness", "strength")
                        if getattr(v, k) is not None)
        src = f" [{v.source}]" if v.source == _mat.TABLE_SOURCE else ""
        return f"Material({v.name}: density {fmt_quantity(v.density)}{extra}){src}"
    from . import std_assembly as _asm
    if isinstance(v, _asm.InstanceVal):
        mx, my, mz = v.move_mm
        turn = (", reoriented" if v.oriented else "") + (f", turned {fmt_num(v.rotate_deg, 4)}°" if v.rotate_deg
                                                          else "")
        return f"PartInstance({v.id} at {fmt_num(mx, 4)}, {fmt_num(my, 4)}, {fmt_num(mz, 4)} mm{turn})"
    if isinstance(v, _asm.AssemblyVal):
        clash = "; ".join(f"{a} overlaps {b} by {fmt_num(vol, 4)} mm^3" for a, b, vol in v.overlaps)
        return f"Assembly({len(v.instances)} instances: {', '.join(i.id for i in v.instances)}; {clash or 'no overlaps'})"
    if isinstance(v, SketchVal):
        return f"Sketch({v.kind} {fmt_quantity(v.width)} × {fmt_quantity(v.height)} at ({fmt_quantity(v.x, with_tol=False)}, {fmt_quantity(v.y, with_tol=False)}))"
    if isinstance(v, FeatureVal):
        size = (f"⌀{fmt_quantity(v.diameter)}" if v.diameter is not None else
                f"{fmt_quantity(v.width)} × {fmt_quantity(v.length)}, {fmt_quantity(v.depth)} deep")
        return (f"Feature {v.name}: {v.kind} {size} at "
                f"({fmt_quantity(v.x, with_tol=False)}, {fmt_quantity(v.y, with_tol=False)})")
    if isinstance(v, JointVal):
        return f"Joint({v.name}, axis {v.axis})"
    if isinstance(v, RobotVal):
        return f"Robot<{v.base.name}>({len(v.joints)} joints: {', '.join(v.names)})"
    from . import std_electrical as _el
    if isinstance(v, _el.ElecPart):
        return f"ElectricalPart({v.name}: {', '.join(f'{p.name} ({p.kind})' for p in v.pins.values())})"
    if isinstance(v, _el.PinDef):
        rated = ", ".join(f"{k} {fmt_quantity(q)}" for k, q in v.values.items())
        return f"Pin({v.name}: {v.kind}{', ' + rated if rated else ''})"
    if isinstance(v, _el.PinRef):
        return f"PinRef({v.label()}: {v.d.kind})"
    if isinstance(v, tuple) and v and v[0] == "pins" and isinstance(v[1], _el.ElecPart):  # part.pins
        return f"Pins({v[1].name}: {', '.join(v[1].pins)})"
    if isinstance(v, _el.Circuit):
        return f"Circuit({len(v.parts)} parts, {len(v.wires)} wires, all checks passed)"
    if isinstance(v, _el.Wire):
        return f"Wire({v.a.label()} → {v.b.label()})"
    from . import std_cnc as _cnc
    if isinstance(v, _cnc.Job):
        return (f"CNC job: {len(v.steps)} steps, about {math.ceil(v.minutes)} min, "
                f"{v.gcode.count(chr(10))} lines of G-code")
    if isinstance(v, _cnc.Program):
        return v.shown()
    if isinstance(v, _cnc.Tool):
        return f"Tool({v.label()})"
    if isinstance(v, _cnc.Step):
        what = f" '{v.feature.name}'" if v.feature is not None else ""
        if v.tool is None:  # cnc.flip: no tool
            return f"Step({v.op} about {v.about.upper()})"
        return f"Step({v.op}{what}, T{v.tool.number})"
    if isinstance(v, _cnc.Stock):
        return f"Stock({' × '.join(fmt_num(x, 4) for x in v.size)} mm {v.material})"
    if isinstance(v, _cnc.Machine):
        return f"Machine({v.name})"
    from . import std_motion as _mo
    if isinstance(v, _mo.ZoneVal):
        size = " × ".join(fmt_num(h * 2000, 4) for h in v.half)
        return f"KeepOut<{v.frame.name}>({size} mm box incl. margin)"
    if isinstance(v, _mo.TrajVal):
        return f"Trajectory<{v.robot.base.name}>({len(v.start)} joints, {fmt_num(v.duration, 4)} s)"
    if isinstance(v, Rot):
        return "Rotation"
    from . import std_test as _st
    if isinstance(v, _st.TestVal):
        return f"{v.status}: {v.message}" if v.message else v.status
    from . import timing as _tm
    if isinstance(v, _tm.TimeVal):
        return f"Timestamp<{v.clock.name}>({fmt_quantity(v.t)})"  # type: ignore[attr-defined]
    if isinstance(v, _tm.ClockMapVal):
        return (f"ClockMap<{v.src.name}, {v.dst.name}>(offset {fmt_quantity(v.offset)}, "  # type: ignore[attr-defined]
                f"drift {fmt_num(v.drift.n, 4)})")
    if isinstance(v, _tm.MeasVal):
        unc = f"σ {fmt_quantity(v.sigma)}" if v.sigma is not None else f"± {fmt_quantity(v.bound)} (bound)"  # type: ignore[arg-type]
        return (f"Measurement({fmt_value(v.value)}, {unc}, at {fmt_value(v.at)}, sensor {v.sensor!r}, "
                f"calibration {v.calibration!r})")
    from . import spatial as _sp
    if isinstance(v, _sp.QuatVal):
        return "Quaternion[w, x, y, z](" + ", ".join(fmt_num(c.n, 6) for c in (v.w, v.x, v.y, v.z)) + ")"
    if isinstance(v, _sp.SpatialVal):
        ang, lin = ("moment", "force") if v.kind == "Wrench" else ("angular", "linear")

        def comps(cs):
            return "[" + ", ".join(fmt_quantity(c, with_tol=False) for c in cs) + "]"

        about = ", ".join(fmt_quantity(c, with_tol=False) for c in v.about.xyz)
        return f"{v.kind}<{v.frame.name}>({ang} {comps(v.angular)}, {lin} {comps(v.linear)}, about ({about}))"
    if isinstance(v, Xform):
        t = ", ".join(fmt_quantity(c, with_tol=False) for c in v.t)
        return f"Transform<{v.src.name}, {v.dst.name}>(translation: ({t}))"
    if isinstance(v, Symbol):
        return f"<{v.kind} {v.qualified}>"
    return str(v)


def hidden_spread(q: Q) -> bool:
    """True when a value has no linear tolerance but its interval enclosure has width, e.g.
    cos(0 deg ± 10 deg), where the derivative is zero, or x - x, by the dependency problem."""
    return not q.c and q.iv is not None and q.iv[1] - q.iv[0] > 1e-12 * max(1.0, abs(q.n))


def tolerance_lines(q: Q, sources: dict[str, Source], mc=None) -> list[str]:
    """Human-readable tolerance report for a value with more than one contributor or derived tolerance.

    Every line names its method (spec 6.8). `mc` is an optional montecarlo.Stats for this value."""
    u = unit_for(q)
    sfx = f" {u.text}" if u.text else ""

    def dev(x: float) -> str:
        return fmt_num(x / u.scale, 3)

    if not q.c and not hidden_spread(q):
        return []
    if q.c:
        r = tol.analyze(q.n, q.c)
        lines = [
            f"worst_case_linear  +{dev(r.wc_upper)}/-{dev(-r.wc_lower)}{sfx}",
            f"rss                ± {dev(r.rss_half)}{sfx}"
            + (f" (center shifted {dev(r.rss_center_shift)}{sfx})" if r.rss_center_shift else ""),
        ]
        note = "conservative enclosure; may be much wider than reality"
    else:
        lines = ["worst_case_linear  0 (every source's linearized effect is zero here)",
                 "rss                0 (same reason)"]
        note = ("conservative enclosure; the linear methods see none: a real second-order effect, "
                "or one source counted twice")
    if q.iv is not None:
        lines.append(f"interval           +{dev(q.iv[1] - q.n)}/-{dev(q.n - q.iv[0])}{sfx} ({note})")
    else:
        lines.append("interval           not available: an operation on the way has no interval rule")
    if mc is not None:
        if mc.values:
            lines.append(f"monte_carlo        mean {fmt_num(units.from_si(mc.mean, u), 6)}{sfx}, σ {dev(mc.std)}{sfx}, "
                         f"observed +{dev(max(mc.values) - q.n)}/-{dev(q.n - min(mc.values))}{sfx} "
                         f"({mc.describe()})")
        if mc.failed:
            lines.append(f"monte_carlo        {mc.failed} of {mc.samples} samples failed to evaluate; "
                         f"first: {mc.first_error}")
    if q.c:
        parts = [f"{s.source} {s.rss_share * 100:.1f}%" for s in r.shares]
        lines.append("contributors (rss share): " + ", ".join(parts))
    return lines


# ------------------------------------------------------------------ mechanics bridge


class _MechOps:
    """Quantity operations handed to std_mechanics, so its math carries units and tolerances."""

    zero_len = Q(0.0, units.dim(L=1))
    identity = Rot(((ONE, ZERO, ZERO), (ZERO, ONE, ZERO), (ZERO, ZERO, ONE)))
    gravity = (Q(0.0, units.dim(L=1, T=-2)), Q(0.0, units.dim(L=1, T=-2)), Q(-9.80665, units.dim(L=1, T=-2)))
    add = staticmethod(qadd)
    sub = staticmethod(qsub)
    mul = staticmethod(qmul)
    neg = staticmethod(qneg)
    rot_apply = staticmethod(rot_apply)
    rot_axis = staticmethod(rot_axis)

    @staticmethod
    def compose_local(R: Rot, r: Rot) -> Rot:
        return rot_compose(r, R)  # R * r: apply the joint rotation in the current link frame

    @staticmethod
    def unit_axis(axis: str):
        return tuple(ONE if a == axis else ZERO for a in "xyz")

    @staticmethod
    def cross(a, b):
        return (qsub(qmul(a[1], b[2]), qmul(a[2], b[1])),
                qsub(qmul(a[2], b[0]), qmul(a[0], b[2])),
                qsub(qmul(a[0], b[1]), qmul(a[1], b[0])))

    @staticmethod
    def dot(a, b):
        return _sum([qmul(x, y) for x, y in zip(a, b)])


MECH_OPS = _MechOps()


def json_key(d) -> str:
    import json
    return json.dumps(d, sort_keys=True)


def value_key(v) -> object:
    """A comparable fingerprint of a value, used to decide whether it changed (daponte impact).

    Unlike the printed summary, it includes everything that defines the value, e.g. every
    joint offset and mass of a robot. Symbols are compared by qualified name, so values from
    two separately loaded programs can be compared.
    """
    if isinstance(v, Q):
        return ("Q", v.n, v.dim, v.kind, tuple(sorted(v.c.items())))
    if isinstance(v, (bool, str)):
        return v
    if hasattr(v, "daponte_key"):  # extension values (spec 14)
        return ("extension", type(v).__name__, v.daponte_key())
    if isinstance(v, list):
        return ("list", tuple(value_key(x) for x in v))
    if isinstance(v, tuple):
        return tuple(value_key(x) for x in v)
    if isinstance(v, RecordVal):
        return ("record", v.decl.qualified, tuple((k, value_key(x)) for k, x in v.fields.items()))
    if isinstance(v, EnumVal):
        return ("enum", v.decl.qualified, v.variant, tuple((k, value_key(x)) for k, x in v.fields))
    if isinstance(v, OptVal):
        return ("option", v.present, value_key(v.value) if v.present else None)
    if isinstance(v, ResVal):
        return ("result", v.ok, value_key(v.value))
    if isinstance(v, Vec3):
        return (v.geo, v.frame.qualified, value_key(v.xyz))
    if isinstance(v, Rot):
        return ("rot", value_key(v.m))
    from . import std_test as _st
    if isinstance(v, _st.TestVal):
        return ("test", v.status, v.message)
    from . import timing as _tm
    if isinstance(v, _tm.TimeVal):
        return ("time", v.clock.qualified, value_key(v.t))  # type: ignore[attr-defined]
    if isinstance(v, _tm.ClockMapVal):
        return ("clockmap", v.src.qualified, v.dst.qualified, value_key(v.offset), value_key(v.drift))  # type: ignore[attr-defined]
    if isinstance(v, _tm.MeasVal):
        return ("measurement", value_key(v.value), value_key(v.at), v.sensor, v.calibration,
                value_key(v.sigma) if v.sigma is not None else None, value_key(v.bound) if v.bound is not None else None)
    from . import spatial as _sp
    if isinstance(v, _sp.QuatVal):
        return ("quat", value_key((v.w, v.x, v.y, v.z)))
    if isinstance(v, _sp.SpatialVal):
        return ("spatial", v.kind, v.frame.qualified, value_key(v.angular), value_key(v.linear),  # type: ignore[attr-defined]
                value_key(v.about))
    if isinstance(v, Xform):
        return ("xform", v.src.qualified, v.dst.qualified, value_key(v.r), value_key(v.t))
    if isinstance(v, PartVal):
        # volume and size to 12 significant digits: the last bits differ between Open CASCADE versions and
        # processors on spline faces, and a part's revision must not change with them
        return ("part", format(v.volume_m3(), ".12g"), tuple(format(round(s, 6), ".12g") for s in v.bbox_mm()),
                tuple((n, value_key(f)) for n, f in v.features.items()))
    from .std_cad import ViewVal
    if isinstance(v, ViewVal):
        return ("view", v.view, v.rev)
    from . import std_component as _cmp
    if isinstance(v, _cmp.ComponentVal):
        return ("component", v.name, v.revision, tuple((k, value_key(x)) for k, x in v.views.items()),
                tuple(p.name for p in v.params), tuple(v.labels))
    if isinstance(v, _cmp.MechViewVal):
        return ("mechview", value_key(v.props), v.source)
    if isinstance(v, _cmp.ParamVal):
        return ("param", v.name, value_key(v.value))
    from . import std_navigate as _nav
    if isinstance(v, _nav.MapVal):
        return ("map", v.revision, v.resolution, v.nx, v.ny, tuple(sorted(v.occupied)))
    if isinstance(v, _nav.RouteVal):
        return ("route", tuple(v.waypoints), v.map_revision)
    if isinstance(v, _nav.DriveVal):
        return ("drive", v.time, v.final_error)
    if isinstance(v, (_nav.BaseVal, _nav.BoxVal)):
        return (type(v).__name__, tuple(vars(v).items()))
    from . import std_visualize as _viz
    if isinstance(v, _viz.PlotVal):
        return ("plot", v.title, v.unit, tuple((s.label, s.kind, tuple(s.times), tuple(s.values)) for s in v.series))
    if isinstance(v, _viz.SeriesVal):
        return ("series", v.label, v.kind, tuple(v.times), tuple(v.values))
    from . import runlog as _rl
    if isinstance(v, _rl.RunLog):
        return ("runlog", json_key(v.header), tuple((n, tuple(s.times), tuple(map(str, s.values)), tuple(s.missing),
                                                     s.lost) for n, s in sorted(v.streams.items())))
    from . import std_estimate as _est
    if isinstance(v, _est.EstimateVal):
        return ("estimate", v.model, tuple(v.sensors), v.q, tuple((t, tuple(x)) for t, x, _ in v.history))
    if isinstance(v, _est.LinearModelVal):
        return ("linearmodel", tuple(v.states), tuple(map(tuple, v.F)), tuple(map(tuple, v.H)))
    from . import std_vision as _vis
    if isinstance(v, _vis.CameraVal):
        return ("camera", v.name, v.width, v.height, v.fx, v.fy, v.cx, v.cy, v.k1, v.k2)
    if isinstance(v, _vis.MarkerVal):
        return ("marker", v.position, v.normal, v.reprojection, v.score, v.meaning)
    from . import std_sensor as _sn
    if isinstance(v, _sn.SensorVal):
        return ("sensor", v.name, value_key(v.lo), value_key(v.hi), v.rate, v.latency, v.calibration)
    if isinstance(v, _sn.StreamVal):
        return ("stream", v.sensor.name, tuple(v.times), tuple(v.values))
    from . import std_pcb as _pcb
    if isinstance(v, _pcb.SnapshotVal):
        return ("snapshot", v.revision, v.currency)
    if isinstance(v, _pcb.ViewVal):
        return ("boardview", v.revision, v.snapshot_revision, tuple(sorted((k, p["net"]) for k, p in v.ports.items())))
    if isinstance(v, _pcb.PortVal):
        return ("boardport", v.name, v.component, tuple(v.pads))
    if isinstance(v, _pcb.BindingVal):
        return ("binding", v.port, v.mcu, v.pad, v.signal, v.net, v.view_revision)
    from . import std_electrical as _el2
    if isinstance(v, _el2.BudgetVal):
        return ("budget", v.source, tuple(v.rows), v.capacity_ah, v.usable)
    if isinstance(v, _el2.PhaseVal):
        return ("phase", v.name, v.duration, tuple(p.name for p in v.active), v.others)
    from . import std_cnc as _cnc2
    if isinstance(v, _cnc2.Program):
        return ("cncprogram", v.body, v.sheet_body, v.minutes, v.count)
    from . import std_laser as _lz
    if isinstance(v, _lz.LaserJobVal):
        return ("laserjob", v.report, tuple((lb, tuple(tuple(p) for p in paths)) for lb, paths, _ in v.placed))
    if isinstance(v, (_lz.CutterVal, _lz.SheetVal)):
        return (type(v).__name__, tuple(vars(v).items()))
    from . import std_print3d as _p3
    if isinstance(v, _p3.PrintJobVal):
        return ("printjob", value_key(v.part), v.printer.name, v.printer.bed, v.printer.nozzle,
                tuple(vars(v.settings).items()), v.max_overhang_deg)
    if isinstance(v, _p3.PrintBuildVal):
        return ("printbuild", value_key(v.part), v.sheet, v.hours)
    if isinstance(v, (_p3.PrinterVal, _p3.SettingsVal)):
        return (type(v).__name__, tuple(vars(v).items()))
    from . import std_measure as _meas
    if isinstance(v, _meas.CalibrationVal):
        return ("calibration", tuple(v.names), tuple(value_key(o) for o in v.offsets), v.rms)
    from . import std_scenario as _scn
    if isinstance(v, _scn.DistVal):
        return ("dist", v.kind, value_key(v.a), value_key(v.b))
    if isinstance(v, _scn.SweepVal):
        return ("sweep", tuple(v.errors), v.record)
    from . import std_sim as _sim
    if isinstance(v, _sim.SimRunVal):
        return ("simrun", v.duration, v.tracking_error, v.final_error, tuple(v.max_effort), v.contact)
    from . import std_task as _task
    if isinstance(v, _task.TaskRunVal):
        return ("taskrun", v.log)
    if isinstance(v, _task.StepVal):
        return ("taskstep", v.name, v.duration, v.timeout, v.retries,
                v.on_fail.name if isinstance(v.on_fail, _task.StepVal) else v.on_fail)
    if isinstance(v, _task.TaskVal):
        return ("task", v.name, tuple(value_key(s) for s in v.steps))
    from . import std_mechanics as _mech
    if isinstance(v, _mech.WorkspaceVal):
        return ("workspace", value_key(v.max_reach), value_key(v.worst_deviation), v.coverage)
    if isinstance(v, _mech.LinkVal):
        return ("link", value_key(v.props), tuple(value_key(c) for c in v.to_next or ()))
    from . import std_material as _mat
    if isinstance(v, _mat.InertiaVal):
        return ("inertia", tuple(value_key(x) for row in v.m for x in row))
    if isinstance(v, _mat.MassPropsVal):
        return ("massprops", value_key(v.mass), tuple(value_key(c) for c in v.com), value_key(v.inertia))
    if isinstance(v, _mat.MaterialVal):
        return ("material", v.name, value_key(v.density), value_key(v.stiffness) if v.stiffness else None,
                value_key(v.strength) if v.strength else None)
    from . import std_assembly as _asm
    if isinstance(v, _asm.InstanceVal):
        return ("instance", v.id, value_key(v.placed))
    if isinstance(v, _asm.AssemblyVal):
        return ("assembly", tuple(value_key(i) for i in v.instances))
    if isinstance(v, SketchVal):
        return ("sketch", v.kind, value_key(v.x), value_key(v.y), value_key(v.width), value_key(v.height), v.xmin_mm)
    if isinstance(v, FeatureVal):
        return ("feature", v.name, v.kind, value_key(v.x), value_key(v.y),
                *(value_key(d) if d is not None else None for d in (v.diameter, v.width, v.length, v.depth)))
    if isinstance(v, JointVal):
        return ("joint", v.name, v.axis, value_key(v.offset), value_key(v.lower), value_key(v.upper),
                value_key(v.mass), value_key(v.com))
    if isinstance(v, RobotVal):
        return ("robot", v.base.qualified, tuple(value_key(j) for j in v.joints), value_key(v.tool))
    from . import std_motion as _mo
    if isinstance(v, _mo.ZoneVal):
        return ("zone", v.frame.qualified, v.center, v.half)
    if isinstance(v, _mo.TrajVal):
        return ("traj", value_key(v.robot), tuple(v.start), tuple(v.goal), v.duration)
    if isinstance(v, Symbol):
        return ("symbol", v.qualified)
    return repr(v)
