"""Battery packs (roadmap item 104): cells, series-parallel packs, an equivalent-circuit model and heat.

A cell is an open-circuit voltage curve against state of charge, an internal resistance that rises in the cold
(Arrhenius, activation energy 20 kJ/mol unless stated), a capacity, a mass, and current and voltage limits.
The default OCV curves for NMC and LFP chemistries are typical shapes, scaled to the stated nominal voltage, and
are labelled approximate: real designs pass the supplier's curve (`ocv:`). A pack of S cells in series and P in
parallel has S x OCV, resistance R S / P, capacity P x cell capacity; cells are assumed balanced and equal.

Under a power demand P the current solves P = (OCV - I R) I, so I = (OCV - sqrt(OCV^2 - 4 R P)) / (2 R); the
largest power is OCV^2 / (4 R), limited further by the cells' current limit and minimum voltage. Heat is I^2 R
(reversible entropic heat is not modelled). Over a drive cycle the pack's charge and temperature are stepped in
time with a lumped thermal model: cell heat capacity and a thermal conductance to a coolant held at a stated
temperature. Single resistance only: no RC pairs, so transient sag is the steady-state value.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

R_GAS = 8.314

# normalized OCV shapes: (state of charge, voltage / nominal)
OCV = {
    "nmc": [(0.0, 3.00 / 3.65), (0.05, 3.35 / 3.65), (0.1, 3.47 / 3.65), (0.2, 3.56 / 3.65), (0.4, 3.65 / 3.65),
            (0.6, 3.78 / 3.65), (0.8, 3.95 / 3.65), (0.9, 4.06 / 3.65), (1.0, 4.18 / 3.65)],
    "lfp": [(0.0, 2.50 / 3.25), (0.05, 3.05 / 3.25), (0.1, 3.18 / 3.25), (0.3, 3.24 / 3.25), (0.6, 3.27 / 3.25),
            (0.9, 3.32 / 3.25), (0.97, 3.40 / 3.25), (1.0, 3.55 / 3.25)],
}
OCV_SOURCE = "typical OCV shape for the chemistry, scaled to the nominal voltage (approximate)"


@dataclass(frozen=True)
class Cell:
    name: str
    capacity: float  # coulombs
    nominal: float  # V
    resistance: float  # ohm at 25 degC
    mass: float  # kg
    max_current: float  # A
    min_voltage: float  # V
    curve: tuple  # ((soc, V), ...)
    activation: float = 20e3  # J/mol, internal-resistance temperature sensitivity
    heat_capacity: float = 1000.0  # J/(kg K)
    curve_source: str = OCV_SOURCE

    def ocv(self, soc: float) -> float:
        pts = self.curve
        soc = min(max(soc, pts[0][0]), pts[-1][0])
        for (s0, v0), (s1, v1) in zip(pts, pts[1:]):
            if s0 <= soc <= s1:
                return v0 + (v1 - v0) * (soc - s0) / (s1 - s0) if s1 > s0 else v1
        return pts[-1][1]

    def r_at(self, temp: float) -> float:
        return self.resistance * math.exp(self.activation / R_GAS * (1 / temp - 1 / 298.15))


@dataclass(frozen=True)
class Pack:
    cell: Cell
    series: int
    parallel: int
    overhead: float = 1.0  # pack mass / cell mass (housing, busbars, cooling)

    @property
    def capacity(self) -> float:
        return self.cell.capacity * self.parallel

    def ocv(self, soc: float) -> float:
        return self.cell.ocv(soc) * self.series

    def resistance(self, temp: float = 298.15) -> float:
        return self.cell.r_at(temp) * self.series / self.parallel

    @property
    def energy(self) -> float:
        """Nominal energy, J: capacity x nominal voltage."""
        return self.capacity * self.cell.nominal * self.series

    @property
    def mass(self) -> float:
        return self.cell.mass * self.series * self.parallel * self.overhead

    @property
    def cells(self) -> int:
        return self.series * self.parallel

    def current_for(self, power: float, soc: float, temp: float = 298.15) -> float | None:
        """Pack current for a power draw (discharge > 0, charge < 0), or None beyond the deliverable power."""
        e, r = self.ocv(soc), self.resistance(temp)
        disc = e * e - 4 * r * power
        if disc < 0:
            return None
        return (e - math.sqrt(disc)) / (2 * r)

    def max_power(self, soc: float, temp: float = 298.15) -> tuple[float, str]:
        e, r = self.ocv(soc), self.resistance(temp)
        limits = [(e * e / (4 * r), "matched load (half the voltage lost inside)")]
        i_max = self.cell.max_current * self.parallel
        limits.append(((e - i_max * r) * i_max, "cell current limit"))
        v_min = self.cell.min_voltage * self.series
        if e > v_min:
            i_v = (e - v_min) / r
            limits.append((v_min * i_v, "cell minimum voltage"))
        return min(limits)


@dataclass
class RunResult:
    soc_end: float
    min_voltage: float
    peak_temp: float  # K
    heat: float  # J
    energy_out: float  # J at the terminals
    shortfall: list  # times when the pack could not deliver the power asked
    empty_at: float | None


def run(pack: Pack, times: list, powers: list, soc0: float, coolant: float, conductance: float,
        temp0: float | None = None) -> RunResult:
    """Step the pack through a power trace (W, discharge positive), lumped thermal per cell."""
    soc, temp = soc0, temp0 if temp0 is not None else coolant
    c_th = pack.cell.mass * pack.cell.heat_capacity  # per cell
    vmin, tmax, heat, eout = math.inf, temp, 0.0, 0.0
    short, empty = [], None
    for k in range(len(times) - 1):
        dt = times[k + 1] - times[k]
        p = powers[k]
        i = pack.current_for(p, soc, temp)
        if i is None:
            short.append(times[k])
            i = pack.ocv(soc) / (2 * pack.resistance(temp))  # the most it can give
        v = pack.ocv(soc) - i * pack.resistance(temp)
        if v < pack.cell.min_voltage * pack.series or abs(i) > pack.cell.max_current * pack.parallel * 1.0001:
            short.append(times[k])
        vmin = min(vmin, v)
        q = i * i * pack.resistance(temp)
        heat += q * dt
        eout += v * i * dt
        soc -= i * dt / pack.capacity
        if soc <= 0 and empty is None:
            empty = times[k + 1]
        q_cell = q / pack.cells
        temp += (q_cell - conductance * (temp - coolant)) * dt / c_th
        tmax = max(tmax, temp)
    return RunResult(soc, vmin, tmax, heat, eout, sorted(set(short)), empty)
