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
    # outer rotor (as in most robot-joint motors): the stator inside, stator_outer its radius at the gap and bore
    # its hub hole, the slots opening outwards; the magnets outside the gap on a steel ring back_iron thick
    outer_rotor: bool = False
    back_iron: float = 0.0
    # tooth tips: the slot narrows to slot_opening over tip_depth at the gap (0: open, parallel-sided slots)
    slot_opening: float = 0.0
    tip_depth: float = 0.0
    # parallel-sided teeth this wide, the slots between them widening with the radius (0: parallel-sided slots
    # slot_width wide)
    tooth_width: float = 0.0

    @property
    def gap_radius(self) -> float:  # the stator's surface at the gap
        return self.stator_outer if self.outer_rotor else self.bore

    @property
    def rotor_outer(self) -> float:  # inner rotor: the magnets' outer surface
        return self.bore - self.airgap

    @property
    def rotor_yoke(self) -> float:
        return self.rotor_outer - self.magnet_thickness

    @property
    def boundary(self) -> float:  # where the potential is held at zero: the outermost steel
        return self.stator_outer + self.airgap + self.magnet_thickness + self.back_iron if self.outer_rotor else self.stator_outer

    @property
    def slot_span(self) -> tuple[float, float]:  # the slots' radial extent
        return ((self.stator_outer - self.slot_depth, self.stator_outer) if self.outer_rotor
                else (self.bore, self.bore + self.slot_depth))

    @property
    def coil_span(self) -> tuple[float, float]:  # the coil's radial extent: the slot less its tips
        s0, s1 = self.slot_span
        return (s0, s1 - self.tip_depth) if self.outer_rotor else (s0 + self.tip_depth, s1)

    def half_width(self, x):
        """The slot's half-width at x along its centre line (x the radius there): half slot_width, or between
        parallel-sided teeth whose sides lie tooth_width / 2 from the line halfway between two slots."""
        if self.tooth_width <= 0:
            return self.slot_width / 2 + 0 * x
        phi = math.pi / self.slots
        return (x * math.sin(phi) - self.tooth_width / 2) / math.cos(phi)

    @property
    def tip_span(self) -> tuple[float, float]:  # the slot opening's radial extent, at the gap
        s0, s1 = self.slot_span
        return (s1 - self.tip_depth, s1) if self.outer_rotor else (s0, s0 + self.tip_depth)


_MESHES: dict = {}  # the last few meshes made, by (machine, angle, size, band): an analysis meets angle 0 several times
_PARTS: dict = {}  # the moving band's two fixed meshes, by (machine, size)


def _mesh(m: Machine, angle: float, size: float, band: int = 1):
    """The section's mesh at a rotor angle: made once for each (machine, angle, size, band), the arrays read-only.
    With band 1 or more (the moving band) the rotor's side and the stator's side are each meshed once, and only the
    band in the middle of the air gap is made again at each angle (_banded), its nodes band_nodes(m, band); with
    band 0, or at an angle that is not a whole number of the band's steps (band_fits), the whole section is meshed
    again (_made_mesh)."""
    key = (m, float(angle), float(size), int(band))
    if key not in _MESHES:
        made = _banded(m, angle, size, int(band)) if band_fits(m, angle, int(band)) else _made_mesh(m, angle, size)
        for arr in made:
            if isinstance(arr, np.ndarray):
                arr.setflags(write=False)
        while len(_MESHES) >= 8:
            _MESHES.pop(next(iter(_MESHES)))
        _MESHES[key] = made
    return _MESHES[key]


def _gap_radii(m: Machine) -> tuple[float, float]:
    """The band in the middle of the air gap, from a quarter of the gap to three quarters: where the torque is
    taken, and where the moving band is rebuilt as the rotor turns."""
    g0 = m.stator_outer if m.outer_rotor else m.rotor_outer
    return g0 + m.airgap * 0.25, g0 + m.airgap * 0.75


BAND_MOST = 4  # the moving band's nodes at most this many times the fewest, for the rotor's angles to fall on them


def band_nodes(m: Machine, steps: int = 1) -> int:
    """How many nodes each circle of the moving band has: at least the band's outer circle cut into pieces a third
    of the gap long (the size the gap is meshed at), the same count on both circles, an even number; and a multiple
    of `steps` (a turn's count of the equal steps every rotor angle of an analysis falls on), so that at each of
    those angles the rotor's nodes lie exactly across from the stator's, unless that takes more than BAND_MOST
    times the fewest nodes."""
    least = math.ceil(2 * math.pi * _gap_radii(m)[1] / (m.airgap / 3))
    unit = math.lcm(max(1, steps), 2)
    aligned = unit * math.ceil(least / unit)
    return aligned if aligned <= BAND_MOST * least else 2 * math.ceil(least / 2)


def band_fits(m: Machine, angle: float, steps: int) -> bool:
    """Whether the moving band (band_nodes(m, steps) nodes) can be joined at this rotor angle: the angle a whole
    number of the band's steps, so the rotor's nodes lie across from the stator's. A band joined between nodes
    that do not face each other leans, and its torque is wrong (a tenth of a step's lean is seen: see the tests),
    so any other angle (a skew's slices, an angle asked for alone) is meshed again whole."""
    if steps < 1:
        return False
    at = angle * band_nodes(m, steps) / (2 * math.pi)
    return abs(at - math.floor(at + 0.5)) <= 1e-6


def turn_steps(m: Machine, positions: int) -> int:
    """The equal steps in a turn that every rotor angle of analyze falls on: the electrical period's, the cogging
    period's and the ripple sweep's positions (a skew's slices fall between them)."""
    return positions * math.lcm(math.lcm(m.slots, 2 * m.pole_pairs), 6 * m.pole_pairs)


def _stator_geometry(occ, m: Machine):
    """The stator's ring, its slots and their coil layers (each layer (slot, layer, surface)), in Gmsh's OCC."""
    R_so, R_b = m.stator_outer, m.bore
    is_outer = m.outer_rotor
    s0, s1 = m.slot_span
    stator = occ.addDisk(0, 0, 0, R_so, R_so)
    bore_hole = occ.addDisk(0, 0, 0, R_b, R_b)
    stator_ring, _ = occ.cut([(2, stator)], [(2, bore_hole)])
    slots = []
    if not m.slotless:
        for k in range(m.slots):
            th = 2 * math.pi * k / m.slots
            if m.tooth_width > 0:  # a trapezoid between parallel-sided teeth
                (c0, c1), (t0, t1) = m.coil_span, m.tip_span
                lo, hi = (c0, c1) if m.tip_depth > 0 else (s0 - (0 if is_outer else 1e-4), s1 + (1e-4 if is_outer else 0))
                rect = _quad(occ, m, lo, hi)
                pieces = [rect]
                if m.tip_depth > 0:
                    pieces.append(occ.addRectangle(t0 - (0 if is_outer else 1e-4), -m.slot_opening / 2, 0,
                                                   t1 - t0 + 1e-4, m.slot_opening))
                occ.rotate([(2, s) for s in pieces], 0, 0, 0, 0, 0, 1, th)
                slots += pieces
            elif m.tip_depth > 0:
                (c0, c1), (t0, t1) = m.coil_span, m.tip_span
                rect = occ.addRectangle(c0, -m.slot_width / 2, 0, c1 - c0, m.slot_width)
                mouth = occ.addRectangle(t0 - (0 if is_outer else 1e-4), -m.slot_opening / 2, 0,
                                         t1 - t0 + 1e-4, m.slot_opening)
                occ.rotate([(2, rect), (2, mouth)], 0, 0, 0, 0, 0, 1, th)
                slots += [rect, mouth]
            else:
                rect = occ.addRectangle(s0 - (0 if is_outer else 1e-4), -m.slot_width / 2, 0, m.slot_depth + 1e-4, m.slot_width)
                occ.rotate([(2, rect)], 0, 0, 0, 0, 0, 1, th)
                slots.append(rect)
    # coil sides: each slot split into two layers (inner / outer half of its depth)
    layers = []
    c0, c1 = m.coil_span
    half = (c1 - c0) / 2
    for k in range(0 if m.slotless else m.slots):
        th = 2 * math.pi * k / m.slots
        if m.tooth_width > 0:
            inner, outer = _quad(occ, m, c0, c0 + half), _quad(occ, m, c0 + half, c1)
        else:
            inner = occ.addRectangle(c0, -m.slot_width / 2, 0, half, m.slot_width)
            outer = occ.addRectangle(c0 + half, -m.slot_width / 2, 0, half, m.slot_width)
        occ.rotate([(2, inner), (2, outer)], 0, 0, 0, 0, 0, 1, th)
        layers += [(k, 0, inner), (k, 1, outer)]
    return stator_ring, slots, layers


def _rotor_geometry(occ, m: Machine, angle: float):
    """The rotor's steel and its magnets (each (pole, surface)), turned to angle, in Gmsh's OCC."""
    is_outer = m.outer_rotor
    r_mo, r_y = m.rotor_outer, m.rotor_yoke
    r_mi = m.stator_outer + m.airgap  # outer rotor: the magnets' inner surface
    r_mx = r_mi + m.magnet_thickness  # and outer
    if is_outer:
        rotor_disk = occ.addDisk(0, 0, 0, m.boundary, m.boundary)
        rotor_hole = occ.addDisk(0, 0, 0, r_mx, r_mx)
        (rotor_ring,), _ = occ.cut([(2, rotor_disk)], [(2, rotor_hole)])
        rotor = rotor_ring[1]
    else:
        rotor = occ.addDisk(0, 0, 0, r_y, r_y)
    magnets = []
    pole = math.pi / m.pole_pairs
    span = pole * m.magnet_arc
    for j in range(2 * m.pole_pairs):
        c = angle + j * pole
        sector = _sector(occ, r_mi, r_mx, c - span / 2, c + span / 2) if is_outer else _sector(occ, r_y, r_mo, c - span / 2, c + span / 2)
        magnets.append((j, sector))
    return rotor, magnets


def _size_fields(m: Machine, size: float) -> None:
    """The mesh's sizes: at most `size`, a third of the gap at the gap's curves and half of it at the magnets'."""
    import gmsh

    is_outer = m.outer_rotor
    r_gap1, r_gap2 = _gap_radii(m)
    r_mi = m.stator_outer + m.airgap
    r_mx = r_mi + m.magnet_thickness
    gmsh.option.setNumber("Mesh.MeshSizeMax", size)
    # the gap's own size, a third of it, is never held back by the mesh's smallest (with size / 6 alone a coarse
    # mesh left a thin gap's elements several gaps long, and cogging grew as the mesh was refined)
    gmsh.option.setNumber("Mesh.MeshSizeMin", min(size / 6, m.airgap / 3))
    # refine the gap: the curves in it (the bore's arcs, the magnets' faces and the gap band's circles, found by
    # the radius of their middle point), not every curve of the section
    gmsh.model.mesh.field.add("Distance", 1)
    mid_gap = (r_gap1 + r_gap2) / 2

    # and, at half the gap as before, the magnets' own curves (their sides and backs): left coarse, the magnets'
    # sampled field was noisy and a slotless machine showed eddy loss it does not have; at a third, as the gap,
    # a run took three times as long
    mag_lo, mag_hi = (r_mi, r_mx) if is_outer else (m.rotor_yoke, m.rotor_outer)

    gap_curves, magnet_curves = [], []
    for _, c in gmsh.model.getEntities(1):
        r = _curve_radius(c)
        if abs(r - mid_gap) <= 0.6 * m.airgap:
            gap_curves.append(c)
        elif mag_lo - 1e-9 <= r <= mag_hi + 1e-9:
            magnet_curves.append(c)
    gmsh.model.mesh.field.setNumbers(1, "CurvesList", gap_curves)
    gmsh.model.mesh.field.add("Threshold", 2)
    gmsh.model.mesh.field.setNumber(2, "InField", 1)
    gmsh.model.mesh.field.setNumber(2, "SizeMin", m.airgap / 3)
    gmsh.model.mesh.field.setNumber(2, "SizeMax", size)
    gmsh.model.mesh.field.setNumber(2, "DistMin", m.airgap)
    gmsh.model.mesh.field.setNumber(2, "DistMax", 6 * m.airgap)
    gmsh.model.mesh.field.add("Distance", 3)
    gmsh.model.mesh.field.setNumbers(3, "CurvesList", magnet_curves)
    gmsh.model.mesh.field.add("Threshold", 4)
    gmsh.model.mesh.field.setNumber(4, "InField", 3)
    gmsh.model.mesh.field.setNumber(4, "SizeMin", m.airgap / 2)
    gmsh.model.mesh.field.setNumber(4, "SizeMax", size)
    gmsh.model.mesh.field.setNumber(4, "DistMin", m.airgap)
    gmsh.model.mesh.field.setNumber(4, "DistMax", 6 * m.airgap)
    gmsh.model.mesh.field.add("Min", 5)
    gmsh.model.mesh.field.setNumbers(5, "FieldsList", [2, 4])
    gmsh.model.mesh.field.setAsBackgroundMesh(5)


def _curve_radius(c: int) -> float:
    """The distance from the centre of a curve's middle point."""
    import gmsh

    lo, hi = gmsh.model.getParametrizationBounds(1, c)
    x, y, _ = gmsh.model.getValue(1, c, [(lo[0] + hi[0]) / 2])
    return math.hypot(x, y)


def _read_mesh():
    """The mesh Gmsh made: every node's x and y (Gmsh's order) and the 3-node triangles of each surface in turn."""
    import gmsh

    tags, coords, _ = gmsh.model.mesh.getNodes()
    index = {int(t): i for i, t in enumerate(tags)}
    xy = np.array(coords).reshape(-1, 3)[:, :2]
    tris = []
    for dim, surf in gmsh.model.getEntities(2):
        for etype, _, enodes in zip(*gmsh.model.mesh.getElements(2, surf)):
            if etype != 2:
                continue
            conn = np.array(enodes, dtype=int).reshape(-1, 3)
            for t in conn:
                tris.append([index[int(n)] for n in t])
    return xy, np.array(tris)


def _made_mesh(m: Machine, angle: float, size: float):
    """Triangle mesh of the section with region tags: 1 stator iron, 2 rotor iron, 3 magnet (+), 4 magnet (-),
    5 slot coil sides (with their slot index and layer), 6 air gap annulus (for torque), 7 other air."""
    import gmsh

    gmsh.initialize(["-noenv"], readConfigFiles=False, interruptible=False)  # no signal handler: commands run in a thread
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        r_gap1, r_gap2 = _gap_radii(m)
        stator_ring, slots, layers = _stator_geometry(occ, m)
        rotor, magnets = _rotor_geometry(occ, m, angle)
        gap_inner = occ.addDisk(0, 0, 0, r_gap1, r_gap1)
        gap_outer = occ.addDisk(0, 0, 0, r_gap2, r_gap2)
        gap_band, _ = occ.cut([(2, gap_outer)], [(2, gap_inner)])
        domain = occ.addDisk(0, 0, 0, m.boundary, m.boundary)
        occ.synchronize()
        tools = ([(2, s) for s in slots] + [(2, t) for _, _, t in layers] + [(2, rotor)] +
                 [(2, s) for _, s in magnets] + gap_band + stator_ring)
        occ.fragment([(2, domain)], tools)
        occ.synchronize()
        _size_fields(m, size)
        gmsh.model.mesh.generate(2)
        xy, tris = _read_mesh()
        return (xy, tris, *_classify(m, angle, xy, tris), (r_gap1, r_gap2))
    finally:
        gmsh.finalize()


def _part_mesh(m: Machine, size: float, inner: bool, nodes: int):
    """One side of the moving band, meshed once with the rotor at angle 0: inside the band's inner circle
    (inner) or outside its outer one. Each is the stator's side or the rotor's, as the machine is built. The
    band's circle is cut into `nodes` equal pieces. (xy, triangles, the circle's nodes in angle order.)"""
    import gmsh

    gmsh.initialize(["-noenv"], readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        r_gap1, r_gap2 = _gap_radii(m)
        if inner == m.outer_rotor:  # the stator's side
            stator_ring, slots, layers = _stator_geometry(occ, m)
            tools = [(2, s) for s in slots] + [(2, t) for _, _, t in layers] + stator_ring
        else:
            rotor, magnets = _rotor_geometry(occ, m, 0.0)
            tools = [(2, rotor)] + [(2, s) for _, s in magnets]
        ring = r_gap1 if inner else r_gap2
        if inner:
            domain = [(2, occ.addDisk(0, 0, 0, r_gap1, r_gap1))]
        else:
            whole = occ.addDisk(0, 0, 0, m.boundary, m.boundary)
            hole = occ.addDisk(0, 0, 0, r_gap2, r_gap2)
            domain, _ = occ.cut([(2, whole)], [(2, hole)])
        occ.synchronize()
        occ.fragment(domain, tools)
        occ.synchronize()
        _size_fields(m, size)
        for _, c in gmsh.model.getEntities(1):
            if abs(_curve_radius(c) - ring) <= 1e-9 * ring:
                gmsh.model.mesh.setTransfiniteCurve(c, nodes + 1)
        gmsh.model.mesh.generate(2)
        xy, tris = _read_mesh()
        r = np.hypot(xy[:, 0], xy[:, 1])
        return xy, tris, _ring_order(xy, ring, nodes)
    finally:
        gmsh.finalize()


def _ring_order(xy: np.ndarray, ring: float, n: int) -> np.ndarray:
    """The n nodes on the band's circle in order round it from angle 0: node i at angle 2 pi i / n (each found by
    rounding its angle to the nearest step, so both compilers order them alike)."""
    r = np.hypot(xy[:, 0], xy[:, 1])
    on = np.nonzero(np.abs(r - ring) <= 1e-9 * ring)[0]
    at = np.full(n, -1)
    for v in on:
        k = int(math.floor(math.atan2(xy[v, 1], xy[v, 0]) / (2 * math.pi / n) + 0.5)) % n
        at[k] = v
    if len(on) != n or (at < 0).any():
        raise ValueError(f"the moving band's circle has {len(on)} nodes, not {n} evenly spaced")
    return at


def _parts(m: Machine, size: float, nodes: int):
    key = (m, float(size), nodes)
    if key not in _PARTS:
        while len(_PARTS) >= 4:
            _PARTS.pop(next(iter(_PARTS)))
        _PARTS[key] = (_part_mesh(m, size, True, nodes), _part_mesh(m, size, False, nodes))
    return _PARTS[key]


def _banded(m: Machine, angle: float, size: float, steps: int = 1, slip: float = 0.0):
    """The section at a rotor angle from the two fixed meshes: the rotor's side turned by the angle, the stator's
    as it is, and between them a band of triangles joining the two circles' nodes, all that changes with the angle.
    At an angle that is a whole number of the band's steps (band_fits; band_nodes(m, steps) makes every angle of an
    analysis one) the rotor's nodes lie across from the stator's, and each quadrilateral between them is cut along
    alternate diagonals (no lean either way). `slip` joins the band as if the rotor had turned that much further
    (its nodes as they were), so the band leans: a planted fault, for a test that a wrong band shows."""
    n = band_nodes(m, steps)
    (xa, ta, ra), (xb, tb, rb) = _parts(m, size, n)
    c, s = math.cos(angle), math.sin(angle)

    def turned(xy):
        return np.stack([xy[:, 0] * c - xy[:, 1] * s, xy[:, 0] * s + xy[:, 1] * c], axis=1)
    inner_turns = not m.outer_rotor
    xy = np.concatenate([turned(xa) if inner_turns else xa, xb if inner_turns else turned(xb)])
    off = len(xa)
    turn = (angle + slip) * n / (2 * math.pi)  # the turn in the band's steps
    near = math.floor(turn + 0.5) if inner_turns else -math.floor(turn + 0.5)  # inner node i faces outer i + near
    band = []
    for i in range(n):
        a1, a2 = ra[i], ra[(i + 1) % n]
        b1, b2 = off + rb[(i + near) % n], off + rb[(i + near + 1) % n]
        band += [[a1, b1, b2], [a1, b2, a2]] if i % 2 == 0 else [[a1, b1, a2], [a2, b1, b2]]
    tris = np.concatenate([ta, tb + off, np.array(band, dtype=ta.dtype)])
    return (xy, tris, *_classify(m, angle, xy, tris), _gap_radii(m))


def _classify(m: Machine, angle: float, xy: np.ndarray, tris: np.ndarray):
    """Each element's region by its centroid (robust against fragment renumbering), its coil and layer."""
    R_so, R_b = m.stator_outer, m.bore
    r_mo, r_y = m.rotor_outer, m.rotor_yoke
    is_outer = m.outer_rotor
    r_mi = R_so + m.airgap
    r_mx = r_mi + m.magnet_thickness
    r_gap1, r_gap2 = _gap_radii(m)
    s0, s1 = m.slot_span
    pole = math.pi / m.pole_pairs
    span = pole * m.magnet_arc
    cen = xy[tris].mean(axis=1)
    r = np.hypot(cen[:, 0], cen[:, 1])
    th = np.arctan2(cen[:, 1], cen[:, 0])
    kind = np.full(len(tris), 7)
    coil = np.full(len(tris), -1)
    layer = np.full(len(tris), -1)
    if is_outer:
        kind[r >= r_mx] = 2
        mag = (r > r_mi) & (r < r_mx)
    else:
        kind[r <= r_y] = 2
        mag = (r > r_y) & (r < r_mo)
    rel = np.mod(th - angle + pole / 2, pole) - pole / 2  # angle from the nearest pole centre
    polei = np.floor(np.mod(th - angle + pole / 2, 2 * math.pi) / pole).astype(int)
    in_arc = mag & (np.abs(rel) <= span / 2 * (1 + 1e-6))
    kind[in_arc & (polei % 2 == 0)] = 3
    kind[in_arc & (polei % 2 == 1)] = 4
    kind[(r >= r_gap1) & (r <= r_gap2)] = 6
    st = (r >= R_b) & (r <= R_so) if is_outer else r >= R_b
    if m.slotless:
        kind[st] = 1
    else:
        sp = 2 * math.pi / m.slots
        k_near = np.mod(np.round(th / sp), m.slots).astype(int)
        local = th - k_near * sp
        # position in the slot's own frame
        xl = r * np.cos(local)
        yl = r * np.sin(local)
        c0, c1 = m.coil_span
        in_slot = st & (np.abs(yl) <= m.half_width(xl)) & ((xl >= s0) & (xl <= c1) if is_outer else (xl >= c0 if m.tip_depth > 0 else True) & (xl <= s1))
        t0, t1 = m.tip_span
        mouth = st & (np.abs(yl) <= m.slot_opening / 2) & (xl > t0 if is_outer else xl < t1) & ~in_slot
        kind[st & ~in_slot & ~mouth] = 1
        kind[in_slot] = 5  # the opening stays air
        coil[in_slot] = k_near[in_slot]
        # layer 0 is the half next to the gap
        mid = (c0 + c1) / 2
        layer[in_slot] = ((xl[in_slot] < mid) if is_outer else (xl[in_slot] > mid)).astype(int)
    return kind, coil, layer


def _quad(occ, m: Machine, x0: float, x1: float) -> int:
    """A slot between parallel-sided teeth from x0 to x1 along its centre line (slot 0's frame): a trapezoid."""
    pts = [occ.addPoint(x0, -m.half_width(x0), 0), occ.addPoint(x1, -m.half_width(x1), 0),
           occ.addPoint(x1, m.half_width(x1), 0), occ.addPoint(x0, m.half_width(x0), 0)]
    lines = [occ.addLine(pts[k], pts[(k + 1) % 4]) for k in range(4)]
    return occ.addPlaneSurface([occ.addCurveLoop(lines)])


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
    """Coil-side signs per (slot, layer) for phases a, b and c, each laid out by the star of slots with its axis a
    third of an electrical period after the one before. (Shifting phase a by slots / (pole pairs x phases) slots
    only works when that is a whole number; for a fractional-slot machine such as 24 slots and 28 poles it rounded
    phases b and c onto the same coils.)"""
    return {name: winding(m, j) for j, name in enumerate(("a", "b", "c"))}


def winding(m: Machine, which: int = 0) -> np.ndarray:
    """Coil-side signs per (slot, layer) of phase `which` (0 is A): a distributed (q >= 1) or concentrated
    double-layer winding laid out by the star of slots: each coil side is assigned to the phase band its EMF phasor
    falls in. Worked in whole numbers (a unit of a quarter-phase-belt over the slot count), so a phasor on a band's
    edge always falls the same way."""
    ph, n = m.phases, m.slots
    signs = np.zeros((n, 2))
    pitch = max(1, round(n / (2 * m.pole_pairs)))
    for k in range(n):
        for layer in (0, 1):
            # layer 1 of slot k carries the return of a coil whose go side is in slot k - pitch
            slot = k if layer == 0 else (k - pitch) % n
            sgn = 1.0 if layer == 0 else -1.0
            # electrical angle of the slot less the phase's own axis, plus half a band, in units of 2 pi / (4 ph n)
            x = (4 * ph * m.pole_pairs * slot + 4 * n * (ph - which) + n) % (4 * ph * n)
            band = x // (2 * n)
            phase, rev = band % ph, band // ph % 2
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
          max_iter: int = 40, band: int = 1) -> Field:
    """The field at a rotor angle (mechanical, rad) with instantaneous phase currents (A, per turn); band: the
    moving band's steps in a turn (1 or more), or 0 for the whole section meshed again (see _mesh)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve

    xy, tris, kind, coil, layer, gap = _mesh(m, angle, size, band)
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
    fixed = r_nodes >= m.boundary * (1 - 1e-6)
    used = np.zeros(n, dtype=bool)
    used[tris.ravel()] = True  # geometry construction points belong to no element
    free = used & ~fixed
    rows = np.repeat(tris, 3, axis=1).ravel()
    cols = np.tile(tris, (1, 3)).ravel()
    s_el = bcoef[:, :, None] * bcoef[:, None, :] + ccoef[:, :, None] * ccoef[:, None, :]
    # the sources: the coil currents, and the magnets' remanence (their reluctivity does not change)
    f = np.zeros(n)
    np.add.at(f, tris.ravel(), np.repeat(j * area / 3, 3))
    fm = (1 / (MU0 * mu_r) * area)[:, None] * (br[:, 0:1] * ccoef - br[:, 1:2] * bcoef)
    np.add.at(f, tris.ravel(), fm.ravel())

    def state(a):
        """Each element's reluctivity, its derivative by B squared (zero outside the iron), and S a."""
        g = bcoef * (bcoef * a[tris]).sum(axis=1)[:, None] + ccoef * (ccoef * a[tris]).sum(axis=1)[:, None]
        bx = (ccoef * a[tris]).sum(axis=1)
        by = -(bcoef * a[tris]).sum(axis=1)
        b2 = bx * bx + by * by
        nu = 1 / (MU0 * mu_r)
        dnu = np.zeros(len(tris))
        sat = (b2 / 1.55 ** 2) ** 4
        mu_i = iron_mu_r(np.sqrt(b2[iron]))
        nu[iron] = 1 / (MU0 * mu_i)
        # d nu / d(B^2) of mu_r = 1 + 3999 / (1 + (B / 1.55)^8): 4 * 3999 B^6 / (1.55^8 mu0 mu_r^2 (1 + s)^2)
        dnu[iron] = 4 * 3999 * b2[iron] ** 3 / (1.55 ** 8 * MU0 * mu_i ** 2 * (1 + sat[iron]) ** 2)
        return nu, dnu, g

    def residual(a):
        nu, dnu, g = state(a)
        r = np.zeros(n)
        np.add.at(r, tris.ravel(), ((nu * area)[:, None] * g).ravel())
        return r - f, nu, dnu, g

    # Newton-Raphson on the vector potential: the first step, from zero, is the linear solve with the iron at mu_r
    # 4000; each step after solves the Jacobian K(nu) + 2 nu' (S a)(S a)^T, symmetric and positive definite for a
    # saturating steel, and halves the step while that does not lower the residual
    a = np.zeros(n)
    nu0 = 1 / (MU0 * mu_r)
    ke = (nu0 * area)[:, None, None] * s_el
    K = coo_matrix((ke.ravel(), (rows, cols)), shape=(n, n)).tocsr()
    a[free] = spsolve(K[free][:, free], f[free])
    it = 1
    res, nu, dnu, g = residual(a)
    norm = np.linalg.norm(res[free])
    for it in range(2, max_iter + 1):
        ke = (nu * area)[:, None, None] * s_el + (2 * dnu * area)[:, None, None] * g[:, :, None] * g[:, None, :]
        J = coo_matrix((ke.ravel(), (rows, cols)), shape=(n, n)).tocsr()
        step = np.zeros(n)
        step[free] = spsolve(J[free][:, free], -res[free])
        scale = 1.0
        for _ in range(8):
            trial = a + scale * step
            res_t, nu_t, dnu_t, g_t = residual(trial)
            norm_t = np.linalg.norm(res_t[free])
            if norm_t < norm or scale < 0.01:
                break
            scale /= 2
        a, res, nu, dnu, g, norm = trial, res_t, nu_t, dnu_t, g_t, norm_t
        if np.max(np.abs(scale * step)) <= 1e-7 * np.max(np.abs(a)):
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
    inside = m.length / (MU0 * (r2 - r1)) * float((r * br * bt * fld.area[sel]).sum())
    return -inside if m.outer_rotor else inside  # an outer rotor takes the reaction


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


# Iron loss: the stator's flux density sampled at points fixed in the stator, over the no-load sweep of an
# electrical period. One slot pitch is sampled (slot 0 at its middle) and counted for every slot: with no current,
# each tooth sees the same magnets pass, only later. Each point takes the field of the stator-iron triangle whose
# centre is nearest (the field is constant over a first-order triangle).
LOSS_RADIAL, LOSS_ANGULAR = 10, 24


def loss_points(m: Machine) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(x, y, area) of the sample points in one slot pitch of stator iron; the areas are of the whole stator, the
    pitch's points standing for every slot's."""
    pitch = 2 * math.pi / m.slots
    dr = (m.stator_outer - m.bore) / LOSS_RADIAL
    dt = pitch / LOSS_ANGULAR
    xs, ys, ws = [], [], []
    for i in range(LOSS_RADIAL):
        r = m.bore + (i + 0.5) * dr
        for j in range(LOSS_ANGULAR):
            th = -pitch / 2 + (j + 0.5) * dt
            x, y = r * math.cos(th), r * math.sin(th)
            if not m.slotless and (m.coil_span[0] <= x <= m.coil_span[1] and abs(y) <= m.half_width(x)
                                   or m.tip_span[0] <= x <= m.tip_span[1] and abs(y) <= m.slot_opening / 2):
                continue  # in slot 0
            xs.append(x)
            ys.append(y)
            ws.append(r * dr * dt * m.slots)
    return np.array(xs), np.array(ys), np.array(ws)


def sampled_b(fld: Field, px: np.ndarray, py: np.ndarray) -> np.ndarray:
    """(n, 2) flux density at the points: that of the stator-iron triangle with the nearest centre."""
    sel = fld.kind == 1
    cen = fld.xy[fld.tris[sel]].mean(axis=1)
    b = fld.b[sel]
    d2 = (cen[None, :, 0] - px[:, None]) ** 2 + (cen[None, :, 1] - py[:, None]) ** 2
    return b[np.argmin(d2, axis=1)]


def loss_terms(bx: np.ndarray, by: np.ndarray) -> dict:
    """From each point's flux density over one electrical period (rows: the positions, evenly spaced): the peak of
    its magnitude (the waveform rebuilt from its harmonics, sampled finely), the sum over harmonics h of
    h^2 B_h^2 and of h^1.5 B_h^1.5, each component's amplitude counted (a rotating field loses in both), for the
    eddy and excess terms of the loss at a frequency."""
    n = bx.shape[0]
    top = (n - 1) // 2  # harmonics below the Nyquist rate of the sweep
    fx, fy = np.fft.rfft(bx, axis=0), np.fft.rfft(by, axis=0)
    h = np.arange(1, top + 1)[:, None]
    ax, ay = 2 * np.abs(fx[1:top + 1]) / n, 2 * np.abs(fy[1:top + 1]) / n
    s2 = (h ** 2 * (ax ** 2 + ay ** 2)).sum(axis=0)
    s15 = (h ** 1.5 * (ax ** 1.5 + ay ** 1.5)).sum(axis=0)
    ph = np.linspace(0, 2 * math.pi, 360, endpoint=False)[:, None, None]
    rx = (fx[0].real / n + (ax[None] * np.cos(h[None] * ph + np.angle(fx[1:top + 1])[None])).sum(axis=1))
    ry = (fy[0].real / n + (ay[None] * np.cos(h[None] * ph + np.angle(fy[1:top + 1])[None])).sum(axis=1))
    peak = np.sqrt(rx ** 2 + ry ** 2).max(axis=0)
    return {"peak": peak, "s2": s2, "s15": s15}


# thyssenkrupp powercore traction 035-220Y300 (DIN EN 10303 NO35-22, 0.35 mm), its typical loss tables at 50, 60,
# 200, 400, 500 and 2000 Hz, 0.3 to 1.5 T (77 points), fitted to p = kh f B^alpha + kc f^2 B^2 + ke (f B)^1.5 in
# W/kg: 6.6 % rms, 18.5 % at worst.
STEEL = {"kh": 0.016448, "alpha": 1.9448, "kc": 4.1605e-05, "ke": 7.8916e-04, "density": 7650.0}


def iron_loss(m: Machine, r: dict, speed: float, steel: dict = STEEL, build: float = 1.0) -> float:
    """Stator iron loss (W) at a mechanical speed (rad/s) from an analysis's no-load samples: hysteresis on each
    point's peak, eddy and excess on its harmonics, times the stack length and the steel's density, times a build
    factor for what punching and assembly add (datasheet strips have none)."""
    f = m.pole_pairs * abs(speed) / (2 * math.pi)
    L = r["loss"]
    per_kg = steel["kh"] * f * L["peak"] ** steel["alpha"] + steel["kc"] * f ** 2 * L["s2"] + steel["ke"] * f ** 1.5 * L["s15"]
    return float(build * steel["density"] * m.length * (L["area"] * per_kg).sum())


def cogging_period(m: Machine) -> float:
    """The cogging torque's period, mechanical rad: 2 pi over the least common multiple of slots and poles."""
    return 2 * math.pi / math.lcm(m.slots, 2 * m.pole_pairs)


def skew_offsets(skew: float, steps: int) -> list:
    """The rotor slices' angles about the mean (mechanical rad) for a step skew of `steps` slices spread evenly over
    `skew`: slice j at skew ((j + 1/2) / steps - 1/2), so that with skew one cogging period the slices' cogging
    fundamentals cancel exactly, and more steps tend to a continuous skew of that angle."""
    if steps <= 1:
        return [0.0]
    return [skew * ((j + 0.5) / steps - 0.5) for j in range(steps)]


DEMAG_SHARE = 0.01  # the share of the magnets' area whose field is reported as the worst


def h_along(m: Machine, fld: Field) -> tuple[np.ndarray, np.ndarray]:
    """The field strength along the magnetisation in each magnet element (A/m) and the element's area: H = (B . u -
    Br) / (mu0 mu_r), u the magnetisation's direction there (radial, out on the north poles, in on the south)."""
    mu0 = 4e-7 * math.pi
    hs, ws = [], []
    for k, sgn in ((3, 1.0), (4, -1.0)):
        sel = fld.kind == k
        cen = fld.xy[fld.tris[sel]].mean(axis=1)
        th = np.arctan2(cen[:, 1], cen[:, 0])
        bpar = sgn * (fld.b[sel, 0] * np.cos(th) + fld.b[sel, 1] * np.sin(th))
        hs.append((bpar - m.remanence) / (mu0 * m.magnet_mu_r))
        ws.append(fld.area[sel])
    return np.concatenate(hs), np.concatenate(ws)


def worst_h(h: np.ndarray, w: np.ndarray) -> float:
    """The field strength below which DEMAG_SHARE of the magnets' area lies (the single worst element sits at a
    corner where the field is singular, and moves with the mesh)."""
    order = np.argsort(h)
    cum = np.cumsum(w[order])
    return float(h[order][np.searchsorted(cum, DEMAG_SHARE * cum[-1])])


def _solve_task(task):
    """One solve for a worker process of analyze's pool: (machine, angle, ia, ib, ic, size, band)."""
    m, th, ia, ib, ic, size, band = task
    return solve(m, th, ia, ib, ic, size, band=band)


def analyze(m: Machine, current: float, positions: int, size: float, skew: float = 0.0, steps: int = 1,
            jobs: int = 1, band: bool = True) -> dict:
    band_steps = turn_steps(m, positions) if band else 0
    """Flux linkage over an electrical period with no current (its fundamental gives the magnet flux and the
    back-EMF constant); cogging over one cogging period (2 pi / lcm(slots, poles)), also with no current; then
    average torque and ripple with q-axis current over a sixth of a period (the ripple period of a 3-phase machine),
    with the worst demagnetising field in the magnets; then d- and q-axis inductances from the flux-linkage change
    with current at the aligned position. A step skew solves each rotor slice at its own angle, the stator's
    currents the same, and averages the slices (each a 2D section of its share of the length)."""
    p = m.pole_pairs
    period = 2 * math.pi / p
    offs = skew_offsets(skew, steps)
    psis = []
    bpeak = gap = 0.0
    px, py, pa = loss_points(m)
    bs = [[] for _ in offs]

    solved: dict = {}

    def sliced(th, ia, ib, ic):  # each rotor angle and set of currents solved once (angle 0 recurs in every sweep)
        key = (th, ia, ib, ic)
        if key not in solved:
            solved[key] = [solve(m, th + o, ia, ib, ic, size, band=band_steps) for o in offs]
        return solved[key]

    def ahead(keys):
        """With jobs above 1, the solves these sweeps will ask for, side by side in that many processes (each solve
        is independent; the answers are the same as one at a time)."""
        if jobs <= 1:
            return
        todo = [k for k in dict.fromkeys(keys) if k not in solved]
        tasks = [(m, th + o, ia, ib, ic, size, band_steps) for th, ia, ib, ic in todo for o in offs]
        if len(tasks) < 2:
            return
        import multiprocessing as mp
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=min(jobs, len(tasks)), mp_context=mp.get_context("spawn")) as pool:
            fields = list(pool.map(_solve_task, tasks))
        for i, key in enumerate(todo):
            solved[key] = fields[i * len(offs):(i + 1) * len(offs)]

    def mean(xs):
        return sum(xs) / len(xs)
    cp = cogging_period(m)
    ahead([(k * period / positions, 0.0, 0.0, 0.0) for k in range(positions)]
          + [(k * cp / positions, 0.0, 0.0, 0.0) for k in range(positions)])
    for k in range(positions):
        fs = sliced(k * period / positions, 0.0, 0.0, 0.0)
        for j, f in enumerate(fs):
            bs[j].append(sampled_b(f, px, py))
            iron = (f.kind == 1) | (f.kind == 2)
            bpeak = max(bpeak, float(np.percentile(np.hypot(f.b[iron, 0], f.b[iron, 1]), 99)))
            gap = max(gap, gap_flux_density(f))
        psis.append(mean([flux_linkage(m, f) for f in fs]))
    n = len(psis)
    c = sum(v * math.cos(2 * math.pi * k / n) for k, v in enumerate(psis)) * 2 / n
    s = sum(v * math.sin(2 * math.pi * k / n) for k, v in enumerate(psis)) * 2 / n
    amp, ph = math.hypot(c, s), math.atan2(s, c)
    cog = [mean([torque(m, f) for f in sliced(k * cp / positions, 0.0, 0.0, 0.0)]) for k in range(positions)]

    def theta_d(th):  # psi_a = amp cos(p th - ph): the d axis sits at electrical angle p th - ph from phase a
        return p * th - ph
    torques = []
    min_h = math.inf
    loaded = [(k * (math.pi / (3 * p)) / positions,) for k in range(positions)]
    ahead([(th, *currents(0.0, current, theta_d(th))) for (th,) in loaded]
          + ([(0.0, *currents(current, 0.0, theta_d(0.0))), (0.0, *currents(0.0, current, theta_d(0.0)))]
             if current > 0 else []))
    for k in range(positions):
        th = k * (math.pi / (3 * p)) / positions
        fs = sliced(th, *currents(0.0, current, theta_d(th)))
        torques.append(mean([torque(m, f) for f in fs]))
        min_h = min([min_h] + [worst_h(*h_along(m, f)) for f in fs])
    mean_t = sum(torques) / len(torques)
    ld = lq = math.nan

    def psi_mean(fs):
        abcs = [psi_abc(m, f) for f in fs]
        return tuple(mean([x[i] for x in abcs]) for i in range(3))
    if current > 0:
        psi_d0, psi_q0 = park(psi_mean(sliced(0.0, 0.0, 0.0, 0.0)), theta_d(0.0))
        psi_dd, _ = park(psi_mean(sliced(0.0, *currents(current, 0.0, theta_d(0.0)))), theta_d(0.0))
        _, psi_qq = park(psi_mean(sliced(0.0, *currents(0.0, current, theta_d(0.0)))), theta_d(0.0))
        ld = (psi_dd - psi_d0) / current
        lq = (psi_qq - psi_q0) / current
    # the loss samples: every slice's points, each standing for its share of the length
    bx = np.concatenate([np.array([b[:, 0] for b in bj]) for bj in bs], axis=1)
    by = np.concatenate([np.array([b[:, 1] for b in bj]) for bj in bs], axis=1)
    area = np.concatenate([pa / len(offs) for _ in offs])
    # how finely the loaded sweep samples one cogging period (the ripple's fastest common part)
    per_cog = positions * cp / (math.pi / (3 * p))
    return {"psi": amp, "ke": p * amp, "torque": mean_t,
            "ripple": (max(torques) - min(torques)) / abs(mean_t) if mean_t else math.nan,
            "cogging": (max(cog) - min(cog)) / 2, "ld": ld, "lq": lq, "gap": gap, "iron_peak": bpeak,
            "psi_wave": psis, "current": current, "torques": torques, "cogs": cog, "min_h": min_h,
            "per_cogging": per_cog, "skew": skew, "steps": len(offs),
            "loss": {**loss_terms(bx, by), "area": area}}


# Magnet eddy loss. Each magnet's field, followed in the rotor's frame, repeats when the rotor has turned one
# period of the machine, 2 pi / gcd(slots, pole pairs): the stator's slots and winding, with the currents turning
# with the rotor, then look the same from every magnet. So one sweep of that period, the q-axis current on, gives a
# magnet's whole waveform: the slots passing and the winding's space harmonics (large in fractional-slot windings,
# which turn against the rotor), sampled in pole 0's magnet at MAGNET_RADIAL radii by MAGNET_ACROSS angles.
MAGNET_RADIAL, MAGNET_ACROSS = 3, 24
NDFEB_RESISTIVITY = 1.5e-6  # ohm m, sintered NdFeB (datasheets give 1.4 to 1.6 micro-ohm m)


def magnet_radii(m: Machine) -> tuple[float, float]:
    if m.outer_rotor:
        r0 = m.stator_outer + m.airgap
        return r0, r0 + m.magnet_thickness
    return m.rotor_yoke, m.rotor_outer


def magnet_points(m: Machine) -> tuple[np.ndarray, np.ndarray]:
    """(r, angle) of the sample points in pole 0's magnet, its angle measured from the pole's centre: the radii
    through it, then the angles across it, MAGNET_RADIAL by MAGNET_ACROSS."""
    r0, r1 = magnet_radii(m)
    span = m.magnet_arc * math.pi / m.pole_pairs
    rs = np.array([r0 + (i + 0.5) * (r1 - r0) / MAGNET_RADIAL for i in range(MAGNET_RADIAL)])
    ts = np.array([-span / 2 + (j + 0.5) * span / MAGNET_ACROSS for j in range(MAGNET_ACROSS)])
    return np.repeat(rs, MAGNET_ACROSS), np.tile(ts, MAGNET_RADIAL)


def magnet_br(fld: Field, m: Machine, angle: float) -> np.ndarray:
    """The radial flux density across pole 0's magnet (MAGNET_ACROSS values, each the mean over the radii) with the
    rotor at angle: each point that of the magnet triangle whose centre is nearest."""
    pr, pt = magnet_points(m)
    th = pt + angle
    px, py = pr * np.cos(th), pr * np.sin(th)
    sel = (fld.kind == 3) | (fld.kind == 4)
    cen = fld.xy[fld.tris[sel]].mean(axis=1)
    b = fld.b[sel]
    d2 = (cen[None, :, 0] - px[:, None]) ** 2 + (cen[None, :, 1] - py[:, None]) ** 2
    near = b[np.argmin(d2, axis=1)]
    br = near[:, 0] * np.cos(th) + near[:, 1] * np.sin(th)
    return br.reshape(MAGNET_RADIAL, MAGNET_ACROSS).mean(axis=0)


def strip_loss(br: np.ndarray, width: float, omega1: float, sigma: float) -> float:
    """Eddy loss (W per metre of length and per metre of thickness) of a long conducting strip `width` wide,
    resistance-limited, the field normal to its face: br[k, j] its
    normal flux density at K evenly spaced instants of one period (fundamental omega1, rad/s) and J evenly spaced
    points across it. The currents run along the strip and back so that none flows net: J(x) = -sigma (dPhi/dt(x)
    less its mean across the strip), Phi(x) the flux from the edge to x; each harmonic's loss is then
    sigma (h omega1)^2 / 2 times the integral of |Phi_h - mean|^2."""
    k, j = br.shape
    dx = width / j
    f = np.fft.rfft(br, axis=0) / k
    loss = 0.0
    for h in range(1, (k - 1) // 2 + 1):
        bh = 2 * f[h]
        phi = np.cumsum(bh) * dx - bh * dx / 2
        phi = phi - phi.mean()
        loss += sigma * (h * omega1) ** 2 / 2 * float((np.abs(phi) ** 2).sum()) * dx
    return loss


def plate_factor(w: float, length: float) -> float:
    """A w by length plate's eddy loss in a uniform changing normal field, over that of a long strip w wide (the
    same length): the loss is sigma (dB/dt)^2 times a quarter of the rectangle's torsion constant (Prandtl's stress
    function solves both), so this is its torsion constant over w^3 length / 3, by Saint-Venant's series."""
    a, b = min(w, length), max(w, length)
    s = sum(math.tanh(n * math.pi * b / (2 * a)) / n ** 5 for n in range(1, 200, 2))
    j = a ** 3 * b / 3 * (1 - 192 * a / (math.pi ** 5 * b) * s)
    return j / (w ** 3 * length / 3)


def plate_loss(br: np.ndarray, width: float, length: float, omega1: float, sigma: float, terms: int = 8) -> float:
    """Eddy loss (W per metre of thickness) of a `width` by `length` plate, resistance-limited, its normal flux
    density br[k, j] at K evenly spaced instants of one period (fundamental omega1) and J evenly spaced points across
    the width, each holding across its own cell, the same all along the length (a 2D machine's field). The currents'
    stream function solves lap psi = sigma dB/dt, zero on the edges; with each time harmonic's sine series across
    the width, B_m, k_m = m pi / width, the loss is exactly
        sigma (h omega1)^2 width / 4  sum |B_m|^2 / k_m^2 (length - 2 tanh(k_m length / 2) / k_m),
    a long strip's loss less what the ends save. A uniform field gives the rectangle's torsion constant
    (plate_factor); a field that varies across the width (a slot harmonic) saves less at the ends. Sums terms * J
    terms of the series."""
    k, j = br.shape
    dx = width / j
    lo = np.arange(j) * dx
    f = np.fft.rfft(br, axis=0) / k
    km = np.arange(1, terms * j + 1) * math.pi / width
    # each cell's share of each sine coefficient: (2 / width) (cos k x0 - cos k x1) / k
    cells = (np.cos(np.outer(km, lo)) - np.cos(np.outer(km, lo + dx))) / km[:, None] * (2 / width)
    e = np.exp(-km * length)
    shape = (length - 2 * (1 - e) / (1 + e) / km) / km ** 2
    loss = 0.0
    for h in range(1, (k - 1) // 2 + 1):
        bm = cells @ (2 * f[h])
        loss += sigma * (h * omega1) ** 2 * width / 4 * float(np.sum(np.abs(bm) ** 2 * shape))
    return loss


def magnet_sweep(m: Machine, r: dict, size: float, per_slot: int, whole: bool = False, band: bool = True) -> dict:
    """Pole 0's magnet's radial flux density ("br", rows: the instants, columns: across it) over one period of
    the machine (or, whole, one turn: to check that the period is enough), per_slot positions a slot pitch, with
    the analysis's current on the q axis; "t", the periods in a turn."""
    p, s = m.pole_pairs, m.slots
    t = 1 if whole else math.gcd(s, p)
    k = per_slot * s // t
    psis = r["psi_wave"]
    n = len(psis)
    c = sum(v * math.cos(2 * math.pi * i / n) for i, v in enumerate(psis)) * 2 / n
    sn = sum(v * math.sin(2 * math.pi * i / n) for i, v in enumerate(psis)) * 2 / n
    ph = math.atan2(sn, c)
    rows = []
    for i in range(k):
        th = i * (2 * math.pi / t) / k
        f = solve(m, th, *currents(0.0, r["current"], p * th - ph), size, band=per_slot * s if band else 0)
        rows.append(magnet_br(f, m, th))
    return {"br": np.array(rows), "t": t}


def magnet_loss(m: Machine, sweep: dict, speed: float, segments: int = 1,
                resistivity: float = NDFEB_RESISTIVITY, across: int = 1) -> dict:
    """The magnets' eddy loss (W) at a mechanical speed (rad/s) from a magnet sweep, each magnet cut into
    `segments` along its length and `across` pieces across its width (a divisor of MAGNET_ACROSS), each piece a
    plate of its own (plate_loss); and the skin depth at the highest harmonic carrying a hundredth of the loss
    against the magnet's width (the loss is resistance-limited, so it is too high when that depth is smaller)."""
    br, t = sweep["br"], sweep["t"]
    omega1 = abs(speed) * t
    sigma = 1 / resistivity
    r0, r1 = magnet_radii(m)
    w = m.magnet_arc * math.pi / m.pole_pairs * (r0 + r1) / 2
    cols = br.shape[1] // across
    per_m = sum(plate_loss(br[:, q * cols:(q + 1) * cols], w / across, m.length / segments, omega1, sigma)
                for q in range(across))
    total = per_m * segments * m.magnet_thickness * 2 * m.pole_pairs
    # the harmonics' shares, for the skin depth
    k = br.shape[0]
    shares = [strip_loss(_only(br, h), w, omega1, sigma) for h in range(1, (k - 1) // 2 + 1)]
    big = max(shares) if shares else 0.0
    top = max([h for h, x in enumerate(shares, 1) if x >= 0.01 * big], default=1)
    mu = 4e-7 * math.pi * m.magnet_mu_r
    depth = math.sqrt(2 * resistivity / (top * omega1 * mu)) if omega1 > 0 else math.inf
    return {"loss": total, "width": w, "skin_depth": depth, "frequency": top * omega1 / (2 * math.pi)}


def _only(br: np.ndarray, h: int) -> np.ndarray:
    """br with only its h-th harmonic in time."""
    f = np.fft.rfft(br, axis=0)
    g = np.zeros_like(f)
    g[h] = f[h]
    return np.fft.irfft(g, n=br.shape[0], axis=0)
