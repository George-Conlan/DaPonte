"""Electric traction motors (roadmap item 105): a permanent-magnet synchronous machine in the d-q frame.

Steady state, per phase peak quantities (amplitude-invariant Park transform):
    v_d = R i_d - w L_q i_q,    v_q = R i_q + w (L_d i_d + psi),    T = 1.5 p (psi i_q + (L_d - L_q) i_d i_q)
with w the electrical speed (pole pairs x mechanical speed). Limits: current |i| <= I_max (the inverter's or the
winding's peak phase current) and voltage |v| <= V_dc / sqrt(3) (space-vector modulation). Below base speed the
most torque comes from maximum torque per ampere (MTPA); above it, field weakening pushes i_d negative to stay
inside the voltage limit. The envelope is found by searching the current angle on the current-limit circle and,
where the voltage limit binds, on the voltage ellipse.

Losses: copper 1.5 R |i|^2, iron k_fe w_m^1.5 |psi_d|^2 (a stated Steinmetz-like coefficient; 0 unless given),
and mechanical drag c_m w_m. Efficiency at a torque and speed uses the lowest-current operating point that makes
the torque inside both limits. Temperature rise, saturation (constant inductances), and magnetic FEA are not
modelled; a FEMM or Elmer adapter for 2D cross-sections is a later addition.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Pmsm:
    name: str
    pole_pairs: int
    flux: float  # Wb, magnet flux linkage (peak per phase)
    ld: float  # H
    lq: float  # H
    resistance: float  # ohm per phase
    max_current: float  # A peak phase
    iron: float = 0.0  # W per (rad/s)^1.5 per Wb^2
    drag: float = 0.0  # W per rad/s

    def torque(self, i_d: float, i_q: float) -> float:
        return 1.5 * self.pole_pairs * (self.flux * i_q + (self.ld - self.lq) * i_d * i_q)

    def voltage(self, i_d: float, i_q: float, wm: float) -> float:
        we = self.pole_pairs * wm
        vd = self.resistance * i_d - we * self.lq * i_q
        vq = self.resistance * i_q + we * (self.ld * i_d + self.flux)
        return math.hypot(vd, vq)

    def losses(self, i_d: float, i_q: float, wm: float) -> float:
        psi_d = self.ld * i_d + self.flux
        psi = math.hypot(psi_d, self.lq * i_q)
        return (1.5 * self.resistance * (i_d * i_d + i_q * i_q) + self.iron * abs(wm) ** 1.5 * psi * psi
                + self.drag * abs(wm))

    def max_torque(self, wm: float, vmax: float, n: int = 721) -> tuple[float, float, float]:
        """(torque, i_d, i_q) at mechanical speed wm with phase-voltage limit vmax."""
        best = (0.0, 0.0, 0.0)
        # candidates: every current angle and magnitude on a grid; the best feasible torque wins
        for k in range(n):
            gamma = math.pi / 2 + (math.pi / 2) * k / (n - 1)  # i_d <= 0, i_q >= 0
            lo, hi = 0.0, self.max_current
            if self.voltage(hi * math.cos(gamma), hi * math.sin(gamma), wm) > vmax:
                # largest current magnitude at this angle inside the voltage limit
                if self.voltage(0.0, 0.0, wm) > vmax:
                    continue
                for _ in range(60):
                    mid = 0.5 * (lo + hi)
                    lo, hi = (mid, hi) if self.voltage(mid * math.cos(gamma), mid * math.sin(gamma), wm) <= vmax else (lo, mid)
                mag = lo
            else:
                mag = hi
            i_d, i_q = mag * math.cos(gamma), mag * math.sin(gamma)
            t = self.torque(i_d, i_q)
            if t > best[0]:
                best = (t, i_d, i_q)
        return best

    def operating_point(self, torque: float, wm: float, vmax: float, n: int = 721) -> tuple[float, float] | None:
        """The lowest-current (i_d, i_q) giving `torque` (>= 0) at speed wm within both limits."""
        best = None
        for k in range(n):
            gamma = math.pi / 2 + (math.pi / 2) * k / (n - 1)
            c, s = math.cos(gamma), math.sin(gamma)
            # torque at magnitude m along this angle: 1.5 p (psi s m + (ld - lq) c s m^2): solve for m
            a = 1.5 * self.pole_pairs * (self.ld - self.lq) * c * s
            b = 1.5 * self.pole_pairs * self.flux * s
            if abs(a) < 1e-15:
                if b <= 0:
                    continue
                m = torque / b
            else:
                disc = b * b + 4 * a * torque
                if disc < 0:
                    continue
                roots = [r for r in ((-b + math.sqrt(disc)) / (2 * a), (-b - math.sqrt(disc)) / (2 * a)) if r >= 0]
                if not roots:
                    continue
                m = min(roots)
            if m > self.max_current * (1 + 1e-9):
                continue
            i_d, i_q = m * c, m * s
            if self.voltage(i_d, i_q, wm) > vmax * (1 + 1e-9):
                continue
            if best is None or m < math.hypot(*best):
                best = (i_d, i_q)
        return best

    def efficiency(self, torque: float, wm: float, vmax: float) -> float | None:
        op = self.operating_point(torque, wm, vmax)
        if op is None:
            return None
        p_out = torque * wm
        if p_out <= 0:
            return 0.0
        return p_out / (p_out + self.losses(op[0], op[1], wm))

    def base_speed(self, vmax: float) -> float:
        """Mechanical speed (rad/s) where the full-current MTPA operating point reaches the voltage limit: above it
        the full torque needs field weakening."""
        _, i_d, i_q = self.max_torque(0.0, math.inf)
        lo, hi = 0.0, 1e6
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if self.voltage(i_d, i_q, mid) <= vmax else (lo, mid)
        return lo
