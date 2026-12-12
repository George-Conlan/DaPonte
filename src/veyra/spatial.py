"""Quaternions, named Euler conventions, wrenches and twists (spec 6.4-6.5).

All arithmetic uses the evaluator's quantity operations, so tolerances flow through
rotations, quaternion conversions and reference-point changes like everywhere else.

Conventions, stated once:
- Quaternions are written [w, x, y, z] (scalar first), as spec 6.4 requires for serialization.
- A quaternion must be unit length within QUAT_UNIT_TOLERANCE, unless built with normalize: true;
  a norm below QUAT_ZERO_NORM is always rejected (it has no rotation to normalize to).
- Euler conventions are named in full, e.g. "zyx-intrinsic": rotate about z, then the new y,
  then the newer x. "zyx-extrinsic" rotates about the fixed z, y, x axes in that order.
  There is no default order (spec 6.4).
- A wrench's moment and a twist's linear velocity depend on the point they are taken about;
  that point is part of the value, and adding two of them needs the same point (spec 6.5).
  Printed and serialized order is angular first, then linear.
"""

from __future__ import annotations

from dataclasses import dataclass

from .evaluator import ONE, ZERO, Q, Rot, Vec3, _fail, _sum, qadd, qdiv, qmul, qneg, qsqrt, qsub, rot_apply, rot_axis, \
    rot_compose

QUAT_UNIT_TOLERANCE = 1e-6  # |norm - 1| allowed without normalize: true
QUAT_ZERO_NORM = 1e-9  # below this a quaternion is rejected outright

AXES = "xyz"


@dataclass
class QuatVal:
    w: Q
    x: Q
    y: Q
    z: Q


@dataclass
class SpatialVal:
    """A wrench (angular = moment, linear = force) or twist (angular = ω, linear = v) about a point."""

    kind: str  # "Wrench" | "Twist"
    frame: object
    angular: tuple
    linear: tuple
    about: Vec3


# ------------------------------------------------------------------ quaternions


def quaternion(w: Q, x: Q, y: Q, z: Q, normalize: bool, span) -> QuatVal:
    norm = qsqrt(_sum([qmul(c, c) for c in (w, x, y, z)]), span)
    if norm.n < QUAT_ZERO_NORM:
        raise _fail("QUATERNION_INVALID", f"this quaternion's norm is {norm.n:.3g}: too close to zero to be a rotation",
                    span, notes=[f"norms below {QUAT_ZERO_NORM:g} are always rejected (spec 6.4)"])
    if abs(norm.n - 1) > QUAT_UNIT_TOLERANCE:
        if not normalize:
            raise _fail("QUATERNION_NOT_UNIT", f"this quaternion's norm is {norm.n:.9g}, not 1", span,
                        notes=[f"a rotation quaternion must have norm 1 within {QUAT_UNIT_TOLERANCE:g}"],
                        help="fix the components, or write normalize: true to scale it to length 1")
    if normalize:
        w, x, y, z = (qdiv(c, norm, span) for c in (w, x, y, z))
    return QuatVal(w, x, y, z)


def quat_to_rot(q: QuatVal) -> Rot:
    w, x, y, z = q.w, q.x, q.y, q.z
    two = Q(2.0, ONE.dim)

    def t(a, b):
        return qmul(two, qmul(a, b))

    m = (
        (qsub(ONE, qadd(t(y, y), t(z, z))), qsub(t(x, y), t(z, w)), qadd(t(x, z), t(y, w))),
        (qadd(t(x, y), t(z, w)), qsub(ONE, qadd(t(x, x), t(z, z))), qsub(t(y, z), t(x, w))),
        (qsub(t(x, z), t(y, w)), qadd(t(y, z), t(x, w)), qsub(ONE, qadd(t(x, x), t(y, y)))),
    )
    return Rot(m)


def rot_to_quat(r: Rot, span) -> QuatVal:
    """Shepperd's method: pick the largest of w, x, y, z to divide by, for accuracy. Result has w >= 0."""
    m = r.m
    tr = qadd(qadd(m[0][0], m[1][1]), m[2][2])
    cands = [tr.n, m[0][0].n, m[1][1].n, m[2][2].n]
    k = cands.index(max(cands))
    if k == 0:
        s = qmul(qsqrt(qadd(tr, ONE), span), Q(2.0, ONE.dim))  # s = 4w
        w = qmul(s, Q(0.25, ONE.dim))
        x = qdiv(qsub(m[2][1], m[1][2]), s, span)
        y = qdiv(qsub(m[0][2], m[2][0]), s, span)
        z = qdiv(qsub(m[1][0], m[0][1]), s, span)
    else:
        i = k - 1
        j, kk = (i + 1) % 3, (i + 2) % 3
        s = qmul(qsqrt(qadd(qsub(m[i][i], qadd(m[j][j], m[kk][kk])), ONE), span), Q(2.0, ONE.dim))  # 4 * q_i
        v = [None, None, None]
        v[i] = qmul(s, Q(0.25, ONE.dim))
        v[j] = qdiv(qadd(m[j][i], m[i][j]), s, span)
        v[kk] = qdiv(qadd(m[kk][i], m[i][kk]), s, span)
        w = qdiv(qsub(m[kk][j], m[j][kk]), s, span)
        x, y, z = v  # type: ignore[misc]
    if w.n < 0:
        w, x, y, z = (qneg(c) for c in (w, x, y, z))  # type: ignore[arg-type]
    return QuatVal(w, x, y, z)  # type: ignore[arg-type]


# ------------------------------------------------------------------ Euler conventions


def parse_convention(text: str) -> tuple[str, bool] | None:
    """"zyx-intrinsic" -> ("zyx", True). Axes must be x/y/z with no axis repeated back to back
    (Tait-Bryan like zyx, or proper Euler like zyz)."""
    axes, _, style = text.partition("-")
    if len(axes) != 3 or any(a not in AXES for a in axes) or axes[0] == axes[1] or axes[1] == axes[2]:
        return None
    if style not in ("intrinsic", "extrinsic"):
        return None
    return axes, style == "intrinsic"


def matmul(a: Rot, b: Rot) -> Rot:
    return rot_compose(b, a)  # rot_compose(first, second) = second * first


def euler(axes: str, intrinsic: bool, angles: list[Q]) -> Rot:
    mats = [rot_axis(a, ang) for a, ang in zip(axes, angles)]
    if not intrinsic:
        mats = mats[::-1]  # fixed axes: the last rotation is applied last, i.e. multiplies on the left
    return matmul(matmul(mats[0], mats[1]), mats[2])


# ------------------------------------------------------------------ wrenches and twists


def cross(a, b) -> tuple:
    return (qsub(qmul(a[1], b[2]), qmul(a[2], b[1])),
            qsub(qmul(a[2], b[0]), qmul(a[0], b[2])),
            qsub(qmul(a[0], b[1]), qmul(a[1], b[0])))


def moved_to(s: SpatialVal, p: Vec3) -> SpatialVal:
    """Express the same wrench/twist about another point of the same frame.
    Wrench: M' = M + (p_old - p_new) x F.  Twist: v' = v + ω x (p_new - p_old)."""
    if s.kind == "Wrench":
        r = tuple(qsub(a, b) for a, b in zip(s.about.xyz, p.xyz))
        ang = tuple(qadd(m, c) for m, c in zip(s.angular, cross(r, s.linear)))
        return SpatialVal(s.kind, s.frame, ang, s.linear, p)
    r = tuple(qsub(a, b) for a, b in zip(p.xyz, s.about.xyz))
    lin = tuple(qadd(v, c) for v, c in zip(s.linear, cross(s.angular, r)))
    return SpatialVal(s.kind, s.frame, s.angular, lin, p)


def add(a: SpatialVal, b: SpatialVal, span) -> SpatialVal:
    gap = max(abs(x.n - y.n) for x, y in zip(a.about.xyz, b.about.xyz))
    if gap > 1e-12:
        raise _fail("REFERENCE_POINT_MISMATCH",
                    f"these {a.kind.lower()}es are taken about different points ({gap * 1000:.4g} mm apart)"
                    if a.kind == "Wrench" else
                    f"these twists are taken about different points ({gap * 1000:.4g} mm apart)", span,
                    notes=["adding them as numbers would give a wrong moment" if a.kind == "Wrench"
                           else "adding them as numbers would give a wrong velocity"],
                    help="move one first, e.g. b.moved_to(a.about) (spec 6.5)")
    return SpatialVal(a.kind, a.frame, tuple(qadd(x, y) for x, y in zip(a.angular, b.angular)),
                      tuple(qadd(x, y) for x, y in zip(a.linear, b.linear)), a.about)


def transformed(r: Rot, s: SpatialVal, dst, about: Vec3) -> SpatialVal:
    return SpatialVal(s.kind, dst, tuple(rot_apply(r, s.angular)), tuple(rot_apply(r, s.linear)), about)


__all__ = ["QuatVal", "SpatialVal", "quaternion", "quat_to_rot", "rot_to_quat", "parse_convention", "euler",
           "moved_to", "add", "transformed", "ZERO"]
