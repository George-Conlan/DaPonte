"""Inverse kinematics on the robot (roadmap item 150): a bounded position solver for one chain, generated as C++ for
firmware, with a Python twin that takes exactly the same steps (tests compile the C++ with the host's g++ and compare
the two). Damped least squares: at most `iterations` steps, each q += J^T (J J^T + damping^2 I)^-1 e with the step
capped and the joints clamped to their limits; it stops when the tool is within `tolerance` of the target. The cost
is fixed (iterations x one forward pass and a 3x3 solve), so it fits a control tick; whether it reaches is a
measured property of the robot and the seed (kin.ik_check), not a promise.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
MAX_STEP = 0.5  # rad (or m, for a prismatic joint): the most one iteration moves a joint


@dataclass
class Joint:
    kind: str  # revolute, prismatic or fixed
    axis: str
    offset: tuple  # m, in the previous link's frame
    zero: float  # calibrated zero offset added to the joint value
    lo: float
    hi: float


@dataclass
class Chain:
    name: str  # the branch's name, or the robot's
    mount: tuple  # m, in the base frame
    mount_R: tuple  # 3x3, base <- chain
    joints: list  # Joint, every joint (fixed ones included)
    tool: tuple  # m, in the last link's frame
    iterations: int = 30
    tolerance: float = 0.0005  # m
    damping: float = 0.01  # m: keeps steps sane near a straight (singular) leg

    @property
    def movable(self) -> list:
        return [j for j in self.joints if j.kind != "fixed"]

    @property
    def n(self) -> int:
        return len(self.movable)


def _mv(R, v):
    return tuple(R[i][0] * v[0] + R[i][1] * v[1] + R[i][2] * v[2] for i in range(3))


def _rot(axis, a):
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return ((1.0, 0.0, 0.0), (0.0, c, -s), (0.0, s, c))
    if axis == "y":
        return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


def _mm(a, b):
    return tuple(tuple(a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j] for j in range(3)) for i in range(3))


def forward(ch: Chain, q: list):
    """Tool point, and per movable joint its axis and origin in the base frame (after its offset)."""
    o, R = tuple(ch.mount), ch.mount_R
    axes, origins = [], []
    k = 0
    for j in ch.joints:
        off = _mv(R, j.offset)
        o = (o[0] + off[0], o[1] + off[1], o[2] + off[2])
        if j.kind == "fixed":
            continue
        v = q[k] + j.zero
        k += 1
        a = _mv(R, AXES[j.axis])
        axes.append(a)
        origins.append(o)
        if j.kind == "revolute":
            R = _mm(R, _rot(j.axis, v))
        else:
            o = (o[0] + a[0] * v, o[1] + a[1] * v, o[2] + a[2] * v)
    t = _mv(R, ch.tool)
    return (o[0] + t[0], o[1] + t[1], o[2] + t[2]), axes, origins


def _clamp(j: Joint, v: float) -> float:
    return j.lo if v < j.lo else (j.hi if v > j.hi else v)


def solve(ch: Chain, target, seed: list):
    """(q, iterations used, reached, error in m). Same arithmetic, in the same order, as the generated C++."""
    mov = ch.movable
    q = [_clamp(j, v) for j, v in zip(mov, seed)]
    for it in range(ch.iterations + 1):
        p, axes, origins = forward(ch, q)
        e = (target[0] - p[0], target[1] - p[1], target[2] - p[2])
        err = math.sqrt(e[0] * e[0] + e[1] * e[1] + e[2] * e[2])
        if err <= ch.tolerance:
            return q, it, True, err
        if it == ch.iterations:
            return q, it, False, err
        J = []  # columns: d(tool)/d(q_i)
        for j, a, o in zip(mov, axes, origins):
            if j.kind == "revolute":
                r = (p[0] - o[0], p[1] - o[1], p[2] - o[2])
                J.append((a[1] * r[2] - a[2] * r[1], a[2] * r[0] - a[0] * r[2], a[0] * r[1] - a[1] * r[0]))
            else:
                J.append(a)
        lam = ch.damping * ch.damping
        A = [[sum(c[r] * c[s] for c in J) + (lam if r == s else 0.0) for s in range(3)] for r in range(3)]
        y = _solve3(A, e)
        for i, (j, c) in enumerate(zip(mov, J)):
            d = c[0] * y[0] + c[1] * y[1] + c[2] * y[2]
            d = MAX_STEP if d > MAX_STEP else (-MAX_STEP if d < -MAX_STEP else d)
            q[i] = _clamp(j, q[i] + d)
    raise AssertionError("unreachable")


def _solve3(A, b):
    """Cramer's rule on a symmetric positive definite 3x3 (the damping keeps it so)."""
    def det(M):
        return (M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1]) - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0])
                + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0]))
    d = det(A)
    out = []
    for c in range(3):
        M = [[b[r] if s == c else A[r][s] for s in range(3)] for r in range(3)]
        out.append(det(M) / d)
    return out


def header(ch: Chain, ns: str) -> str:
    """The C++ twin of solve(): no allocation, no library beyond math.h."""
    mov = ch.movable
    rows = []
    for j in ch.joints:
        kind = {"revolute": 0, "prismatic": 1, "fixed": 2}[j.kind]
        rows.append(f"    {{{kind}, {'xyz'.index(j.axis)}, {{{j.offset[0]!r}, {j.offset[1]!r}, {j.offset[2]!r}}}, "
                    f"{j.zero!r}, {j.lo!r}, {j.hi!r}}},")
    R = ch.mount_R
    text = (Path(__file__).resolve().parent / "runtime" / "daponte_ik.hpp.in").read_text(encoding="utf-8")
    for mark, value in (("@NS@", ns), ("@NAME@", ch.name), ("@ITERATIONS@", str(ch.iterations)),
                        ("@TOLERANCE_MM@", f"{ch.tolerance * 1000:g}"), ("@JOINTS@", str(ch.n)), ("@ALL@", str(len(ch.joints))),
                        ("@TOLERANCE@", repr(ch.tolerance)), ("@DAMPING@", repr(ch.damping)), ("@ROWS@", chr(10).join(rows)),
                        ("@MOUNT@", ", ".join(repr(c) for c in ch.mount)), ("@R0@", ", ".join(repr(c) for c in R[0])),
                        ("@R1@", ", ".join(repr(c) for c in R[1])), ("@R2@", ", ".join(repr(c) for c in R[2])),
                        ("@TOOL@", ", ".join(repr(c) for c in ch.tool))):
        text = text.replace(mark, value)
    return text
