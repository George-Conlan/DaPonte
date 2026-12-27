"""`daponte impact`: what does a change affect? (spec Section 16.6, M1-scale slice).

At this milestone the dependency graph covers constants and pure functions.
Bool-valued constants stand in for checks: a Bool that flips from true to
false is reported as newly failing.
"""

from __future__ import annotations

from dataclasses import dataclass

from .checker import Checker, Symbol, check
from .diagnostics import Diagnostic, Severity, DaPonteError
from .driver import CheckResult, EvalResult, evaluate
from .evaluator import Q, RecordVal, fmt_value, value_key
from .loader import Program, load_program
from .parser import parse_expression
from .source import SourceFile
from .syntax import Const, Module


def find_symbol(checker: Checker, name: str) -> Symbol | None:
    consts = [s for s in checker.symbols if s.kind in ("const", "fn")]
    exact = [s for s in consts if s.qualified == name]
    if exact:
        return exact[0]
    by_name = [s for s in consts if s.name == name]
    return by_name[0] if len(by_name) == 1 else None


def _reverse(checker: Checker) -> dict[Symbol, set[Symbol]]:
    """used -> its users. A `choose` depends on everything its objective and constraints use (spec 9.11): those
    edges belong to a pseudo-symbol, which stands here for the chosen constant."""
    chosen = {info.pseudo: info.sym for info in getattr(checker, "chooses", ())}
    reverse: dict[Symbol, set[Symbol]] = {}
    for user, used in checker.deps.items():
        for u in used:
            reverse.setdefault(u, set()).add(chosen.get(user, user))
    return reverse


def dependents(checker: Checker, target: Symbol) -> list[Symbol]:
    """Every constant/function that transitively depends on target."""
    reverse = _reverse(checker)
    out: list[Symbol] = []
    seen = {target}
    frontier = [target]
    while frontier:
        cur = frontier.pop()
        for user in reverse.get(cur, ()):
            if user not in seen:
                seen.add(user)
                out.append(user)
                frontier.append(user)
    order = {s: i for i, s in enumerate(checker.symbols)}
    return sorted(out, key=lambda s: order.get(s, 0))


@dataclass
class ImpactReport:
    target: Symbol
    affected: list[Symbol]
    unaffected: list[Symbol]
    before: dict[str, str]
    after: dict[str, str] | None
    checks: dict[str, list[str]]
    after_result: EvalResult | None
    changed: set[str] | None = None  # qualified names whose value actually changed
    now_fail: dict[str, object] | None = None  # name -> Diagnostic that now fails
    not_run: list[str] | None = None  # not evaluated because a dependency failed
    choices: dict[str, tuple] | None = None  # `choose` re-searched for --to: name -> (old, new or None, Diagnostic)
    fields: dict[str, list[tuple[str, str, str]]] | None = None  # a changed record: (field path, before, after)


def _find_const_node(program: Program, target: Symbol) -> Const | None:
    """The freshly parsed Const that occupies the same place in the same file as target."""
    old: Const = target.node  # type: ignore[assignment]
    want = (old.name_span.source.name, old.name_span.start)

    def walk(m: Module):
        for d in m.decls:
            if isinstance(d, Module):
                yield from walk(d)
            elif isinstance(d, Const):
                yield d

    for unit in program.units:
        for c in walk(unit.module):
            if (c.name_span.source.name, c.name_span.start) == want:
                return c
    return None


def _values(ev: EvalResult) -> dict[str, object]:
    return {s.qualified: v for s, v in ev.values}


def _some_values(ck: Checker, wanted: list[Symbol]) -> dict[str, object]:
    """The values of the constants wanted (and nothing they do not need), by qualified name."""
    from .evaluator import Evaluator

    ev = Evaluator(ck)
    out: dict[str, object] = {}
    try:
        for s in wanted:
            if s.kind == "const":
                out[s.qualified] = ev.const(s)
    except DaPonteError:
        raise ValueError("the unchanged program does not evaluate; run `daponte eval` first") from None
    return out


def impact(result: CheckResult, name: str, to: str | None, target_only: bool = False) -> ImpactReport:
    """What a change to `name` affects. With no new value nothing needs the whole program evaluated: only the
    constant itself is worked out (`target_only`, for the text report) or it and what depends on it (the JSON
    report gives each one's value), so a design with slow checks elsewhere still answers at once."""
    if not result.ok or result.checker is None:
        raise ValueError("fix check errors before running impact analysis")
    ck = result.checker
    target = find_symbol(ck, name)
    if target is None:
        raise DaPonteError(Diagnostic("NAME_UNDEFINED", Severity.ERROR,
                                    f"no constant or function named '{name}' (use a qualified name like parts.length)"))
    affected = dependents(ck, target)
    affected_set = set(affected) | {target}
    unaffected = [s for s in ck.symbols if s.kind == "const" and s not in affected_set]

    if to is None:
        before_vals = _some_values(ck, [target] if target_only else [target] + affected)
    else:
        before_eval = evaluate(result)
        if not before_eval.ok:
            raise ValueError("the unchanged program does not evaluate; run `daponte eval` first")
        before_vals = _values(before_eval)
    before = {k: fmt_value(v) for k, v in before_vals.items()}  # type: ignore[arg-type]

    after = None
    checks: dict[str, list[str]] = {}
    after_eval = None
    changed: set[str] | None = None
    now_fail = None
    not_run = None
    fields: dict[str, list[tuple[str, str, str]]] = {}
    choice_changes: dict[str, tuple] = {}  # name -> (old pick, new pick or None, Diagnostic or None)
    if to is not None:
        if target.kind != "const":
            raise ValueError("--to can only replace a constant's value")
        replacement = parse_expression(SourceFile("<--to>", to))
        # Reload the whole program (all files) with fresh AST nodes, then swap in the new value.
        def swapped() -> Program:
            program = load_program(result.entry_path, result.source.text, result.source.name)
            node = _find_const_node(program, target)
            assert node is not None, target.qualified
            node.value = replacement
            return program

        # A `choose` the change reaches is re-searched in memory, as `daponte resolve` would after the edit: keeping
        # its recorded pick would hide a pick that no longer meets its constraints. daponte.choices is not written.
        data = dict(ck.choices_data)
        reached = [i.sym.qualified for i in ck.chooses if i.sym in affected_set and i.sym is not target]
        if reached:
            from types import SimpleNamespace

            from . import choices as ch

            trial = check(swapped(), resolving=True, choices_data={k: v for k, v in data.items() if k not in reached})
            if not trial.diags.has_errors:
                data, outcomes = ch.resolve(SimpleNamespace(checker=trial), fallback=ck.choices_data)
                infos = {i.sym.qualified: i for i in ck.chooses}
                for o in outcomes:
                    if o.name not in reached:
                        continue
                    old, new = ck.choices_data.get(o.name), data.get(o.name) if o.ok else None
                    choice_changes[o.name] = (_pick(infos[o.name], old), _pick(infos[o.name], new),
                                              None if o.ok else o.diagnostic)
                    if not o.ok and old is not None:
                        data[o.name] = old  # evaluate the rest with the old pick, reported as no longer feasible
        program = swapped()
        checker = check(program, choices_data=data)  # the recorded `choose` picks, re-searched where reached
        assert program.entry is not None
        after_check = CheckResult(program.entry.source, program.entry.module, checker, checker.diags,
                                  program, result.entry_path)
        now_fail = None
        not_run = None
        if after_check.ok:
            from .evaluator import Evaluator

            ev = Evaluator(checker)
            vals, failures = ev.all_consts_tolerant()
            after_eval = EvalResult(after_check, ev, vals)
            now_fail = {s.qualified: d for s, d in failures.items() if d is not None}
            not_run = [s.qualified for s, d in failures.items() if d is None]
        else:
            after_eval = evaluate(after_check)
        if after_eval.evaluator is not None:
            after_vals = _values(after_eval)
            after = {k: fmt_value(v) for k, v in after_vals.items()}  # type: ignore[arg-type]
            changed = {k for k, bv in before_vals.items()
                       if k in after_vals and value_key(bv) != value_key(after_vals[k])}
            fields = {k: f for k in changed if (f := field_changes(before_vals[k], after_vals[k]))}
            for k, bv in before_vals.items():
                av = after_vals.get(k)
                if isinstance(bv, bool) and (now_fail and k in now_fail or not_run and k in not_run):
                    checks.setdefault("unknown", []).append(k)
                    continue
                if isinstance(bv, bool) and isinstance(av, bool):
                    label = {
                        (True, False): "newly failing", (False, True): "newly passing",
                        (True, True): "still passing", (False, False): "still failing",
                    }[(bv, av)]
                    checks.setdefault(label, []).append(k)
    return ImpactReport(target, affected, unaffected, before, after, checks, after_eval, changed,
                        now_fail if to is not None else None, not_run if to is not None else None, choice_changes,
                        fields)


def field_changes(before, after, path: str = "") -> list[tuple[str, str, str]] | None:
    """The fields that differ between two values of one record type, nested records followed (`report.area`),
    as (field path, before, after); None when the values are not both records of the same type."""
    if not (isinstance(before, RecordVal) and isinstance(after, RecordVal)
            and before.decl.qualified == after.decl.qualified and list(before.fields) == list(after.fields)):
        return None
    out: list[tuple[str, str, str]] = []
    for k, b in before.fields.items():
        a = after.fields[k]
        if value_key(a) == value_key(b):
            continue
        inner = field_changes(b, a, path + k + ".")
        out += inner if inner else [(path + k, fmt_value(b), fmt_value(a))]
    return out


def _pick(info, rec: dict | None) -> str | None:
    """A recorded pick as the author wrote it: the option's source text, else the value's display."""
    if rec is None:
        return None
    v = rec["value"]
    if info.expr.options is not None and "index" in v:
        from .choices import _span_text

        return _span_text(info.expr.options[v["index"]])
    return v.get("display")


def render(report: ImpactReport, to: str | None) -> str:
    t = report.target
    out = []
    head = f"{t.qualified}: {report.before.get(t.qualified, '<fn>')}"
    if to is not None and report.after is not None:
        head += f" → {report.after.get(t.qualified)}"
    loc = t.node.name_span.location()  # type: ignore[attr-defined]
    out.append(f"{head}   ({loc})")
    out.append("")
    label = "changed" if report.after is not None else "depends on it"
    if report.after is not None:
        assert report.changed is not None
        failing = report.now_fail or {}
        blocked = set(report.not_run or [])
        changed = [s for s in report.affected if s.kind == "const" and s.qualified in report.changed]
        same = [s for s in report.affected if s.kind == "const" and s not in changed
                and s.qualified not in failing and s.qualified not in blocked]
        if report.choices:
            out.append(f"choices re-searched for the new value ({len(report.choices)}; daponte.choices not written)")
            for name, (old, new, d) in report.choices.items():
                if d is not None:
                    out.append(f"  {name:<28} {old} no longer feasible: {d.message}")  # type: ignore[attr-defined]
                    out.extend(f"      {n}" for n in d.notes)  # type: ignore[attr-defined]
                elif new != old:
                    out.append(f"  {name:<28} {old} → {new}")
                else:
                    out.append(f"  {name:<28} {old} (still the best)")
            if any(d is not None for _, _, d in report.choices.values()):
                out.append("  a choice with no feasible pick needs more candidates or looser constraints first")
            elif any(new != old for old, new, _ in report.choices.values()):
                out.append("  make the change, then run `daponte resolve` to record the new picks")
            out.append("")
        if failing:
            out.append(f"now fails ({len(failing)})")
            for name, d in failing.items():
                out.append(f"  {name:<28} {d.code}: {d.message}")  # type: ignore[attr-defined]
            out.append("")
        if blocked:
            out.append(f"not evaluated, because something they depend on now fails ({len(blocked)})")
            out.append("  " + ", ".join(sorted(blocked)))
            out.append("")
        out.append(f"{label} ({len(changed)})")
        for s in changed:
            out.extend(_changed_lines(report, s.qualified))
        if same:
            out.append(f"depends on it, value unchanged ({len(same)})")
            for s in same:
                out.append(f"  {s.qualified:<28} {report.before[s.qualified]}")
    else:
        out.append(f"{label} ({len(report.affected)})")
        for s in report.affected:
            out.append(f"  {s.qualified:<28} {s.kind}")
    out.append("")
    out.append(f"unaffected ({len(report.unaffected)})")
    if report.unaffected:
        out.append("  " + ", ".join(s.qualified for s in report.unaffected))
    if report.checks:
        out.append("")
        out.append("checks (Bool constants)")
        marks = {"newly failing": "✗", "newly passing": "✓", "still passing": "✓", "still failing": "✗",
                 "unknown": "?"}
        for label in ("newly failing", "unknown", "newly passing", "still failing", "still passing"):
            for k in report.checks.get(label, []):
                out.append(f"  {marks[label]} {label:<14} {k}")
    return "\n".join(out)


def _changed_lines(report: ImpactReport, name: str) -> list[str]:
    """A changed constant: its value before and after, or for a record, each field that changed."""
    fields = (report.fields or {}).get(name)
    if not fields:
        return [f"  {name:<28} {report.before[name]} → {report.after[name]}"]  # type: ignore[index]
    kind = report.before[name].split("(", 1)[0]
    head = f"  {name:<28} {kind}: {len(fields)} field{'s' if len(fields) != 1 else ''} changed"
    return [head] + [f"    {name + '.' + f:<26} {b} → {a}" for f, b, a in fields]


ARTIFACT_WORDS = {"cad": "part", "simulation": "robot", "manufacturing": "job"}
SCHEMA = "daponte.impact/1"


def artifact_kind(sym: Symbol) -> str | None:
    """'part', 'robot' or 'job' when the symbol's value is something `daponte build` produces."""
    from .targets import kind_of_type

    if sym.kind != "const" or sym.type is None:
        return None
    return ARTIFACT_WORDS.get(kind_of_type(sym.type) or "")


def _where(sym: Symbol) -> dict:
    span = sym.node.name_span  # type: ignore[attr-defined]
    line, col = span.source.line_col(span.start)
    return {"file": span.source.name, "line": line, "column": col}


def _type_text(sym: Symbol) -> str | None:
    from .docs import describe_type

    t = sym.type if sym.kind == "const" else sym.ret
    return describe_type(t) if t is not None else None


def artifacts_affected(checker: Checker, target: Symbol) -> dict[str, list[str]]:
    """Affected parts, robots and jobs (the target counts if it is one), without evaluating anything."""
    out: dict[str, list[str]] = {"parts": [], "robots": [], "jobs": []}
    for s in [target] + dependents(checker, target):
        kind = artifact_kind(s)
        if kind:
            out[kind + "s"].append(s.qualified)
    return out


def chains(checker: Checker, target: Symbol) -> dict[Symbol, list[str]]:
    """For each dependent, a shortest dependency chain from the target to it (qualified names, both ends included)."""
    reverse = _reverse(checker)
    order = {s: i for i, s in enumerate(checker.symbols)}
    parent: dict[Symbol, Symbol] = {}
    frontier = [target]
    seen = {target}
    while frontier:
        nxt = []
        for cur in frontier:
            for user in sorted(reverse.get(cur, ()), key=lambda x: order.get(x, 0)):
                if user not in seen:
                    seen.add(user)
                    parent[user] = cur
                    nxt.append(user)
        frontier = nxt
    out = {}
    for s in parent:
        path = [s]
        while path[-1] is not target:
            path.append(parent[path[-1]])
        out[s] = [p.qualified for p in reversed(path)]
    return out


def to_json(report: ImpactReport, checker: Checker | None = None) -> dict:
    """The machine-readable impact report (`daponte impact --format json`, and the editor)."""
    t = report.target
    after = report.after
    failing = report.now_fail or {}
    blocked = set(report.not_run or [])

    via = chains(checker, t) if checker is not None else {}

    def entry(s: Symbol) -> dict:
        e = {"name": s.qualified, "kind": s.kind, "type": _type_text(s), "artifact": artifact_kind(s),
             "location": _where(s), "before": report.before.get(s.qualified)}
        if s in via:
            e["via"] = via[s]
        if after is not None:
            if s.qualified in failing:
                d = failing[s.qualified]
                e["status"] = "fails"
                e["diagnostic"] = {"code": d.code, "message": d.message}  # type: ignore[attr-defined]
            elif s.qualified in blocked:
                e["status"] = "not_evaluated"
            elif s.kind != "const":
                e["status"] = "function"
            else:
                e["after"] = after.get(s.qualified)
                e["status"] = "changed" if s.qualified in (report.changed or set()) else "unchanged"
                if (report.fields or {}).get(s.qualified):
                    e["fields"] = [{"name": f, "before": b, "after": a} for f, b, a in report.fields[s.qualified]]  # type: ignore[index]
        return e

    arts: dict[str, list[str]] = {"parts": [], "robots": [], "jobs": []}
    for s in [t] + report.affected:
        kind = artifact_kind(s)
        if kind:
            arts[kind + "s"].append(s.qualified)
    return {
        "schema": SCHEMA,
        "target": entry(t),
        "affected": [entry(s) for s in report.affected],
        "artifacts": arts,
        "unaffected": [s.qualified for s in report.unaffected],
        "checks": {k: v for k, v in report.checks.items()},
        # `choose` re-searched for --to: the recorded pick, the new one (null when none is feasible), and why not
        "choices": {name: {"before": old, "after": new, "infeasible": d.message if d is not None else None}
                    for name, (old, new, d) in (report.choices or {}).items()},
    }


__all__ = ["impact", "render", "dependents", "find_symbol", "ImpactReport", "Q", "to_json", "artifacts_affected", "artifact_kind"]
