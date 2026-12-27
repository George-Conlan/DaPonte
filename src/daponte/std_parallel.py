"""std.parallel: parallel robots, the delta and the Stewart platform (roadmap items 146 and 147).

    import std.parallel as par;
    export const picker = par.delta(base: 100 mm, effector: 30 mm, upper: 120 mm, lower: 280 mm,
                                    limits: [-40 deg, 90 deg], motor: servo);
    export const q = par.delta_ik(picker, at: [20 mm, -10 mm, -250 mm]);       // the three motor angles
    export const p = par.delta_fk(picker, q);                                   // back to the point
    export const reach = par.delta_workspace(picker, radius: 100 mm, top: -200 mm, bottom: -300 mm);
    export const hold = par.delta_torques(picker, at: [0 mm, 0 mm, -250 mm], payload: 0.5 kg);

    export const rig = par.stewart(base: 150 mm, platform: 100 mm, base_gap: 20 deg, platform_gap: 20 deg,
                                   legs: [200 mm, 300 mm], joint_max: 40 deg);
    export const legs = par.stewart_ik(rig, at: [0 mm, 0 mm, 250 mm], roll: 5 deg);
    export const pose = par.stewart_fk(rig, lengths: legs.lengths);
    export const box = par.stewart_workspace(rig, at: [0 mm, 0 mm, 250 mm], travel: [20 mm, 20 mm, 20 mm],
                                             tilt: 5 deg);
    export const forces = par.stewart_forces(rig, at: [0 mm, 0 mm, 250 mm], load: [0 N, 0 N, -50 N]);

Delta: three arms 120 degrees apart, the first along +x. Each motor pivot is `base` from the centre, each lower
(parallelogram) arm meets the effector `effector` from its centre; z is up, so a working point is below the base.
A motor angle is the upper arm's angle below horizontal. The inverse is closed form (the elbow-out solution); the
forward intersects three spheres (the lower solution). Torques are static, for a payload at the effector, from the
virtual work of the forward Jacobian; the arms' own weight is left out.

Stewart: six legs from pairs of base points (`base` radius, pairs `base_gap` apart, at 0, 120 and 240 degrees) to
pairs of platform points (`platform` radius, turned 60 degrees). A pose is the platform centre's position and its
roll, pitch and yaw (fixed axes x, y, z). The inverse gives each leg's length; the forward solves the six lengths
for a pose by Newton's method from the home pose (inconclusive, not "unreachable", if it fails). A pose is reachable
when every leg is within `legs` and, if `joint_max` is given, every leg within that angle of its base joint's axis
(the base normal). Leg forces balance a load (force at the platform centre, optional moment) exactly; near a
singular pose the balance has no reliable answer and the result says so.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T
from . import units

L = units.dim(L=1)
TORQUE = units.dim(M=1, L=2, T=-2)
FORCE = units.dim(M=1, L=1, T=-2)
G = 9.80665


class ParallelError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


def _ql(v):
    from .evaluator import Q

    return Q(v, L, None, units.lookup("mm"))


def _qa(v):
    from .evaluator import Q

    return Q(v, units.DIMLESS, units.ANGLE, units.lookup("deg"))


def _solve(A: list, b: list) -> list:
    """Gaussian elimination with partial pivoting; ParallelError when (near) singular."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    scale = max(abs(x) for row in A for x in row) or 1.0
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-10 * scale:
            raise ParallelError("PARALLEL_SINGULAR", "the pose is singular: the legs cannot balance a load there")
        M[c], M[p] = M[p], M[c]
        for r in range(c + 1, n):
            f = M[r][c] / M[c][c]
            for k in range(c, n + 1):
                M[r][k] -= f * M[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (M[r][n] - sum(M[r][k] * x[k] for k in range(r + 1, n))) / M[r][r]
    return x


# ------------------------------------------------------------------ the delta


@dataclass
class DeltaVal:
    base: float
    effector: float
    upper: float
    lower: float
    lo: float  # motor angle limits (rad)
    hi: float
    motor: object = None  # std_mechanics MotorVal, for torque checks
    ratio: float = 1.0

    PHI = (0.0, 2 * math.pi / 3, 4 * math.pi / 3)

    def ik(self, p: tuple) -> list[float]:
        out = []
        for k, phi in enumerate(self.PHI):
            c, s = math.cos(phi), math.sin(phi)
            x, y, z = c * p[0] + s * p[1], -s * p[0] + c * p[1], p[2]  # into arm k's frame
            a = self.base - self.effector - x
            A, B = 2 * a * self.upper, 2 * z * self.upper
            K = self.lower ** 2 - a * a - self.upper ** 2 - y * y - z * z
            r = math.hypot(A, B)
            if r == 0 or abs(K) > r:
                raise ParallelError("PARALLEL_UNREACHABLE", f"arm {k + 1} cannot reach ({p[0] * 1000:.4g}, "
                                    f"{p[1] * 1000:.4g}, {p[2] * 1000:.4g}) mm: the lower arm is too short or too long "
                                    "for it")
            base_ang = math.atan2(B, A)
            d = math.acos(K / r)
            cands = [base_ang + d, base_ang - d]
            # elbow out: the elbow farther from the centre (cos of the angle larger)
            th = max(cands, key=lambda t: math.cos(t))
            th = (th + math.pi) % (2 * math.pi) - math.pi
            if not (self.lo - 1e-12 <= th <= self.hi + 1e-12):
                raise ParallelError("PARALLEL_LIMIT", f"arm {k + 1} would need {math.degrees(th):.4g} deg, outside "
                                    f"its limits {math.degrees(self.lo):.4g}..{math.degrees(self.hi):.4g} deg")
            out.append(th)  # the upper arm's angle below horizontal
        return out

    def elbows(self, q: list[float]) -> list[tuple]:
        pts = []
        for phi, t in zip(self.PHI, q):
            r = self.base + self.upper * math.cos(t)
            pts.append((r * math.cos(phi), r * math.sin(phi), -self.upper * math.sin(t)))
        return pts

    def fk(self, q: list[float]) -> tuple:
        cs = []
        for (ex, ey, ez), phi in zip(self.elbows(q), self.PHI):
            cs.append((ex - self.effector * math.cos(phi), ey - self.effector * math.sin(phi), ez))
        return _trilaterate(cs, self.lower)

    def jacobian(self, q: list[float]) -> list[list[float]]:
        """d(point)/d(motor angles), numerically (3 x 3)."""
        h = 1e-7
        cols = []
        for k in range(3):
            qp, qm = list(q), list(q)
            qp[k] += h
            qm[k] -= h
            a, b = self.fk(qp), self.fk(qm)
            cols.append([(x - y) / (2 * h) for x, y in zip(a, b)])
        return [[cols[c][r] for c in range(3)] for r in range(3)]

    def torques(self, p: tuple, force: tuple) -> list[float]:
        """Motor torques that hold a force at the effector: tau = J^T F (virtual work)."""
        J = self.jacobian(self.ik(p))
        return [sum(J[r][c] * force[r] for r in range(3)) for c in range(3)]

    def daponte_member(self, name: str):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return (f"Delta(base {self.base * 1000:.4g} mm, effector {self.effector * 1000:.4g} mm, upper "
                f"{self.upper * 1000:.4g} mm, lower {self.lower * 1000:.4g} mm, motors "
                f"{math.degrees(self.lo):.4g}..{math.degrees(self.hi):.4g} deg)")

    def daponte_key(self):
        return ("delta", self.base, self.effector, self.upper, self.lower, self.lo, self.hi,
                self.motor.daponte_key() if self.motor is not None and hasattr(self.motor, "daponte_key") else None,
                self.ratio)


def _trilaterate(cs: list[tuple], r: float) -> tuple:
    """The lower point at distance r from three centres."""
    p1, p2, p3 = (list(c) for c in cs)
    ex = [b - a for a, b in zip(p1, p2)]
    d = math.sqrt(sum(v * v for v in ex))
    if d == 0:
        raise ParallelError("PARALLEL_UNREACHABLE", "the arms meet at one point: no unique effector position")
    ex = [v / d for v in ex]
    t = [b - a for a, b in zip(p1, p3)]
    i = sum(a * b for a, b in zip(ex, t))
    ey = [b - i * a for a, b in zip(ex, t)]
    n = math.sqrt(sum(v * v for v in ey))
    if n == 0:
        raise ParallelError("PARALLEL_UNREACHABLE", "the elbows are in a line: no unique effector position")
    ey = [v / n for v in ey]
    ez = [ex[1] * ey[2] - ex[2] * ey[1], ex[2] * ey[0] - ex[0] * ey[2], ex[0] * ey[1] - ex[1] * ey[0]]
    j = sum(a * b for a, b in zip(ey, t))
    x = d / 2
    y = (i * i + j * j) / (2 * j) - i * x / j
    z2 = r * r - x * x - y * y
    if z2 < -1e-12:
        raise ParallelError("PARALLEL_UNREACHABLE", "the lower arms cannot all reach one point at these angles")
    z = math.sqrt(max(z2, 0.0))
    cands = [[p1[k] + x * ex[k] + y * ey[k] + sgn * z * ez[k] for k in range(3)] for sgn in (1, -1)]
    return tuple(min(cands, key=lambda c: c[2]))


# ------------------------------------------------------------------ the Stewart platform


def _rot(roll: float, pitch: float, yaw: float) -> list[list[float]]:
    cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
    return [[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
            [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
            [-sp, cp * sr, cp * cr]]


@dataclass
class StewartVal:
    base_pts: list  # six (x, y, 0)
    plat_pts: list  # six (x, y, 0) in the platform frame
    leg_min: float
    leg_max: float
    joint_max: float | None
    home: float  # platform centre height where the legs are mid-stroke, for FK's start

    def legs(self, pose: tuple) -> list[tuple]:
        x, y, z, roll, pitch, yaw = pose
        R = _rot(roll, pitch, yaw)
        out = []
        for b, p in zip(self.base_pts, self.plat_pts):
            w = [sum(R[i][k] * p[k] for k in range(3)) for i in range(3)]
            out.append((x + w[0] - b[0], y + w[1] - b[1], z + w[2] - b[2]))
        return out

    def lengths(self, pose: tuple) -> list[float]:
        return [math.sqrt(sum(c * c for c in v)) for v in self.legs(pose)]

    def problems(self, pose: tuple) -> list[str]:
        out = []
        for k, v in enumerate(self.legs(pose)):
            n = math.sqrt(sum(c * c for c in v))
            if n < self.leg_min - 1e-12 or n > self.leg_max + 1e-12:
                out.append(f"leg {k + 1} would be {n * 1000:.4g} mm, outside its stroke "
                           f"{self.leg_min * 1000:.4g}..{self.leg_max * 1000:.4g} mm")
            if self.joint_max is not None and n > 0:
                ang = math.acos(max(-1.0, min(1.0, v[2] / n)))
                if ang > self.joint_max + 1e-12:
                    out.append(f"leg {k + 1}'s base joint would bend {math.degrees(ang):.4g} deg (at most "
                               f"{math.degrees(self.joint_max):.4g})")
        return out

    def fk(self, lengths: list[float], seed: tuple | None = None) -> tuple:
        pose = list(seed or (0.0, 0.0, self.home, 0.0, 0.0, 0.0))
        for _ in range(60):
            res = [a - b for a, b in zip(self.lengths(tuple(pose)), lengths)]
            if max(abs(r) for r in res) < 1e-10:
                # below the solver's tolerance a coordinate is noise, not a result: shown as none
                return tuple(0.0 if abs(p) < 1e-9 else p for p in pose)
            h = 1e-7
            J = []
            for k in range(6):
                pp = list(pose)
                pp[k] += h
                lp = self.lengths(tuple(pp))
                J.append([(lp[i] - (res[i] + lengths[i])) / h for i in range(6)])
            Jm = [[J[c][r] for c in range(6)] for r in range(6)]
            step = _solve(Jm, [-r for r in res])
            pose = [p + s for p, s in zip(pose, step)]
        raise ParallelError("SOLVER_INCONCLUSIVE", "the platform's pose for these leg lengths did not converge from "
                            "the home pose", help="this does not mean the lengths are impossible: pass a seed pose")

    def forces(self, pose: tuple, force: tuple, moment: tuple) -> list[float]:
        """Leg forces (tension positive) balancing a load on the platform centre: sum f_i u_i = -F, sum r_i x f_i u_i
        = -M, with r_i the platform joint relative to the centre."""
        x, y, z, roll, pitch, yaw = pose
        R = _rot(roll, pitch, yaw)
        A = [[0.0] * 6 for _ in range(6)]
        for k, (v, p) in enumerate(zip(self.legs(pose), self.plat_pts)):
            n = math.sqrt(sum(c * c for c in v))
            u = [c / n for c in v]  # base -> platform
            r = [sum(R[i][j] * p[j] for j in range(3)) for i in range(3)]
            m = [r[1] * u[2] - r[2] * u[1], r[2] * u[0] - r[0] * u[2], r[0] * u[1] - r[1] * u[0]]
            for i in range(3):
                A[i][k] = u[i]
                A[3 + i][k] = m[i]
        # a leg pushing (compression, negative tension) along -u on the platform: sum(-t_i u_i) + F = 0
        rhs = [force[0], force[1], force[2], moment[0], moment[1], moment[2]]
        return _solve(A, rhs)

    def daponte_member(self, name: str):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return (f"Stewart(legs {self.leg_min * 1000:.4g}..{self.leg_max * 1000:.4g} mm"
                + (f", joints within {math.degrees(self.joint_max):.4g} deg" if self.joint_max is not None else "")
                + f", home height {self.home * 1000:.4g} mm)")

    def daponte_key(self):
        return ("stewart", tuple(self.base_pts), tuple(self.plat_pts), self.leg_min, self.leg_max, self.joint_max)


def _pairs(radius: float, gap: float, turn: float) -> list[tuple]:
    pts = []
    for k in range(3):
        mid = turn + k * 2 * math.pi / 3
        for s in (-1, 1):
            a = mid + s * gap / 2
            pts.append((radius * math.cos(a), radius * math.sin(a), 0.0))
    return pts


@dataclass
class LegsVal:
    lengths: list
    problems: list

    def daponte_member(self, name: str):
        if name == "lengths":
            return [_ql(v) for v in self.lengths]
        if name == "reachable":
            return not self.problems
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        ls = ", ".join(f"{v * 1000:.4g}" for v in self.lengths)
        return f"StewartLegs([{ls}] mm" + (f"; {self.problems[0]})" if self.problems else ", every leg within limits)")

    def daponte_key(self):
        return (tuple(self.lengths), tuple(self.problems))


@dataclass
class PoseVal:
    pose: tuple

    def daponte_member(self, name: str):
        x, y, z, roll, pitch, yaw = self.pose
        if name == "position":
            return [_ql(x), _ql(y), _ql(z)]
        if name in ("roll", "pitch", "yaw"):
            return _qa({"roll": roll, "pitch": pitch, "yaw": yaw}[name])
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        x, y, z, r, p, w = self.pose
        return (f"PlatformPose(({x * 1000:.4g}, {y * 1000:.4g}, {z * 1000:.4g}) mm, roll {math.degrees(r):.4g}, "
                f"pitch {math.degrees(p):.4g}, yaw {math.degrees(w):.4g} deg)")

    def daponte_key(self):
        return self.pose


# ------------------------------------------------------------------ checker and evaluator hooks

T.OPAQUE_MEMBERS["Delta"] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["Stewart"] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["StewartLegs"] = {"lengths": T.ArrayType(T.QType(L)), "reachable": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["PlatformPose"] = {"position": T.ArrayType(T.QType(L)), "roll": T.ANGLE, "pitch": T.ANGLE,
                                    "yaw": T.ANGLE}
T.NAMEABLE_OPAQUE.update({"Delta", "Stewart"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "delta": (("base", "length", True), ("effector", "length", True), ("upper", "length", True),
              ("lower", "length", True), ("limits", "range2", False), ("motor", "motor", False),
              ("ratio", "scalar", False)),
    "delta_ik": (("robot", "any", True), ("at", "length3", True)),
    "delta_fk": (("robot", "any", True), ("q", "angles", True)),
    "delta_workspace": (("robot", "any", True), ("radius", "length", True), ("top", "length", True),
                        ("bottom", "length", True), ("samples", "count", False)),
    "delta_torques": (("robot", "any", True), ("at", "length3", True), ("payload", "mass", True)),
    "delta_check": (("robot", "any", True), ("at", "length3", True), ("payload", "mass", True),
                    ("duty", "duty", False)),
    "stewart": (("base", "length", True), ("platform", "length", True), ("base_gap", "angle", True),
                ("platform_gap", "angle", True), ("legs", "range2", True), ("joint_max", "angle", False)),
    "stewart_ik": (("rig", "any", True), ("at", "length3", True), ("roll", "angle", False),
                   ("pitch", "angle", False), ("yaw", "angle", False)),
    "stewart_fk": (("rig", "any", True), ("lengths", "any", True)),
    "stewart_workspace": (("rig", "any", True), ("at", "length3", True), ("travel", "length3", True),
                          ("tilt", "angle", False), ("samples", "count", False)),
    "stewart_forces": (("rig", "any", True), ("at", "length3", True), ("load", "any", True),
                       ("moment", "any", False), ("roll", "angle", False), ("pitch", "angle", False),
                       ("yaw", "angle", False)),
}


def _is(ck, bound, name: str, kind: str, what: str) -> bool:
    arg, t = bound[name]
    if isinstance(t, T.OpaqueType) and t.kind == kind:
        return True
    ck.diags.error("TYPE_MISMATCH", f"std.parallel: '{name}' must be {what}, found {t}", arg.span)
    return False


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "delta":
        return T.OpaqueType("Delta")
    if fn == "stewart":
        return T.OpaqueType("Stewart")
    if fn.startswith("delta_"):
        if not _is(ck, bound, "robot", "Delta", "a delta robot from par.delta(...)"):
            return T.ERROR
        return {"delta_ik": T.ArrayType(T.ANGLE), "delta_fk": T.ArrayType(T.QType(L)),
                "delta_workspace": T.OpaqueType("TestResult"), "delta_check": T.OpaqueType("TestResult"),
                "delta_torques": T.ArrayType(T.QType(TORQUE, units.TORQUE))}[fn]
    if not _is(ck, bound, "rig", "Stewart", "a Stewart platform from par.stewart(...)"):
        return T.ERROR
    if fn == "stewart_forces":
        for key, dim, kinds, message in (("load", FORCE, (None,), "load is three forces, e.g. [0 N, 0 N, -50 N]"),
                                         ("moment", TORQUE, (None, units.TORQUE), "moment is three moments, e.g. [0 N*m, 2 N*m, 0 N*m]")):
            if key in bound:
                t = bound[key][1]
                if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == dim and t.elem.kind in kinds):
                    ck.diags.error("TYPE_MISMATCH", message, bound[key][0].span)
                    return T.ERROR
    return {"stewart_ik": T.OpaqueType("StewartLegs"), "stewart_fk": T.OpaqueType("PlatformPose"),
            "stewart_workspace": T.OpaqueType("TestResult"),
            "stewart_forces": T.ArrayType(T.QType(FORCE))}[fn]


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "delta":
            dims = [a[k].n for k in ("base", "effector", "upper", "lower")]
            if min(dims) <= 0 or dims[0] <= dims[1]:
                raise ParallelError("PARALLEL_INVALID", "lengths must be positive, and the base larger than the "
                                    "effector")
            lo, hi = (a["limits"][0].n, a["limits"][1].n) if "limits" in a else (-math.pi / 2, math.pi / 2)
            return DeltaVal(*dims, lo, hi, a.get("motor"), a["ratio"].n if "ratio" in a else 1.0)
        if fn == "stewart":
            lo, hi = a["legs"][0].n, a["legs"][1].n
            if not 0 < lo < hi or a["base"].n <= 0 or a["platform"].n <= 0:
                raise ParallelError("PARALLEL_INVALID", "legs is [shortest, longest] with 0 < shortest < longest")
            bp = _pairs(a["base"].n, a["base_gap"].n, 0.0)
            pp = _pairs(a["platform"].n, a["platform_gap"].n, math.pi / 3)
            # pair each base point with the nearer platform point of the neighbouring pair (the usual zig-zag)
            plat = [pp[5], pp[0], pp[1], pp[2], pp[3], pp[4]]
            mid = (lo + hi) / 2
            dr = a["base"].n - a["platform"].n
            home = math.sqrt(max(mid * mid - dr * dr, (lo * 1.01) ** 2 - dr * dr if lo > abs(dr) else 1e-6))
            jm = a["joint_max"].n if "joint_max" in a else None
            return StewartVal(bp, plat, lo, hi, jm, home)
        if fn.startswith("delta_"):
            d: DeltaVal = a["robot"]
            if fn == "delta_ik":
                return [_qa(t) for t in d.ik(tuple(v.n for v in a["at"]))]
            if fn == "delta_fk":
                q = [v.n for v in a["q"]]
                if len(q) != 3:
                    raise ParallelError("PARALLEL_INVALID", "a delta has three motor angles")
                return [_ql(c) for c in d.fk(q)]
            if fn == "delta_torques":
                t = d.torques(tuple(v.n for v in a["at"]), (0.0, 0.0, -a["payload"].n * G))
                return [Q(-x / d.ratio, TORQUE, units.TORQUE, units.parse("N*m")) for x in t]
            if fn == "delta_check":
                duty = a.get("duty", "continuous")
                if d.motor is None:
                    return TestVal("unknown", "the delta has no motor model (par.delta(..., motor:))")
                motor_t = d.motor.continuous if duty == "continuous" else d.motor.peak
                if motor_t is None:
                    return TestVal("unknown", f"the motor has no {duty} torque")
                t = d.torques(tuple(v.n for v in a["at"]), (0.0, 0.0, -a["payload"].n * G))
                need = max(abs(x) / d.ratio for x in t)
                ok = need <= motor_t.n
                return TestVal("pass" if ok else "fail", f"the busiest motor needs {need:.4g} N·m of "
                               f"{motor_t.n:.4g} N·m ({duty}): safety factor {motor_t.n / need if need else math.inf:.2f}"
                               "; static, the arms' own weight left out")
            # the workspace: a cylinder of radius r from top down to bottom, sampled on rings
            r, top, bot = a["radius"].n, a["top"].n, a["bottom"].n
            n = int(a["samples"].n) if "samples" in a else 12
            bad = []
            count = 0
            for iz in range(5):
                z = top + (bot - top) * iz / 4
                for ring in (0.0, 0.5, 1.0):
                    for k in range(n if ring else 1):
                        ang = 2 * math.pi * k / n
                        p = (ring * r * math.cos(ang), ring * r * math.sin(ang), z)
                        count += 1
                        try:
                            d.ik(p)
                        except ParallelError as err:
                            bad.append((p, str(err)))
            if bad:
                p, why = bad[0]
                return TestVal("fail", f"{len(bad)} of {count} sampled points out of reach, e.g. ({p[0] * 1000:.4g}, "
                               f"{p[1] * 1000:.4g}, {p[2] * 1000:.4g}) mm: {why}")
            return TestVal("pass", f"all {count} sampled points of the cylinder reachable within the motor limits "
                           "(sampled, not a proof between samples)")
        s: StewartVal = a["rig"]
        ang = tuple(a[k].n if k in a else 0.0 for k in ("roll", "pitch", "yaw"))
        if fn == "stewart_ik":
            pose = tuple(v.n for v in a["at"]) + ang
            return LegsVal(s.lengths(pose), s.problems(pose))
        if fn == "stewart_fk":
            ls = [v.n for v in a["lengths"]]
            if len(ls) != 6:
                raise ParallelError("PARALLEL_INVALID", "a Stewart platform has six legs")
            return PoseVal(s.fk(ls))
        if fn == "stewart_forces":
            pose = tuple(v.n for v in a["at"]) + ang
            f = tuple(v.n for v in a["load"])
            m = tuple(v.n for v in a["moment"]) if "moment" in a else (0.0, 0.0, 0.0)
            if len(f) != 3 or len(m) != 3:
                raise ParallelError("PARALLEL_INVALID", "load and moment are [x, y, z]")
            return [Q(t, FORCE, None, units.lookup("N")) for t in s.forces(pose, f, m)]
        # the workspace: corners and face centres of a box of travel around a pose, at +-tilt about each axis
        c = [v.n for v in a["at"]]
        tr = [v.n for v in a["travel"]]
        tilt = a["tilt"].n if "tilt" in a else 0.0
        poses = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for rot in ([(0, 0, 0)] + ([(tilt, 0, 0), (-tilt, 0, 0), (0, tilt, 0), (0, -tilt, 0), (0, 0, tilt),
                                                 (0, 0, -tilt)] if tilt else [])):
                        poses.append((c[0] + dx * tr[0], c[1] + dy * tr[1], c[2] + dz * tr[2]) + rot)
        for pose in poses:
            probs = s.problems(pose)
            if probs:
                return TestVal("fail", f"at ({pose[0] * 1000:.4g}, {pose[1] * 1000:.4g}, {pose[2] * 1000:.4g}) mm, "
                               f"roll {math.degrees(pose[3]):.3g}, pitch {math.degrees(pose[4]):.3g}, yaw "
                               f"{math.degrees(pose[5]):.3g} deg: {probs[0]} ({len(poses)} poses sampled)")
        return TestVal("pass", f"all {len(poses)} sampled poses within the legs' stroke and joint limits (sampled: the "
                       "corners, edges and faces of the travel box, at each tilt)")
    except ParallelError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None


__all__ = ["SIGNATURES", "ret_type", "call", "DeltaVal", "StewartVal"]
