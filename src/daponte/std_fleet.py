"""std.fleet: fleets of mobile robots (roadmap item 165): battery state, docking and charging, and scheduling jobs.

    @navigate module warehouse {
        import std.map as map;
        import std.navigate as nav;
        import std.fleet as fleet;
        const floor = map.grid(frame: lab, resolution: 100 mm, size: [20 m, 10 m], revision: "w1", obstacles: [...]);
        const amr = fleet.robot(base: nav.base(...), battery: 400 [W*h], drive_power: 120 W, idle_power: 30 W,
                                charge_power: 300 W);
        export const plan = fleet.plan(floor,
            places: [fleet.dock("dock", at: point(1 m, 1 m, 0 m, frame: lab), chargers: 1),
                     fleet.station("shelf_a", at: point(15 m, 8 m, 0 m, frame: lab)), ...],
            units: [fleet.unit("r1", amr, at: "dock", charge: 0.9), fleet.unit("r2", amr, at: "dock", charge: 0.5)],
            jobs: [fleet.job("j1", from: "shelf_a", to: "pack", due: 10 min), ...]);
        export const ok = fleet.check(plan);
        export const need = fleet.size(floor, amr, dock: ..., from: ..., to: ..., rate: 40 / 1 h);
    }

Travel. Distances are A* routes on the map (std.navigate) for the base's footprint, driven at its top speed: no
acceleration or turning time, so plan with a margin. Energy is drive_power while moving and idle_power while
stopped (loading, waiting, queueing for a charger), both drawn from the battery.

Charging (constant current, then constant voltage): at charge_power up to 80 %, then the power falls in proportion
to what is left to fill, so the charge approaches full exponentially: from s to s' above 0.8 it takes
(0.2 C / P) ln((1 - s) / (1 - s')). A unit charges to charge_to (0.9 by default) at the dock that finishes soonest,
queueing when all its chargers are busy.

Scheduling. A unit picks up its next job only if, after it, it can still reach a dock above its reserve (20 % by
default); otherwise it charges first. Units act in time order, so docks' chargers are shared first come, first
served. Jobs go to units greedily (earliest due first, to the unit that finishes it soonest), or, for up to seven
jobs, by trying every assignment and order and keeping the one with least total lateness, then the earliest finish
("exact"). Greedy plans are not optimal; check one against "exact" on a small case before trusting it on a large one.

Sizing (size). A unit shuttling from `from` to `to` and back spends a cycle c on each job (both drives and both
handlings). With n units sharing a rate r of jobs, each takes one every P = n / r, drawing E = e_cycle +
idle_power (P - c) per job, waiting included. A charge refills U = (charge_to - reserve) C - e(to -> dock) in
t_charge (the charge from the reserve, plus the detour from the drop-off through the dock to the next pickup
instead of straight there), so each job costs c + t_charge E / U of a unit's time. The fleet needs the
smallest n for which that fits in P; the plan's own simulator agrees (tests/test_fleets.py).
"""

from __future__ import annotations

import itertools
import math

from . import typesys as T
from . import units

ENERGY = units.dim(M=1, L=2, T=-2)
POWER = units.dim(M=1, L=2, T=-3)
TIME = units.dim(T=1)
RATE = units.dim(T=-1)
CV_KNEE = 0.8

for _k in ("FleetRobot", "FleetPlace", "FleetJob", "FleetUnit"):
    T.OPAQUE_MEMBERS[_k] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["FleetPlan"] = {"report": T.TEXT, "makespan": T.QType(TIME), "lateness": T.QType(TIME),
                                 "charges": T.SCALAR}
T.OPAQUE_MEMBERS["FleetSize"] = {"report": T.TEXT, "units": T.SCALAR, "cycle": T.QType(TIME),
                                 "utilization": T.SCALAR}
T.NAMEABLE_OPAQUE.update({"FleetRobot", "FleetPlace", "FleetJob", "FleetUnit", "FleetPlan", "FleetSize"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "robot": (("base", "nav_base", True), ("battery", "any", True), ("drive_power", "any", True),
              ("idle_power", "any", True), ("charge_power", "any", True), ("reserve", "scalar", False),
              ("charge_to", "scalar", False)),
    "dock": (("name", "text", True), ("at", "point", True), ("chargers", "count", False)),
    "station": (("name", "text", True), ("at", "point", True)),
    "job": (("name", "text", True), ("from", "text", True), ("to", "text", True), ("ready", "time", False),
            ("due", "time", False), ("handling", "time", False)),
    "unit": (("name", "text", True), ("robot", "any", True), ("at", "text", True), ("charge", "scalar", False)),
    "plan": (("map", "occupancy_map", True), ("places", "any", True), ("units", "any", True), ("jobs", "any", True),
             ("method", "text_literal", False), ("return_to_dock", "bool", False)),
    "check": (("plan", "any", True),),
    "size": (("map", "occupancy_map", True), ("robot", "any", True), ("dock", "any", True), ("from", "any", True),
             ("to", "any", True), ("rate", "any", True), ("handling", "time", False)),
}


class FleetError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = "FLEET_INVALID", help


def _mins(t: float) -> str:
    return f"{t / 60:.1f} min" if t >= 120 else f"{t:.0f} s"


# ---------------------------------------------------------------- values

class _Val:
    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)


class RobotModel(_Val):
    def __init__(self, base, capacity, drive, idle, charge, reserve, charge_to):
        self.base, self.capacity, self.drive, self.idle, self.charge = base, capacity, drive, idle, charge
        self.reserve, self.charge_to = reserve, charge_to

    def charge_time(self, s0: float, s1: float) -> float:
        """Seconds to charge from fraction s0 to s1 (constant power to 80 %, then an exponential approach)."""
        if s1 <= s0:
            return 0.0
        C, P = self.capacity, self.charge
        t = 0.0
        if s0 < CV_KNEE:
            t += (min(s1, CV_KNEE) - s0) * C / P
            s0 = CV_KNEE
        if s1 > CV_KNEE:
            t += (1 - CV_KNEE) * C / P * math.log((1 - s0) / (1 - s1))
        return t

    def daponte_fmt(self):
        return (f"FleetRobot({self.base.name}: {self.capacity / 3600:g} Wh, {self.drive:g} W driving, {self.idle:g} W "
                f"stopped, charges at {self.charge:g} W; reserve {self.reserve:.0%})")

    def daponte_key(self):
        return ("fleet_robot", self.base.name, self.capacity, self.drive, self.idle, self.charge, self.reserve,
                self.charge_to)


class PlaceVal(_Val):
    def __init__(self, name, xy, dock, chargers):
        self.name, self.xy, self.dock, self.chargers = name, xy, dock, chargers

    def daponte_fmt(self):
        kind = f"dock, {self.chargers} charger{'s' if self.chargers > 1 else ''}" if self.dock else "station"
        return f"FleetPlace({self.name}: {kind} at ({self.xy[0]:g}, {self.xy[1]:g}) m)"

    def daponte_key(self):
        return ("fleet_place", self.name, self.xy, self.dock, self.chargers)


class JobVal(_Val):
    def __init__(self, name, a, b, ready, due, handling):
        self.name, self.a, self.b, self.ready, self.due, self.handling = name, a, b, ready, due, handling

    def daponte_fmt(self):
        return f"FleetJob({self.name}: {self.a} to {self.b}" + (f", due {_mins(self.due)})" if self.due else ")")

    def daponte_key(self):
        return ("fleet_job", self.name, self.a, self.b, self.ready, self.due, self.handling)


class UnitVal(_Val):
    def __init__(self, name, robot, at, charge):
        self.name, self.robot, self.at, self.charge = name, robot, at, charge

    def daponte_fmt(self):
        return f"FleetUnit({self.name} at {self.at}, {self.charge:.0%} charged)"

    def daponte_key(self):
        return ("fleet_unit", self.name, self.robot.daponte_key(), self.at, self.charge)


class PlanVal(_Val):
    def __init__(self, timelines, method, jobs, units, places, routes_m):
        self.timelines, self.method, self.jobs, self.units, self.places = timelines, method, jobs, units, places
        self.dist = routes_m

    def finish(self) -> dict:
        return {e["job"]: e["end"] for tl in self.timelines.values() for e in tl if e["kind"] == "deliver"}

    @property
    def makespan(self) -> float:
        """When the last job is delivered."""
        return max(self.finish().values(), default=0.0)

    @property
    def lateness(self) -> float:
        f = self.finish()
        return sum(max(0.0, f[j.name] - j.due) for j in self.jobs if j.due is not None and j.name in f)

    @property
    def charges(self) -> int:
        return sum(1 for tl in self.timelines.values() for e in tl if e["kind"] == "charge")

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "makespan":
            return Q(self.makespan, TIME)
        if name == "lateness":
            return Q(self.lateness, TIME)
        if name == "charges":
            return Q(float(self.charges), units.DIMLESS)
        return super().daponte_member(name)

    def daponte_fmt(self):
        return (f"FleetPlan({len(self.jobs)} jobs on {len(self.units)} units ({self.method}): delivered in "
                f"{_mins(self.makespan)}, {self.charges} charging stops, total lateness {_mins(self.lateness)})")

    def daponte_key(self):
        return ("fleet_plan", tuple((u, tuple(tuple(sorted(e.items())) for e in tl))
                                    for u, tl in sorted(self.timelines.items())))


class SizeVal(_Val):
    def __init__(self, n, cycle, util, lines):
        self.n, self.cycle, self.util, self.lines = n, cycle, util, lines

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "units":
            return Q(float(self.n), units.DIMLESS)
        if name == "cycle":
            return Q(self.cycle, TIME)
        if name == "utilization":
            return Q(self.util, units.DIMLESS)
        return super().daponte_member(name)

    def daponte_fmt(self):
        return f"FleetSize({self.n} units: " + "; ".join(self.lines) + ")"

    def daponte_key(self):
        return ("fleet_size", self.n, self.cycle, self.util)


# ---------------------------------------------------------------- the simulator

class World:
    """Places, the distances between them (A* on the map) and the units' robot models."""

    def __init__(self, m, places: list, units: list):
        from .std_navigate import route

        self.places = {p.name: p for p in places}
        self.docks = [p for p in places if p.dock]
        self.units = units
        self.d: dict = {}
        bases = {u.robot.base.name: u.robot.base for u in units}
        for base in bases.values():
            for a, b in itertools.combinations(places, 2):
                r, why = route(m, base, a.xy, b.xy)
                if r is None:
                    raise FleetError(f"{base.name} cannot drive from {a.name} to {b.name}: {why}")
                self.d[(base.name, a.name, b.name)] = self.d[(base.name, b.name, a.name)] = r.length
            for p in places:
                self.d[(base.name, p.name, p.name)] = 0.0

    def dist(self, robot: RobotModel, a: str, b: str) -> float:
        return self.d[(robot.base.name, a, b)]

    def drive(self, robot: RobotModel, a: str, b: str) -> tuple:
        """(seconds, joules) to drive from a to b."""
        t = self.dist(robot, a, b) / robot.base.max_speed
        return t, t * robot.drive


class Sim:
    """Runs sequences of jobs per unit in time order, inserting charges, sharing chargers first come first served."""

    def __init__(self, world: World, jobs: dict, return_to_dock: bool):
        self.w, self.jobs, self.ret = world, jobs, return_to_dock

    def run(self, seqs: dict) -> dict:
        w = self.w
        state = {u.name: {"at": u.at, "t": 0.0, "e": u.charge * u.robot.capacity} for u in w.units}
        robot = {u.name: u.robot for u in w.units}
        busy = {d.name: [0.0] * d.chargers for d in w.docks}  # when each charger frees up
        tl = {u.name: [] for u in w.units}
        todo = {u: list(seqs.get(u, [])) for u in state}
        done_return = set()
        while True:
            ready = [(state[u]["t"], u) for u in state if todo[u] or (self.ret and u not in done_return)]
            if not ready:
                return tl
            _, u = min(ready)
            s, R = state[u], robot[u]
            if not todo[u]:
                # done: back to a dock, and top up while idle (opportunity charging)
                done_return.add(u)
                if s["e"] < R.charge_to * R.capacity - 1e-6:
                    self._charge(tl[u], s, R, busy)
                elif not self.places_is_dock(s["at"]):
                    dock = min(w.docks, key=lambda d: w.dist(R, s["at"], d.name))
                    self._leg(tl[u], s, R, dock.name, "return")
                continue
            j = self.jobs[todo[u][0]]
            if not self._can_do(s, R, j):
                if not self._charge(tl[u], s, R, busy):
                    raise FleetError(f"{u} cannot reach a dock above its reserve before job {j.name}",
                                     help="start it with more charge, or add a dock nearer its work")
                if not self._can_do(s, R, j):
                    raise FleetError(f"job {j.name} needs more than {u}'s battery holds above its reserve")
            todo[u].pop(0)
            self._job(tl[u], s, R, j)

    def places_is_dock(self, name):
        return self.w.places[name].dock

    def _leg(self, tl, s, R, to, kind, job=None):
        t, e = self.w.drive(R, s["at"], to)
        if t > 0:
            tl.append({"kind": kind, "from": s["at"], "to": to, "start": s["t"], "end": s["t"] + t,
                       "energy": e, "job": job})
        s["t"] += t
        s["e"] -= e
        s["at"] = to

    def _stop(self, tl, s, R, secs, kind, job=None):
        if secs > 0:
            tl.append({"kind": kind, "at": s["at"], "start": s["t"], "end": s["t"] + secs, "energy": secs * R.idle,
                       "job": job})
            s["t"] += secs
            s["e"] -= secs * R.idle

    def _need(self, s, R, j) -> float:
        """Joules the job takes, plus the drive from its end to the nearest dock."""
        w = self.w
        t1, e1 = w.drive(R, s["at"], j.a)
        t2, e2 = w.drive(R, j.a, j.b)
        wait = max(0.0, j.ready - (s["t"] + t1))
        back = min(w.drive(R, j.b, d.name)[1] for d in w.docks)
        return e1 + e2 + (wait + 2 * j.handling) * R.idle + back

    def _can_do(self, s, R, j) -> bool:
        return s["e"] - self._need(s, R, j) >= R.reserve * R.capacity - 1e-9

    def _charge(self, tl, s, R, busy) -> bool:
        w = self.w
        best = None
        for d in w.docks:
            t, e = w.drive(R, s["at"], d.name)
            if s["e"] - e < -1e-9:
                continue
            arrive = s["t"] + t
            k = min(range(len(busy[d.name])), key=lambda i: busy[d.name][i])
            start = max(arrive, busy[d.name][k])
            wait = start - arrive
            e_at = s["e"] - e - wait * R.idle
            if e_at < -1e-9:
                continue
            frac = e_at / R.capacity
            end = start + R.charge_time(frac, R.charge_to)
            if best is None or end < best[0]:
                best = (end, d, k, start, wait)
        if best is None:
            return False
        end, d, k, start, wait = best
        self._leg(tl, s, R, d.name, "to dock")
        self._stop(tl, s, R, wait, "queue")
        gained = max(0.0, R.charge_to * R.capacity - s["e"])
        tl.append({"kind": "charge", "at": d.name, "start": start, "end": end, "energy": -gained, "job": None,
                   "charger": k})
        busy[d.name][k] = end
        s["t"], s["e"] = end, max(s["e"], R.charge_to * R.capacity)
        return True

    def _job(self, tl, s, R, j):
        self._leg(tl, s, R, j.a, "to pickup", j.name)
        self._stop(tl, s, R, max(0.0, j.ready - s["t"]), "wait", j.name)
        self._stop(tl, s, R, j.handling, "load", j.name)
        self._leg(tl, s, R, j.b, "carry", j.name)
        self._stop(tl, s, R, j.handling, "unload", j.name)
        tl[-1]["kind"] = "deliver" if j.handling > 0 else tl[-1]["kind"]
        if j.handling <= 0:
            tl.append({"kind": "deliver", "at": j.b, "start": s["t"], "end": s["t"], "energy": 0.0, "job": j.name})


def score(jobs: list, tl: dict) -> tuple:
    """(total lateness, last delivery): charging after the work is done does not count against a plan."""
    fin = {e["job"]: e["end"] for t in tl.values() for e in t if e["kind"] == "deliver"}
    late = sum(max(0.0, fin[j.name] - j.due) for j in jobs if j.due is not None and j.name in fin)  # placed so far
    return (round(late, 9), round(max(fin.values(), default=0.0), 9))


def greedy(sim: Sim, units: list, jobs: list) -> dict:
    seqs = {u.name: [] for u in units}
    order = sorted(jobs, key=lambda j: (j.due if j.due is not None else math.inf, j.ready, j.name))
    for j in order:
        best = None
        for u in units:
            trial = {k: v + ([j.name] if k == u.name else []) for k, v in seqs.items()}
            try:
                tl = sim.run(trial)
            except FleetError:
                continue
            fin = max(e["end"] for e in tl[u.name] if e["job"] == j.name)
            key = (fin, score(jobs, tl))
            if best is None or key < best[0]:
                best = (key, u.name)
        if best is None:
            raise FleetError(f"no unit can do job {j.name} within its battery")
        seqs[best[1]].append(j.name)
    return seqs


def ordered_partitions(names: list, m: int):
    """Every way to split the jobs into m ordered lists (one per unit)."""
    for perm in itertools.permutations(names):
        for cuts in itertools.combinations_with_replacement(range(len(perm) + 1), m - 1):
            bounds = (0,) + cuts + (len(perm),)
            yield [list(perm[bounds[i]:bounds[i + 1]]) for i in range(m)]


def exact(sim: Sim, units: list, jobs: list) -> dict:
    best = None
    for parts in ordered_partitions([j.name for j in jobs], len(units)):
        seqs = {u.name: p for u, p in zip(units, parts)}
        try:
            tl = sim.run(seqs)
        except FleetError:
            continue
        key = score(jobs, tl)
        if best is None or key < best[0]:
            best = (key, seqs)
    if best is None:
        raise FleetError("no assignment of the jobs keeps every unit above its reserve")
    return best[1]


def check(p: PlanVal):
    lines, ok = [], True
    fin = p.finish()
    for j in p.jobs:
        if j.name not in fin:
            ok = False
            lines.append(f"✗ {j.name} is not done")
        elif j.due is not None and fin[j.name] > j.due + 1e-9:
            ok = False
            lines.append(f"✗ {j.name} delivered at {_mins(fin[j.name])}, due {_mins(j.due)}")
    late = [j for j in p.jobs if j.due is not None and j.name in fin and fin[j.name] > j.due + 1e-9]
    if not late and all(j.name in fin for j in p.jobs):
        lines.append(f"✓ all {len(p.jobs)} jobs delivered" + (" on time" if any(j.due for j in p.jobs) else ""))
    units = {u.name: u for u in p.units}
    for name, tl in p.timelines.items():
        R = units[name].robot
        e = units[name].charge * R.capacity
        low = e
        for ev in tl:
            e -= ev["energy"]
            low = min(low, e)
        good = low >= R.reserve * R.capacity - 1e-6
        ok = ok and good
        lines.append(f"{'✓' if good else '✗'} {name}: lowest charge {low / R.capacity:.0%} (reserve "
                     f"{R.reserve:.0%}), ends at {e / R.capacity:.0%}")
    for d in [pl for pl in p.places.values() if pl.dock]:
        spans = sorted((ev["start"], ev["end"]) for tl in p.timelines.values() for ev in tl
                       if ev["kind"] == "charge" and ev["at"] == d.name)
        most = max((sum(1 for s, e in spans if s <= t < e) for t, _ in spans), default=0)
        good = most <= d.chargers
        ok = ok and good
        if spans:
            lines.append(f"{'✓' if good else '✗'} {d.name}: at most {most} of {d.chargers} chargers in use")
    return ok, lines


def size(w: World, R: RobotModel, dock: str, a: str, b: str, rate: float, handling: float):
    t_ab, e_ab = w.drive(R, a, b)
    cycle = 2 * t_ab + 2 * handling
    e_cycle = 2 * e_ab + 2 * handling * R.idle
    usable = (R.charge_to - R.reserve) * R.capacity - w.drive(R, b, dock)[1]
    if usable <= e_cycle:
        raise FleetError(f"one {a} to {b} round trip takes more than the battery holds above its reserve")
    detour = (w.dist(R, b, dock) + w.dist(R, dock, a) - w.dist(R, b, a)) / R.base.max_speed
    t_charge = R.charge_time(R.reserve, R.charge_to) + detour
    for n in range(1, 1000):
        period = n / rate
        if period < cycle:
            continue
        energy = e_cycle + R.idle * (period - cycle)
        busy = cycle + t_charge * energy / usable
        if busy <= period:
            break
    else:  # pragma: no cover - a thousand units
        raise FleetError("more than a thousand units would be needed")
    lines = [f"a round trip {a} to {b} takes {_mins(cycle)} and {e_cycle / 3600:.3g} Wh",
             f"a charge gives {usable / 3600:.3g} Wh in {_mins(t_charge)} (with the detour through the dock)",
             f"{n} unit{'s' if n > 1 else ''} at {rate * 3600:g} jobs an hour: each busy {busy / period:.0%} of the time"]
    return SizeVal(n, cycle, busy / period, lines)


# ---------------------------------------------------------------- checker and evaluator

def _is_list_of(t, kind) -> bool:
    if not isinstance(t, T.ArrayType):
        return False
    el = t.elem
    if isinstance(el, T.OpaqueType):
        return el.kind == kind
    return not isinstance(el, (T.QType, T.TextType, T.ArrayType))


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    want = {"battery": (ENERGY, "an energy, e.g. 400 [W*h]"), "drive_power": (POWER, "a power, e.g. 120 W"),
            "idle_power": (POWER, "a power, e.g. 30 W"), "charge_power": (POWER, "a power, e.g. 300 W"),
            "rate": (RATE, "a rate, e.g. 40 / 1 h")}
    for key, (dim, what) in want.items():
        if key in bound:
            arg, t = bound[key]
            if not (isinstance(t, T.QType) and t.dim == dim):
                ck.diags.error("TYPE_MISMATCH", f"std.fleet: '{key}' must be {what}, found {t}", arg.span)
                return T.ERROR
    if fn == "robot":
        return T.OpaqueType("FleetRobot")
    if fn in ("dock", "station"):
        return T.OpaqueType("FleetPlace")
    if fn == "job":
        return T.OpaqueType("FleetJob")
    if fn == "unit":
        arg, t = bound["robot"]
        if not (isinstance(t, T.OpaqueType) and t.kind == "FleetRobot"):
            ck.diags.error("TYPE_MISMATCH", f"std.fleet: 'robot' must be a fleet.robot(...), found {t}", arg.span)
            return T.ERROR
        return T.OpaqueType("FleetUnit")
    if fn == "plan":
        for key, kind in (("places", "FleetPlace"), ("units", "FleetUnit"), ("jobs", "FleetJob")):
            if not _is_list_of(bound[key][1], kind):
                ck.diags.error("TYPE_MISMATCH", f"std.fleet: '{key}' must be a list of fleet."
                               f"{ {'FleetPlace': 'dock or fleet.station', 'FleetUnit': 'unit', 'FleetJob': 'job'}[kind]}"
                               "(...)", bound[key][0].span)
                return T.ERROR
        if "method" in bound and bound["method"][0].value.value not in ("auto", "greedy", "exact"):
            ck.diags.error("TYPE_MISMATCH", 'method is "auto", "greedy" or "exact"', bound["method"][0].span)
            return T.ERROR
        return T.OpaqueType("FleetPlan")
    if fn == "check":
        arg, t = bound["plan"]
        if not (isinstance(t, T.OpaqueType) and t.kind == "FleetPlan"):
            ck.diags.error("TYPE_MISMATCH", f"std.fleet: 'plan' must be a fleet.plan(...), found {t}", arg.span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    for key, kind in (("robot", "FleetRobot"), ("dock", "FleetPlace"), ("from", "FleetPlace"), ("to", "FleetPlace")):
        arg, t = bound[key]
        if not (isinstance(t, T.OpaqueType) and t.kind == kind):
            ck.diags.error("TYPE_MISMATCH", f"std.fleet: '{key}' must be a {kind}, found {t}", arg.span)
            return T.ERROR
    return T.OpaqueType("FleetSize")


EXACT_LIMIT = 7


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)

    def n(v):
        return v.n if hasattr(v, "n") else v

    def xy(p):
        return (p.xyz[0].n, p.xyz[1].n)

    try:
        if fn == "robot":
            cap, dr, idle, ch = (n(a[k]) for k in ("battery", "drive_power", "idle_power", "charge_power"))
            reserve, to = n(a.get("reserve", 0.2)), n(a.get("charge_to", 0.9))
            if min(cap, dr, ch) <= 0 or idle < 0 or not 0 <= reserve < to <= 1:
                raise FleetError("battery, drive and charge power must be positive, and 0 <= reserve < charge_to <= 1")
            return RobotModel(a["base"], cap, dr, idle, ch, reserve, to)
        if fn in ("dock", "station"):
            k = n(a.get("chargers", 1))
            if fn == "dock" and (k != int(k) or k < 1):
                raise FleetError("a dock has at least one charger")
            return PlaceVal(a["name"], xy(a["at"]), fn == "dock", int(k) if fn == "dock" else 0)
        if fn == "job":
            h = n(a.get("handling", 30.0))
            due = n(a["due"]) if "due" in a else None
            ready = n(a.get("ready", 0.0))
            if h < 0 or ready < 0 or (due is not None and due <= ready):
                raise FleetError(f"job {a['name']}: handling and ready cannot be negative, and it is due after it is "
                                 "ready")
            return JobVal(a["name"], a["from"], a["to"], ready, due, h)
        if fn == "unit":
            c = n(a.get("charge", 1.0))
            if not 0 <= c <= 1:
                raise FleetError("a unit's charge is a fraction from 0 to 1")
            return UnitVal(a["name"], a["robot"], a["at"], c)
        if fn == "plan":
            places, us, jobs = list(a["places"]), list(a["units"]), list(a["jobs"])
            names = [p.name for p in places]
            for kind, xs in (("place", names), ("unit", [u.name for u in us]), ("job", [j.name for j in jobs])):
                if len(set(xs)) != len(xs):
                    raise FleetError(f"each {kind} has its own name")
            if not any(p.dock for p in places):
                raise FleetError("a fleet needs at least one dock to charge at")
            for u in us:
                if u.at not in names:
                    raise FleetError(f"unit {u.name} starts at {u.at}, which is not one of the places")
            for j in jobs:
                for x in (j.a, j.b):
                    if x not in names:
                        raise FleetError(f"job {j.name} goes to {x}, which is not one of the places")
            w = World(a["map"], places, us)
            sim = Sim(w, {j.name: j for j in jobs}, a.get("return_to_dock", True))
            method = a.get("method", "auto")
            if method == "auto":
                method = "exact" if len(jobs) <= EXACT_LIMIT and len(us) <= 3 else "greedy"
            if method == "exact" and len(jobs) > EXACT_LIMIT:
                raise FleetError(f"exact planning tries every assignment and order, so it takes at most "
                                 f"{EXACT_LIMIT} jobs; this plan has {len(jobs)}", help='use method: "greedy"')
            seqs = exact(sim, us, jobs) if method == "exact" else greedy(sim, us, jobs)
            return PlanVal(sim.run(seqs), method, jobs, us, w.places, w.d)
        if fn == "check":
            ok, lines = check(a["plan"])
            st = "pass" if ok else "fail"
            return TestVal(st, "\n".join([f"fleet plan: {st} ({a['plan'].method}; travel at top speed, no "
                                          "acceleration, so leave a margin)"] + ["  " + x for x in lines]))
        R = a["robot"]
        places = [a["dock"], a["from"], a["to"]]
        unit = UnitVal("sizing", R, a["dock"].name, R.charge_to)
        w = World(a["map"], places, [unit])
        return size(w, R, a["dock"].name, a["from"].name, a["to"].name, n(a["rate"]), n(a.get("handling", 30.0)))
    except FleetError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
