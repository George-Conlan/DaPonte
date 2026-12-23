"""`daponte explain` and `daponte inspect` (spec 16.1): answers from structured data, not console text.

- explain CODE: what a diagnostic code means (the registry), and a worked example: a short program that
  raises it and the same program fixed (worked_errors.py, roadmap item 177).
- explain NAME: a declaration's doc, type, what it depends on, the parameters it ultimately rests on
  (leaf constants, with their values and provenance), and its own value. For a constant set by `choose`, the
  search daponte resolve recorded: every candidate, its objective, which constraints it met, and the pick. If evaluating it fails, the
  failure and those parameters are shown together, which answers "which parameter produced this".
- explain ARTIFACT: why it was last rebuilt (recorded by `daponte build`), and whether it would be
  rebuilt now, with the changed inputs named.
- inspect ARTIFACT: its metadata, and whether its files still match the recorded digests.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

CODE = re.compile(r"^[A-Z][A-Z0-9_]*$")  # capitals only: a code (NOPE is named as no code, item 179h)


def explain_code(code: str) -> list[str] | None:
    from .diagnostic_codes import CODES, PLANNED
    from .worked_errors import show

    if code in CODES:
        return [f"{code}: {CODES[code]}"] + (show(code) or [])
    if code in PLANNED:
        meaning, when = PLANNED[code]
        return [f"{code}: {meaning}", f"(planned: {when}; not emitted by this build yet)"]
    return None


def choice_lines(rec: dict, most: int = 40) -> list[str]:
    """What a `choose` tried and why it picked what it did (roadmap item 175), from its daponte.choices record."""
    cands = rec.get("candidates", [])
    method = rec.get("settings", {}).get("method", "?")
    feasible = sum(1 for c in cands if c.get("feasible"))
    goal = f"; {rec['direction']} {rec['objective']}" if rec.get("objective") else ""
    out = [f"  chosen by daponte resolve: {rec['value']['display']} ({method}, {len(cands)} candidates, "
           f"{feasible} meeting every constraint{goal})"]
    texts = rec.get("constraints", [])
    for i, t in enumerate(texts):
        out.append(f"    [{i + 1}] {t}")
    pick = rec["value"]["display"]
    width = max([len(str(c.get("value", ""))) for c in cands] + [5])
    for c in cands[:most]:
        marks = []
        for i, ok in enumerate(c.get("constraints", [])):
            if ok is True:
                marks.append(f"[{i + 1}] ✓")
            elif ok is False:
                off = c.get("off_by", {}).get(str(i), c.get("off_by", {}).get(i))
                marks.append(f"[{i + 1}] ✗" + (f" off by {off}" if off else ""))
            else:
                marks.append(f"[{i + 1}] ? {ok}")
        obj = c.get("objective_display") or c.get("objective_error") or ""
        tag = "  <- the pick" if str(c.get("value")) == pick else ""
        out.append(f"    {str(c.get('value', '')).ljust(width)}  {obj:<14} {'  '.join(marks)}{tag}")
    if len(cands) > most:
        out.append(f"    ... {len(cands) - most} more in daponte.choices")
    if method == "grid":
        out.append("  (the best of the grid's points: a grid says nothing about values between them)")
    return out


def _leaves(ck, sym) -> list:
    """Constants `sym` rests on that depend on no other constant: its parameters."""
    seen, out, stack = set(), [], [sym]
    while stack:
        s = stack.pop()
        if s in seen:
            continue
        seen.add(s)
        deps = [d for d in ck.deps.get(s, ()) if d.kind in ("const", "fn")]
        consts = [d for d in deps if d.kind == "const"]
        if s is not sym and s.kind == "const" and not consts:
            out.append(s)
        stack.extend(deps)
    return sorted(out, key=lambda s: s.qualified)


def explain_name(result, name: str) -> tuple[list[str], bool]:
    """(lines, ok). ok is False if there is no such declaration or its evaluation failed."""
    from . import provenance
    from .diagnostics import DaPonteError
    from .evaluator import DependencyFailed, Evaluator, fmt_value

    ck = result.checker
    matches = [s for s in ck.symbols if s.qualified == name or s.qualified.endswith("." + name)]
    if not matches:
        return [f"no declaration named '{name}'"], False
    sym = min(matches, key=lambda s: len(s.qualified))
    node = sym.node
    src = node.span.source
    line = src.line_col(node.span.start)[0]
    out = [f"{sym.qualified}: a {sym.kind} at {Path(src.name).name}:{line}"]
    if getattr(node, "doc", ""):
        out.append(f"  doc: {node.doc}")
    if sym.type is not None:
        out.append(f"  type: {sym.type}")
    direct = sorted(d.qualified for d in ck.deps.get(sym, ()))
    if direct:
        out.append(f"  uses: {', '.join(direct)}")
    ev = Evaluator(ck)
    leaves = _leaves(ck, sym)
    if leaves:
        out.append("  rests on these parameters:")
        for leaf in leaves:
            try:
                shown = fmt_value(ev.const(leaf))
            except (DaPonteError, DependencyFailed):
                shown = "(does not evaluate)"
            data = provenance.summary(provenance.sources_of(ck, leaf)) or "authored"
            lline = leaf.node.span.source.line_col(leaf.node.span.start)[0]
            out.append(f"    {leaf.qualified} = {shown}   [{data}; line {lline}]")
    data = provenance.summary(provenance.sources_of(ck, sym))
    out.append(f"  data: {data or 'authored values only'}")
    rec = getattr(ck, "choices_data", {}).get(sym.qualified)
    if rec:
        out += choice_lines(rec)
    if sym.kind != "const":
        return out, True
    try:
        out.append(f"  value: {fmt_value(ev.const(sym))}")
        return out, True
    except DaPonteError as err:
        d = err.diagnostic
    except DependencyFailed as dep:
        d = ev.failed.get(dep.sym)
        if d is None:
            out.append(f"  fails because {dep.sym.qualified} fails")
            return out, False
    out.append(f"  fails: {d.code}: {d.message}")
    out += [f"    note: {n}" for n in d.notes]
    if d.help:
        out.append(f"    help: {d.help}")
    if leaves:
        out.append("  the parameters above are the inputs to change to fix it; "
                   "`daponte impact` shows what a new value would do")
    return out, False


def _meta_for(path: Path) -> tuple[Path, dict] | None:
    """The .meta.json describing an artifact file (or the meta file itself)."""
    if path.name.endswith(".meta.json") and path.is_file():
        return path, json.loads(path.read_text(encoding="utf-8"))
    folder = path.parent
    for meta in folder.glob("*.meta.json"):
        data = json.loads(meta.read_text(encoding="utf-8"))
        if path.name in data.get("content", {}):
            return meta, data
    return None


def inspect_artifact(path: Path) -> tuple[list[str], bool]:
    found = _meta_for(path)
    if found is None:
        return [f"{path} has no Da Ponte metadata (.meta.json) next to it"], False
    meta_path, m = found
    out = [f"{m['artifact_id']}",
           f"  type: {m['artifact_type']} (schema {m['schema_version']})",
           f"  source: {m['source']['declaration']} at {m['source']['file']}:{m['source']['line']}",
           f"  producer: daponte {m['producer']['daponte']}, {m['producer']['backend']}",
           f"  built: {m['created']}",
           f"  reproducibility: {m['reproducibility']['class']} ({m['reproducibility']['meaning']})",
           f"  data: {m['provenance']['sources']}"]
    if m["provenance"].get("policy"):
        out.append(f"  policy: {m['provenance']['policy']['name']}, "
                   f"{len(m['provenance']['policy'].get('waivers_used', []))} waiver(s) used")
    out.append(f"  inputs: {len(m['inputs']['declarations'])} declaration(s)")
    ok = True
    for fname, digest in sorted(m["content"].items()):
        f = meta_path.parent / fname
        state = "missing" if not f.is_file() else (
            "matches" if hashlib.sha256(f.read_bytes()).hexdigest() == digest else "EDITED since it was built")
        ok = ok and state == "matches"
        out.append(f"  {fname}: {state}")
    return out, ok


def explain_artifact(path: Path) -> tuple[list[str], bool]:
    """Why an artifact was last built, and whether it would be rebuilt now."""
    from . import buildcache
    from .driver import check_file

    found = _meta_for(path)
    if found is None:
        return [f"{path} has no Da Ponte metadata (.meta.json) next to it"], False
    meta_path, m = found
    out_dir = meta_path.parent
    name = m["source"]["declaration"]
    cache = buildcache.Cache(out_dir)
    rec = next((r for n, r in cache.data["artifacts"].items()
                if n == name or (r.get("outputs", {}).get(meta_path.name) is not None)), None)
    lines = [f"{m['artifact_id']} ({m['artifact_type']})"]
    if rec is not None and rec.get("rebuilt_because"):
        lines.append(f"  last built because: {rec['rebuilt_because']}")
    # Would it rebuild now? Recompute its inputs from the current sources.
    src_file = Path(rec["source"]) if rec is not None and rec.get("source") else None
    if src_file is None or not src_file.is_file():
        src_file = next((c / m["source"]["file"] for c in [out_dir.parent, *out_dir.parents]
                         if (c / m["source"]["file"]).is_file()), None)
    if src_file is None or rec is None:
        lines.append("  cannot tell whether it would rebuild now (source or build record not found)")
        return lines, True
    result = check_file(src_file)
    if not result.ok:
        lines.append("  the source does not check now, so it cannot be rebuilt")
        return lines, False
    sym = next((s for s in result.checker.symbols if s.qualified == name), None)
    if sym is None:
        lines.append(f"  '{name}' no longer exists in {m['source']['file']}")
        return lines, False
    roots = [sym] if m["artifact_type"] != "firmware.cpp" else [
        s for s in result.checker.symbols if s.scope is not None and sym.module_scope is not None
        and s.scope.is_within(sym.module_scope) and s.kind in ("fn", "const")]
    inputs = buildcache.inputs_of(result.checker, roots)
    old = rec.get("inputs", {})
    changed = sorted(n for n in set(old) | set(inputs) if old.get(n) != inputs.get(n))
    lines.append(f"  would rebuild now because: {', '.join(changed)} changed" if changed
                 else "  up to date with the current sources")
    return lines, True
