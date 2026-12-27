"""@control: controllers at a declared rate under the real-time profile (spec 11.1-11.2; roadmap item 75).

A controller is a module, written in plain Da Ponte:

    @control(rate: 500 Hz, max_input_age: 20 ms) module shoulder {
        import std.control as control;
        export record State { last: Angle; }
        export record Input { target: Angle; measured: Angle; age: Time; }
        export record Step { state: State; command: Angle; }
        export const initial = State(last: 0 deg);
        export fn tick(state: State, input: Input) -> Step = ...;
        export fn on_stale(state: State) -> Step = ...;      // required when max_input_age is declared
        export const trial = control.run(inputs: [...]);     // ticks on the host, one per input
    }

The checker holds `tick` (and `on_stale`) and every function they call to the real-time profile: no
recursion, loops bounded by constants, no host or domain operations, and code the device backend can
compile. The declared rate is a request to the target, not a timing guarantee (11.2).
"""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "run": (("inputs", "any", True),), "controller": (),
    # closed-loop stability with a plant (roadmap item 176): see control_stability.py
    "inertia": (("inertia", "quantity", True), ("damping", "quantity", False)),
    "lag": (("tau", "time", True), ("gain", "scalar", False)),
    "stability": (("plant", "any", True), ("around", "any", True), ("measured", "text_literal", True),
                  ("command", "text_literal", True), ("min_gain_margin", "scalar", False),
                  ("min_phase_margin", "angle", False)),
}
T.NAMEABLE_OPAQUE.add("Plant")
T.OPAQUE_MEMBERS["Controller"] = {"rate": T.QType(units.dim(T=-1), units.FREQUENCY), "revision": T.TEXT,
                                  "report": T.TEXT}


class ControllerVal:
    """The controller artifact a deployment bundle names: its module, rate and content revision."""

    def __init__(self, module: str, rate: float, revision: str, max_age, on_stale: bool):
        self.module, self.rate, self.revision, self.max_age, self.on_stale = module, rate, revision, max_age, on_stale

    def report(self) -> str:
        stale = (f"; input older than {self.max_age * 1000:g} ms -> on_stale" if self.max_age is not None else "")
        return f"{self.module} rev {self.revision} at {self.rate:g} Hz (declared){stale}"

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "rate":
            return Q(self.rate, units.dim(T=-1), units.FREQUENCY, units.parse("Hz"))
        if name == "revision":
            return self.revision
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Controller({self.report()})"

    def daponte_key(self):
        return (self.module, self.rate, self.revision, self.max_age)
TEMPLATE = ("a @control module exports `initial` (its State) and "
            "`fn tick(state: State, input: Input) -> Step`, where Step is a record with a `state: State` field")


@dataclass
class ControlInfo:
    module: str
    rate: float
    tick: object  # Symbol
    initial: object  # Symbol
    on_stale: object | None
    max_age: float | None


# ------------------------------------------------------------------ checker


def _literal(ck, a, name: str, dim, what: str) -> float | None:
    from .syntax import QuantityLit

    arg = next((x for x in a.args if x.name == name), None)
    if arg is None:
        return None
    v = arg.value
    if isinstance(v, QuantityLit) and v.unit.dim == dim and v.value > 0:
        return units.to_si(v.value, v.unit)
    ck.diags.error("CONTROL_INVALID", f"@control({name}: …) must be a positive literal {what}", arg.span)
    return None


def _same_record(a, b) -> bool:
    return isinstance(a, T.RecordType) and isinstance(b, T.RecordType) and a.decl is b.decl


def _walk(x):
    if isinstance(x, list):
        for i in x:
            yield from _walk(i)
    elif is_dataclass(x) and not isinstance(x, type) and hasattr(x, "span"):
        yield x
        for f in fields(x):
            if not f.name.endswith("span"):
                yield from _walk(getattr(x, f.name))


def _constant(ck, e) -> bool:
    from .syntax import Binary, BoolLit, Member, Name, NumberLit, QuantityLit, Unary

    if isinstance(e, (NumberLit, QuantityLit, BoolLit)):
        return True
    if isinstance(e, (Name, Member)):
        sym = ck.resolved.get(id(e))
        if sym is not None:
            return sym.kind == "const"
        return isinstance(e, Member) and _constant(ck, e.obj)  # a field of a constant record
    if isinstance(e, Binary):
        return _constant(ck, e.left) and _constant(ck, e.right)
    if isinstance(e, Unary):
        return _constant(ck, e.operand)
    return False


def check_module(ck, scope) -> None:
    from .checker import StdFnRef
    from .syntax import Call, ForStmt, WhileStmt

    a = next(x for x in scope.node.annotations if x.name == "control")
    rate = _literal(ck, a, "rate", units.dim(T=-1), "frequency, e.g. 500 Hz")
    max_age = _literal(ck, a, "max_input_age", units.dim(T=1), "time, e.g. 20 ms")
    tick, initial = scope.members.get("tick"), scope.members.get("initial")
    span = scope.node.name_span
    if tick is None or tick.kind != "fn" or not tick.exported or initial is None or initial.kind != "const" \
            or not initial.exported:
        ck.diags.error("CONTROL_TICK_INVALID", f"controller {scope.name} has no exported tick and initial", span,
                       help=TEMPLATE)
        return
    state_t = initial.type
    step_t = tick.ret
    if T.is_error(state_t) or T.is_error(step_t) or any(T.is_error(t) for _, t, _ in tick.params):
        return  # reported where it is written: the controller's shape is not judged on top of that
    if len(tick.params) != 2 or not _same_record(tick.params[0][1], state_t) or not isinstance(step_t, T.RecordType) \
            or not _same_record(dict(step_t.fields).get("state"), state_t):
        ck.diags.error("CONTROL_TICK_INVALID", f"{scope.name}.tick does not have the controller's shape",
                       tick.node.name_span, notes=[f"initial is {state_t}", f"tick is fn {tick.name}("
                       + ", ".join(f"{n}: {t}" for n, t, _ in tick.params) + f") -> {step_t}"], help=TEMPLATE)
        return
    on_stale = scope.members.get("on_stale")
    if max_age is not None:
        input_t = tick.params[1][1]
        age = dict(input_t.fields).get("age") if isinstance(input_t, T.RecordType) else None
        if not (isinstance(age, T.QType) and age.dim == units.dim(T=1)):
            ck.diags.error("CONTROL_TICK_INVALID", "with max_input_age declared, the input record needs an "
                           "`age: Time` field (how old its newest data is)", tick.node.name_span)
            return
        if on_stale is None or on_stale.kind != "fn":
            ck.diags.error("CONTROL_STALE_UNHANDLED", f"controller {scope.name} declares max_input_age but says "
                           "nothing about what to do when its input is older", span,
                           help="export fn on_stale(state: State) -> Step (for example: hold the last command)")
            return
        if len(on_stale.params) != 1 or not _same_record(on_stale.params[0][1], state_t) \
                or not _same_record(on_stale.ret, step_t):
            ck.diags.error("CONTROL_TICK_INVALID", f"on_stale must be fn on_stale(state: {state_t}) -> {step_t}",
                           on_stale.node.name_span)
            return
    else:
        on_stale = None
    roots = [tick] + ([on_stale] if on_stale is not None else [])
    # ---- real-time profile (spec 11.2) over everything the tick can reach
    reach: list = []
    stack = list(roots)
    while stack:
        s = stack.pop()
        if s in reach:
            continue
        reach.append(s)
        stack += [d for d in ck.deps.get(s, ()) if d.kind == "fn"]
    errors = len(ck.diags.items)
    for s in reach:  # recursion: a reachable function that can reach itself
        seen, todo = set(), [d for d in ck.deps.get(s, ()) if d.kind == "fn"]
        while todo:
            d = todo.pop()
            if d is s:
                ck.diags.error("CONTROL_RECURSION", f"{s.name} can call itself, so the tick's running time has no "
                               "bound", s.node.name_span, help="write it as a loop with a constant bound")
                break
            if d not in seen:
                seen.add(d)
                todo += [x for x in ck.deps.get(d, ()) if x.kind == "fn"]
    for s in reach:
        for n in _walk(s.node.body):
            if isinstance(n, Call) and id(n) in ck.std_calls:
                ref = ck.node_types.get(id(n.callee))
                what = str(ref) if isinstance(ref, StdFnRef) else "a domain operation"
                ck.diags.error("CONTROL_HOST_CALL", f"{what} is a host operation; a control tick cannot call it",
                               n.span, notes=[f"reached from {scope.name}.tick through {s.name}"],
                               help="compute it before deployment and pass the result in as a constant or input")
            if isinstance(n, ForStmt):
                bound = n.high if n.items is None else n.items
                if bound is not None and not _constant(ck, bound):
                    ck.diags.error("CONTROL_LOOP_UNBOUNDED", "a loop in a control tick needs a constant bound",
                                   bound.span, help="e.g. const MAX = 8; for i in 0..MAX { ... }")
            if isinstance(n, WhileStmt):
                ck.diags.error("CONTROL_LOOP_UNBOUNDED", "a while loop in a control tick has no bound",
                               n.cond.span, help="loop over a constant range and break when done: "
                               "const MAX = 8; for i in 0..MAX { if done { break; } ... }")
    if len(ck.diags.items) == errors:
        from . import ir

        consts = [d for s in reach for d in ck.deps.get(s, ()) if d.kind == "const"]
        prog = ir.lower(ck, reach + consts, check_only=True)
        reported: set = set()
        for s in reversed(reach):  # the same cause shows in every caller: report it once
            if s.qualified in prog.skipped:
                reason, where = prog.skipped[s.qualified]
                if (reason, where.start, where.source.name) in reported:
                    continue
                reported.add((reason, where.start, where.source.name))
                ck.diags.error("CONTROL_NOT_COMPILABLE", f"{s.name} cannot run on a device: {reason}", where,
                               notes=[f"reached from {scope.name}.tick"])
    if len(ck.diags.items) == errors and rate is not None:
        ck.controllers[id(scope)] = ControlInfo(scope.name, rate, tick, initial, on_stale, max_age)


def _parts(ck, owner):
    scope = owner.scope if owner is not None else None
    while scope is not None and "control" not in scope.annotations:
        scope = scope.parent
    return scope


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn in ("inertia", "lag"):
        if fn == "inertia":
            arg, t = bound["inertia"]
            if isinstance(t, T.QType) and t.dim != units.dim(M=1, L=2):
                ck.diags.error("TYPE_UNIT_MISMATCH", f"inertia is a moment of inertia (kg*m^2), found {t}", arg.span,
                               help="write it as e.g. 0.004 [kg*m^2]")
                return T.ERROR
        if fn == "inertia" and "damping" in bound:
            arg, t = bound["damping"]
            if isinstance(t, T.QType) and t.dim != units.dim(M=1, L=2, T=-1):
                ck.diags.error("TYPE_UNIT_MISMATCH", f"damping is a torque per angular speed (N*m*s), found {t}",
                               arg.span, help="write it as e.g. 0.02 [N*m*s]")
                return T.ERROR
        return T.OpaqueType("Plant")
    if fn == "stability":
        scope = _parts(ck, ck.std_owner)
        tick = scope.members.get("tick") if scope is not None else None
        if tick is None or tick.kind != "fn":
            ck.diags.error("TYPE_MISMATCH", "control.stability belongs in a @control module with its tick", e.span)
            return T.ERROR
        ck._ensure_signature(tick)
        if len(tick.params) != 2:
            return T.ERROR
        pt = bound["plant"][1]
        if not (isinstance(pt, T.OpaqueType) and pt.kind == "Plant"):
            ck.diags.error("TYPE_MISMATCH", f"plant is control.inertia(...) or control.lag(...), found {pt}",
                           bound["plant"][0].span)
            return T.ERROR
        arg, at = bound["around"]
        got = ck._check_declared(tick.params[1][1], at, arg.span, allow_tol_transparent=True)
        if T.is_error(got):
            return T.ERROR
        for key, rec in (("measured", tick.params[1][1]), ("command", tick.ret)):
            name = bound[key][0].value.value
            fields = dict(getattr(rec, "fields", ()) or ())
            if not isinstance(fields.get(name), T.QType):
                have = ", ".join(n for n, t in fields.items() if isinstance(t, T.QType))
                ck.diags.error("TYPE_MISMATCH", f"{key}: '{name}' is not a number field of {rec} (its number fields: "
                               f"{have or 'none'})", bound[key][0].span)
                return T.ERROR
        return T.OpaqueType("TestResult")
    if fn == "controller":
        scope = _parts(ck, ck.std_owner)
        if scope is not None and ck.std_owner is not None:  # the artifact depends on the tick's code and data
            for name in ("tick", "on_stale", "initial"):
                if name in scope.members:
                    ck.deps.setdefault(ck.std_owner, set()).add(scope.members[name])
        return T.OpaqueType("Controller")
    scope = _parts(ck, ck.std_owner)
    tick = scope.members.get("tick") if scope is not None else None
    if tick is None or tick.kind != "fn":
        return T.ERROR  # check_module reports the missing tick
    ck._ensure_signature(tick)
    if len(tick.params) != 2:
        return T.ERROR
    arg, at = bound["inputs"]
    got = ck._check_declared(T.ArrayType(tick.params[1][1]), at, arg.span, allow_tol_transparent=True)
    return T.ERROR if T.is_error(got) else T.ArrayType(tick.ret)  # type: ignore[arg-type]


# ------------------------------------------------------------------ evaluator


def _invoke(ev, fn_sym, args: dict):
    return ev.run_body(fn_sym.node, dict(args), fn_sym)


def call(ev, fn: str, e, env, owner):
    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn in ("inertia", "lag"):
        from .control_stability import PlantVal
        from .evaluator import _fail

        if fn == "inertia":
            plant = PlantVal("inertia", a["inertia"].n, a["damping"].n if "damping" in a else 0.0)
        else:
            plant = PlantVal("lag", a["tau"].n, a["gain"].n if "gain" in a else 1.0)
        if plant.a <= 0 or plant.b < 0 or (fn == "lag" and plant.b == 0):
            raise _fail("CONTROL_INVALID", f"control.{fn}: the {'inertia' if fn == 'inertia' else 'time constant'} "
                        "must be positive and the " + ("damping" if fn == "inertia" else "gain") +
                        (" not negative" if fn == "inertia" else " positive"), e.span)
        return plant
    scope = _parts(ev.ck, owner)
    info: ControlInfo = ev.ck.controllers[id(scope)]
    if fn == "controller":
        import hashlib
        import json

        from .buildcache import inputs_of

        roots = [info.tick] + ([info.on_stale] if info.on_stale is not None else [])
        rev = hashlib.sha256(json.dumps(inputs_of(ev.ck, roots), sort_keys=True).encode()).hexdigest()[:12]
        cv = ControllerVal(info.module, info.rate, rev, info.max_age, info.on_stale is not None)
        cv.info = info  # the tick and its records, for firmware generation (std.firmware)
        return cv
    if fn == "stability":
        import math

        from .control_stability import analyse
        from .std_test import TestVal

        gm = a["min_gain_margin"].n if "min_gain_margin" in a else 2.0
        pm = math.degrees(a["min_phase_margin"].n) if "min_phase_margin" in a else 30.0
        status, text, _, _ = analyse(ev, info, a["plant"], a["around"], a["measured"], a["command"], gm, pm)
        return TestVal(status, text)
    state = ev.const(info.initial)
    names = [p.name for p in info.tick.node.params]  # type: ignore[attr-defined]
    steps = []
    for x in a["inputs"]:
        if info.max_age is not None and x.fields["age"].n > info.max_age:
            step = _invoke(ev, info.on_stale, {info.on_stale.node.params[0].name: state})  # type: ignore[attr-defined]
        else:
            step = _invoke(ev, info.tick, {names[0]: state, names[1]: x})
        state = step.fields["state"]
        steps.append(step)
    return steps
