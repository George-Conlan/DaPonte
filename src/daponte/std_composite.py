"""std.composite: composite laminates for any module (roadmap item 110).

    import std.composite as comp;
    export const ply = comp.carbon();                       // or comp.ply(e1:, e2:, g12:, nu12:, xt:, ...)
    export const skin = comp.laminate(ply, angles: [0 deg, 45 deg, -45 deg, 90 deg], symmetric: true);
    export const ex = skin.ex;
    export const holds = comp.check(skin, nx: 300 [N/mm], nxy: 50 [N/mm], min_factor: 1.5);
    export const buckles_at = comp.buckling(stiffness: skin.ex, poisson: 0.3, thickness: skin.thickness,
                                            width: 120 mm);

Running loads are per width (N/mm), running moments per width (N, i.e. N*mm/mm). The theory and its limits are in
composite.py.
"""

from __future__ import annotations

import math

import numpy as np

from . import composite as C
from . import typesys as T
from . import units

PA = units.dim(M=1, L=-1, T=-2)
RUN = units.dim(M=1, T=-2)  # N/m
RUNM = units.dim(M=1, L=1, T=-2)  # N m / m = N

T.OPAQUE_MEMBERS["Laminate"] = {"thickness": T.QType(units.dim(L=1)), "ex": T.QType(PA), "ey": T.QType(PA),
                                "gxy": T.QType(PA), "nu_xy": T.SCALAR, "report": T.TEXT}


def _q(value, dim, unit=None, kind=None):
    from .evaluator import Q

    return Q(value, dim, kind, units.parse(unit) if unit else None)


class PlyVal:
    def __init__(self, p: C.Ply):
        self.p = p

    def daponte_fmt(self) -> str:
        p = self.p
        return f"Ply({p.name}: E1 {p.e1 / 1e9:g} GPa, E2 {p.e2 / 1e9:g} GPa, t {p.thickness * 1000:g} mm)"

    def daponte_key(self):
        return ("ply", self.p)


class LaminateVal:
    def __init__(self, lam: C.Laminate):
        self.lam = lam

    def report(self) -> str:
        ex, ey, gxy, nu = self.lam.engineering()
        ang = ", ".join(f"{math.degrees(a):g}" for a in self.lam.angles)
        return (f"[{ang}] of {self.lam.ply.name}: {self.lam.thickness * 1000:.4g} mm, Ex {ex / 1e9:.4g} GPa, "
                f"Ey {ey / 1e9:.4g} GPa, Gxy {gxy / 1e9:.4g} GPa, nu_xy {nu:.3f}; classical laminate theory")

    def daponte_member(self, name: str):
        ex, ey, gxy, nu = self.lam.engineering()
        if name == "thickness":
            return _q(self.lam.thickness, units.dim(L=1), "mm")
        if name in ("ex", "ey", "gxy"):
            return _q({"ex": ex, "ey": ey, "gxy": gxy}[name], PA, "GPa")
        if name == "nu_xy":
            return _q(nu, units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Laminate({self.report()})"

    def daponte_key(self):
        return ("laminate", self.lam)


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "carbon": (),
    "ply": (("name", "text", True), ("e1", "pressure", True), ("e2", "pressure", True), ("g12", "pressure", True),
            ("nu12", "scalar", True), ("xt", "pressure", True), ("xc", "pressure", True), ("yt", "pressure", True),
            ("yc", "pressure", True), ("s", "pressure", True), ("thickness", "length", True)),
    "laminate": (("ply", "any", True), ("angles", "angles", True), ("symmetric", "bool", False)),
    "check": (("laminate", "any", True), ("nx", "any", False), ("ny", "any", False), ("nxy", "any", False),
              ("mx", "any", False), ("my", "any", False), ("mxy", "any", False), ("min_factor", "scalar", False)),
    "buckling": (("stiffness", "pressure", True), ("poisson", "scalar", True), ("thickness", "length", True),
                 ("width", "length", True), ("k", "scalar", False)),
}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    if fn in ("carbon", "ply"):
        return T.OpaqueType("Ply")
    if fn == "laminate":
        if not (isinstance(bound["ply"][1], T.OpaqueType) and bound["ply"][1].kind == "Ply"):
            return bad("ply", "'ply' is from comp.ply(...) or comp.carbon()")
        return T.OpaqueType("Laminate")
    if fn == "check":
        if not (isinstance(bound["laminate"][1], T.OpaqueType) and bound["laminate"][1].kind == "Laminate"):
            return bad("laminate", "'laminate' is from comp.laminate(...)")
        for k in ("nx", "ny", "nxy"):
            if k in bound and getattr(bound[k][1], "dim", None) != RUN:
                return bad(k, f"{k} is a running load, e.g. 300 [N/mm]")
        for k in ("mx", "my", "mxy"):
            if k in bound and getattr(bound[k][1], "dim", None) != RUNM:
                return bad(k, f"{k} is a running moment, e.g. 20 [N*mm/mm]")
        return T.OpaqueType("TestResult")
    return T.QType(PA)


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("COMPOSITE_INVALID", msg, e.span)

    if fn == "carbon":
        return PlyVal(C.CARBON)
    if fn == "ply":
        vals = [a[k].n for k in ("e1", "e2", "g12", "xt", "xc", "yt", "yc", "s", "thickness")]
        if min(vals) <= 0 or not 0 <= a["nu12"].n < 1:
            raise fail("ply moduli, strengths (as positive magnitudes) and thickness are positive")
        p = C.Ply(a["name"], a["e1"].n, a["e2"].n, a["g12"].n, a["nu12"].n, a["xt"].n, a["xc"].n, a["yt"].n,
                  a["yc"].n, a["s"].n, a["thickness"].n)
        return PlyVal(p)
    if fn == "laminate":
        angles = tuple(x.n for x in a["angles"])
        if not angles:
            raise fail("a laminate has at least one ply")
        if a.get("symmetric", False):
            angles = angles + tuple(reversed(angles))
        return LaminateVal(C.Laminate(a["ply"].p, angles))
    if fn == "buckling":
        k = a["k"].n if "k" in a else 4.0
        if a["thickness"].n <= 0 or a["width"].n <= 0 or k <= 0:
            raise fail("positive thickness, width and buckling coefficient")
        return _q(C.plate_buckling(a["stiffness"].n, a["poisson"].n, a["thickness"].n, a["width"].n, k), PA, "MPa")
    lam = a["laminate"].lam
    loads = np.array([a[k].n if k in a else 0.0 for k in ("nx", "ny", "nxy", "mx", "my", "mxy")])
    if not np.any(loads):
        raise fail("give at least one running load or moment")
    need = a["min_factor"].n if "min_factor" in a else 1.5
    lam_f, ply, ang = lam.first_ply_failure(loads)
    where = f"ply {ply + 1} at {math.degrees(ang):g} deg" if ply >= 0 else "no ply"
    msg = (f"first-ply failure (Tsai-Wu) at {lam_f:.3g} x the load, in {where}; needed {need:g}; "
           "linear, no progressive damage")
    return TestVal("pass" if lam_f >= need else "fail", msg)
