"""std.cable: cable-driven parallel robots (roadmap item 160): camera rigs over a stadium (SkyCam), large-workspace
manipulators, motion simulators on cables.

    import std.cable as cab;
    export const cam = cab.robot(anchors: [[0 m, 0 m, 10 m], [20 m, 0 m, 10 m], [20 m, 15 m, 10 m], [0 m, 15 m, 10 m]],
                                 mass: 12 kg, tension: [20 N, 2000 N], drum: 50 mm);
    export const reach = cab.lengths(cam, at: [10 m, 7.5 m, 4 m]);
    export const pulls = cab.tensions(cam, at: [10 m, 7.5 m, 4 m], accel: [1 [m/s^2], 0 [m/s^2], 0 [m/s^2]]);
    export const field = cab.workspace(cam, from: [2 m, 2 m, 1 m], to: [18 m, 13 m, 8 m], samples: 6);

A cable runs from a fixed anchor to an attachment point on the platform (the platform's centre when `attachments:`
is left out: a point-mass robot, three translations). A cable can only pull, and must stay taut: every tension lies
between tension[0] (the least that keeps it straight) and tension[1] (the cable's and winch's limit). Balance: the
cables' pulls plus gravity, the load and the platform's inertia sum to zero (forces; with attachments, moments too).
A pose is wrench-feasible when tensions in range exist. The tensions are a particular solution plus the balance's null
space (cables minus degrees of freedom: one for four cables on a point, two for eight on a platform); the limits cut
it to a polytope whose vertices are found exactly, and the answer is their centroid, a balanced interior solution.
An empty polytope is infeasible, a proof at that pose. Very redundant rigs fall back to Dykstra's projections. Cable sag and elasticity are ignored
(stiff cables, taut); the workspace is sampled, not proven between samples.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units

G = 9.80665
L_ = units.dim(L=1)
FORCE = units.dim(M=1, L=1, T=-2)

T.OPAQUE_MEMBERS["CableRobot"] = {"report": T.TEXT}
T.OPAQUE_MEMBERS["CableTensions"] = {"feasible": T.BOOL, "tensions": T.ArrayType(T.QType(FORCE)),
                                     "max_tension": T.QType(FORCE), "report": T.TEXT}
T.NAMEABLE_OPAQUE.update({"CableRobot"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "robot": (("anchors", "any", True), ("attachments", "any", False), ("mass", "mass", True),
              ("tension", "any", True), ("drum", "length", False), ("inertia", "any", False)),
    "lengths": (("robot", "any", True), ("at", "length3", True), ("roll", "angle", False), ("pitch", "angle", False),
                ("yaw", "angle", False)),
    "tensions": (("robot", "any", True), ("at", "length3", True), ("load", "any", False), ("accel", "any", False),
                 ("roll", "angle", False), ("pitch", "angle", False), ("yaw", "angle", False)),
    "workspace": (("robot", "any", True), ("from", "length3", True), ("to", "length3", True),
                  ("samples", "count", False), ("load", "any", False)),
    "winch_check": (("robot", "any", True), ("at", "length3", True), ("motor", "motor", True), ("ratio", "scalar", True),
                    ("efficiency", "scalar", False), ("load", "any", False), ("accel", "any", False)),
}


class CableError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = code, help


def _rot(roll, pitch, yaw):
    cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
    return ((cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr),
            (sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr),
            (-sp, cp * sr, cp * cr))


def _solve(A, b):
    n = len(A)
    M = [list(r) + [v] for r, v in zip(A, b)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-14:
            raise ZeroDivisionError
        M[c], M[p] = M[p], M[c]
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] for i in range(n)]


class CableRobotVal:
    def __init__(self, anchors, attachments, mass, t_lo, t_hi, drum, inertia):
        self.anchors, self.attachments, self.mass = anchors, attachments, mass
        self.t_lo, self.t_hi, self.drum, self.inertia = t_lo, t_hi, drum, inertia

    @property
    def six_dof(self) -> bool:
        return self.attachments is not None

    def points(self, p, rpy):
        if not self.six_dof:
            return [tuple(p)] * len(self.anchors)
        R = _rot(*rpy)
        return [tuple(p[i] + sum(R[i][j] * b[j] for j in range(3)) for i in range(3)) for b in self.attachments]

    def lengths(self, p, rpy=(0.0, 0.0, 0.0)):
        return [math.dist(a, q) for a, q in zip(self.anchors, self.points(p, rpy))]

    def structure(self, p, rpy):
        """Rows of the balance (3 forces, then 3 moments for a platform): column i is cable i's pull per newton."""
        pts = self.points(p, rpy)
        cols = []
        for a, q in zip(self.anchors, pts):
            d = [x - y for x, y in zip(a, q)]
            n = math.sqrt(sum(x * x for x in d))
            if n < 1e-9:
                raise CableError("CABLE_INVALID", "the platform is at an anchor: that cable has no direction")
            u = [x / n for x in d]
            col = list(u)
            if self.six_dof:
                r = [x - y for x, y in zip(q, p)]
                col += [r[1] * u[2] - r[2] * u[1], r[2] * u[0] - r[0] * u[2], r[0] * u[1] - r[1] * u[0]]
            cols.append(col)
        return [[c[k] for c in cols] for k in range(len(cols[0]))]

    def wrench(self, load, accel, moment=(0.0, 0.0, 0.0)):
        """What the cables must supply: m (a - g) - external force (and minus the external moment)."""
        w = [self.mass * accel[0] - load[0], self.mass * accel[1] - load[1], self.mass * (accel[2] + G) - load[2]]
        if self.six_dof:
            w += [-x for x in moment]
        return w

    def tensions(self, p, rpy, load, accel):
        """(tensions, feasible, residual). Exact for the usual rigs: the tensions are a particular solution plus the
        null space of the balance (dimension = cables - degrees of freedom); the tension limits cut that space to a
        polytope whose vertices are enumerated, and the answer is their centroid (a balanced interior solution). An
        empty polytope is infeasible. Very redundant rigs fall back to Dykstra's projections."""
        import itertools

        A = self.structure(p, rpy)
        w = self.wrench(load, accel)
        m, d = len(self.anchors), len(A)
        AAT = [[sum(A[r][k] * A[c][k] for k in range(m)) for c in range(d)] for r in range(d)]
        try:
            y = _solve(AAT, w)
        except ZeroDivisionError:
            raise CableError("CABLE_SINGULAR", "the cables cannot hold the platform in every direction here (they all "
                             "pass through one point or lie in one plane)") from None
        tp = [sum(A[i][k] * y[i] for i in range(d)) for k in range(m)]  # the least-norm balance
        # an orthonormal basis of the null space: project each unit vector off the row space, Gram-Schmidt
        basis = []
        for j in range(m):
            e = [1.0 if k == j else 0.0 for k in range(m)]
            yy = _solve(AAT, [A[i][j] for i in range(d)])
            v = [e[k] - sum(A[i][k] * yy[i] for i in range(d)) for k in range(m)]
            for b in basis:
                dot = sum(x * z for x, z in zip(v, b))
                v = [x - dot * z for x, z in zip(v, b)]
            nv = math.sqrt(sum(x * x for x in v))
            if nv > 1e-9:
                basis.append([x / nv for x in v])
            if len(basis) == m - d:
                break
        k = len(basis)
        scale = max(1.0, max(abs(x) for x in w))
        tol = 1e-9 * max(scale, self.t_hi)
        # constraints  g . s <= h : t_i <= hi and -t_i <= -lo
        cons = []
        for i in range(m):
            row = [basis[j][i] for j in range(k)]
            cons.append((row, self.t_hi - tp[i]))
            cons.append(([-x for x in row], tp[i] - self.t_lo))
        if k == 0:
            ok = all(self.t_lo - tol <= x <= self.t_hi + tol for x in tp)
            return [min(max(x, self.t_lo), self.t_hi) for x in tp], ok, 0.0 if ok else max(
                max(self.t_lo - x, x - self.t_hi, 0.0) for x in tp)
        if math.comb(len(cons), k) <= 50000:
            verts = []
            for pick in itertools.combinations(range(len(cons)), k):
                G_ = [cons[i][0] for i in pick]
                h_ = [cons[i][1] for i in pick]
                try:
                    sv = _solve(G_, h_)
                except ZeroDivisionError:
                    continue
                if all(sum(g * x for g, x in zip(gr, sv)) <= hr + tol for gr, hr in cons):
                    verts.append(sv)
            if verts:
                c = [sum(v[j] for v in verts) / len(verts) for j in range(k)]
                t = [tp[i] + sum(basis[j][i] * c[j] for j in range(k)) for i in range(m)]
                return t, True, 0.0
            t, _, resid = self._dykstra(A, w)  # the closest it can come, for the report
            return t, False, max(resid, tol)
        return self._dykstra(A, w)

    def _dykstra(self, A, w, iters: int = 20000):
        m, d = len(self.anchors), len(A)
        AAT = [[sum(A[r][k] * A[c][k] for k in range(m)) for c in range(d)] for r in range(d)]
        scale = max(1.0, max(abs(x) for x in w))

        def to_plane(x):
            r = [sum(A[i][k] * x[k] for k in range(m)) - w[i] for i in range(d)]
            y = _solve(AAT, r)
            return [x[k] - sum(A[i][k] * y[i] for i in range(d)) for k in range(m)]

        mid = (self.t_lo + self.t_hi) / 2
        x = [mid] * m
        p_a, p_b = [0.0] * m, [0.0] * m
        for _ in range(iters):
            y = to_plane([a + b for a, b in zip(x, p_a)])
            p_a = [a + b - c for a, b, c in zip(x, p_a, y)]
            z = [min(max(a + b, self.t_lo), self.t_hi) for a, b in zip(y, p_b)]
            p_b = [a + b - c for a, b, c in zip(y, p_b, z)]
            done = max(abs(a - b) for a, b in zip(x, z)) < 1e-10 * scale
            x = z
            if done:
                break
        resid = math.sqrt(sum((sum(A[i][k] * x[k] for k in range(m)) - w[i]) ** 2 for i in range(d)))
        return x, resid <= 1e-6 * scale, resid

    def daponte_fmt(self):
        kind = "6-DOF platform" if self.six_dof else "point platform"
        return (f"CableRobot({len(self.anchors)} cables, {kind}, {self.mass:g} kg; tensions {self.t_lo:g}..{self.t_hi:g} N)")

    def daponte_member(self, name):
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_key(self):
        return ("cable", tuple(self.anchors), tuple(self.attachments or ()), self.mass, self.t_lo, self.t_hi)


class TensionsVal:
    def __init__(self, t, feasible, resid, rob):
        self.t, self.feasible, self.resid, self.rob = t, feasible, resid, rob

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "feasible":
            return self.feasible
        if name == "tensions":
            return [Q(x, FORCE) for x in self.t]
        if name == "max_tension":
            return Q(max(self.t), FORCE)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        ts = ", ".join(f"{x:.4g}" for x in self.t)
        if self.feasible:
            return f"CableTensions([{ts}] N, all within {self.rob.t_lo:g}..{self.rob.t_hi:g} N)"
        return (f"CableTensions(not feasible: no tensions within {self.rob.t_lo:g}..{self.rob.t_hi:g} N balance this "
                f"pose ({self.resid:.3g} N short); closest [{ts}] N)")

    def daponte_key(self):
        return ("tensions", tuple(self.t), self.feasible)


def _vec(v, n=3):
    return tuple(x.n for x in v) if v is not None else (0.0,) * n


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    for key, dim, ex in (("load", FORCE, "[0 N, 0 N, -50 N]"), ("accel", units.dim(L=1, T=-2), "[1 [m/s^2], 0 [m/s^2], 0 [m/s^2]]")):
        if key in bound:
            t = bound[key][1]
            if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == dim):
                ck.diags.error("TYPE_MISMATCH", f"{key} is three values, e.g. {ex}", bound[key][0].span)
                return T.ERROR
    if fn == "robot":
        for key in ("anchors", "attachments"):
            if key in bound:
                t = bound[key][1]
                if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.ArrayType) and isinstance(t.elem.elem, T.QType)
                        and t.elem.elem.dim == L_):
                    ck.diags.error("TYPE_MISMATCH", f"{key} is a list of points, e.g. [[0 m, 0 m, 3 m], ...]",
                                   bound[key][0].span)
                    return T.ERROR
        t = bound["tension"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType) and t.elem.dim == FORCE):
            ck.diags.error("TYPE_MISMATCH", "tension is [least, most], e.g. [20 N, 2000 N]", bound["tension"][0].span)
            return T.ERROR
        return T.OpaqueType("CableRobot")
    arg, t = bound["robot"]
    if not (isinstance(t, T.OpaqueType) and t.kind == "CableRobot"):
        ck.diags.error("TYPE_MISMATCH", f"std.cable: 'robot' must be from cab.robot(...), found {t}", arg.span)
        return T.ERROR
    if fn == "lengths":
        return T.ArrayType(T.QType(L_))
    if fn == "tensions":
        return T.OpaqueType("CableTensions")
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "robot":
            anchors = [tuple(c.n for c in p) for p in a["anchors"]]
            att = [tuple(c.n for c in p) for p in a["attachments"]] if "attachments" in a else None
            tl, th = (x.n for x in a["tension"])
            need = 7 if att is not None else 4
            if any(len(p) != 3 for p in anchors + (att or [])):
                raise CableError("CABLE_INVALID", "every anchor and attachment is a point [x, y, z]")
            if att is not None and len(att) != len(anchors):
                raise CableError("CABLE_INVALID", "one attachment per anchor (cable)")
            if len(anchors) < need:
                raise CableError("CABLE_INVALID", f"a {'platform' if att else 'point'} held only by pulling cables needs "
                                 f"at least {need} of them (one more than its degrees of freedom), or gravity's help "
                                 f"and {need - 1} for a hanging robot")
            if not 0 <= tl < th or a["mass"].n <= 0:
                raise CableError("CABLE_INVALID", "tension is [least, most] with 0 <= least < most, and mass positive")
            return CableRobotVal(anchors, att, a["mass"].n, tl, th, a["drum"].n if "drum" in a else None, None)
        rob: CableRobotVal = a["robot"]
        rpy = tuple(a[k].n if k in a else 0.0 for k in ("roll", "pitch", "yaw"))
        if fn == "lengths":
            return [Q(x, L_) for x in rob.lengths(tuple(c.n for c in a["at"]), rpy)]
        if fn == "tensions":
            t, ok, res = rob.tensions(tuple(c.n for c in a["at"]), rpy, _vec(a.get("load")), _vec(a.get("accel")))
            return TensionsVal(t, ok, res, rob)
        if fn == "workspace":
            lo, hi = tuple(c.n for c in a["from"]), tuple(c.n for c in a["to"])
            n = int(a["samples"].n) if "samples" in a else 5
            if n < 2 or any(x >= y for x, y in zip(lo, hi)):
                raise CableError("CABLE_INVALID", "from must be below to on every axis, with at least 2 samples")
            load = _vec(a.get("load"))
            bad, total, worst = [], 0, 0.0
            for i in range(n):
                for j in range(n):
                    for k in range(n):
                        p = tuple(l + (h - l) * s / (n - 1) for l, h, s in zip(lo, hi, (i, j, k)))
                        total += 1
                        t, ok, _ = rob.tensions(p, (0.0, 0.0, 0.0), load, (0.0, 0.0, 0.0))
                        worst = max(worst, max(t))
                        if not ok:
                            bad.append(p)
            if bad:
                p = bad[0]
                return TestVal("fail", f"{len(bad)} of {total} sampled points cannot be held with tensions in "
                               f"{rob.t_lo:g}..{rob.t_hi:g} N; first at [{', '.join(f'{x:.3g}' for x in p)}] m (static; "
                               "sampled, not proven between samples)")
            return TestVal("pass", f"all {total} sampled points held statically, the highest tension {worst:.4g} N "
                                   f"(of {rob.t_hi:g} N; sampled, not proven between samples)")
        # winch_check
        if rob.drum is None:
            raise CableError("CABLE_INVALID", "the robot needs drum: (the winch drum's radius) to size its motors")
        t, ok, res = rob.tensions(tuple(c.n for c in a["at"]), rpy, _vec(a.get("load")), _vec(a.get("accel")))
        if not ok:
            return TestVal("fail", f"no tensions in range hold this pose ({res:.3g} N short): no winch can")
        eff = a["efficiency"].n if "efficiency" in a else 0.9
        need = max(t) * rob.drum / (a["ratio"].n * eff)
        cont = a["motor"].continuous.n
        peak = a["motor"].peak.n if a["motor"].peak is not None else cont
        st = "pass" if need <= peak else "fail"
        note = "continuously" if need <= cont else ("in bursts only (above continuous)" if need <= peak else "")
        return TestVal(st, f"the busiest winch pulls {max(t):.4g} N on a {rob.drum * 1000:g} mm drum: its motor needs "
                           f"{need:.3g} N·m {note}".rstrip() + f" (continuous {cont:g}, peak {peak:g} N·m)")
    except CableError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
