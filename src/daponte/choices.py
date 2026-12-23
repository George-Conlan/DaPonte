"""`choose` resolution and the daponte.choices file (spec 9.11).

Elaborating a program never searches: a `choose` reads its recorded value from daponte.choices,
a committed JSON file beside daponte.toml (or beside the entry file). `daponte resolve` is the
separate, explicit job that searches and records:

- candidates: the listed options, or a grid over the range (`with (method: grid(step: 5 mm))`;
  without a method, 20 equal steps, recorded as a default)
- for each candidate the whole program is re-evaluated with the chosen constant set to it, then
  the objective and every constraint are evaluated. A constraint that fails to evaluate counts as
  not satisfied (it is recorded as unknown, with the reason).
- the best feasible candidate under the objective is recorded, with every candidate's outcome, the
  method and its settings, the budget, and a content hash of every input the choice depends on.
  The result is the best *evaluated* candidate: a grid says nothing about values between its points.

When an input's hash no longer matches, checking reports CHOICE_STALE naming the changed inputs.
`daponte resolve --keep-stale` keeps stale values under the exploratory policy (a warning instead).
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

FILE_NAME = "daponte.choices"
FORMAT_VERSION = 1
DEFAULT_GRID_STEPS = 20
DEFAULT_BUDGET = 1000


@dataclass
class ChoiceInfo:
    """One `choose`, as the checker found it."""

    sym: object  # the constant whose value is chosen
    expr: object  # the Choose node
    pseudo: object  # dependency owner for the objective and constraints
    type: object  # candidate type


@dataclass
class Outcome:
    name: str
    ok: bool
    lines: list[str] = field(default_factory=list)  # human-readable report
    diagnostic: object = None  # a Diagnostic for CHOICE_INFEASIBLE / CHOICE_BUDGET_EXCEEDED


# ------------------------------------------------------------------ file and input identity


def load(path: Path | None) -> dict:
    if path is None or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("choices", {})


def save(path: Path, choices: dict) -> None:
    text = json.dumps({"version": FORMAT_VERSION, "choices": choices}, indent=2, sort_keys=True,
                      ensure_ascii=False) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def _text_hash(node) -> str:
    span = node.span
    text = span.source.text[span.start:span.end]
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def inputs(ck, info: ChoiceInfo) -> dict[str, str]:
    """Content hash of every declaration the objective and constraints depend on (transitively),
    plus the `choose` itself. The chosen constant is excluded: it is the thing being chosen."""
    out = {"<choose>": _text_hash(info.expr)}
    seen: set = set()
    stack = list(ck.deps.get(info.pseudo, ()))
    while stack:
        s = stack.pop()
        if s is info.sym or s in seen:
            continue
        seen.add(s)
        out[s.qualified] = _text_hash(s.node)
        stack.extend(ck.deps.get(s, ()))
    return out


def changed_inputs(recorded: dict, current: dict) -> list[str]:
    names = set(recorded) | set(current)
    return sorted(n for n in names if recorded.get(n) != current.get(n))


# ------------------------------------------------------------------ resolution


def _setting(expr, name: str):
    return next((a for a in expr.settings if a.name == name), None)


def candidates(ev, info: ChoiceInfo):
    """[(candidate value, recorded value dict)] and the method description."""
    from .evaluator import Q, fmt_value

    e = info.expr
    if e.options is not None:
        out = []
        for i, o in enumerate(e.options):
            v = ev.eval(o, {}, info.pseudo)
            out.append((v, {"index": i, "display": fmt_value(v)}))
        return out, {"method": "list"}
    lo, hi = ev.eval(e.low, {}, info.pseudo), ev.eval(e.high, {}, info.pseudo)
    method = _setting(e, "method")
    kind = method.value.callee.ident if method is not None else "grid"  # type: ignore[union-attr]
    if kind == "random":
        import random as _random
        args = {a.name: a.value.value for a in method.value.args}  # type: ignore[union-attr]
        rng = _random.Random(args["seed"])
        xs = [lo.n, hi.n] + [rng.uniform(lo.n, hi.n) for _ in range(args["samples"])]
        xs = [float(f"{x:.12g}") for x in xs]
        out = [(Q(x, lo.dim, lo.kind, lo.unit), {"si": x, "display": fmt_value(Q(x, lo.dim, lo.kind, lo.unit))})
               for x in xs]
        return out, {"method": "random", "samples": args["samples"], "seed": args["seed"],
                     "note": "both ends plus seeded uniform samples"}
    if kind == "golden":
        tol = ev.eval(method.value.args[0].value, {}, info.pseudo)  # type: ignore[union-attr]
        return None, {"method": "golden", "tolerance": fmt_value(tol), "tolerance_si": tol.n, "lo": lo, "hi": hi}
    if method is not None:
        step = ev.eval(next(a.value for a in method.value.args if a.name == "step"), {}, info.pseudo)  # type: ignore[union-attr]
        settings = {"method": "grid", "step": fmt_value(step)}
    else:
        step = Q((hi.n - lo.n) / DEFAULT_GRID_STEPS, lo.dim, lo.kind, lo.unit)
        if isinstance(lo.n, int) and isinstance(hi.n, int):
            step = Q(max(1, (hi.n - lo.n) // DEFAULT_GRID_STEPS), lo.dim)
        settings = {"method": "grid", "step": fmt_value(step) + f" (default: {DEFAULT_GRID_STEPS} steps)"}
    n = int(math.floor((hi.n - lo.n) / step.n + 1e-9)) + 1
    vals = [lo.n + k * step.n for k in range(n)]  # stays exact for Int ranges with an Int step
    # 0.15 + 2 * 0.01 is 0.16999999999999998 in binary; candidates should be the values a person writes
    vals = [x if isinstance(x, int) else float(f"{x:.12g}") for x in vals]
    if vals and vals[-1] < hi.n - 1e-12 * max(1.0, abs(hi.n)):
        vals.append(hi.n)  # always try the upper bound too
    out = []
    for x in vals:
        q = Q(x, lo.dim, lo.kind, lo.unit)
        out.append((q, {"si": x, "display": fmt_value(q)}))
    return out, settings


def resolve(result, only_stale: bool = True, keep_stale: bool = False,
            fallback: dict | None = None) -> tuple[dict, list[Outcome]]:
    """Resolve the program's `choose` expressions. Returns (new choices dict, outcomes).

    fallback (`daponte impact --to`: the picks recorded before the change): a choice with no feasible candidate keeps
    its fallback pick for the choices after it, so they are searched as if it stayed, rather than all failing with it."""
    from .diagnostics import Diagnostic, Severity, DaPonteError
    from .evaluator import DependencyFailed, Evaluator, Q, fmt_value

    ck = result.checker
    recorded = dict(ck.choices_data)
    outcomes: list[Outcome] = []
    fixed: dict = {}  # id(Choose) -> value for choices already settled in this run
    for info in ck.chooses:
        name = info.sym.qualified
        current = inputs(ck, info)
        rec = recorded.get(name)
        stale = rec is not None and bool(changed_inputs(rec.get("inputs", {}), current))
        if rec is not None and (not stale or keep_stale) and only_stale:
            if stale and keep_stale:
                rec["exploratory"] = True
                outcomes.append(Outcome(name, True, [f"{name}: kept stale value {rec['value']['display']} under the "
                                                     "exploratory policy"]))
            fixed[id(info.expr)] = _value_of(ck, info, rec, Evaluator)
            continue
        e = info.expr
        budget_arg = _setting(e, "budget")
        default_budget = ck.limits.get("choose_budget", DEFAULT_BUDGET)
        budget = int(budget_arg.value.value) if budget_arg is not None else default_budget  # type: ignore[attr-defined]
        ev0 = Evaluator(ck)
        ev0.choice_override = dict(fixed)
        cands, settings = candidates(ev0, info)
        if cands is None:  # golden-section search: candidates are chosen as it goes
            rows = _golden(ck, fixed, e, info, settings, budget)
            settings = {k: v for k, v in settings.items() if k not in ("lo", "hi", "tolerance_si")}
            settings["note"] = ("assumes one minimum in the range (unimodal); with several, it finds one of them, "
                                "and infeasible candidates count as worse than any feasible one")
            cands = []
        if len(cands) > budget:
            d = Diagnostic("CHOICE_BUDGET_EXCEEDED", Severity.ERROR,
                           f"this choose has {len(cands)} candidates but a budget of {budget}", e.span,
                           help="use a larger grid step, or raise the budget: with (budget: 5000)")
            outcomes.append(Outcome(name, False, [d.render()], d))
            continue
        if settings["method"] != "golden":
            rows = [(value, shown, _evaluate(ck, fixed, e, info, value, shown)) for value, shown in cands]
        feasible = [(v, s, r) for v, s, r in rows if r["feasible"]]
        texts = [_span_text(c) for c in e.constraints]
        if not feasible:
            closest = sorted(rows, key=lambda t: (sum(1 for c in t[2]["constraints"] if c is not True),
                                                  t[2]["miss"], _score(e, t[2])))[:3]
            notes = []
            for _, s, r in closest:
                failed = [texts[i] + (f" ({c})" if c is not False else
                                      f" (off by {r['off_by'][i]})" if i in r["off_by"] else "")
                          for i, c in enumerate(r["constraints"]) if c is not True]
                shown_as = _span_text(e.options[s["index"]]) if e.options is not None and "index" in s else s["display"]
                notes.append(f"{shown_as}: fails " + "; ".join(failed or [r.get("objective_error", "")]))
            d = Diagnostic("CHOICE_INFEASIBLE", Severity.ERROR,
                           f"no candidate of {name} meets every constraint ({len(rows)} evaluated)", e.span,
                           notes=["closest candidates:"] + notes,
                           help="widen the range, change the constraints, or use a finer grid")
            outcomes.append(Outcome(name, False, [d.render()], d))
            if fallback and name in fallback:
                fixed[id(e)] = _value_of(ck, info, fallback[name], Evaluator)
            continue
        if e.objective is not None:
            best = min(feasible, key=lambda t: _score(e, t[2]))
        else:
            best = feasible[0]
        value, shown, row = best
        entry = {
            "value": shown,
            "direction": e.direction,
            "objective": _span_text(e.objective) if e.objective is not None else None,
            "constraints": texts,
            "settings": settings,
            "budget": budget,
            "seed": settings.get("seed"),  # None for grid, list and golden, which are deterministic
            "candidates": [r for _, _, r in rows],
            "inputs": current,
        }
        recorded[name] = entry
        fixed[id(e)] = value
        best_obj = f"; {e.direction} {entry['objective']} = {row['objective_display']}" if e.objective is not None else ""
        outcomes.append(Outcome(name, True, [
            f"{name} = {shown['display']}  ({settings['method']}, {len(rows)} candidates, {len(feasible)} feasible"
            f"{best_obj})",
            {"grid": "  the best evaluated candidate; a grid does not establish an optimum between its points",
             "random": "  the best of the sampled candidates; sampling does not establish an optimum",
             "golden": "  a local optimum to within the tolerance, assuming one minimum in the range",
             }.get(settings["method"], "  the best of the listed candidates")]))
    return recorded, outcomes


def _evaluate(ck, fixed: dict, e, info, value, shown) -> dict:
    """Evaluate one candidate: its objective and each constraint (an evaluation failure is 'unknown')."""
    from .diagnostics import DaPonteError
    from .evaluator import DependencyFailed, Evaluator, fmt_value

    ev = Evaluator(ck)
    ev.choice_override = dict(fixed)
    ev.choice_override[id(e)] = value
    row = {"value": shown["display"], "constraints": [], "feasible": True}
    if e.objective is not None:
        try:
            obj = ev.eval(e.objective, {}, info.pseudo)
            row["objective"] = obj.n  # type: ignore[union-attr]
            row["objective_display"] = fmt_value(obj)
        except (DaPonteError, DependencyFailed) as err:
            row["objective"] = None
            row["objective_error"] = _reason(err, ev)
            row["feasible"] = False
    row["miss"] = 0.0
    row["off_by"] = {}
    for i, c in enumerate(e.constraints):
        try:
            ok = bool(ev.eval(c, {}, info.pseudo))
            row["constraints"].append(ok)
            if not ok:
                gap = _shortfall(ev, c, info)
                if gap is not None:
                    row["miss"] += gap[0]
                    row["off_by"][i] = gap[1]
        except (DaPonteError, DependencyFailed) as err:
            row["constraints"].append(f"unknown: {_reason(err, ev)}")
            row["miss"] += 1.0
            ok = False
        row["feasible"] = row["feasible"] and ok
    return row


def _golden(ck, fixed, e, info, settings, budget: int) -> list:
    """Golden-section search on [lo, hi] down to the tolerance; every evaluated point is kept as evidence."""
    from .evaluator import Q, fmt_value

    lo, hi = settings["lo"], settings["hi"]
    tol = settings["tolerance_si"]
    seen: dict = {}
    rows = []

    def f(x: float) -> float:
        x = float(f"{x:.12g}")
        if x not in seen:
            if len(rows) >= budget:
                raise _BudgetOut()
            q = Q(x, lo.dim, lo.kind, lo.unit)
            row = _evaluate(ck, fixed, e, info, q, {"display": fmt_value(q)})
            rows.append((q, {"si": x, "display": fmt_value(q)}, row))
            seen[x] = _score(e, row) if row["feasible"] else math.inf
        return seen[x]

    g = (math.sqrt(5) - 1) / 2
    a, b = lo.n, hi.n
    try:
        f(a)
        f(b)
        c, d = b - g * (b - a), a + g * (b - a)
        while b - a > tol:
            if f(c) <= f(d):
                b, d = d, c
                c = b - g * (b - a)
            else:
                a, c = c, d
                d = a + g * (b - a)
        f((a + b) / 2)
    except _BudgetOut:
        pass
    return rows


class _BudgetOut(Exception):
    pass


def _shortfall(ev, c, info) -> tuple[float, str] | None:
    """How far a failed comparison constraint misses: (relative miss for ranking, readable amount)."""
    from .evaluator import Q, fmt_value
    from .syntax import Binary

    if not (isinstance(c, Binary) and c.op in ("<", "<=", ">", ">=")):
        return None
    try:
        a, b = ev.eval(c.left, {}, info.pseudo), ev.eval(c.right, {}, info.pseudo)
    except Exception:  # noqa: BLE001 - already evaluated once; ranking is best effort
        return None
    if not (isinstance(a, Q) and isinstance(b, Q)):
        return None
    d = abs(a.n - b.n)
    return d / max(abs(a.n), abs(b.n), 1e-12), fmt_value(Q(d, a.dim, a.kind, a.unit or b.unit))


def _score(e, row) -> float:
    o = row.get("objective")
    if o is None:
        return math.inf
    return -o if e.direction == "maximizing" else o


def _reason(err, ev) -> str:
    from .diagnostics import DaPonteError
    if isinstance(err, DaPonteError):
        return f"{err.diagnostic.code}: {err.diagnostic.message}"
    d = ev.failed.get(err.sym)
    return f"{d.code}: {d.message}" if d is not None else f"{err.sym.qualified} failed"


def _span_text(node) -> str:
    span = node.span
    text = " ".join(span.source.text[span.start:span.end].split())
    # A parenthesised first or last operand is spanned without its outer parenthesis: put it back.
    opens, closes = text.count("("), text.count(")")
    return "(" * max(0, closes - opens) + text + ")" * max(0, opens - closes)


def _value_of(ck, info: ChoiceInfo, rec: dict, Evaluator):
    """The recorded value of a choice, as a runtime value."""
    from .evaluator import Q

    e = info.expr
    v = rec["value"]
    ev = Evaluator(ck)
    if e.options is not None:
        return ev.eval(e.options[v["index"]], {}, info.pseudo)
    lo = ev.eval(e.low, {}, info.pseudo)
    si = v["si"]
    return Q(si if isinstance(si, int) else float(si), lo.dim, lo.kind, lo.unit)
