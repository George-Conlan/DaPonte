"""std.arm: industrial arms (roadmap item 153). Precision gearboxes, redundant (7-joint) arms and two arms sharing a
workspace.

    import std.arm as arm;
    const wave = arm.harmonic(ratio: 100, rated: 30 [N*m], peak: 60 [N*m], stiffness: 25000 [N*m/rad]);
    mech.revolute("shoulder", ..., motor: m, transmission: wave)      // a gearbox is a transmission
    export const geared = arm.gearbox_check(robot, q, payload: 2 kg);   // output torque within its rating
    export const sag = arm.deflection(robot, q, payload: 2 kg);         // tool error from stiffness and backlash

    export const q = arm.ik(seven, target: p, orientation: r);          // spare joints keep away from limits
    export const swing = arm.self_motion(seven, q);                     // the elbow moves, the tool stays put

    export const gap = arm.clearance(two_arms, q, a: "left", b: "right");
    export const apart = arm.clearance_check(two_arms, poses: [q1, q2], a: "left", b: "right", min: 20 mm);

Gearboxes. Harmonic (strain-wave) drives: high ratio, no backlash, modest efficiency and stiffness. Cycloidal: very
stiff, high shock rating, about 1 arcmin of backlash. Planetary: efficient, more backlash. The defaults are typical
catalogue values; give the datasheet's. The check compares the output torque each joint needs (static gravity, as
mech.torque_check) with the gearbox's rated torque (continuous duty) or peak torque (peak duty). Deflection: each
gearbox twists by torque / stiffness and may sit anywhere in its backlash; the tool moves by the arm's Jacobian
times those angles. Compliance adds as vectors; backlash is the worst case, every joint at the end of its play in
the direction that moves the tool most.

Redundancy. An arm with more joints than its task (seven for position and orientation, four for position alone)
has a family of answers. arm.ik takes the damped pseudo-inverse step toward the task and spends the spare freedom,
in the Jacobian's null space, on moving each joint toward the middle of its range; it reports how close the answer
comes to a limit and how well-conditioned it is (manipulability). arm.self_motion walks through that family from an
answer, in both directions until a joint limit, re-centering the tool each step; the tool's largest drift is
reported, so a broken null space shows.

Two arms. Each link is a capsule: the segment between successive joint origins (and the tool), thickened by the
joint's `radius:`. The clearance is the smallest gap between a capsule of one branch and one of the other.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units
from .std_mechanics import MechError, RobotVal, TransmissionVal, fk_frame

ARCMIN = math.pi / (180 * 60)
L = units.dim(L=1)

T.OPAQUE_MEMBERS["ArmIk"] = {"q": T.ArrayType(T.ANGLE), "reached": T.BOOL, "limit_margin": T.ANGLE,
                             "manipulability": T.SCALAR, "error": T.QType(L), "report": T.TEXT}
T.OPAQUE_MEMBERS["SelfMotion"] = {"swing": T.ArrayType(T.ANGLE), "drift": T.QType(L), "steps": T.INT,
                                  "report": T.TEXT}
TQ = T.QType(units.dim(M=1, L=2, T=-2), units.TORQUE)
T.OPAQUE_MEMBERS["MoveLoads"] = {"peak": T.ArrayType(TQ), "rms": T.ArrayType(TQ), "cube_mean": T.ArrayType(TQ),
                                 "max_speed": T.ArrayType(T.QType(units.dim(T=-1), units.ANGULAR_VELOCITY)),
                                 "report": T.TEXT}
T.OPAQUE_MEMBERS["Deflection"] = {"compliance": T.QType(L), "backlash": T.QType(L), "total": T.QType(L),
                                  "report": T.TEXT}

GEARBOX_ARGS = (("ratio", "scalar", True), ("rated", "torque", True), ("peak", "torque", False),
                ("efficiency", "scalar", False), ("stiffness", "stiffness", False), ("backlash", "angle", False),
                ("life", "time", False), ("rated_speed", "angvel", False))

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "harmonic": GEARBOX_ARGS,
    "cycloidal": GEARBOX_ARGS,
    "planetary": GEARBOX_ARGS,
    # a timed move through joint poses, and what it asks of each drive
    "move_loads": (("robot", "robot", True), ("poses", "any", True), ("time", "time", True),
                   ("payload", "mass", False), ("rate", "frequency", False)),
    "drive_check": (("loads", "any", True), ("hours", "time", True)),
    "gearbox_check": (("robot", "robot", True), ("q", "angles", True), ("payload", "mass", False),
                      ("duty", "duty", False)),
    "deflection": (("robot", "robot", True), ("q", "angles", True), ("payload", "mass", False)),
    "ik": (("robot", "robot", True), ("target", "point", True), ("orientation", "rotation", False),
           ("seed", "angles", False)),
    "self_motion": (("robot", "robot", True), ("q", "angles", True), ("step", "angle", False),
                    ("max_steps", "count", False)),
    "clearance": (("robot", "tree", True), ("q", "angles", True), ("a", "text_literal", True),
                  ("b", "text_literal", True)),
    "clearance_check": (("robot", "tree", True), ("poses", "any", True), ("a", "text_literal", True),
                        ("b", "text_literal", True), ("min", "length", True)),
}

# typical catalogue values, used when the datasheet's are not given: (efficiency, stiffness N*m/rad per N*m rated,
# backlash), and the peak torque as a multiple of the rated
DEFAULTS = {"harmonic": (0.75, 800.0, 0.0, 2.0), "cycloidal": (0.85, 3000.0, 1.0 * ARCMIN, 2.5),
            "planetary": (0.95, 600.0, 10.0 * ARCMIN, 1.8)}
RPM = 2 * math.pi / 60
HOUR = 3600.0
# rated life (hours) at the rated torque and rated speed: strain-wave catalogues rate L10 at 2000 rpm input;
# cycloidal (RV) at 15 rpm output; planetary, typically, at 3000 rpm input
LIFE = {"harmonic": (7000.0, "input", 2000 * RPM), "cycloidal": (6000.0, "output", 15 * RPM),
        "planetary": (20000.0, "input", 3000 * RPM)}


class ArmError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = code, help


class GearboxVal(TransmissionVal):
    """A precision gearbox: a transmission with output ratings, torsional stiffness and backlash."""

    def __init__(self, kind, ratio, efficiency, rated, peak, stiffness, backlash, given, life=None, rated_speed=None):
        super().__init__(ratio, efficiency, None, 1)
        self.kind, self.rated, self.peak, self.stiffness, self.backlash = kind, rated, peak, stiffness, backlash
        self.given = given  # which values came from the datasheet (the rest are typical)
        hours, where, speed = LIFE[kind]
        self.life = life if life is not None else hours * HOUR  # s, at the rated torque and speed
        # the rated speed at the input (motor) side, rad/s
        self.rated_speed = rated_speed if rated_speed is not None else (speed if where == "input" else speed * ratio)

    def life_at(self, torque_avg: float, input_speed_avg: float) -> float:
        """Rated life scaled to the duty: L = L_rated (T_rated / T_avg)^3 (n_rated / n_avg), the catalogue rule."""
        if torque_avg <= 1e-9 or input_speed_avg <= 0:  # no load (or no motion) wears nothing
            return math.inf
        return self.life * (self.rated / torque_avg) ** 3 * (self.rated_speed / input_speed_avg)

    def daponte_fmt(self) -> str:
        typical = [k for k in ("efficiency", "stiffness", "backlash", "life") if k not in self.given]
        note = f"; typical {', '.join(typical)}" if typical else ""
        return (f"Gearbox({self.kind} {self.ratio:g}:1, rated {self.rated:g} N·m, peak {self.peak:g} N·m, "
                f"{self.efficiency:g} efficient, {self.stiffness:.4g} N·m/rad, backlash "
                f"{self.backlash / ARCMIN:.3g} arcmin{note})")

    def daponte_key(self):
        return ("gearbox", self.kind, self.ratio, self.efficiency, self.rated, self.peak, self.stiffness,
                self.backlash)


# ------------------------------------------------------------------ small linear algebra


def _solve(A, b):
    n = len(A)
    M = [list(r) + [v] for r, v in zip(A, b)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-300:
            raise ZeroDivisionError
        M[c], M[p] = M[p], M[c]
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] for i in range(n)]


def _det(A):
    n, M, d = len(A), [list(r) for r in A], 1.0
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-300:
            return 0.0
        if p != c:
            M[c], M[p] = M[p], M[c]
            d = -d
        d *= M[c][c]
        for r in range(c + 1, n):
            f = M[r][c] / M[c][c]
            M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    return d


def _rotvec(R):
    """The rotation vector (axis x angle) of a rotation matrix, accurate at small angles and near 180 degrees."""
    v = (R[2][1] - R[1][2], R[0][2] - R[2][0], R[1][0] - R[0][1])  # 2 sin(angle) axis
    s2 = math.sqrt(sum(c * c for c in v))
    ang = math.atan2(s2 / 2, (R[0][0] + R[1][1] + R[2][2] - 1) / 2)
    if ang < math.pi - 1e-3:
        k = 0.5 if s2 < 1e-15 else ang / s2
        return tuple(k * c for c in v)
    i = max(range(3), key=lambda k: R[k][k])  # near 180 deg: the axis from (R + I) / 2 = a a^T
    a = [0.0, 0.0, 0.0]
    a[i] = math.sqrt(max(0.0, (R[i][i] + 1) / 2))
    for k in range(3):
        if k != i:
            a[k] = (R[i][k] + R[k][i]) / (4 * a[i])
    if sum(x * y for x, y in zip(a, v)) < 0:
        a = [-x for x in a]
    return tuple(ang * x for x in a)


def _error(robot, q, target, orient):
    p, R = fk_frame(robot, q)
    e = [t - c for t, c in zip(target, p)]
    if orient is not None:
        Rt = [[sum(orient[i][k] * R[j][k] for k in range(3)) for j in range(3)] for i in range(3)]  # Rd R^T
        e += list(_rotvec(Rt))
    return e


def jacobian(robot: RobotVal, q, orient: bool, h: float = 1e-7):
    """Columns d(task)/d(q_i): position, then (with orient) the small rotation, by central differences."""
    cols = []
    for i in range(len(q)):
        qp, qm = list(q), list(q)
        qp[i] += h
        qm[i] -= h
        pp, Rp = fk_frame(robot, qp)
        pm, Rm = fk_frame(robot, qm)
        col = [(a - b) / (2 * h) for a, b in zip(pp, pm)]
        if orient:
            D = [[sum(Rp[r][k] * Rm[c][k] for k in range(3)) for c in range(3)] for r in range(3)]  # Rp Rm^T
            col += [x / (2 * h) for x in _rotvec(D)]
        cols.append(col)
    return [[cols[i][r] for i in range(len(q))] for r in range(len(cols[0]))]  # rows: task, cols: joints


def _pinv_apply(J, e, lam):
    """J^T (J J^T + lam^2 I)^-1 e."""
    m = len(J)
    A = [[sum(J[r][k] * J[c][k] for k in range(len(J[0]))) + (lam * lam if r == c else 0.0) for c in range(m)]
         for r in range(m)]
    y = _solve(A, e)
    return [sum(J[r][i] * y[r] for r in range(m)) for i in range(len(J[0]))]


def _null_project(J, v, lam=1e-6):
    """(I - J+ J) v."""
    Jv = [sum(J[r][i] * v[i] for i in range(len(v))) for r in range(len(J))]
    back = _pinv_apply(J, Jv, lam)
    return [a - b for a, b in zip(v, back)]


def manipulability(J) -> float:
    m = len(J)
    JJ = [[sum(J[r][k] * J[c][k] for k in range(len(J[0]))) for c in range(m)] for r in range(m)]
    return math.sqrt(max(0.0, _det(JJ)))


# ------------------------------------------------------------------ redundant IK and self-motion


def _limits(robot):
    return [(j.lower.n, j.upper.n) for j in robot.movable]


W_ROT = 0.3  # metres of position error that one radian of orientation error weighs like


def _werr(robot, q, target, orient):
    e = _error(robot, q, target, orient)
    return e[:3] + [W_ROT * x for x in e[3:]]


def _wjac(robot, q, orient):
    J = jacobian(robot, q, orient is not None)
    return J[:3] + [[W_ROT * x for x in row] for row in J[3:]]


def _solve_task(robot, target, orient, q, lim, iters: int = 300):
    """Levenberg-Marquardt on the weighted task error: a step is kept only when the error falls."""
    lam = 1e-2
    e = _werr(robot, q, target, orient)
    cost = sum(x * x for x in e)
    for _ in range(iters):
        if cost < 1e-22:
            break
        step = _pinv_apply(_wjac(robot, q, orient), e, lam)
        big = max(abs(x) for x in step)
        if big > 0.3:
            step = [x * 0.3 / big for x in step]
        qn = [min(max(v + d, a), b) for v, d, (a, b) in zip(q, step, lim)]
        en = _werr(robot, qn, target, orient)
        cn = sum(x * x for x in en)
        if cn < cost:
            q, e, cost = qn, en, cn
            lam = max(lam / 3, 1e-9)
        else:
            lam *= 4
            if lam > 1e3:
                break
    return q, math.sqrt(cost)


def _margin(q, lim):
    return min(min(v - a, b - v) for v, (a, b) in zip(q, lim))


def _centre(robot, target, orient, q, lim, rounds: int = 60):
    """Spend the spare joints on moving away from limits: a null-space step toward the middle of each range, then
    the task re-solved; kept only while the answer still holds and the nearest limit gets farther."""
    for _ in range(rounds):
        J = _wjac(robot, q, orient)
        grad = [((a + b) / 2 - v) for v, (a, b) in zip(q, lim)]
        d = _null_project(J, grad)
        big = max(abs(x) for x in d) or 1.0
        d = [x * min(1.0, 0.1 / big) for x in d]
        qn, err = _solve_task(robot, target, orient, [v + x for v, x in zip(q, d)], lim, iters=40)
        if err > 1e-9 or _margin(qn, lim) <= _margin(q, lim) + 1e-9:
            break
        q = qn
    return q


def redundant_ik(robot: RobotVal, target, orient, seed=None):
    lim = _limits(robot)
    task = 6 if orient is not None else 3
    seeds = [list(seed)] if seed is not None else []
    for frac in (0.5, 0.35, 0.65, 0.2, 0.8):
        seeds.append([a + frac * (b - a) for a, b in lim])
    for k in range(6):  # a few more, alternating signs joint by joint
        seeds.append([(a + b) / 2 + (0.3 if (i + k) % 2 else -0.3) * (b - a) / 2 for i, (a, b) in enumerate(lim)])
    best = None
    for s in seeds:
        s = [min(max(v, a), b) for v, (a, b) in zip(s, lim)]
        q, err = _solve_task(robot, target, orient, s, lim)
        ok = err < 1e-8
        if ok and len(q) > task:
            q = _centre(robot, target, orient, q, lim)
        score = (0 if ok else 1, -_margin(q, lim) if ok else err)
        # a later seed wins only when clearly better: answers whose margins tie (the same joint at the same limit)
        # keep the first, not whichever the last bits of rounding favour
        if best is None or score[0] < best[0][0] or (score[0] == best[0][0] and score[1] < best[0][1] - 1e-9):
            best = (score, q, ok)
        if ok and seed is not None:
            break  # the caller's seed: keep the answer near it
    _, q, ok = best
    e = _error(robot, q, target, orient)
    err_p = math.sqrt(sum(x * x for x in e[:3]))
    J = jacobian(robot, q, orient is not None)
    return q, ok, _margin(q, lim), manipulability(J), err_p


def self_motion(robot: RobotVal, q0, step: float, max_steps: int, orient: bool = True):
    """Walk the null space both ways from q0, holding the tool; per-joint swing (max - min) and the worst drift."""
    lim = _limits(robot)
    p0, R0 = fk_frame(robot, q0)
    target, rot = list(p0), [list(r) for r in R0]
    J = jacobian(robot, q0, orient)
    task = len(J)
    if len(q0) <= task:
        raise ArmError("ARM_NOT_REDUNDANT", f"{len(q0)} joints for a {task}-coordinate task: there is no self-motion",
                       help="a redundant arm has more joints than its task (seven for position and orientation)")
    best = max((_null_project(J, [1.0 if k == i else 0.0 for k in range(len(q0))]) for i in range(len(q0))),
               key=lambda v: sum(x * x for x in v))
    seen_lo, seen_hi = list(q0), list(q0)
    drift = 0.0
    steps = 0
    goal = rot if orient else None
    for sign in (1.0, -1.0):
        q, d = list(q0), [sign * x for x in best]
        for _ in range(max_steps):
            d = _null_project(jacobian(robot, q, orient), d)
            norm = math.sqrt(sum(x * x for x in d))
            if norm < 1e-9:
                break
            d = [x / norm for x in d]
            nq = [v + step * x for v, x in zip(q, d)]
            if any(v < a or v > b for v, (a, b) in zip(nq, lim)):
                break
            nq, _ = _solve_task(robot, target, goal, nq, [(-1e9, 1e9)] * len(nq), iters=50)  # back onto the target
            if any(v < a or v > b for v, (a, b) in zip(nq, lim)):
                break
            q = nq
            steps += 1
            e = _error(robot, q, target, goal)
            drift = max(drift, math.sqrt(sum(x * x for x in e[:3])))
            seen_lo = [min(a, b) for a, b in zip(seen_lo, q)]
            seen_hi = [max(a, b) for a, b in zip(seen_hi, q)]
    # rounding noise (a joint the task pins, a tool held to the last bit) shown as none
    swing = [b - a for a, b in zip(seen_lo, seen_hi)]
    return [0.0 if x < 1e-9 else x for x in swing], (0.0 if drift < 1e-12 else drift), steps


# ------------------------------------------------------------------ gearboxes: torque and deflection


def gearbox_check(robot: RobotVal, q, payload, duty: str):
    from .evaluator import MECH_OPS
    from .std_mechanics import gravity_torques
    from .std_test import TestVal

    need = [t.n for t in gravity_torques(robot, q, payload, MECH_OPS)]
    lines, statuses = [], []
    for j, tau in zip(robot.movable, need):
        g = j.transmission
        if not isinstance(g, GearboxVal):
            lines.append(f"- {j.name}: no gearbox rating (needs {abs(tau):.4g} N·m)")
            continue
        limit = g.rated if duty == "continuous" else g.peak
        ok = abs(tau) <= limit
        statuses.append("pass" if ok else "fail")
        margin = f"{limit / abs(tau):.3g}x" if abs(tau) > 1e-9 else "no load in this pose"
        lines.append(f"{'✓' if ok else '✗'} {j.name}: {abs(tau):.4g} N·m at the output, {g.kind} rated "
                     f"{limit:.4g} N·m ({duty}): {margin}")
    if not statuses:
        return TestVal("unknown", "no joint has a gearbox with a rating (arm.harmonic, arm.cycloidal, "
                       "arm.planetary): unknown, not a pass")
    overall = "fail" if "fail" in statuses else "pass"
    return TestVal(overall, "\n".join([f"gearbox ratings ({duty} duty, static gravity, rigid links): {overall}"]
                                      + ["  " + x for x in lines]))


def deflection(robot: RobotVal, q, payload):
    from .evaluator import MECH_OPS
    from .std_mechanics import gravity_torques

    need = [t.n for t in gravity_torques(robot, q, payload, MECH_OPS)]
    J = jacobian(robot, [x.n for x in q], False)
    twist = []
    play = []
    for j, tau in zip(robot.movable, need):
        g = j.transmission
        if isinstance(g, GearboxVal):
            twist.append(tau / g.stiffness)  # the joint sags in the direction gravity pushes
            play.append(g.backlash / 2)
        else:
            twist.append(0.0)
            play.append(0.0)
    comp = [sum(J[r][i] * twist[i] for i in range(len(twist))) for r in range(3)]
    compliance = math.sqrt(sum(c * c for c in comp))
    backlash = sum(math.sqrt(sum(J[r][i] ** 2 for r in range(3))) * play[i] for i in range(len(play)))
    covered = sum(isinstance(j.transmission, GearboxVal) for j in robot.movable)
    return compliance, backlash, covered


# ------------------------------------------------------------------ a move's loads, gearbox life, motor duty


def _quintic(t):
    """Smooth 0 -> 1 with zero speed and acceleration at both ends: (s, ds/dt, d2s/dt2) for t in [0, 1]."""
    return (10 * t ** 3 - 15 * t ** 4 + 6 * t ** 5, 30 * t ** 2 - 60 * t ** 3 + 30 * t ** 4,
            60 * t - 180 * t ** 2 + 120 * t ** 3)


def move_loads(robot: RobotVal, poses: list, total: float, payload: float, rate: float):
    """Each joint's output torque and speed along a move through `poses` (equal time per leg, each leg a quintic
    that starts and ends at rest), by recursive Newton-Euler at every sample: rows of (dt, torques, speeds)."""
    from .std_dynamics import rnea

    legs = len(poses) - 1
    T = total / legs
    n = max(20, math.ceil(T * rate))
    rows = []
    for k in range(legs):
        a, b = poses[k], poses[k + 1]
        for i in range(n):
            s, ds, dds = _quintic((i + 0.5) / n)
            q = [x + (y - x) * s for x, y in zip(a, b)]
            qd = [(y - x) * ds / T for x, y in zip(a, b)]
            qdd = [(y - x) * dds / T ** 2 for x, y in zip(a, b)]
            rows.append((T / n, rnea(robot, q, qd, qdd, payload), qd))
    return rows


class LoadsVal:
    def __init__(self, robot, rows, total):
        self.robot, self.total = robot, total
        nj = len(robot.movable)
        self.names = [j.name for j in robot.movable]
        t_all = sum(dt for dt, _, _ in rows)
        self.peak = [max(abs(tq[i]) for _, tq, _ in rows) for i in range(nj)]
        self.rms = [math.sqrt(sum(dt * tq[i] ** 2 for dt, tq, _ in rows) / t_all) for i in range(nj)]
        self.max_speed = [max(abs(v[i]) for _, _, v in rows) for i in range(nj)]
        self.mean_speed = [sum(dt * abs(v[i]) for dt, _, v in rows) / t_all for i in range(nj)]
        # the cube-mean torque, weighted by revolutions: what wears a gearbox (the catalogue average-torque rule)
        self.peak = [0.0 if x < 1e-9 else x for x in self.peak]
        self.rms = [0.0 if x < 1e-9 else x for x in self.rms]
        self.cube = []
        for i in range(nj):
            w = sum(dt * abs(v[i]) for dt, _, v in rows)
            cube = (sum(dt * abs(v[i]) * abs(tq[i]) ** 3 for dt, tq, v in rows) / w) ** (1 / 3) if w > 0 else 0.0
            self.cube.append(0.0 if cube < 1e-9 else cube)  # rounding noise, as for peak and RMS

    def daponte_member(self, name):
        from .evaluator import Q

        if name in ("peak", "rms", "cube_mean"):
            vals = {"peak": self.peak, "rms": self.rms, "cube_mean": self.cube}[name]
            return [Q(v, units.dim(M=1, L=2, T=-2), units.TORQUE) for v in vals]
        if name == "max_speed":
            return [Q(v, units.dim(T=-1), units.ANGULAR_VELOCITY) for v in self.max_speed]
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        parts = ", ".join(f"{n} {p:.3g}/{r:.3g}" for n, p, r in zip(self.names, self.peak, self.rms))
        return (f"MoveLoads(over {self.total:g} s, peak/RMS torque at each joint's output in N·m: {parts}; rigid "
                "links, the arm's own inertia and the payload, no friction)")

    def daponte_key(self):
        return ("move_loads", tuple(self.peak), tuple(self.rms))


def drive_check(loads: LoadsVal, hours: float):
    from .std_test import TestVal

    lines, statuses = [], []

    def note(status, text):
        statuses.append(status)
        lines.append({"pass": "✓", "fail": "✗", "unknown": "?"}[status] + " " + text)

    for j, name, pk, rms, cube, vmax, vmean in zip(loads.robot.movable, loads.names, loads.peak, loads.rms,
                                                   loads.cube, loads.max_speed, loads.mean_speed):
        g = j.transmission
        if isinstance(g, GearboxVal):
            if pk <= g.peak:
                note("pass", f"{name}: peak {pk:.4g} N·m within the {g.kind}'s {g.peak:.4g} N·m")
            else:
                note("fail", f"{name}: peak {pk:.4g} N·m over the {g.kind}'s {g.peak:.4g} N·m peak rating")
            life = g.life_at(cube, vmean * g.ratio)
            ok = life >= hours
            shown = ("unlimited (no load or no motion)" if math.isinf(life) else
                     "over 1,000,000 h" if life > 1e6 * HOUR else f"{life / HOUR:,.0f} h")
            note("pass" if ok else "fail", f"{name}: {g.kind} life {shown} at {cube:.3g} N·m cube-mean and "
                 f"{vmean * g.ratio / RPM:.4g} rpm mean input ({'at least' if ok else 'below'} {hours / HOUR:,.0f} h)")
        ratio = g.ratio if g is not None else 1.0
        eff = g.efficiency if g is not None else 1.0
        m = j.motor
        if m is None:
            if pk > 1e-9:
                note("unknown", f"{name}: no motor model (needs {pk:.4g} N·m at the joint)")
            continue
        m_rms, m_pk = rms / (ratio * eff), pk / (ratio * eff)
        note("pass" if m_rms <= m.continuous.n else "fail",
             f"{name}: motor RMS {m_rms:.3g} N·m against {m.continuous.n:.3g} N·m continuous")
        if m.peak is not None:
            note("pass" if m_pk <= m.peak.n else "fail",
                 f"{name}: motor peak {m_pk:.3g} N·m against {m.peak.n:.3g} N·m")
        if m.max_speed is not None:
            sp = vmax * ratio
            note("pass" if sp <= m.max_speed.n else "fail",
                 f"{name}: motor speed {sp / RPM:.4g} rpm against {m.max_speed.n / RPM:.4g} rpm")
    if not statuses:
        return TestVal("unknown", "no joint has a gearbox or motor model: unknown, not a pass")
    overall = "fail" if "fail" in statuses else ("unknown" if "unknown" in statuses else "pass")
    head = (f"drives over the move, repeated for {hours / HOUR:,.0f} h: {overall} (rigid links, no friction; motor "
            "heating judged by RMS torque; gearbox life by the catalogue cube-mean rule)")
    return TestVal(overall, "\n".join([head] + ["  " + x for x in lines]))


# ------------------------------------------------------------------ two arms: capsule clearance


def _seg_dist(p1, q1, p2, q2) -> float:
    """Smallest distance between segments p1-q1 and p2-q2."""
    d1 = [b - a for a, b in zip(p1, q1)]
    d2 = [b - a for a, b in zip(p2, q2)]
    r = [a - b for a, b in zip(p1, p2)]
    a, e, f = sum(x * x for x in d1), sum(x * x for x in d2), sum(x * y for x, y in zip(d2, r))
    if a < 1e-18 and e < 1e-18:
        return math.dist(p1, p2)
    if a < 1e-18:
        s, t = 0.0, min(max(f / e, 0.0), 1.0)
    else:
        c = sum(x * y for x, y in zip(d1, r))
        if e < 1e-18:
            t, s = 0.0, min(max(-c / a, 0.0), 1.0)
        else:
            b = sum(x * y for x, y in zip(d1, d2))
            den = a * e - b * b
            s = min(max((b * f - c * e) / den, 0.0), 1.0) if den > 1e-18 else 0.0
            t = (b * s + f) / e
            if t < 0:
                t, s = 0.0, min(max(-c / a, 0.0), 1.0)
            elif t > 1:
                t, s = 1.0, min(max((b - c) / a, 0.0), 1.0)
    c1 = [x + s * y for x, y in zip(p1, d1)]
    c2 = [x + t * y for x, y in zip(p2, d2)]
    return math.dist(c1, c2)


def _capsules(tree, q, branch):
    fr = tree.frames(q)
    if branch not in fr:
        raise ArmError("ARM_INVALID", f"no branch '{branch}'", help="branches: " + ", ".join(fr))
    mo, _, steps, tip, _ = fr[branch]
    pts = [mo] + [o for _, o, _ in steps] + [tip]
    radii = [j.radius for j, _, _ in steps] + [steps[-1][0].radius if steps else 0.0]
    return [(pts[k], pts[k + 1], radii[k]) for k in range(len(pts) - 1) if math.dist(pts[k], pts[k + 1]) > 1e-12]


def clearance(tree, q, a: str, b: str) -> tuple[float, str]:
    if a == b:
        raise ArmError("ARM_INVALID", "a and b must be two different branches")
    best, where = math.inf, ""
    ca, cb = _capsules(tree, q, a), _capsules(tree, q, b)
    for i, (p1, q1, r1) in enumerate(ca):
        for k, (p2, q2, r2) in enumerate(cb):
            d = _seg_dist(p1, q1, p2, q2) - r1 - r2
            if d < best:
                best, where = d, f"{a} link {i + 1} and {b} link {k + 1}"
    return best, where


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn in ("harmonic", "cycloidal", "planetary"):
        return T.OpaqueType("Transmission")
    if fn in ("gearbox_check", "clearance_check"):
        return T.OpaqueType("TestResult")
    if fn == "deflection":
        return T.OpaqueType("Deflection")
    if fn == "ik":
        return T.OpaqueType("ArmIk")
    if fn == "self_motion":
        return T.OpaqueType("SelfMotion")
    if fn == "move_loads":
        return T.OpaqueType("MoveLoads")
    if fn == "drive_check":
        arg, t = bound["loads"]
        if not (isinstance(t, T.OpaqueType) and t.kind == "MoveLoads"):
            ck.diags.error("TYPE_MISMATCH", f"std.arm: 'loads' must come from arm.move_loads(...), found {t}", arg.span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    return T.QType(L)


class _Ik:
    def __init__(self, q, reached, margin, manip, err):
        self.q, self.reached, self.margin, self.manip, self.err = q, reached, margin, manip, err

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "q":
            return [Q(v, units.DIMLESS, units.ANGLE) for v in self.q]
        if name == "reached":
            return self.reached
        if name == "limit_margin":
            return Q(self.margin, units.DIMLESS, units.ANGLE)
        if name == "manipulability":
            return Q(self.manip, units.DIMLESS)
        if name == "error":
            return Q(self.err, L)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        qs = ", ".join(f"{math.degrees(v):.4g}" for v in self.q)
        state = "reached" if self.reached else f"not reached ({self.err * 1000:.3g} mm away)"
        return (f"ArmIk([{qs}] deg, {state}; nearest limit {math.degrees(self.margin):.3g} deg away, "
                f"manipulability {self.manip:.3g})")

    def daponte_key(self):
        return ("arm_ik", tuple(self.q), self.reached)


class _Swing:
    def __init__(self, names, swing, drift, steps):
        self.names, self.swing, self.drift, self.steps = names, swing, drift, steps

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "swing":
            return [Q(v, units.DIMLESS, units.ANGLE) for v in self.swing]
        if name == "drift":
            return Q(self.drift, L)
        if name == "steps":
            return Q(self.steps, units.DIMLESS)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        parts = ", ".join(f"{n} {math.degrees(s):.3g}" for n, s in zip(self.names, self.swing))
        return (f"SelfMotion(with the tool held still, the joints swing through [{parts}] deg over {self.steps} "
                f"steps; the tool drifted at most {self.drift * 1e6:.3g} µm)")

    def daponte_key(self):
        return ("self_motion", tuple(self.swing), self.drift)


class _Deflection:
    def __init__(self, compliance, backlash, covered, n):
        self.compliance, self.backlash, self.covered, self.n = compliance, backlash, covered, n

    def daponte_member(self, name):
        from .evaluator import Q

        if name in ("compliance", "backlash"):
            return Q(getattr(self, name), L)
        if name == "total":
            return Q(self.compliance + self.backlash, L)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        return (f"Deflection(tool moves {self.compliance * 1000:.3g} mm from gearbox stiffness and up to "
                f"{self.backlash * 1000:.3g} mm in backlash; {self.covered} of {self.n} joints have gearbox data; "
                "links rigid)")

    def daponte_key(self):
        return ("deflection", self.compliance, self.backlash)


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn in ("harmonic", "cycloidal", "planetary"):
            eff0, k_per, back0, peak_x = DEFAULTS[fn]
            ratio, rated = a["ratio"].n, a["rated"].n
            given = {k for k in ("efficiency", "stiffness", "backlash", "life") if k in a}
            eff = a["efficiency"].n if "efficiency" in a else eff0
            peak = a["peak"].n if "peak" in a else rated * peak_x
            stiff = a["stiffness"].n if "stiffness" in a else k_per * rated
            back = a["backlash"].n if "backlash" in a else back0
            if ratio <= 0 or rated <= 0 or peak < rated or not 0 < eff <= 1 or stiff <= 0 or back < 0:
                raise ArmError("ARM_INVALID", "a gearbox needs ratio > 0, rated torque > 0, peak >= rated, "
                               "0 < efficiency <= 1, stiffness > 0 and backlash >= 0")
            life = a["life"].n if "life" in a else None
            speed = a["rated_speed"].n if "rated_speed" in a else None
            if (life is not None and life <= 0) or (speed is not None and speed <= 0):
                raise ArmError("ARM_INVALID", "a gearbox's rated life and rated speed must be positive")
            return GearboxVal(fn, ratio, eff, rated, peak, stiff, back, given, life, speed)
        if fn in ("clearance", "clearance_check"):
            tree = a["robot"]
            if fn == "clearance":
                d, _ = clearance(tree, [v.n for v in a["q"]], a["a"], a["b"])
                return Q(d, L)
            worst, where, at = math.inf, "", -1
            poses = list(a["poses"])
            if not poses:
                raise ArmError("ARM_INVALID", "poses is a list of joint vectors, at least one")
            qs = [[v.n for v in pose] for pose in poses]
            checked = 0
            for k in range(len(qs)):  # each pose, and straight joint-space moves between them every <= 1 deg
                seg = [qs[k]]
                if k + 1 < len(qs):
                    n = max(1, math.ceil(max(abs(x - y) for x, y in zip(qs[k], qs[k + 1])) / math.radians(1)))
                    seg = [[x + (y - x) * i / n for x, y in zip(qs[k], qs[k + 1])] for i in range(n)]
                for i, q in enumerate(seg):
                    d, w = clearance(tree, q, a["a"], a["b"])
                    checked += 1
                    if d < worst:
                        worst, where, at = d, w, (k, i, len(seg))
            need = a["min"].n
            ok = worst >= need
            k, i, n = at
            place = f"pose {k + 1} of {len(qs)}" if i == 0 else f"{i}/{n} of the way from pose {k + 1} to {k + 2}"
            return TestVal("pass" if ok else "fail",
                           f"closest approach {worst * 1000:.4g} mm ({where}, {place}); {'at least' if ok else 'below'} "
                           f"{need * 1000:.4g} mm (links as capsules; {checked} configurations: the poses, and straight "
                           "joint-space moves between them every 1 deg or less)")
        if fn == "drive_check":
            if a["hours"].n <= 0:
                raise ArmError("ARM_INVALID", "hours must be positive")
            return drive_check(a["loads"], a["hours"].n)
        robot: RobotVal = a["robot"]
        if fn == "move_loads":
            from .std_mechanics import check_limits

            poses = [list(p) for p in a["poses"]]
            if len(poses) < 2 or a["time"].n <= 0:
                raise ArmError("ARM_INVALID", "a move needs at least two poses and a positive time")
            for p in poses:
                if len(p) != len(robot.movable):
                    raise ArmError("ARM_INVALID", f"a pose has {len(p)} values; the robot has "
                                   f"{len(robot.movable)} joints")
                check_limits(robot, p)
            rows = move_loads(robot, [[v.n for v in p] for p in poses], a["time"].n,
                              a["payload"].n if "payload" in a else 0.0, a["rate"].n if "rate" in a else 500.0)
            return LoadsVal(robot, rows, a["time"].n)
        if fn in ("gearbox_check", "deflection", "self_motion"):
            q = [v.n for v in a["q"]]
            if len(q) != len(robot.movable):
                raise ArmError("ARM_INVALID", f"q has {len(q)} values; the robot has {len(robot.movable)} joints")
        if fn == "gearbox_check":
            return gearbox_check(robot, list(a["q"]), a.get("payload"), a.get("duty") or "continuous")
        if fn == "deflection":
            c, b, covered = deflection(robot, list(a["q"]), a.get("payload"))
            return _Deflection(c, b, covered, len(robot.movable))
        if fn == "self_motion":
            step = a["step"].n if "step" in a else math.radians(1)
            n = int(a["max_steps"].n) if "max_steps" in a else 400
            swing, drift, steps = self_motion(robot, q, step, n)
            return _Swing([j.name for j in robot.movable], swing, drift, steps)
        target = tuple(c.n for c in a["target"].xyz)
        orient = tuple(tuple(x.n for x in row) for row in a["orientation"].m) if "orientation" in a else None
        seed = [v.n for v in a["seed"]] if "seed" in a else None
        if seed is not None and len(seed) != len(robot.movable):
            raise ArmError("ARM_INVALID", f"seed has {len(seed)} values; the robot has {len(robot.movable)} joints")
        q, ok, margin, manip, err = redundant_ik(robot, target, orient, seed)
        return _Ik(q, ok, margin, manip, err)
    except ArmError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
    except MechError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
