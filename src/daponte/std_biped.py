"""Two-legged walking with dynamic balance (roadmap item 122a): ZMP preview control on a linear inverted
pendulum (Kajita et al., "Biped walking pattern generation by using preview control of zero-moment point", 2003).

A biped cannot keep its centre of mass over a support polygon the way a spider can: in single support the
polygon is one foot. Instead the zero-moment point (ZMP: where the ground reaction acts) must stay inside the
foot. The planner lays out footsteps, makes a ZMP reference that sits under the stance foot and moves to the
next foot during double support, and computes a centre-of-mass motion whose ZMP tracks it, looking ahead along
the reference (preview). Legs then follow by IK with flat feet. Every sample is checked: the ZMP of the planned
motion inside its support polygon with a margin, every leg reachable and within its joint limits.
Model limits, stated in every report: the centre of mass at constant height, massless legs in the ZMP model,
flat level ground, no slip.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

G = 9.80665


def preview_gains(dt: float, zc: float, n: int, q: float = 1.0, r: float = 1e-6):
    """Gains of the cart-table preview controller: integral gain, state gain (3) and preview gains (n)."""
    import numpy as np
    from scipy.linalg import solve_discrete_are

    A = np.array([[1, dt, dt * dt / 2], [0, 1, dt], [0, 0, 1]])
    B = np.array([[dt ** 3 / 6], [dt * dt / 2], [dt]])
    C = np.array([[1, 0, -zc / G]])
    At = np.block([[np.eye(1), C @ A], [np.zeros((3, 1)), A]])
    Bt = np.vstack([C @ B, B])
    It = np.array([[1], [0], [0], [0]])
    Qt = It @ It.T * q
    P = solve_discrete_are(At, Bt, Qt, np.array([[r]]))
    S = np.linalg.inv(r + Bt.T @ P @ Bt)
    K = S @ Bt.T @ P @ At
    gi, gx = float(K[0, 0]), K[0, 1:]
    Ac = At - Bt @ K
    X = -Ac.T @ P @ It
    gd = [-gi]
    for _ in range(1, n):
        gd.append(float((S @ Bt.T @ X)[0, 0]))
        X = Ac.T @ X
    return A, B, C, gi, gx, gd


PREVIEW = 1.6  # s the controller looks ahead along the ZMP reference


def track(pref: list, dt: float, zc: float, preview: float = PREVIEW):
    """Centre-of-mass positions and the resulting ZMP along one axis, for a ZMP reference sampled every dt."""
    import numpy as np

    n = max(2, int(round(preview / dt)))
    A, B, C, gi, gx, gd = preview_gains(dt, zc, n)
    padded = list(pref) + [pref[-1]] * n
    x = np.array([[pref[0]], [0.0], [0.0]])
    err = 0.0
    com, zmp = [], []
    for k in range(len(pref)):
        p = float((C @ x)[0, 0])
        err += p - pref[k]
        ahead = sum(gd[j] * padded[k + j] for j in range(1, n))
        u = -gi * err - float(gx @ x[:, 0]) - ahead
        com.append(float(x[0, 0]))
        zmp.append(p)
        x = A @ x + B * u
    return com, zmp


@dataclass
class Step:
    foot: str  # the foot that swings in this step
    start: float  # s
    land: tuple  # (x, y) where it lands


def footsteps(left0: tuple, right0: tuple, steps: int, length: float, first: str) -> list:
    """Alternating footsteps: each swing foot lands `length` ahead of the other foot."""
    pos = {"left": left0, "right": right0}
    out = []
    foot = first
    for i in range(steps):
        other = "right" if foot == "left" else "left"
        ahead = pos[other][0] + (length if i < steps - 1 else 0.0)  # the last step closes the stance
        land = (ahead, pos[foot][1])
        out.append((foot, pos[foot], land))
        pos[foot] = land
        foot = other
    return out


def _foot_box(c: tuple, size: tuple) -> list:
    L, W = size[0] / 2, size[1] / 2
    return [(c[0] - L, c[1] - W), (c[0] + L, c[1] - W), (c[0] + L, c[1] + W), (c[0] - L, c[1] + W)]


def _margin(p: tuple, pts: list) -> float:
    """Signed distance from p to the convex hull of pts (positive inside)."""
    from .std_kinematics import _hull, _seg_dist

    poly = _hull(pts)
    n = len(poly)
    inside = all((poly[(i + 1) % n][0] - poly[i][0]) * (p[1] - poly[i][1])
                 - (poly[(i + 1) % n][1] - poly[i][1]) * (p[0] - poly[i][0]) >= 0 for i in range(n))
    d = min(_seg_dist(p, poly[i], poly[(i + 1) % n]) for i in range(n))
    return d if inside else -d


@dataclass
class BipedPlanVal:
    tree: object
    feet: tuple  # branch names (left, right)
    foot: tuple  # foot size (length, width) m
    dt: float
    times: list
    qs: list
    com: list  # (x, y) world
    zmp: list  # (x, y) world, of the planned centre-of-mass motion
    margins: list  # m, ZMP inside its support polygon
    phases: list  # text per sample: "double", "left", "right" (the stance foot)
    problems: list
    distance: float  # m the plan advances
    zc: float
    min_margin: float

    @property
    def feasible(self) -> bool:
        return not self.problems

    @property
    def duration(self) -> float:
        return self.times[-1] if self.times else 0.0

    def expected(self, cycles: int = 1) -> float:
        return self.distance

    def total_time(self, cycles: int = 1) -> float:
        return self.duration

    def q_at(self, t: float) -> list:
        if t >= self.times[-1]:
            return list(self.qs[-1])
        k = min(int(t / self.dt), len(self.qs) - 2)
        f = (t - self.times[k]) / self.dt
        return [a + f * (b - a) for a, b in zip(self.qs[k], self.qs[k + 1])]

    @property
    def heading(self) -> float:
        return 0.0

    def report(self) -> str:
        head = (f"biped walk: {len(set(s for s in self.phases if s != 'double'))} feet, {self.distance * 1000:.4g} mm in "
                f"{self.duration:.3g} s, centre of mass at {self.zc * 1000:.4g} mm, foot {self.foot[0] * 1000:g} x "
                f"{self.foot[1] * 1000:g} mm; ")
        model = ("; model: linear inverted pendulum (centre of mass at constant height, massless legs), "
                 "flat level ground, no slip")
        if self.problems:
            return head + "INFEASIBLE: " + "; ".join(self.problems[:3]) + (
                f" (+{len(self.problems) - 3} more)" if len(self.problems) > 3 else "") + model
        return head + (f"ZMP inside the support polygon at every sample, smallest margin "
                       f"{min(self.margins) * 1000:.3g} mm (needed {self.min_margin * 1000:.3g} mm)") + model

    def daponte_member(self, name: str):
        from . import units
        from .evaluator import Q

        if name == "feasible":
            return self.feasible
        if name == "margin":
            return Q(min(self.margins) if self.margins else 0.0, units.dim(L=1), None, units.parse("mm"))
        if name == "distance":
            return Q(self.distance, units.dim(L=1), None, units.parse("mm"))
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"BipedWalk({self.report()})"

    def daponte_key(self):
        return (self.feet, self.foot, round(self.distance, 9), len(self.qs), round(min(self.margins or [0]), 9))


def plan(tree, stand: list, feet: tuple, steps: int, length: float, step_time: float, double_support: float,
         lift: float, foot: tuple, min_margin: float, dt: float = 0.01) -> BipedPlanVal:
    from .std_kinematics import com as whole_com
    from .std_mechanics import MechError, solve

    tree.check_limits(stand)
    fr0 = tree.frames(stand)
    names = {b.name for b in tree.branches}
    if len(feet) != 2 or any(f not in names for f in feet) or any(tree.descendants(f) for f in feet):
        raise MechError("GAIT_INVALID", "a biped walk needs two end branches as feet, left then right")
    lf, rf = feet
    pos0 = {lf: fr0[lf][3], rf: fr0[rf][3]}
    ground = min(p[2] for p in pos0.values())
    c0, _ = whole_com(tree, stand)
    zc = c0[2] - ground
    if zc <= 0:
        raise MechError("GAIT_INVALID", "the centre of mass is not above the feet in the standing pose")
    tss, tds = step_time * (1 - double_support), step_time * double_support
    # ---- ZMP reference, swing paths and phases, sample by sample
    mid0 = ((pos0[lf][0] + pos0[rf][0]) / 2, (pos0[lf][1] + pos0[rf][1]) / 2)
    plan_steps = footsteps((pos0[lf][0], pos0[lf][1]), (pos0[rf][0], pos0[rf][1]), steps, length, "left")
    events = []  # (duration, zmp start, zmp end, phase, swing (foot, from, to) or None)
    where = {"left": (pos0[lf][0], pos0[lf][1]), "right": (pos0[rf][0], pos0[rf][1])}
    first_stance = where["right"]
    events.append((PREVIEW, mid0, mid0, "double", None))  # stand still for one preview horizon first
    events.append((0.6, mid0, first_stance, "double", None))
    for i, (foot_name, start, land) in enumerate(plan_steps):
        stance = "right" if foot_name == "left" else "left"
        events.append((tss, where[stance], where[stance], stance, (foot_name, start, land)))
        where[foot_name] = land
        nxt = land if i < len(plan_steps) - 1 else ((where["left"][0] + where["right"][0]) / 2,
                                                       (where["left"][1] + where["right"][1]) / 2)
        events.append((tds, where[stance], nxt, "double", None))
    end_mid = ((where["left"][0] + where["right"][0]) / 2, (where["left"][1] + where["right"][1]) / 2)
    events.append((1.0, end_mid, end_mid, "double", None))
    zref, phases, swing = [], [], []
    for dur, a, b, ph, sw in events:
        n = max(1, int(round(dur / dt)))
        for k in range(n):
            f = k / n
            zref.append((a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])))
            phases.append(ph)
            swing.append((sw, f) if sw else None)
    cx, zx = track([z[0] for z in zref], dt, zc)
    cy, zy = track([z[1] for z in zref], dt, zc)
    # ---- legs: feet where the plan puts them, body following the centre of mass, flat feet
    side = {"left": lf, "right": rf}
    current = {"left": (pos0[lf][0], pos0[lf][1]), "right": (pos0[rf][0], pos0[rf][1])}
    q = list(stand)
    per_branch = {b.name: b for b in tree.branches}
    qs, margins, problems, times = [], [], [], []
    for k in range(len(zref)):
        body = (cx[k] - c0[0], cy[k] - c0[1])
        targets = {}
        for leg in ("left", "right"):
            x, y = current[leg]
            z = ground
            if swing[k] and swing[k][0][0] == leg:
                (_, a, b), f = swing[k]
                x, y = a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])
                z = ground + lift * math.sin(math.pi * f)
            targets[leg] = (x - body[0], y - body[1], z)
        if swing[k] is None and k > 0 and swing[k - 1] is not None:  # a step just landed
            leg, _, land = swing[k - 1][0]
            current[leg] = land
            targets[leg] = (land[0] - body[0], land[1] - body[1], ground)
        for leg in ("left", "right"):
            name = side[leg]
            br = per_branch[name]
            fr = tree.frames(q)[name]
            mo, mR = fr[0], fr[1]
            t = targets[leg]
            local = tuple(sum(mR[i][j] * (t[i] - mo[i]) for i in range(3)) for j in range(3))
            flat = tuple(tuple(mR[i][j] for i in range(3)) for j in range(3))  # mR^T: the foot level in the body
            per = tree.split(q)
            try:
                sol = solve(tree.chain(br), per[name], target=local, orient=flat)
                k0 = 0
                out = []
                for b2 in tree.branches:
                    n2 = len(per[b2.name])
                    out += list(sol) if b2.name == name else q[k0:k0 + n2]
                    k0 += n2
                tree.check_limits(out)
                q = out
            except MechError as err:
                problems.append(f"t = {k * dt:.3g} s: {name} cannot reach its foot target ({err})")
        qs.append(list(q))
        times.append(k * dt)
        ph = phases[k]
        if ph == "double":
            pts = _foot_box(current["left"], foot) + _foot_box(current["right"], foot)
        else:
            pts = _foot_box(current[ph], foot)
        m = _margin((zx[k], zy[k]), pts)
        margins.append(m)
        if m < min_margin:
            problems.append(f"t = {k * dt:.3g} s: ZMP {abs(m) * 1000:.3g} mm {'inside' if m >= 0 else 'outside'} the "
                            f"{'feet' if ph == 'double' else ph + ' foot'}, under the {min_margin * 1000:.3g} mm needed")
    distance = end_mid[0] - mid0[0]
    return BipedPlanVal(tree, (lf, rf), foot, dt, times, qs, list(zip(cx, cy)), list(zip(zx, zy)), margins, phases,
                        problems, distance, zc, min_margin)
