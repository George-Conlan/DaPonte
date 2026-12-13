"""Composite laminates (roadmap item 110): classical laminate theory and Tsai-Wu first-ply failure.

A ply is orthotropic: E1, E2, G12, nu12 and strengths Xt, Xc, Yt, Yc, S. The laminate's ABD matrices come from
the transformed reduced stiffnesses of each ply (Jones, "Mechanics of Composite Materials", ch. 4). Under running
loads N (force per width) and moments M (moment per width) the mid-plane strains and curvatures give each ply's
strain at its top and bottom, then its stresses along the fibre (1) and across it (2). Tsai-Wu's index
F1 s1 + F2 s2 + F11 s1^2 + F22 s2^2 + F66 t12^2 + 2 F12 s1 s2 (F12 = -1/2 sqrt(F11 F22)) reaches 1 at failure; the
first-ply failure factor is the load multiplier that brings the worst ply to 1. Linear elastic, no free-edge
stresses, no progressive failure after the first ply.

Typical ply data for a carbon/epoxy (AS4/3501-6 class) is included and labelled approximate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Ply:
    name: str
    e1: float
    e2: float
    g12: float
    nu12: float
    xt: float
    xc: float
    yt: float
    yc: float
    s: float
    thickness: float

    def q(self) -> np.ndarray:
        nu21 = self.nu12 * self.e2 / self.e1
        d = 1 - self.nu12 * nu21
        return np.array([[self.e1 / d, self.nu12 * self.e2 / d, 0], [self.nu12 * self.e2 / d, self.e2 / d, 0],
                         [0, 0, self.g12]])

    def tsai_wu(self, s1: float, s2: float, t12: float) -> float:
        f1, f2 = 1 / self.xt - 1 / self.xc, 1 / self.yt - 1 / self.yc
        f11, f22, f66 = 1 / (self.xt * self.xc), 1 / (self.yt * self.yc), 1 / self.s ** 2
        f12 = -0.5 * math.sqrt(f11 * f22)
        return f1 * s1 + f2 * s2 + f11 * s1 * s1 + f22 * s2 * s2 + f66 * t12 * t12 + 2 * f12 * s1 * s2


CARBON = Ply("carbon/epoxy (AS4/3501-6 class, approximate)", 142e9, 10.3e9, 7.2e9, 0.27, 2280e6, 1440e6, 57e6, 228e6,
             71e6, 0.125e-3)


def _t(theta: float) -> np.ndarray:
    """Stress transformation from laminate (x, y) to ply (1, 2) axes."""
    c, s = math.cos(theta), math.sin(theta)
    return np.array([[c * c, s * s, 2 * s * c], [s * s, c * c, -2 * s * c], [-s * c, s * c, c * c - s * s]])


def qbar(ply: Ply, theta: float) -> np.ndarray:
    t = _t(theta)
    r = np.diag([1.0, 1.0, 2.0])
    return np.linalg.inv(t) @ ply.q() @ r @ t @ np.linalg.inv(r)


@dataclass(frozen=True)
class Laminate:
    ply: Ply
    angles: tuple  # rad, bottom to top

    @property
    def thickness(self) -> float:
        return self.ply.thickness * len(self.angles)

    def z(self) -> list:
        h = self.thickness
        return [-h / 2 + k * self.ply.thickness for k in range(len(self.angles) + 1)]

    def abd(self) -> np.ndarray:
        A, B, D = np.zeros((3, 3)), np.zeros((3, 3)), np.zeros((3, 3))
        z = self.z()
        for k, th in enumerate(self.angles):
            qb = qbar(self.ply, th)
            A += qb * (z[k + 1] - z[k])
            B += qb * (z[k + 1] ** 2 - z[k] ** 2) / 2
            D += qb * (z[k + 1] ** 3 - z[k] ** 3) / 3
        return np.block([[A, B], [B, D]])

    def engineering(self) -> tuple[float, float, float, float]:
        """Effective in-plane (Ex, Ey, Gxy, nu_xy) of the laminate."""
        a = np.linalg.inv(self.abd()[:3, :3]) * self.thickness
        return 1 / a[0, 0], 1 / a[1, 1], 1 / a[2, 2], -a[0, 1] / a[0, 0]

    def ply_stresses(self, loads: np.ndarray) -> list:
        """(ply index, angle, z, s1, s2, t12) at every ply's bottom and top surface."""
        strains = np.linalg.solve(self.abd(), loads)
        e0, kap = strains[:3], strains[3:]
        out = []
        z = self.z()
        for k, th in enumerate(self.angles):
            for zz in (z[k], z[k + 1]):
                eps = e0 + zz * kap
                sx = qbar(self.ply, th) @ eps
                s1, s2, t12 = _t(th) @ sx
                out.append((k, th, zz, s1, s2, t12))
        return out

    def first_ply_failure(self, loads: np.ndarray) -> tuple[float, int, float]:
        """(load factor at first-ply failure, ply index, angle)."""
        best = (math.inf, -1, 0.0)
        for k, th, _, s1, s2, t12 in self.ply_stresses(loads):
            p = self.ply
            f1, f2 = 1 / p.xt - 1 / p.xc, 1 / p.yt - 1 / p.yc
            f11, f22, f66 = 1 / (p.xt * p.xc), 1 / (p.yt * p.yc), 1 / p.s ** 2
            f12 = -0.5 * math.sqrt(f11 * f22)
            a = f11 * s1 * s1 + f22 * s2 * s2 + f66 * t12 * t12 + 2 * f12 * s1 * s2  # quadratic part
            b = f1 * s1 + f2 * s2  # linear part
            if a <= 0 and b <= 0:
                continue
            lam = (-b + math.sqrt(b * b + 4 * a)) / (2 * a) if a > 0 else 1 / b
            # plies that fail together (a symmetric laminate's mirrored plies) are a tie, kept as the first: the
            # last digits of the solve differ between computers
            if lam < best[0] * (1 - 1e-9):
                best = (lam, k, th)
        return best


def plate_buckling(e: float, nu: float, t: float, b: float, k: float = 4.0) -> float:
    """Critical compressive stress of a long simply supported plate of width b: k pi^2 E / (12 (1 - nu^2)) (t/b)^2."""
    return k * math.pi ** 2 * e / (12 * (1 - nu * nu)) * (t / b) ** 2
