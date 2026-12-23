"""Provenance tracking (spec 7.7): which marked data sources does each value ultimately rest on?

Sources are declared where the number is written: `synthetic(x)`, `catalog(x, source: "...")`,
`measured(x, source: "...")`. Unmarked literals are authored design intent and are not listed.
A value depends on every source reachable through the dependency graph the checker builds,
so a CAD part, a robot or a CNC job built from a synthetic mass is itself "synthetic-based".
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .checker import Checker, Symbol
from .diagnostics import Diagnostic, Severity
from .source import Span


@dataclass(frozen=True)
class Source:
    kind: str  # synthetic | catalog | measured
    label: str  # the source text, or the declaring name for synthetic values
    owner: str  # qualified name of the constant/function that declares it
    span: Span


def sources_of(ck: Checker, sym: Symbol) -> list[Source]:
    """Every marked source `sym` depends on (including its own), in a stable order."""
    seen = {sym}
    queue = deque([sym])
    found: list[Source] = []
    while queue:
        cur = queue.popleft()
        for kind, label, span in ck.provenance.get(cur, []):
            found.append(Source(kind, label, cur.qualified, span))
        for dep in ck.deps.get(cur, ()):
            if dep not in seen:
                seen.add(dep)
                queue.append(dep)
    return found


def chain_to(ck: Checker, sym: Symbol, target_owner: str) -> list[str]:
    """Shortest dependency chain from `sym` to the declaration of a source (for explanations)."""
    prev: dict[Symbol, Symbol | None] = {sym: None}
    queue = deque([sym])
    while queue:
        cur = queue.popleft()
        if cur.qualified == target_owner:
            path = []
            node: Symbol | None = cur
            while node is not None:
                path.append(node.qualified)
                node = prev[node]
            return list(reversed(path))
        for dep in ck.deps.get(cur, ()):
            if dep not in prev:
                prev[dep] = cur
                queue.append(dep)
    return [sym.qualified]


KINDS = ("synthetic", "catalog", "measured", "fitted:sim", "fitted:bench", "fitted:hardware", "inferred")


def kind_name(kind: str) -> str:
    """'fitted:bench' -> 'fitted (bench)'."""
    if kind.startswith("fitted:"):
        return f"fitted ({kind.split(':', 1)[1]})"
    return kind


def summary(sources: list[Source]) -> str:
    """One readable line, e.g. 'synthetic: parts.forearm_mass · catalog: MG996R datasheet'.
    Kinds are listed side by side, never ranked or merged into a score (spec 7.7)."""
    parts = []
    for kind in KINDS:
        labels = sorted({s.label for s in sources if s.kind == kind})
        if labels:
            parts.append(f"{kind_name(kind)}: {', '.join(labels)}")
    return " · ".join(parts)


DEFAULT_RELEASE = {"forbid": ["synthetic"]}  # what `--release` means when daponte.toml declares no policy


def matches(kind: str, pattern: str) -> bool:
    """A source kind against a policy pattern: 'fitted' matches any fitted source."""
    return kind == pattern or (pattern == "fitted" and kind.startswith("fitted:"))


@dataclass
class PolicyResult:
    violations: list
    waivers_used: list  # [{value, allow, reason, expires, applied_to: [...]}]


def check_policy(ck: Checker, name: str, policy: dict, artifacts: list[Symbol], today=None) -> PolicyResult:
    """Apply a provenance policy (spec 7.7): forbidden kinds for the artifacts, required kinds for named
    values, and scoped waivers. Kinds are compared, never ranked or merged into a score."""
    import datetime

    today = today or datetime.date.today()
    by_name = {s.qualified: s for s in ck.symbols}
    waivers, expired = [], []
    for w in policy.get("waiver", []):
        exp = w.get("expires")
        if isinstance(exp, str):
            exp = datetime.date.fromisoformat(exp)
        (expired if exp is not None and exp < today else waivers).append(dict(w, applied_to=[]))
    out: list[Diagnostic] = []

    def waived(src: Source, sym: Symbol) -> bool:
        for w in waivers:
            if w["value"] in (src.owner, sym.qualified) and matches(src.kind, w["allow"]):
                if sym.qualified not in w["applied_to"]:
                    w["applied_to"].append(sym.qualified)
                return True
        return False

    def expired_notes(sym: Symbol) -> list[str]:
        return [f"a waiver for {w['value']} expired on {w['expires']}" for w in expired
                if w["value"] in {s.owner for s in sources_of(ck, sym)} | {sym.qualified}]

    for sym in artifacts:
        bad = [s for s in sources_of(ck, sym) if any(matches(s.kind, f) for f in policy.get("forbid", []))
               and not waived(s, sym)]
        if not bad:
            continue
        first = bad[0]
        chain = " → ".join(chain_to(ck, sym, first.owner))
        owners = sorted({s.owner for s in bad})
        kinds = sorted({kind_name(s.kind) for s in bad})
        what = f"{len(bad)} {'/'.join(kinds)} value{'s' if len(bad) != 1 else ''} (in {', '.join(owners)})"
        need = "release builds need real values" if name == "release" and kinds == ["synthetic"] else \
            f"policy '{name}' forbids {', '.join(kinds)}"
        out.append(Diagnostic(
            "PROVENANCE_POLICY_VIOLATION", Severity.ERROR, f"'{sym.qualified}' depends on {what}; {need}",
            sym.node.name_span,  # type: ignore[attr-defined]
            secondary=[(first.span, f"{kind_name(first.kind)} value declared here")],
            notes=[f"dependency chain: {chain}"] + expired_notes(sym),
            help="replace synthetic(...) with measured(value, source: ...) or catalog(value, source: ...)"
            if first.kind == "synthetic" else "use data of an allowed kind, or add a scoped [[waiver]] with a reason",
        ))
    for rule in policy.get("require", []):
        allowed = rule["allowed"]
        for vname in rule["values"]:
            sym = by_name.get(vname)
            if sym is None:
                out.append(Diagnostic("PROVENANCE_POLICY_INVALID", Severity.ERROR,
                                      f"policy '{name}' names '{vname}', which is not a declaration of this program",
                                      None))
                continue
            srcs = sources_of(ck, sym)
            bad = [s for s in srcs if not any(matches(s.kind, a) for a in allowed) and not waived(s, sym)]
            ok_marked = [s for s in srcs if any(matches(s.kind, a) for a in allowed)]
            shown = ", ".join(kind_name(a) for a in allowed)
            if bad:
                out.append(Diagnostic(
                    "PROVENANCE_POLICY_VIOLATION", Severity.ERROR,
                    f"'{vname}' rests on {summary(bad)}; policy '{name}' allows only {shown}",
                    sym.node.name_span, secondary=[(bad[0].span, "declared here")],  # type: ignore[attr-defined]
                    notes=[f"dependency chain: {' → '.join(chain_to(ck, sym, bad[0].owner))}"] + expired_notes(sym)))
            elif "authored" not in allowed and not ok_marked:
                out.append(Diagnostic(
                    "PROVENANCE_POLICY_VIOLATION", Severity.ERROR,
                    f"'{vname}' rests only on authored values; policy '{name}' requires {shown}",
                    sym.node.name_span,  # type: ignore[attr-defined]
                    help="mark where the value comes from, e.g. fitted(x, from: \"bench\", source: \"…\")"))
    used = [{k: str(v) if k == "expires" else v for k, v in w.items()} for w in waivers if w["applied_to"]]
    return PolicyResult(out, used)


def release_violations(ck: Checker, syms: list[Symbol]) -> list[Diagnostic]:
    """A release build may not depend on synthetic (made-up) data (spec 2.1, 7.7)."""
    return check_policy(ck, "release", DEFAULT_RELEASE, syms).violations
