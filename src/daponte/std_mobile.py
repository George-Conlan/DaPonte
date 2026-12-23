"""Mobile manipulators and shared workspaces (roadmap item 122d).

    export const picker = kin.mobile(drive: base.chassis, arm: arm.robot, mount: [100 mm, 0 mm, 250 mm],
                                     base_com_height: 120 mm);
    export const steady = kin.tip_check(picker, q, payload: 500 g, accel: 1.5 [m/s^2]);   // pass / fail, margin
    export const where = kin.place_base(picker, target: [1.2 m, 0.4 m, 0.6 m]);           // base pose + arm angles
    export const shared = motion.conflict(paths: [left.reach, right.reach],
                                          placements: [motion.at(x: 0 m, y: 0.3 m), motion.at(x: 0 m, y: -0.3 m, yaw: 180 deg)]);

Tip-over: the base's mass sits at its centre at `base_com_height`, the arm's links where forward kinematics puts
them, and the payload at the tool. The support polygon is the wheels' contact rectangle. Accelerating the base
moves the effective pivot point back by h a / g (h: the centre of mass height), so the check is made with the
worst acceleration in each direction. Shared workspaces: every robot's links are capsules placed in one floor
frame; their closest approach over time is checked, bounded between samples by how far any body can move.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

G = 9.80665


@dataclass
class MobileVal:
    drive: object
    arm: object  # RobotVal
    mount: tuple  # m, arm base in the drive's body frame (x forward, z up from the floor)
    base_h: float  # m, height of the base's own centre of mass

    def report(self) -> str:
        return (f"{self.arm_names()} arm on a {self.drive.kind} base, mounted at "
                f"{tuple(round(c * 1000, 3) for c in self.mount)} mm")

    def arm_names(self) -> str:
        return f"{len(self.arm.movable)}-joint"

    def daponte_member(self, name: str):
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"MobileManipulator({self.report()})"

    def daponte_key(self):
        from .evaluator import value_key

        return (self.drive.daponte_key(), value_key(self.arm), self.mount, self.base_h)


def _arm_masses(m: MobileVal, q: list, payload: float) -> list:
    """(point in the base frame, mass) for every arm link and the payload."""
    from .std_mechanics import advance, fk_float, _mv

    out = []
    o, R = (0.0, 0.0, 0.0), ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    for j, v in zip(m.arm.joints, m.arm.expand(q)):
        o, R = advance(j, v or 0.0, o, R)
        com = tuple(a + b for a, b in zip(o, _mv(R, tuple(c.n for c in j.com))))
        out.append((tuple(a + b for a, b in zip(com, m.mount)), j.mass.n))
    if payload:
        tip = fk_float(m.arm, q)
        out.append((tuple(a + b for a, b in zip(tip, m.mount)), payload))
    return out


def tip_check(m: MobileVal, q: list, payload: float, accel: float) -> tuple[str, str, float]:
    from .std_mechanics import check_limits

    check_limits(m.arm, [_Q(v) for v in q])
    pts = [((0.0, 0.0, m.base_h), m.drive.mass)] + _arm_masses(m, q, payload)
    total = sum(w for _, w in pts)
    c = tuple(sum(p[i] * w for p, w in pts) / total for i in range(3))
    xs = [x for x, _ in m.drive.positions()]
    ys = [y for _, y in m.drive.positions()]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    if x1 - x0 < 1e-9:  # a two-wheel differential base: assume casters at +-wheelbase/2, else +-track/2
        half = (m.drive.wheelbase or m.drive.track) / 2
        x0, x1 = -half, half
    shift = c[2] * accel / G  # braking or accelerating moves the effective pivot point by h a / g
    worst = []
    for name, (px, py) in (("forward", (c[0] - shift, c[1])), ("backward", (c[0] + shift, c[1])),
                           ("sideways", (c[0], c[1] + shift)), ("sideways", (c[0], c[1] - shift))):
        margin = min(px - x0, x1 - px, py - y0, y1 - py)
        worst.append((margin, name))
    margin, how = min(worst)
    msg = (f"centre of mass at ({c[0] * 1000:.4g}, {c[1] * 1000:.4g}, {c[2] * 1000:.4g}) mm over a "
           f"{(x1 - x0) * 1000:.4g} x {(y1 - y0) * 1000:.4g} mm wheel base; with {accel:g} m/s^2 the closest edge is "
           f"{abs(margin) * 1000:.3g} mm {'away' if margin > 0 else 'PAST the edge'} ({how}); total {total:.3g} kg; "
           "rigid base, flat floor, payload at the tool")
    return ("pass" if margin > 0 else "fail"), msg, margin


def _Q(v: float):
    from . import units
    from .evaluator import Q

    return Q(v, units.DIMLESS, units.ANGLE)


@dataclass
class PlacementVal:
    x: float
    y: float
    heading: float
    q: list
    travel: float

    def daponte_member(self, name: str):
        from . import units
        from .evaluator import Q

        if name in ("x", "y", "travel"):
            return Q(getattr(self, name), units.dim(L=1), None, units.parse("mm"))
        if name == "heading":
            return Q(self.heading, units.DIMLESS, units.ANGLE, units.parse("deg"))
        if name == "q":
            return [Q(v, units.DIMLESS, units.ANGLE, units.parse("deg")) for v in self.q]
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return (f"BasePlacement(drive {self.travel * 1000:.4g} mm to ({self.x * 1000:.4g}, {self.y * 1000:.4g}) mm "
                f"facing {math.degrees(self.heading):.4g} deg)")

    def daponte_key(self):
        return (round(self.x, 9), round(self.y, 9), round(self.heading, 9))


def place_base(m: MobileVal, target: tuple, step: float = 0.01) -> PlacementVal:
    """The least base travel, driving straight toward the target, after which the arm reaches it."""
    from .std_mechanics import MechError, solve

    heading = math.atan2(target[1], target[0])
    dist = math.hypot(target[0], target[1])
    k = 0
    last = None
    while k * step <= dist + 1e-9:
        d = k * step
        bx, by = d * math.cos(heading), d * math.sin(heading)
        dx, dy = target[0] - bx, target[1] - by
        c, s = math.cos(-heading), math.sin(-heading)
        local = (c * dx - s * dy - m.mount[0], s * dx + c * dy - m.mount[1], target[2] - m.mount[2])
        try:
            q = solve(m.arm, last, target=local)
            return PlacementVal(bx, by, heading, list(q), d)
        except MechError as err:
            last = None
            if err.code == "IK_UNREACHABLE" and math.hypot(local[0], local[1]) < 1e-9:
                break
        k += 1
    raise MechError("IK_UNREACHABLE", f"no base position on the straight line toward the target lets the arm reach it "
                    f"(target height {target[2] * 1000:.4g} mm, arm mounted at {m.mount[2] * 1000:.4g} mm)",
                    help="check the target's height against the arm's reach")


# ------------------------------------------------------------------ shared workspaces


@dataclass
class AtVal:
    x: float
    y: float
    z: float
    yaw: float

    def apply(self, p: tuple) -> tuple:
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        return (self.x + c * p[0] - s * p[1], self.y + s * p[0] + c * p[1], self.z + p[2])

    def daponte_fmt(self) -> str:
        return f"Placement({self.x:g}, {self.y:g}, {self.z:g} m, yaw {math.degrees(self.yaw):g} deg)"

    def daponte_key(self):
        return (self.x, self.y, self.z, self.yaw)


def conflict(paths: list, placements: list, step: float) -> tuple[str, str]:
    from .std_mechanics import max_reach
    from .std_motion import segment_distance, segments

    duration = max(p.duration for p in paths)
    n = max(1, int(math.ceil(duration / step)))
    reach = [max_reach(p.robot) for p in paths]
    worst = math.inf
    closest = (math.inf, "", 0.0)
    prev = [None] * len(paths)
    for k in range(n + 1):
        t = duration * k / n
        segs, moves = [], []
        for i, (p, at) in enumerate(zip(paths, placements)):
            q = p.q_at(min(t, p.duration))
            qn = p.q_at(min(duration * min(k + 1, n) / n, p.duration))
            mv = sum(abs(a - b) for a, b in zip(q, qn)) * reach[i]
            if prev[i] is not None:
                mv = max(mv, sum(abs(a - b) for a, b in zip(q, prev[i])) * reach[i])
            prev[i] = q
            moves.append(mv)
            segs.append([(name, at.apply(a), at.apply(b), r) for name, a, b, r in segments(p.robot, q)])
        for i in range(len(paths)):
            for j in range(i + 1, len(paths)):
                for ni, a1, b1, r1 in segs[i]:
                    for nj, a2, b2, r2 in segs[j]:
                        d = segment_distance(a1, b1, a2, b2) - r1 - r2
                        if d < 0:
                            return "fail", (f"robots {i + 1} and {j + 1} collide at t = {t:.4g} s: robot {i + 1}'s {ni} and "
                                            f"robot {j + 1}'s {nj} overlap by {-d * 1000:.3g} mm")
                        if d < closest[0]:
                            closest = (d, f"robot {i + 1}'s {ni} and robot {j + 1}'s {nj}", t)
                        worst = min(worst, d - moves[i] - moves[j])
    near = f"closest {closest[0] * 1000:.3g} mm ({closest[1]}, t = {closest[2]:.3g} s)"
    method = f"{n + 1} samples every {duration / n * 1000:.3g} ms; links as capsules"
    if worst > 0:
        return "pass", f"pass (bounded): no contact for the whole motion; {near}; {method}, clearance larger than the motion between samples"
    return "pass", f"pass (sampled): no contact at any sample; {near}; {method}; not a guarantee between samples"
