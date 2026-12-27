"""Pipeline entry points: entry file → load program → check → (optional) evaluate."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .checker import Checker, Symbol, check
from .diagnostics import DiagnosticBag, DaPonteError
from .evaluator import Evaluator, Value
from .loader import Program, load_program
from .source import SourceFile, named
from .syntax import Module


@dataclass
class CheckResult:
    source: SourceFile
    module: Module | None
    checker: Checker | None
    diags: DiagnosticBag
    program: Program | None = None
    entry_path: Path | None = None
    choices_path: Path | None = None  # where daponte.choices lives for this program (files only)

    @property
    def ok(self) -> bool:
        return not self.diags.has_errors

    def in_entry(self, sym: Symbol) -> bool:
        """True if the symbol is declared in the entry file (not an imported one)."""
        scope = sym.scope
        while scope is not None and scope.parent is not None:
            scope = scope.parent
        return self.program is not None and scope is not None and scope.unit is self.program.entry

    def in_package(self, sym: Symbol) -> bool:
        """True if the symbol is declared in the entry's package (entry file or its self imports)."""
        scope = sym.scope
        while scope is not None and scope.parent is not None:
            scope = scope.parent
        if self.program is None or self.program.entry is None or scope is None or scope.unit is None:
            return False
        return scope.unit.package is self.program.entry.package  # type: ignore[attr-defined]


def check_text(text: str, name: str = "<input>", path: Path | None = None, resolving: bool = False,
               choices: dict | None = None) -> CheckResult:
    """Check source text. `path` (if given) locates the package and resolves `import self.…`.

    `choose` values come from `choices` if given, else from daponte.choices beside the package's
    manifest (or the entry file). Text without a path reads no choices file."""
    from . import choices as ch

    if path is None and name not in ("<input>", "<stdin>"):
        candidate = Path(name)
        if candidate.parent.exists():
            path = candidate
    program = load_program(path, text, name)
    entry = program.entry
    if entry is None:
        diags = program.diags
        return CheckResult(SourceFile(name, text), None, None, diags, program, path)
    choices_path = entry.package.root / named(entry.package.root, ch.FILE_NAME) if path is not None else None
    data = choices if choices is not None else ch.load(choices_path)
    checker = check(program, resolving=resolving, choices_data=data)
    return CheckResult(entry.source, entry.module, checker, checker.diags, program, path, choices_path)


def check_file(path: str | Path, resolving: bool = False) -> CheckResult:
    p = Path(path)
    return check_text(p.read_text(encoding="utf-8"), str(path), p, resolving=resolving)


def recheck(result: CheckResult) -> CheckResult:
    """Reload and recheck the same program from scratch (fresh AST nodes)."""
    return check_text(result.source.text, result.source.name, result.entry_path)


@dataclass
class EvalResult:
    check: CheckResult
    evaluator: Evaluator | None
    values: list[tuple[Symbol, Value]]

    @property
    def ok(self) -> bool:
        return self.check.ok and self.evaluator is not None


def evaluate(result: CheckResult) -> EvalResult:
    if not result.ok or result.checker is None:
        return EvalResult(result, None, [])
    ev = Evaluator(result.checker)
    try:
        values = ev.all_consts()
    except DaPonteError as err:
        result.diags.add(err.diagnostic)
        return EvalResult(result, None, [])
    return EvalResult(result, ev, values)


def is_public(sym: Symbol) -> bool:
    """Exported at every boundary from its file's root module (spec 5.2)."""
    if not sym.exported:
        return False
    scope = sym.scope
    while scope is not None and scope.parent is not None:
        parent_sym = scope.parent.members.get(scope.name)
        if parent_sym is None or not parent_sym.exported:
            return False
        scope = scope.parent
    return True
