"""Consumer products (roadmap item 123): vessels and their capacity, moldability checks, and drop estimates.

Vessels are bodies of revolution described by their outer profile (radius against height, base to rim) and wall
thicknesses; the solid is the revolved wall, and the capacity is the volume inside the inner profile up to the
rim, integrated exactly over its straight segments (frustums).

Moldability on any CAD part, sampled over its faces (points on a grid in each face's parameter space):
- draft: a face's draft is the angle between its surface and the pull direction, 90 deg minus the angle between
  its normal and the pull; faces running along the pull (side walls) need at least the stated draft to release;
- wall thickness: the shortest chord through the material from each sample point, along the inward normal or
  across the surface, so a rim reads its width rather than its length;
- undercuts: a point is an undercut when a ray from it toward its mold half (along +pull for faces looking
  that way, -pull otherwise) hits the part again, so the mold could not withdraw.
Sampling can miss features smaller than its spacing; reports state how many points were checked.

Drop estimate (energy method): a static study gives the part's stiffness k = P / delta under a load P applied
where it lands; a mass m dropped from h then peaks at F = sqrt(2 m g h k) (all the drop energy stored
elastically, no damping, no plastic flow), and the stress scales linearly: sigma = sigma_study F / P. This is a
quasi-static, conservative screening number, not an explicit-dynamics impact simulation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Vessel:
    name: str
    profile: tuple  # ((r, z), ...) outer radius against height, m, base (z = 0) to rim
    wall: float  # m
    base: float  # m

    def inner(self) -> list:
        """Inner profile, offset by the wall horizontally and by the base thickness at the bottom."""
        pts = []
        for r, z in self.profile:
            pts.append((max(r - self.wall, 0.0), max(z, self.base)))
        return pts

    def capacity(self) -> float:
        pts = self.inner()
        v = 0.0
        for (r0, z0), (r1, z1) in zip(pts, pts[1:]):
            h = z1 - z0
            if h > 0:
                v += math.pi * h / 3 * (r0 * r0 + r0 * r1 + r1 * r1)
        return v

    def solid(self):
        """CadQuery Workplane, millimetres: the revolved wall (outer profile, inner profile, closed at the base)."""
        import cadquery as cq

        mm = 1000.0
        outer = [(r * mm, z * mm) for r, z in self.profile]
        inner = [(r * mm, z * mm) for r, z in self.inner()]
        # closed section in the x-z plane: axis at the base, out along the base, up the outside, back down the inside
        poly = [(0.0, 0.0)] + outer + list(reversed(inner)) + [(0.0, self.base * mm)]
        clean = [poly[0]]
        for p in poly[1:]:
            if math.dist(p, clean[-1]) > 1e-6:
                clean.append(p)
        return cq.Workplane("XZ").polyline(clean).close().revolve(360, (0, 0, 0), (0, 1, 0))


def _samples(face, n: int = 5):
    """(point, outward normal) samples over a face's parameter domain."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED

    s = BRepAdaptor_Surface(face)
    u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
    cls = BRepTopAdaptor_FClass2d(face, 1e-7)
    out = []
    for i in range(n):
        for j in range(n):
            u = u0 + (u1 - u0) * (i + 0.5) / n
            v = v0 + (v1 - v0) * (j + 0.5) / n
            if cls.Perform(gp_Pnt2d(u, v)) != TopAbs_IN:
                continue
            props = BRepLProp_SLProps(s, u, v, 1, 1e-6)
            if not props.IsNormalDefined():
                continue
            p, nrm = props.Value(), props.Normal()
            if face.Orientation() == TopAbs_REVERSED:
                nrm.Reverse()
            out.append(((p.X(), p.Y(), p.Z()), (nrm.X(), nrm.Y(), nrm.Z())))
    return out


def _faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        yield TopoDS.Face_s(exp.Current())
        exp.Next()


def _ray_hits(shape, origin, direction, eps: float):
    """Distances along a ray (mm) to the part's surfaces, beyond eps."""
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

    inter = IntCurvesFace_ShapeIntersector()
    inter.Load(shape, 1e-6)
    inter.Perform(gp_Lin(gp_Pnt(*origin), gp_Dir(*direction)), eps, 1e9)
    return sorted(inter.WParameter(k) for k in range(1, inter.NbPnt() + 1))


def _inside(shape, p) -> bool:
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN

    c = BRepClass3d_SolidClassifier(shape, gp_Pnt(*p), 1e-7)
    return c.State() == TopAbs_IN


def _thickness(shape, p, nrm, eps: float = 0.01):
    """Local wall thickness (mm) at a surface point: the shortest chord through the material, along the inward
    normal or across the surface (two tangent directions, both ways), so rims and edges read their width, not
    their length."""
    inward = tuple(-c for c in nrm)
    if not _inside(shape, tuple(p[i] + inward[i] * eps for i in range(3))):
        inward = tuple(nrm)  # the face's normal points into the material
        if not _inside(shape, tuple(p[i] + inward[i] * eps for i in range(3))):
            return None
    q = tuple(p[i] + inward[i] * eps for i in range(3))
    best = None
    hits = _ray_hits(shape, q, inward, 1e-9)
    if hits:
        best = hits[0] + eps
    # two tangent directions perpendicular to the normal
    a = (1.0, 0.0, 0.0) if abs(inward[0]) < 0.9 else (0.0, 1.0, 0.0)
    t1 = (inward[1] * a[2] - inward[2] * a[1], inward[2] * a[0] - inward[0] * a[2], inward[0] * a[1] - inward[1] * a[0])
    ln = math.sqrt(sum(c * c for c in t1))
    t1 = tuple(c / ln for c in t1)
    t2 = (inward[1] * t1[2] - inward[2] * t1[1], inward[2] * t1[0] - inward[0] * t1[2],
          inward[0] * t1[1] - inward[1] * t1[0])
    for t in (t1, t2):
        fw = _ray_hits(shape, q, t, 1e-9)
        bw = _ray_hits(shape, q, tuple(-c for c in t), 1e-9)
        if fw and bw:
            chord = fw[0] + bw[0]
            best = chord if best is None else min(best, chord)
    return best


def mold_checks(shape, pull: tuple, min_draft: float, n: int = 5) -> dict:
    """Draft, thickness and undercut samples over every face (shape in mm)."""
    pl = math.sqrt(sum(c * c for c in pull))
    pull = tuple(c / pl for c in pull)
    low_draft, thick, undercut, total = [], [], [], 0
    for face in _faces(shape):
        for p, nrm in _samples(face, n):
            total += 1
            dot = sum(a * b for a, b in zip(nrm, pull))
            draft = math.degrees(math.asin(max(-1.0, min(1.0, abs(dot)))))  # 0 for a wall along the pull
            if draft < math.degrees(min_draft) - 1e-9 and abs(dot) < math.sin(math.radians(89.9)):
                low_draft.append((p, draft))
            t = _thickness(shape, p, nrm)
            if t is not None:
                thick.append((p, t))
            side = pull if dot > 1e-9 else tuple(-c for c in pull) if dot < -1e-9 else None
            if side is not None:
                start = tuple(p[i] + nrm[i] * 1e-3 for i in range(3))
                if _ray_hits(shape, start, side, 1e-3):
                    undercut.append(p)
    return {"low_draft": low_draft, "thickness": thick, "undercut": undercut, "samples": total}


def drop(stress: float, disp: float, load: float, mass: float, height: float) -> tuple[float, float]:
    """(peak force N, peak stress Pa) for a drop, from a static study's stress and displacement under `load`."""
    k = load / disp
    f = math.sqrt(2 * mass * 9.80665 * height * k)
    return f, stress * f / load
