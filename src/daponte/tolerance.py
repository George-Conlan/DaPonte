"""Tolerance analysis over linearized contributions (spec Section 6.8).

A toleranced value keeps, for every source tolerance, the pair
(effect when the source is at its lower limit, effect at its upper limit),
computed by forward-mode linearization at the nominal point.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Contribs = dict[str, tuple[float, float]]


def _prune(c: Contribs) -> Contribs:
    """Drop sources whose effect is exactly zero (e.g. multiplied by 0, or x - x)."""
    return {s: v for s, v in c.items() if v[0] != 0 or v[1] != 0}


def scale(c: Contribs, k: float) -> Contribs:
    if k == 0:
        return {}
    return {s: (lo * k, hi * k) for s, (lo, hi) in c.items()}


def add(a: Contribs, b: Contribs) -> Contribs:
    out = dict(a)
    for s, (lo, hi) in b.items():
        if s in out:
            olo, ohi = out[s]
            out[s] = (olo + lo, ohi + hi)
        else:
            out[s] = (lo, hi)
    return _prune(out)


@dataclass
class Share:
    source: str
    half_width: float
    rss_share: float


@dataclass
class Report:
    nominal: float
    wc_lower: float  # worst_case_linear lower deviation (≤ 0)
    wc_upper: float  # worst_case_linear upper deviation (≥ 0)
    rss_center_shift: float
    rss_half: float
    shares: list[Share]


# ------------------------------------------------------------------ interval method (spec 6.8)
# A value's enclosure [lo, hi] of every result the sources' bands can produce, by interval
# arithmetic. It is conservative: a source used twice is treated as two independent ones, so the
# enclosure can be much wider than reality (the "dependency problem"), but never narrower, up to
# floating-point rounding. None means "no enclosure": an operation on the way has no interval rule.

Interval = tuple[float, float] | None


def iv_add(a: Interval, b: Interval) -> Interval:
    return None if a is None or b is None else (a[0] + b[0], a[1] + b[1])


def iv_neg(a: Interval) -> Interval:
    return None if a is None else (-a[1], -a[0])


def iv_sub(a: Interval, b: Interval) -> Interval:
    return iv_add(a, iv_neg(b))


def iv_mul(a: Interval, b: Interval) -> Interval:
    if a is None or b is None:
        return None
    p = (a[0] * b[0], a[0] * b[1], a[1] * b[0], a[1] * b[1])
    return (min(p), max(p))


def iv_scale(a: Interval, k: float) -> Interval:
    return iv_mul(a, (k, k))


def iv_div(a: Interval, b: Interval) -> Interval:
    if a is None or b is None or b[0] <= 0 <= b[1]:
        return None  # the divisor's band reaches zero: no finite enclosure
    return iv_mul(a, (1 / b[1], 1 / b[0]))


def iv_sqrt(a: Interval) -> Interval:
    if a is None or a[0] < 0:
        return None
    return (math.sqrt(a[0]), math.sqrt(a[1]))


def iv_sin(a: Interval) -> Interval:
    if a is None:
        return None
    lo, hi = a
    if hi - lo >= 2 * math.pi:
        return (-1.0, 1.0)
    vals = [math.sin(lo), math.sin(hi)]
    # extremes of sin sit at pi/2 + k*pi; include every one inside the band
    for k in range(math.ceil((lo - math.pi / 2) / math.pi), math.floor((hi - math.pi / 2) / math.pi) + 1):
        vals.append(math.sin(math.pi / 2 + k * math.pi))
    return (min(vals), max(vals))


def iv_cos(a: Interval) -> Interval:
    return None if a is None else iv_sin((a[0] + math.pi / 2, a[1] + math.pi / 2))


def iv_abs(a: Interval) -> Interval:
    if a is None:
        return None
    lo, hi = a
    if lo >= 0:
        return a
    if hi <= 0:
        return (-hi, -lo)
    return (0.0, max(-lo, hi))


def iv_pow(a: Interval, k: float) -> Interval:
    if a is None:
        return None
    lo, hi = a
    if lo > 0:
        p = (lo**k, hi**k)
        return (min(p), max(p))
    if k == int(k) and k >= 0:
        if int(k) % 2 == 1:
            return (lo**k, hi**k)
        top = max(abs(lo), abs(hi)) ** k
        return (0.0 if lo <= 0 <= hi else min(abs(lo), abs(hi)) ** k, top)
    return None


def analyze(nominal: float, c: Contribs) -> Report:
    wc_lo = sum(min(lo, hi) for lo, hi in c.values())
    wc_hi = sum(max(lo, hi) for lo, hi in c.values())
    halves = {s: abs(hi - lo) / 2 for s, (lo, hi) in c.items()}
    shift = sum((lo + hi) / 2 for lo, hi in c.values())
    total_sq = sum(h * h for h in halves.values())
    rss = math.sqrt(total_sq)
    shares = [
        Share(s, h, (h * h / total_sq) if total_sq > 0 else 0.0)
        for s, h in sorted(halves.items(), key=lambda kv: -kv[1])
    ]
    return Report(nominal, wc_lo, wc_hi, shift, rss, shares)
