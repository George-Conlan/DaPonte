"""Combustion powertrains (roadmap item 107): an engine map from the cycle model, a gearbox and shift choice.

Engine map: at each speed of a grid the four-stroke cycle model (engine_cycle.py, wide open throttle) gives the
indicated torque and indicated efficiency. Friction (including pumping) follows Heywood's correlation for
spark-ignition engines, total FMEP in bar = 0.97 + 0.15 (N/1000) + 0.05 (N/1000)^2 ("Internal Combustion Engine
Fundamentals", ch. 13), so brake torque = indicated - friction. Part load follows a Willans line: fuel flow at a
brake torque T is (T + T_friction) w / (eta_indicated LHV): the engine keeps burning fuel to overcome friction,
which is why part-load efficiency is poor. Throttling's extra pumping loss beyond the friction correlation, knock,
and enrichment are not modelled.

Gearbox: ratios, a final drive, a single mesh efficiency, and the wheel radius. On the road the drive force at a
speed is the best gear's full-load torque at the wheel (with the engine held at idle speed through a slipping
clutch below it). Over a drive cycle the highest gear that keeps the engine above its lowest pulling speed and can
make the needed torque is chosen, which is close to how economical shifting works.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def fmep(rpm: float) -> float:
    """Pa, Heywood's SI-engine total friction mean effective pressure."""
    n = rpm / 1000
    return (0.97 + 0.15 * n + 0.05 * n * n) * 1e5


@dataclass(frozen=True)
class EngineMap:
    name: str
    rpms: tuple
    indicated: tuple  # N m at full load
    efficiency: tuple  # indicated efficiency at full load
    displacement: float  # m^3, whole engine
    lhv: float  # J/kg
    idle: float  # rpm
    redline: float  # rpm

    def _interp(self, table, rpm):
        r = self.rpms
        if rpm <= r[0]:
            return table[0]
        if rpm >= r[-1]:
            return table[-1]
        k = max(i for i in range(len(r) - 1) if r[i] <= rpm)
        f = (rpm - r[k]) / (r[k + 1] - r[k])
        return table[k] + f * (table[k + 1] - table[k])

    def friction(self, rpm: float) -> float:
        return fmep(rpm) * self.displacement / (4 * math.pi)

    def max_torque(self, rpm: float) -> float:
        return self._interp(self.indicated, rpm) - self.friction(rpm)

    def fuel_rate(self, torque: float, rpm: float) -> float:
        """kg/s at a brake torque (>= 0) and speed: the Willans line."""
        w = rpm * 2 * math.pi / 60
        return (max(torque, 0.0) + self.friction(rpm)) * w / (self._interp(self.efficiency, rpm) * self.lhv)

    def peak(self) -> tuple[float, float, float, float]:
        """(peak torque N m, at rpm, peak power W, at rpm) over the grid."""
        ts = [(self.max_torque(n), n) for n in self.rpms]
        ps = [(self.max_torque(n) * n * 2 * math.pi / 60, n) for n in self.rpms]
        (t, nt), (p, np_) = max(ts), max(ps)
        return t, nt, p, np_


@dataclass(frozen=True)
class Gearbox:
    ratios: tuple
    final: float
    efficiency: float
    wheel_radius: float


@dataclass(frozen=True)
class Powertrain:
    engine: EngineMap
    gearbox: Gearbox
    lug: float = 0.0  # lowest pulling speed, rpm (default 1.3 x idle)

    @property
    def lowest(self) -> float:
        return self.lug or 1.3 * self.engine.idle

    def rpm(self, v: float, gear: int) -> float:
        g = self.gearbox
        return v / g.wheel_radius * g.ratios[gear] * g.final * 60 / (2 * math.pi)

    def wheel_force(self, v: float) -> tuple[float, int]:
        """Best full-load wheel force at speed v and the gear giving it."""
        g = self.gearbox
        best = (0.0, 0)
        for k, ratio in enumerate(g.ratios):
            n = self.rpm(v, k)
            if n > self.engine.redline:
                continue
            n_eng = max(n, self.engine.idle)  # a slipping clutch holds the engine at idle below it
            f = self.engine.max_torque(n_eng) * ratio * g.final * g.efficiency / g.wheel_radius
            if f > best[0]:
                best = (f, k)
        return best

    def cruise_gear(self, v: float, force: float) -> tuple[int, float, float] | None:
        """(gear, engine rpm, engine torque) for a wheel force at speed v: the highest workable gear."""
        g = self.gearbox
        for k in range(len(g.ratios) - 1, -1, -1):
            n = self.rpm(v, k)
            if n < self.lowest or n > self.engine.redline:
                continue
            t = force * g.wheel_radius / (g.ratios[k] * g.final * g.efficiency) if force > 0 else 0.0
            if t <= self.engine.max_torque(n):
                return k, n, t
        return None


def build_map(engine, name: str, compression: float, redline: float, idle: float, lhv: float, cycle_kwargs: dict,
              step: float = 500.0) -> EngineMap:
    from .engine_cycle import run

    rpms = []
    n = max(1000.0, idle)
    while n < redline:
        rpms.append(n)
        n += step
    rpms.append(redline)
    ind, eff = [], []
    for n in rpms:
        c = run(engine, n, compression, **cycle_kwargs)
        ind.append(c.torque)
        eff.append(c.efficiency)
    disp = engine.displacement if hasattr(engine, "displacement") else c.displacement * c.cylinders
    return EngineMap(name, tuple(rpms), tuple(ind), tuple(eff), disp, lhv, idle, redline)
