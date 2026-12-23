"""Drive cycles and energy (roadmap item 102): speed traces, road load, energy per km, range and fuel use.

A cycle is a speed trace: times and speeds, written in the source or read from a CSV file (official traces such as
the EPA's UDDS and HWFET are published as tables; Da Ponte reads them rather than bundling copies it cannot vouch
for). The trace is resampled at 1 s with linear interpolation; acceleration is the central difference.

At each step the wheels must supply F = m_eff a + road load (drag, rolling, grade). Positive F v is traction
energy; negative F v is braking energy. An electric car draws traction / efficiency from the battery and returns
regen x efficiency x braking; a fuel car burns traction / (engine efficiency x driveline efficiency) over the
fuel's lower heating value, plus idle fuel while stopped. Auxiliary power is drawn throughout. Steps where the
car cannot produce F (power, torque or grip) are counted as misses: the result says the car could not follow
the trace there. Engine maps and gear choices arrive with item 107; this is the energy bookkeeping they feed.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path

FUELS = {  # lower heating value J/kg, density kg/m^3
    "gasoline": (43.4e6, 745.0),
    "diesel": (42.8e6, 832.0),
    "e85": (29.2e6, 781.0),
}


@dataclass(frozen=True)
class Cycle:
    name: str
    times: tuple  # s
    speeds: tuple  # m/s

    def resampled(self, dt: float = 1.0) -> tuple[list, list]:
        t_end = self.times[-1]
        n = int(math.floor((t_end - self.times[0]) / dt)) + 1
        ts = [self.times[0] + k * dt for k in range(n)]
        vs, j = [], 0
        for t in ts:
            while j + 1 < len(self.times) - 1 and self.times[j + 1] < t:
                j += 1
            t0, t1 = self.times[j], self.times[j + 1]
            v0, v1 = self.speeds[j], self.speeds[j + 1]
            vs.append(v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t1 > t0 else v1)
        return ts, vs

    @property
    def distance(self) -> float:
        return sum(0.5 * (self.speeds[k] + self.speeds[k + 1]) * (self.times[k + 1] - self.times[k])
                   for k in range(len(self.times) - 1))


def check_trace(times: list, speeds: list) -> str | None:
    if len(times) < 2 or len(times) != len(speeds):
        return "a cycle needs at least two points, with as many speeds as times"
    if any(b <= a for a, b in zip(times, times[1:])):
        return "cycle times must increase"
    if any(v < 0 for v in speeds):
        return "cycle speeds are not negative"
    return None


def read_csv(path: Path, speed_scale: float) -> tuple[list, list]:
    """First column time (s), second column speed (in the stated unit); header rows and blank lines skipped."""
    ts, vs = [], []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.reader(f, delimiter="\t" if path.suffix == ".txt" else ","):
            cells = [c.strip() for c in row if c.strip()]
            if len(cells) < 2:
                continue
            try:
                t, v = float(cells[0]), float(cells[1])
            except ValueError:
                continue  # a header line
            ts.append(t)
            vs.append(v * speed_scale)
    return ts, vs


@dataclass
class DriveResult:
    car_name: str
    cycle: Cycle
    kind: str  # "electric" | "fuel"
    distance: float  # m
    duration: float  # s
    traction: float  # J at the wheels
    braking: float  # J at the wheels (positive number)
    source: float  # J drawn from the battery, or fuel energy
    fuel_mass: float  # kg (fuel cars)
    fuel_name: str
    misses: list  # times where the car could not follow
    notes: str
    power_trace: tuple = ()  # (times, battery power W) for electric drives

    @property
    def per_km(self) -> float:  # J per metre (Wh/km = J/m / 3.6)
        return self.source / self.distance

    def litres_per_100km(self) -> float:
        density = FUELS[self.fuel_name][1]
        return self.fuel_mass / density * 1000 / (self.distance / 1000) * 100

    def report(self) -> str:
        head = (f"{self.car_name} over {self.cycle.name}: {self.distance / 1000:.4g} km in {self.duration:.0f} s, "
                f"wheel energy {self.traction / 3.6e6:.4g} kWh out, {self.braking / 3.6e6:.4g} kWh braked; ")
        if self.kind == "electric":
            head += f"{self.per_km / 3.6:.4g} Wh/km from the battery"
        else:
            head += f"{self.litres_per_100km():.4g} L/100 km of {self.fuel_name}"
        if self.misses:
            head += (f"; could NOT follow the trace for {len(self.misses)} s (first at {self.misses[0]:.0f} s)")
        return head + "; " + self.notes


def drive(car, cycle: Cycle, kind: str, efficiency: float, regen: float, auxiliary: float,
          engine_efficiency: float, idle_fuel: float, fuel: str, dt: float = 1.0) -> DriveResult:
    ts, vs = cycle.resampled(dt)
    m_eff = car.mass * car.mass_factor
    traction = braking = source = fuel_mass = 0.0
    misses = []
    bat_power = []
    gears: dict = {}
    for k in range(len(ts)):
        v = vs[k]
        if 0 < k < len(ts) - 1:
            a = (vs[k + 1] - vs[k - 1]) / (2 * dt)
        elif k == 0:
            a = (vs[1] - vs[0]) / dt
        else:
            a = (vs[-1] - vs[-2]) / dt
        f = m_eff * a + (car.road_load(v) if v > 0 else 0.0)
        if f > 0 and v > 0:
            avail, _ = car.drive_force(v, a)
            if f > avail * 1.0001:
                misses.append(ts[k])
        p = f * v
        if p >= 0:
            traction += p * dt
        else:
            braking += -p * dt
        if kind == "electric":
            pb = (p / efficiency if p >= 0 else regen * efficiency * p) + auxiliary
            bat_power.append(pb)
            source += pb * dt
        elif car.powertrain is not None:
            pt = car.powertrain
            em = pt.engine
            if v <= 0:
                rate = em.fuel_rate(0.0, em.idle)
            elif f <= 0:
                # coasting or braking: fuel cut while the engine is turned above idle by the wheels
                g = pt.cruise_gear(v, 0.0)
                rate = 0.0 if g is not None else em.fuel_rate(0.0, em.idle)
            else:
                g = pt.cruise_gear(v, f)
                if g is None:  # beyond any gear: full load in the best gear (already counted as a miss)
                    _, k = pt.wheel_force(v)
                    n = max(pt.rpm(v, k), em.idle)
                    g = (k, n, em.max_torque(n))
                gears[g[0]] = gears.get(g[0], 0) + 1
                rate = em.fuel_rate(g[2], g[1])
            n_aux = em.idle if v <= 0 else max(em.idle, pt.rpm(v, len(pt.gearbox.ratios) - 1))
            rate += auxiliary / (em._interp(em.efficiency, n_aux) * em.lhv)
            fuel_mass += rate * dt
            source += rate * em.lhv * dt
        else:
            lhv = FUELS[fuel][0]
            e_fuel = (max(p, 0.0) / engine_efficiency + auxiliary / engine_efficiency) * dt
            if v == 0 and a == 0:
                e_fuel = idle_fuel * lhv * dt
            source += e_fuel
            fuel_mass += e_fuel / lhv
    if kind == "electric":
        notes = (f"battery-to-wheel efficiency {efficiency:g}, regeneration {regen:g} of braking energy, auxiliary "
                 f"{auxiliary:g} W; road load from the vehicle, 1 s steps")
    elif car.powertrain is not None:
        use = ", ".join(f"gear {k + 1} {n} s" for k, n in sorted(gears.items()))
        notes = (f"engine map from the cycle model with Heywood friction, Willans-line part load, fuel cut on "
                 f"overrun, highest workable gear ({use or 'none'}), auxiliary {auxiliary:g} W through the engine")
    else:
        notes = (f"engine efficiency {engine_efficiency:g} at the wheels, idle {idle_fuel * 1000:g} g/s, auxiliary "
                 f"{auxiliary:g} W through the engine; give the vehicle a powertrain for an engine map and gears")
    return DriveResult(car.name, cycle, kind, cycle.distance, ts[-1] - ts[0], traction, braking, source, fuel_mass,
                       fuel, misses, notes, (tuple(ts), tuple(bat_power)) if kind == "electric" else ())
