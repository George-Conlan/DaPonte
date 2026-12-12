"""std.estimate: Kalman filters over sensor streams, with observability checks (spec 9.7; roadmap item 66).

Inside a `@sensor` module:

    import std.estimate as est;
    export const track = est.kalman(streams: [imu.log, encoder.log], model: "constant_velocity",
                                     process_noise: 5 [deg/s^2]);
    export const now = est.at(track, timestamp(1.2 s, clock: board));   // ok(Measurement with sigma) or err
    export const m = est.linear_model(states: ["angle", "rate", "bias"],
                                      F: [[1, 0.01, 0], [0, 1, 0], [0, 0, 1]], H: [[1, 0, 1]]);
    // -> error: "bias" is not observable (it is indistinguishable from angle in these measurements)

State and uncertainty: a Gaussian (mean and covariance) over the quantity (model "constant", a random
walk whose process_noise is a rate, e.g. deg/s) or the quantity and its rate ("constant_velocity", whose
process_noise is an acceleration). Measurement noise is each sensor's sigma. Every stream must measure
the same quantity on the same clock. The filter starts at the first reading with that sensor's variance
and, for the rate, a stated broad prior (range per second); missing or saturated readings are skipped.
An estimate cannot correct an unobservable state: more samples do not change that, so a linear model
whose observability matrix loses rank is refused, naming the states it cannot see.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "kalman": (("streams", "sensor_streams", True), ("model", "motion_model", True),
               ("process_noise", "quantity", True)),
    "at": (("estimate", "estimate", True), ("t", "timestamp", True)),
    "linear_model": (("states", "textlist", True), ("F", "matrix", True), ("H", "matrix", True)),
}


class EstimateError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


@dataclass
class LinearModelVal:
    states: list
    F: list
    H: list


@dataclass
class EstimateVal:
    model: str
    sensors: list
    unit_q: object  # a Q carrying the quantity's dim/kind/unit for results
    clock: object
    q: float  # process noise (SI)
    history: list = field(default_factory=list)  # (t, mean list, covariance list-of-lists) after each update
    used: int = 0
    skipped: int = 0


def _mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(len(b))) for j in range(len(b[0]))] for i in range(len(a))]


def _t(a):
    return [list(r) for r in zip(*a)]


def _add(a, b):
    return [[x + y for x, y in zip(r, s)] for r, s in zip(a, b)]


def _predict(model: str, x, P, dt: float, q: float):
    if model == "constant":
        return [x[0]], [[P[0][0] + q * q * dt]]
    F = [[1.0, dt], [0.0, 1.0]]
    Q = [[q * q * dt ** 4 / 4, q * q * dt ** 3 / 2], [q * q * dt ** 3 / 2, q * q * dt * dt]]
    xn = [x[0] + dt * x[1], x[1]]
    return xn, _add(_mat_mul(_mat_mul(F, P), _t(F)), Q)


def run(streams: list, model: str, q: float) -> EstimateVal:
    from .std_sensor import _saturated

    first = streams[0].sensor
    samples = []
    for st in streams:
        s = st.sensor
        if s.sigma is None:
            raise EstimateError("ESTIMATE_INVALID", f"{s.name} has no sigma, so its readings cannot be weighted",
                                help="give the sensor its measurement noise: sensor.define(..., sigma: ...)")
        for t, v in zip(st.times, st.values):
            samples.append((t + s.latency, t, v, s))  # (available at, taken at, value, sensor)
    samples.sort(key=lambda r: r[1])
    est = EstimateVal(model, [st.sensor.name for st in streams], first.lo, first.clock, q)
    x = P = None
    last_t = None
    for _, t, v, s in samples:
        if v is None or _saturated(s, v):
            est.skipped += 1
            continue
        r = s.sigma.n ** 2
        if x is None:
            span = s.hi.n - s.lo.n
            x = [v] if model == "constant" else [v, 0.0]
            P = [[r]] if model == "constant" else [[r, 0.0], [0.0, span * span]]  # broad prior on the rate
        else:
            x, P = _predict(model, x, P, t - last_t, q)
            y = v - x[0]
            S = P[0][0] + r
            K = [P[i][0] / S for i in range(len(x))]
            x = [x[i] + K[i] * y for i in range(len(x))]
            P = [[P[i][j] - K[i] * P[0][j] for j in range(len(x))] for i in range(len(x))]
        last_t = t
        est.used += 1
        est.history.append((t, list(x), [list(row) for row in P]))
    if not est.history:
        raise EstimateError("ESTIMATE_INVALID", "the streams hold no usable readings")
    return est


def at(est: EstimateVal, t: float):
    import bisect

    from .evaluator import Q
    from .timing import MeasVal, TimeVal

    times = [h[0] for h in est.history]
    i = bisect.bisect_right(times, t)
    if i == 0:
        return False, f"no estimate yet: the first usable reading is at {times[0]:g} s"
    t0, x, P = est.history[i - 1]
    x, P = _predict(est.model, x, P, t - t0, est.q)
    u = est.unit_q
    value = Q(x[0], u.dim, u.kind, u.unit)
    sigma = Q(math.sqrt(max(P[0][0], 0.0)), u.dim, u.kind, u.unit)
    return True, MeasVal(value, TimeVal(est.clock, Q(t, units.dim(T=1), None, units.lookup("s"))),
                         "estimate(" + " + ".join(est.sensors) + ")", f"kalman {est.model}", sigma, None)


def unobservable(states: list[str], F, H) -> list[str]:
    """States with a component in the unobservable subspace of (F, H)."""
    n = len(states)
    rows = []
    Fk = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for _ in range(n):
        rows += _mat_mul(H, Fk)
        Fk = _mat_mul(Fk, F)
    # null space of the observability matrix by Gaussian elimination
    m = [list(r) for r in rows]
    pivots, r = [], 0
    for c in range(n):
        piv = max(range(r, len(m)), key=lambda i: abs(m[i][c]), default=None)
        if piv is None or abs(m[piv][c]) < 1e-9:
            continue
        m[r], m[piv] = m[piv], m[r]
        m[r] = [v / m[r][c] for v in m[r]]
        for i in range(len(m)):
            if i != r and abs(m[i][c]) > 0:
                f = m[i][c]
                m[i] = [a - f * b for a, b in zip(m[i], m[r])]
        pivots.append(c)
        r += 1
        if r == len(m):
            break
    free = [c for c in range(n) if c not in pivots]
    hidden = set()
    for fc in free:  # one null-space vector per free column
        vec = [0.0] * n
        vec[fc] = 1.0
        for row, pc in zip(m, pivots):
            vec[pc] = -row[fc]
        hidden |= {states[i] for i, v in enumerate(vec) if abs(v) > 1e-9}
    return [s for s in states if s in hidden]


# ------------------------------------------------------------------ checker and evaluator hooks




def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .syntax import ArrayLit

    if fn == "kalman":
        arg = bound["streams"][0]
        sts = [ck.node_types.get(id(i)) for i in arg.value.items] if isinstance(arg.value, ArrayLit) else []
        sts = [s for s in sts if isinstance(s, T.SensorStreamType)]
        if not sts:
            return T.ERROR
        first = sts[0].sensor
        for item, st in zip(arg.value.items, sts):
            if st.sensor.elem.dim != first.elem.dim or st.sensor.elem.kind != first.elem.kind:
                ck.diags.error("TYPE_UNIT_MISMATCH", f"these streams measure different things ({first.elem} and "
                               f"{st.sensor.elem}); one estimate fuses one quantity", item.span)
                return T.ERROR
            if st.sensor.clock is not first.clock:
                ck.diags.error("CLOCK_MISMATCH", f"these streams run on clocks '{first.clock.name}' and "
                               f"'{st.sensor.clock.name}'; map one onto the other first", item.span)
                return T.ERROR
        model = bound["model"][0].value.value
        qt = bound["process_noise"][1]
        want = units.dim_mul(first.elem.dim, units.dim(T=-1 if model == "constant" else -2))
        if qt.dim != want:  # type: ignore[attr-defined]
            what = "a rate (quantity per second)" if model == "constant" else "an acceleration (quantity per second²)"
            ck.diags.error("TYPE_UNIT_MISMATCH", f"process_noise for the {model} model must be {what}, found {qt}",
                           bound["process_noise"][0].span)
            return T.ERROR
        return T.EstimateType(first.elem, first.clock)
    if fn == "at":
        est_t = bound["estimate"][1]
        tt = bound["t"][1]
        if tt.clock is not est_t.clock:  # type: ignore[attr-defined]
            ck.diags.error("CLOCK_MISMATCH", f"the estimate runs on clock '{est_t.clock.name}', not "  # type: ignore[attr-defined]
                           f"'{tt.clock.name}'", bound["t"][0].span)  # type: ignore[attr-defined]
            return T.ERROR
        return T.ResultType(T.MeasurementType(est_t.elem, est_t.clock), T.TEXT)  # type: ignore[attr-defined]
    return T.OpaqueType("LinearModel")


def call(ev, fn: str, e, env, owner):
    from .evaluator import ResVal, _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "kalman":
            return run(list(a["streams"]), a["model"], a["process_noise"].n)
        if fn == "at":
            ok, out = at(a["estimate"], a["t"].t.n)
            return ResVal(ok, out)
        states = list(a["states"])
        F = [[x.n for x in row] for row in a["F"]]
        H = [[x.n for x in row] for row in a["H"]]
        n = len(states)
        if len(F) != n or any(len(r) != n for r in F) or any(len(r) != n for r in H):
            raise EstimateError("ESTIMATE_INVALID", f"F must be {n} × {n} and H must have {n} columns for {n} states")
        hidden = unobservable(states, F, H)
        if hidden:
            raise EstimateError("ESTIMATE_UNOBSERVABLE", f"state(s) {', '.join(hidden)} cannot be told apart from "
                                "the measurements in this model, so no amount of data will estimate them",
                                help="add a measurement that sees them, or fix them as known constants")
        return LinearModelVal(states, F, H)
    except EstimateError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
