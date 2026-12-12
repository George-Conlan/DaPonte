"""std.task: sequences with required failure transitions, simulated deterministically (spec 4.1; item 52).

Inside an `@task` module:

    import std.task as task;
    const home  = task.step("home", path: mo.to_home, on_fail: "abort");
    const reach = task.step("reach", path: mo.to_cup, check: mo.reach_clear, timeout: 3 s, on_fail: home);
    const grip  = task.step("grip", wait: 0.5 s, on_fail: "retry", retries: 2);
    export const pick = task.sequence("pick", [reach, grip]);
    export const dry_run = task.simulate(pick, failing: ["grip"]);

Every step must say what happens when it fails (spec: a missing failure transition for a required
operation is an error): "abort", "retry" with `retries:`, or another step to run as recovery. A step fails
when its `check:` is not a pass (an unknown check is not a pass), when its path or wait takes longer than its
`timeout:`, or when `task.simulate` is told it fails. Simulation is deterministic: time is the sum of path
durations and waits; there is no real robot here (that is @device, later).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "step": (("name", "name", True), ("on_fail", "failure", False), ("path", "trajectory", False),
             ("wait", "time", False), ("check", "testresult", False), ("timeout", "time", False),
             ("retries", "count", False)),
    "sequence": (("name", "name", True), ("steps", "steps_list", True)),
    "simulate": (("task", "task", True), ("failing", "textlist", False), ("fail_times", "count", False)),
}

MAX_EVENTS = 1000


@dataclass
class StepVal:
    name: str
    on_fail: object  # "abort" | "retry" | StepVal
    duration: float = 0.0  # seconds (path duration + wait)
    check: object = None  # TestVal
    timeout: float | None = None
    retries: int = 0


@dataclass
class TaskVal:
    name: str
    steps: list


@dataclass
class TaskRunVal:
    outcome: str  # "completed" | "recovered" | "aborted"
    duration: object  # Q time
    steps_done: object  # Q Int
    log: str
    events: list = field(default_factory=list)


def _register_members() -> None:
    T.OPAQUE_MEMBERS["TaskRun"] = {"outcome": T.TEXT, "duration": T.QType(units.dim(T=1)), "steps_done": T.INT,
                                   "log": T.TEXT}


_register_members()


def simulate(task: TaskVal, failing: list[str], fail_times: int) -> TaskRunVal:
    """Run the steps in order. A failing step follows its transition; recovery steps run then abort the task
    (a recovery leaves the robot safe; it does not resume the task)."""
    t = 0.0
    events: list[str] = []
    failures_left = {n: fail_times for n in failing}
    done = 0
    outcome = "completed"

    def attempt(step: StepVal) -> str | None:
        nonlocal t
        t += step.duration
        if step.timeout is not None and step.duration > step.timeout + 1e-12:
            return f"timed out ({step.duration:.4g} s > {step.timeout:.4g} s)"
        if step.check is not None and step.check.status != "pass":
            return f"its check is {step.check.status}"
        if failures_left.get(step.name, 0) > 0:
            failures_left[step.name] -= 1
            return "failed (injected by the simulation)"
        return None

    def run(step: StepVal, depth: int) -> bool:
        nonlocal done
        tries = 1 + (step.retries if step.on_fail == "retry" else 0)
        for k in range(tries):
            if len(events) > MAX_EVENTS:
                raise ValueError("task simulation exceeded its event budget")
            why = attempt(step)
            if why is None:
                events.append(f"{t:8.3f} s  {step.name}: done")
                done += 1
                return True
            events.append(f"{t:8.3f} s  {step.name}: {why}")
            if k + 1 < tries:
                events.append(f"{t:8.3f} s  {step.name}: retry {k + 1} of {step.retries}")
        if isinstance(step.on_fail, StepVal):
            if depth > 10:
                raise ValueError("recovery steps nest more than 10 deep")
            events.append(f"{t:8.3f} s  {step.name}: recovering with {step.on_fail.name}")
            run(step.on_fail, depth + 1)
            return False
        events.append(f"{t:8.3f} s  {step.name}: abort")
        return False

    for step in task.steps:
        if not run(step, 0):
            last = events[-1]
            outcome = "aborted" if last.endswith(": abort") else "recovered"
            break
    head = f"task '{task.name}': {outcome} after {t:.4g} s ({done} step(s) done)"
    return TaskRunVal(outcome, _q_time(t), _q_int(done), "\n".join([head] + events), events)


def _q_time(t: float):
    from .evaluator import Q
    return Q(t, units.dim(T=1), None, units.lookup("s"))


def _q_int(n: int):
    from .evaluator import Q
    return Q(float(n), units.DIMLESS)


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .syntax import ArrayLit, TextLit

    if fn == "step":
        name = bound["name"][0].value.value
        if "on_fail" not in bound:
            ck.diags.error("TASK_FAILURE_UNHANDLED", f"step '{name}' does not say what happens when it fails",
                           e.span, help='add on_fail: "abort", on_fail: "retry" with retries:, or on_fail: <a '
                                        'recovery step>',
                           notes=["every step of a task can fail (a check, a timeout, the robot itself); "
                                  "the failure path must be written down (spec 4.1)"])
            return T.ERROR
        arg, ft = bound["on_fail"]
        is_retry = isinstance(arg.value, TextLit) and arg.value.value == "retry"
        if "retries" in bound and not is_retry:
            ck.diags.error("TYPE_MISMATCH", "retries: only applies with on_fail: \"retry\"", bound["retries"][0].span)
            return T.ERROR
        if is_retry and "retries" not in bound:
            ck.diags.error("ARGUMENT_MISSING", "on_fail: \"retry\" needs retries: (how many times)", arg.span)
            return T.ERROR
        return T.OpaqueType("TaskStep", name)
    if fn == "sequence":
        arg = bound["steps"][0]
        if isinstance(arg.value, ArrayLit):
            seen: dict[str, object] = {}
            for item in arg.value.items:
                st = ck.node_types.get(id(item))
                if isinstance(st, T.OpaqueType) and st.detail in seen:
                    ck.diags.error("DUPLICATE_DECLARATION", f"step '{st.detail}' appears twice in this sequence",
                                   item.span, help="give each step its own name")
                    return T.ERROR
                if isinstance(st, T.OpaqueType):
                    seen[st.detail] = item
        return T.OpaqueType("Task", bound["name"][0].value.value)
    return T.OpaqueType("TaskRun")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "step":
        dur = 0.0
        if "path" in a:
            dur += a["path"].duration
        if "wait" in a:
            if a["wait"].n < 0:
                raise _fail("TASK_INVALID", "a wait cannot be negative", e.span)
            dur += a["wait"].n
        retries = int(a["retries"].n) if "retries" in a else 0
        if retries < 0 or retries > 100:
            raise _fail("TASK_INVALID", "retries must be between 0 and 100", e.span)
        return StepVal(a["name"], a["on_fail"], dur, a.get("check"),
                       a["timeout"].n if "timeout" in a else None, retries)
    if fn == "sequence":
        return TaskVal(a["name"], list(a["steps"]))
    try:
        return simulate(a["task"], list(a.get("failing") or []), int(a["fail_times"].n) if "fail_times" in a else 1)
    except ValueError as err:
        raise _fail("EVAL_BUDGET_EXCEEDED", str(err), e.span) from None
