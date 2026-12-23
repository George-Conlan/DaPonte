"""std.mechanics: serial arms (spec 9.3-9.4, milestone M3 slice; prismatic and fixed joints: item 42).

Model: a fixed-base serial chain. Joint i sits at `offset` (expressed in the
previous link's frame) and rotates about its `axis` ("x", "y" or "z" of that
frame) when revolute, slides along it when prismatic, or does neither when fixed
(a rigid link segment that takes no value in a joint vector). Each link may carry a point mass at `com` (in its own frame). The tool
point is `tool` in the last link's frame.

Forward kinematics and gravity torques are computed with Da Ponte's quantity
arithmetic, so tolerances on link offsets and joint angles propagate to the
results. Inverse kinematics is a numerical solver on nominal values; a failure
to converge is reported as inconclusive, never as proof of unreachability.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# kinds: name, axis, length3, angle, mass, frame, joints, robot, angles, point
SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "revolute": (("name", "name", True), ("axis", "axis", True), ("offset", "length3", True),
                 ("lower", "angle", True), ("upper", "angle", True), ("mass", "mass", False),
                 ("com", "length3", False), ("radius", "length", False), ("link", "massprops", False),
                 ("motor", "motor", False), ("transmission", "transmission", False)),
    "chain": (("base", "frame", True), ("joints", "joints", True), ("tool", "length3", True),
              ("tool_axis", "axis", False), ("base_radius", "length", False)),
    # a robot described elsewhere: the chain of a URDF file, from its root link to `tip` (roadmap item 174)
    "from_urdf": (("file", "text_literal", True), ("base", "frame", True), ("tip", "text_literal", False),
                  ("tool", "length3", False)),
    "fk": (("robot", "robot", True), ("q", "angles", True)),
    "ik": (("robot", "robot", True), ("target", "point", True), ("seed", "angles", False),
           ("axis", "direction", False), ("orientation", "rotation", False)),
    "try_ik": (("robot", "robot", True), ("target", "point", True), ("seed", "angles", False),
               ("axis", "direction", False), ("orientation", "rotation", False)),
    "ik_found": (("robot", "robot", True), ("target", "point", True), ("axis", "direction", False),
                 ("orientation", "rotation", False)),
    "aim": (("robot", "robot", True), ("at", "point", True), ("seed", "angles", False)),
    "tool_axis": (("robot", "robot", True), ("q", "angles", True)),
    "gravity_torques": (("robot", "robot", True), ("q", "angles", True), ("payload", "mass", False)),
    "max_reach": (("robot", "robot", True),),
    "prismatic": (("name", "name", True), ("axis", "axis", True), ("offset", "length3", True),
                  ("lower", "length", True), ("upper", "length", True), ("mass", "mass", False),
                  ("com", "length3", False), ("radius", "length", False), ("link", "massprops", False),
                  ("motor", "motor", False), ("transmission", "transmission", False)),
    "fixed": (("name", "name", True), ("offset", "length3", True), ("mass", "mass", False),
              ("com", "length3", False), ("radius", "length", False), ("link", "massprops", False)),
    # joint values by name, for robots that mix angles and lengths: mech.q(arm, shoulder: 30 deg, lift: 20 mm)
    "q": (("robot", "robot", True),),
    # a link from a CAD part with a material: mass properties about the joint bore, offset to the next bore
    "link_from": (("part", "part", True), ("joint", "feature", True), ("next", "feature", False)),
    # sampled workspace analysis (spec 6.8): a declared sampling, with its coverage stated
    "workspace": (("robot", "robot", True), ("samples", "count", True), ("seed", "count", True),
                  ("method", "text", False)),
    # actuators (spec 9.4): a motor's capability and the transmission between it and the joint
    "motor": (("continuous", "torque", True), ("peak", "torque", False), ("max_speed", "angvel", False)),
    "transmission": (("ratio", "scalar", True), ("efficiency", "scalar", True), ("back_efficiency", "scalar", False),
                     ("sign", "count", False)),
    "torque_check": (("robot", "robot", True), ("q", "angles", True), ("payload", "mass", False),
                     ("duty", "duty", False), ("method", "text", False)),
}
VARIADIC = ("q",)
JOINT_FNS = ("revolute", "prismatic", "fixed")

IK_TOLERANCE_M = 1e-4  # 0.1 mm position residual
# Solver outcomes that try_ik returns as err(...). Mistakes in the call itself (e.g. both axis: and
# orientation:) are still compile-time-style errors, not results.
IK_FAILURES = ("IK_UNREACHABLE", "SOLVER_INCONCLUSIVE")


@dataclass
class JointVal:
    name: str
    axis: str
    offset: tuple  # (Q, Q, Q) lengths in the parent link frame
    lower: object  # Q angle
    upper: object  # Q angle
    mass: object  # Q mass of the link this joint drives
    com: tuple  # (Q, Q, Q) in this link's frame
    radius: float = 0.0  # m: the link is a capsule this thick around its centre line (collision checks)
    inertia: object = None  # InertiaVal about the link's centre of mass, when known (from mat.properties)
    kind: str = "revolute"  # "revolute" | "prismatic" | "fixed"
    motor: object = None  # MotorVal, or None when no motor model is given
    transmission: object = None  # TransmissionVal (None: direct drive, no loss)
    zero: float = 0.0  # calibrated zero offset (rad or m), added to the commanded value (meas.apply)


@dataclass
class LinkVal:
    props: object  # MassPropsVal with com measured from the joint point
    joint_point: list  # [Q, Q, Q]: the joint bore's centre in the part's coordinates
    to_next: list | None = None  # [Q, Q, Q]: from this joint bore to the next one


@dataclass
class WorkspaceVal:
    samples: object  # Q Int
    max_reach: object  # Q length: farthest sampled tool point from the base origin
    reach_bound: object  # Q length: proven upper bound (sum of link lengths)
    lowest: object  # Q length: lowest sampled tool height
    highest: object  # Q length
    worst_deviation: object  # Q length: largest sampled tool-position band (radius)
    worst_at: list  # the configuration where it occurred (Q values)
    coverage: str


@dataclass
class MotorVal:
    continuous: object  # Q torque the motor can hold indefinitely
    peak: object = None  # Q short-term torque, when known
    max_speed: object = None  # Q angular velocity

    def daponte_member(self, name):
        """motor.continuous, and motor.peak and motor.max_speed as Options (a motor need not state them), so a
        library written in Da Ponte can size a drive from a motor."""
        from .evaluator import OptVal

        if name == "continuous":
            return self.continuous
        if name in ("peak", "max_speed"):
            v = getattr(self, name)
            return OptVal(v is not None, v)
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        from .evaluator import fmt_quantity

        return ("Motor(continuous " + fmt_quantity(self.continuous)
                + (f", peak {fmt_quantity(self.peak)}" if self.peak is not None else "")
                + (f", max speed {fmt_quantity(self.max_speed)}" if self.max_speed is not None else "") + ")")


@dataclass
class TransmissionVal:
    ratio: float  # motor angle / joint angle
    efficiency: float  # when the motor drives the load
    back_efficiency: float | None = None  # when the load drives the motor
    sign: int = 1

    def daponte_fmt(self) -> str:
        return (f"Transmission(ratio {self.ratio:g}, efficiency {self.efficiency:g}"
                + (f", back efficiency {self.back_efficiency:g}" if self.back_efficiency is not None else "")
                + (", sign -1" if self.sign == -1 else "") + ")")


@dataclass
class RobotVal:
    base: object  # frame Symbol
    joints: list
    tool: tuple
    tool_axis: str = "z"  # which axis of the last link the tool points along
    base_radius: float = 0.0  # m: thickness of the fixed pedestal from the base origin to the first joint

    @property
    def movable(self) -> list:
        """The joints that take a value in a joint vector (fixed joints do not)."""
        return [j for j in self.joints if j.kind != "fixed"]

    @property
    def names(self) -> list[str]:
        return [j.name for j in self.movable]

    def expand(self, q: list) -> list:
        """Joint values aligned with every joint: fixed joints get None."""
        it = iter(q)
        return [None if j.kind == "fixed" else next(it) for j in self.joints]


class MechError(Exception):
    def __init__(self, code: str, message: str, notes: list[str] | None = None, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.notes = notes or []
        self.help = help


# ------------------------------------------------------------------ kinematics on Q values


def _chain(robot: RobotVal, q: list, ops):
    """Yield (joint, origin_in_base, R_base_link) for each joint, then the tool point."""
    origin = (ops.zero_len,) * 3
    R = ops.identity
    frames = []
    for j, v in zip(robot.joints, robot.expand(q)):
        origin = tuple(ops.add(a, b) for a, b in zip(origin, ops.rot_apply(R, j.offset)))
        if j.zero and j.kind != "fixed":  # a calibrated zero offset (std.measure)
            v = ops.add(v, _zero_q(j))
        if j.kind == "revolute":
            R = ops.compose_local(R, ops.rot_axis(j.axis, v))
        elif j.kind == "prismatic":  # slide along the joint axis, in this link's frame
            origin = tuple(ops.add(a, b) for a, b in
                           zip(origin, ops.rot_apply(R, tuple(ops.mul(c, v) for c in ops.unit_axis(j.axis)))))
        frames.append((j, origin, R))
    tip = tuple(ops.add(a, b) for a, b in zip(origin, ops.rot_apply(R, robot.tool)))
    return frames, tip


def check_limits(robot: RobotVal, q: list, span_name: str = "q") -> None:
    for j, v in zip(robot.movable, q):
        lo, hi = j.lower.n, j.upper.n
        if not (lo - 1e-12 <= v.n <= hi + 1e-12):
            show = (lambda x: f"{math.degrees(x):.4g}°") if j.kind == "revolute" else (lambda x: f"{x * 1000:.4g} mm")
            raise MechError(
                "JOINT_LIMIT",
                f"joint '{j.name}' at {show(v.n)} is outside its limits [{show(lo)}, {show(hi)}]",
            )


def fk(robot: RobotVal, q: list, ops):
    check_limits(robot, q)
    _, tip = _chain(robot, q, ops)
    return tip


def gravity_torques(robot: RobotVal, q: list, payload, ops) -> list:
    """Torque each joint motor must supply to hold the pose against gravity (about its own axis)."""
    check_limits(robot, q)
    frames, tip = _chain(robot, q, ops)
    g = ops.gravity  # (Q, Q, Q) acceleration in base frame
    loads = []  # (point_in_base, mass)
    for j, origin, R in frames:
        com = tuple(ops.add(a, b) for a, b in zip(origin, ops.rot_apply(R, j.com)))
        loads.append((com, j.mass))
    if payload is not None:
        loads.append((tip, payload))
    torques = []
    for i, (j, origin, R) in enumerate(frames):
        if j.kind == "fixed":
            continue  # no actuator: the structure carries it
        axis_world = ops.rot_apply(R, ops.unit_axis(j.axis))
        total = None
        for k, (point, mass) in enumerate(loads):
            # Loads carried by joint i: links i.. and the payload.
            if k < i:
                continue
            force = tuple(ops.mul(mass, gc) for gc in g)
            if j.kind == "prismatic":  # an actuator force along the slide axis
                along = ops.dot(axis_world, force)
            else:
                r = tuple(ops.sub(a, b) for a, b in zip(point, origin))
                along = ops.dot(axis_world, ops.cross(r, force))
            total = along if total is None else ops.add(total, along)
        torques.append(ops.neg(total))  # motor effort balances gravity
    return torques


def max_reach(robot: RobotVal) -> float:
    """Upper bound on the distance from the base origin to the tool (metres, nominal): the offsets and the tool,
    and each prismatic joint's longest travel (item 179c-9)."""
    def norm(v):
        return math.sqrt(sum(c.n ** 2 for c in v))
    slide = 0.0  # added in order, as the port in Da Ponte adds them
    for j in robot.joints:
        if j.kind == "prismatic":
            slide += max(abs(j.lower.n), abs(j.upper.n))
    return sum(norm(j.offset) for j in robot.joints) + norm(robot.tool) + slide


# ------------------------------------------------------------------ numerical IK (nominal floats)


def _rot(axis: str, a: float):
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return ((1, 0, 0), (0, c, -s), (0, s, c))
    if axis == "y":
        return ((c, 0, s), (0, 1, 0), (-s, 0, c))
    return ((c, -s, 0), (s, c, 0), (0, 0, 1))


def _mm(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def _mv(a, v):
    return tuple(sum(a[i][k] * v[k] for k in range(3)) for i in range(3))


def advance(j, v, origin, R):
    """One joint on nominal floats: move to its offset, then rotate (revolute) or slide (prismatic)."""
    off = tuple(c.n for c in j.offset)
    origin = tuple(o + d for o, d in zip(origin, _mv(R, off)))
    if j.kind != "fixed":
        v = v + j.zero
    if j.kind == "revolute":
        R = _mm(R, _rot(j.axis, v))
    elif j.kind == "prismatic":
        origin = tuple(o + d for o, d in zip(origin, _mv(R, tuple(c * v for c in AXES[j.axis]))))
    return origin, R


def _zero_q(j):
    from . import units
    from .evaluator import Q

    if j.kind == "revolute":
        return Q(j.zero, units.DIMLESS, units.ANGLE)
    return Q(j.zero, units.dim(L=1))


def fk_frame(robot: RobotVal, q: list[float]):
    """Tool point and the last link's rotation (3x3, base <- link) in the base frame (nominal floats)."""
    origin = (0.0, 0.0, 0.0)
    R = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    for j, a in zip(robot.joints, robot.expand(q)):
        origin, R = advance(j, a, origin, R)
    tool = tuple(c.n for c in robot.tool)
    return tuple(o + d for o, d in zip(origin, _mv(R, tool))), R


def rotation_angle(Ra, Rb) -> float:
    """Angle (rad) of the rotation taking Ra to Rb."""
    tr = sum(Ra[k][i] * Rb[k][i] for i in range(3) for k in range(3))  # trace(Ra^T Rb)
    return math.acos(max(-1.0, min(1.0, (tr - 1) / 2)))


def fk_pose(robot: RobotVal, q: list[float]):
    """Tool point and tool-axis unit vector in the base frame (nominal floats)."""
    origin = (0.0, 0.0, 0.0)
    R = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    for j, a in zip(robot.joints, robot.expand(q)):
        origin, R = advance(j, a, origin, R)
    tool = tuple(c.n for c in robot.tool)
    tip = tuple(o + d for o, d in zip(origin, _mv(R, tool)))
    axis = _mv(R, AXES[robot.tool_axis])
    return tip, axis


def fk_float(robot: RobotVal, q: list[float]) -> tuple[float, float, float]:
    return fk_pose(robot, q)[0]  # type: ignore[return-value]


AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
AXIS_WEIGHT_M = 0.1  # 1 rad of axis error weighs like 100 mm of position error in the solver
AXIS_TOLERANCE_RAD = math.radians(0.05)


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v) if n > 1e-15 else (0.0, 0.0, 0.0)


def _angle_between(a, b) -> float:
    dot = max(-1.0, min(1.0, sum(x * y for x, y in zip(_unit(a), _unit(b)))))
    return math.acos(dot)


def _residual(robot: RobotVal, q, target, axis, aim, orient=None):
    """Stacked error vector for the active constraints (all in metres)."""
    tip, tool_axis = fk_pose(robot, q)
    r = []
    if target is not None:
        r += [t - c for t, c in zip(target, tip)]
    if axis is not None:
        r += [AXIS_WEIGHT_M * (a - c) for a, c in zip(axis, tool_axis)]
    if aim is not None:
        want = _unit(tuple(p - c for p, c in zip(aim, tip)))
        r += [AXIS_WEIGHT_M * (a - c) for a, c in zip(want, tool_axis)]
    if orient is not None:
        # Rotation error vector: half the sum of cross products of matching axes (current x desired).
        _, R = fk_frame(robot, q)
        e = [0.0, 0.0, 0.0]
        for i in range(3):
            c = (R[0][i], R[1][i], R[2][i])
            d = (orient[0][i], orient[1][i], orient[2][i])
            cr = (c[1] * d[2] - c[2] * d[1], c[2] * d[0] - c[0] * d[2], c[0] * d[1] - c[1] * d[0])
            e = [x + 0.5 * y for x, y in zip(e, cr)]
        r += [AXIS_WEIGHT_M * x for x in e]
    return r


def _errors(robot: RobotVal, q, target, axis, aim, orient=None) -> tuple[float, float]:
    """(position error in m, axis/aim error in rad) for convergence and reports."""
    tip, tool_axis = fk_pose(robot, q)
    pos = math.dist(target, tip) if target is not None else 0.0
    ang = 0.0
    if axis is not None:
        ang = max(ang, _angle_between(axis, tool_axis))
    if aim is not None:
        ang = max(ang, _angle_between(tuple(p - c for p, c in zip(aim, tip)), tool_axis))
    if orient is not None:
        ang = max(ang, rotation_angle(fk_frame(robot, q)[1], orient))
    return pos, ang


def _solve_linear(A, b):
    """Gaussian elimination with partial pivoting for a small square system."""
    n = len(b)
    M = [row[:] + [bv] for row, bv in zip(A, b)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        M[col], M[piv] = M[piv], M[col]
        if abs(M[col][col]) < 1e-15:
            return [0.0] * n
        for r in range(n):
            if r != col:
                f = M[r][col] / M[col][col]
                M[r] = [a - f * c for a, c in zip(M[r], M[col])]
    return [M[r][n] / M[r][r] for r in range(n)]


def _solve_from(robot: RobotVal, seed, target, axis, aim, orient=None, iters: int = 400):
    lo = [j.lower.n for j in robot.movable]
    hi = [j.upper.n for j in robot.movable]
    q = [min(max(a, l), h) for a, l, h in zip(seed, lo, hi)]
    damping = 1e-3
    n = len(q)
    for _ in range(iters):
        pos, ang = _errors(robot, q, target, axis, aim, orient)
        if pos < IK_TOLERANCE_M and ang < AXIS_TOLERANCE_RAD:
            break
        err = _residual(robot, q, target, axis, aim, orient)
        m = len(err)
        J = [[0.0] * n for _ in range(m)]
        h = 1e-6
        for k in range(n):
            qp, qm = list(q), list(q)
            qp[k] += h
            qm[k] -= h
            rp = _residual(robot, qp, target, axis, aim, orient)
            rm = _residual(robot, qm, target, axis, aim, orient)
            for r in range(m):
                J[r][k] = -(rp[r] - rm[r]) / (2 * h)  # Jacobian of the tool quantities, not of the error
        # Damped least squares: dq = J^T (J J^T + λ² I)^-1 err
        A = [[sum(J[r][k] * J[c][k] for k in range(n)) + (damping ** 2 if r == c else 0.0) for c in range(m)]
             for r in range(m)]
        y = _solve_linear(A, err)
        dq = [sum(J[r][k] * y[r] for r in range(m)) for k in range(n)]
        step = max(abs(d) for d in dq) if dq else 0.0
        if step > 0.3:
            dq = [d * 0.3 / step for d in dq]
        q = [min(max(a + d, l), hh) for a, d, l, hh in zip(q, dq, lo, hi)]
    pos, ang = _errors(robot, q, target, axis, aim, orient)
    return q, pos, ang


def solve(robot: RobotVal, seed: list[float] | None, target=None, axis=None, aim=None, orient=None):
    """General IK: any of position `target`, tool-axis direction `axis`, or `aim` (point the tool axis at a point).

    Returns joint angles (radians) or raises MechError. Only the reach bound is a proof of
    unreachability; any other failure is reported as inconclusive (spec 9.3).
    """
    if target is not None:
        dist = math.sqrt(sum(t * t for t in target))
        bound = max_reach(robot)
        if dist > bound + IK_TOLERANCE_M:
            raise MechError(
                "IK_UNREACHABLE",
                f"target is {dist * 1000:.4g} mm from the base origin, beyond the arm's maximum reach "
                f"of {bound * 1000:.4g} mm",
                notes=["this is a proven bound: the sum of all link offsets and the tool offset"],
            )
    lo = [j.lower.n for j in robot.movable]
    hi = [j.upper.n for j in robot.movable]
    seeds = [seed] if seed is not None else []
    seeds.append([(l + h) / 2 for l, h in zip(lo, hi)])
    for frac in (0.25, 0.75, 0.1, 0.9, 0.4, 0.6):
        seeds.append([l + frac * (h - l) for l, h in zip(lo, hi)])
    best = None
    for s in seeds:
        q, pos, ang = _solve_from(robot, s, target, axis, aim, orient)
        score = pos + AXIS_WEIGHT_M * ang
        if best is None or score < best[3]:
            best = (q, pos, ang, score)
        if pos < IK_TOLERANCE_M and ang < AXIS_TOLERANCE_RAD:
            return q
    assert best is not None
    _, pos, ang, _ = best
    parts = []
    if target is not None:
        parts.append(f"position off by {pos * 1000:.3g} mm")
    if (axis is not None or aim is not None) and orient is None:
        parts.append(f"tool axis off by {math.degrees(ang):.3g}°")
    if orient is not None:
        parts.append(f"orientation off by {math.degrees(ang):.3g}°")
    raise MechError(
        "SOLVER_INCONCLUSIVE",
        f"inverse kinematics did not converge; best attempt: {', '.join(parts)} "
        f"after {len(seeds)} starting points",
        notes=["this result does not establish that the target is unreachable (spec 9.3)"],
        help="try a seed close to the expected pose, relax the target, or check the joint limits",
    )


def ik(robot: RobotVal, target, seed: list[float] | None, axis=None, orient=None):
    """Position IK, optionally with a tool-axis direction (spec 2.3: position + tool axis) or a full
    orientation of the last link (6 constraints: an arm with fewer joints usually cannot meet it)."""
    if axis is not None and orient is not None:
        raise MechError("MOTION_INVALID", "give either axis: or orientation:, not both",
                        help="orientation: already fixes the tool axis")
    return solve(robot, seed, target=target, axis=axis, orient=orient), 0.0


def aim(robot: RobotVal, at, seed: list[float] | None):
    """Point the tool axis at a point (e.g. a camera at a target), position left free."""
    return solve(robot, seed, aim=at)


# ------------------------------------------------------------------ checker and evaluator hooks
# (registered in domains.py; the checker and evaluator dispatch here)

from . import typesys as T
from . import units as _units
from .syntax import ArrayLit


def _register_members() -> None:
    L = T.QType(_units.dim(L=1))
    T.OPAQUE_MEMBERS["Workspace"] = {
        "samples": T.INT, "max_reach": L, "reach_bound": L, "lowest": L, "highest": L,
        "worst_deviation": L, "worst_at": T.ArrayType(T.ANGLE), "coverage": T.TEXT,
    }
    torque = T.QType(_units.dim(M=1, L=2, T=-2), _units.TORQUE)
    T.OPAQUE_MEMBERS["Motor"] = {"continuous": torque, "peak": T.OptionType(torque),
                                 "max_speed": T.OptionType(T.QType(_units.dim(T=-1), _units.ANGULAR_VELOCITY))}


_register_members()


T.NAMEABLE_OPAQUE.update({"Motor", "Transmission"})


def ret_type(ck, fn: str, bound: dict, e):
    if fn in ("motor", "transmission"):
        return T.OpaqueType(fn.capitalize())
    if fn == "workspace":
        method_arg = bound.get("method")
        if method_arg is not None and getattr(method_arg[0].value, "value", None) not in ("worst_case_linear", "rss"):
            ck.diags.error("TEST_METHOD_INVALID", "workspace method must be \"worst_case_linear\" or \"rss\"",
                           method_arg[0].span)
            return T.ERROR
        return T.OpaqueType("Workspace")
    if fn == "link_from":
        part_t = bound["part"][1]
        for key in ("joint", "next"):
            if key in bound:
                f_t = bound[key][1]
                if f_t.feature not in part_t.features:  # type: ignore[attr-defined]
                    ck.diags.error("FEATURE_REFERENCE_INVALID", f"link_from: '{f_t.feature}' is not a feature of "  # type: ignore[attr-defined]
                                   "this part", bound[key][0].span,
                                   notes=[f"features of this part: {', '.join(sorted(part_t.features)) or 'none'}"])  # type: ignore[attr-defined]
                    return T.ERROR
                if f_t.kind not in ("", "bore"):  # type: ignore[attr-defined]
                    ck.diags.error("TYPE_MISMATCH", f"link_from: a joint sits in a bore; '{f_t.feature}' is a "  # type: ignore[attr-defined]
                                   f"{f_t.kind}", bound[key][0].span)  # type: ignore[attr-defined]
                    return T.ERROR
        if not part_t.material:  # type: ignore[attr-defined]
            ck.diags.error("MATERIAL_MISSING", "link_from needs the part's material to compute its mass", e.span,
                           help="assign one first: mat.assign(part, mat.named(\"pla\"))")
            return T.ERROR
        return T.LinkType("next" in bound)
    if fn in JOINT_FNS:
        if "link" in bound and ("mass" in bound or "com" in bound):
            ck.diags.error("ARGUMENT_CONFLICT", "give either link: (mass properties) or mass:/com:, not both",
                           bound["link"][0].span, help="link: already supplies the mass, centre of mass and inertia")
            return T.ERROR
        return T.JointType(bound["name"][0].value.value, fn)  # type: ignore[attr-defined]
    if fn == "from_urdf":
        from . import urdf_import
        from .std_replay import resolve

        base_ref: FrameRef = bound["base"][1]  # type: ignore[assignment]
        p = resolve(ck, e, bound["file"][0].value.value)
        if p is None:
            return T.ERROR
        try:
            imp = urdf_import.read(p.read_text(encoding="utf-8"),
                                   bound["tip"][0].value.value if "tip" in bound else None)
        except urdf_import.UrdfError as err:
            ck.diags.error(err.code, f"{p.name}: {err}", e.span, help=err.help)
            return T.ERROR
        owner = getattr(ck, "std_owner", None)
        if owner is not None:  # the file is an input of the declaration (incremental builds hash it)
            ck.file_inputs.setdefault(owner, set()).add(str(p))
        ck.replay_files[id(e)] = imp
        for note in imp.notes:
            ck.diags.warning("URDF_AXIS_FLIPPED", f"{p.name}: {note}", e.span)
        movable = [j for j in imp.joints if j.kind != "fixed"]
        if not movable:
            ck.diags.error("URDF_INVALID", f"{p.name}: the chain to its tip has no joint that moves", e.span)
            return T.ERROR
        return T.RobotType(base_ref.sym, len(movable), tuple(j.name for j in movable), tuple(j.kind for j in movable))
    if fn == "chain":
        base: FrameRef = bound["base"][1]  # type: ignore[assignment]
        joints_arg = bound["joints"][0]
        n = len(joints_arg.value.items) if isinstance(joints_arg.value, ArrayLit) else None
        if n == 0:
            ck.diags.error("TYPE_MISMATCH", "a robot needs at least one joint", joints_arg.span)
            return T.ERROR
        names = kinds = None
        if n is not None:
            jts = [ck.node_types.get(id(i)) for i in joints_arg.value.items]
            if all(isinstance(j, T.JointType) and j.joint for j in jts):
                movable = [j for j in jts if j.kind != "fixed"]  # type: ignore[union-attr]
                names = tuple(j.joint for j in movable)  # type: ignore[union-attr]
                kinds = tuple(j.kind for j in movable)  # type: ignore[union-attr]
                n = len(movable)
                if n == 0:
                    ck.diags.error("TYPE_MISMATCH", "a robot needs at least one joint that moves", joints_arg.span)
                    return T.ERROR
        return T.RobotType(base.sym, n, names, kinds)
    robot: T.RobotType = bound["robot"][1]  # type: ignore[assignment]
    mixed = bool(robot.kinds) and any(k != "revolute" for k in robot.kinds)
    jv_t = T.JointVectorType(robot.base, robot.names, robot.kinds or ()) if robot.names else None
    if fn == "q":
        return _ret_q(ck, robot, bound, e, jv_t)
    for key in ("q", "seed", "start", "goal"):
        if mixed and key in bound and isinstance(bound[key][1], T.ArrayType):
            slide = next(nm for nm, k in zip(robot.names, robot.kinds) if k == "prismatic")  # type: ignore[arg-type]
            ck.diags.error("TYPE_MISMATCH", f"'{key}' is a list of angles, but joint '{slide}' of this robot slides",
                           bound[key][0].span, help="give joint values by name: mech.q(robot, "
                           + ", ".join(f"{nm}: …" for nm in robot.names) + ")")  # type: ignore[union-attr]
            return T.ERROR
    for key in ("q", "seed", "start", "goal"):
        if key in bound and isinstance(bound[key][1], T.JointVectorType):
            jv: T.JointVectorType = bound[key][1]  # type: ignore[assignment]
            if robot.names is not None and (jv.base is not robot.base or jv.names != robot.names):
                ck.diags.error("JOINT_VECTOR_MISMATCH",
                               f"'{key}' holds angles for joints ({', '.join(jv.names)}) of the robot on "
                               f"'{jv.base.name}', but this robot has joints ({', '.join(robot.names)})",  # type: ignore[attr-defined]
                               bound[key][0].span, help="use angles computed for this robot (e.g. its own ik)")
                return T.ERROR
    for key in ("q", "seed", "max_torque", "start", "goal"):
        if key in bound and robot.joints is not None:
            arg = bound[key][0]
            if isinstance(arg.value, ArrayLit) and len(arg.value.items) != robot.joints:
                what = "torques" if key == "max_torque" else "angles"
                ck.diags.error("JOINT_COUNT_MISMATCH", f"this robot has {robot.joints} joints, but "
                                 f"'{key}' gives {len(arg.value.items)} {what}", arg.span)
                return T.ERROR
    for key in ("target", "at", "axis"):
        if key not in bound or not isinstance(bound[key][1], T.FramedType):
            continue
        arg, pt = bound[key]
        if pt.frame is not robot.base:  # type: ignore[attr-defined]
            ck.diags.error(
                "FRAME_MISMATCH",
                f"'{key}' is a {pt}, but the robot works in '{robot.base.name}'",  # type: ignore[attr-defined]
                arg.span, help="express it in the robot's base frame, or transform it with .apply()",
            )
            return T.ERROR
    if fn == "fk":
        return T.FramedType("Point", robot.base)
    angles = jv_t if jv_t is not None else T.ArrayType(T.ANGLE)
    if fn in ("ik", "aim"):
        return angles
    if fn == "try_ik":  # solver failures become err(reason) instead of stopping the build (spec 5.4)
        return T.ResultType(angles, T.TEXT)
    if fn == "tool_axis":
        return T.FramedType("Direction", robot.base)
    if fn == "ik_found":
        return T.BOOL
    if fn == "torque_check":
        return T.OpaqueType("TestResult")
    if fn == "gravity_torques":
        if mixed:  # torques for revolute joints, forces for prismatic ones: named, not a plain list
            return T.JointVectorType(robot.base, robot.names, robot.kinds, "effort")
        return T.ArrayType(T.QType(_units.dim(M=1, L=2, T=-2), _units.TORQUE, True))
    return T.QType(_units.dim(L=1))  # max_reach, sim.fk_agreement, sim.hold


def workspace(robot: RobotVal, samples: int, seed: int, method: str) -> WorkspaceVal:
    """Seeded random configurations within the joint limits: reach extents and the largest tool-position
    tolerance band. A sampled result, so it says how it was sampled; only reach_bound is proven."""
    import random

    from . import tolerance as tol
    from . import units
    from .evaluator import MECH_OPS, Q

    if not 1 <= samples <= 20000:
        raise MechError("EVAL_BUDGET_EXCEEDED", f"samples must be between 1 and 20000, found {samples}")
    rng = random.Random(seed)
    L = units.dim(L=1)
    mm = units.lookup("mm")
    best = (0.0, None)
    far, low, high = 0.0, math.inf, -math.inf
    for _ in range(samples):
        q = []
        for j in robot.movable:
            v = rng.uniform(j.lower.n, j.upper.n)
            q.append(Q(v, units.DIMLESS, units.ANGLE) if j.kind == "revolute" else Q(v, L))
        tip = fk(robot, q, MECH_OPS)
        far = max(far, math.sqrt(sum(c.n ** 2 for c in tip)))
        low, high = min(low, tip[2].n), max(high, tip[2].n)
        halves = []
        for c in tip:
            if not c.c:
                halves.append(0.0)
                continue
            r = tol.analyze(c.n, c.c)
            halves.append(max(abs(r.wc_lower), abs(r.wc_upper)) if method == "worst_case_linear" else r.rss_half)
        dev = math.sqrt(sum(h * h for h in halves))
        # a deviation equal to the worst so far within rounding keeps the first: last-digit noise in sin and cos
        # differs between maths libraries, and must not pick a different configuration on another computer
        if best[1] is None or dev > best[0] * (1 + 1e-9):
            best = (dev, q)
    cover = (f"{samples} seeded random configurations (seed {seed}) uniformly within the joint limits, "
             f"{method} per axis; sampled, not exhaustive: extremes may lie between samples")
    return WorkspaceVal(Q(float(samples), units.DIMLESS), Q(far, L, None, mm), Q(max_reach(robot), L, None, mm),
                        Q(low, L, None, mm), Q(high, L, None, mm), Q(best[0], L, None, mm), best[1] or [], cover)


def link_from(part, joint, nxt) -> LinkVal:
    """Mass properties of a part about its joint bore, and the vector to its next bore (spec 7.3, 9.2).

    A bore's joint point is its axis at the part's mid-thickness. Feature positions keep their
    tolerances, so the offsets carry them into kinematics."""
    from dataclasses import replace as _replace

    from .evaluator import Q, qsub
    from .std_material import properties

    from .std_cad import CadError, own_feature

    try:
        for f in (joint, nxt):
            if f is not None:
                own_feature(part, f, "link_from")
    except CadError as err:
        raise MechError(err.code, str(err), help=err.help) from None
    bb = part.shape.val().BoundingBox()
    zmid = Q((bb.zmin + bb.zmax) / 2 / 1000, _units_L(), None, _mm_unit())
    point = [joint.x, joint.y, zmid]
    props = properties(part)
    shifted = _replace(props, com=[qsub(c, p) for c, p in zip(props.com, point)])
    to_next = None
    if nxt is not None:
        to_next = [qsub(nxt.x, joint.x), qsub(nxt.y, joint.y), Q(0.0, _units_L(), None, _mm_unit())]
    return LinkVal(shifted, point, to_next)


def _units_L():
    from . import units
    return units.dim(L=1)


def _mm_unit():
    from . import units
    return units.lookup("mm")


def torque_check(robot: RobotVal, q: list, payload, duty: str, method: str):
    """Can every motor hold this pose against gravity? pass / fail / unknown (spec 9.4, B06).

    Required joint torque is the static gravity torque (rigid links, no acceleration). Available joint
    torque is motor torque (continuous or peak) x ratio x drive efficiency: holding a load that would
    back-drive the joint is treated like lifting it, which is the conservative case. A joint without a
    motor model, or a sliding joint (no force-actuator model yet), makes the whole check unknown."""
    from . import units
    from .evaluator import MECH_OPS, Q, qmul
    from .std_test import TestVal, band

    needed = gravity_torques(robot, q, payload, MECH_OPS)
    lines, statuses = [], []
    for j, tau in zip(robot.movable, needed):
        req = band(tau, method)
        req_hi = max(abs(req[0]), abs(req[1]))
        req_lo = 0.0 if req[0] <= 0 <= req[1] else min(abs(req[0]), abs(req[1]))
        if j.kind == "prismatic":
            statuses.append("unknown")
            lines.append(f"? {j.name}: needs {req_hi:.4g} N along its slide; no force-actuator model for slides yet")
            continue
        if j.motor is None:
            if req_hi < 1e-12:
                lines.append(f"✓ {j.name}: carries no gravity load in this pose")
                statuses.append("pass")
                continue
            statuses.append("unknown")
            lines.append(f"? {j.name}: needs {req_hi:.4g} N·m but has no motor model (unknown, not a pass)")
            continue
        motor_t = j.motor.continuous if duty == "continuous" else j.motor.peak
        if motor_t is None:
            statuses.append("unknown")
            lines.append(f"? {j.name}: the motor has no peak torque value")
            continue
        tr = j.transmission or TransmissionVal(1.0, 1.0)
        avail = qmul(motor_t, Q(tr.ratio * tr.efficiency, units.DIMLESS))
        have = band(avail, method)
        if req_hi <= have[0]:
            status, mark = "pass", "✓"
        elif req_lo > have[1]:
            status, mark = "fail", "✗"
        else:
            status, mark = "unknown", "?"
        statuses.append(status)
        via = f"{duty} {motor_t.n:.4g} N·m × ratio {tr.ratio:g} × efficiency {tr.efficiency:g}"
        lines.append(f"{mark} {j.name}: needs {req_hi:.4g} N·m, has {have[0]:.4g} N·m ({via})")
    overall = "fail" if "fail" in statuses else ("unknown" if "unknown" in statuses else "pass")
    head = (f"torque check ({duty} duty, {method}): {overall}; assumes a static pose, rigid links and the "
            "stated transmission losses")
    return TestVal(overall, "\n".join([head] + ["  " + ln for ln in lines]))


def _ret_q(ck, robot, bound: dict, e, jv_t):
    if jv_t is None:
        ck.diags.error("TYPE_MISMATCH", "mech.q needs a robot whose joints are written out in mech.chain([...])",
                       e.span)
        return T.ERROR
    given = {k: v for k, v in bound.items() if k != "robot"}
    for name, (arg, at) in given.items():
        if name not in robot.names:
            import difflib
            guess = difflib.get_close_matches(name, list(robot.names), n=1)
            ck.diags.error("MEMBER_UNDEFINED", f"this robot has no joint named '{name}'", arg.span,
                           help=f"did you mean '{guess[0]}'?" if guess else f"joints: {', '.join(robot.names)}")
            return T.ERROR
        want = jv_t.member(name)
        if not (isinstance(at, T.QType) and at.dim == want.dim and (at.kind == want.kind or want.kind is None)):
            ck.diags.error("TYPE_MISMATCH", f"joint '{name}' takes {'an angle' if want == T.ANGLE else 'a length'}, "
                           f"found {at}", arg.span)
            return T.ERROR
    missing = [nm for nm in robot.names if nm not in given]
    if missing:
        ck.diags.error("JOINT_COUNT_MISMATCH", f"mech.q is missing joint value(s) for {', '.join(missing)}", e.span)
        return T.ERROR
    return jv_t


def call(ev, fn: str, e, env, owner):
    from .evaluator import (MECH_OPS, Q, Vec3, _fail, qadd, qmul)  # noqa: F401
    from dataclasses import replace  # noqa: F401
    from . import units  # noqa: F401
    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    zero3 = (MECH_OPS.zero_len,) * 3
    try:
        if fn in JOINT_FNS:
            link = a.get("link")
            if isinstance(link, LinkVal):
                link = link.props
            if fn != "fixed" and a["lower"].n > a["upper"].n:  # type: ignore[union-attr]
                raise MechError("JOINT_LIMIT", f"joint '{a['name']}': lower limit is above the upper limit")
            return JointVal(a["name"], a.get("axis") or "z", tuple(a["offset"]),  # type: ignore[arg-type]
                            a.get("lower"), a.get("upper"),
                            link.mass if link else a.get("mass") or Q(0.0, units.dim(M=1)),  # type: ignore[union-attr]
                            tuple(link.com if link else a.get("com") or zero3),  # type: ignore[union-attr]
                            a["radius"].n if "radius" in a else 0.0,  # type: ignore[union-attr]
                            link.inertia if link else None, fn,  # type: ignore[union-attr]
                            a.get("motor"), a.get("transmission"))
        if fn == "link_from":
            return link_from(a["part"], a["joint"], a.get("next"))
        if fn == "workspace":
            return workspace(a["robot"], int(a["samples"].n), int(a["seed"].n),
                             a.get("method") or "worst_case_linear")
        if fn == "motor":
            cont, peak = a["continuous"], a.get("peak")
            if cont.n <= 0 or (peak is not None and peak.n < cont.n):  # type: ignore[union-attr]
                raise MechError("ACTUATOR_INVALID", "a motor's continuous torque must be positive, and its peak "
                                "torque at least the continuous one")
            return MotorVal(cont, peak, a.get("max_speed"))
        if fn == "transmission":
            ratio, eff = a["ratio"].n, a["efficiency"].n  # type: ignore[union-attr]
            back = a["back_efficiency"].n if "back_efficiency" in a else None  # type: ignore[union-attr]
            sign = int(a["sign"].n) if "sign" in a else 1  # type: ignore[union-attr]
            if ratio <= 0 or not 0 < eff <= 1 or (back is not None and not 0 <= back <= 1) or sign not in (1, -1):
                raise MechError("ACTUATOR_INVALID", "a transmission needs ratio > 0, 0 < efficiency <= 1, "
                                "0 <= back_efficiency <= 1 and sign 1 or -1")
            return TransmissionVal(ratio, eff, back, sign)
        if fn == "from_urdf":
            from .urdf_import import to_robot

            return to_robot(ev.ck.replay_files[id(e)], a["base"], a.get("tool"))
        if fn == "chain":
            return RobotVal(a["base"], list(a["joints"]), tuple(a["tool"]),  # type: ignore[arg-type]
                            a.get("tool_axis") or "z",  # type: ignore[arg-type]
                            a["base_radius"].n if "base_radius" in a else 0.0)  # type: ignore[union-attr]
        robot: RobotVal = a["robot"]  # type: ignore[assignment]
        if fn == "max_reach":
            return Q(max_reach(robot), units.dim(L=1), None, units.lookup("mm"))
        if fn == "fk":
            return Vec3("Point", robot.base, fk(robot, list(a["q"]), MECH_OPS))  # type: ignore[arg-type]
        if fn == "torque_check":
            return torque_check(robot, list(a["q"]), a.get("payload"), a.get("duty") or "continuous",
                                a.get("method") or "worst_case_linear")
        if fn == "q":
            return [ev.eval(next(x.value for x in e.args if x.name == nm), env, owner) for nm in robot.names]
        if fn == "gravity_torques":
            ts = gravity_torques(robot, list(a["q"]), a.get("payload"), MECH_OPS)  # type: ignore[arg-type]
            return [replace(t, kind=units.TORQUE if j.kind == "revolute" else None, unit=None)
                    for t, j in zip(ts, robot.movable)]

        def deg_list(q):  # solver output, typed per joint: angles in degrees, slides in millimetres
            return [Q(x, units.DIMLESS, units.ANGLE, units.lookup("deg")) if j.kind == "revolute"
                    else Q(x, units.dim(L=1), None, units.lookup("mm")) for x, j in zip(q, robot.movable)]

        seed = [q.n for q in a["seed"]] if "seed" in a else None  # type: ignore[union-attr]
        if fn == "tool_axis":
            check_limits(robot, list(a["q"]))  # type: ignore[arg-type]
            _, ax = fk_pose(robot, [q.n for q in a["q"]])  # type: ignore[union-attr]
            return Vec3("Direction", robot.base, tuple(Q(c, units.DIMLESS) for c in ax))  # type: ignore[arg-type]
        if fn == "aim":
            at = tuple(c.n for c in a["at"].xyz)  # type: ignore[union-attr]
            return deg_list(aim(robot, at, seed))
        target = tuple(c.n for c in a["target"].xyz)  # type: ignore[union-attr]
        axis = tuple(c.n for c in a["axis"].xyz) if "axis" in a else None  # type: ignore[union-attr]
        orient = (tuple(tuple(x.n for x in row) for row in a["orientation"].m)  # type: ignore[union-attr]
                  if "orientation" in a else None)
        if fn == "ik_found":
            try:
                ik(robot, target, None, axis, orient)
                return True
            except MechError:
                return False
        if fn == "try_ik":
            from .evaluator import ResVal
            try:
                q, _ = ik(robot, target, seed, axis, orient)
            except MechError as err:
                if err.code not in IK_FAILURES:
                    raise
                return ResVal(False, f"{err.code}: {err}")
            return ResVal(True, deg_list(q))
        q, _ = ik(robot, target, seed, axis, orient)
        return deg_list(q)
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
