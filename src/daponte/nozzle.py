"""Quasi-one-dimensional nozzle flow (roadmap item 96): the theory compressible CFD is checked against.

Isentropic area-Mach relation, the normal shock relations, and the classic regimes of a convergent-divergent
nozzle fed from a reservoir at p0, T0 and exhausting into a back pressure pb (Anderson, "Modern Compressible
Flow", ch. 5): fully subsonic, a normal shock standing in the divergent part, over-expanded, design, and
under-expanded. Inviscid, adiabatic, one-dimensional; real nozzles separate before the shock reaches the exit.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def area_ratio(m: float, g: float) -> float:
    """A / A* for Mach m."""
    return (1 / m) * ((2 / (g + 1)) * (1 + (g - 1) / 2 * m * m)) ** ((g + 1) / (2 * (g - 1)))


def mach_from_area(ar: float, g: float, supersonic: bool) -> float:
    if ar < 1 - 1e-12:
        raise ValueError("an area below the sonic area")
    if ar <= 1 + 1e-12:
        return 1.0
    lo, hi = (1.0, 100.0) if supersonic else (1e-9, 1.0)
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        # area ratio falls with Mach below 1, rises above 1
        if (area_ratio(mid, g) > ar) == supersonic:
            hi = mid
        else:
            lo = mid
    return 0.5 * (lo + hi)


def p_ratio(m: float, g: float) -> float:
    """p / p0, isentropic."""
    return (1 + (g - 1) / 2 * m * m) ** (-g / (g - 1))


def shock(m1: float, g: float) -> tuple[float, float]:
    """Mach behind a normal shock and the total-pressure ratio p02/p01."""
    m2 = math.sqrt((1 + (g - 1) / 2 * m1 * m1) / (g * m1 * m1 - (g - 1) / 2))
    p2p1 = 1 + 2 * g / (g + 1) * (m1 * m1 - 1)
    p02p01 = p2p1 * p_ratio(m2, g) ** -1 * p_ratio(m1, g)
    return m2, p02p01


@dataclass
class NozzleFlow:
    regime: str  # subsonic | shock in nozzle | over-expanded | design | under-expanded
    shock_area: float | None  # area where the normal shock stands (None if none inside)
    exit_mach: float
    exit_pressure: float
    mass_flow_per_area: float  # kg/s per m^2 of throat (choked) or of the throat if not choked
    p0: float
    t0: float
    g: float
    r: float
    throat: float
    exit: float

    def profile(self, areas, converging) -> list[tuple[float, float]]:
        """(Mach, static pressure) at stations of area `areas[i]`; converging[i] is True upstream of the throat."""
        g, out = self.g, []
        choked = self.regime != "subsonic"
        if not choked:
            # one subsonic isentropic flow whose exit pressure is pb: the sonic area exceeds the throat
            astar = self.exit / area_ratio(self.exit_mach, g)
        for a, conv in zip(areas, converging):
            if not choked:
                m = mach_from_area(a / astar, g, False)
                out.append((m, self.p0 * p_ratio(m, g)))
                continue
            if conv:
                m = mach_from_area(a / self.throat, g, False)
                out.append((m, self.p0 * p_ratio(m, g)))
            elif self.shock_area is None or a <= self.shock_area:
                m = mach_from_area(a / self.throat, g, True)
                out.append((m, self.p0 * p_ratio(m, g)))
            else:
                m1 = mach_from_area(self.shock_area / self.throat, g, True)
                _, pr = shock(m1, g)
                astar2 = self.throat / pr
                m = mach_from_area(a / astar2, g, False)
                out.append((m, self.p0 * pr * p_ratio(m, g)))
        return out


def solve(p0: float, t0: float, pb: float, throat: float, exit: float, g: float = 1.4, r: float = 287.0) -> NozzleFlow:
    """The flow in a convergent-divergent nozzle with throat and exit areas (any consistent unit)."""
    if not (p0 > 0 and t0 > 0 and 0 < pb and throat > 0 and exit >= throat):
        raise ValueError("pressures, temperature and areas must be positive, and the exit no smaller than the throat")
    if pb >= p0:
        raise ValueError("the back pressure is not below the supply pressure: nothing flows out")
    ar = exit / throat
    m_sub = mach_from_area(ar, g, False)
    m_sup = mach_from_area(ar, g, True)
    p_sub = p0 * p_ratio(m_sub, g)  # the highest back pressure that still chokes the throat
    p_sup = p0 * p_ratio(m_sup, g)  # design exit pressure
    m2, pr = shock(m_sup, g)
    p_exit_shock = p0 * pr * p_ratio(m2, g)  # shock standing exactly at the exit
    choked_flow = throat * p0 / math.sqrt(r * t0) * math.sqrt(g) * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1)))
    if pb >= p_sub:
        m_e = math.sqrt(2 / (g - 1) * ((p0 / pb) ** ((g - 1) / g) - 1))
        astar = exit / area_ratio(m_e, g)
        flow = astar * p0 / math.sqrt(r * t0) * math.sqrt(g) * (2 / (g + 1)) ** ((g + 1) / (2 * (g - 1)))
        return NozzleFlow("subsonic", None, m_e, pb, flow / throat, p0, t0, g, r, throat, exit)
    if pb > p_exit_shock:
        # find the shock area where the exit pressure after the shock equals pb
        lo, hi = throat * (1 + 1e-9), exit
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            m1 = mach_from_area(mid / throat, g, True)
            _, prs = shock(m1, g)
            me = mach_from_area(exit / (throat / prs), g, False)
            pe = p0 * prs * p_ratio(me, g)
            if pe > pb:  # a weak shock (near the throat) leaves too much pressure: move it downstream
                lo = mid
            else:
                hi = mid
        sa = 0.5 * (lo + hi)
        m1 = mach_from_area(sa / throat, g, True)
        _, prs = shock(m1, g)
        me = mach_from_area(exit / (throat / prs), g, False)
        return NozzleFlow("shock in nozzle", sa, me, pb, choked_flow / throat, p0, t0, g, r, throat, exit)
    regime = "design" if abs(pb - p_sup) <= 0.01 * p_sup else ("over-expanded" if pb > p_sup else "under-expanded")
    return NozzleFlow(regime, None, m_sup, p_sup, choked_flow / throat, p0, t0, g, r, throat, exit)
