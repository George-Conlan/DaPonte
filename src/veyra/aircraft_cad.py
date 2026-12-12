"""Aircraft geometry into CAD (roadmap item 108b): lofted lifting surfaces and fuselages.

A lifting surface becomes a ruled loft between NACA sections at the root and tip (chord, incidence, sweep and
dihedral as in the aerodynamic model), mirrored about the plane of symmetry unless it is a fin. A fuselage is a
body of revolution: an elliptical nose, a cylindrical middle and a tapering tail cone, along x. Parts are in
millimetres like every CAD part, so they can be given materials, weighed, exported, and meshed for CFD.

Fuselage drag (the vortex lattice sees no bodies) uses Raymer's method: turbulent flat-plate skin friction on the
wetted area times the body form factor 1 + 60 / f^3 + f / 400, with f the fineness ratio.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def _section(airfoil, chord_mm: float, le: tuple, incidence: float, vertical: bool, n: int = 30):
    import cadquery as cq

    pts = []
    for x, z in airfoil.coords(n)[:-1]:  # the closing point is added by the polygon
        # pitch the section nose-up by the incidence about its leading edge
        xr = x * math.cos(incidence) + z * math.sin(incidence)
        zr = -x * math.sin(incidence) + z * math.cos(incidence)
        if vertical:  # a fin's sections lie in the x-y plane
            pts.append(cq.Vector(le[0] + xr * chord_mm, le[1] + zr * chord_mm, le[2]))
        else:
            pts.append(cq.Vector(le[0] + xr * chord_mm, le[1], le[2] + zr * chord_mm))
    return cq.Wire.makePolygon(pts, close=True)


def surface_solid(s):
    """CadQuery Workplane for a vlm.Surface (metres in the model, millimetres in CAD)."""
    import cadquery as cq

    mm = 1000.0
    x0, y0, z0 = (c * mm for c in s.at)
    half = (s.span if s.vertical else s.span / 2) * mm
    root_le = (x0, y0, z0)
    if s.vertical:
        tip_le = (x0 + half * math.tan(s.sweep), y0, z0 + half)
    else:
        tip_le = (x0 + half * math.tan(s.sweep), y0 + half * math.cos(s.dihedral), z0 + half * math.sin(s.dihedral))
    w_root = _section(s.airfoil, s.root_chord * mm, root_le, s.incidence, s.vertical)
    w_tip = _section(s.airfoil, s.tip_chord * mm, tip_le, s.incidence + s.twist, s.vertical)
    solid = cq.Solid.makeLoft([w_root, w_tip], True)
    if not s.vertical:
        mirrored = solid.mirror("XZ", cq.Vector(0, y0, 0))
        solid = solid.fuse(mirrored).clean()
    return cq.Workplane("XY").newObject([solid])


@dataclass(frozen=True)
class Fuselage:
    name: str
    length: float  # m
    diameter: float
    at: tuple  # nose tip, m
    nose: float = 0.2  # share of the length in the nose
    tail: float = 0.35  # share in the tail cone

    def wetted_area(self) -> float:
        r = self.diameter / 2
        ln, lt = self.nose * self.length, self.tail * self.length
        lm = self.length - ln - lt
        # half prolate spheroid nose (approximated by its mean), cylinder, cone tail to a point
        nose = math.pi * r * (r + ln * math.asin(math.sqrt(max(0.0, 1 - r * r / ln ** 2))) /
                              math.sqrt(max(1e-12, 1 - r * r / ln ** 2))) if ln > r else 2 * math.pi * r * r
        return nose + 2 * math.pi * r * lm + math.pi * r * math.hypot(r, lt)

    def form_factor(self) -> float:
        f = self.length / self.diameter
        return 1 + 60 / f ** 3 + f / 400

    def drag_area(self, reynolds_per_m: float) -> float:
        """C_D x reference area contributed (m^2): skin friction on the wetted area times the form factor."""
        re = reynolds_per_m * self.length
        cf = 0.455 / math.log10(re) ** 2.58  # Prandtl-Schlichting turbulent flat plate
        return cf * self.form_factor() * self.wetted_area()

    def solid(self):
        import cadquery as cq

        mm = 1000.0
        r = self.diameter / 2 * mm
        ln, lt = self.nose * self.length * mm, self.tail * self.length * mm
        L = self.length * mm
        pts = []
        for k in range(16):  # elliptical nose profile
            t = k / 15
            pts.append((ln * (1 - math.cos(t * math.pi / 2)), r * math.sin(t * math.pi / 2)))
        pts.append((L - lt, r))
        pts.append((L, 0.0))
        prof = [(0.0, 0.0)] + pts[1:]
        wp = cq.Workplane("XY").polyline(prof).close().revolve(360, (0, 0, 0), (1, 0, 0))
        x0, y0, z0 = (c * mm for c in self.at)
        return wp.translate((x0, y0, z0))
