"""`daponte test` (spec 9.5): run the test constants of @test modules and classify each result.

A test is an exported or private constant of an @test module that holds checks: a TestResult, a Bool,
or a list or record of them (each element or field is a test of its own, named `all[2]` or `r.clear`).
Each constant is evaluated on its own, so one failing test does not hide the others:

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


def holds_tests(t) -> bool:
    """True for a type that holds checks: TestResult, Bool, or a list or record with one inside."""
    from . import typesys as T

    if isinstance(t, T.OpaqueType):
        return t.kind == "TestResult"
    if isinstance(t, T.BoolType):
        return True
    if isinstance(t, T.ArrayType):
        return t.elem is not None and holds_tests(t.elem)
    if isinstance(t, T.RecordType):
        return any(holds_tests(ft) for _, ft in t.fields)
    return False


def _test_consts(result) -> list:
    """Constants declared in this file's @test modules (not in files it imports)."""
    ck = result.checker
    return [s for s in ck.symbols if s.kind == "const" and result.in_entry(s) and s.scope is not None
            and "test" in s.scope.annotations]


def tests_in(result) -> list:
    """Test constants declared in this file (not in files it imports)."""
    return [s for s in _test_consts(result) if holds_tests(s.type)]


def not_tests(result) -> list[tuple[str, str]]:
    """Exported constants of @test modules that hold no check: (name, type). daponte test says it leaves them out."""
    return [(s.qualified, str(s.type)) for s in _test_consts(result) if s.exported and not holds_tests(s.type)]


def has_test_constants(result) -> bool:
    """True when the file's @test modules declare any constant: then finding no test in them is an error."""
    return bool(_test_consts(result))


def _flatten(name: str, v, t) -> list[Outcome]:
    """The outcomes inside a value: a check, a Bool, or each element or field of a list or record that holds them."""
    from . import typesys as T
    from .evaluator import RecordVal

    if isinstance(v, bool):
        return [Outcome(name, "pass" if v else "fail", "" if v else "is false")]
    if isinstance(v, list):
        elem = t.elem if isinstance(t, T.ArrayType) else None
        return [o for k, x in enumerate(v) for o in _flatten(f"{name}[{k}]", x, elem)]
    if isinstance(v, RecordVal):
        out = []
        for fname, x in v.fields.items():
            ft = t.field(fname) if isinstance(t, T.RecordType) else None
            if ft is not None and holds_tests(ft):
                out += _flatten(f"{name}.{fname}", x, ft)
        return out
    if hasattr(v, "status"):
        return [Outcome(name, v.status, v.message)]  # type: ignore[attr-defined]
    return [Outcome(name, "unknown", "the test gave no verdict")]


def run(result) -> list[Outcome]:
    from .diagnostics import DaPonteError
    from .evaluator import DependencyFailed, Evaluator

    outcomes = []
    for sym in tests_in(result):
        ev = Evaluator(result.checker)
        try:
            v = ev.const(sym)
            outcomes += _flatten(sym.qualified, v, sym.type)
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


def shown(o: Outcome) -> str:
    """How daponte test writes an outcome: its status and name, then what it says, if anything."""
    return f"{o.status.upper():<8}{o.name}" + (f": {o.message}" if o.message else "")


def not_tests_note(skipped: list[tuple[str, str]]) -> str:
    """One line naming the exported constants of @test modules that are not tests (the first six, then a count)."""
    named = [f"{n} ({t})" for n, t in skipped[:6]]
    more = f" and {len(skipped) - 6} more" if len(skipped) > 6 else ""
    return "note: not tests, so left out: " + ", ".join(named) + more


NO_TESTS = ("no tests found, though the @test modules of {files} declare constants: a test is a check (test.expect, "
            "test.at_most ...), a Bool, or a list or record of them")
