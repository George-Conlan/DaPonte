"""tendon.routing as a Python plugin: the legacy form of examples/tendon_routing/plugin/routing.dp, which only the
Python compiler runs (the compiler written in Da Ponte hands such a program back to it). tests/test_extensions.py
keeps it to test that boundary (spec 14.1).

A tendon runs from an anchor through guide points to its end. The domain adds routes, their length and
bend angles, and elastic stretch, while reusing the language's own points, frames and quantities: the
guide points must share one frame (checked by the core type checker), and lengths, angles and forces
keep their units.

Contract (spec 14.2): DOMAINS gives each namespace's operations in the same form as a standard domain,
TYPES declares the new opaque type and its members, BACKEND lowers routes to CSV (spec 14.3).
"""

import math

from daponte import typesys as T
from daponte import units
from daponte.evaluator import Q, _fail

ROUTE = "tendon.Route"
L = units.dim(L=1)


class RouteVal:
    def __init__(self, frame: str, points: list):
        self.frame = frame
        self.points = points  # [(x, y, z)] in metres

    @property
    def length(self) -> float:
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))

    def bends(self) -> list:
        """Turning angle (rad) at each interior guide point."""
        out = []
        for a, b, c in zip(self.points, self.points[1:], self.points[2:]):
            u = [q - p for p, q in zip(a, b)]
            v = [q - p for p, q in zip(b, c)]
            cos = sum(x * y for x, y in zip(u, v)) / (math.hypot(*u) * math.hypot(*v))
            out.append(math.acos(max(-1.0, min(1.0, cos))))
        return out

    def daponte_member(self, name: str):
        if name == "length":
            return Q(self.length, L, None, units.parse("mm"))
        if name == "max_bend":
            return Q(max(self.bends(), default=0.0), units.DIMLESS, units.ANGLE, units.parse("deg"))
        if name == "guides":
            return len(self.points) - 2
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"tendon.Route({len(self.points)} points in {self.frame}, {self.length * 1000:.4g} mm)"

    def daponte_key(self):
        return (self.frame, tuple(self.points))


TYPES = {ROUTE: {"length": T.QType(L), "max_bend": T.QType(units.DIMLESS, units.ANGLE),
                 "guides": T.INT}}


class routing:
    SIGNATURES = {
        "route": (("through", "tendon_points", True), ("max_bend", "angle", False)),
        "stretch": (("route", "tendon_route", True), ("tension", "force", True), ("stiffness", "force", True)),
    }

    @staticmethod
    def ret_type(ck, fn, bound, e):
        if fn == "route":
            arg, at = bound["through"]
            if not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.FramedType) and at.elem.geo == "Point"):
                ck.diags.error("TYPE_MISMATCH", f"tendon.routing.route: 'through' must be a list of points in one "
                               f"frame, found {at}", arg.span)
                return T.ERROR
            items = getattr(arg.value, "items", None)
            if items is not None and len(items) < 2:
                ck.diags.error("TYPE_MISMATCH", "a tendon route needs at least its two ends", arg.span)
                return T.ERROR
            return T.OpaqueType(ROUTE, at.elem.frame.name)
        arg, rt = bound["route"]
        if not (isinstance(rt, T.OpaqueType) and rt.kind == ROUTE):
            ck.diags.error("TYPE_MISMATCH", f"tendon.routing.stretch: 'route' must be from tr.route(...), found {rt}",
                           arg.span)
            return T.ERROR
        return T.QType(L)

    @staticmethod
    def call(ev, fn, e, env, owner):
        a = ev._bind_std(routing.SIGNATURES[fn], e, env, owner)
        if fn == "route":
            pts = a["through"]
            r = RouteVal(pts[0].frame.name, [tuple(c.n for c in p.xyz) for p in pts])
            if any(math.dist(p, q) == 0 for p, q in zip(r.points, r.points[1:])):
                raise _fail("TENDON_ROUTE_INVALID", "two consecutive guide points coincide", e.span)
            limit = a.get("max_bend")
            if limit is not None:
                for i, b in enumerate(r.bends()):
                    if b > limit.n:
                        raise _fail("TENDON_BEND_TOO_SHARP", f"the tendon turns {math.degrees(b):.3g} deg at guide "
                                    f"point {i + 1}, more than max_bend {math.degrees(limit.n):.3g} deg", e.span,
                                    help="add a guide point to split the bend, or move it")
            return r
        r, t, k = a["route"], a["tension"], a["stiffness"]
        if k.n <= 0:
            raise _fail("TENDON_ROUTE_INVALID", "stiffness (E·A) must be positive", e.span)
        return Q(r.length * t.n / k.n, L, None, units.parse("mm"))


DOMAINS = {"routing": routing}


class _Backend:
    """Lowers a route to a CSV of guide points in millimetres (spec 14.3)."""

    @staticmethod
    def describe():
        return {"name": "tendon-csv", "version": "0.1.0", "types": [ROUTE], "effects": ["file-output"]}

    @staticmethod
    def validate(value, profile):
        return [] if len(value.points) >= 2 else ["a route needs two points"]

    @staticmethod
    def lower(value, profile, context):
        rows = [f"# tendon route in frame {value.frame}; length {value.length * 1000:.6g} mm; profile "
                f"{profile['name']}", "x_mm,y_mm,z_mm"]
        rows += [",".join(f"{c * 1000:.6g}" for c in p) for p in value.points]
        return {".tendon.csv": "\n".join(rows) + "\n"}


BACKEND = _Backend()
