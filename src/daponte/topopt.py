"""Concept-level topology optimization: minimum compliance on a 2D plane-stress grid (SIMP).

After Andreassen et al., "Efficient topology optimization in MATLAB using 88 lines of code" (2011):
bilinear square elements, penalized stiffness E(x) = Emin + x^p (E - Emin), a sensitivity filter of the
given radius, and the optimality-criteria update with a 0.2 move limit. Lengths mm, forces N, stiffness MPa.
The result is a material layout to start a design from: it is not a manufacturable or verified part.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import units


class TopoError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class PointForceVal:
    at: tuple  # (x, y) mm, y up from the bottom edge
    force: tuple  # (fx, fy) N

    def daponte_fmt(self) -> str:
        return f"PointForce(at {self.at} mm: {self.force} N)"

    def daponte_key(self):
        return (self.at, self.force)


@dataclass
class TopologyVal:
    width: float  # mm
    height: float
    res: float
    density: list  # rows from the top edge down, element densities 0..1
    compliance: list  # N mm per iteration
    volume: float
    target: float
    converged: bool
    settings: dict

    def report(self) -> str:
        state = "converged" if self.converged else "stopped at the iteration limit"
        return (f"SIMP concept on {self.width:g} x {self.height:g} mm ({len(self.density[0])} x {len(self.density)} "
                f"elements of {self.res:g} mm): compliance {self.compliance[-1]:.4g} N mm after "
                f"{len(self.compliance)} iterations ({state}), volume fraction {self.volume:.3f} of {self.target:g}; "
                f"penalty {self.settings['penalty']:g}, filter {self.settings['filter']:g} mm; a starting shape for "
                "design, not a manufacturable or verified part")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "compliance":
            return Q(self.compliance[-1] / 1000, units.dim(M=1, L=2, T=-2), None, units.parse("J"))
        if name == "volume":
            return Q(self.volume, units.DIMLESS)
        if name == "converged":
            return self.converged
        if name == "iterations":
            return len(self.compliance)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Topology({self.report()})"

    def daponte_key(self):
        return (self.width, self.height, self.res, tuple(round(c, 9) for c in self.compliance), self.volume)

    def svg(self) -> str:
        s = 4.0  # px per element
        ny, nx = len(self.density), len(self.density[0])
        w, h = nx * s, ny * s
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:g}" height="{h + 40:g}" '
               f'viewBox="0 0 {w:g} {h + 40:g}">', f'<rect width="{w:g}" height="{h:g}" fill="#ffffff"/>']
        for j, row in enumerate(self.density):
            for i, d in enumerate(row):
                if d > 0.02:
                    g = int(255 * (1 - d))
                    out.append(f'<rect x="{i * s:g}" y="{j * s:g}" width="{s:g}" height="{s:g}" fill="rgb({g},{g},{g})"/>')
        out.append(f'<text x="4" y="{h + 16:g}" font-family="sans-serif" font-size="11">SIMP concept: {self.width:g} x '
                   f'{self.height:g} mm, volume {self.volume:.2f}, compliance {self.compliance[-1]:.4g} N mm</text>')
        out.append(f'<text x="4" y="{h + 32:g}" font-family="sans-serif" font-size="11">A starting shape for design: '
                   'not a manufacturable or verified part</text>')
        out.append("</svg>")
        return "\n".join(out) + "\n"


def element_stiffness(nu: float):
    import numpy as np

    k = np.array([1 / 2 - nu / 6, 1 / 8 + nu / 8, -1 / 4 - nu / 12, -1 / 8 + 3 * nu / 8, -1 / 4 + nu / 12,
                  -1 / 8 - nu / 8, nu / 6, 1 / 8 - 3 * nu / 8])
    idx = [[0, 1, 2, 3, 4, 5, 6, 7], [1, 0, 7, 6, 5, 4, 3, 2], [2, 7, 0, 5, 6, 3, 4, 1], [3, 6, 5, 0, 7, 2, 1, 4],
           [4, 5, 6, 7, 0, 1, 2, 3], [5, 4, 3, 2, 1, 0, 7, 6], [6, 3, 4, 1, 2, 7, 0, 5], [7, 2, 1, 4, 3, 6, 5, 0]]
    return 1 / (1 - nu ** 2) * k[np.array(idx)]


EDGES = ("left", "right", "top", "bottom")


def optimize(width: float, height: float, thickness: float, e_mpa: float, nu: float, supports: list, loads: list,
             volfrac: float, res: float, iterations: int, penalty: float, rfilter: float) -> TopologyVal:
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve

    nelx, nely = max(2, round(width / res)), max(2, round(height / res))
    if nelx * nely > 40000:
        raise TopoError("FEA_SOLVER_FAILED", f"{nelx} x {nely} elements is too fine for the concept solver; use a "
                        "coarser resolution")
    emin = 1e-9 * e_mpa
    ke = element_stiffness(nu)
    ndof = 2 * (nelx + 1) * (nely + 1)
    edof = np.zeros((nelx * nely, 8), dtype=int)
    for ex in range(nelx):
        for ey in range(nely):
            n1 = (nely + 1) * ex + ey
            n2 = (nely + 1) * (ex + 1) + ey
            edof[ey + ex * nely] = [2 * n1 + 2, 2 * n1 + 3, 2 * n2 + 2, 2 * n2 + 3, 2 * n2, 2 * n2 + 1, 2 * n1, 2 * n1 + 1]
    rows = np.kron(edof, np.ones((8, 1), dtype=int)).flatten()
    cols = np.kron(edof, np.ones((1, 8), dtype=int)).flatten()

    def node(ix: int, iy: int) -> int:
        return (nely + 1) * ix + iy  # iy counts down from the top edge

    fixed: set = set()
    for sel in supports:
        if sel not in EDGES:
            raise TopoError("FEA_SELECTION_INVALID", f"topology supports are edges ({', '.join(EDGES)}), not '{sel}'")
        edge = {"left": [(0, iy) for iy in range(nely + 1)], "right": [(nelx, iy) for iy in range(nely + 1)],
                "top": [(ix, 0) for ix in range(nelx + 1)], "bottom": [(ix, nely) for ix in range(nelx + 1)]}[sel]
        for ix, iy in edge:
            fixed |= {2 * node(ix, iy), 2 * node(ix, iy) + 1}
    f = np.zeros(ndof)
    for ld in loads:
        x, y = ld.at
        if not (-1e-9 <= x <= width + 1e-9 and -1e-9 <= y <= height + 1e-9):
            raise TopoError("FEA_SELECTION_INVALID", f"a load at {ld.at} mm is outside the {width:g} x {height:g} mm area")
        n = node(round(x / width * nelx), round((height - y) / height * nely))
        f[2 * n] += ld.force[0]
        f[2 * n + 1] += ld.force[1]
    free = np.setdiff1d(np.arange(ndof), sorted(fixed))
    rmin = max(rfilter / res, 1.0)
    r = int(math.ceil(rmin)) - 1
    hi, hj, hv = [], [], []
    for i1 in range(nelx):
        for j1 in range(nely):
            for i2 in range(max(i1 - r, 0), min(i1 + r + 1, nelx)):
                for j2 in range(max(j1 - r, 0), min(j1 + r + 1, nely)):
                    w = rmin - math.hypot(i1 - i2, j1 - j2)
                    if w > 0:
                        hi.append(i1 * nely + j1)
                        hj.append(i2 * nely + j2)
                        hv.append(w)
    H = coo_matrix((hv, (hi, hj)), shape=(nelx * nely, nelx * nely)).tocsc()
    hs = np.asarray(H.sum(1)).flatten()
    x = volfrac * np.ones(nelx * nely)
    history: list = []
    change = 1.0
    for _ in range(iterations):
        stiff = (emin + x ** penalty * (e_mpa - emin)) * thickness
        K = coo_matrix((np.kron(stiff, ke.flatten()), (rows, cols)), shape=(ndof, ndof)).tocsc()
        u = np.zeros(ndof)
        u[free] = spsolve(K[free, :][:, free], f[free])
        ue = u[edof]
        ce = np.einsum("ij,jk,ik->i", ue, ke, ue)
        history.append(float((stiff * ce).sum()))
        dc = -penalty * x ** (penalty - 1) * (e_mpa - emin) * thickness * ce
        dc = np.asarray(H @ (x * dc)).flatten() / hs / np.maximum(1e-3, x)
        lo, up = 0.0, 1e9
        xn = x
        while (up - lo) / (up + lo + 1e-30) > 1e-4:
            mid = 0.5 * (lo + up)
            xn = np.clip(x * np.sqrt(np.maximum(-dc, 0.0) / mid), np.maximum(0.0, x - 0.2), np.minimum(1.0, x + 0.2))
            if xn.mean() > volfrac:
                lo = mid
            else:
                up = mid
        change = float(np.abs(xn - x).max())
        x = xn
        if change < 0.01:
            break
    grid = [[float(x[ex * nely + ey]) for ex in range(nelx)] for ey in range(nely)]
    return TopologyVal(width, height, res, grid, history, float(x.mean()), volfrac, change < 0.01,
                       {"penalty": penalty, "filter": rmin * res})
