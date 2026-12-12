"""Suspension kinematics (roadmap item 103): a double wishbone (short-long arm) corner in 3D.

Coordinates: x forward, y outward from the car's centre line (the left corner), z up, origin on the ground
under the car's centre line, metres. Hardpoints:
- each wishbone pivots on two chassis points (front and rear) and carries one ball joint on the upright;
- the tie rod runs from a chassis (rack) point to a point on the upright;
- the wheel centre and the contact patch are fixed to the upright.
For a wheel travel (bump positive) the solver rotates the lower wishbone, finds the upper wishbone angle that
keeps the upright's ball-joint distance, then turns the upright about the kingpin axis until the tie rod's length
is kept. From the upright's pose it reports camber (negative = top in), toe (positive = toe-in, front of the
wheel toward the centre line), track change and the front-view roll centre: the line from the contact patch
through the instant centre of the two wishbones, where it crosses the centre line. Rigid links, ideal ball joints,
no bush compliance, no tyre deflection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


def _rot(axis: np.ndarray, ang: float) -> np.ndarray:
    a = axis / np.linalg.norm(axis)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(ang) * k + (1 - math.cos(ang)) * k @ k


def _root(f, lo: float, hi: float, n: int = 120) -> float:
    flo = f(lo)
    for _ in range(n):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return 0.5 * (lo + hi)


@dataclass(frozen=True)
class Corner:
    upper_front: tuple
    upper_rear: tuple
    upper_ball: tuple
    lower_front: tuple
    lower_rear: tuple
    lower_ball: tuple
    tie_inner: tuple
    tie_outer: tuple
    wheel_centre: tuple
    contact: tuple

    def p(self, name: str) -> np.ndarray:
        return np.array(getattr(self, name), dtype=float)

    def _swing(self, ball: str, front: str, rear: str, ang: float) -> np.ndarray:
        f, r, b = self.p(front), self.p(rear), self.p(ball)
        return f + _rot(r - f, ang) @ (b - f)

    def pose(self, lower_angle: float, rack: float = 0.0):
        """(rotation, translation) of the upright for a lower-wishbone angle and a rack travel (m, along y)."""
        lb0, ub0 = self.p("lower_ball"), self.p("upper_ball")
        lb = self._swing("lower_ball", "lower_front", "lower_rear", lower_angle)
        d0 = np.linalg.norm(ub0 - lb0)
        ua = _root(lambda a: np.linalg.norm(self._swing("upper_ball", "upper_front", "upper_rear", a) - lb) - d0,
                   -1.2, 1.2)
        ub = self._swing("upper_ball", "upper_front", "upper_rear", ua)
        # the rotation taking the old kingpin direction to the new one (shortest arc), about which steer turns
        k0, k1 = (ub0 - lb0) / d0, (ub - lb) / np.linalg.norm(ub - lb)
        axis = np.cross(k0, k1)
        s = np.linalg.norm(axis)
        base = _rot(axis, math.atan2(s, float(k0 @ k1))) if s > 1e-12 else np.eye(3)
        ti = self.p("tie_inner") + np.array([0.0, rack, 0.0])
        length = np.linalg.norm(self.p("tie_outer") - self.p("tie_inner"))

        def tie(psi: float) -> float:
            rr = _rot(k1, psi) @ base
            to = lb + rr @ (self.p("tie_outer") - lb0)
            return np.linalg.norm(to - ti) - length
        psi = _root(tie, -0.8, 0.8)
        rr = _rot(k1, psi) @ base
        return rr, lb - rr @ lb0

    def at(self, travel: float, rack: float = 0.0) -> dict:
        """The corner with the wheel centre moved `travel` up (bump) and the rack moved `rack` outward."""
        wc0 = self.p("wheel_centre")

        def height(a: float) -> float:
            r, t = self.pose(a, rack)
            return (r @ wc0 + t)[2] - (wc0[2] + travel)
        ang = _root(height, -0.6, 0.6)
        r, t = self.pose(ang, rack)
        spin0 = np.array([0.0, 1.0, 0.0])  # wheel spin axis, outward, at design (zero camber and toe assumed)
        spin = r @ spin0
        # negative camber (top of the wheel toward the car) tips the outward spin axis up: spin_z > 0
        camber = math.degrees(math.asin(max(-1.0, min(1.0, -spin[2]))))
        # toe-in (front of the wheel toward the centre line) swings the outward spin axis forward: spin_x > 0
        toe = math.degrees(math.atan2(spin[0], spin[1]))
        contact = r @ self.p("contact") + t
        lb = r @ self.p("lower_ball") + t
        ub = r @ self.p("upper_ball") + t
        return {"camber": camber, "toe": toe, "contact": contact, "lower_ball": lb, "upper_ball": ub,
                "wheel_centre": r @ wc0 + t}

    def roll_centre(self, travel: float = 0.0) -> float | None:
        """Front-view roll-centre height (m), None when the arms are parallel (instant centre at infinity)."""
        s = self.at(travel)
        # inner pivot axis in the front view: midpoint of the two pivots, projected onto y-z
        def line(front, rear, ball):
            pin = 0.5 * (self.p(front) + self.p(rear))
            return np.array([pin[1], pin[2]]), np.array([s[ball][1], s[ball][2]])
        (a1, b1), (a2, b2) = line("upper_front", "upper_rear", "upper_ball"), line("lower_front", "lower_rear", "lower_ball")
        d1, d2 = b1 - a1, b2 - a2
        den = d1[0] * d2[1] - d1[1] * d2[0]
        cp = np.array([s["contact"][1], s["contact"][2]])
        if abs(den) < 1e-12:
            # parallel arms: the contact-patch line runs parallel to them
            slope = d1[1] / d1[0] if abs(d1[0]) > 1e-12 else math.inf
            return cp[1] - slope * cp[0]
        t1 = ((a2[0] - a1[0]) * d2[1] - (a2[1] - a1[1]) * d2[0]) / den
        ic = a1 + t1 * d1
        if abs(ic[0] - cp[0]) < 1e-12:
            return None
        return cp[1] + (ic[1] - cp[1]) * (0 - cp[0]) / (ic[0] - cp[0])
