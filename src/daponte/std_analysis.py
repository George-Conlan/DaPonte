"""std.analysis: engineering questions answered by a model that is good enough for them (spec 9.5; item 55).

Inside an `@test` module, `import std.analysis as an;` gives the margin checks of std.test plus structural
models. Each answer records which model produced it and that model's limits, as `inferred` provenance,
so `daponte eval` and every downstream result say how the number was obtained:

    an.beam_deflection(length:, width:, height:, material:, load:, support: "cantilever")
        Euler-Bernoulli bending of a solid rectangular beam: tip (cantilever) or mid-span (simply supported)
        deflection under a point load. Needs the material's stiffness (Young's modulus).
    an.beam_stress(length:, width:, height:, load:, support:)
        peak bending stress (M c / I) for the same cases.
    an.deflection(robot, q)
        refused: a rigid-body robot model cannot answer deflection (ANALYSIS_MODEL_INSUFFICIENT).
"""

from __future__ import annotations

from . import std_test
from . import typesys as T
from . import units

SUPPORTS = {"cantilever": (1 / 3, 1.0), "simply_supported": (1 / 48, 0.25)}  # (deflection k, moment k)

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    **std_test.SIGNATURES,
    "beam_deflection": (("length", "length", True), ("width", "length", True), ("height", "length", True),
                        ("material", "material", True), ("load", "force", True), ("support", "support", False)),
    "beam_stress": (("length", "length", True), ("width", "length", True), ("height", "length", True),
                    ("load", "force", True), ("support", "support", False)),
    "deflection": (("robot", "robot", True), ("q", "angles", True)),
}

FIDELITY = {
    "beam_deflection": "Euler-Bernoulli {support} beam, solid rectangle: linear elastic, small deflection, "
                       "slender (length well over 5x height), point load; no shear, no stress concentrations",
    "beam_stress": "Euler-Bernoulli {support} beam bending stress M·c/I: linear elastic, point load; no stress "
                   "concentrations at holes or corners, no fatigue",
}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .syntax import TextLit

    if fn in std_test.SIGNATURES:
        return std_test.ret_type(ck, fn, bound, e)
    if fn == "deflection":
        ck.diags.error("ANALYSIS_MODEL_INSUFFICIENT", "a rigid-body robot model cannot answer deflection: its links "
                       "do not bend", e.span,
                       help="model the link as a beam: an.beam_deflection(length:, width:, height:, material:, load:)",
                       notes=["spec 9.5: an analysis must use a model able to answer its question"])
        return T.ERROR
    support = bound["support"][0].value.value if "support" in bound else "cantilever"
    if fn == "beam_deflection":
        mt = bound["material"][1]
        if "stiffness" not in mt.props:  # type: ignore[attr-defined]
            ck.diags.error("MATERIAL_PROPERTY_MISSING", f"material '{mt.material}' has no stiffness, so a "  # type: ignore[attr-defined]
                           "deflection cannot be computed", bound["material"][0].span,
                           help="give it one: mat.material(..., stiffness: 2.1 GPa)")
            return T.ERROR
    owner = getattr(ck, "std_owner", None)
    if owner is not None:
        ck.provenance.setdefault(owner, []).append(("inferred", FIDELITY[fn].format(support=support.replace("_", " ")),
                                                    e.span))
    _ = TextLit
    return T.QType(units.dim(L=1), None, True) if fn == "beam_deflection" else T.QType(units.dim(M=1, L=-1, T=-2),
                                                                                        None, True)


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail, qdiv, qmul

    if fn in std_test.SIGNATURES:
        return std_test.call(ev, fn, e, env, owner)
    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    support = a.get("support") or "cantilever"
    k_def, k_mom = SUPPORTS[support]
    L, w, h, F = a["length"], a["width"], a["height"], a["load"]
    for name, q in (("length", L), ("width", w), ("height", h)):
        if q.n <= 0:
            raise _fail("ANALYSIS_INVALID", f"the beam's {name} must be positive", e.span)

    def k(x):
        return Q(x, units.DIMLESS)

    I = qmul(qmul(w, qmul(h, qmul(h, h))), k(1 / 12))  # second moment of area, w h³ / 12
    if fn == "beam_deflection":
        E = a["material"].stiffness
        # cantilever: F L³ / (3 E I); simply supported, mid-span load: F L³ / (48 E I)
        num = qmul(qmul(F, qmul(L, qmul(L, L))), k(k_def))
        out = qdiv(num, qmul(E, I), e.span)
        return Q(out.n, out.dim, None, units.lookup("mm"), out.c, out.iv)
    # stress: M c / I with M = k F L, c = h / 2
    M = qmul(qmul(F, L), k(k_mom))
    out = qdiv(qmul(M, qmul(h, k(0.5))), I, e.span)
    return Q(out.n, out.dim, None, units.parse("MPa"), out.c, out.iv)
