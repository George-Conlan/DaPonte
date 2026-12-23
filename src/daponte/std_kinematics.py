"""std.kinematics: robots that branch (roadmap item 114): legs on a body, arms on a torso, fingers on a palm.

    @mechanics module spider {
        import std.mechanics as mech;
        import std.kinematics as kin;
        const coxa = mech.revolute("hip", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -60 deg, upper: 60 deg, mass: 20 g);
        ...
        export const robot = kin.tree(base: body, branches: [
            kin.branch("front_left", mount: [60 mm, 40 mm, 0 mm], joints: [coxa, femur, tibia], tool: [0 mm, 0 mm, -80 mm]),
            kin.branch("front_right", mount: [60 mm, -40 mm, 0 mm], rotate: rot_z(180 deg), joints: [...], tool: [...]),
        ]);
        export const feet = kin.tips(robot, q);             // one point per branch, in the base frame
        export const reach = kin.ik(robot, "front_left", point(...), q);   // that leg only; the rest stay at q
        export const hold = kin.gravity_torques(robot, q);  // loads carried across branches
    }

A tree is a set of named branches. Each branch is a serial chain (the same `mech.revolute/fixed` joints as
`mech.chain`) mounted on the base (`parent: "base"`, the default) or on another, earlier branch's tool frame,
at `mount` and optionally turned by `rotate`. A joint vector lists every movable joint, branch by branch, in
the order the branches are written; joints are named "<branch>.<joint>". This version takes revolute and
fixed joints; the base is fixed (floating bases come with roadmap item 115).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T
from . import units
from .std_mechanics import AXES, MechError, RobotVal, _mm, _mv, _rot, advance

IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


@dataclass
class BranchVal:
    name: str
    parent: str  # "base" or an earlier branch
    mount: tuple  # metres, in the parent frame
    rotate: tuple  # 3x3 floats, parent <- branch
    joints: list  # JointVal
    tool: tuple  # Q lengths, in the last link's frame

    def daponte_fmt(self) -> str:
        return f"Branch({self.name} on {self.parent}: {', '.join(j.name for j in self.joints)})"

    def daponte_key(self):
        return (self.name, self.parent, self.mount, self.rotate, tuple(j.name for j in self.joints),
                tuple(c.n for c in self.tool))


@dataclass
class TreeVal:
    base: object  # frame Symbol
    branches: list  # BranchVal, parents before children
    body_mass: float = 0.0  # kg: the base body itself (the torso), for whole-robot balance
    body_com: tuple = (0.0, 0.0, 0.0)  # m, in the base frame

    def chain(self, b: BranchVal) -> RobotVal:
        return RobotVal(self.base, b.joints, b.tool)

    @property
    def movable(self) -> list:
        return [(b, j) for b in self.branches for j in b.joints if j.kind != "fixed"]

    @property
    def names(self) -> list:
        return [f"{b.name}.{j.name}" for b, j in self.movable]

    def split(self, q: list) -> dict:
        """Joint values per branch name (floats, radians)."""
        out, it = {}, iter(q)
        for b in self.branches:
            out[b.name] = [next(it) for j in b.joints if j.kind != "fixed"]
        return out

    def frames(self, q: list) -> dict:
        """Per branch: (mount origin, mount R, [(joint, origin, R) after each joint], tool origin, tool R)."""
        per = self.split(q)
        out: dict = {}
        for b in self.branches:
            if b.parent == "base":
                o, R = (0.0, 0.0, 0.0), IDENTITY
            else:
                o, R = out[b.parent][3], out[b.parent][4]
            o = tuple(a + d for a, d in zip(o, _mv(R, b.mount)))
            R = _mm(R, b.rotate)
            mo, mR = o, R
            steps = []
            vals = iter(per[b.name])
            for j in b.joints:
                v = 0.0 if j.kind == "fixed" else next(vals)
                o, R = advance(j, v, o, R)
                steps.append((j, o, R))
            tip = tuple(a + d for a, d in zip(o, _mv(R, tuple(c.n for c in b.tool))))
            out[b.name] = (mo, mR, steps, tip, R)
        return out

    def check_limits(self, q: list) -> None:
        for (b, j), v in zip(self.movable, q):
            if not (j.lower.n - 1e-12 <= v <= j.upper.n + 1e-12):
                raise MechError("JOINT_LIMIT", f"joint '{b.name}.{j.name}' at {math.degrees(v):.4g}° is outside its "
                                f"limits [{math.degrees(j.lower.n):.4g}°, {math.degrees(j.upper.n):.4g}°]")

    def descendants(self, name: str) -> list:
        out, todo = [], [name]
        while todo:
            n = todo.pop()
            for b in self.branches:
                if b.parent == n:
                    out.append(b.name)
                    todo.append(b.name)
        return out

    def report(self) -> str:
        return "; ".join(f"{b.name} on {b.parent}: {len(b.joints)} joints" for b in self.branches)

    def daponte_member(self, name: str):
        if name == "joints":
            return len(self.movable)
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Tree({self.report()})"

    def daponte_key(self):
        from .evaluator import value_key

        return ("tree", tuple((b.daponte_key(), tuple(value_key(j) for j in b.joints)) for b in self.branches))


def gravity_torques(tree: TreeVal, q: list, g: float = 9.80665) -> list:
    """Torque each movable joint must supply to hold the pose (N m): every link after it in its branch and
    every link of the branches mounted beyond it."""
    tree.check_limits(q)
    fr = tree.frames(q)
    loads = {}  # branch -> [(com point, mass)] for each link
    for b in tree.branches:
        mo, mR, steps, tip, R = fr[b.name]
        loads[b.name] = [(tuple(a + d for a, d in zip(o, _mv(Rj, tuple(c.n for c in j.com)))), j.mass.n)
                         for j, o, Rj in steps]
    out = []
    for b in tree.branches:
        steps = fr[b.name][2]
        below = [p for d in tree.descendants(b.name) for p in loads[d]]
        for i, (j, o, Rj) in enumerate(steps):
            if j.kind == "fixed":
                continue
            axis = _mv(Rj, AXES[j.axis])
            total = 0.0
            for point, mass in loads[b.name][i:] + below:
                r = tuple(p - c for p, c in zip(point, o))
                f = (0.0, 0.0, -mass * g)
                torque = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
                total += sum(a * t for a, t in zip(axis, torque))
            out.append(-total)
    return out


def foot_loads(tree: TreeVal, q: list, stance: list, g: float = 9.80665) -> dict:
    """Vertical force (N) on each stance foot holding the robot still: the least-squares share that balances the
    weight and its moment about the centre of mass (statically indeterminate with more than three feet, so the
    smallest set of forces that balances it). A foot that would have to pull is an error: the robot tips."""
    fr = tree.frames(q)
    for name in stance:
        if name not in fr:
            raise MechError("KIN_TREE_INVALID", f"the tree has no branch '{name}'")
    if len(stance) < 3:
        raise MechError("KIN_STANCE_INVALID", f"{len(stance)} feet down cannot hold the body up without tipping",
                        help="list at least three stance branches")
    c, total = com(tree, q)
    w = total * g
    pts = [fr[n][3] for n in stance]
    rows = [[1.0] * len(pts), [p[0] for p in pts], [p[1] for p in pts]]
    rhs = [w, w * c[0], w * c[1]]
    aat = [[sum(a * b for a, b in zip(r1, r2)) for r2 in rows] for r1 in rows]
    det = (aat[0][0] * (aat[1][1] * aat[2][2] - aat[1][2] * aat[2][1])
           - aat[0][1] * (aat[1][0] * aat[2][2] - aat[1][2] * aat[2][0])
           + aat[0][2] * (aat[1][0] * aat[2][1] - aat[1][1] * aat[2][0]))
    if abs(det) < 1e-18:
        raise MechError("KIN_STANCE_INVALID", "the stance feet are in a line, so they cannot balance the body")
    inv = [[0.0] * 3 for _ in range(3)]
    for i in range(3):
        for j in range(3):
            m = [[aat[r][k] for k in range(3) if k != i] for r in range(3) if r != j]
            inv[i][j] = ((-1) ** (i + j)) * (m[0][0] * m[1][1] - m[0][1] * m[1][0]) / det
    lam = [sum(inv[i][j] * rhs[j] for j in range(3)) for i in range(3)]
    forces = {n: sum(rows[k][i] * lam[k] for k in range(3)) for i, n in enumerate(stance)}
    pulling = [n for n, f in forces.items() if f < -1e-9]
    if pulling:
        raise MechError("KIN_STANCE_INVALID", f"to stay up the robot would need {', '.join(pulling)} to pull on the "
                        "floor: its centre of mass is outside these feet", help="add stance legs or move the body")
    return forces


def stance_torques(tree: TreeVal, q: list, stance: list, dynamic: float = 1.0, g: float = 9.80665) -> list:
    """Torque each movable joint must supply (N m) with the stance feet carrying the robot: each stance foot's share
    of the weight (times `dynamic`, for the load swings of stepping) pushing up through its leg, plus the weight of
    the links beyond each joint. Swing legs hold only their own links."""
    tree.check_limits(q)
    forces = foot_loads(tree, q, stance, g)
    hanging = gravity_torques(tree, q, g)
    fr = tree.frames(q)
    out, k = [], 0
    for b in tree.branches:
        mo, mR, steps, tip, R = fr[b.name]
        f_up = forces.get(b.name, 0.0) * dynamic
        for j, o, Rj in steps:
            if j.kind == "fixed":
                continue
            axis = _mv(Rj, AXES[j.axis])
            r = tuple(p - c for p, c in zip(tip, o))
            reaction = r[0] * f_up * axis[1] - r[1] * f_up * axis[0]  # axis . (r x (0, 0, f_up))
            out.append(hanging[k] - reaction)
            k += 1
    return out


def stance_check(tree: TreeVal, q: list, stance: list, dynamic: float, duty: str):
    """Every joint's stance torque against its motor (continuous or peak, through its transmission)."""
    from .std_mechanics import TransmissionVal
    from .std_test import TestVal

    need = stance_torques(tree, q, stance, dynamic)
    lines, statuses, worst = [], [], None
    for (b, j), t in zip(tree.movable, need):
        name = f"{b.name}.{j.name}"
        if j.motor is None:
            statuses.append("unknown" if abs(t) > 1e-9 else "pass")
            lines.append(f"? {name}: needs {abs(t):.4g} N·m but has no motor model")
            continue
        motor_t = j.motor.continuous if duty == "continuous" else j.motor.peak
        if motor_t is None:
            statuses.append("unknown")
            lines.append(f"? {name}: the motor has no {duty} torque")
            continue
        tr = j.transmission or TransmissionVal(1.0, 1.0)
        have = motor_t.n * tr.ratio * tr.efficiency
        sf = have / abs(t) if abs(t) > 1e-12 else math.inf
        statuses.append("pass" if sf >= 1 else "fail")
        if worst is None or sf < worst[1]:
            worst = (name, sf, abs(t), have)
        if sf < 1:
            lines.append(f"✗ {name}: needs {abs(t):.4g} N·m, has {have:.4g} N·m ({duty}), safety factor {sf:.2f}")
    overall = "fail" if "fail" in statuses else ("unknown" if "unknown" in statuses else "pass")
    head = (f"stance torques ({duty}, {len(stance)} feet down, x{dynamic:g} dynamic): {overall}")
    if worst is not None:
        head += f"; tightest {worst[0]}: needs {worst[2]:.4g} N·m of {worst[3]:.4g} N·m, safety factor {worst[1]:.2f}"
    head += "; assumes a still pose, rigid links, the least-squares share of the weight among the feet"
    return TestVal(overall, head + ("\n" + "\n".join(lines) if lines else ""))


def joint_keepout(tree: TreeVal, samples: list, joint: str, other: str, rule: list, when: str, keep: str):
    """Every branch with both joints, at every (time, q) sample: where `joint` is past a row's bound (`when`: "below"
    or "above"), `other` must keep to the row's limit (`keep`: "at_least" or "at_most"); the strictest row applies."""
    from .std_test import TestVal

    legs = [b for b in tree.branches if any(j.name == joint for j in b.joints) and any(j.name == other
                                                                                         for j in b.joints)]
    if not legs:
        raise MechError("KIN_TREE_INVALID", f"no branch has both a '{joint}' and an '{other}' joint")
    names = tree.names
    worst = None
    for t, q in samples:
        for b in legs:
            a = q[names.index(f"{b.name}.{joint}")]
            o = q[names.index(f"{b.name}.{other}")]
            for bound, limit in rule:
                applies = a < bound if when == "below" else a > bound
                ok = o >= limit - 1e-12 if keep == "at_least" else o <= limit + 1e-12
                if applies and not ok:
                    over = abs(o - limit)
                    if worst is None or over > worst[0]:
                        worst = (over, t, b.name, a, o, bound, limit)
    what = f"{joint}-{other} keep-out over {len(samples)} sample(s) of {len(legs)} leg(s)"
    if worst is None:
        return TestVal("pass", f"{what}: clear")
    over, t, leg, a, o, bound, limit = worst
    at = f" at t = {t:.3g} s" if t is not None else ""
    return TestVal("fail", f"{what}: {leg}{at} has {joint} {math.degrees(a):.4g} deg ({when} "
                   f"{math.degrees(bound):.4g}), so {other} must be {keep.replace('_', ' ')} "
                   f"{math.degrees(limit):.4g} deg, but is {math.degrees(o):.4g} deg")


def com(tree: TreeVal, q: list) -> tuple[tuple, float]:
    """Whole-robot centre of mass (base frame, m) and total mass (kg)."""
    fr = tree.frames(q)
    total = tree.body_mass
    acc = [c * tree.body_mass for c in tree.body_com]
    for b in tree.branches:
        for j, o, Rj in fr[b.name][2]:
            p = tuple(a + d for a, d in zip(o, _mv(Rj, tuple(c.n for c in j.com))))
            total += j.mass.n
            acc = [x + j.mass.n * c for x, c in zip(acc, p)]
    if total <= 0:
        raise MechError("KIN_TREE_INVALID", "the robot has no mass; give the joints' masses and the body_mass")
    return tuple(x / total for x in acc), total


def _hull(pts: list) -> list:
    pts = sorted(set(pts))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _seg_dist(p, a, b) -> float:
    ab = (b[0] - a[0], b[1] - a[1])
    t = ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / max(ab[0] ** 2 + ab[1] ** 2, 1e-30)
    t = min(1.0, max(0.0, t))
    return math.hypot(p[0] - a[0] - t * ab[0], p[1] - a[1] - t * ab[1])


@dataclass
class StabilityVal:
    margin: float  # m: distance from the centre of mass to the support polygon's edge (negative: outside)
    com: tuple
    stance: list
    polygon: list
    ground_spread: float  # m: how far the stance feet are from one level plane

    @property
    def stable(self) -> bool:
        return self.margin > 0 and len(self.polygon) >= 3

    def report(self) -> str:
        where = "inside" if self.margin > 0 else "outside"
        out = (f"centre of mass {where} the support polygon of {', '.join(self.stance)} by {abs(self.margin) * 1000:.3g} mm"
               + ("" if len(self.polygon) >= 3 else "; fewer than three feet make no support area"))
        if self.ground_spread > 1e-3:
            out += f"; the stance feet are {self.ground_spread * 1000:.3g} mm from one level plane (uneven ground assumed)"
        return out + "; static, body level, gravity along -z"

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "margin":
            return Q(self.margin, units.dim(L=1), None, units.parse("mm"))
        if name == "stable":
            return self.stable
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Stability({self.report()})"

    def daponte_key(self):
        return (round(self.margin, 12), tuple(self.stance))


def stability(tree: TreeVal, q: list, stance: list) -> StabilityVal:
    tree.check_limits(q)
    fr = tree.frames(q)
    unknown = [s for s in stance if s not in fr]
    if unknown:
        raise MechError("KIN_TREE_INVALID", f"the tree has no branch {', '.join(unknown)}")
    feet = [fr[s][3] for s in stance]
    c, _ = com(tree, q)
    zs = [f[2] for f in feet]
    poly = _hull([(f[0], f[1]) for f in feet])
    p = (c[0], c[1])
    if len(poly) < 3:
        margin = -min((math.hypot(p[0] - f[0], p[1] - f[1]) for f in feet), default=0.0)
        if len(poly) == 2:
            margin = -_seg_dist(p, poly[0], poly[1])
        return StabilityVal(margin, c, list(stance), poly, max(zs) - min(zs) if zs else 0.0)
    inside = all((poly[(i + 1) % len(poly)][0] - poly[i][0]) * (p[1] - poly[i][1])
                 - (poly[(i + 1) % len(poly)][1] - poly[i][1]) * (p[0] - poly[i][0]) >= 0 for i in range(len(poly)))
    d = min(_seg_dist(p, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))
    return StabilityVal(d if inside else -d, c, list(stance), poly, max(zs) - min(zs))


@dataclass
class SettleVal:
    duration: float
    tilt: float  # rad, body tilt at the end
    drop: float  # m, how far the body sank from where it started
    forces: list  # N, total normal force on each branch's foot
    weight: float  # N
    fell: bool
    engine: str

    @property
    def tipped(self) -> bool:
        return self.tilt > math.radians(5)

    def report(self) -> str:
        f = ", ".join(f"{n} {v:.3g} N" for n, v in self.forces)
        state = "FELL OVER" if self.fell else ("TIPPED" if self.tipped else "stood")
        return (f"{state} after {self.duration:g} s: tilt {math.degrees(self.tilt):.3g} deg, body sank "
                f"{self.drop * 1000:.3g} mm; foot forces {f or 'none'} (weight {self.weight:.3g} N); {self.engine}; "
                "rigid links, position servos, flat floor with friction 1")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "tilt":
            return Q(self.tilt, units.DIMLESS, units.ANGLE, units.parse("deg"))
        if name == "fell":
            return self.fell
        if name == "tipped":
            return self.tipped
        if name == "forces":
            return [Q(v, units.dim(M=1, L=1, T=-2), None, units.parse("N")) for _, v in self.forces]
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Settle({self.report()})"

    def daponte_key(self):
        return (self.duration, round(self.tilt, 9), tuple((n, round(v, 6)) for n, v in self.forces))


def settle(tree: TreeVal, q: list, duration: float, kp: float = 50.0) -> SettleVal:
    """Put the robot on a floor with a free-floating body, servos holding q, and let it settle (MuJoCo)."""
    import mujoco

    tree.check_limits(q)
    fr = tree.frames(q)
    low = min(fr[b.name][3][2] for b in tree.branches if not tree.descendants(b.name))
    xml = mjcf(tree, floating=True, height=-low + 0.002, kp=kp)
    m = mujoco.MjModel.from_xml_string(xml)
    d = mujoco.MjData(m)
    for name, a in zip(tree.names, q):
        jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, name)
        d.qpos[m.jnt_qposadr[jid]] = a
        d.ctrl[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, name + "_servo")] = a
    mujoco.mj_forward(m, d)
    z0 = float(d.qpos[2])
    for _ in range(int(round(duration / m.opt.timestep))):
        mujoco.mj_step(m, d)
    w, x, y, z = (float(c) for c in d.qpos[3:7])
    up_z = 1 - 2 * (x * x + y * y)  # body z axis, world z component
    tilt = math.acos(max(-1.0, min(1.0, up_z)))
    forces: dict = {}
    f6 = __import__("numpy").zeros(6)
    for i in range(d.ncon):
        c = d.contact[i]
        names = {mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g) or "" for g in (c.geom1, c.geom2)}
        foot = next((n[:-5] for n in names if n.endswith("_foot")), None)
        if foot is None:
            continue
        mujoco.mj_contactForce(m, d, i, f6)
        forces[foot] = forces.get(foot, 0.0) + float(f6[0])
    total_mass = float(sum(m.body_mass))
    tips = [b.name for b in tree.branches if not tree.descendants(b.name)]
    return SettleVal(duration, tilt, z0 - float(d.qpos[2]), [(n, forces.get(n, 0.0)) for n in tips],
                     total_mass * 9.80665, tilt > math.radians(30), f"MuJoCo {mujoco.__version__}")


@dataclass
class GaitVal:
    """A periodic walking gait: joint values over one cycle, with every sample checked."""

    tree: TreeVal
    phases: list  # groups of leg names that swing together, in turn
    stride: float  # m the body advances per cycle
    lift: float  # m
    cycle: float  # s
    heading: float  # rad, in the base xy plane
    times: list  # s within the cycle
    qs: list  # joint vectors (rad), one per time
    margins: list  # static stability margin per sample (m)
    problems: list  # text, empty when feasible
    min_margin: float

    @property
    def feasible(self) -> bool:
        return not self.problems

    @property
    def speed(self) -> float:
        return self.stride / self.cycle

    def report(self) -> str:
        groups = " | ".join(", ".join(g) for g in self.phases)
        head = (f"gait {groups}: stride {self.stride * 1000:.4g} mm per {self.cycle:g} s cycle ({self.speed * 1000:.3g} mm/s), "
                f"lift {self.lift * 1000:.3g} mm, duty factor {1 - 1 / len(self.phases):.3g}; ")
        if self.problems:
            return head + "INFEASIBLE: " + "; ".join(self.problems[:3]) + (f" (+{len(self.problems) - 3} more)"
                                                                          if len(self.problems) > 3 else "")
        return head + (f"every sample within joint limits and statically stable, smallest margin "
                       f"{min(self.margins) * 1000:.3g} mm (needed {self.min_margin * 1000:.3g} mm)")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "feasible":
            return self.feasible
        if name == "speed":
            return Q(self.speed, units.dim(L=1, T=-1), None, units.parse("mm/s"))
        if name == "margin":
            return Q(min(self.margins) if self.margins else 0.0, units.dim(L=1), None, units.parse("mm"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Gait({self.report()})"

    def daponte_key(self):
        return (tuple(tuple(g) for g in self.phases), self.stride, self.lift, self.cycle, self.heading,
                tuple(tuple(round(v, 9) for v in q) for q in self.qs))

    def q_at(self, t: float) -> list:
        t = t % self.cycle
        n = len(self.times)
        k = int(t / self.cycle * n) % n
        f = (t - self.times[k]) / (self.cycle / n)
        a, b = self.qs[k], self.qs[(k + 1) % n]
        return [x + f * (y - x) for x, y in zip(a, b)]


def gait(tree: TreeVal, stand: list, phases: list, stride: float, lift: float, cycle: float, heading: float,
         samples: int, min_margin: float) -> GaitVal:
    """Feet stroke backward in stance while the body advances, and arc forward in swing; IK per leg per sample."""
    tree.check_limits(stand)
    names = [n for g in phases for n in g]
    ends = {b.name for b in tree.branches if not tree.descendants(b.name)}
    bad = [n for n in names if n not in ends]
    if bad or len(set(names)) != len(names):
        raise MechError("GAIT_INVALID", ("legs must be end branches of the tree, each in one phase group: "
                                         + (f"not {', '.join(bad)}" if bad else "a leg is listed twice")))
    if len(phases) < 2:
        raise MechError("GAIT_INVALID", "a gait needs at least two phase groups (some legs stand while others swing)")
    G = len(phases)
    half = stride * (1 - 1 / G) / 2  # stance stroke is +half -> -half relative to the body
    d = (math.cos(heading), math.sin(heading))
    fr0 = tree.frames(stand)
    home = {n: fr0[n][3] for n in names}
    group_of = {n: i for i, g in enumerate(phases) for n in g}
    times, qs, margins, problems = [], [], [], []
    n_samples = max(samples, 4 * G)
    for k in range(n_samples):
        t = k * cycle / n_samples
        phase = t / cycle  # 0..1
        q = list(stand)
        stance = []
        for leg, g in group_of.items():
            start = g / G  # this group swings during [start, start + 1/G)
            u = (phase - start) % 1.0
            if u < 1 / G:  # swing: -half -> +half with a lift arc
                s_ = u * G
                off, up = -half + 2 * half * s_, lift * math.sin(math.pi * s_)
            else:  # stance: +half -> -half
                s_ = (u - 1 / G) / (1 - 1 / G)
                off, up = half - 2 * half * s_, 0.0
                stance.append(leg)
            target = (home[leg][0] + off * d[0], home[leg][1] + off * d[1], home[leg][2] + up)
            try:
                q = branch_ik(tree, leg, target, q)
            except MechError as err:
                problems.append(f"t = {t:.3g} s: {leg} cannot reach its foot target ({err})")
        times.append(t)
        qs.append(q)
        try:
            st = stability(tree, q, stance)
            margins.append(st.margin)
            if st.margin < min_margin:
                problems.append(f"t = {t:.3g} s: standing on {', '.join(stance)} the margin is "
                                f"{st.margin * 1000:.3g} mm, under {min_margin * 1000:.3g} mm")
        except MechError as err:
            problems.append(f"t = {t:.3g} s: {err}")
    return GaitVal(tree, [list(g) for g in phases], stride, lift, cycle, heading, times, qs, margins, problems,
                   min_margin)


@dataclass
class WalkVal:
    distance: float  # m along the heading
    expected: float  # m
    drift: float  # m sideways
    max_tilt: float  # rad
    fell: bool
    duration: float
    engine: str
    recording: str = ""  # the walk 25 times a second as CSV (walk_csv), written by daponte build

    def report(self) -> str:
        ratio = self.distance / self.expected if self.expected else 0.0
        state = "FELL OVER" if self.fell else "walked"
        return (f"{state}: {self.distance * 1000:.4g} mm along the heading in {self.duration:g} s ({ratio:.0%} of the "
                f"{self.expected * 1000:.4g} mm the gait commands{'; the feet slip' if ratio < 0.95 else ''}), sideways drift {self.drift * 1000:.3g} mm, "
                f"largest tilt {math.degrees(self.max_tilt):.3g} deg; {self.engine}; flat floor, friction 1, position servos")

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "distance":
            return Q(self.distance, units.dim(L=1), None, units.parse("mm"))
        if name == "fell":
            return self.fell
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Walk({self.report()})"

    def daponte_key(self):
        return (round(self.distance, 9), round(self.drift, 9), self.duration)


def walk(g, cycles: int, kp: float = 50.0) -> WalkVal:
    """Play a gait (periodic, `cycles` times) or a biped plan (once) on a free body above a floor."""
    import mujoco

    tree = g.tree
    q0 = g.qs[0]
    fr = tree.frames(q0)
    low = min(fr[b.name][3][2] for b in tree.branches if not tree.descendants(b.name))
    foot = getattr(g, "foot", None) if not isinstance(g, GaitVal) else None
    m = mujoco.MjModel.from_xml_string(mjcf(tree, floating=True, height=-low + (0.001 if foot else 0.002), kp=kp,
                                            foot=foot))
    d = mujoco.MjData(m)
    jids = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n) for n in tree.names]
    aids = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, n + "_servo") for n in tree.names]
    for j, a, v in zip(jids, aids, q0):
        d.qpos[m.jnt_qposadr[j]] = v
        d.ctrl[a] = v
    mujoco.mj_forward(m, d)
    for _ in range(int(0.5 / m.opt.timestep)):  # settle first
        mujoco.mj_step(m, d)
    x0, y0 = float(d.qpos[0]), float(d.qpos[1])
    dur = cycles * g.cycle if isinstance(g, GaitVal) else g.duration
    tilt = 0.0
    steps = int(round(dur / m.opt.timestep))
    shots = []
    for k in range(steps):
        if k % WALK_EVERY == 0:
            shots.append((k, [float(c) for c in d.qpos]))
        q = g.q_at(k * m.opt.timestep)
        for a, v in zip(aids, q):
            d.ctrl[a] = v
        mujoco.mj_step(m, d)
        w, x, y, z = (float(c) for c in d.qpos[3:7])
        tilt = max(tilt, math.acos(max(-1.0, min(1.0, 1 - 2 * (x * x + y * y)))))
    shots.append((steps, [float(c) for c in d.qpos]))
    dx, dy = float(d.qpos[0]) - x0, float(d.qpos[1]) - y0
    h = (math.cos(g.heading), math.sin(g.heading))
    expected = g.stride * cycles if isinstance(g, GaitVal) else g.distance
    adr = [int(m.jnt_qposadr[j]) for j in jids]
    return WalkVal(dx * h[0] + dy * h[1], expected, abs(-dx * h[1] + dy * h[0]), tilt,
                   tilt > math.radians(30), dur, f"MuJoCo {mujoco.__version__}",
                   walk_csv(tree, shots, adr, m.opt.timestep))


WALK_EVERY = 40  # simulation steps (1 ms) between the frames of a walk's recording: 25 a second


def _quat_matrix(w: float, x: float, y: float, z: float) -> tuple:
    return ((1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - w * z), 2.0 * (x * z + w * y)),
            (2.0 * (x * y + w * z), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - w * x)),
            (2.0 * (x * z - w * y), 2.0 * (y * z + w * x), 1.0 - 2.0 * (x * x + y * y)))


def walk_csv(tree: TreeVal, shots: list, adr: list, dt: float) -> str:
    """A walk's recording: per frame the time, the base's position and orientation (a quaternion), every joint's
    angle, every joint's place and axis and every branch's tool point in the world; metres, radians, seconds."""
    head = ["t", "x", "y", "z", "qw", "qx", "qy", "qz"] + tree.names
    for name in tree.names:
        head += [name + ".x", name + ".y", name + ".z", name + ".ax", name + ".ay", name + ".az"]
    for b in tree.branches:
        head += [b.name + ".tip.x", b.name + ".tip.y", b.name + ".tip.z"]
    rows = [",".join(head)]
    for k, q in shots:
        R = _quat_matrix(q[3], q[4], q[5], q[6])
        at = (q[0], q[1], q[2])
        angles = [q[a] for a in adr]
        fr = tree.frames(angles)
        vals = [k * dt] + q[0:7] + angles
        for b in tree.branches:
            for j, o, Rj in fr[b.name][2]:
                if j.kind != "fixed":
                    vals += [a + d for a, d in zip(at, _mv(R, o))] + list(_mv(R, _mv(Rj, AXES[j.axis])))
        for b in tree.branches:
            vals += [a + d for a, d in zip(at, _mv(R, fr[b.name][3]))]
        rows.append(",".join(f"{v:.7g}" for v in vals))
    return "\n".join(rows) + "\n"


def finger_force(tree: TreeVal, q: list, name: str, direction: tuple) -> tuple[float, str]:
    """Largest force (N) the branch's tip can press along `direction`, limited by each of its joints' motors
    (continuous torque, through tau = J^T F with J from finite differences), and the limiting joint."""
    b = next(x for x in tree.branches if x.name == name)
    idx, k = [], 0
    for br in tree.branches:
        for j in br.joints:
            if j.kind != "fixed":
                if br.name == name:
                    idx.append((k, j))
                k += 1
    if not idx:
        raise MechError("GRIP_INVALID", f"finger '{name}' has no joint that moves")
    tip0 = tree.frames(q)[name][3]
    best, limiter = math.inf, ""
    h = 1e-6
    for i, j in idx:
        qq = list(q)
        qq[i] += h
        tip = tree.frames(qq)[name][3]
        lever = sum(((t - t0) / h) * d for t, t0, d in zip(tip, tip0, direction))  # dtip/dq . direction
        if abs(lever) < 1e-9:
            continue  # this joint cannot push along the direction
        if j.motor is None:
            return math.nan, f"{name}.{j.name} has no motor model"
        f = j.motor.continuous.n / abs(lever)
        if f < best:
            best, limiter = f, f"{name}.{j.name}"
    if best == math.inf:
        raise MechError("GRIP_INVALID", f"no joint of '{name}' can press its tip toward the object")
    return best, limiter


@dataclass
class GripVal:
    forces: list  # (finger, N, limiting joint)
    holding: float  # N the friction can hold
    needed: float  # N weight and acceleration, times the safety factor
    opposed: bool
    notes: list

    def status(self) -> str:
        if any(math.isnan(f) for _, f, _ in self.forces):
            return "unknown"
        return "pass" if self.holding >= self.needed and self.opposed else "fail"

    def message(self) -> str:
        parts = [f"{n} squeezes {f:.3g} N (limited by {lim})" if not math.isnan(f) else f"{n}: {lim}"
                 for n, f, lim in self.forces]
        head = (f"friction holds {self.holding:.3g} N against {self.needed:.3g} N needed" if
                not math.isnan(self.holding) else "holding force unknown")
        return "; ".join([head] + parts + self.notes)


def grip_check(tree: TreeVal, q: list, fingers: list, mass: float, friction: float, accel: float,
               safety: float) -> GripVal:
    tree.check_limits(q)
    fr = tree.frames(q)
    bad = [f for f in fingers if f not in fr]
    if bad or len(fingers) < 2:
        raise MechError("GRIP_INVALID", "a grip needs two or more fingers that are branches of the tree"
                        + (f" (not {', '.join(bad)})" if bad else ""))
    tips = [fr[f][3] for f in fingers]
    centre = tuple(sum(t[i] for t in tips) / len(tips) for i in range(3))
    forces, dirs = [], []
    for f, t in zip(fingers, tips):
        d = tuple(c - x for c, x in zip(centre, t))
        n = math.sqrt(sum(x * x for x in d))
        if n < 1e-9:
            raise MechError("GRIP_INVALID", f"finger '{f}' is at the grasp centre")
        d = tuple(x / n for x in d)
        dirs.append(d)
        force, lim = finger_force(tree, q, f, d)
        forces.append((f, force, lim))
    # the object squeezed between the fingers: each finger's normal force can be no more than what the
    # weakest opposing finger answers with (two fingers: the smaller of the two)
    normals = [f for _, f, _ in forces]
    if any(math.isnan(x) for x in normals):
        holding = math.nan
    elif len(normals) == 2:
        holding = friction * 2 * min(normals)
    else:
        holding = friction * sum(normals)
    worst = min(sum(a * b for a, b in zip(dirs[i], dirs[k])) for i in range(len(dirs)) for k in range(len(dirs)) if i != k)
    opposed = worst < -0.5  # some pair pushes against each other within 60 degrees of head-on
    notes = [] if opposed else ["no two fingers push against each other, so the object is not squeezed"]
    notes.append(f"Coulomb friction {friction:g}, rigid fingertips, continuous motor torque, "
                 f"safety factor {safety:g}")
    return GripVal(forces, holding, safety * mass * (9.80665 + accel), opposed, notes)


def branch_ik(tree: TreeVal, name: str, target: tuple, q: list) -> list:
    """Move one branch's joints so its tool reaches target (base frame); every other joint stays at q."""
    from .std_mechanics import solve

    b = next(x for x in tree.branches if x.name == name)
    fr = tree.frames(q)
    mo, mR = fr[name][0], fr[name][1]
    local = tuple(sum(mR[k][i] * (target[k] - mo[k]) for k in range(3)) for i in range(3))  # R^T (p - o)
    per = tree.split(q)
    sol = solve(tree.chain(b), per[name], target=local)
    out, k = [], 0
    for br in tree.branches:
        n = len(per[br.name])
        out += list(sol) if br.name == name else q[k:k + n]
        k += n
    tree.check_limits(out)
    return out


# ------------------------------------------------------------------ simulation descriptions


def _inertia_attr(m, fallback: float) -> str:
    """MuJoCo's fullinertia (ixx iyy izz ixy ixz iyz, the tensor's own elements) from a 3x3 of Q or floats."""
    if m is None:
        return f'diaginertia="{fallback} {fallback} {fallback}"'
    v = [[x.n if hasattr(x, "n") else x for x in row] for row in m]
    return f'fullinertia="{v[0][0]:.9g} {v[1][1]:.9g} {v[2][2]:.9g} {v[0][1]:.9g} {v[0][2]:.9g} {v[1][2]:.9g}"'


def mjcf(tree: TreeVal, floating: bool = False, height: float = 0.0, kp: float = 10.0, foot: tuple | None = None) -> str:
    """MJCF with each branch's bodies nested in its parent's tool frame (metres, radians). Floating: the base is
    a free body above a floor, and each end branch has a small sphere foot that touches it."""
    from xml.sax.saxutils import quoteattr

    from .std_sim import ARMATURE, DAMPING, MIN_INERTIA, MIN_MASS, TIMESTEP

    axes = {"x": "1 0 0", "y": "0 1 0", "z": "0 0 1"}

    def v3(t):
        return " ".join(f"{c:.9g}" for c in t)

    def body(b: BranchVal, ind: str) -> list:
        R = b.rotate
        xy = f"{R[0][0]:.9g} {R[1][0]:.9g} {R[2][0]:.9g} {R[0][1]:.9g} {R[1][1]:.9g} {R[2][1]:.9g}"
        lines = [f'{ind}<body name={quoteattr(b.name + "_mount")} pos="{v3(b.mount)}" xyaxes="{xy}">']
        inner = ind + "  "
        n = len(b.joints)
        for i, j in enumerate(b.joints):
            nxt = b.joints[i + 1].offset if i + 1 < n else b.tool
            lines.append(f'{inner}<body name={quoteattr(b.name + "." + j.name)} pos="{v3(c.n for c in j.offset)}">')
            if j.kind != "fixed":
                lines.append(f'{inner}  <joint name={quoteattr(b.name + "." + j.name)} type="hinge" axis="{axes[j.axis]}" '
                             f'range="{j.lower.n:.9g} {j.upper.n:.9g}" damping="{DAMPING}" armature="{ARMATURE}"/>')
            lines.append(f'{inner}  <inertial pos="{v3(c.n for c in j.com)}" mass="{max(j.mass.n, MIN_MASS):.9g}" '
                         + _inertia_attr(j.inertia.m if j.inertia is not None else None, MIN_INERTIA) + "/>")
            if sum(c.n ** 2 for c in nxt) > 1e-12:
                lines.append(f'{inner}  <geom type="capsule" fromto="0 0 0 {v3(c.n for c in nxt)}" '
                             f'size="{max(j.radius, 0.004):.9g}" contype="0" conaffinity="0" mass="0"/>')
            inner += "  "
        lines.append(f'{inner}<body name={quoteattr(b.name + "_tool")} pos="{v3(c.n for c in b.tool)}">')
        lines.append(f'{inner}  <site name={quoteattr(b.name + "_tip")} size="0.004"/>')
        if floating and not any(c.parent == b.name for c in tree.branches):
            shape = (f'type="box" size="{foot[0] / 2:.9g} {foot[1] / 2:.9g} 0.002" pos="0 0 0.002"' if foot
                     else 'type="sphere" size="0.002"')  # flat feet for walkers that balance on them
            lines.append(f'{inner}  <geom name={quoteattr(b.name + "_foot")} {shape} '
                         'contype="1" conaffinity="1" friction="1 0.005 0.0001" mass="0"/>')
        for child in tree.branches:
            if child.parent == b.name:
                lines += body(child, inner + "  ")
        lines.append(f"{inner}</body>")
        for _ in b.joints:
            inner = inner[:-2]
            lines.append(f"{inner}</body>")
        lines.append(f"{ind}</body>")
        return lines

    lines = ['<mujoco model="daponte_tree">', '  <!-- Generated by Da Ponte. Units: SI (m, kg, s); angles in radians. -->',
             '  <compiler angle="radian" autolimits="true"/>', f'  <option gravity="0 0 -9.80665" timestep="{TIMESTEP}"/>',
             "  <worldbody>"]
    ind = "    "
    if floating:
        lines.append('    <geom name="floor" type="plane" size="5 5 0.1" contype="1" conaffinity="1" friction="1 0.005 0.0001"/>')
        lines.append(f'    <body name="base" pos="0 0 {height:.9g}">')
        lines.append("      <freejoint/>")
        lines.append(f'      <inertial pos="{v3(tree.body_com)}" mass="{max(tree.body_mass, MIN_MASS):.9g}" '
                     + _inertia_attr(getattr(tree, "body_inertia", None), max(MIN_INERTIA, 1e-6)) + "/>")
        ind = "      "
    for b in tree.branches:
        if b.parent == "base":
            lines += body(b, ind)
    if floating:
        lines.append("    </body>")
    lines += ["  </worldbody>", "  <actuator>"]
    lines += [f'    <position name={quoteattr(n + "_servo")} joint={quoteattr(n)} kp="{kp:.9g}"/>' for n in tree.names]
    lines += ["  </actuator>", "</mujoco>"]
    return "\n".join(lines) + "\n"


T.OPAQUE_MEMBERS["Drive"] = {"report": T.TEXT, "top_speed": T.QType(units.dim(L=1, T=-1)), "wheels": T.INT}
T.OPAQUE_MEMBERS["BodyTwist"] = {"vx": T.QType(units.dim(L=1, T=-1)), "vy": T.QType(units.dim(L=1, T=-1)),
                                 "wz": T.QType(units.dim(T=-1), units.ANGULAR_VELOCITY)}
T.OPAQUE_MEMBERS["MobileManipulator"] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["BasePlacement"] = {"x": T.QType(units.dim(L=1)), "y": T.QType(units.dim(L=1)),
                                     "heading": T.QType(units.DIMLESS, units.ANGLE), "travel": T.QType(units.dim(L=1)),
                                     "q": T.ArrayType(T.ANGLE)}
T.OPAQUE_MEMBERS["Gait"] = {"feasible": T.BOOL, "speed": T.QType(units.dim(L=1, T=-1)), "margin": T.QType(units.dim(L=1)),
                            "report": T.TEXT}
T.OPAQUE_MEMBERS["BipedWalk"] = {"feasible": T.BOOL, "margin": T.QType(units.dim(L=1)),
                                 "distance": T.QType(units.dim(L=1)), "report": T.TEXT}
T.OPAQUE_MEMBERS["Walk"] = {"distance": T.QType(units.dim(L=1)), "fell": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["Stability"] = {"margin": T.QType(units.dim(L=1)), "stable": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["Settle"] = {"tilt": T.QType(units.DIMLESS, units.ANGLE), "fell": T.BOOL, "tipped": T.BOOL,
                              "report": T.TEXT,
                              "forces": T.ArrayType(T.QType(units.dim(M=1, L=1, T=-2)))}


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "branch": (("name", "text", True), ("joints", "joints", True), ("tool", "length3", True),
               ("parent", "text", False), ("mount", "length3", False), ("rotate", "rotation", False)),
    "tree": (("base", "frame", True), ("branches", "any", True), ("body_mass", "mass", False),
             ("body_com", "length3", False)),
    "com": (("robot", "tree", True), ("q", "angles", True)),
    "stability": (("robot", "tree", True), ("q", "angles", True), ("stance", "textlist", True)),
    "gait": (("robot", "tree", True), ("stand", "angles", True), ("phases", "any", True), ("stride", "length", True),
             ("lift", "length", True), ("cycle", "time", True), ("heading", "angle", False), ("samples", "count", False),
             ("min_margin", "length", False)),
    "walk": (("gait", "any", True), ("cycles", "count", False), ("kp", "stiffness", False)),
    # two-legged walking with dynamic balance (std_biped.py): ZMP preview control
    "zmp_walk": (("robot", "tree", True), ("stand", "angles", True), ("feet", "textlist", True), ("steps", "count", True),
                 ("step_length", "length", True), ("step_time", "time", True), ("lift", "length", True),
                 ("foot", "length2", True), ("double_support", "scalar", False), ("min_margin", "length", False)),
    # wheeled mobile bases (std_drive.py)
    "drive": (("kind", "text_literal", True), ("wheel_radius", "length", True), ("track", "length", True),
              ("mass", "mass", True), ("wheelbase", "length", False), ("motor", "motor", False), ("ratio", "scalar", False),
              ("efficiency", "scalar", False), ("friction", "scalar", False), ("rolling", "scalar", False)),
    "wheel_speeds": (("drive", "drive", True), ("vx", "speed", True), ("vy", "speed", False), ("wz", "angvel", False)),
    "steer": (("drive", "drive", True), ("vx", "speed", True), ("vy", "speed", False), ("wz", "angvel", False)),
    "body_velocity": (("drive", "drive", True), ("wheels", "angvels", True)),
    "drive_check": (("drive", "drive", True), ("accel", "any", True), ("speed", "speed", True), ("grade", "angle", False)),
    "odometry": (("drive", "drive", True), ("distance", "length", True), ("counts_per_rev", "scalar", True),
                 ("slip", "scalar", False)),
    "grip_force": (("robot", "tree", True), ("q", "angles", True), ("finger", "text_literal", True),
                   ("toward", "point", True)),
    "grip_check": (("robot", "tree", True), ("q", "angles", True), ("fingers", "textlist", True),
                   ("mass", "mass", True), ("friction", "scalar", True), ("accel", "any", False),
                   ("safety", "scalar", False)),
    # mobile manipulators (std_mobile.py)
    "mobile": (("drive", "drive", True), ("arm", "robot", True), ("mount", "length3", True),
               ("base_com_height", "length", True)),
    "tip_check": (("mobile", "any", True), ("q", "angles", True), ("payload", "mass", False), ("accel", "any", False)),
    "place_base": (("mobile", "any", True), ("target", "length3", True)),
    "settle": (("robot", "tree", True), ("q", "angles", True), ("duration", "time", False), ("kp", "stiffness", False)),
    "tips": (("robot", "tree", True), ("q", "angles", True)),
    "tip": (("robot", "tree", True), ("branch", "text_literal", True), ("q", "angles", True)),
    "ik": (("robot", "tree", True), ("branch", "text_literal", True), ("target", "point", True),
           ("q", "angles", True)),
    "gravity_torques": (("robot", "tree", True), ("q", "angles", True)),
    # a coupled limit between two joints of each leg, at a pose or over a gait
    "joint_keepout": (("robot", "tree", True), ("joint", "text_literal", True), ("other", "text_literal", True),
                      ("rule", "any", True), ("q", "angles", False), ("gait", "any", False),
                      ("when", "text_literal", False), ("keep", "text_literal", False)),
    # the feet carrying the body: torques, and the check against each joint's motor
    "stance_torques": (("robot", "tree", True), ("q", "angles", True), ("stance", "textlist", True),
                       ("dynamic", "scalar", False)),
    "stance_check": (("robot", "tree", True), ("q", "angles", True), ("stance", "textlist", True),
                     ("dynamic", "scalar", False), ("duty", "duty", False)),
}


def _branch_names(ck, bound) -> list | None:
    """Static names and joint counts of the branches, from the literal list (None when not literal)."""
    items = getattr(bound["branches"][0].value, "items", None)
    if items is None:
        return None
    out = []
    for item in items:
        t = ck.node_types.get(id(item))
        if not (isinstance(t, T.OpaqueType) and t.kind == "KinBranch") or "?" in t.detail.split("|")[:2] \
                or not t.detail:
            return None  # names known only at run time: the tree is checked when it is built
        out.append(t.detail)
    return out


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "mobile":
        return T.OpaqueType("MobileManipulator")
    if fn in ("tip_check", "place_base"):
        mt = bound["mobile"][1]
        if not (isinstance(mt, T.OpaqueType) and mt.kind == "MobileManipulator"):
            ck.diags.error("TYPE_MISMATCH", f"'mobile' must be from kin.mobile(...), found {mt}", bound["mobile"][0].span)
            return T.ERROR
        if fn == "tip_check":
            if "accel" in bound and getattr(bound["accel"][1], "dim", None) != units.dim(L=1, T=-2):
                ck.diags.error("TYPE_MISMATCH", "accel is the base's acceleration, e.g. 1.5 [m/s^2]", bound["accel"][0].span)
                return T.ERROR
            return T.OpaqueType("TestResult")
        return T.ResultType(T.OpaqueType("BasePlacement"), T.TEXT)
    if fn == "drive":
        from .std_drive import KINDS
        k = bound["kind"][0].value.value
        if k not in KINDS:
            ck.diags.error("TYPE_MISMATCH", f"kind is one of: {', '.join(KINDS)}", bound["kind"][0].span)
            return T.ERROR
        if k in ("mecanum", "omni4", "swerve") and "wheelbase" not in bound:
            ck.diags.error("DRIVE_MOTION_IMPOSSIBLE", f"a {k} drive needs wheelbase: (front-to-back wheel spacing)",
                           e.span)
            return T.ERROR
        return T.OpaqueType("Drive", k)
    if fn in ("wheel_speeds", "steer", "body_velocity", "drive_check", "odometry"):
        if fn == "drive_check":
            at = bound["accel"][1]
            if not (isinstance(at, T.QType) and at.dim == units.dim(L=1, T=-2)):
                ck.diags.error("TYPE_MISMATCH", "accel is a linear acceleration, e.g. 2 [m/s^2]", bound["accel"][0].span)
                return T.ERROR
            return T.OpaqueType("TestResult")
        if fn == "wheel_speeds":
            return T.ResultType(T.ArrayType(T.QType(units.dim(T=-1), units.ANGULAR_VELOCITY)), T.TEXT)
        if fn == "steer":
            return T.ArrayType(T.ANGLE)
        if fn == "odometry":
            return T.QType(units.dim(L=1))
        return T.OpaqueType("BodyTwist")
    if fn == "walk":
        gt = bound["gait"][1]
        if not (isinstance(gt, T.OpaqueType) and gt.kind in ("Gait", "BipedWalk")):
            ck.diags.error("TYPE_MISMATCH", f"'gait' must be from kin.gait(...) or kin.zmp_walk(...), found {gt}",
                           bound["gait"][0].span)
            return T.ERROR
        return T.OpaqueType("Walk")
    if fn == "zmp_walk":
        bound = dict(bound)
        bound["q"] = bound["stand"]
    if fn == "gait":
        pt = bound["phases"][1]
        if not (isinstance(pt, T.ArrayType) and isinstance(pt.elem, T.ArrayType) and isinstance(pt.elem.elem, T.TextType)):
            ck.diags.error("TYPE_MISMATCH", 'phases is a list of leg groups that swing together, e.g. '
                           '[["front_left", "back_right"], ["front_right", "back_left"]]', bound["phases"][0].span)
            return T.ERROR
        bound = dict(bound)
        bound["q"] = bound["stand"]
    if fn == "branch":
        items = getattr(bound["joints"][0].value, "items", [])
        movable = 0
        for item in items:
            kt = ck.node_types.get(id(item))
            kind = kt.kind if isinstance(kt, T.JointType) else ""
            if kind == "":
                movable = None  # declared as `Joint`: revolute or fixed is known only at run time
                break
            if kind == "prismatic":
                ck.diags.error("TYPE_MISMATCH", "kinematic trees take revolute and fixed joints in this version",
                               item.span)
                return T.ERROR
            movable += kind != "fixed"
        from .syntax import TextLit

        def literal(key: str, default: str) -> str:  # "?": computed at run time, so checked then
            if key not in bound:
                return default
            v = bound[key][0].value
            return v.value if isinstance(v, TextLit) else "?"

        parent = literal("parent", "base")
        name = literal("name", "?")
        return T.OpaqueType("KinBranch", f"{name}|{parent}|{movable if items and movable is not None else -1}")
    if fn == "tree":
        t = bound["branches"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "KinBranch"):
            ck.diags.error("TYPE_MISMATCH", "branches must be a list of kin.branch(...)", bound["branches"][0].span)
            return T.ERROR
        infos = _branch_names(ck, bound)
        joints = None
        if infos is not None:
            seen = {"base"}
            joints = 0
            for item, info in zip(bound["branches"][0].value.items, infos):
                name, parent, n = info.split("|")
                if name in seen:
                    ck.diags.error("KIN_TREE_INVALID", f"branch '{name}' is declared twice (or is named base)", item.span)
                    return T.ERROR
                if parent not in seen:
                    ck.diags.error("KIN_TREE_INVALID", f"branch '{name}' is mounted on '{parent}', which is not an "
                                   "earlier branch", item.span, help="write parents before their children, or use "
                                   'parent: "base"')
                    return T.ERROR
                seen.add(name)
                joints = None if int(n) < 0 or joints is None else joints + int(n)
            names = tuple(i.split("|")[0] for i in infos)
        else:
            names = None
        return T.TreeType(bound["base"][1].sym, joints, names)
    if fn == "joint_keepout":
        for key, allowed in (("when", ("below", "above")), ("keep", ("at_least", "at_most"))):
            if key in bound and bound[key][0].value.value not in allowed:
                ck.diags.error("TYPE_MISMATCH", f"kin.joint_keepout: '{key}' is " + " or ".join(
                    f'"{x}"' for x in allowed), bound[key][0].span)
                return T.ERROR
        if ("q" in bound) == ("gait" in bound):
            ck.diags.error("ARGUMENT_COUNT", "kin.joint_keepout checks a pose (q:) or a gait (gait:), one of them",
                           e.span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    tree: T.TreeType = bound["robot"][1]  # type: ignore[assignment]
    qt = bound["q"][1]
    count = len(getattr(bound["q"][0].value, "items", []) or []) if hasattr(bound["q"][0].value, "items") else None
    if tree.joints is not None and count is not None and count != tree.joints:
        ck.diags.error("JOINT_COUNT_MISMATCH", f"this tree has {tree.joints} movable joints, but {count} values were "
                       "given", bound["q"][0].span, help="list every movable joint, branch by branch")
        return T.ERROR
    if "branch" in bound and tree.branches is not None and bound["branch"][0].value.value not in tree.branches:
        ck.diags.error("KIN_TREE_INVALID", f"the tree has no branch '{bound['branch'][0].value.value}'",
                       bound["branch"][0].span, help=f"branches: {', '.join(tree.branches)}")
        return T.ERROR
    if fn == "ik" and isinstance(bound["target"][1], T.FramedType) and bound["target"][1].frame is not tree.base:
        ck.diags.error("FRAME_MISMATCH", f"the target is in frame {bound['target'][1].frame.name}, the tree's base is "
                       f"{tree.base.name}", bound["target"][0].span)
        return T.ERROR
    point = T.FramedType("Point", tree.base)
    if fn == "tips":
        return T.ArrayType(point)
    if fn == "com":
        return point
    if fn in ("stability", "stance_torques", "stance_check"):
        for item in getattr(bound["stance"][0].value, "items", []):
            v = getattr(item, "value", None)
            if isinstance(v, str) and tree.branches is not None and v not in tree.branches:
                ck.diags.error("KIN_TREE_INVALID", f"the tree has no branch '{v}'", item.span,
                               help=f"branches: {', '.join(tree.branches)}")
                return T.ERROR
        if fn == "stance_torques":
            return T.ArrayType(T.QType(units.dim(M=1, L=2, T=-2), units.TORQUE))
        if fn == "stance_check":
            return T.OpaqueType("TestResult")
        return T.OpaqueType("Stability")
    if fn == "settle":
        return T.OpaqueType("Settle")
    if fn == "grip_force":
        return T.QType(units.dim(M=1, L=1, T=-2))
    if fn == "grip_check":
        if "accel" in bound and getattr(bound["accel"][1], "dim", None) != units.dim(L=1, T=-2):
            ck.diags.error("TYPE_MISMATCH", "accel is an acceleration, e.g. 5 [m/s^2]", bound["accel"][0].span)
            return T.ERROR
        for item in getattr(bound["fingers"][0].value, "items", []):
            v = getattr(item, "value", None)
            if isinstance(v, str) and tree.branches is not None and v not in tree.branches:
                ck.diags.error("KIN_TREE_INVALID", f"the tree has no branch '{v}'", item.span)
                return T.ERROR
        return T.OpaqueType("TestResult")
    if fn == "gait":
        return T.OpaqueType("Gait")
    if fn == "zmp_walk":
        names = [getattr(i, "value", None) for i in getattr(bound["feet"][0].value, "items", [])]
        if len(names) != 2:
            ck.diags.error("GAIT_INVALID", "feet names the two leg branches, left then right", bound["feet"][0].span)
            return T.ERROR
        return T.OpaqueType("BipedWalk")
    if fn == "tip":
        return point
    if fn == "ik":
        return T.ResultType(T.ArrayType(T.ANGLE), T.TEXT)
    return T.ArrayType(T.QType(units.dim(M=1, L=2, T=-2), units.TORQUE))


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, ResVal, Vec3, _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "branch":
            rot = IDENTITY
            if "rotate" in a:
                rot = tuple(tuple(x.n for x in row) for row in a["rotate"].m)
            mount = tuple(c.n for c in a["mount"]) if "mount" in a else (0.0, 0.0, 0.0)
            return BranchVal(a["name"], a.get("parent", "base"), mount, rot, list(a["joints"]), tuple(a["tool"]))
        if fn == "tree":
            branches = list(a["branches"])
            seen = {"base"}
            for b in branches:
                if b.name in seen or b.parent not in seen:
                    raise MechError("KIN_TREE_INVALID", f"branch '{b.name}' is repeated or mounted on a later branch")
                if any(j.kind == "prismatic" for j in b.joints):
                    raise MechError("TYPE_MISMATCH", "kinematic trees take revolute and fixed joints in this version")
                seen.add(b.name)
            body_com = tuple(c.n for c in a["body_com"]) if "body_com" in a else (0.0, 0.0, 0.0)
            return TreeVal(a["base"], branches, a["body_mass"].n if "body_mass" in a else 0.0, body_com)
        if fn in ("drive", "wheel_speeds", "steer", "body_velocity", "drive_check", "odometry"):
            return _drive_call(fn, a)
        if fn in ("mobile", "tip_check", "place_base"):
            from . import std_mobile as mob
            from .std_test import TestVal
            if fn == "mobile":
                if a["base_com_height"].n < 0:
                    raise MechError("TYPE_MISMATCH", "base_com_height is a height above the floor")
                return mob.MobileVal(a["drive"], a["arm"], tuple(c.n for c in a["mount"]), a["base_com_height"].n)
            m = a["mobile"]
            if fn == "place_base":
                try:
                    return ResVal(True, mob.place_base(m, tuple(c.n for c in a["target"])))
                except MechError as err:
                    return ResVal(False, str(err))
            qv = [v.n for v in (a["q"].values if hasattr(a["q"], "values") else a["q"])]
            status, msg, _ = mob.tip_check(m, qv, a["payload"].n if "payload" in a else 0.0,
                                          a["accel"].n if "accel" in a else 0.0)
            return TestVal(status, msg)
        if fn == "walk":
            from . import std_sim
            g = a["gait"]
            if not g.feasible:
                raise MechError("GAIT_INVALID", "this gait fails its checks, so it is not simulated: "
                                + "; ".join(g.problems[:2]))
            n = int(a["cycles"].n) if "cycles" in a else 1
            if not 1 <= n <= 20:
                raise MechError("GAIT_INVALID", "cycles is between 1 and 20")
            # the source's own mistakes first (as the evaluator in Da Ponte reports them), then the missing simulator
            if not std_sim.available():
                raise MechError("BACKEND_MISSING", "kin.walk simulates with MuJoCo: pip install mujoco")
            return walk(g, n, a["kp"].n if "kp" in a else 50.0)
        if fn == "joint_keepout":
            tree_k: TreeVal = a["robot"]
            rule = [(row[0].n, row[1].n) for row in a["rule"]]
            if "gait" in a:
                samples = list(zip(a["gait"].times, a["gait"].qs))
            else:
                samples = [(None, [v.n for v in (a["q"].values if hasattr(a["q"], "values") else a["q"])])]
            return joint_keepout(tree_k, samples, a["joint"], a["other"], rule, a.get("when", "below"),
                                 a.get("keep", "at_least"))
        if fn in ("gait", "zmp_walk"):
            a["q"] = a["stand"]
        tree: TreeVal = a["robot"]
        q = [v.n for v in (a["q"].values if hasattr(a["q"], "values") else a["q"])]
        if len(q) != len(tree.movable):
            raise MechError("JOINT_COUNT_MISMATCH", f"this tree has {len(tree.movable)} movable joints, but {len(q)} "
                            "values were given")
        L = units.dim(L=1)

        def pt(p):
            return Vec3("Point", tree.base, tuple(Q(c, L, None, units.parse("mm")) for c in p))

        if fn in ("tips", "tip"):
            tree.check_limits(q)
            fr = tree.frames(q)
            if fn == "tip":
                if a["branch"] not in fr:
                    raise MechError("KIN_TREE_INVALID", f"the tree has no branch '{a['branch']}'")
                return pt(fr[a["branch"]][3])
            return [pt(fr[b.name][3]) for b in tree.branches]
        if fn == "com":
            tree.check_limits(q)
            return pt(com(tree, q)[0])
        if fn == "stability":
            return stability(tree, q, list(a["stance"]))
        if fn in ("stance_torques", "stance_check"):
            dyn = a["dynamic"].n if "dynamic" in a else 1.0
            if dyn < 1:
                raise MechError("KIN_STANCE_INVALID", "the dynamic factor scales the static load up: 1 or more")
            if fn == "stance_check":
                return stance_check(tree, q, list(a["stance"]), dyn, a.get("duty", "continuous"))
            return [Q(t, units.dim(M=1, L=2, T=-2), units.TORQUE, units.parse("N*m"))
                    for t in stance_torques(tree, q, list(a["stance"]), dyn)]
        if fn == "zmp_walk":
            from .std_biped import plan
            st = [v.n for v in (a["stand"].values if hasattr(a["stand"], "values") else a["stand"])]
            feet = list(a["feet"])
            for key in ("step_length", "step_time", "lift"):
                if a[key].n <= 0:
                    raise MechError("GAIT_INVALID", f"{key} must be positive")
            ds = a["double_support"].n if "double_support" in a else 0.2
            if not 0 < ds < 1:
                raise MechError("GAIT_INVALID", "double_support is the share of each step with both feet down, in (0, 1)")
            return plan(tree, st, (feet[0], feet[1]), int(a["steps"].n), a["step_length"].n, a["step_time"].n, ds,
                        a["lift"].n, (a["foot"][0].n, a["foot"][1].n),
                        a["min_margin"].n if "min_margin" in a else 0.005)
        if fn == "gait":
            st = [v.n for v in (a["stand"].values if hasattr(a["stand"], "values") else a["stand"])]
            if a["stride"].n <= 0 or a["lift"].n <= 0 or a["cycle"].n <= 0:
                raise MechError("GAIT_INVALID", "stride, lift and cycle must be positive")
            return gait(tree, st, [list(g) for g in a["phases"]], a["stride"].n, a["lift"].n, a["cycle"].n,
                        a["heading"].n if "heading" in a else 0.0, int(a["samples"].n) if "samples" in a else 48,
                        a["min_margin"].n if "min_margin" in a else 0.005)
        if fn == "grip_force":
            tree.check_limits(q)
            if a["finger"] not in {b.name for b in tree.branches}:
                raise MechError("KIN_TREE_INVALID", f"the tree has no branch '{a['finger']}'")
            tip = tree.frames(q)[a["finger"]][3]
            to = tuple(c.n for c in a["toward"].xyz)
            dvec = tuple(x - t for x, t in zip(to, tip))
            n = math.sqrt(sum(x * x for x in dvec))
            if n < 1e-12:
                raise MechError("GRIP_INVALID", "the point is at the fingertip; give a point it should press toward")
            f, lim = finger_force(tree, q, a["finger"], tuple(x / n for x in dvec))
            if math.isnan(f):
                raise MechError("GRIP_INVALID", f"cannot compute the force: {lim}")
            return Q(f, units.dim(M=1, L=1, T=-2), None, units.parse("N"))
        if fn == "grip_check":
            from .std_test import TestVal
            g = grip_check(tree, q, list(a["fingers"]), a["mass"].n, a["friction"].n,
                           a["accel"].n if "accel" in a else 0.0, a["safety"].n if "safety" in a else 2.0)
            return TestVal(g.status(), g.message())
        if fn == "settle":
            from . import std_sim
            if not std_sim.available():
                raise MechError("BACKEND_MISSING", "kin.settle simulates with MuJoCo: pip install mujoco")
            dur = a["duration"].n if "duration" in a else 1.0
            if not 0 < dur <= 30:
                raise MechError("SIM_INVALID", "duration is between 0 and 30 s")
            return settle(tree, q, dur, a["kp"].n if "kp" in a else 50.0)
        if fn == "ik":
            target = tuple(c.n for c in a["target"].xyz)
            try:
                sol = branch_ik(tree, a["branch"], target, q)
            except MechError as err:
                return ResVal(False, str(err))
            return ResVal(True, [Q(v, units.DIMLESS, units.ANGLE, units.parse("deg")) for v in sol])
        torques = gravity_torques(tree, q)
        return [Q(t, units.dim(M=1, L=2, T=-2), units.TORQUE, units.parse("N*m")) for t in torques]
    except MechError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None


class BodyTwistVal:
    def __init__(self, vx: float, vy: float, wz: float):
        self.vx, self.vy, self.wz = vx, vy, wz

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name in ("vx", "vy"):
            return Q(getattr(self, name), units.dim(L=1, T=-1), None, units.parse("m/s"))
        if name == "wz":
            return Q(self.wz, units.dim(T=-1), units.ANGULAR_VELOCITY, units.parse("deg/s"))
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"BodyTwist(vx {self.vx:.4g} m/s, vy {self.vy:.4g} m/s, wz {math.degrees(self.wz):.4g} deg/s)"

    def daponte_key(self):
        return (round(self.vx, 12), round(self.vy, 12), round(self.wz, 12))


def _drive_call(fn: str, a: dict):
    from . import std_drive as dr
    from .evaluator import Q, ResVal
    from .std_test import TestVal

    try:
        if fn == "drive":
            vals = {k: a[k].n for k in ("ratio", "efficiency", "friction", "rolling") if k in a}
            d = dr.DriveVal(a["kind"], a["wheel_radius"].n, a["track"].n,
                            a["wheelbase"].n if "wheelbase" in a else 0.0, a["mass"].n, a.get("motor"),
                            vals.get("ratio", 1.0), vals.get("efficiency", 0.9), vals.get("friction", 0.8),
                            vals.get("rolling", 0.015))
            if min(d.radius, d.track, d.mass, d.ratio) <= 0 or not 0 < d.efficiency <= 1:
                raise dr.DriveError("DRIVE_MOTION_IMPOSSIBLE", "radius, track, mass and ratio must be positive and "
                                    "efficiency in (0, 1]")
            return d
        d: dr.DriveVal = a["drive"]
        vx = a["vx"].n if "vx" in a else 0.0
        vy = a["vy"].n if "vy" in a else 0.0
        wz = a["wz"].n if "wz" in a else 0.0
        if fn == "wheel_speeds":
            try:
                w = d.inverse(vx, vy, wz)
            except dr.DriveError as err:
                return ResVal(False, str(err))
            if d.motor is not None and d.motor.max_speed is not None:
                lim = d.motor.max_speed.n / d.ratio
                worst = max(abs(x) for x in w)
                if worst > lim * (1 + 1e-9):
                    return ResVal(False, f"a wheel would need {worst:.4g} rad/s, more than the motor allows "
                                  f"({lim:.4g} rad/s at the wheel)")
            return ResVal(True, [Q(x, units.dim(T=-1), units.ANGULAR_VELOCITY, units.parse("rpm")) for x in w])
        if fn == "steer":
            return [Q(x, units.DIMLESS, units.ANGLE, units.parse("deg")) for x in d.steer(vx, vy, wz)]
        if fn == "body_velocity":
            return BodyTwistVal(*d.forward([w.n for w in a["wheels"]]))
        if fn == "drive_check":
            status, lines = d.check(a["accel"].n, a["speed"].n, a["grade"].n if "grade" in a else 0.0)
            return TestVal(status, "; ".join(lines))
        slip = a["slip"].n if "slip" in a else 0.0
        return Q(d.odometry(a["distance"].n, a["counts_per_rev"].n, slip), units.dim(L=1), None, units.parse("mm"))
    except dr.DriveError as err:
        raise MechError(err.code, str(err), help=err.help) from None
