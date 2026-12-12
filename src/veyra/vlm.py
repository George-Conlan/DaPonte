"""Aircraft aerodynamics by the vortex-lattice method (roadmap item 108).

Lifting surfaces are trapezoidal panels (root and tip chords, leading-edge sweep, dihedral, twist, incidence),
mirrored about the aircraft's plane of symmetry unless they are a vertical fin. Each panel carries a horseshoe
vortex: a bound segment on its quarter chord and two trailing legs running downstream to infinity, parallel to
the body x axis (the small-angle, planar-wake assumption). The flow tangency condition is met at each panel's
three-quarter-chord point, with the airfoil's camber slope included (thin-airfoil theory), and the circulations
are solved together. Lift and moment come from the Kutta-Joukowski force on each bound segment; induced drag is
computed in the Trefftz plane from the trailing-vortex sheet. Profile drag is added per strip from the airfoil's
zero-lift drag. Coordinates: x aft, y right, z up; angles of attack in radians. Inviscid, incompressible (Mach
below about 0.3; Prandtl-Glauert is not applied), attached flow: stall is not predicted.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass(frozen=True)
class Airfoil:
    name: str
    camber: float  # max camber / chord (NACA m)
    camber_at: float  # position of max camber / chord (NACA p)
    thickness: float  # / chord
    cd0: float  # zero-lift profile drag coefficient

    def camber_slope(self, x: float) -> float:
        """dz/dx of the NACA 4-digit mean line at x / chord."""
        m, p = self.camber, self.camber_at
        if m == 0 or p == 0:
            return 0.0
        if x < p:
            return 2 * m / p ** 2 * (p - x)
        return 2 * m / (1 - p) ** 2 * (p - x)

    def zero_lift_angle(self) -> float:
        """Thin-airfoil theory: alpha_0 = -(1/pi) integral of dz/dx (cos theta - 1) d theta."""
        n = 2000
        s = 0.0
        for k in range(n):
            th = (k + 0.5) * math.pi / n
            x = 0.5 * (1 - math.cos(th))
            s += self.camber_slope(x) * (math.cos(th) - 1) * math.pi / n
        return -s / math.pi

    def coords(self, n: int = 40) -> list:
        """Surface points (x, z) per unit chord, trailing edge -> upper -> leading edge -> lower -> trailing edge."""
        m, p, t = self.camber, self.camber_at, self.thickness
        pts_u, pts_l = [], []
        for k in range(n + 1):
            x = 0.5 * (1 - math.cos(math.pi * k / n))
            yt = 5 * t * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x * x + 0.2843 * x ** 3 - 0.1036 * x ** 4)
            if m and p:
                yc = m / p ** 2 * (2 * p * x - x * x) if x < p else m / (1 - p) ** 2 * ((1 - 2 * p) + 2 * p * x - x * x)
            else:
                yc = 0.0
            th = math.atan(self.camber_slope(x))
            pts_u.append((x - yt * math.sin(th), yc + yt * math.cos(th)))
            pts_l.append((x + yt * math.sin(th), yc - yt * math.cos(th)))
        return list(reversed(pts_u)) + pts_l[1:]


def naca(code: str, reynolds: float = 1e6) -> Airfoil:
    if len(code) != 4 or not code.isdigit():
        raise ValueError("a NACA 4-digit code is four digits, e.g. \"2412\"")
    m, p, t = int(code[0]) / 100, int(code[1]) / 10, int(code[2:]) / 100
    # zero-lift profile drag: turbulent flat-plate skin friction both sides with a thickness form factor
    cf = 0.074 / reynolds ** 0.2
    cd0 = 2 * cf * (1 + 2 * t + 60 * t ** 4)
    return Airfoil(f"NACA {code}", m, p, t, cd0)


@dataclass(frozen=True)
class Surface:
    name: str
    airfoil: Airfoil
    span: float  # tip to tip if mirrored, root to tip if vertical
    root_chord: float
    tip_chord: float
    sweep: float  # leading-edge sweep, rad
    dihedral: float  # rad
    twist: float  # tip incidence relative to root, rad (negative = washout)
    incidence: float  # root incidence, rad
    at: tuple  # root leading edge, m
    vertical: bool = False
    spanwise: int = 16  # panels per side
    chordwise: int = 4

    @property
    def area(self) -> float:
        half = self.span / 2 if not self.vertical else self.span
        a = half * (self.root_chord + self.tip_chord) / 2
        return a if self.vertical else 2 * a

    @property
    def mac(self) -> float:
        lam = self.tip_chord / self.root_chord
        return 2 / 3 * self.root_chord * (1 + lam + lam * lam) / (1 + lam)

    def panels(self) -> list:
        """Panels as (corner points LE-in, LE-out, TE-out, TE-in, chord fraction centre, strip id, side)."""
        out = []
        half = self.span if self.vertical else self.span / 2
        sides = (1,) if self.vertical else (1, -1)
        x0, y0, z0 = self.at
        for side in sides:
            for i in range(self.spanwise):
                # cosine spacing from root to tip
                s0 = math.sin(math.pi / 2 * i / self.spanwise)
                s1 = math.sin(math.pi / 2 * (i + 1) / self.spanwise)
                edges = []
                for s in (s0, s1):
                    b = s * half
                    c = self.root_chord + (self.tip_chord - self.root_chord) * s
                    inc = self.incidence + self.twist * s
                    if self.vertical:
                        le = np.array([x0 + b * math.tan(self.sweep), y0, z0 + b])
                    else:
                        le = np.array([x0 + b * math.tan(self.sweep), y0 + side * b * math.cos(self.dihedral),
                                       z0 + b * math.sin(self.dihedral)])
                    edges.append((le, c, inc))
                for j in range(self.chordwise):
                    f0, f1 = j / self.chordwise, (j + 1) / self.chordwise
                    quad = []
                    for f in (f0, f1):
                        for le, c, inc in edges:
                            # chord line pitched nose-up by the incidence: aft points drop
                            quad.append(le + np.array([f * c * math.cos(inc), 0.0, -f * c * math.sin(inc)]))
                    # order: f0-in, f0-out, f1-in, f1-out
                    out.append((quad, 0.5 * (f0 + f1), (self.name, side, i), side))
        return out


def _segment(p, a, b):
    """Velocity at p induced by a unit-strength vortex segment a -> b."""
    r1, r2 = p - a, p - b
    c = np.cross(r1, r2)
    cc = c @ c
    n1, n2 = np.linalg.norm(r1), np.linalg.norm(r2)
    if cc < 1e-14 or n1 < 1e-10 or n2 < 1e-10:
        return np.zeros(3)
    r0 = b - a
    return c / (4 * math.pi * cc) * (r0 @ (r1 / n1 - r2 / n2))


def _semi(p, a, d):
    """Velocity at p from a unit semi-infinite vortex starting at a and running along unit d (to +inf)."""
    r = p - a
    c = np.cross(d, r)
    cc = c @ c
    if cc < 1e-14:
        return np.zeros(3)
    return c / (4 * math.pi * cc) * (1 + (d @ r) / np.linalg.norm(r))


def _seg_v(P, A, B):
    """Velocities (np, nv, 3) at points P (np, 3) from unit segments A -> B (nv, 3)."""
    r1 = P[:, None, :] - A[None, :, :]
    r2 = P[:, None, :] - B[None, :, :]
    c = np.cross(r1, r2)
    cc = np.einsum("ijk,ijk->ij", c, c)
    n1 = np.linalg.norm(r1, axis=2)
    n2 = np.linalg.norm(r2, axis=2)
    r0 = (B - A)[None, :, :]
    ok = (cc > 1e-14) & (n1 > 1e-10) & (n2 > 1e-10)
    with np.errstate(divide="ignore", invalid="ignore"):
        k = np.einsum("ijk,ijk->ij", r0, r1 / n1[..., None] - r2 / n2[..., None]) / (4 * math.pi * cc)
    k = np.where(ok, k, 0.0)
    return c * k[..., None]


def _semi_v(P, A):
    """Velocities at P from unit semi-infinite vortices starting at A and running along +x."""
    r = P[:, None, :] - A[None, :, :]
    d = np.array([1.0, 0.0, 0.0])
    c = np.cross(np.broadcast_to(d, r.shape), r)
    cc = np.einsum("ijk,ijk->ij", c, c)
    nr = np.linalg.norm(r, axis=2)
    ok = cc > 1e-14
    with np.errstate(divide="ignore", invalid="ignore"):
        k = (1 + r[..., 0] / nr) / (4 * math.pi * cc)
    k = np.where(ok, k, 0.0)
    return c * k[..., None]


@dataclass
class Lattice:
    surfaces: tuple
    bound: list = field(default_factory=list)  # (a, b) quarter-chord segment per panel
    ctrl: list = field(default_factory=list)
    normal: list = field(default_factory=list)
    slope: list = field(default_factory=list)
    strip: list = field(default_factory=list)

    def build(self):
        for s in self.surfaces:
            for quad, fc, strip, side in s.panels():
                le_in, le_out, te_in, te_out = quad
                q = 0.25
                a = le_in + q * (te_in - le_in)
                b = le_out + q * (te_out - le_out)
                if side < 0 and not s.vertical:
                    a, b = b, a  # keep every bound vortex running left to right (positive circulation = lift)
                cp = 0.5 * ((le_in + 0.75 * (te_in - le_in)) + (le_out + 0.75 * (te_out - le_out)))
                span_v = (le_out - le_in) if side > 0 or s.vertical else (le_in - le_out)
                chord_v = 0.5 * ((te_in - le_in) + (te_out - le_out))
                n = np.cross(chord_v, span_v)
                n = n / np.linalg.norm(n)
                if n[2] < 0 and not s.vertical:
                    n = -n
                self.bound.append((a, b))
                self.ctrl.append(cp)
                self.normal.append(n)
                self.slope.append(s.airfoil.camber_slope(fc + 0.25 / s.chordwise))  # at the control point
                self.strip.append((s, strip, np.linalg.norm(chord_v), span_v))
        return self

    def solve(self, alpha: float, beta: float = 0.0):
        v_inf = np.array([math.cos(alpha) * math.cos(beta), -math.sin(beta), math.sin(alpha)])
        A_ = np.array([a for a, _ in self.bound])
        B_ = np.array([b for _, b in self.bound])
        P = np.array(self.ctrl)
        Nrm = np.array(self.normal)
        V = _seg_v(P, A_, B_) + _semi_v(P, B_) - _semi_v(P, A_)
        A = np.einsum("ijk,ik->ij", V, Nrm)
        # camber: the mean line is tilted by its slope, so the surface normal tips aft by atan(dz/dx)
        rhs = -(Nrm @ v_inf) + np.arctan(np.array(self.slope)) * math.cos(alpha)
        gamma = np.linalg.solve(A, rhs)
        return gamma, v_inf


def forces(lat: Lattice, alpha: float, ref_area: float, ref_chord: float, ref_point: tuple, beta: float = 0.0) -> dict:
    """Non-dimensional coefficients at unit freestream speed."""
    gamma, v_inf = lat.solve(alpha, beta)
    ref = np.array(ref_point, dtype=float)
    A_ = np.array([a for a, _ in lat.bound])
    B_ = np.array([b for _, b in lat.bound])
    mids = (A_ + B_) / 2
    # local velocity at each bound segment: freestream plus every vortex (a segment induces nothing on its own line)
    W = _seg_v(mids, A_, B_) + _semi_v(mids, B_) - _semi_v(mids, A_)
    vel = v_inf[None, :] + np.einsum("ijk,j->ik", W, gamma)
    f_all = np.cross(vel, B_ - A_) * gamma[:, None]  # rho = 1
    F = f_all.sum(axis=0)
    M = np.cross(mids - ref, f_all).sum(axis=0)
    q = 0.5
    lift_dir = np.array([-math.sin(alpha), 0.0, math.cos(alpha)])
    cl = F @ lift_dir / (q * ref_area)
    cm = M[1] / (q * ref_area * ref_chord)
    # Trefftz plane: induced drag from the wake's trailing vortices, projected onto the y-z plane
    nodes = {}
    for i, (a, b) in enumerate(lat.bound):
        for pt, sgn in ((a, -1), (b, 1)):
            key = (round(pt[1], 9), round(pt[2], 9))
            nodes[key] = nodes.get(key, 0.0) + sgn * gamma[i]
    trail = [(np.array(k), g) for k, g in nodes.items() if abs(g) > 1e-12]
    di = 0.0
    for i, (a, b) in enumerate(lat.bound):
        mid = np.array([(a[1] + b[1]) / 2, (a[2] + b[2]) / 2])
        seg = np.array([b[1] - a[1], b[2] - a[2]])
        ln = np.linalg.norm(seg)
        if ln < 1e-12:
            continue
        nrm = np.array([-seg[1], seg[0]]) / ln  # in-plane normal (up for a left-to-right wing)
        w = 0.0
        for pt, g in trail:
            r = mid - pt
            rr = r @ r
            if rr < 1e-14:
                continue
            vel = g / (2 * math.pi * rr) * np.array([-r[1], r[0]])  # counter-clockwise for positive g along +x
            w += vel @ nrm
        di += -0.5 * gamma[i] * w * ln  # rho = 1, V = 1
    cdi = di / (q * ref_area)
    # profile drag strip by strip
    cdp = 0.0
    seen = set()
    for s, strip, chord, span_v in lat.strip:
        if strip in seen:
            continue
        seen.add(strip)
        cdp += s.airfoil.cd0 * chord * s.chordwise * np.linalg.norm(span_v) / ref_area
    return {"cl": cl, "cdi": cdi, "cd0": cdp, "cm": cm, "gamma": gamma, "force": F, "moment": M}
