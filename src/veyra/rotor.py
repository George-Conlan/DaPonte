"""Rotordynamics (roadmap item 99): lateral whirl of a shaft with discs on bearings, a Campbell diagram and
critical speeds.

A finite-element rotor in the style of Friswell et al., "Dynamics of Rotating Machines" (2010): Euler-Bernoulli
shaft elements with consistent mass in two lateral planes (x and y; the shaft runs along z), rigid discs with
mass, diametral and polar inertia, and isotropic or orthotropic bearing springs with optional damping.
Discs couple the planes through gyroscopic moments proportional to the running speed. The quadratic eigenproblem

    M q'' + (C + Omega G) q' + K q = 0

is solved in state space at each speed. Each mode is classed as forward or backward whirl from the direction its
orbit turns at the node that moves most. A critical speed is where a forward-whirl frequency equals an engine
order times the running speed. Not modelled: shaft gyroscopics and rotary inertia (small next to discs), shear
deformation (Timoshenko), fluid-film bearing cross-coupling, and torsional or axial modes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass(frozen=True)
class Segment:
    length: float  # m
    outer: float  # diameter, m
    inner: float = 0.0


@dataclass(frozen=True)
class Disc:
    at: float  # m from the shaft's start
    mass: float
    polar: float  # kg m^2 about the spin axis
    diametral: float  # kg m^2 about a diameter


@dataclass(frozen=True)
class Bearing:
    at: float
    kxx: float
    kyy: float
    cxx: float = 0.0
    cyy: float = 0.0


@dataclass
class Rotor:
    segments: tuple
    discs: tuple
    bearings: tuple
    e: float  # Pa
    rho: float  # kg/m^3
    name: str = "rotor"
    elements_per_segment: int = 8

    @property
    def length(self) -> float:
        return sum(s.length for s in self.segments)

    def nodes(self) -> list:
        """Node positions: every element boundary plus every disc and bearing station."""
        xs, z = {0.0}, 0.0
        for s in self.segments:
            for k in range(1, self.elements_per_segment + 1):
                xs.add(round(z + s.length * k / self.elements_per_segment, 12))
            z += s.length
        for d in self.discs:
            xs.add(round(d.at, 12))
        for b in self.bearings:
            xs.add(round(b.at, 12))
        return sorted(xs)

    def segment_at(self, z: float) -> Segment:
        acc = 0.0
        for s in self.segments:
            if z <= acc + s.length + 1e-12:
                return s
            acc += s.length
        return self.segments[-1]

    def matrices(self):
        """M, K, C, G over DOFs [x, y, a = dx/dz, b = dy/dz] per node."""
        zs = self.nodes()
        n = 4 * len(zs)
        M, K, C, G = (np.zeros((n, n)) for _ in range(4))
        for i in range(len(zs) - 1):
            le = zs[i + 1] - zs[i]
            if le <= 0:
                continue
            s = self.segment_at(0.5 * (zs[i] + zs[i + 1]))
            area = math.pi / 4 * (s.outer ** 2 - s.inner ** 2)
            inertia = math.pi / 64 * (s.outer ** 4 - s.inner ** 4)
            ke = self.e * inertia / le ** 3 * np.array([[12, 6 * le, -12, 6 * le], [6 * le, 4 * le * le, -6 * le, 2 * le * le],
                                                        [-12, -6 * le, 12, -6 * le], [6 * le, 2 * le * le, -6 * le, 4 * le * le]])
            me = self.rho * area * le / 420 * np.array([[156, 22 * le, 54, -13 * le], [22 * le, 4 * le * le, 13 * le, -3 * le * le],
                                                        [54, 13 * le, 156, -22 * le], [-13 * le, -3 * le * le, -22 * le, 4 * le * le]])
            for plane in (0, 1):  # x with slope a, y with slope b
                idx = [4 * i + plane, 4 * i + 2 + plane, 4 * (i + 1) + plane, 4 * (i + 1) + 2 + plane]
                for r in range(4):
                    for c in range(4):
                        K[idx[r], idx[c]] += ke[r, c]
                        M[idx[r], idx[c]] += me[r, c]
        for d in self.discs:
            k = 4 * zs.index(round(d.at, 12))
            M[k, k] += d.mass
            M[k + 1, k + 1] += d.mass
            M[k + 2, k + 2] += d.diametral
            M[k + 3, k + 3] += d.diametral
            # gyroscopic coupling of the two slopes
            G[k + 2, k + 3] += d.polar
            G[k + 3, k + 2] -= d.polar
        for b in self.bearings:
            k = 4 * zs.index(round(b.at, 12))
            K[k, k] += b.kxx
            K[k + 1, k + 1] += b.kyy
            C[k, k] += b.cxx
            C[k + 1, k + 1] += b.cyy
        return M, K, C, G

    def modes(self, omega: float, count: int) -> list:
        """(frequency Hz, 'forward' | 'backward', damping ratio) of the lowest modes at running speed omega rad/s."""
        M, K, C, G = self.matrices()
        n = M.shape[0]
        minv = np.linalg.inv(M)
        a = np.zeros((2 * n, 2 * n))
        a[:n, n:] = np.eye(n)
        a[n:, :n] = -minv @ K
        a[n:, n:] = -minv @ (C + omega * G)
        vals, vecs = np.linalg.eig(a)
        out = []
        for lam, vec in zip(vals, vecs.T):
            if lam.imag <= 1e-6:
                continue
            q = vec[:n]
            node = int(np.argmax(np.abs(q[0::4]) ** 2 + np.abs(q[1::4]) ** 2))
            ux, uy = q[4 * node], q[4 * node + 1]
            # orbit x = Re(ux e^{i w t}), y = Re(uy e^{i w t}): counter-clockwise (with the spin about +z) means y
            # lags x by a quarter turn, uy = -i ux, so Im(conj(ux) uy) < 0
            turn = (np.conj(ux) * uy).imag
            kind = "forward" if turn < 0 else "backward"
            zeta = -lam.real / abs(lam)
            out.append((lam.imag / (2 * math.pi), kind, zeta))
        out.sort()
        # a repeated frequency (an isotropic rotor without gyroscopic splitting) has no preferred orbit: its two
        # eigenvectors are arbitrary mixes, so call one of the pair forward and the other backward
        i = 0
        while i + 1 < len(out):
            if abs(out[i + 1][0] - out[i][0]) <= 1e-7 * max(out[i][0], 1e-12):
                out[i], out[i + 1] = (out[i][0], "forward", out[i][2]), (out[i + 1][0], "backward", out[i + 1][2])
                i += 2
            else:
                i += 1
        return out[:count]


@dataclass
class Campbell:
    rotor: Rotor
    speeds: list  # rad/s
    table: list  # per speed: modes()
    orders: tuple
    criticals: list = field(default_factory=list)  # (speed rad/s, order, mode index)

    def report(self, operating: tuple | None = None) -> str:
        crit = ", ".join(f"{w * 60 / (2 * math.pi):.5g} rpm ({o}x)" for w, o, _ in self.criticals) or "none in range"
        top = self.speeds[-1] * 60 / (2 * math.pi)
        lo = ", ".join(f"{f:.4g} Hz {k}" for f, k, _ in self.table[0])
        hi = ", ".join(f"{f:.4g} Hz {k}" for f, k, _ in self.table[-1])
        return (f"{self.rotor.name}: critical speeds up to {top:.5g} rpm: {crit}; modes at rest: {lo}; at "
                f"{top:.5g} rpm: {hi}; Euler-Bernoulli shaft, rigid discs with gyroscopics, linear bearings "
                "(no cross-coupling)")


def campbell(rotor: Rotor, top: float, orders=(1,), count: int = 4, steps: int = 40) -> Campbell:
    speeds = [top * k / steps for k in range(steps + 1)]
    table = [rotor.modes(w, count) for w in speeds]
    crits = []
    for order in orders:
        nfwd = min(sum(1 for m in t if m[1] == "forward") for t in table)
        for j in range(nfwd):
            def gap(w, j=j):
                fw = [m[0] for m in rotor.modes(w, 2 * count) if m[1] == "forward"]
                return fw[j] * 2 * math.pi - order * w
            prev = gap(speeds[0])
            for k in range(1, len(speeds)):
                cur = gap(speeds[k])
                if prev > 0 >= cur:
                    lo, hi = speeds[k - 1], speeds[k]
                    for _ in range(50):
                        mid = 0.5 * (lo + hi)
                        lo, hi = (mid, hi) if gap(mid) > 0 else (lo, mid)
                    crits.append((0.5 * (lo + hi), order, j))
                prev = cur
    crits.sort()
    return Campbell(rotor, speeds, table, tuple(orders), crits)
