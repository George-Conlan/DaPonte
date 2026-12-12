"""Computer and electronics systems (roadmap item 125): board-level signal integrity, copper, power delivery and
enclosure thermals.

- Microstrip impedance: Hammerstad and Jensen's closed form (with the thickness correction of Wheeler), accurate to
  about 1% for 0.1 < w/h < 10; stripline: Cohn's formula for a centred strip. Propagation delay from the effective
  permittivity, and the critical length beyond which a trace must be treated as a transmission line,
  l_crit = t_rise / (6 t_pd) (a common rule of thumb, stated as such).
- Trace current: IPC-2221's chart fit I = k dT^0.44 A^0.725 (A in square mils; k 0.048 outer, 0.024 inner).
- Power delivery: the target impedance Z = V x ripple / transient current; a decoupling network of capacitors
  (C, ESR, ESL each) in parallel with the regulator's output impedance is swept in frequency and compared with
  the target up to the stated bandwidth.
- Enclosure thermals: a fan's pressure-flow curve meets the system's resistance dP = k Q^2 at the operating
  point; the air warms by P / (rho cp Q) from inlet to outlet (components see air warmed by those upstream of
  them, in the listed order); junctions sit theta_ja x P above their local air. The system resistance k is an
  input (from a measurement, a fan vendor's estimate, or a future CFD run of the enclosure); internal-flow CFD
  is not part of this item.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

C0 = 299_792_458.0
ETA0 = 376.730313668


def microstrip(w: float, h: float, t: float, er: float) -> tuple[float, float]:
    """(Z0 ohm, effective permittivity) for a surface microstrip of width w over a dielectric of height h."""
    if t > 0:  # Wheeler's thickness correction: an equivalent wider strip
        dw = t / math.pi * math.log(4 * math.e / math.sqrt((t / h) ** 2 + (t / (w * math.pi + 1.1 * t * math.pi)) ** 2))
        w = w + dw * (1 + 1 / er) / 2
    u = w / h
    a = 1 + math.log((u ** 4 + (u / 52) ** 2) / (u ** 4 + 0.432)) / 49 + math.log(1 + (u / 18.1) ** 3) / 18.7
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    e_eff = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)
    f = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))
    z01 = ETA0 / (2 * math.pi) * math.log(f / u + math.sqrt(1 + (2 / u) ** 2))
    return z01 / math.sqrt(e_eff), e_eff


def stripline(w: float, b: float, t: float, er: float) -> float:
    """Z0 (ohm) of a strip centred between planes b apart (Cohn, with the IPC thickness approximation)."""
    return 60 / math.sqrt(er) * math.log(4 * b / (0.67 * math.pi * (0.8 * w + t)))


def delay_per_m(e_eff: float) -> float:
    return math.sqrt(e_eff) / C0


def critical_length(rise: float, e_eff: float) -> float:
    return rise / (6 * delay_per_m(e_eff))


def trace_current(width: float, thickness: float, temp_rise: float, internal: bool) -> float:
    """IPC-2221 current (A) for a trace (width and thickness in m) at a temperature rise (K)."""
    area_mil2 = (width / 25.4e-6) * (thickness / 25.4e-6)
    k = 0.024 if internal else 0.048
    return k * temp_rise ** 0.44 * area_mil2 ** 0.725


def width_for_current(current: float, thickness: float, temp_rise: float, internal: bool) -> float:
    k = 0.024 if internal else 0.048
    area_mil2 = (current / (k * temp_rise ** 0.44)) ** (1 / 0.725)
    return area_mil2 / (thickness / 25.4e-6) * 25.4e-6


@dataclass(frozen=True)
class Capacitor:
    c: float
    esr: float
    esl: float
    count: int = 1

    def z(self, f: float) -> complex:
        w = 2 * math.pi * f
        return (self.esr + 1j * (w * self.esl - 1 / (w * self.c))) / self.count


def pdn_impedance(caps: list, f: float, vrm_r: float, vrm_l: float) -> float:
    w = 2 * math.pi * f
    y = 1 / complex(vrm_r, w * vrm_l)
    for c in caps:
        y += 1 / c.z(f)
    return abs(1 / y)


def pdn_sweep(caps: list, f_lo: float, f_hi: float, vrm_r: float, vrm_l: float, n: int = 400) -> list:
    out = []
    for k in range(n):
        f = f_lo * (f_hi / f_lo) ** (k / (n - 1))
        out.append((f, pdn_impedance(caps, f, vrm_r, vrm_l)))
    return out


def fan_operating_point(flows: list, pressures: list, k: float) -> tuple[float, float]:
    """Intersection of a fan curve (piecewise linear, falling) with dP = k Q^2: (Q m^3/s, dP Pa)."""
    def g(q):
        if q <= flows[0]:
            p = pressures[0]
        elif q >= flows[-1]:
            p = pressures[-1]
        else:
            j = max(i for i in range(len(flows) - 1) if flows[i] <= q)
            p = pressures[j] + (pressures[j + 1] - pressures[j]) * (q - flows[j]) / (flows[j + 1] - flows[j])
        return p - k * q * q
    lo, hi = flows[0], flows[-1]
    if g(hi) > 0:
        return hi, k * hi * hi
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if g(mid) > 0 else (lo, mid)
    q = 0.5 * (lo + hi)
    return q, k * q * q


def air_rise(power: float, flow: float, rho: float = 1.16, cp: float = 1007.0) -> float:
    return power / (rho * cp * flow)
