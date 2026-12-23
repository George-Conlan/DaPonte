"""std.map and std.navigate: occupancy maps, a differential-drive base, routes and a driving simulation
(spec 9.7; roadmap item 69).

Inside a `@navigate` module:

    frame lab;
    @navigate module rover {
        import std.map as map;
        import std.navigate as nav;
        export const floor = map.grid(frame: lab, resolution: 50 mm, size: [4 m, 3 m], revision: "lab-2026-11",
                                      obstacles: [map.box(center: point(2 m, 1.5 m, 0 m, frame: lab), size: [0.4 m, 2 m])]);
        export const base = nav.base(name: "rover", wheel_radius: 40 mm, track: 200 mm, max_speed: 0.4 [m/s],
                                     max_turn: 90 [deg/s], footprint: 150 mm, localization: "wheel odometry, 2% drift");
        export const r = nav.route(floor, base, start: point(0.5 m, 0.5 m, 0 m, frame: lab),
                                   goal: point(3.5 m, 2.5 m, 0 m, frame: lab));   // ok(route) or err(why)
        export const run = match r { ok(route) => nav.drive(route, base), err(why) => ... };
    }

The map is a grid in its own frame (origin at the corner, +X along size[0], +Y along size[1]); boxes mark
occupied cells. Routes are planned with A* (8-connected) over the map inflated by the base's footprint
radius, so the result holds for this map at its resolution: a gap narrower than one cell may be missed,
and "no route" means none on this grid, not none in the world. A route records the map revision, the
footprint and the base's localization assumption. `nav.drive` simulates the base's kinematics (pure
pursuit within its speed and turn limits) along the route; it does not model wheel slip or sensing.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

from . import typesys as T
from . import units

MAP_SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "grid": (("frame", "frame", True), ("resolution", "length", True), ("size", "length2", True),
             ("revision", "text", True), ("obstacles", "map_boxes", False)),
    "box": (("center", "point", True), ("size", "length2", True)),
}
NAV_SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "base": (("name", "text", True), ("wheel_radius", "length", True), ("track", "length", True),
             ("max_speed", "speed", True), ("max_turn", "angvel", True), ("footprint", "length", True),
             ("localization", "text", True)),
    # a navigation base from a designed drivetrain (std.kinematics kin.drive): speeds come from its motors
    "base_from": (("drive", "drive", True), ("name", "text", True), ("footprint", "length", True),
                  ("localization", "text", True)),
    "route": (("map", "occupancy_map", True), ("base", "nav_base", True), ("start", "point", True),
              ("goal", "point", True)),
    "drive": (("route", "nav_route", True), ("base", "nav_base", True)),
}


class NavError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


@dataclass
class BoxVal:
    center: tuple  # m
    size: tuple  # m


@dataclass
class MapVal:
    frame: object
    resolution: float  # m
    nx: int
    ny: int
    revision: str
    occupied: set = field(default_factory=set)  # (i, j)

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return int(x / self.resolution), int(y / self.resolution)

    def centre(self, c) -> tuple[float, float]:
        return (c[0] + 0.5) * self.resolution, (c[1] + 0.5) * self.resolution


@dataclass
class BaseVal:
    name: str
    wheel_radius: float
    track: float
    max_speed: float
    max_turn: float
    footprint: float
    localization: str


@dataclass
class RouteVal:
    waypoints: list  # (x, y) m in the map frame
    length: float
    clearance: float  # m: smallest distance from the path to an occupied cell edge
    map_revision: str
    footprint: float
    localization: str
    frame: object = None

    def report(self) -> str:
        return (f"{len(self.waypoints)} waypoints, {self.length:.3g} m, at least {self.clearance * 1000:.0f} mm from "
                f"obstacles; map {self.map_revision}, footprint {self.footprint * 1000:.0f} mm, localization: "
                f"{self.localization}; planned on the grid, so it holds at the map's resolution only")


@dataclass
class DriveVal:
    time: float
    final_error: float
    max_deviation: float
    route: RouteVal


def build_map(frame, resolution: float, size, revision: str, boxes: list) -> MapVal:
    if resolution <= 0 or min(size) <= 0:
        raise NavError("NAV_INVALID", "resolution and map size must be positive")
    nx, ny = math.ceil(size[0] / resolution), math.ceil(size[1] / resolution)
    if nx * ny > 2_000_000:
        raise NavError("EVAL_BUDGET_EXCEEDED", f"a {nx} × {ny} grid is too large; use a coarser resolution")
    m = MapVal(frame, resolution, nx, ny, revision)
    for b in boxes:
        x0, y0 = b.center[0] - b.size[0] / 2, b.center[1] - b.size[1] / 2
        x1, y1 = b.center[0] + b.size[0] / 2, b.center[1] + b.size[1] / 2
        for i in range(max(0, int(x0 / resolution)), min(nx, math.ceil(x1 / resolution))):
            for j in range(max(0, int(y0 / resolution)), min(ny, math.ceil(y1 / resolution))):
                m.occupied.add((i, j))
    return m


def _inflated(m: MapVal, radius: float) -> set:
    r = math.ceil(radius / m.resolution)
    out = set()
    for (i, j) in m.occupied:
        for di in range(-r, r + 1):
            for dj in range(-r, r + 1):
                if (di * di + dj * dj) * m.resolution ** 2 <= (radius + m.resolution * 0.71) ** 2:
                    out.add((i + di, j + dj))
    # the map border is a wall for the footprint too
    for i in range(-r, m.nx + r):
        for j in list(range(-r, r)) + list(range(m.ny - r, m.ny + r)):
            out.add((i, j))
    for j in range(-r, m.ny + r):
        for i in list(range(-r, r)) + list(range(m.nx - r, m.nx + r)):
            out.add((i, j))
    return out


def route(m: MapVal, base: BaseVal, start, goal):
    if base.footprint * 2 >= min(m.nx, m.ny) * m.resolution:  # refused before the map is inflated by it (179b)
        return None, "the base's footprint reaches the map edge from every cell, so the base cannot stand anywhere on this map"
    blocked = _inflated(m, base.footprint)
    s, g = m.cell(*start), m.cell(*goal)
    for name, c, p in (("start", s, start), ("goal", g, goal)):
        if not (0 <= c[0] < m.nx and 0 <= c[1] < m.ny):
            return None, f"the {name} ({p[0]:g}, {p[1]:g}) m is outside the map"
        if c in blocked:
            return None, (f"the {name} ({p[0]:g}, {p[1]:g}) m is within {base.footprint * 1000:.0f} mm of an obstacle or "
                          "the map edge, so the base cannot stand there")
    frontier = [(0.0, s)]
    cost = {s: 0.0}
    came: dict = {}
    steps = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    while frontier:
        _, c = heapq.heappop(frontier)
        if c == g:
            break
        for di, dj in steps:
            n = (c[0] + di, c[1] + dj)
            if n in blocked or not (0 <= n[0] < m.nx and 0 <= n[1] < m.ny):
                continue
            if di and dj and ((c[0] + di, c[1]) in blocked or (c[0], c[1] + dj) in blocked):
                continue  # no corner cutting
            nc = cost[c] + math.hypot(di, dj)
            if nc < cost.get(n, math.inf):
                cost[n] = nc
                came[n] = c
                heapq.heappush(frontier, (nc + math.hypot(g[0] - n[0], g[1] - n[1]), n))
    if g not in cost:
        return None, (f"no route on map {m.revision} at {m.resolution * 1000:g} mm resolution for a "
                      f"{base.footprint * 1000:.0f} mm footprint (a gap narrower than one cell could be missed)")
    cells = [g]
    while cells[-1] != s:
        cells.append(came[cells[-1]])
    cells.reverse()
    pts = [tuple(start)] + [m.centre(c) for c in cells[1:-1]] + [tuple(goal)]
    pts = _simplify(pts, m, blocked)
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    clearance = min((math.dist(p, m.centre(o)) - m.resolution * 0.71 for p in _dense(pts, m.resolution)
                     for o in m.occupied), default=math.inf)
    return RouteVal(pts, length, max(clearance, 0.0), m.revision, base.footprint, base.localization, m.frame), None


def _dense(pts, step):
    out = []
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n)]
    return out + [pts[-1]]


def _simplify(pts, m: MapVal, blocked):
    """Drop waypoints whose neighbours see each other through free cells."""
    def free(a, b):
        return all(m.cell(*p) not in blocked for p in _dense([a, b], m.resolution / 3))
    out = [pts[0]]
    i = 0
    while i < len(pts) - 1:
        j = len(pts) - 1
        while j > i + 1 and not free(pts[i], pts[j]):
            j -= 1
        out.append(pts[j])
        i = j
    return out


def drive(r: RouteVal, base: BaseVal, dt: float = 0.01) -> DriveVal:
    """Unicycle kinematics with pure pursuit; heading starts toward the first leg."""
    x, y = r.waypoints[0]
    a = r.waypoints[1] if len(r.waypoints) > 1 else r.waypoints[0]
    th = math.atan2(a[1] - y, a[0] - x)
    look = max(0.1, 2 * base.footprint)
    goal = r.waypoints[-1]
    dense = _dense(r.waypoints, 0.02)
    t, worst, k = 0.0, 0.0, 0
    while math.dist((x, y), goal) > 0.02:
        if t > 3600:
            raise NavError("NAV_INVALID", "the base did not reach the goal within an hour of simulated time")
        while k < len(dense) - 1 and math.dist((x, y), dense[k]) < look:
            k += 1
        tx, ty = dense[k]
        err = math.atan2(ty - y, tx - x) - th
        err = math.atan2(math.sin(err), math.cos(err))
        w = max(-base.max_turn, min(base.max_turn, 4 * err))
        v = base.max_speed * max(0.0, math.cos(err)) * min(1.0, math.dist((x, y), goal) / look + 0.2)
        x, y, th = x + v * math.cos(th) * dt, y + v * math.sin(th) * dt, th + w * dt
        t += dt
        worst = max(worst, min(math.dist((x, y), p) for p in dense[max(0, k - 20):k + 20]))
    return DriveVal(t, math.dist((x, y), goal), worst, r)


# ------------------------------------------------------------------ checker and evaluator hooks


def _register_members() -> None:
    L = T.QType(units.dim(L=1))
    T.OPAQUE_MEMBERS["Route"] = {"length": L, "clearance": L, "report": T.TEXT, "waypoints": T.INT}
    T.OPAQUE_MEMBERS["DriveRun"] = {"time": T.QType(units.dim(T=1)), "final_error": L, "max_deviation": L}


_register_members()


def _route_member(r: RouteVal, name: str):
    from .evaluator import Q

    mm = units.lookup("mm")
    if name == "length":
        return Q(r.length, units.dim(L=1), None, units.lookup("m"))
    if name == "clearance":
        return Q(r.clearance, units.dim(L=1), None, mm)
    if name == "waypoints":
        return Q(float(len(r.waypoints)), units.DIMLESS)
    return r.report()


RouteVal.daponte_member = _route_member  # type: ignore[attr-defined]


def _drive_member(d: DriveVal, name: str):
    from .evaluator import Q

    if name == "time":
        return Q(d.time, units.dim(T=1), None, units.lookup("s"))
    return Q(getattr(d, name), units.dim(L=1), None, units.lookup("mm"))


DriveVal.daponte_member = _drive_member  # type: ignore[attr-defined]


class _MapModule:
    SIGNATURES = MAP_SIGNATURES

    @staticmethod
    def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
        if fn == "box":
            return T.OpaqueType("MapBox", "")
        frame = bound["frame"][1].sym
        from .syntax import ArrayLit
        if "obstacles" in bound and isinstance(bound["obstacles"][0].value, ArrayLit):
            for item in bound["obstacles"][0].value.items:
                c_arg = next((a for a in item.args if a.name == "center"), None) if hasattr(item, "args") else None
                ct = ck.node_types.get(id(c_arg.value)) if c_arg is not None else None
                if isinstance(ct, T.FramedType) and ct.frame is not frame:
                    ck.diags.error("FRAME_MISMATCH", f"this obstacle is in '{ct.frame.name}', but the map is in "
                                   f"'{frame.name}'", item.span)
                    return T.ERROR
        return T.MapType(frame)

    @staticmethod
    def call(ev, fn: str, e, env, owner):
        from .evaluator import _fail

        a = ev._bind_std(MAP_SIGNATURES[fn], e, env, owner)
        try:
            if fn == "box":
                return BoxVal(tuple(c.n for c in a["center"].xyz[:2]), tuple(s.n for s in a["size"]))
            return build_map(a["frame"], a["resolution"].n, tuple(s.n for s in a["size"]), a["revision"],
                             list(a.get("obstacles") or []))
        except NavError as err:
            raise _fail(err.code, str(err), e.span, help=err.help) from None


class _NavModule:
    SIGNATURES = NAV_SIGNATURES

    @staticmethod
    def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
        if fn in ("base", "base_from"):
            return T.OpaqueType("NavBase")
        if fn == "drive":
            return T.OpaqueType("DriveRun")
        map_t = bound["map"][1]
        for key in ("start", "goal"):
            pt = bound[key][1]
            if pt.frame is not map_t.frame:  # type: ignore[attr-defined]
                ck.diags.error("FRAME_MISMATCH", f"'{key}' is in '{pt.frame.name}', but the map is in "  # type: ignore[attr-defined]
                               f"'{map_t.frame.name}'", bound[key][0].span)  # type: ignore[attr-defined]
                return T.ERROR
        return T.ResultType(T.OpaqueType("Route"), T.TEXT)

    @staticmethod
    def call(ev, fn: str, e, env, owner):
        from .evaluator import ResVal, _fail

        a = ev._bind_std(NAV_SIGNATURES[fn], e, env, owner)
        try:
            if fn == "base_from":
                d = a["drive"]
                if d.kind != "differential":
                    raise NavError("NAV_INVALID", f"nav.drive simulates a differential base; this drive is {d.kind}",
                                   help="describe the base with nav.base(...) for now; holonomic route following "
                                        "comes with the mobile-manipulator work")
                top = d.top_speed()
                if top is None:
                    raise NavError("NAV_INVALID", "the drive's motor has no max_speed, so the base's speed is unknown")
                if a["footprint"].n <= 0:
                    raise NavError("NAV_INVALID", "footprint must be positive")
                return BaseVal(a["name"], d.radius, d.track, top, 2 * top / d.track, a["footprint"].n, a["localization"])
            if fn == "base":
                vals = [a[k].n for k in ("wheel_radius", "track", "max_speed", "max_turn", "footprint")]
                if min(vals) <= 0:
                    raise NavError("NAV_INVALID", "wheel radius, track, speeds and footprint must be positive")
                return BaseVal(a["name"], *vals, a["localization"])
            if fn == "route":
                r, why = route(a["map"], a["base"], tuple(c.n for c in a["start"].xyz[:2]),
                               tuple(c.n for c in a["goal"].xyz[:2]))
                return ResVal(True, r) if r is not None else ResVal(False, why)
            return drive(a["route"], a["base"])
        except NavError as err:
            raise _fail(err.code, str(err), e.span, help=err.help) from None


map_module = _MapModule
nav_module = _NavModule
