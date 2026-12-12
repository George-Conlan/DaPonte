"""Turbomachinery meanline design (roadmap item 97): velocity triangles and stage performance.

Axial stages follow the repeating-stage relations (Dixon and Hall, "Fluid Mechanics and Thermodynamics of
Turbomachinery", ch. 5): with flow coefficient phi = Ca/U, loading psi = dh0/U^2 and reaction R, the absolute
swirl ahead of and behind the rotor is
    C_theta_in  = U (1 - R - psi/2),   C_theta_out = U (1 - R + psi/2)    (compressor: rotor adds swirl)
and for a turbine the rotor removes the same swirl in reverse. Angles are measured from the axial direction,
positive in the direction of rotation. Compressor blade rows are checked with the de Haller ratio W2/W1 (>= 0.72)
and Lieblein's diffusion factor (<= 0.6 with the stated solidity); turbines report flow turning and the
exit swirl. Centrifugal compressors use Euler work with the Stanitz slip factor 1 - 0.63 pi / Z and a power input
factor for disc friction and recirculation (Saravanamuttoo et al., "Gas Turbine Theory", ch. 4).
Meanline only: no blade-to-blade (cascade) flow, no secondary losses beyond the stated efficiency.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

CP_AIR, G_AIR = 1005.0, 1.4
CP_GAS, G_GAS = 1148.0, 4.0 / 3.0
R_GAS = 287.0


@dataclass(frozen=True)
class AxialStage:
    kind: str  # "compressor" | "turbine"
    rpm: float
    radius: float  # mean radius, m
    ca: float  # axial velocity, m/s
    psi: float
    reaction: float
    t_in: float  # stagnation temperature at stage inlet, K
    eta: float
    solidity: float
    stages: int

    @property
    def u(self) -> float:
        return self.rpm * 2 * math.pi / 60 * self.radius

    @property
    def phi(self) -> float:
        return self.ca / self.u

    def gas(self) -> tuple[float, float]:
        return (CP_AIR, G_AIR) if self.kind == "compressor" else (CP_GAS, G_GAS)

    def swirls(self) -> tuple[float, float]:
        """Absolute swirl velocities entering and leaving the rotor."""
        u, r, psi = self.u, self.reaction, self.psi
        lo, hi = u * (1 - r - psi / 2), u * (1 - r + psi / 2)
        return (lo, hi) if self.kind == "compressor" else (hi, lo)

    def angles(self) -> dict:
        """Absolute (alpha) and relative (beta) flow angles at rotor inlet and outlet, degrees from axial."""
        c1, c2 = self.swirls()
        u, ca = self.u, self.ca
        a = lambda ct: math.degrees(math.atan2(ct, ca))
        return {"alpha_in": a(c1), "alpha_out": a(c2), "beta_in": a(c1 - u), "beta_out": a(c2 - u)}

    def relative_speeds(self) -> tuple[float, float]:
        c1, c2 = self.swirls()
        return math.hypot(self.ca, c1 - self.u), math.hypot(self.ca, c2 - self.u)

    @property
    def work(self) -> float:
        """Specific work per stage, J/kg (absorbed by a compressor, delivered by a turbine)."""
        return self.psi * self.u ** 2

    def temperature_change(self) -> float:
        cp, _ = self.gas()
        return self.stages * self.work / cp

    def pressure_ratio(self) -> float:
        """Total-pressure ratio over all stages (> 1 for a compressor; expansion ratio p_in/p_out for a turbine)."""
        cp, g = self.gas()
        t, pr = self.t_in, 1.0
        for _ in range(self.stages):
            dt = self.work / cp
            if self.kind == "compressor":
                pr *= (1 + self.eta * dt / t) ** (g / (g - 1))
                t += dt
            else:
                base = 1 - dt / (self.eta * t)
                if base <= 0:
                    raise ValueError("the turbine stages extract more work than the gas holds at this temperature")
                pr *= base ** (-g / (g - 1))
                t -= dt
        return pr

    def de_haller(self) -> float:
        w1, w2 = self.relative_speeds()
        return w2 / w1

    def diffusion_factor(self) -> float:
        """Lieblein's diffusion factor for the rotor row."""
        w1, w2 = self.relative_speeds()
        c1, c2 = self.swirls()
        return 1 - w2 / w1 + abs(c2 - c1) / (2 * self.solidity * w1)

    def inlet_static_temp(self) -> float:
        cp, _ = self.gas()
        c1, _ = self.swirls()
        return self.t_in - (self.ca ** 2 + c1 ** 2) / (2 * cp)

    def inlet_relative_mach(self) -> float:
        _, g = self.gas()
        w1, _ = self.relative_speeds()
        return w1 / math.sqrt(g * R_GAS * self.inlet_static_temp())

    def problems(self) -> list[str]:
        out = []
        if self.kind == "compressor":
            if self.de_haller() < 0.72:
                out.append(f"de Haller ratio {self.de_haller():.3g} is below 0.72: the rotor diffuses too much "
                           "and is likely to stall")
            if self.diffusion_factor() > 0.6:
                out.append(f"diffusion factor {self.diffusion_factor():.3g} is above 0.6 at solidity "
                           f"{self.solidity:g}: expect high loss or stall")
        if self.inlet_relative_mach() > 1.3:
            out.append(f"rotor inlet relative Mach {self.inlet_relative_mach():.3g} is above 1.3: transonic losses "
                       "beyond a meanline model")
        if not -0.2 <= self.reaction <= 1.2:
            out.append(f"reaction {self.reaction:g} is outside the usual 0..1")
        return out

    def report(self) -> str:
        an = self.angles()
        w1, w2 = self.relative_speeds()
        pr = self.pressure_ratio()
        head = (f"{self.stages} axial {self.kind} stage{'s' if self.stages > 1 else ''}: blade speed {self.u:.4g} m/s, "
                f"phi {self.phi:.3g}, psi {self.psi:.3g}, reaction {self.reaction:.3g}; angles alpha "
                f"{an['alpha_in']:.1f} -> {an['alpha_out']:.1f} deg, beta {an['beta_in']:.1f} -> {an['beta_out']:.1f} deg; "
                f"W {w1:.4g} -> {w2:.4g} m/s; work {self.work / 1000:.4g} kJ/kg per stage; "
                f"{'pressure' if self.kind == 'compressor' else 'expansion'} ratio {pr:.4g} at efficiency {self.eta:g}; "
                f"rotor inlet relative Mach {self.inlet_relative_mach():.3g}")
        if self.kind == "compressor":
            head += f"; de Haller {self.de_haller():.3g}, diffusion factor {self.diffusion_factor():.3g}"
        p = self.problems()
        return head + ("; " + "; ".join(p) if p else "") + "; meanline model"


@dataclass(frozen=True)
class Centrifugal:
    rpm: float
    diameter: float  # impeller tip, m
    blades: int
    t_in: float
    eta: float
    power_input: float

    @property
    def tip_speed(self) -> float:
        return self.rpm * 2 * math.pi / 60 * self.diameter / 2

    @property
    def slip(self) -> float:
        return 1 - 0.63 * math.pi / self.blades

    @property
    def work(self) -> float:
        return self.power_input * self.slip * self.tip_speed ** 2

    def temperature_change(self) -> float:
        return self.work / CP_AIR

    def pressure_ratio(self) -> float:
        return (1 + self.eta * self.work / (CP_AIR * self.t_in)) ** (G_AIR / (G_AIR - 1))

    def problems(self) -> list[str]:
        out = []
        if self.tip_speed > 550:
            out.append(f"tip speed {self.tip_speed:.4g} m/s is above 550 m/s, beyond aluminium impellers (titanium "
                       "reaches about 600)")
        return out

    def report(self) -> str:
        p = self.problems()
        return (f"centrifugal compressor: tip speed {self.tip_speed:.4g} m/s, slip factor {self.slip:.3g} "
                f"({self.blades} blades, Stanitz), power input factor {self.power_input:g}, work "
                f"{self.work / 1000:.4g} kJ/kg, temperature rise {self.temperature_change():.4g} K, pressure ratio "
                f"{self.pressure_ratio():.4g} at efficiency {self.eta:g}" + ("; " + "; ".join(p) if p else "")
                + "; meanline model")
