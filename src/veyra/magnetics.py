"""2D magnetic FEA of permanent-magnet motor cross-sections (roadmap item 129).

The machine is a surface-mounted permanent-magnet motor cut perpendicular to its shaft: a slotted stator (open
rectangular slots, a double-layer winding of the stated phases) around a rotor yoke carrying radially magnetised
magnet arcs. Gmsh meshes the section in first-order triangles; the field is the axial magnetic vector potential A
with B = curl(A), found from

    div(nu grad A) = -J - curl(nu Br)      (nu = 1 / mu, Br the magnets' remanence vector)

with A = 0 on the stator's outer surface. Iron is nonlinear: its relative permeability falls with B along a smooth
saturation curve typical of non-oriented electrical steel (approximate, stated: mu_r 4000 at low field, about 1.5 T
knee, about 2 T saturation), solved by relaxed fixed-point iteration on the element reluctivities.

Results, per unit stack length times the stated length:
- flux linkage of phase A from the potential averaged over each coil side (turns x sign / area);
- torque by Arkkio's method, averaged over the air-gap annulus: T = L / (mu0 (r2 - r1)) * integral r B_r B_theta dS;
- over a sweep of rotor positions (the section re-meshed at each), the back-EMF constant from the flux-linkage
  waveform's fundamental and the cogging torque ripple with no current.
2D only (no end effects or skew), no eddy currents or iron losses, magnets of constant remanence and permeability.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

MU0 = 4e-7 * math.pi


def iron_mu_r(b: np.ndarray) -> np.ndarray:
    """A smooth saturation curve (approximate electrical steel): mu_r = 1 + 3999 / (1 + (B / 1.55)^8)."""
    return 1.0 + 3999.0 / (1.0 + (np.abs(b) / 1.55) ** 8)


@dataclass(frozen=True)
class Machine:
    pole_pairs: int
    slots: int
    phases: int
    stator_outer: float  # radii, m
    bore: float  # stator inner radius
    slot_depth: float
    slot_width: float  # at the bore (open, parallel-sided slots)
    airgap: float
    magnet_thickness: float
    magnet_arc: float  # fraction of the pole pitch covered by magnet
    remanence: float  # T
    magnet_mu_r: float
    turns_per_coil: int
    length: float  # stack length, m
    slotless: bool = False

    @property
    def rotor_outer(self) -> float:  # magnet outer surface
        return self.bore - self.airgap

    @property
    def rotor_yoke(self) -> float:
        return self.rotor_outer - self.magnet_thickness


def _mesh(m: Machine, angle: float, size: float):
    """Triangle mesh of the section with region tags: 1 stator iron, 2 rotor iron, 3 magnet (+), 4 magnet (-),
    5 slot coil sides (with their slot index and layer), 6 air gap annulus (for torque), 7 other air."""
    import gmsh

    gmsh.initialize(["-noenv"], readConfigFiles=False, interruptible=False)  # no signal handler: commands run in a thread
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        R_so, R_b = m.stator_outer, m.bore
        r_mo, r_y = m.rotor_outer, m.rotor_yoke
        r_gap1, r_gap2 = r_mo + m.airgap * 0.25, r_mo + m.airgap * 0.75
        stator = occ.addDisk(0, 0, 0, R_so, R_so)
        bore_hole = occ.addDisk(0, 0, 0, R_b, R_b)
        stator_ring, _ = occ.cut([(2, stator)], [(2, bore_hole)])
        slots = []
        if not m.slotless:
            for k in range(m.slots):
                th = 2 * math.pi * k / m.slots
                rect = occ.addRectangle(R_b - 1e-4, -m.slot_width / 2, 0, m.slot_depth + 1e-4, m.slot_width)
                occ.rotate([(2, rect)], 0, 0, 0, 0, 0, 1, th)
                slots.append(rect)
        # coil sides: each slot split into two layers (inner / outer half of its depth)
        layers = []
        for k, rect in enumerate(slots):
            th = 2 * math.pi * k / m.slots
            inner = occ.addRectangle(R_b, -m.slot_width / 2, 0, m.slot_depth / 2, m.slot_width)
            outer = occ.addRectangle(R_b + m.slot_depth / 2, -m.slot_width / 2, 0, m.slot_depth / 2, m.slot_width)
            occ.rotate([(2, inner), (2, outer)], 0, 0, 0, 0, 0, 1, th)
            layers += [(k, 0, inner), (k, 1, outer)]
        rotor = occ.addDisk(0, 0, 0, r_y, r_y)
        magnets = []
        pole = math.pi / m.pole_pairs
        span = pole * m.magnet_arc
        for j in range(2 * m.pole_pairs):
            c = angle + j * pole
            sector = _sector(occ, r_y, r_mo, c - span / 2, c + span / 2)
            magnets.append((j, sector))
        gap_inner = occ.addDisk(0, 0, 0, r_gap1, r_gap1)
        gap_outer = occ.addDisk(0, 0, 0, r_gap2, r_gap2)
        gap_band, _ = occ.cut([(2, gap_outer)], [(2, gap_inner)])
        domain = occ.addDisk(0, 0, 0, R_so, R_so)
        occ.synchronize()
        tools = ([(2, s) for s in slots] + [(2, t) for _, _, t in layers] + [(2, rotor)] +
                 [(2, s) for _, s in magnets] + gap_band + stator_ring)
        out, outmap = occ.fragment([(2, domain)], tools)
        occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size / 6)
        # refine the gap: points along the bore and the magnet surface
        gmsh.model.mesh.field.add("Distance", 1)
        curves = [c[1] for c in gmsh.model.getEntities(1)]
        gmsh.model.mesh.field.setNumbers(1, "CurvesList", curves)
        gmsh.model.mesh.field.add("Threshold", 2)
        gmsh.model.mesh.field.setNumber(2, "InField", 1)
        gmsh.model.mesh.field.setNumber(2, "SizeMin", m.airgap / 2)
        gmsh.model.mesh.field.setNumber(2, "SizeMax", size)
        gmsh.model.mesh.field.setNumber(2, "DistMin", m.airgap)
        gmsh.model.mesh.field.setNumber(2, "DistMax", 6 * m.airgap)
        gmsh.model.mesh.field.setAsBackgroundMesh(2)
        gmsh.model.mesh.generate(2)
        tags, coords, _ = gmsh.model.mesh.getNodes()
        index = {int(t): i for i, t in enumerate(tags)}
        xy = np.array(coords).reshape(-1, 3)[:, :2]
        tris, region = [], []
        for dim, surf in gmsh.model.getEntities(2):
            cx, cy, _ = gmsh.model.occ.getCenterOfMass(dim, surf)
            for etype, _, enodes in zip(*gmsh.model.mesh.getElements(2, surf)):
                if etype != 2:
                    continue
                conn = np.array(enodes, dtype=int).reshape(-1, 3)
                for t in conn:
                    tris.append([index[int(n)] for n in t])
                    region.append(surf)
        tris = np.array(tris)
        # classify every element by its centroid (robust against fragment renumbering)
        cen = xy[tris].mean(axis=1)
        r = np.hypot(cen[:, 0], cen[:, 1])
        th = np.arctan2(cen[:, 1], cen[:, 0])
        kind = np.full(len(tris), 7)
        coil = np.full(len(tris), -1)
        layer = np.full(len(tris), -1)
        kind[r <= r_y] = 2
        mag = (r > r_y) & (r < r_mo)
        rel = np.mod(th - angle + pole / 2, pole) - pole / 2  # angle from the nearest pole centre
        polei = np.floor(np.mod(th - angle + pole / 2, 2 * math.pi) / pole).astype(int)
        in_arc = mag & (np.abs(rel) <= span / 2 * (1 + 1e-6))
        kind[in_arc & (polei % 2 == 0)] = 3
        kind[in_arc & (polei % 2 == 1)] = 4
        kind[(r >= r_gap1) & (r <= r_gap2)] = 6
        st = r >= R_b
        if m.slotless:
            kind[st] = 1
        else:
            sp = 2 * math.pi / m.slots
            k_near = np.mod(np.round(th / sp), m.slots).astype(int)
            local = th - k_near * sp
            # position in the slot's own frame
            xl = r * np.cos(local)
            yl = r * np.sin(local)
            in_slot = st & (np.abs(yl) <= m.slot_width / 2) & (xl <= R_b + m.slot_depth)
            kind[st & ~in_slot] = 1
            kind[in_slot] = 5
            coil[in_slot] = k_near[in_slot]
            layer[in_slot] = (xl[in_slot] > R_b + m.slot_depth / 2).astype(int)
        return xy, tris, kind, coil, layer, (r_gap1, r_gap2)
    finally:
        gmsh.finalize()


def _sector(occ, r1, r2, a0, a1):
    """An annular sector between radii r1..r2 and angles a0..a1, as a surface."""
    c = occ.addPoint(0, 0, 0)
    p1 = occ.addPoint(r1 * math.cos(a0), r1 * math.sin(a0), 0)
    p2 = occ.addPoint(r2 * math.cos(a0), r2 * math.sin(a0), 0)
    p3 = occ.addPoint(r2 * math.cos(a1), r2 * math.sin(a1), 0)
    p4 = occ.addPoint(r1 * math.cos(a1), r1 * math.sin(a1), 0)
    l1 = occ.addLine(p1, p2)
    arc_o = occ.addCircleArc(p2, c, p3)
    l2 = occ.addLine(p3, p4)
    arc_i = occ.addCircleArc(p4, c, p1)
    return occ.addPlaneSurface([occ.addCurveLoop([l1, arc_o, l2, arc_i])])


def phases(m: Machine) -> dict:
    """Coil-side signs per (slot, layer) for phases a, b and c: b and c are a's layout shifted by a third and
    two thirds of an electrical period."""
    a = winding(m)
    shift = m.slots / (m.pole_pairs * m.phases)
    b, c = np.zeros_like(a), np.zeros_like(a)
    for k in range(m.slots):
        b[k] = a[int(round(k - shift)) % m.slots]
        c[k] = a[int(round(k - 2 * shift)) % m.slots]
    return {"a": a, "b": b, "c": c}


def winding(m: Machine) -> np.ndarray:
    """Phase-A coil-side signs per (slot, layer): a distributed (q >= 1) or concentrated double-layer winding laid
    out by the star of slots: each coil side is assigned to the phase band its EMF phasor falls in."""
    signs = np.zeros((m.slots, 2))
    for k in range(m.slots):
        for layer in (0, 1):
            # layer 1 of slot k carries the return of a coil whose go side is in slot k - pitch
            pitch = max(1, round(m.slots / (2 * m.pole_pairs)))
            slot = k if layer == 0 else (k - pitch) % m.slots
            sgn = 1.0 if layer == 0 else -1.0
            elec = (m.pole_pairs * 2 * math.pi * slot / m.slots) % (2 * math.pi)
            band = int(((elec + math.pi / (2 * m.phases)) % (2 * math.pi)) // (math.pi / m.phases))
            phase, rev = band % m.phases, band // m.phases % 2
            if phase == 0:
                signs[k, layer] = sgn * (1 if rev == 0 else -1)
    return signs


@dataclass
class Field:
    xy: np.ndarray
    tris: np.ndarray
    kind: np.ndarray
    b: np.ndarray  # (n_tris, 2) flux density
    a: np.ndarray  # nodal potential
    area: np.ndarray
    coil: np.ndarray
    layer: np.ndarray
    gap: tuple
    iterations: int


def solve(m: Machine, angle: float, current_a: float, current_b: float, current_c: float, size: float,
          max_iter: int = 40) -> Field:
    """The field at a rotor angle (mechanical, rad) with instantaneous phase currents (A, per turn)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve

    xy, tris, kind, coil, layer, gap = _mesh(m, angle, size)
    n = len(xy)
    p = xy[tris]
    x1, y1 = p[:, 0, 0], p[:, 0, 1]
    x2, y2 = p[:, 1, 0], p[:, 1, 1]
    x3, y3 = p[:, 2, 0], p[:, 2, 1]
    area2 = (x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)
    flip = area2 < 0
    tris = np.where(flip[:, None], tris[:, [0, 2, 1]], tris)
    p = xy[tris]
    x1, y1 = p[:, 0, 0], p[:, 0, 1]
    x2, y2 = p[:, 1, 0], p[:, 1, 1]
    x3, y3 = p[:, 2, 0], p[:, 2, 1]
    area = 0.5 * ((x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1))
    bcoef = np.stack([y2 - y3, y3 - y1, y1 - y2], axis=1) / (2 * area[:, None])  # dN/dx
    ccoef = np.stack([x3 - x2, x1 - x3, x2 - x1], axis=1) / (2 * area[:, None])  # dN/dy
    # sources
    phase_signs = phases(m)
    j = np.zeros(len(tris))
    coil_area = np.zeros((m.slots, 2))
    sel = kind == 5
    np.add.at(coil_area, (coil[sel], layer[sel]), area[sel])
    for ph, cur in (("a", current_a), ("b", current_b), ("c", current_c)):
        s = phase_signs[ph]
        jj = np.where(sel, s[np.clip(coil, 0, None), np.clip(layer, 0, None)] * cur * m.turns_per_coil
                      / np.maximum(coil_area[np.clip(coil, 0, None), np.clip(layer, 0, None)], 1e-30), 0.0)
        j += jj
    cen = p.mean(axis=1)
    th = np.arctan2(cen[:, 1], cen[:, 0])
    br = np.zeros((len(tris), 2))
    for k, sgn in ((3, 1.0), (4, -1.0)):
        msel = kind == k
        br[msel, 0] = sgn * m.remanence * np.cos(th[msel])
        br[msel, 1] = sgn * m.remanence * np.sin(th[msel])
    mu_r = np.ones(len(tris))
    mu_r[(kind == 3) | (kind == 4)] = m.magnet_mu_r
    iron = (kind == 1) | (kind == 2)
    mu_r[iron] = 4000.0
    r_nodes = np.hypot(xy[:, 0], xy[:, 1])
    fixed = r_nodes >= m.stator_outer * (1 - 1e-6)
    used = np.zeros(n, dtype=bool)
    used[tris.ravel()] = True  # geometry construction points belong to no element
    free = used & ~fixed
    a = np.zeros(n)
    it = 0
    for it in range(1, max_iter + 1):
        nu = 1 / (MU0 * mu_r)
        rows = np.repeat(tris, 3, axis=1).ravel()
        cols = np.tile(tris, (1, 3)).ravel()
        ke = (nu * area)[:, None, None] * (bcoef[:, :, None] * bcoef[:, None, :] + ccoef[:, :, None] * ccoef[:, None, :])
        K = coo_matrix((ke.ravel(), (rows, cols)), shape=(n, n)).tocsr()
        f = np.zeros(n)
        np.add.at(f, tris.ravel(), np.repeat(j * area / 3, 3))
        # magnet term: integral nu (Br_x dN/dy - Br_y dN/dx) over each magnet element
        fm = (nu * area)[:, None] * (br[:, 0:1] * ccoef - br[:, 1:2] * bcoef)
        np.add.at(f, tris.ravel(), fm.ravel())
        Kf = K[free][:, free]
        a_new = np.zeros(n)
        a_new[free] = spsolve(Kf, f[free])
        bx = (ccoef * a_new[tris]).sum(axis=1)
        by = -(bcoef * a_new[tris]).sum(axis=1)
        bmag = np.hypot(bx, by)
        target = iron_mu_r(bmag)
        change = np.max(np.abs(target[iron] - mu_r[iron]) / mu_r[iron]) if iron.any() else 0.0
        a = a_new
        mu_r[iron] = 0.5 * mu_r[iron] + 0.5 * target[iron]
        if change < 1e-3:
            break
    bx = (ccoef * a[tris]).sum(axis=1)
    by = -(bcoef * a[tris]).sum(axis=1)
    return Field(xy, tris, kind, np.stack([bx, by], axis=1), a, area, coil, layer, gap, it)


def flux_linkage(m: Machine, fld: Field, signs: np.ndarray | None = None) -> float:
    signs = winding(m) if signs is None else signs
    sel = fld.kind == 5
    a_el = fld.a[fld.tris].mean(axis=1)
    psi = 0.0
    for k in range(m.slots):
        for lay in (0, 1):
            s = signs[k, lay]
            if s == 0:
                continue
            e = sel & (fld.coil == k) & (fld.layer == lay)
            ar = fld.area[e].sum()
            if ar > 0:
                psi += s * m.turns_per_coil * (a_el[e] * fld.area[e]).sum() / ar
    return psi * m.length


def torque(m: Machine, fld: Field) -> float:
    """Arkkio's method over the air-gap band."""
    r1, r2 = fld.gap
    sel = fld.kind == 6
    cen = fld.xy[fld.tris[sel]].mean(axis=1)
    r = np.hypot(cen[:, 0], cen[:, 1])
    th = np.arctan2(cen[:, 1], cen[:, 0])
    bx, by = fld.b[sel, 0], fld.b[sel, 1]
    br = bx * np.cos(th) + by * np.sin(th)
    bt = -bx * np.sin(th) + by * np.cos(th)
    return m.length / (MU0 * (r2 - r1)) * float((r * br * bt * fld.area[sel]).sum())


def gap_flux_density(fld: Field) -> float:
    """Peak radial flux density in the air gap (the 95th percentile, to skip mesh outliers)."""
    sel = fld.kind == 6
    cen = fld.xy[fld.tris[sel]].mean(axis=1)
    th = np.arctan2(cen[:, 1], cen[:, 0])
    br = fld.b[sel, 0] * np.cos(th) + fld.b[sel, 1] * np.sin(th)
    return float(np.percentile(np.abs(br), 95))


def psi_abc(m: Machine, fld: Field) -> tuple:
    ph = phases(m)
    return tuple(flux_linkage(m, fld, ph[k]) for k in ("a", "b", "c"))


def park(abc: tuple, theta_d: float) -> tuple[float, float]:
    """(d, q) components of three phase quantities, amplitude-invariant, d axis at electrical angle theta_d."""
    a, b, c = abc
    k = 2 * math.pi / 3
    d = 2 / 3 * (a * math.cos(theta_d) + b * math.cos(theta_d - k) + c * math.cos(theta_d + k))
    q = -2 / 3 * (a * math.sin(theta_d) + b * math.sin(theta_d - k) + c * math.sin(theta_d + k))
    return d, q


def currents(i_d: float, i_q: float, theta_d: float) -> tuple:
    k = 2 * math.pi / 3
    return tuple(i_d * math.cos(theta_d - n * k) - i_q * math.sin(theta_d - n * k) for n in range(3))


def analyze(m: Machine, current: float, positions: int, size: float) -> dict:
    """Flux linkage over an electrical period with no current (its fundamental gives the magnet flux and the
    back-EMF constant; the torque the same sweep finds is cogging); then average torque and ripple with q-axis
    current over a sixth of a period (the ripple period of a 3-phase machine); then d- and q-axis inductances from
    the flux-linkage change with current at the aligned position."""
    p = m.pole_pairs
    period = 2 * math.pi / p
    psis, cog = [], []
    bpeak = gap = 0.0
    for k in range(positions):
        f = solve(m, k * period / positions, 0.0, 0.0, 0.0, size)
        psis.append(flux_linkage(m, f))
        cog.append(torque(m, f))
        iron = (f.kind == 1) | (f.kind == 2)
        bpeak = max(bpeak, float(np.percentile(np.hypot(f.b[iron, 0], f.b[iron, 1]), 99)))
        gap = max(gap, gap_flux_density(f))
    n = len(psis)
    c = sum(v * math.cos(2 * math.pi * k / n) for k, v in enumerate(psis)) * 2 / n
    s = sum(v * math.sin(2 * math.pi * k / n) for k, v in enumerate(psis)) * 2 / n
    amp, ph = math.hypot(c, s), math.atan2(s, c)

    def theta_d(th):  # psi_a = amp cos(p th - ph): the d axis sits at electrical angle p th - ph from phase a
        return p * th - ph
    torques = []
    for k in range(positions):
        th = k * (math.pi / (3 * p)) / positions
        f = solve(m, th, *currents(0.0, current, theta_d(th)), size)
        torques.append(torque(m, f))
    mean_t = sum(torques) / len(torques)
    ld = lq = math.nan
    if current > 0:
        psi_d0, psi_q0 = park(psi_abc(m, solve(m, 0.0, 0.0, 0.0, 0.0, size)), theta_d(0.0))
        psi_dd, _ = park(psi_abc(m, solve(m, 0.0, *currents(current, 0.0, theta_d(0.0)), size)), theta_d(0.0))
        _, psi_qq = park(psi_abc(m, solve(m, 0.0, *currents(0.0, current, theta_d(0.0)), size)), theta_d(0.0))
        ld = (psi_dd - psi_d0) / current
        lq = (psi_qq - psi_q0) / current
    return {"psi": amp, "ke": p * amp, "torque": mean_t,
            "ripple": (max(torques) - min(torques)) / abs(mean_t) if mean_t else math.nan,
            "cogging": (max(cog) - min(cog)) / 2, "ld": ld, "lq": lq, "gap": gap, "iron_peak": bpeak,
            "psi_wave": psis, "current": current, "torques": torques}
