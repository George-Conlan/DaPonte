"""Generic functions and records (spec 5.6): matching and substitution of type parameters.

A generic declaration names its parameters with optional bounds:

    fn last<T>(xs: Array<T>) -> T                      T: any type, no arithmetic
    fn total<Q: quantity>(xs: Array<Q>) -> Q           Q: any quantity, + - compare, scale by numbers
    fn midpoint<F: frame>(a: Point<F>, b: Point<F>) -> Point<F>   F: a coordinate frame
    record Pair<T> { a: T; b: T; }

Bodies are checked once against the parameters themselves, so they are valid for every type the
bounds allow. At each use the parameters are inferred from the argument types (`bind`), and the
signature is instantiated (`subst`). Frames stay frames: Point<F> bound to Point<base> makes F = base,
so a frame mismatch between two arguments is still caught.
"""

from __future__ import annotations

from dataclasses import replace

from . import typesys as T

BOUNDS = ("quantity", "frame")


def _norm(t: T.Type, bound: str) -> T.Type:
    """What a parameter is bound to: tolerance is a property of the value, not of the type argument,
    and a quantity parameter bound to Int widens to Scalar (Q / 2 must stay a Q)."""
    if isinstance(t, T.QType):
        return T.QType(t.dim, t.kind, False, t.integer and bound != "quantity")
    return t


def bind(ptype, at, b: dict, unify) -> str | None:
    """Match a parameter type against an argument type, recording type arguments in b.
    Returns a message on conflict, else None. Non-generic parts are left to the normal checks."""
    if isinstance(ptype, T.TypeParam):
        if isinstance(at, T.ErrorType):
            return None
        if ptype.bound == "quantity" and not (isinstance(at, T.QType)
                                              or (isinstance(at, T.TypeParam) and at.bound == "quantity")):
            return f"{ptype.pname} must be a quantity (declared `{ptype.pname}: quantity`), found {at}"
        if _partial(at):
            return None  # e.g. a bare `none`: says nothing about T
        got = _norm(at, ptype.bound)
        if ptype in b:
            joined = unify(b[ptype], got)
            if joined is None:
                return f"{ptype.pname} is {b[ptype]} in one place but {got} in another"
            b[ptype] = joined
        else:
            b[ptype] = got
        return None
    if isinstance(ptype, T.ArrayType) and isinstance(at, T.ArrayType):
        return bind(ptype.elem, at.elem, b, unify)
    if isinstance(ptype, T.OptionType) and isinstance(at, T.OptionType):
        if ptype.elem is not None and at.elem is not None:
            return bind(ptype.elem, at.elem, b, unify)
        return None
    if isinstance(ptype, T.ResultType) and isinstance(at, T.ResultType):
        for p, a in ((ptype.ok, at.ok), (ptype.err, at.err)):
            if p is not None and a is not None:
                msg = bind(p, a, b, unify)
                if msg:
                    return msg
        return None
    if isinstance(ptype, T.RecordType) and isinstance(at, T.RecordType) and ptype.decl is at.decl:
        for (_, pf), (_, af) in zip(ptype.fields, at.fields):
            msg = bind(pf, af, b, unify)
            if msg:
                return msg
        return None
    if isinstance(ptype, T.FramedType) and isinstance(at, T.FramedType) and ptype.geo == at.geo:
        return _bind_frame(ptype.frame, at.frame, b)
    if isinstance(ptype, T.TransformType) and isinstance(at, T.TransformType):
        return _bind_frame(ptype.src, at.src, b) or _bind_frame(ptype.dst, at.dst, b)
    if isinstance(ptype, T.RobotType) and isinstance(at, T.RobotType):
        return _bind_frame(ptype.base, at.base, b)
    return None


def _bind_frame(pf, af, b: dict) -> str | None:
    if not isinstance(pf, T.FrameParam):
        return None
    if pf in b and b[pf] is not af:
        return f"frame {pf.name} is '{b[pf].name}' in one place but '{af.name}' in another"
    b[pf] = af
    return None


def subst(t, b: dict):
    """Replace type parameters by their arguments throughout a type."""
    if not b or t is None:
        return t
    if isinstance(t, T.TypeParam):
        return b.get(t, t)
    if isinstance(t, T.ArrayType):
        return T.ArrayType(subst(t.elem, b))
    if isinstance(t, T.OptionType):
        return T.OptionType(subst(t.elem, b))
    if isinstance(t, T.ResultType):
        return T.ResultType(subst(t.ok, b), subst(t.err, b))
    if isinstance(t, T.RecordType):
        if not t.targs and not any(mentions(ft) for _, ft in t.fields):
            return t
        return T.RecordType(t.decl, tuple((n, subst(ft, b)) for n, ft in t.fields),
                            tuple(b.get(a, a) if isinstance(a, (T.TypeParam, T.FrameParam)) else subst(a, b)
                                  for a in t.targs))
    if isinstance(t, T.FramedType):
        return T.FramedType(t.geo, b.get(t.frame, t.frame))
    if isinstance(t, T.TransformType):
        return T.TransformType(b.get(t.src, t.src), b.get(t.dst, t.dst))
    if isinstance(t, T.RobotType):
        return replace(t, base=b.get(t.base, t.base))
    return t


def mentions(t) -> set:
    """The type and frame parameters appearing in a type."""
    if t is None:
        return set()
    if isinstance(t, T.TypeParam):
        return {t}
    if isinstance(t, T.ArrayType):
        return mentions(t.elem)
    if isinstance(t, T.OptionType):
        return mentions(t.elem)
    if isinstance(t, T.ResultType):
        return mentions(t.ok) | mentions(t.err)
    if isinstance(t, T.RecordType):
        out: set = set()
        for _, ft in t.fields:
            out |= mentions(ft)
        for a in t.targs:
            out |= {a} if isinstance(a, (T.TypeParam, T.FrameParam)) else mentions(a)
        return out
    if isinstance(t, T.FramedType):
        return {t.frame} if isinstance(t.frame, T.FrameParam) else set()
    if isinstance(t, T.TransformType):
        return {f for f in (t.src, t.dst) if isinstance(f, T.FrameParam)}
    if isinstance(t, T.RobotType):
        return {t.base} if isinstance(t.base, T.FrameParam) else set()
    return set()


def _partial(t) -> bool:
    if isinstance(t, T.OptionType):
        return t.elem is None
    if isinstance(t, T.ResultType):
        return t.ok is None or t.err is None
    return False
