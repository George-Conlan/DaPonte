"""std.humanoid: humanoid robots as whole bodies (roadmap item 166): a full body from height and mass, centroidal
dynamics, and balance by the capture point.

    import std.humanoid as hum;
    export const body = hum.humanoid(base: pelvis, height: 1.6 m, mass: 55 kg);
    export const now = hum.centroidal(body, q, rates: qd, base_velocity: [0.3 [m/s], 0 [m/s], 0 [m/s]]);
    export const steady = hum.capture_check(body, q, stance: ["left_leg", "right_leg"],
                                            com_velocity: [0.2 [m/s], 0 [m/s]]);
    export const shove = hum.push_check(body, q, stance: [...], impulse: 15 [N*s], direction: 90 deg);

The body (humanoid). The trunk is the tree's base; legs (hip yaw, roll and pitch, knee, ankle pitch and roll),
arms (shoulder pitch and roll, elbow) and the head (neck yaw and pitch) are its branches, twenty joints in all. Sizes
and masses are Winter's (Biomechanics and Motor Control of Human Movement, table 4.1) as shares of height and body
mass, so the masses add up to the body's; limb inertias come from Winter's radii of gyration about each segment's
centre of mass (the same about both transverse axes; about the long axis, a solid cylinder a tenth of the segment's
length across); the trunk is a uniform box (hip-to-shoulder height, shoulder width, 0.6 of it deep) and the head a
uniform sphere. The base frame is between the hip joints, x forward, y left, z up; a foot's sole is a rectangle
0.152 of the height long (a quarter of it behind the ankle) and 0.055 wide, under the ankle by 0.039 of the height.
Any std.kinematics function takes it: com, tips, ik, zmp_walk, stance_torques.

Centroidal dynamics (centroidal), after Orin and Goswami (2008): the centre of mass c and its velocity, the linear
momentum m c', the angular momentum about c, k = sum over links of (r_i - c) x m_i v_i + R_i I_i R_i' w_i, and the
centroidal inertia I_G (every link's inertia moved to c), whose inverse gives the average angular velocity
I_G^-1 k. Link velocities come from the exact link poses differenced over a tiny step of the joints (and the base's
own velocity, if it moves); MuJoCo's subtree momenta give the same numbers (tests/test_humanoids.py).

Balance (capture_check, push_check). With the centre of mass at height z over its soles, the linear inverted
pendulum's capture point is x = c + c' / w with w = sqrt(g / z): the point where stepping, or putting the zero-moment
point, brings the body to rest. Inside the support polygon (the convex hull of the stance feet's soles) by the
margin, the robot can stop where it stands; outside, it must step, at least as far as the capture point is beyond
the polygon. A push of impulse J changes c' by J / m. The pendulum assumes a constant height and no angular
momentum about the centre of mass; real recoveries also bend at the hips, so this is the conservative answer.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units

G = 9.80665
L_ = units.dim(L=1)
V_ = units.dim(L=1, T=-1)
P_ = units.dim(M=1, L=1, T=-1)
H_ = units.dim(M=1, L=2, T=-1)
I_ = units.dim(M=1, L=2)

# Winter table 4.1: length / height, mass / body mass, centre of mass / length from the proximal end, radius of
# gyration / length about the centre of mass
THIGH = (0.245, 0.100, 0.433, 0.323)
SHANK = (0.246, 0.0465, 0.433, 0.302)
FOOT = (0.152, 0.0145, 0.50, 0.475)
UPPER_ARM = (0.186, 0.028, 0.436, 0.322)
# forearm and hand as one segment from the elbow (0.146 + 0.108 of the height): Winter gives its centre of mass at
# 0.682 and its radius of gyration at 0.468 of the forearm's length (0.146), so 0.395 and 0.269 of the whole
FOREARM_HAND = (0.254, 0.022, 0.682 * 0.146 / 0.254, 0.468 * 0.146 / 0.254)
TRUNK = (0.288, 0.497, 0.50)  # hip to shoulder, mass share, centre of mass up from the hips
HEAD = (0.182, 0.081)
ANKLE_HEIGHT, FOOT_WIDTH, SHOULDER_WIDTH, HIP_WIDTH = 0.039, 0.055, 0.259, 0.191

T.OPAQUE_MEMBERS["Centroidal"] = {"com": T.ArrayType(T.QType(L_)), "com_velocity": T.ArrayType(T.QType(V_)),
                                  "linear": T.ArrayType(T.QType(P_)), "angular": T.ArrayType(T.QType(H_)),
                                  "average_rate": T.ArrayType(T.QType(units.dim(T=-1))), "report": T.TEXT}
T.NAMEABLE_OPAQUE.add("Centroidal")

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "humanoid": (("base", "frame", True), ("height", "length", True), ("mass", "mass", True)),
    "centroidal": (("robot", "tree", True), ("q", "angles", True), ("rates", "angvels", False),
                   ("base_velocity", "any", False), ("base_rate", "any", False)),
    "capture_check": (("robot", "tree", True), ("q", "angles", True), ("stance", "textlist", True),
                      ("com_velocity", "any", False), ("margin", "length", False)),
    "push_check": (("robot", "tree", True), ("q", "angles", True), ("stance", "textlist", True),
                   ("impulse", "any", True), ("direction", "angle", True), ("margin", "length", False)),
}

BRANCHES = ("left_leg", "right_leg", "left_arm", "right_arm", "head")


class HumanoidError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = "HUMANOID_INVALID", help


# ---------------------------------------------------------------- the body

def _rod_inertia(m: float, length: float, k: float, axis: str):
    """Inertia about the centre of mass: k L about the transverse axes, a cylinder L / 10 across about `axis`."""
    t = m * (k * length) ** 2
    a = 0.5 * m * (0.05 * length) ** 2
    d = {"x": (a, t, t), "y": (t, a, t), "z": (t, t, a)}[axis]
    return [[d[0], 0.0, 0.0], [0.0, d[1], 0.0], [0.0, 0.0, d[2]]]


def build(base, H: float, M: float):
    from .evaluator import Q
    from .std_kinematics import BranchVal, TreeVal
    from .std_material import InertiaVal
    from .std_mechanics import JointVal

    def L(x):
        return Q(x, L_)

    def ang(d):
        return Q(math.radians(d), units.DIMLESS, units.ANGLE)

    def joint(name, axis, off, lo, hi, m=0.0, com=(0.0, 0.0, 0.0), inertia=None):
        inert = InertiaVal([[Q(x, I_) for x in row] for row in inertia]) if inertia else None
        return JointVal(name, axis, tuple(L(x) for x in off), ang(lo), ang(hi), Q(m, units.dim(M=1)),
                        tuple(L(x) for x in com), inertia=inert)

    thigh, shank, foot = THIGH[0] * H, SHANK[0] * H, FOOT[0] * H
    branches = []
    for side, sy in (("left", 1.0), ("right", -1.0)):
        roll = (-30, 45) if side == "left" else (-45, 30)
        joints = [joint("hip_yaw", "z", (0, 0, 0), -45, 45),
                  joint("hip_roll", "x", (0, 0, 0), *roll),
                  joint("hip_pitch", "y", (0, 0, 0), -120, 30, THIGH[1] * M, (0, 0, -THIGH[2] * thigh),
                        _rod_inertia(THIGH[1] * M, thigh, THIGH[3], "z")),
                  joint("knee", "y", (0, 0, -thigh), 0, 150, SHANK[1] * M, (0, 0, -SHANK[2] * shank),
                        _rod_inertia(SHANK[1] * M, shank, SHANK[3], "z")),
                  joint("ankle_pitch", "y", (0, 0, -shank), -30, 45),
                  joint("ankle_roll", "x", (0, 0, 0), -25, 25, FOOT[1] * M, (0.25 * foot, 0, -ANKLE_HEIGHT * H / 2),
                        _rod_inertia(FOOT[1] * M, foot, FOOT[3], "x"))]
        branches.append(BranchVal(f"{side}_leg", "base", (0.0, sy * HIP_WIDTH * H / 2, 0.0),
                                  ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), joints,
                                  (L(0.0), L(0.0), L(-ANKLE_HEIGHT * H))))
    trunk_h = TRUNK[0] * H
    upper, fore = UPPER_ARM[0] * H, FOREARM_HAND[0] * H
    for side, sy in (("left", 1.0), ("right", -1.0)):
        roll = (-10, 180) if side == "left" else (-180, 10)
        joints = [joint("shoulder_pitch", "y", (0, 0, 0), -180, 60),
                  joint("shoulder_roll", "x", (0, 0, 0), *roll, UPPER_ARM[1] * M, (0, 0, -UPPER_ARM[2] * upper),
                        _rod_inertia(UPPER_ARM[1] * M, upper, UPPER_ARM[3], "z")),
                  joint("elbow", "y", (0, 0, -upper), -145, 0, FOREARM_HAND[1] * M,
                        (0, 0, -FOREARM_HAND[2] * fore), _rod_inertia(FOREARM_HAND[1] * M, fore, FOREARM_HAND[3], "z"))]
        branches.append(BranchVal(f"{side}_arm", "base", (0.0, sy * SHOULDER_WIDTH * H / 2, trunk_h),
                                  ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), joints,
                                  (L(0.0), L(0.0), L(-fore))))
    head_l, head_m = HEAD[0] * H, HEAD[1] * M
    r = 0.4 * head_l
    sphere = [[0.4 * head_m * r * r if i == k else 0.0 for k in range(3)] for i in range(3)]
    branches.append(BranchVal("head", "base", (0.0, 0.0, trunk_h), ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                              [joint("neck_yaw", "z", (0, 0, 0), -80, 80),
                               joint("neck_pitch", "y", (0, 0, 0), -50, 60, head_m, (0, 0, 0.5 * head_l), sphere)],
                              (L(0.0), L(0.0), L(head_l))))
    m_trunk = TRUNK[1] * M
    w, d = SHOULDER_WIDTH * H, 0.6 * SHOULDER_WIDTH * H
    tree = TreeVal(base, branches, m_trunk, (0.0, 0.0, TRUNK[2] * trunk_h))
    tree.body_inertia = [[m_trunk * (w * w + trunk_h * trunk_h) / 12, 0, 0],
                         [0, m_trunk * (d * d + trunk_h * trunk_h) / 12, 0],
                         [0, 0, m_trunk * (w * w + d * d) / 12]]
    tree.height = H
    tree.foot = (foot, FOOT_WIDTH * H)
    return tree


# ---------------------------------------------------------------- centroidal dynamics

def _mm(A, B):
    return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _mv(A, v):
    return [sum(A[i][k] * v[k] for k in range(3)) for i in range(3)]


def _tr(A):
    return [[A[j][i] for j in range(3)] for i in range(3)]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def links(tree, q):
    """(mass, com in world, R, inertia about com in the link frame) for the base body and every link."""
    out = [(tree.body_mass, list(tree.body_com), [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]],
            getattr(tree, "body_inertia", None))]
    fr = tree.frames(q)
    for b in tree.branches:
        for j, o, Rj in fr[b.name][2]:
            if j.mass.n <= 0:
                continue
            c = [o[i] + _mv(Rj, [x.n for x in j.com])[i] for i in range(3)]
            inert = [[x.n for x in row] for row in j.inertia.m] if j.inertia is not None else None
            out.append((j.mass.n, c, Rj, inert))
    return out


def _rate(R0, R1, h):
    """Angular velocity (world) taking R0 to R1 in time h: the rotation vector of R1 R0' over h."""
    D = _mm(R1, _tr(R0))
    ang = math.acos(max(-1.0, min(1.0, (D[0][0] + D[1][1] + D[2][2] - 1) / 2)))
    s = math.sin(ang)
    k = ang / (2 * s) if s > 1e-12 else 0.5
    return [k * (D[2][1] - D[1][2]) / h, k * (D[0][2] - D[2][0]) / h, k * (D[1][0] - D[0][1]) / h]


def centroidal(tree, q, qd=None, vb=(0.0, 0.0, 0.0), wb=(0.0, 0.0, 0.0)):
    """(c, c', p, k, I_G, average angular velocity)."""
    n = len(q)
    qd = list(qd) if qd is not None else [0.0] * n
    h = 1e-6
    now = links(tree, q)
    plus = links(tree, [a + h * b for a, b in zip(q, qd)])
    minus = links(tree, [a - h * b for a, b in zip(q, qd)])
    m = sum(x[0] for x in now)
    c = [sum(x[0] * x[1][i] for x in now) / m for i in range(3)]
    p, k = [0.0] * 3, [0.0] * 3
    IG = [[0.0] * 3 for _ in range(3)]
    for (mi, ci, Ri, Ii), (_, cp, Rp, _), (_, cm, Rm, _) in zip(now, plus, minus):
        vi = [(cp[a] - cm[a]) / (2 * h) for a in range(3)]
        wi = _rate(Rm, Rp, 2 * h)
        r = [ci[a] - c[a] for a in range(3)]
        vi = [vi[a] + vb[a] + _cross(wb, ci)[a] for a in range(3)]  # the base's own motion about its origin
        wi = [wi[a] + wb[a] for a in range(3)]
        p = [p[a] + mi * vi[a] for a in range(3)]
        rx = _cross(r, [mi * x for x in vi])
        Iw = _mm(_mm(Ri, Ii), _tr(Ri)) if Ii is not None else [[0.0] * 3 for _ in range(3)]
        k = [k[a] + rx[a] + _mv(Iw, wi)[a] for a in range(3)]
        rr = sum(x * x for x in r)
        for a in range(3):
            for b in range(3):
                IG[a][b] += Iw[a][b] + mi * ((rr if a == b else 0.0) - r[a] * r[b])
    import numpy as np

    avg = list(np.linalg.solve(np.array(IG), np.array(k)))
    return c, [x / m for x in p], p, k, IG, avg, m


class CentroidalVal:
    def __init__(self, c, cd, p, k, IG, avg, m):
        self.c, self.cd, self.p, self.k, self.IG, self.avg, self.m = c, cd, p, k, IG, avg, m

    def daponte_member(self, name):
        from .evaluator import Q

        dims = {"com": (self.c, L_), "com_velocity": (self.cd, V_), "linear": (self.p, P_), "angular": (self.k, H_),
                "average_rate": (self.avg, units.dim(T=-1))}
        if name in dims:
            vals, dim = dims[name]
            return [Q(float(x), dim) for x in vals]
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        f = lambda v, s=1.0: "[" + ", ".join(f"{x * s:.4g}" for x in v) + "]"  # noqa: E731
        return (f"Centroidal({self.m:g} kg; centre of mass {f(self.c, 1000)} mm moving {f(self.cd)} m/s; angular "
                f"momentum {f(self.k)} kg·m²/s about it)")

    def daponte_key(self):
        return ("centroidal", tuple(self.c), tuple(self.cd), tuple(self.k))


# ---------------------------------------------------------------- balance

def soles(tree, q, stance):
    """The stance feet's sole corners (world x, y) and the sole height (the lowest)."""
    fr = tree.frames(q)
    length, width = getattr(tree, "foot", (0.15, 0.06))
    pts, zs = [], []
    for name in stance:
        _, _, steps, tip, R = fr[name]
        for dx, dy in ((-0.25 * length, -width / 2), (0.75 * length, -width / 2), (0.75 * length, width / 2),
                       (-0.25 * length, width / 2)):
            w = _mv(R, [dx, dy, 0.0])
            pts.append((tip[0] + w[0], tip[1] + w[1]))
            zs.append(tip[2] + w[2])
    return pts, min(zs)


def hull(pts):
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts

    def half(ps):
        out = []
        for p in ps:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out

    lo, up = half(pts), half(reversed(pts))
    return lo[:-1] + up[:-1]


def signed_distance(p, poly):
    """Distance from p to the polygon's edge: positive inside, negative outside."""
    best = math.inf
    inside = True
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) < 0:
            inside = False
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((p[0] - x1) * dx + (p[1] - y1) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(p[0] - x1 - t * dx, p[1] - y1 - t * dy))
    return best if inside else -best


def capture(tree, q, stance, cd_xy):
    c, _, _, _, _, _, m = centroidal(tree, q)
    pts, z0 = soles(tree, q, stance)
    poly = hull(pts)
    z = c[2] - z0
    if z <= 0:
        raise HumanoidError("the centre of mass is not above the soles")
    w = math.sqrt(G / z)
    xi = (c[0] + cd_xy[0] / w, c[1] + cd_xy[1] / w)
    return xi, poly, c, z, w, m


def capture_report(xi, poly, c, z, margin, head):
    d = signed_distance(xi, poly)
    ok = d >= margin - 1e-12
    lines = [f"{head}: capture point ({xi[0] * 1000:.0f}, {xi[1] * 1000:.0f}) mm, centre of mass "
             f"({c[0] * 1000:.0f}, {c[1] * 1000:.0f}) mm at {z * 1000:.0f} mm over the soles"]
    if ok:
        lines.append(f"✓ {d * 1000:.0f} mm inside the support polygon (at least {margin * 1000:g} mm): it can stop "
                     "without stepping")
    else:
        lines.append(f"✗ {'outside' if d < 0 else 'inside'} the support polygon by {abs(d) * 1000:.0f} mm: it must "
                     f"step{f', at least {-d * 1000:.0f} mm beyond its feet' if d < 0 else ''}")
    lines.append("(linear inverted pendulum: constant height, no angular momentum about the centre of mass, so a "
                 "robot that also bends at the hips can do better)")
    return ok, lines


# ---------------------------------------------------------------- checker and evaluator

def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "humanoid":
        return T.TreeType(bound["base"][1].sym, 20, BRANCHES)
    for key, dim, what in (("base_velocity", V_, "three speeds, e.g. [0.3 [m/s], 0 [m/s], 0 [m/s]]"),
                           ("base_rate", units.dim(T=-1), "three angular rates, e.g. [0 [rad/s], 0 [rad/s], 1 [rad/s]]"),
                           ("com_velocity", V_, "two speeds (x, y), e.g. [0.2 [m/s], 0 [m/s]]")):
        if key in bound:
            arg, t = bound[key]
            el = t.elem if isinstance(t, T.ArrayType) else None
            if not (isinstance(el, T.QType) and el.dim == dim):
                ck.diags.error("TYPE_MISMATCH", f"std.humanoid: '{key}' must be {what}", arg.span)
                return T.ERROR
    if "impulse" in bound:
        arg, t = bound["impulse"]
        if not (isinstance(t, T.QType) and t.dim == P_):
            ck.diags.error("TYPE_MISMATCH", "std.humanoid: 'impulse' is a force times a time, e.g. 15 [N*s]", arg.span)
            return T.ERROR
    if fn == "centroidal":
        return T.OpaqueType("Centroidal")
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_mechanics import MechError
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "humanoid":
            H, M = a["height"].n, a["mass"].n
            if not 0.3 <= H <= 3.0 or M <= 0:
                raise HumanoidError("a humanoid's height is between 0.3 m and 3 m, and its mass positive")
            return build(a["base"], H, M)
        tree = a["robot"]
        q = [x.n for x in a["q"]]
        n = len(tree.movable)
        if len(q) != n:
            raise HumanoidError(f"q has {len(q)} angles; this robot has {n} joints")
        if fn == "centroidal":
            qd = [x.n for x in a["rates"]] if "rates" in a else None
            if qd is not None and len(qd) != n:
                raise HumanoidError(f"rates has {len(qd)} values; this robot has {n} joints")
            vb = [x.n for x in a["base_velocity"]] if "base_velocity" in a else [0.0] * 3
            wb = [x.n for x in a["base_rate"]] if "base_rate" in a else [0.0] * 3
            if len(vb) != 3 or len(wb) != 3:
                raise HumanoidError("base_velocity and base_rate have three components (x, y, z)")
            return CentroidalVal(*centroidal(tree, q, qd, vb, wb))
        stance = list(a["stance"])
        names = [b.name for b in tree.branches]
        for s in stance:
            if s not in names:
                raise HumanoidError(f"'{s}' is not a branch of this robot (it has {', '.join(names)})")
        margin = a["margin"].n if "margin" in a else 0.01
        if fn == "capture_check":
            v = [x.n for x in a["com_velocity"]] if "com_velocity" in a else [0.0, 0.0]
            if len(v) != 2:
                raise HumanoidError("com_velocity is two speeds, x and y")
            xi, poly, c, z, w, m = capture(tree, q, stance, v)
            ok, lines = capture_report(xi, poly, c, z, margin, f"moving at ({v[0]:g}, {v[1]:g}) m/s")
        else:
            J, th = a["impulse"].n, a["direction"].n
            c0, _, _, _, _, _, m = centroidal(tree, q)
            dv = (J / m * math.cos(th), J / m * math.sin(th))
            xi, poly, c, z, w, m = capture(tree, q, stance, dv)
            ok, lines = capture_report(xi, poly, c, z, margin,
                                       f"a {J:g} N·s push toward {math.degrees(th):g} deg ({math.hypot(*dv):.3g} m/s)")
        return TestVal("pass" if ok else "fail", "\n".join(lines))
    except (HumanoidError, MechError) as err:
        raise _fail(err.code, str(err), e.span, help=getattr(err, "help", None)) from None
