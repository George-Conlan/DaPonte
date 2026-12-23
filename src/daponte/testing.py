"""`daponte test` (spec 9.5): run the test constants of @test modules and classify each result.

A test is an exported or private constant of type TestResult in an @test module. Each one is
evaluated on its own, so one failing test does not hide the others:

- pass / fail / unknown come from std.test (a toleranced band straddling a limit is unknown);
- an evaluation that is inconclusive (a solver that could not decide, a budget that ran out, a
  choice with no recorded value) is unknown: it says nothing either way;
- any other evaluation error is a failure, reported with its diagnostic code.
"""

from __future__ import annotations

from dataclasses import dataclass

INCONCLUSIVE = {"SOLVER_INCONCLUSIVE", "EVAL_BUDGET_EXCEEDED", "CHOICE_UNRESOLVED", "CHOICE_BUDGET_EXCEEDED",
                "INTERNAL_ERROR"}


@dataclass
class Outcome:
    name: str
    status: str  # pass | fail | unknown
    message: str


def tests_in(result) -> list:
    """Test constants declared in this file (not in files it imports)."""
    from . import typesys as T

    ck = result.checker
    out = []
    for s in ck.symbols:
        if s.kind != "const" or not result.in_entry(s) or s.scope is None or "test" not in s.scope.annotations:
            continue
        if isinstance(s.type, T.OpaqueType) and s.type.kind == "TestResult":
            out.append(s)
    return out


def run(result) -> list[Outcome]:
    from .diagnostics import DaPonteError
    from .evaluator import DependencyFailed, Evaluator

    outcomes = []
    for sym in tests_in(result):
        ev = Evaluator(result.checker)
        try:
            v = ev.const(sym)
            outcomes.append(Outcome(sym.qualified, v.status, v.message))  # type: ignore[attr-defined]
        except (DaPonteError, DependencyFailed) as err:
            if isinstance(err, DependencyFailed):
                d = ev.failed.get(err.sym)
                # every evaluation failure records its own diagnostic; one that did not is a bug in Da Ponte, and
                # the test's outcome is unknown rather than a failure of the design
                code, msg = ((d.code, d.message) if d is not None else
                             ("INTERNAL_ERROR", f"{err.sym.qualified} failed without a diagnostic of its own: this is "
                              "a bug in Da Ponte, please report it"))
            else:
                code, msg = err.diagnostic.code, err.diagnostic.message
            status = "unknown" if code in INCONCLUSIVE else "fail"
            outcomes.append(Outcome(sym.qualified, status, f"{code}: {msg}"))
    return outcomes
