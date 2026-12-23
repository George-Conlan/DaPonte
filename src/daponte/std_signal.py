"""std.signal: rate-typed signals, events and latency budgets (spec 6.9; roadmap item 74).

    import std.signal as sig;
    export const raw = sig.source("glove.raw", sample: 0 deg, rate: 120 Hz, latency: 4 ms, max_age: 30 ms);
    export const fast = sig.resample(raw, to: 500 Hz, policy: "hold_last");     // Signal<Angle, 500 Hz>
    export const cmd = sig.stage(fast, name: "retarget", latency: 2 ms);
    export const budget = sig.latency_budget(from: raw, to: cmd, deadline: 25 ms);

The rate is part of the type (`Signal<Angle, 500 Hz>`), so connecting signals of different rates is
SIGNAL_RATE_MISMATCH; the only way across is an explicit resample, whose policy states the delay it adds.
`Event<T>` is an aperiodic stream; `sig.sample` and `sig.events` convert explicitly.

Budgets add up *declared* latencies: each stage's own, plus the delay a resampling policy can add (one
input period for hold_last and linear, none for decimate; one output period for sampling events). A
passing budget is labelled "declared". It is not a measured value and not a worst-case bound (spec 11.2).
"""

from __future__ import annotations

from . import typesys as T
from . import units

HZ = units.dim(T=-1)
TIME = units.dim(T=1)
POLICIES = {
    "hold_last": "repeats the newest input sample: adds up to one input period of age",
    "linear": "interpolates between samples: waits for the next input, adding one input period",
    "decimate": "keeps every n-th input sample: adds no delay, needs a whole-number ratio and may alias",
}

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "source": (("name", "text", True), ("sample", "any", True), ("rate", "frequency", True),
               ("latency", "time", False), ("max_age", "time", False)),
    "event": (("name", "text", True), ("sample", "any", True), ("latency", "time", False),
              ("max_age", "time", False)),
    "stage": (("input", "stream", True), ("name", "text", True), ("latency", "time", True),
              ("output", "any", False)),
    "resample": (("input", "signal", True), ("to", "frequency", True), ("policy", "text_literal", True)),
    "sample": (("input", "event", True), ("rate", "frequency", True)),
    "events": (("input", "signal", True),),
    "latency_budget": (("from", "stream", True), ("to", "stream", True), ("deadline", "time", True)),
}

T.OPAQUE_MEMBERS["LatencyBudget"] = {"total": T.QType(TIME), "deadline": T.QType(TIME), "label": T.TEXT,
                                     "report": T.TEXT}


class SignalVal:
    """A stream between runtime components: its declared rate, the stage that produced it and its parent."""

    def __init__(self, name: str, sample, rate: float | None, latency: float, max_age: float | None,
                 parent: "SignalVal | None" = None, note: str = ""):
        self.name = name
        self.sample = sample
        self.rate = rate
        self.latency = latency  # declared delay this stage adds, s
        self.max_age = max_age
        self.parent = parent
        self.note = note

    def total(self) -> float:
        return self.latency + (self.parent.total() if self.parent is not None else 0.0)

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "rate":
            return Q(self.rate or 0.0, HZ, units.FREQUENCY, units.parse("Hz"))
        if name == "latency":
            return Q(self.total(), TIME, None, units.parse("ms"))
        if name == "max_age":
            from .evaluator import OptVal
            return OptVal(self.max_age is not None, Q(self.max_age, TIME, None, units.parse("ms"))
                          if self.max_age is not None else None)
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        what = f"Signal({self.name}, {self.rate:g} Hz" if self.rate is not None else f"Event({self.name}"
        return f"{what}, declared latency {self.total() * 1000:.4g} ms)"

    def daponte_key(self):
        return (self.name, self.rate, self.latency, self.max_age,
                self.parent.daponte_key() if self.parent is not None else None)


class BudgetVal:
    def __init__(self, stages: list, total: float, deadline: float):
        self.stages = stages  # [(name, latency s, note)]
        self.total = total
        self.deadline = deadline
        self.label = "declared"

    def report(self) -> str:
        parts = ", ".join(f"{n} {s * 1000:.3g} ms" + (f" ({w})" if w else "") for n, s, w in self.stages)
        return (f"{self.total * 1000:.4g} ms of {self.deadline * 1000:.4g} ms ({self.label}): {parts or 'no stages'}")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name in ("total", "deadline"):
            return Q(getattr(self, name), TIME, None, units.parse("ms"))
        if name == "label":
            return self.label
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"LatencyBudget({self.report()})"

    def daponte_key(self):
        return (tuple(self.stages), self.total, self.deadline)


# ------------------------------------------------------------------ checker


def literal_rate(ck, arg) -> float | None:
    """A signal's rate is part of its type, so it must be a literal frequency."""
    from .syntax import QuantityLit

    v = arg.value
    if isinstance(v, QuantityLit) and v.unit.dim == HZ and v.value > 0:
        return units.to_si(v.value, v.unit)
    ck.diags.error("SIGNAL_RATE_NOT_CONSTANT", "a signal's rate is part of its type, so write it as a positive "
                   "number with a frequency unit, e.g. 500 Hz", arg.span)
    return None


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn in ("source", "event"):
        elem = bound["sample"][1]
        if isinstance(elem, T.SignalType):
            ck.diags.error("TYPE_MISMATCH", "a signal carries values, not other signals", bound["sample"][0].span)
            return T.ERROR
        if isinstance(elem, T.QType):
            elem = elem.widened()
        if fn == "event":
            return T.SignalType(elem, None)
        rate = literal_rate(ck, bound["rate"][0])
        return T.ERROR if rate is None else T.SignalType(elem, rate)
    if fn == "stage":
        inp = bound["input"][1]
        elem = bound["output"][1] if "output" in bound else inp.elem  # type: ignore[attr-defined]
        if isinstance(elem, T.QType):
            elem = elem.widened()
        return T.SignalType(elem, inp.rate)  # type: ignore[attr-defined]
    if fn == "resample":
        inp: T.SignalType = bound["input"][1]  # type: ignore[assignment]
        policy = bound["policy"][0].value.value
        if policy not in POLICIES:
            ck.diags.error("TYPE_MISMATCH", f"policy must be one of: {', '.join(POLICIES)}", bound["policy"][0].span,
                           notes=[f"{k}: {v}" for k, v in POLICIES.items()])
            return T.ERROR
        rate = literal_rate(ck, bound["to"][0])
        if rate is None:
            return T.ERROR
        if policy == "decimate":
            ratio = inp.rate / rate  # type: ignore[operator]
            if ratio < 1 or abs(ratio - round(ratio)) > 1e-9:
                ck.diags.error("SIGNAL_RESAMPLE_INVALID", f"decimate keeps every n-th sample, so {inp.rate:g} Hz can "
                               f"only go down by a whole number (not to {rate:g} Hz)", bound["to"][0].span,
                               help='use policy: "hold_last" or "linear"')
                return T.ERROR
        return T.SignalType(inp.elem, rate)
    if fn == "sample":
        rate = literal_rate(ck, bound["rate"][0])
        return T.ERROR if rate is None else T.SignalType(bound["input"][1].elem, rate)  # type: ignore[attr-defined]
    if fn == "events":
        return T.SignalType(bound["input"][1].elem, None)  # type: ignore[attr-defined]
    return T.OpaqueType("LatencyBudget")


# ------------------------------------------------------------------ evaluator


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def secs(k):
        return a[k].n if k in a else None

    if fn == "source":
        return SignalVal(a["name"], a["sample"], a["rate"].n, secs("latency") or 0.0, secs("max_age"), None, "source")
    if fn == "event":
        return SignalVal(a["name"], a["sample"], None, secs("latency") or 0.0, secs("max_age"), None, "source")
    if fn == "stage":
        if a["latency"].n < 0:
            raise _fail("SIGNAL_RESAMPLE_INVALID", "a stage cannot have negative latency", e.span)
        inp = a["input"]
        return SignalVal(a["name"], a.get("output", inp.sample), inp.rate, a["latency"].n, None, inp, "")
    if fn == "resample":
        inp, rate, policy = a["input"], a["to"].n, a["policy"]
        delay = 0.0 if policy == "decimate" else 1.0 / inp.rate
        return SignalVal(f"resample {policy} {inp.rate:g}→{rate:g} Hz", inp.sample, rate, delay, None, inp,
                         POLICIES[policy].split(":")[0])
    if fn == "sample":
        inp, rate = a["input"], a["rate"].n
        return SignalVal(f"sample at {rate:g} Hz", inp.sample, rate, 1.0 / rate, None, inp,
                         "an event waits up to one output period")
    if fn == "events":
        inp = a["input"]
        return SignalVal(f"events of {inp.name}", inp.sample, None, 0.0, None, inp, "")
    src, dst, deadline = a["from"], a["to"], a["deadline"].n
    stages = []
    s = dst
    while s is not None and s is not src:
        stages.append((s.name, s.latency, s.note))
        s = s.parent
    if s is None:
        raise _fail("LATENCY_PATH_INVALID", f"{dst.name} is not produced from {src.name}, so there is no path to "
                    "budget", e.span, help="name a signal that the 'to' signal was built from")
    stages.reverse()
    total = sum(x[1] for x in stages)
    budget = BudgetVal(stages, total, deadline)
    if total > deadline:
        raise _fail("LATENCY_BUDGET_EXCEEDED", f"declared latencies from {src.name} to {dst.name} add up to "
                    f"{total * 1000:.4g} ms, over the {deadline * 1000:.4g} ms deadline", e.span,
                    notes=[f"{n}: {x * 1000:.3g} ms" + (f" ({w})" if w else "") for n, x, w in stages],
                    help="shorten a stage, raise a rate, or change the deadline")
    return budget
