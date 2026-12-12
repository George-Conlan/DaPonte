"""std.material: materials with provenance, assigned to parts (spec 9.2; roadmap item 38).

`mat.named("6061-t6")` takes a material from Veyra's built-in table. Those values are *typical*
handbook figures, recorded as catalog provenance ("Veyra material table (typical)"), so anything
built from them says so; replace them with `mat.material(...)` and `measured(...)` values when the
real stock has been weighed or tested. Printed-plastic strengths are bulk-material figures, not the
strength of a printed part, which depends on layer direction and settings.

Available inside @cad modules: `import std.material as mat;`.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, replace

from . import typesys as T
from . import units

DENSITY = units.dim(M=1, L=-3)
PRESSURE = units.dim(M=1, L=-1, T=-2)

# name: (density g/cm^3, density band g/cm^3, Young's modulus GPa, yield strength MPa, description)
TABLE: dict[str, tuple[float, float, float, float, str]] = {
    "pla": (1.24, 0.03, 3.5, 50, "PLA (bulk; printed parts are weaker across layers)"),
    "petg": (1.27, 0.02, 2.1, 50, "PETG (bulk)"),
    "abs": (1.05, 0.03, 2.3, 40, "ABS (bulk)"),
    "pa12": (1.01, 0.02, 1.7, 48, "nylon PA12 (bulk)"),
    "pom": (1.41, 0.02, 3.0, 65, "acetal / POM (Delrin)"),
    "hdpe": (0.95, 0.01, 1.0, 25, "HDPE"),
    "6061-t6": (2.70, 0.01, 68.9, 276, "aluminum 6061-T6"),
    "7075-t6": (2.81, 0.01, 71.7, 503, "aluminum 7075-T6"),
    "1018": (7.87, 0.02, 205, 370, "steel 1018, cold drawn"),
    "304": (8.00, 0.03, 193, 215, "stainless steel 304, annealed"),
    "c360": (8.50, 0.05, 97, 310, "brass C360, half hard"),
    "inconel-718": (8.19, 0.02, 200, 1034, "Inconel 718, solution treated and aged (room temperature)"),
    "ti-6al-4v": (4.43, 0.02, 113.8, 880, "Ti-6Al-4V, annealed (room temperature)"),
}
TABLE_SOURCE = "Veyra material table (typical)"
# Poisson's ratio, typical (structural analysis, std.fea)
POISSON = {"pla": 0.36, "petg": 0.38, "abs": 0.35, "pa12": 0.40, "pom": 0.35, "hdpe": 0.42, "6061-t6": 0.33,
           "7075-t6": 0.33, "1018": 0.29, "304": 0.29, "c360": 0.34,
           "inconel-718": 0.29, "ti-6al-4v": 0.342}
# Typical thermal and fatigue data (std.fea): conductivity W/(m K), expansion 1/K, ultimate MPa, and fatigue
# strength MPa (endurance limit for steels; strength at 5e8 cycles for aluminum and brass, which have none).
# Plastics have no fatigue entry: their fatigue depends too much on print and temperature to tabulate.
THERMAL = {"pla": (0.13, 68e-6), "petg": (0.20, 60e-6), "abs": (0.17, 90e-6), "pa12": (0.25, 110e-6),
           "pom": (0.31, 110e-6), "hdpe": (0.48, 150e-6), "6061-t6": (167, 23.6e-6), "7075-t6": (130, 23.4e-6),
           "1018": (51.9, 12.0e-6), "304": (16.2, 17.3e-6), "c360": (115, 20.5e-6),
           "inconel-718": (11.4, 13.0e-6), "ti-6al-4v": (6.7, 8.6e-6)}
FATIGUE = {"6061-t6": (310, 96.5), "7075-t6": (572, 159), "1018": (440, 220), "304": (505, 240), "c360": (385, 138),
           "inconel-718": (1241, 620), "ti-6al-4v": (950, 510)}

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "named": (("name", "material_name", True),),
    "material": (("name", "text", True), ("density", "density", True), ("stiffness", "pressure", False),
                 ("strength", "pressure", False), ("poisson", "scalar", False), ("conductivity", "quantity", False),
                 ("expansion", "quantity", False), ("ultimate", "pressure", False), ("fatigue", "pressure", False),
                 ("colour", "text", False), ("finish", "text", False)),
    "density": (("material", "material", True),),
    "stiffness": (("material", "material", True),),
    "strength": (("material", "material", True),),
    "assign": (("part", "part", True), ("material", "material", True)),
    "mass": (("part", "part", True),),
    # mass properties (roadmap item 39; spec 9.2): inertia about the centre of mass, and shifted
    "properties": (("part", "part", True),),
    "inertia_at": (("props", "massprops", True), ("point", "length3", True)),
    "inertia": (("ixx", "moment", True), ("iyy", "moment", True), ("izz", "moment", True),
                ("ixy", "moment", False), ("ixz", "moment", False), ("iyz", "moment", False)),
    "props": (("mass", "mass", True), ("com", "length3", True), ("inertia", "inertia", True)),
}
MOMENT = units.dim(M=1, L=2)


# a finish: how metallic and how rough it looks (0..1 each)
FINISHES = {"gloss": (0.05, 0.18), "satin": (0.05, 0.45), "matte": (0.0, 0.8), "metal": (0.9, 0.3),
            "brushed": (0.95, 0.45), "anodised": (0.75, 0.3), "cast": (0.8, 0.42), "painted": (0.45, 0.42)}


@dataclass
class MaterialVal:
    name: str
    density: object  # Q
    stiffness: object = None  # Q (Young's modulus), or None when unknown
    strength: object = None  # Q (yield strength), or None when unknown
    source: str = ""
    poisson: object = None  # Q (dimensionless), or None when unknown
    conductivity: float | None = None  # W/(m K)
    expansion: float | None = None  # 1/K
    ultimate: float | None = None  # Pa
    fatigue: float | None = None  # Pa: endurance limit, or fatigue strength at the cycles the table states
    colour: str = ""  # how it looks, "#RRGGBB" (for views and for CAD files' appearance), "" when not given
    finish: str = ""  # gloss, satin, matte, metal or brushed


def _plain(x: float):
    from .evaluator import Q

    return Q(x, units.DIMLESS)


def _q(value_si: float, dim, unit_text: str, band_si: float = 0.0, label: str = "", ev=None, span=None):
    from .evaluator import Q
    from .evaluator import Source

    unit = units.parse(unit_text)
    if not band_si:
        return Q(value_si, dim, None, unit)
    if ev is not None:  # register the band so tolerance reports list it as a source
        ev.sources[label] = Source(label, band_si, band_si, unit, span)
        if ev.sampler is not None:
            return Q(value_si + ev.sampler(label, band_si, band_si), dim, None, unit)
    return Q(value_si, dim, None, unit, {label: (-band_si, band_si)}, (value_si - band_si, value_si + band_si))


def named(name: str, ev=None, span=None) -> MaterialVal:
    rho, band, e_gpa, y_mpa, desc = TABLE[name]
    return MaterialVal(desc,
                       _q(rho * 1000, DENSITY, "g/cm^3", band * 1000, f"material {name} density", ev, span),
                       _q(e_gpa * 1e9, PRESSURE, "GPa"),
                       _q(y_mpa * 1e6, PRESSURE, "MPa"),
                       TABLE_SOURCE, _plain(POISSON[name]), *THERMAL[name],
                       *((FATIGUE[name][0] * 1e6, FATIGUE[name][1] * 1e6) if name in FATIGUE else (None, None)))


@dataclass
class InertiaVal:
    """A 3x3 inertia tensor (kg·m²) as Q values; m[i][j], with products of inertia as -∫xy dm."""

    m: list


@dataclass
class MassPropsVal:
    mass: object  # Q
    com: list  # [Q, Q, Q]
    inertia: InertiaVal  # about the centre of mass, in the part's axes


def properties(part, ev=None):
    """Volume integrals from the geometry kernel, times the part's density (its band carries through)."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from .evaluator import Q, qmul

    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(part.shape.val().wrapped, g)
    rho = part.material.density
    vol = Q(g.Mass() * 1e-9, units.dim(L=3))
    c = g.CentreOfMass()
    L = units.dim(L=1)
    mm = units.parse("mm")
    com = [Q(v / 1000, L, None, mm) for v in (c.X(), c.Y(), c.Z())]
    mat = g.MatrixOfInertia()  # about the centre of mass, volume-weighted, mm^5
    tensor = [[qmul(Q(mat.Value(i + 1, j + 1) * 1e-15, units.dim(L=5)), rho) for j in range(3)] for i in range(3)]
    return MassPropsVal(qmul(vol, rho), com, InertiaVal(tensor))


def shifted(props: MassPropsVal, point) -> InertiaVal:
    """Parallel-axis theorem: I_p = I_c + m (|d|² E − d dᵀ), d = com − p."""
    from .evaluator import Q, qadd, qmul, qsub

    d = [qsub(c, p) for c, p in zip(props.com, point)]
    d2 = qadd(qadd(qmul(d[0], d[0]), qmul(d[1], d[1])), qmul(d[2], d[2]))
    out = []
    for i in range(3):
        row = []
        for j in range(3):
            term = qmul(d[i], d[j])
            term = qsub(d2, term) if i == j else qmul(term, Q(-1.0, units.DIMLESS))
            row.append(qadd(props.inertia.m[i][j], qmul(props.mass, term)))
        out.append(row)
    return InertiaVal(out)


def eigen_sym3(a: list) -> list[float]:
    """Eigenvalues of a symmetric 3x3 matrix (closed form; no numpy in the core)."""
    import math

    p1 = a[0][1] ** 2 + a[0][2] ** 2 + a[1][2] ** 2
    if p1 == 0:
        return sorted(a[i][i] for i in range(3))
    q = (a[0][0] + a[1][1] + a[2][2]) / 3
    p2 = sum((a[i][i] - q) ** 2 for i in range(3)) + 2 * p1
    p = math.sqrt(p2 / 6)
    b = [[(a[i][j] - (q if i == j else 0)) / p for j in range(3)] for i in range(3)]
    det = (b[0][0] * (b[1][1] * b[2][2] - b[1][2] * b[2][1]) - b[0][1] * (b[1][0] * b[2][2] - b[1][2] * b[2][0])
           + b[0][2] * (b[1][0] * b[2][1] - b[1][1] * b[2][0]))
    r = max(-1.0, min(1.0, det / 2))
    phi = math.acos(r) / 3
    e1 = q + 2 * p * math.cos(phi)
    e3 = q + 2 * p * math.cos(phi + 2 * math.pi / 3)
    return sorted([e1, e3, 3 * q - e1 - e3])


def inertia_problem(t: InertiaVal) -> str | None:
    """Why a tensor cannot belong to a real body (spec P10), or None."""
    a = [[t.m[i][j].n for j in range(3)] for i in range(3)]
    if any(abs(a[i][j] - a[j][i]) > 1e-12 * (abs(a[i][j]) + 1e-30) for i in range(3) for j in range(3)):
        return "it is not symmetric"
    ev = eigen_sym3(a)
    scale = max(abs(x) for x in ev) or 1.0
    if ev[0] <= 1e-12 * scale:
        return f"its principal moments ({', '.join(f'{x:.4g}' for x in ev)} kg·m²) are not all positive"
    if ev[0] + ev[1] < ev[2] * (1 - 1e-9):
        return (f"its principal moments ({', '.join(f'{x:.4g}' for x in ev)} kg·m²) break the triangle inequality: "
                "no real mass distribution has one moment larger than the other two together")
    return None


# ------------------------------------------------------------------ checker and evaluator hooks


def check_name(ck, ref, pname: str, arg) -> bool:
    from .syntax import TextLit

    if isinstance(arg.value, TextLit) and arg.value.value in TABLE:
        return True
    given = arg.value.value if isinstance(arg.value, TextLit) else None
    guess = difflib.get_close_matches(given.lower(), list(TABLE), n=1) if given else []
    ck.diags.error("MATERIAL_UNKNOWN",
                   f"{ref}: " + (f"no material named '{given}' in the built-in table" if given else
                                 "the material name must be written as text, e.g. \"6061-t6\""),
                   arg.span, help=f"did you mean '{guess[0]}'?" if guess else None,
                   notes=["built-in materials: " + ", ".join(TABLE),
                          "for anything else, describe it: mat.material(name: \"...\", density: ...)"])
    return False


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "named":
        name = bound["name"][0].value.value
        owner = getattr(ck, "std_owner", None)
        if owner is not None:  # the table's numbers are catalog data: record it where they enter
            ck.provenance.setdefault(owner, []).append(("catalog", f"{TABLE_SOURCE}: {name}", e.span))
        return T.MaterialType(name, frozenset({"density", "stiffness", "strength", "poisson"}))
    if fn == "material":
        props = frozenset({"density"} | {p for p in ("stiffness", "strength", "poisson") if p in bound})
        return T.MaterialType(bound["name"][0].value.value if hasattr(bound["name"][0].value, "value") else "custom",
                              props)
    if fn in ("density", "stiffness", "strength"):
        mt: T.MaterialType = bound["material"][1]  # type: ignore[assignment]
        if fn not in mt.props:
            ck.diags.error("MATERIAL_PROPERTY_MISSING", f"material '{mt.material}' has no {fn} value",
                           e.span, help=f"add it where the material is described: mat.material(..., {fn}: ...)")
            return T.ERROR
        return T.QType(DENSITY if fn == "density" else PRESSURE, None, True)
    if fn == "assign":
        mt = bound["material"][1]  # type: ignore[assignment]
        return replace(bound["part"][1], material=mt.material)
    if fn == "inertia_at" or fn == "inertia":
        return T.InertiaType()
    if fn == "props":
        return T.MassPropsType()
    # mass, properties
    part_t: T.PartType = bound["part"][1]  # type: ignore[assignment]
    if not part_t.material:
        what = "mass" if fn == "mass" else "mass properties"
        ck.diags.error("MATERIAL_MISSING", f"this part has no material, so its {what} are unknown"
                       if fn != "mass" else "this part has no material, so its mass is unknown", e.span,
                       help="assign one first: mat.assign(part, mat.named(\"pla\")), or use "
                            "cad.mass(part, density: ...)")
        return T.ERROR
    if fn == "properties":
        return T.MassPropsType()
    return T.QType(units.dim(M=1), None, True)


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail, qmul

    names = [p[0] for p in SIGNATURES[fn]]
    args: dict = {}
    pos = 0
    for a in e.args:
        key = a.name or names[pos]
        if a.name is None:
            pos += 1
        args[key] = ev.eval(a.value, env, owner)
    from .evaluator import std_extremes
    std_extremes(args, e.span)
    if fn == "named":
        return named(args["name"], ev, e.span)
    if fn == "material":
        if args["density"].n <= 0:
            raise _fail("CAD_INVALID", "a material's density must be positive", e.span)
        if "poisson" in args and not 0 <= args["poisson"].n < 0.5:
            raise _fail("CAD_INVALID", "Poisson's ratio of a solid is between 0 and 0.5", e.span)
        extra = {}
        for key, want, text in (("conductivity", units.dim(M=1, L=1, T=-3, Th=-1), "W/(m K), e.g. 167 [W/m/K]"),
                                ("expansion", units.dim(Th=-1), "1/K, e.g. 23.6e-6 [1/K]")):
            if key in args:
                if args[key].dim != want:
                    raise _fail("TYPE_UNIT_MISMATCH", f"{key} is in {text}", e.span)
                extra[key] = args[key].n
        for key in ("ultimate", "fatigue"):
            if key in args:
                extra[key] = args[key].n
        if "colour" in args:
            import re

            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", args["colour"]):
                raise _fail("CAD_INVALID", f"'{args['colour']}' is not a colour: write it as #RRGGBB, e.g. \"#08225A\"",
                            e.span)
            extra["colour"] = args["colour"].upper()
        if "finish" in args:
            if args["finish"] not in FINISHES:
                raise _fail("CAD_INVALID", f"'{args['finish']}' is not a finish: one of {', '.join(FINISHES)}", e.span)
            extra["finish"] = args["finish"]
        return MaterialVal(args["name"], args["density"], args.get("stiffness"), args.get("strength"), "described",
                           args.get("poisson"), **extra)
    if fn in ("density", "stiffness", "strength"):
        return getattr(args["material"], fn)
    if fn == "assign":
        return replace(args["part"], material=args["material"])
    from .evaluator import Q

    if fn == "properties":
        return properties(args["part"], ev)
    if fn == "inertia_at":
        return shifted(args["props"], args["point"])
    if fn in ("inertia", "props"):
        if fn == "inertia":
            zero = Q(0.0, MOMENT)
            xx, yy, zz = args["ixx"], args["iyy"], args["izz"]
            xy, xz, yz = (args.get(k) or zero for k in ("ixy", "ixz", "iyz"))
            t = InertiaVal([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]])
        else:
            t = args["inertia"]
        why = inertia_problem(t)
        if why:
            raise _fail("INERTIA_INVALID", f"this inertia tensor is not physically possible: {why}", e.span,
                        help="inertia values come from mat.properties(part) or a measurement; check signs and units")
        if fn == "inertia":
            return t
        if args["mass"].n <= 0:
            raise _fail("INERTIA_INVALID", "a link's mass must be positive", e.span)
        return MassPropsVal(args["mass"], list(args["com"]), t)
    part = args["part"]
    return qmul(Q(part.volume_m3(), units.dim(L=3)), part.material.density)
