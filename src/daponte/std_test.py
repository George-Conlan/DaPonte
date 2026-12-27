"""std.test / std.analysis: assertions with three outcomes (spec 9.5, 6.8).

Inside an `@test` module, each test is a constant built with one of these:

    t.expect(condition, "why it matters")
    t.near(actual, expected, within: 0.5 mm)
    t.at_most(value, limit)            t.at_least(value, limit)
    t.margin(required: torque_needed, available: servo_stall, at_least: 1.5)
    t.pending("what to measure, and how")   // a bench test not run yet: unknown, never a pass

Every result is pass, fail or unknown, and unknown is never a pass. A toleranced value has no single
answer, so a check on one must name its method (spec 6.8: "worst_case_linear", "rss" or "interval")
and compares the whole band: entirely inside the limit passes, entirely outside fails, a band
straddling the limit is unknown. `daponte test` runs the tests; a test whose evaluation is
inconclusive (a solver that could not decide, a budget that ran out) is unknown, not failed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

METHODS = ("worst_case_linear", "rss", "interval")
QUANTITY_FNS = {"near": ("actual", "expected", "within"), "at_most": ("value", "limit"),
                "at_least": ("value", "limit"), "margin": ("required", "available")}

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "expect": (("condition", "bool", True), ("why", "text", True)),
    "pending": (("why", "text", True),),
    "near": (("actual", "quantity", True), ("expected", "quantity", True), ("within", "quantity", True),
             ("method", "text", False)),
    "at_most": (("value", "quantity", True), ("limit", "quantity", True), ("method", "text", False)),
    "at_least": (("value", "quantity", True), ("limit", "quantity", True), ("method", "text", False)),
    "margin": (("required", "quantity", True), ("available", "quantity", True), ("at_least", "scalar", True),
               ("method", "text", False)),
}


@dataclass
class TestVal:
    status: str  # "pass" | "fail" | "unknown"
    message: str

    __test__ = False  # not a unittest class


class Unknown(Exception):
    pass


def band(q, method: str | None) -> tuple[float, float]:
    """The range a value may take under a tolerance method (a single point without a tolerance)."""
    from . import tolerance as tol

    if not q.c:
        return (q.n, q.n)
    r = tol.analyze(q.n, q.c)
    if method == "worst_case_linear":
        return (q.n + r.wc_lower, q.n + r.wc_upper)
    if method == "rss":
        mid = q.n + r.rss_center_shift
        return (mid - r.rss_half, mid + r.rss_half)
    if q.iv is None:
        raise Unknown("no interval enclosure exists for this value (an operation on the way has no interval rule)")
    return q.iv


def _show(x: float, like) -> str:
    from .evaluator import Q, fmt_quantity
    return fmt_quantity(Q(x, like.dim, like.kind, like.unit))


def _like(q, other):
    """q shown in other's unit when it has none of its own: a limit worked out reads in the value's unit."""
    from .evaluator import Q

    if q.unit is None and other.unit is not None and other.unit.dim == q.dim and other.unit.offset == 0.0:
        return Q(q.n, q.dim, q.kind, other.unit)
    return q


def judge(fn: str, a: dict) -> TestVal:
    method = a.get("method")
    try:
        if fn == "expect":
            # why says what the check guards against: written when it fails, not when it passes
            return TestVal("pass", "") if a["condition"] else TestVal("fail", a["why"])
        if fn == "pending":
            return TestVal("unknown", "not measured yet: " + a["why"])
        if fn in ("at_most", "at_least"):
            v, lim = a["value"], _like(a["limit"], a["value"])
            lo, hi = band(v, method)
            ok_all = hi <= lim.n if fn == "at_most" else lo >= lim.n
            bad_all = lo > lim.n if fn == "at_most" else hi < lim.n
            word = "at most" if fn == "at_most" else "at least"
            shown = _show(v.n, v) if lo == hi else f"{_show(lo, v)} to {_show(hi, v)} ({method})"
            if ok_all:
                return TestVal("pass", f"{shown} is {word} {_show(lim.n, lim)}")
            if bad_all:
                return TestVal("fail", f"{shown} is not {word} {_show(lim.n, lim)}")
            return TestVal("unknown", f"{shown} straddles the limit {_show(lim.n, lim)}")
        if fn == "near":
            act = a["actual"]
            exp, w = _like(a["expected"], act), _like(a["within"], act)
            lo, hi = band(act, method)
            shown = _show(act.n, act) if lo == hi else f"{_show(lo, act)} to {_show(hi, act)} ({method})"
            target = f"{_show(exp.n, exp)} ± {_show(w.n, w)}"
            if lo >= exp.n - w.n and hi <= exp.n + w.n:
                return TestVal("pass", f"{shown} is within {target}")
            if hi < exp.n - w.n or lo > exp.n + w.n:
                off = min(abs(lo - exp.n), abs(hi - exp.n))
                return TestVal("fail", f"{shown} is {_show(off, act)} from {_show(exp.n, exp)}; allowed {_show(w.n, w)}")
            return TestVal("unknown", f"{shown} is partly outside {target}")
        # margin: available / required, by std.analysis convention
        req, avail, need = a["required"], a["available"], a["at_least"].n
        rlo, rhi = band(req, method)
        alo, ahi = band(avail, method)
        if rlo <= 0:
            raise Unknown("the required amount can be zero or negative, so a margin ratio has no meaning")
        worst, best = alo / rhi, ahi / rlo
        shown = f"margin {worst:.3g}" if math.isclose(worst, best) else f"margin {worst:.3g} to {best:.3g} ({method})"
        if worst >= need:
            return TestVal("pass", f"{shown} (needs at least {need:g})")
        if best < need:
            return TestVal("fail", f"{shown} (needs at least {need:g})")
        return TestVal("unknown", f"{shown} straddles the required {need:g}")
    except Unknown as why:
        return TestVal("unknown", str(why))


# ------------------------------------------------------------------ checker and evaluator hooks

from . import typesys as T, units  # noqa: E402
from .syntax import TextLit  # noqa: E402


def other_kind(a, b) -> bool:
    """Whether two quantities of one dimension measure different things: a torque and an energy, a frequency and an
    angular velocity, a temperature and a difference of temperatures."""
    if a.dim == units.dim(Th=1):
        return (a.kind == units.TEMP_DIFF) != (b.kind == units.TEMP_DIFF)
    return bool(a.kind and b.kind and a.kind != b.kind)


def ret_type(ck, fn: str, bound: dict, e):
    if fn in ("expect", "pending"):
        return T.OpaqueType("TestResult")
    names = QUANTITY_FNS[fn]
    first_arg, first = bound[names[0]]
    for n in names[1:]:
        arg, t = bound[n]
        if t.dim != first.dim:  # type: ignore[attr-defined]
            ck.diags.error("TYPE_UNIT_MISMATCH", f"{fn}(): '{n}' is {t.with_tol(False)} but '{names[0]}' is "  # type: ignore[attr-defined]
                           f"{first.with_tol(False)}", arg.span)  # type: ignore[attr-defined]
            return T.ERROR
        if n != "within" and other_kind(t, first):
            ck.diags.error("TYPE_KIND_MISMATCH", f"{fn}(): '{n}' is {t.with_tol(False)} but '{names[0]}' is "
                           f"{first.with_tol(False)}: the same units, but not the same thing", arg.span)
            return T.ERROR
    for n in ("expected", "within", "limit"):
        if n in bound and bound[n][1].tol:  # type: ignore[attr-defined]
            ck.diags.error("TOLERANCE_DROPPED", f"{fn}(): '{n}' is a single value, not a band", bound[n][0].span,
                           help="write nominal(x), upper(x) or lower(x)")
            return T.ERROR
    toleranced = [n for n in names if n in bound and bound[n][1].tol]  # type: ignore[attr-defined]
    if "method" in bound:
        m = bound["method"][0]
        if not (isinstance(m.value, TextLit) and m.value.value in METHODS):
            ck.diags.error("TEST_METHOD_INVALID", f"method is one of {', '.join(METHODS)}", m.span)
            return T.ERROR
    elif toleranced:
        ck.diags.error("TEST_METHOD_REQUIRED",
                       f"{fn}(): '{toleranced[0]}' has a tolerance, so this check has no single answer", e.span,
                       notes=["a claim about a toleranced value names its method (spec 6.8)"],
                       help='add method: "worst_case_linear" (or "rss", or "interval")')
        return T.ERROR
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    return judge(fn, ev._bind_std(SIGNATURES[fn], e, env, owner))
