"""Single-zone four-stroke cycle model for std.engine (roadmap item 93).

The cylinder is one zone of ideal gas with constant ratio of specific heats `gamma`. From intake-valve closing
(bottom dead centre, crank angle -180 deg) to exhaust-valve opening (+180 deg) the first law is integrated in
crank angle (RK4, 0.25 deg):

    dp/dtheta = (gamma - 1) / V * (dQ_burn/dtheta - dQ_wall/dtheta) - gamma * p / V * dV/dtheta

Heat release follows a Wiebe function, x_b = 1 - exp(-a ((theta - start) / duration)^(m + 1)) with a = 5, m = 2,
of the fuel energy (trapped air, the volumetric efficiency `ve` of a full cylinder, / air-fuel ratio x lower heating value x combustion efficiency). Wall heat loss
uses Woschni's correlation (gas velocity 2.28 x mean piston speed plus the combustion term against the motored
pressure) on the head, piston crown and exposed liner, walls at `wall_temp`. Pumping work is (p_exhaust -
p_intake) x displacement. Torque and power follow for the whole engine. The model has no gas exchange
simulation, no knock or emissions, and a single gamma; it is an engineering estimate, and reports say so.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

R_AIR = 287.0
FUELS = {"gasoline": 44.0e6, "e85": 29.2e6, "methanol": 19.9e6, "diesel": 42.6e6}  # lower heating values, J/kg


@dataclass
class CycleVal:
    rpm: float
    compression: float
    thetas: list  # rad, -pi .. pi
    pressures: list  # Pa
    volumes: list  # m^3
    peak: float  # Pa
    peak_angle: float  # rad after top dead centre
    work: float  # J per cylinder per cycle, net indicated
    fuel_energy: float  # J per cylinder per cycle
    displacement: float  # m^3 per cylinder
    cylinders: int
    heat_loss: float  # J lost to the walls per cylinder per cycle
    rod_force: tuple  # (largest compression, largest tension) along the rod, N
    notes: list

    @property
    def imep(self) -> float:
        return self.work / self.displacement

    @property
    def efficiency(self) -> float:
        return self.work / self.fuel_energy

    @property
    def torque(self) -> float:
        return self.imep * self.displacement * self.cylinders / (4 * math.pi)

    @property
    def power(self) -> float:
        return self.torque * self.rpm * 2 * math.pi / 60

    def report(self) -> str:
        return (f"at {self.rpm:g} rpm, compression {self.compression:g}:1: peak pressure {self.peak / 1e5:.4g} bar at "
                f"{math.degrees(self.peak_angle):.3g} deg after TDC; IMEP {self.imep / 1e5:.4g} bar; indicated efficiency "
                f"{self.efficiency:.1%}; torque {self.torque:.4g} N m, power {self.power / 1000:.4g} kW (indicated, no "
                f"friction); wall heat loss {self.heat_loss / self.fuel_energy:.0%} of the fuel energy; rod force "
                f"{self.rod_force[0] / 1000:.4g} kN compression, {self.rod_force[1] / 1000:.4g} kN tension"
                + (f"; {'; '.join(self.notes)}" if self.notes else "")
                + "; single-zone model, constant gamma, Wiebe burn, Woschni walls: an engineering estimate")


def run(engine, rpm: float, compression: float, p_intake: float, t_intake: float, p_exhaust: float, afr: float,
        lhv: float, start: float, duration: float, heat_loss: bool, gamma: float, wall_temp: float = 450.0,
        combustion_eff: float = 0.98, ve: float = 0.9) -> CycleVal:
    from .std_engine import piston

    B, r, l = engine.bore, engine.r, engine.rod
    area = math.pi * B * B / 4
    vd = area * engine.stroke
    vc = vd / (compression - 1)
    omega = rpm * 2 * math.pi / 60
    sp = 2 * engine.stroke * rpm / 60  # mean piston speed, m/s

    def volume(th: float) -> tuple[float, float]:
        x, dx, _ = piston(th, r, l)
        return vc + area * (r + l - x), -area * dx

    th0 = -math.pi
    v0, _ = volume(th0)
    p0 = p_intake * ve  # an engine that fills to `ve` traps that share of the intake charge
    m_air = p0 * v0 / (R_AIR * t_intake)  # trapped fresh charge (p0 already carries the volumetric efficiency)
    q_fuel = m_air / afr * lhv * combustion_eff
    a_w, m_w = 5.0, 2.0

    def burn_rate(th: float) -> float:
        if th < start or duration <= 0:
            return 0.0
        z = (th - start) / duration
        if z > 3:
            return 0.0
        return q_fuel * a_w * (m_w + 1) / duration * z ** m_w * math.exp(-a_w * z ** (m_w + 1))

    def motored(th: float, v: float) -> float:
        return p0 * (v0 / v) ** gamma

    def dpdth(th: float, p: float) -> tuple[float, float]:
        v, dv = volume(th)
        qw = 0.0
        if heat_loss:
            t_gas = p * v / (m_air * (1 + 1 / afr) * R_AIR)
            w = 2.28 * sp + 3.24e-3 * vd * t_intake / (p0 * v0) * max(p - motored(th, v), 0.0)
            h = 3.26 * B ** -0.2 * (p / 1000) ** 0.8 * t_gas ** -0.55 * w ** 0.8
            exposed = 2 * area + math.pi * B * (v - vc) / area
            qw = h * exposed * (t_gas - wall_temp) / omega  # J per radian
        return (gamma - 1) / v * (burn_rate(th) - qw) - gamma * p / v * dv, qw

    step = math.radians(0.25)
    n = int(round(2 * math.pi / step))
    th, p = th0, p0
    thetas, pressures, volumes = [th], [p], [v0]
    work, lost = 0.0, 0.0
    for _ in range(n):
        k1, q1 = dpdth(th, p)
        k2, _ = dpdth(th + step / 2, p + step / 2 * k1)
        k3, _ = dpdth(th + step / 2, p + step / 2 * k2)
        k4, q4 = dpdth(th + step, p + step * k3)
        v_a, _ = volume(th)
        p_new = p + step / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        v_b, _ = volume(th + step)
        work += (p + p_new) / 2 * (v_b - v_a)
        lost += (q1 + q4) / 2 * step
        th, p = th + step, p_new
        thetas.append(th)
        pressures.append(p)
        volumes.append(v_b)
    work -= (p_exhaust - p_intake) * vd  # pumping loop
    k = max(range(len(pressures)), key=lambda i: pressures[i])
    # rod force along the rod: gas force on the piston plus the reciprocating inertia, over the closed cycle
    comp, tens = 0.0, 0.0
    for th_i, p_i in zip(thetas, pressures):
        _, _, ddx = piston(th_i, r, l)
        f_gas = (p_i - 101325.0) * area
        f_inertia = engine.recip * omega * omega * ddx  # pulls the piston outward at TDC (ddx < 0 there)
        s = r * math.sin(th_i) / l
        cos_phi = math.sqrt(max(1 - s * s, 1e-12))
        f = (f_gas + f_inertia) / cos_phi
        comp, tens = max(comp, f), max(tens, -f)
    # the exhaust stroke's top dead centre (no gas load) is where inertia alone stretches the rod most
    _, _, ddx0 = piston(0.0, r, l)
    tens = max(tens, -engine.recip * omega * omega * ddx0)
    notes = []
    if pressures[k] > 150e5:
        notes.append(f"peak pressure above 150 bar: check for knock and structural limits")
    return CycleVal(rpm, compression, thetas, pressures, volumes, pressures[k], thetas[k], work, q_fuel, vd,
                    len(engine.cylinders), lost, (comp, tens), notes)
