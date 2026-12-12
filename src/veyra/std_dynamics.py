"""std.dynamics: rigid-body dynamics of a serial robot (spec 9.4; roadmap item 44).

Convention (spec 9.4):  M(q) qdd + c(q, qd) + gravity_effort(q) = actuator_effort
(no losses, no external wrench in this first slice).

    dyn.inverse(robot, q, qd, qdd, payload:)   joint efforts for a motion (recursive Newton-Euler)
    dyn.forward(robot, q, qd, efforts)         joint accelerations those efforts produce
    dyn.mass_matrix(robot, q)                  M(q), kg·m²
    dyn.jacobian(robot, q, length_scale:)      6 x n, linear rows divided by length_scale (dimensionless)
    dyn.manipulability(robot, q, length_scale:)   sqrt(det(Jᵀ J)) of that scaled Jacobian
    dyn.condition(robot, q, length_scale:)        its condition number (large near a singularity)

Mixing translation and rotation needs a declared length (spec 6.5): without `length_scale` a
singularity measure would silently depend on the units chosen, so it is required.

Links use their mass, centre of mass and inertia tensor (from `link: mat.properties(part)`), or a point
mass when no tensor is given. Values are nominal: tolerances are not carried through dynamics yet.
This slice covers revolute and fixed joints; robots with sliding joints are refused with a clear error.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units
from .std_mechanics import AXES, MechError, RobotVal, _mm, _mv, _rot, check_limits

G = (0.0, 0.0, -9.80665)

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "inverse": (("robot", "robot", True), ("q", "angles", True), ("qd", "angvels", True), ("qdd", "angaccs", True),
                ("payload", "mass", False)),
    "forward": (("robot", "robot", True), ("q", "angles", True), ("qd", "angvels", True),
                ("efforts", "torques", True), ("payload", "mass", False)),
    "mass_matrix": (("robot", "robot", True), ("q", "angles", True)),
    "jacobian": (("robot", "robot", True), ("q", "angles", True), ("length_scale", "length", True)),
    "manipulability": (("robot", "robot", True), ("q", "angles", True), ("length_scale", "length", True)),
    "condition": (("robot", "robot", True), ("q", "angles", True), ("length_scale", "length", True)),
}


# ------------------------------------------------------------------ vector helpers


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _scale(a, k):
    return tuple(x * k for x in a)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _t(m):
    return tuple(tuple(m[j][i] for j in range(3)) for i in range(3))


# ------------------------------------------------------------------ kinematics of each link


def _frames(robot: RobotVal, q: list[float]):
    """For each joint: (joint, origin, R after the joint, axis in base) on nominal floats."""
    origin = (0.0, 0.0, 0.0)
    R = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    out = []
    for j, v in zip(robot.joints, robot.expand(q)):
        origin = _add(origin, _mv(R, tuple(c.n for c in j.offset)))
        axis = _mv(R, AXES[j.axis])
        if j.kind == "revolute":
            R = _mm(R, _rot(j.axis, v + j.zero))
        out.append((j, origin, R, axis))
    tip = _add(origin, _mv(R, tuple(c.n for c in robot.tool)))
    return out, tip


def _inertia_world(j, R):
    if j.inertia is None:
        return ((0.0,) * 3,) * 3
    i_link = tuple(tuple(j.inertia.m[r][c].n for c in range(3)) for r in range(3))
    return _mm(_mm(R, i_link), _t(R))


def rnea(robot: RobotVal, q: list[float], qd: list[float], qdd: list[float], payload: float = 0.0,
         gravity: bool = True) -> list[float]:
    """Recursive Newton-Euler in the base frame: the effort each movable joint must supply."""
    frames, tip = _frames(robot, q)
    qd_all, qdd_all = robot.expand(qd), robot.expand(qdd)
    w = (0.0, 0.0, 0.0)
    dw = (0.0, 0.0, 0.0)
    a = _scale(G, -1.0) if gravity else (0.0, 0.0, 0.0)  # base "accelerates upward": gravity on every link
    prev = (0.0, 0.0, 0.0)
    state = []
    for (j, p, R, axis), v, acc in zip(frames, qd_all, qdd_all):
        d = _sub(p, prev)
        a = _add(a, _add(_cross(dw, d), _cross(w, _cross(w, d))))  # origin acceleration, before this joint moves
        if j.kind == "revolute":
            dw = _add(dw, _add(_scale(axis, acc), _cross(w, _scale(axis, v))))
            w = _add(w, _scale(axis, v))
        com = _mv(R, tuple(c.n for c in j.com))
        a_c = _add(a, _add(_cross(dw, com), _cross(w, _cross(w, com))))
        m = j.mass.n
        f = _scale(a_c, m)
        iw = _inertia_world(j, R)
        n = _add(_mv(iw, dw), _cross(w, _mv(iw, w)))
        state.append((j, p, axis, com, f, n, a, w, dw))
        prev = p
    # payload: a point mass at the tool, carried by the last link
    j_last, p_last, _, _, _, _, a_last, w_last, dw_last = state[-1]
    r_tip = _sub(tip, p_last)
    a_tip = _add(a_last, _add(_cross(dw_last, r_tip), _cross(w_last, _cross(w_last, r_tip))))
    f_next = _scale(a_tip, payload)
    n_next = _cross(r_tip, f_next)  # about the last joint's origin
    p_next = p_last
    efforts = []
    for j, p, axis, com, f, n, *_ in reversed(state):
        n_next = _add(n_next, _cross(_sub(p_next, p), f_next))  # carry the outer wrench to this origin
        f_tot = _add(f, f_next)
        n_tot = _add(_add(n, _cross(com, f)), n_next)
        if j.kind == "revolute":
            efforts.append(_dot(axis, n_tot))
        elif j.kind == "prismatic":
            efforts.append(_dot(axis, f_tot))
        f_next, n_next, p_next = f_tot, n_tot, p
    return list(reversed(efforts))


def mass_matrix(robot: RobotVal, q: list[float]) -> list[list[float]]:
    n = len(robot.movable)
    zero = [0.0] * n
    cols = [rnea(robot, q, zero, [1.0 if k == i else 0.0 for k in range(n)], gravity=False) for i in range(n)]
    return [[cols[c][r] for c in range(n)] for r in range(n)]


def _solve(m: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    a = [row[:] + [b[i]] for i, row in enumerate(m)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[piv][c]) < 1e-15:
            raise MechError("DYNAMICS_SINGULAR", "the mass matrix is singular here: a joint drives no mass or "
                            "inertia, so its acceleration is undefined",
                            help="give every moving link a mass (and inertia) before asking for forward dynamics")
        a[c], a[piv] = a[piv], a[c]
        for r in range(n):
            if r != c:
                k = a[r][c] / a[c][c]
                a[r] = [x - k * y for x, y in zip(a[r], a[c])]
    return [a[i][n] / a[i][i] for i in range(n)]


def forward(robot: RobotVal, q, qd, efforts, payload: float = 0.0) -> list[float]:
    bias = rnea(robot, q, qd, [0.0] * len(q), payload)
    return _solve(mass_matrix_with_payload(robot, q, payload), [t - b for t, b in zip(efforts, bias)])


def mass_matrix_with_payload(robot, q, payload):
    n = len(robot.movable)
    zero = [0.0] * n
    cols = [rnea(robot, q, zero, [1.0 if k == i else 0.0 for k in range(n)], payload, gravity=False)
            for i in range(n)]
    return [[cols[c][r] for c in range(n)] for r in range(n)]


def jacobian(robot: RobotVal, q: list[float], length_scale: float) -> list[list[float]]:
    """Geometric Jacobian at the tool point; linear rows divided by length_scale."""
    frames, tip = _frames(robot, q)
    cols = []
    for j, p, _, axis in frames:
        if j.kind == "revolute":
            cols.append(_scale(_cross(axis, _sub(tip, p)), 1 / length_scale) + axis)
        elif j.kind == "prismatic":
            cols.append(_scale(axis, 1 / length_scale) + (0.0, 0.0, 0.0))
    return [[c[r] for c in cols] for r in range(6)]


def _sym_eigen(a: list[list[float]]) -> list[float]:
    """Eigenvalues of a small symmetric matrix (cyclic Jacobi)."""
    n = len(a)
    a = [row[:] for row in a]
    for _ in range(100):
        off = sum(a[i][j] ** 2 for i in range(n) for j in range(n) if i != j)
        if off < 1e-24:
            break
        for p in range(n):
            for r in range(p + 1, n):
                if abs(a[p][r]) < 1e-30:
                    continue
                theta = (a[r][r] - a[p][p]) / (2 * a[p][r])
                t = (1 if theta >= 0 else -1) / (abs(theta) + math.sqrt(theta * theta + 1))
                c = 1 / math.sqrt(t * t + 1)
                s = t * c
                for k in range(n):
                    akp, akr = a[k][p], a[k][r]
                    a[k][p], a[k][r] = c * akp - s * akr, s * akp + c * akr
                for k in range(n):
                    apk, ark = a[p][k], a[r][k]
                    a[p][k], a[r][k] = c * apk - s * ark, s * apk + c * ark
    return sorted(a[i][i] for i in range(n))


def _jtj(jm):
    n = len(jm[0])
    return [[sum(jm[r][i] * jm[r][k] for r in range(6)) for k in range(n)] for i in range(n)]


def manipulability(robot, q, length_scale) -> float:
    ev = _sym_eigen(_jtj(jacobian(robot, q, length_scale)))
    return math.sqrt(max(0.0, math.prod(ev)))


def condition(robot, q, length_scale) -> float:
    ev = _sym_eigen(_jtj(jacobian(robot, q, length_scale)))
    if ev[0] <= 1e-24 * max(ev[-1], 1e-300):
        return math.inf
    return math.sqrt(ev[-1] / ev[0])


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    robot: T.RobotType = bound["robot"][1]  # type: ignore[assignment]
    if robot.kinds and any(k == "prismatic" for k in robot.kinds):
        ck.diags.error("TYPE_NOT_YET_SUPPORTED", f"dyn.{fn}: robots with sliding joints are not supported by "
                       "std.dynamics yet", e.span, help="mechanics (FK, IK, gravity) already handle them")
        return T.ERROR
    for key in ("q", "qd", "qdd", "efforts"):
        if key in bound and robot.joints is not None:
            arg = bound[key][0]
            from .syntax import ArrayLit
            if isinstance(arg.value, ArrayLit) and len(arg.value.items) != robot.joints:
                ck.diags.error("JOINT_COUNT_MISMATCH", f"this robot has {robot.joints} joints, but '{key}' gives "
                               f"{len(arg.value.items)} values", arg.span)
                return T.ERROR
    if fn == "inverse":
        return T.ArrayType(T.QType(units.dim(M=1, L=2, T=-2), units.TORQUE))
    if fn == "forward":
        return T.ArrayType(T.QType(units.dim(T=-2)))
    if fn == "mass_matrix":
        return T.ArrayType(T.ArrayType(T.QType(units.dim(M=1, L=2))))
    if fn == "jacobian":
        return T.ArrayType(T.ArrayType(T.SCALAR))
    return T.SCALAR


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    robot: RobotVal = a["robot"]
    try:
        check_limits(robot, list(a["q"]))
        q = [x.n for x in a["q"]]
        payload = a["payload"].n if "payload" in a else 0.0
        if fn == "inverse":
            ts = rnea(robot, q, [x.n for x in a["qd"]], [x.n for x in a["qdd"]], payload)
            return [Q(t, units.dim(M=1, L=2, T=-2), units.TORQUE) for t in ts]
        if fn == "forward":
            acc = forward(robot, q, [x.n for x in a["qd"]], [x.n for x in a["efforts"]], payload)
            return [Q(x, units.dim(T=-2), None, units.parse("rad/s^2")) for x in acc]
        if fn == "mass_matrix":
            return [[Q(x, units.dim(M=1, L=2)) for x in row] for row in mass_matrix(robot, q)]
        scale = a["length_scale"].n
        if scale <= 0:
            raise MechError("DYNAMICS_INVALID", "length_scale must be positive")
        if fn == "jacobian":
            return [[Q(x, units.DIMLESS) for x in row] for row in jacobian(robot, q, scale)]
        value = manipulability(robot, q, scale) if fn == "manipulability" else condition(robot, q, scale)
        if math.isinf(value):
            raise MechError("SINGULAR_CONFIGURATION", "the robot is at a singularity here: some tool motion "
                            "cannot be produced by any joint speed", help="move away from fully stretched or "
                            "aligned-axis poses, or check manipulability instead")
        return Q(value, units.DIMLESS)
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
