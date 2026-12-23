"""std.motion: joint trajectories and keep-out zones (spec 9.3, 9.12; milestone M3 slice).

Trajectories interpolate linearly in joint space between two poses over a
duration (spec 9.3: joint interpolation does not give a straight tool path).
Speed limits are checked per joint.

Keep-out checks are *sampled*: the arm is reduced to the line segments
between joint origins and the tool point, sampled every 5 mm along each
segment and every `step` in time. A pass is reported as a sampled pass with
its resolution; it is not a continuous collision-free guarantee (spec 9.12).
Geometry uses nominal values.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .std_mechanics import MechError, RobotVal, _mm, _mv, _rot, advance, check_limits

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "keepout": (("center", "point", True), ("size", "length3", True), ("margin", "length", False),
                ("ignore", "textlist", False)),
    "joint_path": (("robot", "robot", True), ("start", "angles", True), ("goal", "angles", True),
                   ("duration", "time", True), ("max_speed", "angvel", False),
                   ("max_linear_speed", "speed", False)),
    "tool_at": (("path", "trajectory", True), ("t", "time", True)),
    "min_clearance": (("path", "trajectory", True), ("zone", "zone", True), ("step", "time", False)),
    "clear_of": (("path", "trajectory", True), ("zone", "zone", True), ("step", "time", False)),
    "verify": (("path", "trajectory", True), ("zones", "zones", True), ("step", "time", False)),
    # can any configuration within the joint limits reach this zone? (spec 9.12 workspace check)
    "keepout_reach": (("robot", "robot", True), ("zone", "zone", True), ("samples", "count", False),
                      ("seed", "count", False)),
    # Cartesian interpolation (spec 9.3): the tool moves along a straight line
    "line": (("robot", "robot", True), ("start", "angles", True), ("to", "point", True), ("duration", "time", True),
             ("spacing", "length", False), ("max_speed", "angvel", False), ("keep_axis", "bool", False)),
    # how far a path's tool strays from the straight segment between its ends
    "straightness": (("path", "trajectory", True), ("samples", "count", False)),
    # time parameterization (spec 9.3): the shortest minimum-jerk timing that meets the joint limits
    "retime": (("path", "trajectory", True), ("max_speed", "angvel", True), ("max_accel", "angacc", True),
               ("max_jerk", "angjerk", False)),
    # dynamic feasibility along a path (spec 9.3/9.4): inverse dynamics vs the joints' motors
    "dynamic_check": (("path", "trajectory", True), ("payload", "mass", False), ("duty", "duty", False),
                      ("samples", "count", False)),
    # collision checking with its method stated (spec 9.3, 9.12, B05)
    "collision_check": (("path", "trajectory", True), ("zones", "zones", False), ("self_collision", "bool", False),
                        ("step", "time", False)),
    # a keep-out zone from a CAD part or placed instance: the box that contains it, in a stated frame
    "keepout_of": (("part", "part_or_instance", True), ("frame", "frame", True), ("margin", "length", False),
                   ("ignore", "textlist", False)),
    # sampling-based planning in joint space (spec 9.3): seeded, and inconclusive rather than "no path"
    "plan": (("robot", "robot", True), ("start", "angles", True), ("goal", "angles", True), ("duration", "time", True),
             ("zones", "zones", False), ("self_collision", "bool", False), ("seed", "count", False),
             ("budget", "count", False)),
    "peak_speed": (("path", "trajectory", True),),
    # several robots in one workspace (std_mobile.py): where each stands, and their closest approach over time
    "at": (("x", "length", False), ("y", "length", False), ("z", "length", False), ("yaw", "angle", False)),
    "conflict": (("paths", "any", True), ("placements", "any", True), ("step", "time", False)),
    # a path through recorded waypoints at their recorded times (daponte teach output, spec 11.7)
    "joint_waypoints": (("robot", "robot", True), ("waypoints", "any", True), ("times", "any", True)),
    "peak_accel": (("path", "trajectory", True),),
}
LINE_SPACING_M = 0.002
BRANCH_JUMP_RAD = math.radians(20)  # a joint moving this much between close waypoints means IK switched branch

SEGMENT_SAMPLE_M = 0.005
DEFAULT_STEP_S = 0.005


@dataclass
class ZoneVal:
    frame: object  # Symbol
    center: tuple[float, float, float]  # metres
    half: tuple[float, float, float]  # half extents incl. margin, metres
    label: str = "zone"
    ignore: tuple = ()  # body names allowed to touch this zone, e.g. ("pedestal",) for a table it stands on


@dataclass
class TrajVal:
    robot: RobotVal
    start: list[float]  # radians
    goal: list[float]
    duration: float  # seconds
    waypoints: list | None = None  # Cartesian paths: joint values at evenly spaced points along the line
    kind: str = "joint"  # "joint" (linear in joint space) or "cartesian" (straight tool line)
    timing: str = "linear"  # "linear" (constant speed; starts and stops instantly), "minjerk" or "recorded"
    times: list | None = None  # "recorded": the time of each waypoint (replayed runs)

    def s_at(self, t: float) -> float:
        if self.timing == "recorded" and self.times and self.waypoints:
            t = min(max(t, 0.0), self.times[-1])
            i = max(0, min(len(self.times) - 2, _bisect(self.times, t) - 1))
            span = self.times[i + 1] - self.times[i]
            return (i + (t - self.times[i]) / span) / (len(self.waypoints) - 1)
        tau = 0.0 if self.duration <= 0 else min(max(t / self.duration, 0.0), 1.0)
        if self.timing == "minjerk":
            return tau ** 3 * (10 - 15 * tau + 6 * tau * tau)
        return tau

    def q_at(self, t: float) -> list[float]:
        return self.q_of_s(self.s_at(t))

    def q_of_s(self, s: float) -> list[float]:
        """The path's geometry: joint values at fraction s of the way along it."""
        if self.waypoints:
            x = s * (len(self.waypoints) - 1)
            i = min(int(x), len(self.waypoints) - 2)
            f = x - i
            return [a + (b - a) * f for a, b in zip(self.waypoints[i], self.waypoints[i + 1])]
        return [a + (b - a) * s for a, b in zip(self.start, self.goal)]


def joint_path(robot: RobotVal, start, goal, duration: float, max_speed: float | None,
               max_linear_speed: float | None = None) -> TrajVal:
    from .evaluator import Q  # noqa: F401  (values arrive as Q)

    check_limits(robot, start)
    check_limits(robot, goal)
    if duration <= 0:
        raise MechError("MOTION_INVALID", "a trajectory needs a positive duration")
    for j, a, b in zip(robot.movable, start, goal):
        speed = abs(b.n - a.n) / duration
        if j.kind == "prismatic":
            if max_linear_speed is not None and speed > max_linear_speed + 1e-12:
                raise MechError(
                    "MOTION_LIMIT",
                    f"joint '{j.name}' would slide at {speed * 1000:.4g} mm/s, above the limit of "
                    f"{max_linear_speed * 1000:.4g} mm/s",
                    help=f"use a duration of at least {abs(b.n - a.n) / max_linear_speed:.3g} s",
                )
            continue
        if max_speed is not None:
            if speed > max_speed + 1e-12:
                raise MechError(
                    "MOTION_LIMIT",
                    f"joint '{j.name}' would move at {math.degrees(speed):.4g}°/s, above the limit of "
                    f"{math.degrees(max_speed):.4g}°/s",
                    help=f"use a duration of at least {abs(b.n - a.n) / max_speed:.3g} s",
                )
    return TrajVal(robot, [a.n for a in start], [b.n for b in goal], duration)


def body_names(robot: RobotVal) -> list[str]:
    """Names of the arm's bodies: the fixed pedestal, then the link each joint moves."""
    return ["pedestal"] + [j.name for j in robot.joints]


def body_points(robot: RobotVal, q: list[float]) -> list[tuple[str, tuple[float, float, float], float]]:
    """Sample points along each body's centre line, with that body's capsule radius.

    Bodies: the pedestal (base origin to the first joint, never moves) and, for each joint, the link it
    moves (from that joint to the next joint, or to the tool for the last one)."""
    origin = (0.0, 0.0, 0.0)
    R = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    nodes = [("base", origin)]
    for j, a in zip(robot.joints, robot.expand(q)):
        origin, R = advance(j, a, origin, R)
        nodes.append((j.name, origin))
    tool = tuple(o + d for o, d in zip(origin, _mv(R, tuple(c.n for c in robot.tool))))
    nodes.append(("tool", tool))
    names = body_names(robot)
    radii = [robot.base_radius] + [j.radius for j in robot.joints]
    pts = []
    for body, radius, ((_, a), (_, b)) in zip(names, radii, zip(nodes, nodes[1:])):
        length = math.dist(a, b)
        n = max(1, int(math.ceil(length / SEGMENT_SAMPLE_M)))
        for k in range(n + 1):
            s = k / n
            pts.append((body, tuple(pa + (pb - pa) * s for pa, pb in zip(a, b)), radius))
    return pts


def segments(robot: RobotVal, q: list[float]) -> list[tuple[str, tuple, tuple, float]]:
    """Each body as a capsule: (name, start, end, radius) along its centre line."""
    origin = (0.0, 0.0, 0.0)
    R = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    nodes = [origin]
    for j, a in zip(robot.joints, robot.expand(q)):
        origin, R = advance(j, a, origin, R)
        nodes.append(origin)
    nodes.append(tuple(o + d for o, d in zip(origin, _mv(R, tuple(c.n for c in robot.tool)))))
    radii = [robot.base_radius] + [j.radius for j in robot.joints]
    return [(nm, a, b, r) for nm, r, a, b in zip(body_names(robot), radii, nodes, nodes[1:])]


def self_pairs(segs) -> list[tuple[int, int]]:
    """Pairs of bodies to test for self-collision. Neighbours share a joint, so they always touch and are skipped;
    a zero-length body (a fixed joint with no offset, or joints at one point) is skipped too, so the bodies either
    side of it are neighbours."""
    real = [k for k, s in enumerate(segs) if math.dist(s[1], s[2]) > 1e-9]
    return [(real[a], real[b]) for a in range(len(real)) for b in range(a + 2, len(real))]


def segment_distance(p1, q1, p2, q2) -> float:
    """Shortest distance between segments p1-q1 and p2-q2 (exact)."""
    d1 = tuple(b - a for a, b in zip(p1, q1))
    d2 = tuple(b - a for a, b in zip(p2, q2))
    r = tuple(a - b for a, b in zip(p1, p2))
    a, e, f = sum(x * x for x in d1), sum(x * x for x in d2), sum(x * y for x, y in zip(d2, r))
    if a < 1e-18 and e < 1e-18:
        return math.dist(p1, p2)
    if a < 1e-18:
        s, t = 0.0, min(max(f / e, 0.0), 1.0)
    else:
        c = sum(x * y for x, y in zip(d1, r))
        if e < 1e-18:
            s, t = min(max(-c / a, 0.0), 1.0), 0.0
        else:
            b = sum(x * y for x, y in zip(d1, d2))
            den = a * e - b * b
            s = min(max((b * f - c * e) / den, 0.0), 1.0) if den > 1e-18 else 0.0
            t = (b * s + f) / e
            if t < 0:
                t, s = 0.0, min(max(-c / a, 0.0), 1.0)
            elif t > 1:
                t, s = 1.0, min(max((b - c) / a, 0.0), 1.0)
    c1 = tuple(x + y * s for x, y in zip(p1, d1))
    c2 = tuple(x + y * t for x, y in zip(p2, d2))
    return math.dist(c1, c2)


def collision_check(traj: TrajVal, zones: list, self_collision: bool, step: float):
    """Keep-out zones and self-collision along a path, reported with the method used (spec 9.3, B05).

    Every sample is exact for the capsule model (segment-to-segment distance for bodies; sampled centre
    lines every 5 mm for zones). Between samples no body point can move further than the joint motion
    times the reach bound, so a clearance larger than that bound (plus half the centre-line spacing for
    zones) at every sample proves the gap for the whole path: "pass (bounded)". Otherwise a clean result
    is "pass (sampled)", which is not a guarantee."""
    from .std_mechanics import max_reach
    from .std_test import TestVal

    robot = traj.robot
    for z in zones:
        check_ignore(robot, z)
    n = max(1, int(math.ceil(traj.duration / step)))
    reach = max_reach(robot)
    worst_margin = math.inf  # smallest (clearance - what motion between samples could eat)
    prev = None
    for k in range(n + 1):
        t = traj.duration * k / n
        q = traj.q_at(t)
        q_next = traj.q_at(traj.duration * min(k + 1, n) / n)
        move = sum(abs(a - b) for a, b in zip(q, q_next)) * reach  # how far any body point can move next
        move = max(move, sum(abs(a - b) for a, b in zip(q, prev)) * reach if prev else 0.0)
        prev = q
        for z in zones:
            for label, p, radius in body_points(robot, q):
                if label in z.ignore:
                    continue
                d = box_distance(p, z) - radius
                if d < 0:
                    return TestVal("fail", f"keep-out zone '{z.label}' entered at t = {t:.4g} s by the {label} "
                                   f"({-d * 1000:.3g} mm deep); sampled every {step * 1000:g} ms")
                worst_margin = min(worst_margin, d - move - SEGMENT_SAMPLE_M / 2)
        if self_collision:
            segs = segments(robot, q)
            for i, j in self_pairs(segs):
                ni, a1, b1, r1 = segs[i]
                nj, a2, b2, r2 = segs[j]
                d = segment_distance(a1, b1, a2, b2) - r1 - r2
                if d < 0:
                    return TestVal("fail", f"self-collision at t = {t:.4g} s: {ni} and {nj} overlap by "
                                   f"{-d * 1000:.3g} mm; sampled every {step * 1000:g} ms")
                worst_margin = min(worst_margin, d - 2 * move)
    what = ", ".join(filter(None, [f"{len(zones)} keep-out zone(s)" if zones else "",
                                   "self-collision" if self_collision else ""])) or "nothing"
    method = f"{n + 1} samples every {traj.duration / n * 1000:.3g} ms; bodies as capsules"
    if worst_margin > 0:
        return TestVal("pass", f"pass (bounded): {what} clear for the whole path; {method}, and the clearance at "
                       f"every sample exceeds how far any body can move before the next "
                       f"(smallest spare {worst_margin * 1000:.3g} mm)")
    return TestVal("pass", f"pass (sampled): {what} clear at every sample; {method}; not a guarantee between "
                   "samples (the clearance is smaller than the motion bound there; use a smaller step: to prove it)")


EDGE_STEP_RAD = math.radians(2)  # edges are checked at this joint-space spacing
EXTEND_RAD = math.radians(6)


def _config_ok(robot: RobotVal, q, zones, self_collision: bool) -> str | None:
    """None when the configuration is clear; otherwise what it hits."""
    for z in zones:
        for label, p, radius in body_points(robot, q):
            if label not in z.ignore and box_distance(p, z) - radius <= 0:
                return f"the {label} is inside '{z.label}'"
    if self_collision:
        segs = segments(robot, q)
        for i, j in self_pairs(segs):
            if segment_distance(segs[i][1], segs[i][2], segs[j][1], segs[j][2]) - segs[i][3] - segs[j][3] <= 0:
                return f"{segs[i][0]} touches {segs[j][0]}"
    return None


def _edge_ok(robot, a, b, zones, self_collision) -> bool:
    n = max(1, int(math.ceil(max(abs(x - y) for x, y in zip(a, b)) / EDGE_STEP_RAD)))
    return all(_config_ok(robot, [x + (y - x) * k / n for x, y in zip(a, b)], zones, self_collision) is None
               for k in range(1, n + 1))


def plan(robot: RobotVal, start, goal, duration: float, zones, self_collision: bool, seed: int, budget: int):
    """RRT-Connect in joint space, then seeded shortcutting. Returns (TrajVal or None, message)."""
    import random

    if any(j.kind != "revolute" for j in robot.movable):
        raise MechError("TYPE_NOT_YET_SUPPORTED", "the planner supports revolute joints in this version")
    check_limits(robot, [_Q(x) for x in start])
    check_limits(robot, [_Q(x) for x in goal])
    for z in zones:
        check_ignore(robot, z)
    for name, q in (("start", start), ("goal", goal)):
        hit = _config_ok(robot, q, zones, self_collision)
        if hit:
            return None, f"the {name} configuration is in collision ({hit}), so no collision-free path can begin there"
    rng = random.Random(seed)
    lo = [j.lower.n for j in robot.movable]
    hi = [j.upper.n for j in robot.movable]

    def steer(a, b):
        d = math.dist(a, b)
        return list(b) if d <= EXTEND_RAD else [x + (y - x) * EXTEND_RAD / d for x, y in zip(a, b)]

    trees = [([list(start)], [-1]), ([list(goal)], [-1])]

    def extend(tree, target):
        nodes, parent = tree
        i = min(range(len(nodes)), key=lambda k: math.dist(nodes[k], target))
        new = steer(nodes[i], target)
        if _edge_ok(robot, nodes[i], new, zones, self_collision):
            nodes.append(new)
            parent.append(i)
            return len(nodes) - 1
        return None

    def chain(tree, i):
        nodes, parent = tree
        out = []
        while i != -1:
            out.append(nodes[i])
            i = parent[i]
        return out

    found = None
    if _edge_ok(robot, start, goal, zones, self_collision):
        found = [list(start), list(goal)]
    for it in range(budget if found is None else 0):
        a, b = (trees[0], trees[1]) if it % 2 == 0 else (trees[1], trees[0])
        sample = list(goal) if rng.random() < 0.05 else [rng.uniform(l, h) for l, h in zip(lo, hi)]
        k = extend(a, sample)
        if k is None:
            continue
        target = a[0][k]
        while True:  # connect: grow the other tree toward the new node as far as it can
            m = extend(b, target)
            if m is None:
                break
            if math.dist(b[0][m], target) < 1e-9:
                path_a, path_b = chain(a, k), chain(b, m)
                if a is trees[0]:
                    found = list(reversed(path_a)) + path_b[1:]
                else:
                    found = list(reversed(path_b)) + path_a[1:]
                break
        if found:
            break
    if found is None:
        return None, (f"inconclusive: no path found within {budget} samples (seed {seed}); this does not prove that "
                      "none exists. A larger budget: or another seed: may find one")
    for _ in range(100):  # shortcutting: replace a stretch by a straight joint-space segment when it is clear
        if len(found) <= 2:
            break
        i, j = sorted(rng.sample(range(len(found)), 2))
        if j - i >= 2 and _edge_ok(robot, found[i], found[j], zones, self_collision):
            found = found[:i + 1] + found[j:]
    # resample at even arc length so time along the path is proportional to joint-space distance
    lengths = [0.0]
    for a, b in zip(found, found[1:]):
        lengths.append(lengths[-1] + math.dist(a, b))
    total = lengths[-1] or 1.0
    n = max(2, int(math.ceil(total / EDGE_STEP_RAD)) + 1)
    pts = []
    for k in range(n):
        d = total * k / (n - 1)
        i = max(0, min(len(found) - 2, next((m for m in range(len(lengths) - 1) if lengths[m + 1] >= d), len(found) - 2)))
        seg = lengths[i + 1] - lengths[i] or 1.0
        f = (d - lengths[i]) / seg
        pts.append([x + (y - x) * f for x, y in zip(found[i], found[i + 1])])
    msg = (f"found with {len(trees[0][0]) + len(trees[1][0])} tree nodes (seed {seed}); edges checked every "
           f"{math.degrees(EDGE_STEP_RAD):g}° in joint space; verify it with motion.collision_check")
    return TrajVal(robot, pts[0], pts[-1], duration, pts, "planned"), msg


def _Q(x):
    from . import units
    from .evaluator import Q
    return Q(x, units.DIMLESS, units.ANGLE)


def zone_of(part, frame, margin: float, label: str, ignore: tuple) -> ZoneVal:
    from .std_assembly import InstanceVal

    shape = part.placed.shape if isinstance(part, InstanceVal) else part.shape
    bb = shape.val().BoundingBox()
    center = tuple(c / 1000 for c in (bb.center.x, bb.center.y, bb.center.z))
    half = (bb.xlen / 2000 + margin, bb.ylen / 2000 + margin, bb.zlen / 2000 + margin)
    return ZoneVal(frame, center, half, label + " (box containing the part)", ignore)


def check_ignore(robot: RobotVal, zone: ZoneVal) -> None:
    unknown = [n for n in zone.ignore if n not in body_names(robot)]
    if unknown:
        raise MechError("MOTION_INVALID", f"keep-out zone '{zone.label}' ignores {', '.join(unknown)}, which is not "
                        f"a body of this robot", help=f"bodies: {', '.join(body_names(robot))}")


def box_distance(p, zone: ZoneVal) -> float:
    """Signed distance from point to the zone box: negative inside."""
    d = [abs(pc - cc) - h for pc, cc, h in zip(p, zone.center, zone.half)]
    outside = math.sqrt(sum(max(x, 0.0) ** 2 for x in d))
    inside = min(max(d[0], d[1], d[2]), 0.0)
    return outside + inside


def scan(traj: TrajVal, zone: ZoneVal, step: float):
    """Return (min signed distance, time, q, body label) over the sampled trajectory."""
    check_ignore(traj.robot, zone)
    n = max(1, int(math.ceil(traj.duration / step)))
    best = (math.inf, 0.0, traj.start, "")
    for k in range(n + 1):
        t = traj.duration * k / n
        q = traj.q_at(t)
        for label, p, radius in body_points(traj.robot, q):
            if label in zone.ignore:
                continue
            dist = box_distance(p, zone) - radius  # distance to the capsule's surface
            if dist < best[0]:
                best = (dist, t, q, label)
    return best


def keepout_reach(robot: RobotVal, zone: ZoneVal, samples: int, seed: int):
    """pass: unreachable, proven by the reach bound; fail: reachable, with an example configuration;
    unknown: not reached by the samples, which proves nothing."""
    import random

    from .std_mechanics import max_reach
    from .std_test import TestVal

    check_ignore(robot, zone)
    bound = max_reach(robot) + max([robot.base_radius] + [j.radius for j in robot.joints])
    gap = box_distance((0.0, 0.0, 0.0), zone) - bound
    if gap > 0:
        return TestVal("pass", f"zone '{zone.label}' is unreachable (proven): it is {gap * 1000:.4g} mm beyond the "
                       f"robot's reach bound of {bound * 1000:.4g} mm (sum of link lengths and the thickest link)")
    if not 1 <= samples <= 20000:
        raise MechError("EVAL_BUDGET_EXCEEDED", f"samples must be between 1 and 20000, found {samples}")
    rng = random.Random(seed)
    for _ in range(samples):
        q = [rng.uniform(j.lower.n, j.upper.n) for j in robot.movable]
        for label, p, radius in body_points(robot, q):
            if label not in zone.ignore and box_distance(p, zone) - radius <= 0:
                shown = ", ".join(f"{j.name} {math.degrees(v):.4g}°" if j.kind == "revolute" else
                                  f"{j.name} {v * 1000:.4g} mm" for j, v in zip(robot.movable, q))
                return TestVal("fail", f"zone '{zone.label}' is reachable: the {label} enters it at {shown}")
    return TestVal("unknown", f"zone '{zone.label}' was not reached in {samples} seeded samples (seed {seed}), "
                   "and it is inside the reach bound, so this is not a proof that it cannot be reached")


def line(robot: RobotVal, start: list[float], target, duration: float, spacing: float,
         max_speed: float | None, keep_axis: bool) -> TrajVal:
    """A straight tool line from FK(start) to target: IK at evenly spaced points, each seeded by the last."""
    from .std_mechanics import fk_pose, ik

    if duration <= 0 or spacing <= 0:
        raise MechError("MOTION_INVALID", "a line needs a positive duration and spacing")
    p0, ax0 = fk_pose(robot, start)
    length = math.dist(p0, target)
    n = max(1, math.ceil(length / spacing))
    if n > 5000:
        raise MechError("EVAL_BUDGET_EXCEEDED", f"a {length * 1000:.4g} mm line at {spacing * 1000:g} mm spacing "
                        f"needs {n} IK solves (limit 5000)", help="use a larger spacing:")
    qs = [list(start)]
    for k in range(1, n + 1):
        s = k / n
        p = tuple(a + (b - a) * s for a, b in zip(p0, target))
        where = f"{s * 100:.0f}% along the line, at ({', '.join(f'{c * 1000:.4g}' for c in p)}) mm"
        try:
            q, _ = ik(robot, p, qs[-1], ax0 if keep_axis else None, None)
        except MechError as err:
            raise MechError(err.code, f"{err} ({where})", notes=err.notes, help=err.help) from None
        jump = max(abs(a - b) for a, b in zip(q, qs[-1]))
        if jump > BRANCH_JUMP_RAD:
            raise MechError("PATH_DISCONTINUOUS", f"the joints jump {math.degrees(jump):.3g}° between neighbouring "
                            f"points {where}: inverse kinematics switched to another arm configuration",
                            help="the straight line passes a singularity or a joint limit; split the move, or "
                                 "use a joint-space path")
        qs.append(q)
    dt = duration / n
    if max_speed is not None:
        for (a, b) in zip(qs, qs[1:]):
            for j, x, y in zip(robot.movable, a, b):
                if j.kind == "revolute" and abs(y - x) / dt > max_speed + 1e-12:
                    raise MechError("MOTION_LIMIT", f"joint '{j.name}' would move at {math.degrees(abs(y - x) / dt):.4g}°/s "
                                    f"on this line, above the limit of {math.degrees(max_speed):.4g}°/s",
                                    help="give the line a longer duration")
    return TrajVal(robot, qs[0], qs[-1], duration, qs, "cartesian")


def _bisect(xs, x):
    import bisect
    return bisect.bisect_right(xs, x)


MINJERK = (lambda u: 30 * u * u * (1 - u) ** 2,            # ds/dtau
           lambda u: 60 * u * (1 - u) * (1 - 2 * u),          # d2s/dtau2
           lambda u: 60 * (1 - 6 * u + 6 * u * u))            # d3s/dtau3


def _geometry_derivs(traj: TrajVal, s: float, h: float):
    """dq/ds, d2q/ds2, d3q/ds3 by central differences (h: the grid step in s)."""
    def q(x):
        return traj.q_of_s(min(max(x, 0.0), 1.0))
    s = min(max(s, 2 * h), 1 - 2 * h)
    qm2, qm1, q0, qp1, qp2 = q(s - 2 * h), q(s - h), q(s), q(s + h), q(s + 2 * h)
    d1 = [(b - a) / (2 * h) for a, b in zip(qm1, qp1)]
    d2 = [(b - 2 * c + a) / (h * h) for a, b, c in zip(qm1, qp1, q0)]
    d3 = [(e - 2 * b + 2 * a - f) / (2 * h ** 3) for a, b, e, f in zip(qm1, qp1, qp2, qm2)]
    return d1, d2, d3


def _grid_h(traj: TrajVal) -> float:
    return 1.0 / (len(traj.waypoints) - 1) if traj.waypoints else 1e-3


def _rates(traj: TrajVal, t: float):
    """Joint velocity, acceleration and jerk at time t (min-jerk timing)."""
    T = traj.duration
    tau = min(max(t / T, 0.0), 1.0)
    s1, s2, s3 = (f(tau) for f in MINJERK)
    sd, sdd, sddd = s1 / T, s2 / T ** 2, s3 / T ** 3
    d1, d2, d3 = _geometry_derivs(traj, traj.s_at(t), _grid_h(traj))
    v = [a * sd for a in d1]
    acc = [b * sd * sd + a * sdd for a, b in zip(d1, d2)]
    jerk = [c * sd ** 3 + 3 * b * sd * sdd + a * sddd for a, b, c in zip(d1, d2, d3)]
    return v, acc, jerk


def retime(traj: TrajVal, max_speed: float, max_accel: float, max_jerk: float | None) -> TrajVal:
    """Minimum-jerk timing (zero speed and acceleration at both ends), with the shortest duration that keeps
    every joint within the limits. Uniform time scaling makes the duration exact for this profile shape;
    the shape itself is not time-optimal."""
    if any(j.kind != "revolute" for j in traj.robot.movable):
        raise MechError("TYPE_NOT_YET_SUPPORTED", "retime supports revolute joints in this version")
    if min(max_speed, max_accel, max_jerk if max_jerk is not None else 1.0) <= 0:
        raise MechError("MOTION_INVALID", "speed, acceleration and jerk limits must be positive")
    unit = TrajVal(traj.robot, traj.start, traj.goal, 1.0, traj.waypoints, traj.kind, "minjerk")
    vp = ap = jp = 0.0
    for k in range(401):
        v, a, j = _rates(unit, k / 400)
        vp, ap, jp = max(vp, *map(abs, v)), max(ap, *map(abs, a)), max(jp, *map(abs, j))
    T = max(vp / max_speed, math.sqrt(ap / max_accel), (jp / max_jerk) ** (1 / 3) if max_jerk else 0.0, 1e-6)
    return TrajVal(traj.robot, traj.start, traj.goal, T, traj.waypoints, traj.kind, "minjerk")


def peaks(traj: TrajVal) -> tuple[float, float]:
    if traj.timing == "linear":
        v = max(abs(b - a) for a, b in zip(traj.q_of_s(0.0), traj.q_of_s(1.0))) / traj.duration
        if traj.waypoints:
            h = _grid_h(traj)
            v = max(max(abs(x) for x in _geometry_derivs(traj, k * h, h)[0]) for k in range(len(traj.waypoints))) \
                / traj.duration
        return v, math.inf  # linear timing starts and stops instantly
    vp = ap = 0.0
    for k in range(401):
        v, a, _ = _rates(traj, traj.duration * k / 400)
        vp, ap = max(vp, *map(abs, v)), max(ap, *map(abs, a))
    return vp, ap


def dynamic_check(traj: TrajVal, payload: float, duty: str, samples: int):
    """Inverse dynamics along the path against each joint's motor: pass / fail / unknown."""
    from .std_dynamics import rnea
    from .std_mechanics import TransmissionVal
    from .std_test import TestVal

    robot = traj.robot
    if traj.timing == "linear":
        return TestVal("unknown", "this path has linear timing: it starts and stops instantly, so its accelerations "
                       "are unbounded; give it a timing with motion.retime(...) first")
    if any(j.kind != "revolute" for j in robot.movable):
        return TestVal("unknown", "dynamic checks cover revolute joints only in this version")
    worst = {}
    for k in range(samples + 1):
        t = traj.duration * k / samples
        v, a, _ = _rates(traj, t)
        taus = rnea(robot, traj.q_at(t), v, a, payload)
        for j, tau in zip(robot.movable, taus):
            if abs(tau) > abs(worst.get(j.name, (0.0, 0.0))[0]):
                worst[j.name] = (tau, t)
    lines, statuses = [], []
    for j in robot.movable:
        need, at = worst.get(j.name, (0.0, 0.0))
        if j.motor is None:
            status = "pass" if abs(need) < 1e-12 else "unknown"
            lines.append(("✓" if status == "pass" else "?") + f" {j.name}: needs up to {abs(need):.4g} N·m"
                         + ("" if status == "pass" else " but has no motor model"))
            statuses.append(status)
            continue
        motor_t = j.motor.continuous if duty == "continuous" else j.motor.peak
        if motor_t is None:
            statuses.append("unknown")
            lines.append(f"? {j.name}: the motor has no peak torque value")
            continue
        tr = j.transmission or TransmissionVal(1.0, 1.0)
        have = motor_t.n * tr.ratio * tr.efficiency
        ok = abs(need) <= have
        statuses.append("pass" if ok else "fail")
        lines.append(f"{'✓' if ok else '✗'} {j.name}: needs up to {abs(need):.4g} N·m (at {at:.3g} s), has {have:.4g} N·m")
    overall = "fail" if "fail" in statuses else ("unknown" if "unknown" in statuses else "pass")
    head = (f"dynamic check ({duty} duty, {samples + 1} samples over {traj.duration:.4g} s): {overall}; rigid links, "
            "nominal values, no friction")
    return TestVal(overall, "\n".join([head] + ["  " + ln for ln in lines]))


def straightness(traj: TrajVal, samples: int) -> float:
    """Largest distance (m) of the sampled tool point from the straight segment between the path's ends."""
    from .std_mechanics import fk_float

    a, b = fk_float(traj.robot, traj.q_at(0.0)), fk_float(traj.robot, traj.q_at(traj.duration))
    ab = tuple(y - x for x, y in zip(a, b))
    ab2 = sum(c * c for c in ab) or 1e-300
    worst = 0.0
    for k in range(samples + 1):
        p = fk_float(traj.robot, traj.q_at(traj.duration * k / samples))
        t = max(0.0, min(1.0, sum((pc - ac) * c for pc, ac, c in zip(p, a, ab)) / ab2))
        worst = max(worst, math.dist(p, tuple(ac + t * c for ac, c in zip(a, ab))))
    return worst


def verify(traj: TrajVal, zones: list[ZoneVal], step: float) -> TrajVal:
    for z in zones:
        dist, t, q, label = scan(traj, z, step)
        if dist < 0:
            angles = ", ".join(f"{math.degrees(a):.4g}°" for a in q)
            raise MechError(
                "KEEPOUT_VIOLATION",
                f"the arm enters keep-out zone '{z.label}' at t = {t:.4g} s (body '{label}', "
                f"{-dist * 1000:.3g} mm inside)",
                notes=[f"joint angles at that moment: [{angles}]",
                       f"sampled check: every {step * 1000:g} ms and every {SEGMENT_SAMPLE_M * 1000:g} mm "
                       "along each link, with links as capsules of their declared radius (spec 9.12)"],
            )
    return traj


# ------------------------------------------------------------------ checker and evaluator hooks
# (registered in domains.py; the checker and evaluator dispatch here)

from . import typesys as T
from . import units as _units
from .syntax import ArrayLit


def ret_type(ck, fn: str, bound: dict, e):
    if fn == "keepout":
        return T.ZoneType(bound["center"][1].frame)  # type: ignore[attr-defined]
    if fn == "keepout_of":
        return T.ZoneType(bound["frame"][1].sym)  # type: ignore[attr-defined]
    if fn == "plan":
        checked = __import__('daponte.std_mechanics', fromlist=['ret_type']).ret_type(ck, "fk", dict(
            bound, q=bound["start"]), e)
        if T.is_error(checked):
            return T.ERROR
        robot_t: T.RobotType = bound["robot"][1]  # type: ignore[assignment]
        if "zones" in bound and isinstance(bound["zones"][0].value, ArrayLit):
            for item in bound["zones"][0].value.items:
                zt = ck.node_types.get(id(item))
                if isinstance(zt, T.ZoneType) and zt.frame is not robot_t.base:
                    ck.diags.error("FRAME_MISMATCH", f"this keep-out zone is in '{zt.frame.name}', but the robot "  # type: ignore[attr-defined]
                                   f"works in '{robot_t.base.name}'", item.span)  # type: ignore[attr-defined]
                    return T.ERROR
        return T.ResultType(T.TrajectoryType(robot_t.base, robot_t.joints), T.TEXT)
    if fn == "collision_check":
        path_t: T.TrajectoryType = bound["path"][1]  # type: ignore[assignment]
        if "zones" in bound and isinstance(bound["zones"][0].value, ArrayLit):
            for item in bound["zones"][0].value.items:
                zt = ck.node_types.get(id(item))
                if isinstance(zt, T.ZoneType) and zt.frame is not path_t.base:
                    ck.diags.error("FRAME_MISMATCH", f"this keep-out zone is in '{zt.frame.name}', but the "  # type: ignore[attr-defined]
                                   f"trajectory is in '{path_t.base.name}'", item.span)  # type: ignore[attr-defined]
                    return T.ERROR
        return T.OpaqueType("TestResult")
    if fn == "keepout_reach":
        robot_t: T.RobotType = bound["robot"][1]  # type: ignore[assignment]
        zarg, zt = bound["zone"]
        if zt.frame is not robot_t.base:  # type: ignore[attr-defined]
            ck.diags.error("FRAME_MISMATCH", f"this keep-out zone is in '{zt.frame.name}', but the robot works in "  # type: ignore[attr-defined]
                           f"'{robot_t.base.name}'", zarg.span)  # type: ignore[attr-defined]
            return T.ERROR
        return T.OpaqueType("TestResult")
    if fn == "line":
        checked = __import__('daponte.std_mechanics', fromlist=['ret_type']).ret_type(ck, "fk", bound, e)
        if T.is_error(checked):
            return T.ERROR
        to_arg, to_t = bound["to"]
        robot_t: T.RobotType = bound["robot"][1]  # type: ignore[assignment]
        if to_t.frame is not robot_t.base:  # type: ignore[attr-defined]
            ck.diags.error("FRAME_MISMATCH", f"'to' is in '{to_t.frame.name}', but the robot works in "  # type: ignore[attr-defined]
                           f"'{robot_t.base.name}'", to_arg.span)  # type: ignore[attr-defined]
            return T.ERROR
        return T.TrajectoryType(robot_t.base, robot_t.joints)
    if fn == "straightness":
        return T.QType(_units.dim(L=1))
    if fn == "retime":
        return bound["path"][1]
    if fn == "dynamic_check":
        return T.OpaqueType("TestResult")
    if fn == "peak_speed":
        return T.QType(_units.dim(T=-1), _units.ANGULAR_VELOCITY)
    if fn == "peak_accel":
        return T.QType(_units.dim(T=-2))
    if fn == "joint_path":
        checked = __import__('daponte.std_mechanics', fromlist=['ret_type']).ret_type(ck, "fk", bound, e)  # reuses robot/angle-count checks
        if T.is_error(checked):
            return T.ERROR
        robot: T.RobotType = bound["robot"][1]  # type: ignore[assignment]
        return T.TrajectoryType(robot.base, robot.joints)
    if fn == "at":
        return T.OpaqueType("Placement")
    if fn == "conflict":
        pt, lt = bound["paths"][1], bound["placements"][1]
        if not (isinstance(pt, T.ArrayType) and isinstance(pt.elem, T.TrajectoryType)):
            ck.diags.error("TYPE_MISMATCH", "paths must be a list of paths", bound["paths"][0].span)
            return T.ERROR
        if not (isinstance(lt, T.ArrayType) and getattr(lt.elem, "kind", "") == "Placement"):
            ck.diags.error("TYPE_MISMATCH", "placements must be a list of motion.at(...)", bound["placements"][0].span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    if fn == "joint_waypoints":
        robot_t: T.RobotType = bound["robot"][1]  # type: ignore[assignment]
        wt, tt = bound["waypoints"][1], bound["times"][1]
        ok_w = isinstance(wt, T.ArrayType) and (isinstance(wt.elem, T.JointVectorType) or (
            isinstance(wt.elem, T.ArrayType) and isinstance(wt.elem.elem, T.QType) and wt.elem.elem.kind == _units.ANGLE))
        if not ok_w:
            ck.diags.error("TYPE_MISMATCH", f"waypoints must be a list of joint-angle lists, found {wt}",
                           bound["waypoints"][0].span)
            return T.ERROR
        if not (isinstance(tt, T.ArrayType) and isinstance(tt.elem, T.QType) and tt.elem.dim == _units.dim(T=1)):
            ck.diags.error("TYPE_MISMATCH", f"times must be a list of times, found {tt}", bound["times"][0].span)
            return T.ERROR
        return T.TrajectoryType(robot_t.base, robot_t.joints)
    path: T.TrajectoryType = bound["path"][1]  # type: ignore[assignment]
    zone_types = []
    if "zone" in bound:
        zone_types.append(bound["zone"])
    if "zones" in bound and isinstance(bound["zones"][0].value, ArrayLit):
        zone_types += [(bound["zones"][0], ck.node_types.get(id(i))) for i in bound["zones"][0].value.items]
    for arg, zt in zone_types:
        if isinstance(zt, T.ZoneType) and zt.frame is not path.base:
            ck.diags.error("FRAME_MISMATCH", f"this keep-out zone is in '{zt.frame.name}', but the "  # type: ignore[attr-defined]
                             f"trajectory is in '{path.base.name}'", arg.span)  # type: ignore[attr-defined]
            return T.ERROR
    if fn == "tool_at":
        return T.FramedType("Point", path.base)
    if fn == "min_clearance":
        return T.QType(_units.dim(L=1))
    if fn == "clear_of":
        return T.BOOL
    return path  # verify


def budget(fn: str, a: dict, step: float) -> None:
    """Work a check cannot finish (item 179b): a path sampled more than a million times, or a robot reaching more
    than 100 m whose bodies are sampled every 5 mm against keep-out zones."""
    from .std_mechanics import max_reach

    paths = (list(a["paths"]) if fn == "conflict"
             else [a["path"]] if fn in ("collision_check", "min_clearance", "clear_of", "verify") else [])
    zoned = (fn in ("min_clearance", "clear_of", "keepout_reach")
             or (fn in ("plan", "collision_check", "verify") and len(list(a.get("zones") or [])) > 0))
    robots = [a["robot"]] if fn in ("plan", "keepout_reach") else [p.robot for p in paths]
    if any(p.duration / step > 1e6 for p in paths):
        raise MechError("EVAL_BUDGET_EXCEEDED", "this path would be sampled more than 1000000 times (its duration over the step); give a larger step:")
    if zoned and any(max_reach(r) > 100.0 for r in robots):
        raise MechError("EVAL_BUDGET_EXCEEDED", "this robot reaches more than 100 m, and its bodies are sampled every 5 mm against the keep-out zones: too many points to check")


def call(ev, fn: str, e, env, owner):
    from . import std_mechanics as mech
    from .evaluator import (MECH_OPS, Q, Vec3, _fail, qadd, qmul)  # noqa: F401
    from dataclasses import replace  # noqa: F401
    from . import units  # noqa: F401
    from . import std_motion as mo

    a = ev._bind_std(mo.SIGNATURES[fn], e, env, owner)
    step = a["step"].n if "step" in a else mo.DEFAULT_STEP_S  # type: ignore[union-attr]
    try:
        budget(fn, a, step)
        if fn == "keepout_of":
            margin = a["margin"].n if "margin" in a else 0.0  # type: ignore[union-attr]
            label = owner.qualified if owner is not None else "zone"
            return mo.zone_of(a["part"], a["frame"], margin, label, tuple(a.get("ignore") or ()))  # type: ignore[arg-type]
        if fn == "plan":
            from .evaluator import ResVal
            traj, msg = mo.plan(a["robot"], [x.n for x in a["start"]], [x.n for x in a["goal"]],  # type: ignore[union-attr,arg-type]
                                a["duration"].n, list(a.get("zones") or []), a.get("self_collision", True) is not False,  # type: ignore[union-attr,arg-type]
                                int(a["seed"].n) if "seed" in a else 1,  # type: ignore[union-attr]
                                max(1, min(int(a["budget"].n) if "budget" in a else 3000, 50000)))  # type: ignore[union-attr]
            return ResVal(True, traj) if traj is not None else ResVal(False, msg)
        if fn == "collision_check":
            return mo.collision_check(a["path"], list(a.get("zones") or []), a.get("self_collision", True) is not False,  # type: ignore[arg-type]
                                      step)
        if fn == "keepout":
            c: Vec3 = a["center"]  # type: ignore[assignment]
            margin = a["margin"].n if "margin" in a else 0.0  # type: ignore[union-attr]
            half = tuple(s.n / 2 + margin for s in a["size"])  # type: ignore[union-attr]
            label = owner.qualified if owner is not None else "zone"
            ignore = tuple(a.get("ignore") or ())  # type: ignore[arg-type]
            return mo.ZoneVal(c.frame, tuple(x.n for x in c.xyz), half, label, ignore)  # type: ignore[arg-type]
        if fn == "line":
            return mo.line(a["robot"], [x.n for x in a["start"]], tuple(c.n for c in a["to"].xyz),  # type: ignore[union-attr]
                           a["duration"].n, a["spacing"].n if "spacing" in a else mo.LINE_SPACING_M,  # type: ignore[union-attr]
                           a["max_speed"].n if "max_speed" in a else None, bool(a.get("keep_axis")))  # type: ignore[union-attr]
        if fn == "retime":
            return mo.retime(a["path"], a["max_speed"].n, a["max_accel"].n,  # type: ignore[union-attr,arg-type]
                             a["max_jerk"].n if "max_jerk" in a else None)  # type: ignore[union-attr]
        if fn == "dynamic_check":
            n = int(a["samples"].n) if "samples" in a else 200  # type: ignore[union-attr]
            return mo.dynamic_check(a["path"], a["payload"].n if "payload" in a else 0.0,  # type: ignore[union-attr,arg-type]
                                    a.get("duty") or "continuous", max(1, min(n, 20000)))  # type: ignore[arg-type]
        if fn in ("peak_speed", "peak_accel"):
            v, acc = mo.peaks(a["path"])  # type: ignore[arg-type]
            if fn == "peak_speed":
                return Q(v, units.dim(T=-1), units.ANGULAR_VELOCITY, units.parse("deg/s"))
            if math.isinf(acc):
                raise mo.MechError("MOTION_UNBOUNDED", "this path has linear timing: it starts and stops instantly, "
                                   "so its peak acceleration is unbounded", help="use motion.retime(...) first")
            return Q(acc, units.dim(T=-2), None, units.parse("rad/s^2"))
        if fn == "straightness":
            n = int(a["samples"].n) if "samples" in a else 200  # type: ignore[union-attr]
            return Q(mo.straightness(a["path"], max(1, min(n, 20000))), units.dim(L=1), None,  # type: ignore[arg-type]
                     units.lookup("mm"))
        if fn == "keepout_reach":
            return mo.keepout_reach(a["robot"], a["zone"], int(a["samples"].n) if "samples" in a else 2000,  # type: ignore[union-attr]
                                    int(a["seed"].n) if "seed" in a else 1)  # type: ignore[union-attr]
        if fn == "at":
            from .std_mobile import AtVal
            return AtVal(*(a[k].n if k in a else 0.0 for k in ("x", "y", "z", "yaw")))
        if fn == "conflict":
            from .std_mobile import conflict
            from .std_test import TestVal
            paths, places = list(a["paths"]), list(a["placements"])
            if len(paths) != len(places) or len(paths) < 2:
                raise mech.MechError("MOTION_WAYPOINTS_INVALID", "give two or more paths and one placement for each")
            status, msg = conflict(paths, places, a["step"].n if "step" in a else DEFAULT_STEP_S)
            return TestVal(status, msg)
        if fn == "joint_waypoints":
            robot = a["robot"]
            wps = [[x.n for x in (w.values if hasattr(w, "values") else w)] for w in a["waypoints"]]  # type: ignore[union-attr]
            ts = [t.n for t in a["times"]]  # type: ignore[union-attr]
            n = len(robot.movable)  # type: ignore[union-attr]
            if len(wps) != len(ts) or len(wps) < 2 or any(len(w) != n for w in wps):
                raise mech.MechError("MOTION_WAYPOINTS_INVALID", f"need two or more waypoints of {n} joint values, "
                                     f"one time each (got {len(wps)} waypoints, {len(ts)} times)")
            if any(b <= a_ for a_, b in zip(ts, ts[1:])):
                raise mech.MechError("MOTION_WAYPOINTS_INVALID", "waypoint times must increase")
            for i, w in enumerate(wps, 1):
                for j, v in zip(robot.movable, w):  # type: ignore[union-attr]
                    if not (j.lower.n - 1e-9 <= v <= j.upper.n + 1e-9):
                        raise mech.MechError("JOINT_LIMIT", f"waypoint {i}: {j.name} is outside its limits")
            rel = [t - ts[0] for t in ts]
            return mo.TrajVal(robot, wps[0], wps[-1], rel[-1], wps, "replay", "recorded", rel)  # type: ignore[arg-type]
        if fn == "joint_path":
            speed = a["max_speed"].n if "max_speed" in a else None  # type: ignore[union-attr]
            return mo.joint_path(a["robot"], list(a["start"]), list(a["goal"]),  # type: ignore[arg-type]
                                 a["duration"].n, speed,  # type: ignore[union-attr]
                                 a["max_linear_speed"].n if "max_linear_speed" in a else None)  # type: ignore[union-attr]
        path: mo.TrajVal = a["path"]  # type: ignore[assignment]
        if fn == "tool_at":
            q = path.q_at(a["t"].n)  # type: ignore[union-attr]
            tip = mech.fk_float(path.robot, q)
            mm = units.lookup("mm")
            return Vec3("Point", path.robot.base, tuple(Q(x, units.dim(L=1), None, mm) for x in tip))  # type: ignore[arg-type]
        if fn in ("min_clearance", "clear_of"):
            dist = mo.scan(path, a["zone"], step)[0]  # type: ignore[arg-type]
            if fn == "clear_of":
                return dist >= 0
            return Q(dist, units.dim(L=1), None, units.lookup("mm"))
        return mo.verify(path, list(a["zones"]), step)  # type: ignore[arg-type]
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
