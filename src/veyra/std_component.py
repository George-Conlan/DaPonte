"""std.component: one component, several coordinated views (spec 13.1-13.2; roadmap item 70).

Inside a `@component` module:

    import std.component as comp;
    export const servo = comp.define(name: "MG996R bracket", revision: "r3",
        design: parts.bracket,                                   // a Part
        collision: cad.collision(parts.bracket, tolerance: 0.5 mm),
        mechanical: comp.mechanical(mat.properties(parts.bracket), source: "design"),
        electrical: power.servo,                                 // an electrical part
        params: [comp.param("arm_length", value: arm_length, min: 40 mm, max: 120 mm,
                            calibrated: [60 mm, 100 mm])]);
    // servo.design, servo.collision, ...: a view the component does not declare is a compile-time error

Invariants checked when the component is built (13.2): the collision view approximates this design
revision; a mechanical view computed from the design matches the design's own mass properties; every
parameter is inside its supported bounds, and inside its calibrated range unless `extrapolate: true`
allows otherwise (then the component is labelled as extrapolated).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import typesys as T
from . import units

VIEWS = ("design", "collision", "mechanical", "electrical")
SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "define": (("name", "text", True), ("revision", "text", True), ("design", "part", False),
               ("collision", "collision_view", False), ("mechanical", "mech_view", False),
               ("electrical", "elecpart", False), ("params", "comp_params", False)),
    "mechanical": (("props", "massprops", True), ("source", "mech_source", True)),
    "param": (("name", "text_literal", True), ("value", "quantity", True), ("min", "quantity", True),
              ("max", "quantity", True), ("calibrated", "range2", False), ("extrapolate", "bool", False)),
}


class ComponentError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


@dataclass
class MechViewVal:
    props: object  # MassPropsVal or LinkVal props
    source: str  # "design" | "measured"


@dataclass
class ParamVal:
    name: str
    value: object
    lo: object
    hi: object
    calibrated: tuple | None
    extrapolate: bool


@dataclass
class ComponentVal:
    name: str
    revision: str
    views: dict = field(default_factory=dict)
    params: list = field(default_factory=list)
    labels: list = field(default_factory=list)

    def report(self) -> str:
        return (f"{self.name} {self.revision}: views {', '.join(self.views) or 'none'}"
                + (f"; {'; '.join(self.labels)}" if self.labels else ""))


def build(a: dict) -> ComponentVal:
    from .std_cad import revision

    c = ComponentVal(a["name"], a["revision"])
    for v in VIEWS:
        if a.get(v) is not None:
            c.views[v] = a[v]
    design = c.views.get("design")
    coll = c.views.get("collision")
    if coll is not None and design is not None and coll.source_rev != revision(design):
        raise ComponentError("COMPONENT_INVARIANT_VIOLATED", f"the collision view of {c.name} was made from design "
                             f"revision {coll.source_rev}, but the component's design is revision {revision(design)}",
                             help="rebuild the collision view from this component's design")
    mech = c.views.get("mechanical")
    if mech is not None and mech.source == "design":
        if design is None:
            raise ComponentError("COMPONENT_INVARIANT_VIOLATED", f"{c.name}'s mechanical view says it was computed "
                                 "from the design, but the component has no design view")
        if getattr(design, "material", None) is None:
            raise ComponentError("COMPONENT_INVARIANT_VIOLATED", f"{c.name}'s design has no material, so a mechanical "
                                 "view computed from it cannot be checked")
        from .std_material import properties
        expect = properties(design).mass.n
        got = mech.props.mass.n
        if abs(expect - got) > 1e-9 * max(1.0, abs(expect)):
            raise ComponentError("COMPONENT_INVARIANT_VIOLATED", f"{c.name}'s mechanical view says it was computed "
                                 f"from the design, but its mass is {got:.6g} kg and the design's is {expect:.6g} kg",
                                 help='if it was weighed, say source: "measured"')
    for p in a.get("params") or []:
        v = p.value.n
        if not (p.lo.n <= v <= p.hi.n):
            raise ComponentError("COMPONENT_PARAMETER_OUT_OF_RANGE", f"{c.name}: {p.name} is outside the library's "
                                 "supported range", help="use a value inside the declared bounds")
        if p.calibrated is not None and not (p.calibrated[0].n <= v <= p.calibrated[1].n):
            if not p.extrapolate:
                raise ComponentError("COMPONENT_PARAMETER_OUT_OF_RANGE", f"{c.name}: {p.name} is outside the range "
                                     "its models were calibrated for, so they would be extrapolated",
                                     help="stay inside the calibrated range, or allow it with extrapolate: true")
            c.labels.append(f"{p.name} extrapolated beyond its calibrated range")
        c.params.append(p)
    return c


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .syntax import ArrayLit

    if fn == "mechanical":
        return T.OpaqueType("MechView")
    if fn == "param":
        v, lo, hi = bound["value"][1], bound["min"][1], bound["max"][1]
        for arg_name, t in (("min", lo), ("max", hi)):
            if t.dim != v.dim:  # type: ignore[attr-defined]
                ck.diags.error("TYPE_UNIT_MISMATCH", f"{arg_name} must be in the parameter's units ({v}), found {t}",
                               bound[arg_name][0].span)
                return T.ERROR
        if "calibrated" in bound and bound["calibrated"][1].elem.dim != v.dim:  # type: ignore[attr-defined]
            ck.diags.error("TYPE_UNIT_MISMATCH", "calibrated must be in the parameter's units",
                           bound["calibrated"][0].span)
            return T.ERROR
        return T.OpaqueType("ComponentParam", bound["name"][0].value.value)
    views = {}
    for v in VIEWS:
        if v in bound:
            views[v] = bound[v][1]
    if "params" in bound and isinstance(bound["params"][0].value, ArrayLit):
        seen: set = set()
        for item in bound["params"][0].value.items:
            pt = ck.node_types.get(id(item))
            if isinstance(pt, T.OpaqueType) and pt.detail in seen:
                ck.diags.error("DUPLICATE_DECLARATION", f"parameter {pt.detail} is declared twice", item.span)
                return T.ERROR
            if isinstance(pt, T.OpaqueType):
                seen.add(pt.detail)
    return T.ComponentType(bound["name"][0].value.value if hasattr(bound["name"][0].value, "value") else "component",
                           tuple(sorted(views.items(), key=lambda kv: kv[0])))


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "mechanical":
            props = a["props"]
            props = getattr(props, "props", props)  # a LinkVal carries its mass properties
            return MechViewVal(props, a["source"])
        if fn == "param":
            cal = tuple(a["calibrated"]) if "calibrated" in a else None
            if a["min"].n > a["max"].n:
                raise ComponentError("COMPONENT_PARAMETER_OUT_OF_RANGE", f"{a['name']}: min is above max")
            return ParamVal(a["name"], a["value"], a["min"], a["max"], cal, bool(a.get("extrapolate", False)))
        return build(a)
    except ComponentError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
