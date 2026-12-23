"""Evaluate one file's constants of a package (and whatever they depend on), for tests/run_all.py.

    python tests/eval_part.py PACKAGE_ENTRY FILE     # the constants declared in FILE
    python tests/eval_part.py PACKAGE_ENTRY --rest   # those declared outside the package's source files

A large package is checked as several such jobs side by side; together they evaluate every constant that
`daponte eval PACKAGE_ENTRY` does, each job also evaluating (again) what its file's constants need.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from daponte.driver import check_file  # noqa: E402
from daponte.diagnostics import DaPonteError  # noqa: E402
from daponte.evaluator import DependencyFailed, Evaluator  # noqa: E402


def file_of(sym) -> Path | None:
    scope = sym.scope
    while scope is not None and scope.parent is not None:
        scope = scope.parent
    unit = getattr(scope, "unit", None)
    return Path(unit.source.name).resolve() if unit is not None else None


def main(entry: str, which: str) -> int:
    r = check_file(entry)
    if not r.ok:
        print("\n".join(d.render() for d in r.diags.items))
        return 1
    sources = {p.resolve() for p in Path(entry).resolve().parent.glob("*.dp")}
    want = None if which == "--rest" else Path(which).resolve()
    ev = Evaluator(r.checker)
    n = 0
    try:
        for s in r.checker.symbols:
            if s.kind != "const":
                continue
            f = file_of(s)
            if (f == want) if want is not None else (f not in sources):
                ev.const(s)
                n += 1
    except (DaPonteError, DependencyFailed) as err:
        diag = getattr(err, "diagnostic", None)
        print(diag.render() if diag is not None else f"{type(err).__name__}: {err}")
        return 1
    print(f"{n} constants")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
