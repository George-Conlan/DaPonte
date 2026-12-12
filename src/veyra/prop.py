"""Propellers by blade-element momentum theory (roadmap item 111).

Each blade is divided into annuli. On each the axial and swirl induction factors a and a' are iterated until the
blade-element forces (lift and drag of the local airfoil section at its angle of attack) match the momentum
balance of the annulus, with Prandtl's tip-loss factor F = (2/pi) acos(exp(-B (R - r) / (2 r sin phi)))
(Glauert; Adkins and Liebeck). Section lift is 2 pi (alpha - alpha0) up to a stated CLmax, then held there (a
crude post-stall model); drag is cd0 + k (cl - cl_min_drag)^2. Blade pitch is a constant geometric pitch distance
(a standard fixed-pitch propeller: blade angle atan(pitch / (2 pi r))) unless a collective offset is added.
Results: thrust, torque, shaft power, the coefficients CT, CP and the advance ratio J = V / (n D), and efficiency
T V / P. No compressibility at the tips (keep tip Mach below about 0.7), no blade bending, no slipstream effect on
the wing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Propeller:
    name: str
    diameter: float
    hub: float  # hub diameter
    blades: int
    pitch: float  # geometric pitch distance, m
    chord_root: float  # at the hub, m
    chord_tip: float
    alpha0: float = math.radians(-2)
    cl_max: float = 1.2
    cd0: float = 0.012
    k_drag: float = 0.01
    collective: float = 0.0  # added blade angle, rad

    def chord(self, r: float) -> float:
        rh, rt = self.hub / 2, self.diameter / 2
        return self.chord_root + (self.chord_tip - self.chord_root) * (r - rh) / (rt - rh)

    def beta(self, r: float) -> float:
        return math.atan(self.pitch / (2 * math.pi * r)) + self.collective

    def section(self, alpha: float) -> tuple[float, float]:
        cl = 2 * math.pi * (alpha - self.alpha0)
        cl = max(-self.cl_max, min(self.cl_max, cl))
        return cl, self.cd0 + self.k_drag * cl * cl

    def run(self, rpm: float, speed: float, rho: float = 1.225, n: int = 40) -> dict:
        omega = rpm * 2 * math.pi / 60
        R, rh = self.diameter / 2, self.hub / 2
        thrust = torque = 0.0
        for k in range(n):
            r = rh + (R - rh) * (k + 0.5) / n
            dr = (R - rh) / n
            c, beta = self.chord(r), self.beta(r)
            sigma = self.blades * c / (2 * math.pi * r)
            if speed <= 0.01:  # static thrust: no free stream, solve the annulus on its induced velocity
                vi, ap = self._static_inflow(r, c, beta, omega, sigma, R)
                va, vt = vi, omega * r * (1 - ap)
            else:
                a, ap = self._annulus(r, c, beta, omega, sigma, R, speed)
                va, vt = speed * (1 + a), omega * r * (1 - ap)
            phi = math.atan2(va, vt)
            w = math.hypot(va, vt)
            cl, cd = self.section(beta - phi)
            q = 0.5 * rho * w * w * c
            thrust += self.blades * q * (cl * math.cos(phi) - cd * math.sin(phi)) * dr
            torque += self.blades * q * (cl * math.sin(phi) + cd * math.cos(phi)) * r * dr
        power = torque * omega
        nrev = rpm / 60
        D = self.diameter
        return {"thrust": thrust, "torque": torque, "power": power,
                "ct": thrust / (rho * nrev ** 2 * D ** 4), "cp": power / (rho * nrev ** 3 * D ** 5),
                "j": speed / (nrev * D), "efficiency": thrust * speed / power if power > 0 and thrust > 0 else 0.0,
                "tip_mach": math.hypot(omega * R, speed) / 340.3}

    def _annulus(self, r, c, beta, omega, sigma, R, speed):
        """Axial and swirl induction (a, a') of one annulus in forward flight. The axial factor is found by
        bisection on the thrust balance (momentum thrust rises with a, blade thrust falls as the inflow angle
        grows), which stays robust where the classic fixed-point update fails on heavily loaded blades."""
        def state(a):
            ap = 0.0
            for _ in range(50):
                phi = math.atan2(speed * (1 + a), omega * r * (1 - ap))
                f_tip = self.blades * (R - r) / (2 * r * max(math.sin(phi), 1e-6))
                F = 2 / math.pi * math.acos(min(1.0, math.exp(-f_tip)))
                cl, cd = self.section(beta - phi)
                cy = cl * math.sin(phi) + cd * math.cos(phi)
                new = 1 / (4 * F * math.sin(phi) * math.cos(phi) / (sigma * cy) + 1) if abs(cy) > 1e-12 else 0.0
                new = max(-0.5, min(new, 0.5))
                if abs(new - ap) < 1e-12:
                    break
                ap = 0.5 * ap + 0.5 * new
            cx = cl * math.cos(phi) - cd * math.sin(phi)
            w2 = (speed * (1 + a)) ** 2 + (omega * r * (1 - ap)) ** 2
            # momentum thrust minus blade thrust, per unit radius and density
            return 4 * math.pi * r * speed ** 2 * (1 + a) * a * F - 0.5 * self.blades * w2 * c * cx, ap
        lo, hi = -0.3, 50.0
        g_lo = state(lo)[0]
        for _ in range(100):
            mid = 0.5 * (lo + hi)
            g = state(mid)[0]
            if (g > 0) == (g_lo > 0):
                lo, g_lo = mid, g
            else:
                hi = mid
        a = 0.5 * (lo + hi)
        return a, state(a)[1]

    def _static_inflow(self, r, c, beta, omega, sigma, R):
        """Hover-like annulus: induced velocity vi with dT = 4 pi r rho vi^2 F dr balanced against the blade force."""
        vi, ap = 0.05 * omega * r, 0.0
        for _ in range(300):
            vt = omega * r * (1 - ap)
            phi = math.atan2(vi, vt)
            f_tip = self.blades * (R - r) / (2 * r * max(math.sin(phi), 1e-6))
            F = 2 / math.pi * math.acos(min(1.0, math.exp(-f_tip)))
            cl, cd = self.section(beta - phi)
            w2 = vi * vi + vt * vt
            cx = cl * math.cos(phi) - cd * math.sin(phi)
            cy = cl * math.sin(phi) + cd * math.cos(phi)
            # momentum: 4 pi r vi^2 F = B c w^2 cx / 2  ->  vi^2 = sigma w^2 cx / (4 F)
            new_vi = math.sqrt(max(sigma * w2 * cx / (4 * max(F, 1e-6)), 0.0))
            new_ap = sigma * w2 * cy / (4 * max(F, 1e-6) * 2 * vi * omega * r) if vi > 0 else 0.0
            new_ap = max(0.0, min(new_ap, 0.5))
            if abs(new_vi - vi) < 1e-9:
                return new_vi, new_ap
            vi, ap = 0.5 * vi + 0.5 * new_vi, 0.5 * ap + 0.5 * new_ap
        return vi, ap


def ideal_efficiency(thrust: float, speed: float, diameter: float, rho: float = 1.225) -> float:
    """Froude's actuator-disc efficiency: the upper bound for any propeller."""
    area = math.pi * diameter ** 2 / 4
    tc = thrust / (0.5 * rho * speed * speed * area)
    return 2 / (1 + math.sqrt(1 + tc))
