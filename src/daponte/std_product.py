"""std.product: consumer-product design checks for any module (roadmap item 123).

    import std.product as prod;
    export const bottle = prod.vessel(name: "bottle", radii: [36 mm, 36 mm, 30 mm, 14 mm, 14 mm],
                                      heights: [0 mm, 170 mm, 200 mm, 225 mm, 240 mm], wall: 1.2 mm, base: 2 mm);
    export const volume = bottle.capacity;                     // what it holds, to the rim
    export const shape = prod.part(bottle);                     // a CAD part (give it a material in an @cad module)
    export const moldable = prod.mold_check(cap_part, pull: [0, 0, 1], min_draft: 1 deg, min_wall: 0.8 mm);
    export const survives = prod.drop(study, load: 500 N, mass: 0.8 kg, height: 1.5 m);

The methods and their limits are in product.py.
"""

from __future__ import annotations

import math

from . import product as P
from . import typesys as T
from . import units

T.OPAQUE_MEMBERS["Vessel"] = {"capacity": T.QType(units.dim(L=3)), "report": T.TEXT}
T.OPAQUE_MEMBERS["DropEstimate"] = {"peak_force": T.QType(units.dim(M=1, L=1, T=-2)),
                                    "peak_stress": T.QType(units.dim(M=1, L=-1, T=-2)), "safety": T.SCALAR,
                                    "report": T.TEXT}


def _q(value, dim, unit=None, kind=None):
    from .evaluator import Q

    return Q(value, dim, kind, units.parse(unit) if unit else None)


class VesselVal:
    def __init__(self, v: P.Vessel):
        self.v = v

    def report(self) -> str:
        v = self.v
        return (f"{v.name}: holds {v.capacity() * 1e6:.4g} mL to the rim, {v.profile[-1][1] * 1000:.4g} mm tall, "
                f"widest {max(r for r, _ in v.profile) * 2000:.4g} mm, wall {v.wall * 1000:g} mm, base "
                f"{v.base * 1000:g} mm; body of revolution, capacity integrated exactly over the inner profile")

    def daponte_member(self, name: str):
        if name == "capacity":
            return _q(self.v.capacity(), units.dim(L=3), "mL")
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Vessel({self.report()})"

    def daponte_key(self):
        return ("vessel", self.v)


class DropVal:
    def __init__(self, f, sigma, yield_, mass, height):
        self.f, self.sigma, self.yield_, self.mass, self.height = f, sigma, yield_, mass, height

    @property
    def safety(self) -> float:
        return self.yield_ / self.sigma if self.yield_ else math.nan

    def report(self) -> str:
        sf = f", safety {self.safety:.3g} against yield" if self.yield_ else ", no yield strength to compare"
        return (f"{self.mass:g} kg from {self.height:g} m: peak force {self.f:.5g} N, peak stress "
                f"{self.sigma / 1e6:.4g} MPa{sf}; energy method from a static study (elastic, undamped, quasi-static), "
                "a screening estimate, not an impact simulation")

    def daponte_member(self, name: str):
        if name == "peak_force":
            return _q(self.f, units.dim(M=1, L=1, T=-2), "N")
        if name == "peak_stress":
            return _q(self.sigma, units.dim(M=1, L=-1, T=-2), "MPa")
        if name == "safety":
            return _q(self.safety, units.DIMLESS)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Drop({self.report()})"

    def daponte_key(self):
        return ("drop", self.f, self.sigma, self.mass, self.height)


SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "vessel": (("name", "text", True), ("radii", "any", True), ("heights", "any", True), ("wall", "length", True),
               ("base", "length", True)),
    "part": (("vessel", "any", True),),
    "mold_check": (("part", "part", True), ("pull", "any", False), ("min_draft", "angle", False),
                   ("min_wall", "length", False), ("max_wall_ratio", "scalar", False), ("process", "text_literal", False),
                   ("samples", "count", False)),
    "drop": (("study", "any", True), ("load", "force", True), ("mass", "mass", True), ("height", "length", True)),
}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    def bad(key, msg):
        ck.diags.error("TYPE_MISMATCH", msg, bound[key][0].span)
        return T.ERROR

    if fn == "vessel":
        for k in ("radii", "heights"):
            t = bound[k][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == units.dim(L=1)):
                return bad(k, f"{k} is a list of lengths, base to rim")
        return T.OpaqueType("Vessel")
    if fn == "part":
        if not (isinstance(bound["vessel"][1], T.OpaqueType) and bound["vessel"][1].kind == "Vessel"):
            return bad("vessel", "'vessel' is from prod.vessel(...)")
        return T.PartType(frozenset())
    if fn == "mold_check":
        if "process" in bound and bound["process"][0].value.value not in ("injection", "blow"):
            return bad("process", 'process is "injection" (draft, walls, undercuts) or "blow" (walls only)')
        if "pull" in bound:
            t = bound["pull"][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == units.DIMLESS):
                return bad("pull", "pull is a direction, e.g. [0, 0, 1]")
        return T.OpaqueType("TestResult")
    st = bound["study"][1]
    if not (isinstance(st, T.OpaqueType) and st.kind == "FeaStatic"):
        return bad("study", "'study' is a static study from fea.static(...), loaded where the part lands")
    return T.OpaqueType("DropEstimate")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def fail(msg):
        return _fail("PRODUCT_INVALID", msg, e.span)

    if fn == "vessel":
        rs, zs = [r.n for r in a["radii"]], [z.n for z in a["heights"]]
        if len(rs) != len(zs) or len(rs) < 2 or zs[0] != 0 or any(b < x for x, b in zip(zs, zs[1:])) or min(rs) <= 0:
            raise fail("radii and heights pair up (at least two), heights start at 0 and never fall, radii positive")
        w, b = a["wall"].n, a["base"].n
        if w <= 0 or b <= 0 or w >= min(rs) or b >= zs[-1]:
            raise fail("the wall is thinner than the narrowest radius and the base thinner than the height")
        return VesselVal(P.Vessel(a["name"], tuple(zip(rs, zs)), w, b))
    if fn == "part":
        from . import std_cad
        from .std_cad import PartVal

        if not std_cad.available():
            raise _fail("BACKEND_MISSING", "product parts need CadQuery (pip install cadquery)", e.span)
        return PartVal(a["vessel"].v.solid())
    if fn == "mold_check":
        from . import std_cad

        if not std_cad.available():
            raise _fail("BACKEND_MISSING", "mold checks need CadQuery (pip install cadquery)", e.span)
        process = a.get("process", "injection")
        pull = tuple(v.n for v in a["pull"]) if "pull" in a else (0.0, 0.0, 1.0)
        draft = a["min_draft"].n if "min_draft" in a else math.radians(1)
        min_wall = (a["min_wall"].n if "min_wall" in a else 0.8e-3) * 1000
        ratio = a["max_wall_ratio"].n if "max_wall_ratio" in a else 3.0
        n = int(a["samples"].n) if "samples" in a else 5
        r = P.mold_checks(a["part"].shape.val().wrapped, pull, draft, n)
        problems = []
        walls = [t for _, t in r["thickness"]]
        if walls:
            thin = min(walls)
            if thin < min_wall - 1e-6:
                problems.append(f"thinnest wall {thin:.3g} mm, below the {min_wall:g} mm minimum")
            if max(walls) / thin > ratio:
                problems.append(f"walls range {thin:.3g}..{max(walls):.3g} mm, more than {ratio:g}:1 (sink marks and "
                                "warping)")
        if process == "injection":
            if r["low_draft"]:
                worst = min(d for _, d in r["low_draft"])
                problems.append(f"{len(r['low_draft'])} sampled points on faces with less than "
                                f"{math.degrees(draft):g} deg draft (least {worst:.2g} deg)")
            if r["undercut"]:
                problems.append(f"{len(r['undercut'])} sampled points are undercuts along the pull direction: the mold "
                                "cannot withdraw without side actions")
        summary = (f"{process} molding: {r['samples']} surface samples; walls {min(walls):.3g}..{max(walls):.3g} mm"
                   if walls else f"{process} molding: {r['samples']} surface samples")
        tail = "; sampled check: features smaller than the sample spacing can be missed"
        if problems:
            return TestVal("fail", "; ".join(problems) + tail)
        return TestVal("pass", summary + tail)
    s = a["study"]
    load, m, h = a["load"].n, a["mass"].n, a["height"].n
    disp = s.fine.extra["disp"] / 1000
    if load <= 0 or m <= 0 or h <= 0 or disp <= 0:
        raise fail("positive load, mass and height, and a study that moved")
    f, sigma = P.drop(s.max_stress(), disp, load, m, h)
    return DropVal(f, sigma, s.yield_strength, m, h)
