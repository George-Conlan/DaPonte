"""CAD edits into the code (roadmap item 191f): `daponte import` run again on a STEP file that changed.

The first import keeps a copy of the source it wrote (`.daponte/import/<file>.json` beside it). On a later import
the STEP file is converted again, and the change from the kept copy to the new conversion is carried into the
person's file as a three-way merge, so what they changed is kept:

- a line they did not touch takes the new line;
- a line they changed (a renamed constant, a comment added at its end) keeps their text and takes only the new
  numbers, when the numbers in it are still the ones the import wrote;
- a feature added or removed in the CAD program becomes lines added or removed, where the lines around them are
  still the import's;
- anything else is a conflict: the file is left as it is and each conflict is listed.

The merged source is then rebuilt and compared with the STEP file, as the first import's was; it is written only
when the two are the same part.
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w.])")


def snapshot_path(out: Path) -> Path:
    return out.parent / ".daponte" / "import" / (out.name + ".json")


def file_hash(p: Path) -> str:
    import hashlib

    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def save_snapshot(out: Path, source: str, module: str, part: str, step: Path) -> None:
    """The source the import wrote, and both files as they were when they last agreed (for daponte sync)."""
    p = snapshot_path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"module": module, "part": part, "step": step.name, "source": source,
                             "step_hash": file_hash(step), "dp_hash": file_hash(out)}, indent=1),
                 encoding="utf-8", newline="\n")


def load_snapshot(out: Path) -> dict | None:
    p = snapshot_path(out)
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get("source"), str) else None


def _split(line: str) -> tuple[str, str]:
    """A line's code and its comment (numbers in a comment are the person's, never the import's)."""
    k = line.find("//")
    return (line, "") if k < 0 else (line[:k], line[k:])


def numbers(line: str) -> list[str]:
    return NUMBER.findall(_split(line)[0])


def skeleton(line: str) -> str:
    return NUMBER.sub("#", _split(line)[0])


def renumbered(line: str, new: list[str]) -> str:
    code, comment = _split(line)
    it = iter(new)
    return NUMBER.sub(lambda m: next(it), code) + comment


@dataclass
class Merged:
    text: str
    conflicts: list[str] = field(default_factory=list)
    changed: int = 0  # lines of the person's file changed, added or removed


TOKEN = re.compile(r"[A-Za-z_]\w*|\S")
DECLARED = re.compile(r"\bconst\s+([A-Za-z_]\w*)\s*=")


def renames(base: str, mine: str) -> dict[str, str]:
    """Constants of the import the person renamed (old name -> new), found by lining up the two files' words; a
    name renamed two ways, or to a name the import also uses, is left alone."""
    declared = set(DECLARED.findall(base))
    a, b = TOKEN.findall(base), TOKEN.findall(mine)
    seen: dict[str, set[str]] = {}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "replace" and i2 - i1 == j2 - j1:
            for x, y in zip(a[i1:i2], b[j1:j2]):
                if x in declared and re.fullmatch(r"[A-Za-z_]\w*", y) and x != y:
                    seen.setdefault(x, set()).add(y)
    words = set(TOKEN.findall(base))
    return {x: next(iter(ys)) for x, ys in seen.items() if len(ys) == 1 and next(iter(ys)) not in words}


def renamed(text: str, names: dict[str, str]) -> str:
    if not names:
        return text
    pattern = re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(names, key=len, reverse=True)) + r")\b")
    return "\n".join(pattern.sub(lambda m: names[m.group(1)], line) if not line.lstrip().startswith("//") else line
                     for line in text.split("\n"))


def merge(base: str, new: str, mine: str) -> Merged:
    """The change base -> new carried into mine (all three sources as text); constants the person renamed are
    renamed in the new import too, so a rename is never a conflict."""
    names = renames(base, mine)
    base, new = renamed(base, names), renamed(new, names)
    B, N, M = base.split("\n"), new.split("\n"), mine.split("\n")
    at: dict[int, int] = {}  # a line of base -> the same line, untouched, in mine
    for tag, i1, i2, j1, _ in difflib.SequenceMatcher(None, B, M, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                at[i1 + k] = j1 + k
    put: dict[int, str | None] = {}  # a line of mine -> its new text (None: removed)
    before: dict[int, list[str]] = {}  # lines to add before a line of mine (len(M): at the end)
    out = Merged(mine)

    def region(i: int) -> range:
        """The lines of mine between the nearest lines of base, either side of i, that mine still has."""
        lo = max((at[k] for k in at if k < i), default=-1) + 1
        hi = min((at[k] for k in at if k > i), default=len(M))
        return range(lo, hi)

    def place(i: int) -> int | None:
        """Where lines added before line i of base go in mine."""
        if i in at:
            return at[i]
        if i == len(B):
            return len(M)
        if i > 0 and i - 1 in at:
            return at[i - 1] + 1
        return None

    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, B, N, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace" and i2 - i1 == j2 - j1:
            for k in range(i2 - i1):
                b, n = B[i1 + k], N[j1 + k]
                if i1 + k in at:
                    put[at[i1 + k]] = n
                    continue
                # the person only added a comment to this line: the new code, their comment
                same = [m for m in region(i1 + k) if _split(M[m])[0].rstrip() == _split(b)[0].rstrip() and m not in put]
                if len(same) == 1:
                    put[same[0]] = _split(n)[0].rstrip() + "  " + _split(M[same[0]])[1] if _split(M[same[0]])[1] else n
                    continue
                # the person changed this line: take only the new numbers, if theirs are still the import's
                if skeleton(b) != skeleton(n):
                    out.conflicts.append(f"line {i1 + k + 1} of the import changed shape and was edited: {b.strip()!r}")
                    continue
                cands = [m for m in region(i1 + k) if numbers(M[m]) == numbers(b) and m not in put]
                if len(cands) == 1:
                    put[cands[0]] = renumbered(M[cands[0]], numbers(n))
                else:
                    out.conflicts.append(f"the numbers of {b.strip()!r} changed in the CAD file and in the code")
            continue
        if tag in ("replace", "delete"):
            gone = [i for i in range(i1, i2)]
            if not all(i in at for i in gone):
                out.conflicts.append(f"lines {i1 + 1}-{i2} of the import were removed or rewritten in the CAD file "
                                     "and edited in the code")
                continue
            for i in gone:
                put[at[i]] = None
            if tag == "replace":
                before.setdefault(at[gone[0]], []).extend(N[j1:j2])
            continue
        # insert
        where = place(i1)
        if where is None:
            out.conflicts.append(f"a feature added in the CAD file goes where the code was edited: {N[j1].strip()!r}")
            continue
        before.setdefault(where, []).extend(N[j1:j2])
    if out.conflicts:
        return out
    lines: list[str] = []
    for m in range(len(M) + 1):
        lines.extend(before.get(m, []))
        if m < len(M):
            if m in put:
                if put[m] is not None:
                    lines.append(put[m])
            else:
                lines.append(M[m])
    out.text = "\n".join(lines)
    out.changed = sum(1 for m in put if put[m] != M[m]) + sum(len(v) for v in before.values())
    return out


def _ident(step: Path) -> str:
    from .cad_import import _ident as ident

    return ident(step.stem)


def imported(step: Path, out: Path, module: str | None = None, part: str | None = None,
             force: bool = False, budget: float = 300.0, rename=None, direct=None) -> tuple[int, str]:
    """`daponte import`: a new file, or one an earlier import wrote updated from the changed STEP file (the exit code
    and what was done). `direct(step, module, part)` translates the CAD program's own feature list first (Onshape,
    191i): it gives (source, comparison, what was done), or (None, None, why not) and the shape is read instead."""
    from .cad_import import NotConverted, _built, _solid, compare, convert, matches

    kept = load_snapshot(out) if out.exists() and not force else None
    if out.exists() and not force and kept is None:
        return 1, (f"error: {out} exists and was not written by daponte import (give --force to replace it, or --out "
                   "another file)")
    module = module or (kept or {}).get("module") or _ident(step)
    part = part or (kept or {}).get("part") or _ident(step)
    src = None
    if direct is not None:
        src, c, done = direct(step, module, part)
        if src is None:
            why = done
    if src is None:
        src, c, done = convert(step, module=module, part=part, out=out, budget=budget, isolate=True)
        if rename is not None:  # names from the CAD program's own feature tree (SolidWorks, 191g)
            src = rename(src)
        if direct is not None:
            done = f"{why}; {'converted' if c is not None else 'read'} from the shape instead: {done}"
    if kept is None:
        out.write_text(src, encoding="utf-8", newline="\n")
        save_snapshot(out, src, module, part, step)
        return 0, f"{out}: {done}"
    if c is None:
        return 1, f"error: {out} not updated: the changed part cannot be written as features ({done})"
    mine = out.read_text(encoding="utf-8")
    m = merge(kept["source"], src, mine)
    if m.conflicts:
        return 1, (f"error: {out} not updated: the CAD file and the code both changed the same lines:\n"
                   + "\n".join(f"  {x}" for x in m.conflicts))
    if m.text == mine:
        save_snapshot(out, src, module, part, step)
        return 0, f"{out}: already up to date with {step.name}"
    try:
        again = compare(_solid(step), _built(m.text, part))
    except NotConverted as why:
        return 1, f"error: {out} not updated: the merged source does not build the part ({why})"
    if not matches(again):
        return 1, (f"error: {out} not updated: the merged source builds a different part from {step.name} (volume "
                   f"{again['rebuilt_volume']:.6g} against {again['volume']:.6g} mm^3); your edits change the part, "
                   "so give --force to replace the file with a new import")
    out.write_text(m.text, encoding="utf-8", newline="\n")
    save_snapshot(out, src, module, part, step)
    return 0, (f"{out}: updated from {step.name} ({m.changed} line{'s' if m.changed != 1 else ''} changed, your "
               f"edits kept); the rebuild matches the file (volume {again['volume']:.6g} mm^3)")


def written_step(step: Path, out: Path, kept: dict, budget: float = 300.0) -> tuple[int, str]:
    """The code changed: its part built and written as the STEP file the CAD program re-reads, and the import's
    view of that file kept as the base of the next merge."""
    import cadquery as cq

    from .cad_import import NotConverted, _built, convert

    try:
        shape = _built(out.read_text(encoding="utf-8"), kept["part"])
    except NotConverted as why:
        return 1, f"error: {step} not written: {out.name} does not build the part ({why})"
    tmp = step.with_name(step.name + ".writing")
    cq.exporters.export(cq.Workplane().add(shape), str(tmp), exportType="STEP")
    tmp.replace(step)
    src, c, _ = convert(step, module=kept["module"], part=kept["part"], out=out, budget=budget, isolate=True)
    save_snapshot(out, src if c is not None else kept["source"], kept["module"], kept["part"], step)
    return 0, f"{step}: written from {out.name} (re-open or reload it in the CAD program)"


def synced(step: Path, out: Path, budget: float = 300.0) -> tuple[int, str]:
    """One pass of `daponte sync`: whichever file changed since they last agreed carried into the other."""
    kept = load_snapshot(out)
    if kept is None:
        if not step.is_file():
            return 1, f"error: {step}: no such file"
        return imported(step, out, budget=budget)
    cad = file_hash(step) != kept.get("step_hash")
    code = file_hash(out) != kept.get("dp_hash")
    if cad and code:
        return 1, (f"error: both {step.name} and {out.name} changed since they last agreed, so neither is written; "
                   f"`daponte import {step.name}` carries the CAD change into the code where it does not clash with "
                   "your edits, then sync again")
    if cad:
        return imported(step, out, budget=budget)
    if code:
        return written_step(step, out, kept, budget)
    return 0, ""
