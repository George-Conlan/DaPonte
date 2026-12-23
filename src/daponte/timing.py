"""Clocks, timestamps, clock mappings and measurements (spec 6.6).

- A Timestamp is a time on a named clock (`clock board;`), counted from that clock's own zero.
  Timestamps on one clock subtract to a Time; on two clocks they cannot be combined until one
  is mapped onto the other with an explicit clock mapping (CLOCK_MISMATCH).
- clock_map(from: a, to: b, offset: o, drift: d) says t_b = t_a * (1 + d) + o.
- A Measurement keeps its value with when it was taken, which sensor took it, the calibration
  revision in force, and how uncertain it is: either `sigma` (one standard deviation, a
  statistical statement) or `bound` (a guaranteed ± interval). The two are not interchangeable.
"""

from __future__ import annotations

from dataclasses import dataclass

from .evaluator import ONE, Q, _fail, qadd, qdiv, qmul, qsub


@dataclass
class TimeVal:
    clock: object  # clock Symbol
    t: Q  # seconds since the clock's zero


@dataclass
class ClockMapVal:
    src: object
    dst: object
    offset: Q
    drift: Q  # dimensionless; t_dst = t_src * (1 + drift) + offset


@dataclass
class MeasVal:
    value: object
    at: TimeVal
    sensor: str
    calibration: str
    sigma: Q | None = None
    bound: Q | None = None


def _same_clock(a: TimeVal, b: TimeVal, span) -> None:
    if a.clock is not b.clock:  # the checker catches this; kept as a guard for values built dynamically
        raise _fail("CLOCK_MISMATCH", f"timestamps on clocks '{a.clock.name}' and '{b.clock.name}' "  # type: ignore[attr-defined]
                    "cannot be combined", span)


def binary(op: str, a, b, span):
    """Timestamp arithmetic. Static checking has already fixed which combinations are allowed."""
    if isinstance(a, TimeVal) and isinstance(b, TimeVal):
        _same_clock(a, b, span)
        if op == "-":
            return qsub(a.t, b.t)
        return {"<": a.t.n < b.t.n, "<=": a.t.n <= b.t.n, ">": a.t.n > b.t.n, ">=": a.t.n >= b.t.n,
                "==": a.t.n == b.t.n, "!=": a.t.n != b.t.n}[op]
    if isinstance(a, TimeVal):
        return TimeVal(a.clock, qadd(a.t, b) if op == "+" else qsub(a.t, b))
    return TimeVal(b.clock, qadd(a, b.t))  # duration + timestamp


def apply(m: ClockMapVal, ts: TimeVal) -> TimeVal:
    return TimeVal(m.dst, qadd(qmul(ts.t, qadd(ONE, m.drift)), m.offset))


def inverse(m: ClockMapVal, span) -> ClockMapVal:
    # t_src = (t_dst - offset) / (1 + drift) = t_dst * (1 + d') + o'
    k = qadd(ONE, m.drift)
    inv_k = qdiv(ONE, k, span)
    return ClockMapVal(m.dst, m.src, qsub(Q(0.0, m.offset.dim), qmul(m.offset, inv_k)), qsub(inv_k, ONE))
