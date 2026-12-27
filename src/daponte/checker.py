"""Name resolution and static checking (spec Sections 3, 4, 5, 6).

The checker collects every module's declarations before checking bodies
(spec 5.2: source order does not determine visibility), validates
annotations against the catalog, infers and checks quantity types (dimension
and semantic kind), tracks tolerance through types, and records the
dependency graph used by `daponte impact`.
"""

from __future__ import annotations

import difflib
import re
import math
from dataclasses import dataclass, field

from . import annotations as ann
from . import domains, kinds
from . import generics
from . import typesys as T
from . import units
from .diagnostics import DiagnosticBag
from .loader import Program
from .source import Span
from .syntax import (
    Annotation, Arg, ArrayLit, Assign, Binary, Block, BoolLit, Call, Choose, Const, EnumDecl, Expr, Fn,
    ForStmt, WhileStmt, ReturnStmt, BreakStmt, ContinueStmt, FrameDecl, IfExpr, IfStmt, LocalConst, Import, Index, Match, Member, Module, Name, NoneLit, NumberLit,
    QuantityLit, RecordDecl, TextLit, Toleranced, TypeExpr, Unary,
)

# ------------------------------------------------------------------ symbols


@dataclass(eq=False)
class Symbol:
    kind: str  # "module" | "const" | "fn" | "import" | "record" | "enum" | "frame"
    name: str
    node: object
    exported: bool
    scope: "ModuleScope | None"  # the module that declares it
    qualified: str
    type: T.Type | None = None
    state: str = "new"  # new | checking | done
    params: list[tuple[str, T.Type, Expr | None]] = field(default_factory=list)
    ret: T.Type | None = None
    module_scope: "ModuleScope | None" = None  # for kind == "module"
    fields: list[tuple[str, T.Type]] | None = None  # for kind == "record"
    std: str | None = None  # for imports of an available standard module, e.g. "std.cad"
    tparams: list | None = None  # generic fn/record: [T.TypeParam | T.FrameParam], built on first use
    part_body: T.Type | None = None  # fn declared `-> Part`: the part type its body makes (features, material)
    variant_fields: dict | None = None  # for kind == "enum": variant -> [(field, type)], [] for a variant without data
    # a function declared inside another's body, lifted to the module after checking: the enclosing function's
    # names it reads (passed as extra arguments at every call), and the local functions its own body can call
    captures: list = field(default_factory=list)
    local_fns: dict | None = None
    lifted: list = field(default_factory=list)  # the functions declared inside this one's body
    generic: bool = False  # a local function written with type parameters (refused)


@dataclass(eq=False)
class ModuleScope:
    name: str
    node: Module
    parent: "ModuleScope | None"
    path: list[str]
    members: dict[str, Symbol] = field(default_factory=dict)
    supported: bool = True
    annotations: list[str] = field(default_factory=list)
    unit: object = None  # loader.CompUnit for a file's root module

    def is_within(self, other: "ModuleScope") -> bool:
        s: ModuleScope | None = self
        while s is not None:
            if s is other:
                return True
            s = s.parent
        return False


# Internal reference "types" for names that are not values.
@dataclass(frozen=True)
class ModuleRef(T.Type):
    scope: ModuleScope

    def name(self) -> str:
        return f"module {self.scope.name}"


@dataclass(frozen=True)
class FnRef(T.Type):
    sym: Symbol

    def name(self) -> str:
        return f"fn {self.sym.name}"


@dataclass(frozen=True)
class BuiltinRef(T.Type):
    builtin: str

    def name(self) -> str:
        return f"builtin {self.builtin}"


@dataclass(frozen=True)
class RecordRef(T.Type):
    """A record name used as a value: callable as its constructor."""

    sym: Symbol

    def name(self) -> str:
        return f"record {self.sym.name}"


@dataclass(frozen=True)
class VariantRef(T.Type):
    """A variant with data named as a value, `Expr.binary`: callable with its fields, Expr.binary(op: ..., ...)."""

    sym: Symbol
    variant: str

    def name(self) -> str:
        return f"variant {self.sym.name}.{self.variant}"


@dataclass(frozen=True)
class EnumRef(T.Type):
    """An enum name used as a value: its variants are members."""

    sym: Symbol

    def name(self) -> str:
        return f"enum {self.sym.name}"


@dataclass(frozen=True)
class FrameRef(T.Type):
    """A frame name used in an expression, e.g. the `frame:` argument of point()."""

    sym: Symbol

    def name(self) -> str:
        return f"frame {self.sym.name}"


@dataclass(frozen=True)
class ClockRef(T.Type):
    """A clock name used in an expression, e.g. the `clock:` argument of timestamp()."""

    sym: Symbol

    def name(self) -> str:
        return f"clock {self.sym.name}"


@dataclass(frozen=True)
class StdRef(T.Type):
    namespace: str

    def name(self) -> str:
        return self.namespace


@dataclass(frozen=True)
class StdFnRef(T.Type):
    namespace: str
    fn: str

    def name(self) -> str:
        return f"{self.namespace}.{self.fn}"


# namespace -> (required annotation, signatures), built from the domain registry
STD_MODULES = {ns: (d.annotation, d.signatures) for ns, d in domains.REGISTRY.items()}
AVAILABLE_PROCESSES = {"cnc", "print3d", "laser"}  # @fabricate processes implemented in this build
PROCESS_MODULES = {"std.cnc": "cnc", "std.print3d": "print3d", "std.laser": "laser"}  # each needs its own @fabricate process


@dataclass(frozen=True)
class ImportRef(T.Type):
    """Member of an import that this build cannot resolve; already reported."""

    path: str

    def name(self) -> str:
        return f"import {self.path}"


# Geometry builtins: name -> parameter names (spec 6.3-6.4).
GEOM_BUILTINS: dict[str, tuple[str, ...]] = {
    "point": ("x", "y", "z", "frame"),
    "vector": ("x", "y", "z", "frame"),
    "direction": ("x", "y", "z", "frame"),
    "rot_x": ("angle",),
    "rot_y": ("angle",),
    "rot_z": ("angle",),
    "transform": ("from", "to", "rotation", "translation"),
    "norm": ("v",),
    "distance": ("a", "b"),
    "dot": ("a", "b"),
}
# Methods on geometric values: type name -> method -> parameter count.
GEOM_METHODS = {
    "Transform": {"then": 1, "apply": 1, "inverse": 0},
    "Rotation": {"then": 1, "inverse": 0, "to_quaternion": 0},
    "Quaternion": {"to_rotation": 0},
    "Wrench": {"moved_to": 1},
    "Twist": {"moved_to": 1},
    "ClockMap": {"apply": 1, "inverse": 0},
    "Measurement": {"age": 1},
}
# Spatial constructors (spec 6.4-6.5): name -> ((parameter, required), ...)
SPATIAL_BUILTINS: dict[str, tuple[tuple[str, bool], ...]] = {
    "quaternion": (("w", True), ("x", True), ("y", True), ("z", True), ("normalize", False)),
    "euler": (("convention", True), ("angles", True)),
    "wrench": (("force", True), ("moment", True), ("about", True)),
    "twist": (("angular", True), ("linear", True), ("about", True)),
    # clocks and measurements (spec 6.6)
    "timestamp": (("time", True), ("clock", True)),
    "clock_map": (("from", True), ("to", True), ("offset", True), ("drift", False)),
    "measurement": (("value", True), ("at", True), ("sensor", True), ("calibration", True), ("sigma", False),
                    ("bound", False)),
}
# Provenance markers (spec 7.7): name -> (required text args, optional args, usage)
PROVENANCE_MARKERS: dict[str, tuple[tuple[str, ...], tuple[str, ...], str]] = {
    "synthetic": ((), (), "synthetic(value)"),
    "catalog": (("source",), ("at",), 'catalog(1.2 [N*m], source: "servo datasheet rev C", at: 7.4 V)'),
    "measured": (("source",), (), 'measured(84 g, source: "kitchen scale, 2026-11-20")'),
    "fitted": (("source", "from"), ("from",), 'fitted(0.42, from: "bench", source: "step-response tuning 11-20")'),
    "inferred": (("rule",), (), 'inferred(0.8, rule: "default friction from the catalog family")'),
}
FITTED_FROM = ("sim", "bench", "hardware")
PROV_WRAPPERS = ("Authored", "Synthetic", "Catalog", "Measured", "Fitted", "Inferred")
def _kelvin_literal(e) -> bool:
    """A temperature written as a number in K (1 K): a plain number times it is a temperature in kelvin."""
    return isinstance(e, QuantityLit) and e.unit.offset == 0.0


TEMPERATURE_SCALE_HELP = ("scale a temperature difference instead, such as (t - 0 degC) * 2, or the number of "
                          "kelvin: t / 1 K * 2")
TEMPERATURE_HELP = ("an absolute temperature (K, degC, degF) minus another gives a difference (delta_K, delta_degC); "
                    "add differences to temperatures. To average two temperatures write a + (b - a) / 2")
EULER_HELP = ('name the convention, e.g. euler(convention: "zyx-intrinsic", angles: [yaw, pitch, roll]); '
              "axes are three of x/y/z with no axis repeated back to back, then -intrinsic (rotating axes) "
              "or -extrinsic (fixed axes)")

BUILTINS = {
    "nominal", "upper", "lower", "sqrt", "abs", "sin", "cos", "radians", "round", "floor", "ceil",
    "tan", "asin", "acos", "atan", "atan2", "exp", "ln", "log", "log10", "cbrt", "verdict", "len",
    "torque", "energy", "frequency", "angular_velocity", *GEOM_BUILTINS,
    "synthetic", "catalog", "measured", "fitted", "inferred", "unwrap_provenance",
    "some", "ok", "err", "text", *SPATIAL_BUILTINS,
    "sum", "min", "max", "any", "all", "first", "get", "has", "keys", "values",
    "put", "remove", "code", "char", "slice", "find", "starts_with", "ends_with", "split", "join", "trim", "parse_int",
    "parse_number", "bit_and", "bit_or", "bit_xor", "shift_left", "shift_right",
}
COLLECTION_BUILTINS = ("sum", "min", "max", "any", "all", "first", "get", "has", "keys", "values",  # item 171
                       "put", "remove")  # item 178c
# text for a compiler (item 178b), host only: what each takes, positionally, and gives. A text's positions count
# its characters (Unicode code points) from 0.
TEXT_BUILTINS: dict[str, tuple[tuple[str, ...], str, str]] = {
    "code": (("Text",), "Int", "code(c): the number of a one-character text, code(\"A\") is 65"),
    "char": (("Int",), "Text", "char(n): the one-character text numbered n, char(65) is \"A\""),
    "slice": (("Text", "Int", "Int"), "Text", "slice(t, start, end): the characters from start up to, not including, end"),
    "find": (("Text", "Text", "Int?"), "Option<Int>", "find(t, part) or find(t, part, start): where part first "
             "appears, at or after start"),
    "starts_with": (("Text", "Text"), "Bool", "starts_with(t, prefix)"),
    "ends_with": (("Text", "Text"), "Bool", "ends_with(t, suffix)"),
    "split": (("Text", "Text"), "Array<Text>", "split(t, separator): the pieces between separators"),
    "join": (("Array<Text>", "Text"), "Text", "join(pieces, separator)"),
    "trim": (("Text",), "Text", "trim(t): without spaces, tabs and line breaks at either end"),
    "parse_int": (("Text",), "Option<Int>", "parse_int(t): the whole number t writes, or none"),
    "parse_number": (("Text",), "Option<Scalar>", "parse_number(t): the number t writes (1.5, 2e-3), or none"),
}
# bits of an Int (item 178g: hashing for the compiler; registers on a device): two's complement on 64 bits. A
# shift counts 0 to 63; shift_left is checked like every Int operation (a bit shifted out of range is an
# overflow), shift_right keeps the sign (floor division by a power of two)
BIT_BUILTINS: dict[str, tuple[tuple[str, ...], str, str]] = {
    "bit_and": (("Int", "Int"), "Int", "bit_and(a, b): the bits set in both"),
    "bit_or": (("Int", "Int"), "Int", "bit_or(a, b): the bits set in either"),
    "bit_xor": (("Int", "Int"), "Int", "bit_xor(a, b): the bits set in one but not both"),
    "shift_left": (("Int", "Int"), "Int", "shift_left(a, n): a times 2^n, n from 0 to 63"),
    "shift_right": (("Int", "Int"), "Int", "shift_right(a, n): a divided by 2^n, rounded down, n from 0 to 63"),
}
WRAPPERS = ("some", "ok", "err")  # Option/Result constructors (spec 5.4); `none` is a keyword
KIND_CONSTRUCTORS = {
    "torque": units.TORQUE,
    "energy": units.ENERGY,
    "frequency": units.FREQUENCY,
    "angular_velocity": units.ANGULAR_VELOCITY,
}

PLANNED_TYPES = {
    "JointVector": "6.5",
    "Job": "9.1", "ArtifactRef": "9.1",
}


@dataclass
class Ctx:
    scope: ModuleScope
    owner: Symbol | None
    locals: dict[str, T.Type] = field(default_factory=dict)
    user_fn: bool = False
    local_fns: dict = field(default_factory=dict)  # name -> Symbol of a function declared in this body
    loops: int = 0  # how many loops the statement being checked is inside (break and continue need one)


# ------------------------------------------------------------------ pattern coverage (roadmap item 170)
#
# A pattern becomes a tree: WILD (a name or _), or (constructor, [sub-trees]) with constructors some/none, ok/err and
# an enum's variants. Coverage is the classic "usefulness" question: is there a value the earlier arms miss that
# this pattern matches? An arm nothing new reaches is unreachable; a match is exhaustive when no value is left.

WILD = ("_", None)


def _tree(p, variants):
    if p.kind in ("wild", "bind"):
        return WILD
    if p.kind == "none":
        return ("none", [])
    if p.kind == "variant":
        sym, name = variants[id(p.variant)]
        order = [f for f, _ in (sym.variant_fields or {}).get(name, [])]
        given = {f: sub for f, _, sub in (p.fields or [])}
        return (name, [_tree(given[f], variants) if f in given else WILD for f in order])
    return (p.kind, [_tree(p.sub, variants)])


def _binds_any(p) -> bool:
    return (p.kind == "bind" or (p.sub is not None and _binds_any(p.sub))
            or any(_binds_any(sub) for _, _, sub in (p.fields or [])))


def _ctors(t):
    """[(constructor, [argument types])] of a type, or None when its values are not enumerable."""
    if isinstance(t, T.OptionType):
        return [("some", [t.elem]), ("none", [])]
    if isinstance(t, T.ResultType):
        return [("ok", [t.ok]), ("err", [t.err])]
    if isinstance(t, T.EnumType):
        vf = t.decl.variant_fields or {}  # type: ignore[attr-defined]
        return [(v.name, [ft for _, ft in vf.get(v.name, [])]) for v in t.decl.node.variants]  # type: ignore[attr-defined]
    return None


def _empty_literal(e) -> bool:
    """An empty list `[]` or an empty map `[:]` as written."""
    return (isinstance(e, ArrayLit) and not e.items) or (type(e).__name__ == "MapLit" and not e.entries)


def has_data(t) -> bool:
    """Is this an enum whose variants carry data? Such values live only on the host (a board has no heap), are
    not compared with ==, and are not map keys."""
    return isinstance(t, T.EnumType) and any(v.fields for v in t.decl.node.variants)  # type: ignore[attr-defined]


def _buildable(t, visiting: set) -> bool:
    """Can a value of this type be built in finitely many steps? An enum can when one of its variants holds only
    buildable fields; a list, Option or map always can (empty, none)."""
    if isinstance(t, T.EnumType):
        if id(t.decl) in visiting:
            return False
        inner = visiting | {id(t.decl)}
        vf = t.decl.variant_fields or {}  # type: ignore[attr-defined]
        return any(all(_buildable(ft, inner) for _, ft in vf.get(v.name, []))
                   for v in t.decl.node.variants)  # type: ignore[attr-defined]
    if isinstance(t, T.RecordType):
        return all(_buildable(ft, visiting) for _, ft in t.fields)
    return True


def _cases_help(t) -> str:
    cs = _ctors(t)
    if cs is None:
        return ""
    return ", ".join(c for c, _ in cs)


def _specialize(rows, c, arity):
    out = []
    for r in rows:
        h = r[0]
        if h is WILD:
            out.append([WILD] * arity + r[1:])
        elif h[0] == c:
            out.append(list(h[1]) + r[1:])
    return out


def _useful(rows, q, types) -> bool:
    """Does the pattern vector q match some value that no row matches?"""
    if not q:
        return not rows
    h, t = q[0], types[0]
    cs = _ctors(t)
    if h is not WILD:
        args = next((a for c, a in (cs or []) if c == h[0]), [None] * len(h[1]))
        return _useful(_specialize(rows, h[0], len(h[1])), list(h[1]) + q[1:], args + types[1:])
    heads = {r[0][0] for r in rows if r[0] is not WILD}
    if cs is not None and all(c in heads for c, _ in cs):
        return any(_useful(_specialize(rows, c, len(a)), [WILD] * len(a) + q[1:], a + types[1:]) for c, a in cs)
    return _useful([r[1:] for r in rows if r[0] is WILD], q[1:], types[1:])


def _missing(rows, types):
    """A vector of trees no row matches (the value a match forgets), or None when the rows cover everything."""
    if not types:
        return None if rows else []
    t = types[0]
    cs = _ctors(t)
    heads = {r[0][0] for r in rows if r[0] is not WILD}
    if cs is not None and all(c in heads for c, _ in cs):
        for c, a in cs:
            w = _missing(_specialize(rows, c, len(a)), a + types[1:])
            if w is not None:
                return [(c, w[:len(a)])] + w[len(a):]
        return None
    w = _missing([r[1:] for r in rows if r[0] is WILD], types[1:])
    if w is None:
        return None
    if cs is None:
        return [WILD] + w
    c, a = next((c, a) for c, a in cs if c not in heads)
    return [(c, [WILD] * len(a))] + w


def _all_missing(rows, t) -> list:
    """A value the arms miss under each of the type's cases (every missing case, where one level would say so)."""
    cs = _ctors(t)
    if cs is None:
        w = _missing(rows, [t])
        return [] if w is None else [_show(w[0], t)]
    out = []
    for c, a in cs:
        w = _missing(_specialize(rows, c, len(a)), a)
        if w is not None:
            out.append(_show((c, w[:len(a)]), t))
    return out


def _show(tree, t) -> str:
    """A tree as Da Ponte writes the pattern: some(none), ok(_), Fault.jam."""
    if tree is WILD:
        return "_"
    c, subs = tree
    if isinstance(t, T.EnumType):
        fields = (t.decl.variant_fields or {}).get(c, [])  # type: ignore[attr-defined]
        shown = [f"{f}: {_show(s, ft)}" for (f, ft), s in zip(fields, subs) if s is not WILD]
        return f"{t.decl.name}.{c}" + (f"({', '.join(shown)})" if shown else "")  # type: ignore[attr-defined]
    if not subs:
        return c
    inner = t.elem if c == "some" else (t.ok if c == "ok" else t.err) if isinstance(t, (T.OptionType, T.ResultType)) else None
    return f"{c}({_show(subs[0], inner)})"


def _not_comparable(a: T.Type, b: T.Type, path: str = "") -> "tuple | None":
    """Why two records of one type cannot be compared with == field by field: (code, reason, help), or None when
    they can. Quantities, Int, Bool, Text, enums without data and records of those compare; a field with a
    tolerance has no single answer."""
    for (name, ft), (_, gt) in zip(a.fields, b.fields):  # type: ignore[attr-defined]
        where = path + name
        if isinstance(ft, T.QType) and isinstance(gt, T.QType):
            if ft.tol or gt.tol:
                return ("TOLERANCE_DROPPED", f"field '{where}' carries a tolerance, so the comparison has no single "
                        "answer", f"compare the nominal values yourself: nominal(a.{where}) == nominal(b.{where})")
            continue
        if isinstance(ft, (T.BoolType, T.TextType)) or (isinstance(ft, T.EnumType) and not has_data(ft)):
            continue
        if isinstance(ft, T.RecordType) and isinstance(gt, T.RecordType):
            inner = _not_comparable(ft, gt, where + ".")
            if inner is not None:
                return inner
            continue
        if T.is_error(ft) or T.is_error(gt):
            continue
        return ("TYPE_MISMATCH", f"field '{where}' is {ft}, which == does not compare",
                f"compare the other fields one by one, and look inside '{where}' yourself")
    return None


def falls_through(stmts: list) -> bool:
    """Whether running the statements can reach their end: not when one of them always returns, breaks or continues
    (an `if` whose two branches both do, or a `while true` that no `break` leaves)."""
    for st in stmts:
        if isinstance(st, (ReturnStmt, BreakStmt, ContinueStmt)):
            return False
        if isinstance(st, IfStmt) and st.otherwise is not None and not falls_through(st.then) \
                and not falls_through(st.otherwise):
            return False
        if isinstance(st, WhileStmt) and isinstance(st.cond, BoolLit) and st.cond.value and not _breaks(st.body):
            return False
    return True


def _breaks(stmts: list) -> bool:
    """Whether a `break` in these statements leaves the loop they are the body of (one in an inner loop does not)."""
    for st in stmts:
        if isinstance(st, BreakStmt):
            return True
        if isinstance(st, IfStmt) and (_breaks(st.then) or (st.otherwise is not None and _breaks(st.otherwise))):
            return True
    return False


def _names_in(node) -> set:
    """Every name a syntax tree reads (its Name nodes), whatever declares it."""
    out: set = set()
    todo = [node]
    while todo:
        x = todo.pop()
        if isinstance(x, Name):
            out.add(x.ident)
        if isinstance(x, (list, tuple)):
            todo.extend(x)
        elif hasattr(x, "__dataclass_fields__"):
            todo.extend(getattr(x, f) for f in x.__dataclass_fields__ if f != "span")
        elif isinstance(x, dict):
            todo.extend(x.values())
    return out


# ------------------------------------------------------------------ checker


class Checker:
    def __init__(self, program: "Program") -> None:
        self.program = program
        self.file_inputs: dict = {}  # Symbol -> {file paths it reads} (e.g. replay.load), hashed by builds
        self.replay_files: dict = {}  # id(call) -> resolved Path
        self.diags = DiagnosticBag()
        for d in program.diags:
            self.diags.add(d)
        self.root: ModuleScope | None = None
        self.symbols: list[Symbol] = []
        self.resolved: dict[int, Symbol] = {}  # id(Name/Member node) -> symbol
        self.variants: dict[int, tuple[Symbol, str]] = {}  # id(Member node) -> (enum, variant)
        self.record_ctors: dict[int, Symbol] = {}  # id(Call node) -> record symbol
        self.local_fn_syms: dict[int, Symbol] = {}  # id(Fn node in a body) -> its lifted function
        self.capture_calls: set[int] = set()  # id(Call) given the captured values of the local function it calls
        self.record_bases: set[int] = set()  # id(Call node) of R(base, field: ...): a copy of base with fields changed
        self.variant_ctors: dict[int, tuple[Symbol, str]] = {}  # id(Call node) -> (enum, variant with data)
        self.expected: dict[int, T.Type] = {}  # id(an empty [] or [:]) -> the type where it is written
        self.methods: dict[int, str] = {}  # id(Call node) -> method name on a geometric value
        self.member_calls: dict[int, "Symbol"] = {}  # id(Member node) -> a record's computed member (its fn)
        self.std_calls: dict[int, tuple[str, str]] = {}  # id(Call node) -> (namespace, function)
        self.node_types: dict[int, T.Type] = {}  # id(Expr) -> inferred type
        # Provenance sources declared in each constant/function (spec 7.7): owner -> [(kind, source, span)]
        self.provenance: dict[Symbol, list[tuple[str, str, Span]]] = {}
        self.deps: dict[Symbol, set[Symbol]] = {}
        self.tol_nodes: dict[str, list[Toleranced]] = {}
        self._stack: list[Symbol] = []

    # -------------------------------------------------------------- driver

    local_types: dict = {}  # replaced per instance in run()

    resolving: bool = False  # set by `daponte resolve`: unresolved choices are not errors
    limits: dict = {}  # [limits] from the entry package's daponte.toml (spec 20.4)
    choices_data: dict = {}  # replaced per instance: daponte.choices entries by qualified name

    def run(self) -> "Checker":
        self.chooses: list = []  # choices.ChoiceInfo, in checking order
        self.prov_decls: list = []  # (const, wrapper name, fitted-from, span) for Catalog<T> and friends
        self.choice_values: dict = {}  # id(Choose) -> its daponte.choices entry
        self.local_types = {}
        self.generic_calls: dict = {}  # id(Call) -> type arguments, in the callee's parameter order
        self.option_lifts: set = set()  # id(argument Expr) passed plainly to an Option<T> parameter: some(it)
        self.file_lits: dict = {}  # id(TextLit) -> resolved path, for a literal given where a File is expected
        self.text_units: dict = {}  # id(text() call) -> the Unit its value is shown in
        self.controllers: dict = {}  # id(ModuleScope) -> std_control.ControlInfo for each valid @control module
        for unit in self.program.units:
            scope = self._collect(unit.module, None, list(unit.prefix))
            scope.unit = unit
            unit.scope = scope
        if self.program.entry is not None:
            self.root = self.program.entry.scope  # type: ignore[assignment]
        for scope in self._all_scopes():
            self._check_module_annotations(scope)
        for scope in self._all_scopes():
            self._check_imports(scope)
        for sym in self.symbols:
            if sym.kind == "record":
                self._ensure_record(sym)
            elif sym.kind == "enum":
                self._check_enum(sym)
        for sym in self.symbols:
            if sym.kind == "fn":
                self._ensure_signature(sym)
        for scope in self._all_scopes():
            self._check_implements(scope)
        for sym in self.symbols:
            if sym.kind == "const":
                self._ensure_const(sym)
            elif sym.kind == "fn":
                self._check_fn_body(sym)
        from . import std_control
        for scope in self._all_scopes():
            if "control" in scope.annotations and scope.supported:
                std_control.check_module(self, scope)
        self._settle_choices()
        self._check_provenance_wrappers()
        return self

    def _all_scopes(self):
        for unit in self.program.units:
            yield from self._scopes(unit.scope)  # type: ignore[arg-type]

    def _scopes(self, scope: ModuleScope):
        yield scope
        for sym in scope.members.values():
            if sym.kind == "module" and sym.module_scope is not None:
                yield from self._scopes(sym.module_scope)

    # -------------------------------------------------------------- collection

    def _collect(self, node: Module, parent: ModuleScope | None, path: list[str]) -> ModuleScope:
        scope = ModuleScope(node.name, node, parent, path)
        for decl in node.decls:
            qualified = ".".join(path + [decl.name])
            if isinstance(decl, Module):
                child = self._collect(decl, scope, path + [decl.name])
                sym = Symbol("module", decl.name, decl, decl.exported, scope, qualified,
                             module_scope=child)
            elif isinstance(decl, Const):
                sym = Symbol("const", decl.name, decl, decl.exported, scope, qualified)
            elif isinstance(decl, Fn):
                sym = Symbol("fn", decl.name, decl, decl.exported, scope, qualified)
            elif isinstance(decl, Import):
                sym = Symbol("import", decl.name, decl, decl.exported, scope, qualified)
            elif isinstance(decl, RecordDecl):
                sym = Symbol("record", decl.name, decl, decl.exported, scope, qualified)
            elif isinstance(decl, EnumDecl):
                sym = Symbol("enum", decl.name, decl, decl.exported, scope, qualified)
            elif isinstance(decl, FrameDecl):
                sym = Symbol(decl.kind, decl.name, decl, decl.exported, scope, qualified)
            else:  # pragma: no cover
                continue
            if decl.name in scope.members:
                first = scope.members[decl.name].node
                self.diags.error(
                    "DUPLICATE_DECLARATION",
                    f"'{decl.name}' is declared more than once in module {node.name}",
                    decl.name_span,
                    secondary=[(first.name_span, "first declared here")],  # type: ignore[attr-defined]
                )
                continue
            scope.members[decl.name] = sym
            self.symbols.append(sym)
            self.deps.setdefault(sym, set())
            if isinstance(decl, RecordDecl):  # its computed members: functions of `self`, named Record.member
                fields = {f.name for f in decl.fields}
                for m in decl.members:
                    hidden = f"{decl.name}.{m.name}"
                    if m.name in fields or hidden in scope.members:
                        self.diags.error("DUPLICATE_DECLARATION",
                                         f"'{m.name}' is declared more than once in record {decl.name}", m.name_span)
                        continue
                    msym = Symbol("fn", hidden, m, decl.exported, scope, ".".join(path + [hidden]))
                    scope.members[hidden] = msym
                    self.symbols.append(msym)
                    self.deps.setdefault(msym, set())
        return scope

    # -------------------------------------------------------------- annotations

    def _check_module_annotations(self, scope: ModuleScope) -> None:
        node = scope.node
        domain: Annotation | None = None
        role: Annotation | None = None
        parent_ctx = Ctx(scope.parent or scope, None)
        for a in node.annotations:
            spec = ann.CATALOG.get(a.name)
            if spec is None:
                if a.name in ann.REMOVED:
                    self.diags.error(
                        "ANNOTATION_REMOVED",
                        f"@{a.name} was removed in revision 0.5",
                        a.span,
                        help=f"use {ann.REMOVED[a.name]} (spec Section 4.3)",
                    )
                else:
                    guess = ann.closest(a.name)
                    self.diags.error(
                        "ANNOTATION_UNKNOWN",
                        f"unknown annotation @{a.name}",
                        a.span,
                        help=f"did you mean @{guess}?" if guess else "see `daponte annotations` for the catalog",
                    )
                scope.supported = False
                continue
            scope.annotations.append(a.name)
            if spec.category == "domain":
                if domain is not None:
                    self.diags.error(
                        "ANNOTATION_CONFLICT",
                        f"module {node.name} has two domain annotations (@{domain.name}, @{a.name})",
                        a.span,
                        help="compose separate modules, one per domain (spec 3.3)",
                    )
                domain = domain or a
            else:
                if role is not None:
                    self.diags.error(
                        "ANNOTATION_CONFLICT",
                        f"module {node.name} has two role annotations (@{role.name}, @{a.name})",
                        a.span,
                    )
                role = role or a
            self._check_annotation_args(a, spec, parent_ctx)
            if a.name == "native":
                self._check_native_args(a)
            if a.name == "fabricate":
                proc = next((x.value for x in a.args if x.name == "process"), None)
                if isinstance(proc, Name) and proc.ident in ann.FABRICATION_PROCESSES \
                        and proc.ident not in AVAILABLE_PROCESSES:
                    scope.supported = False
                    self.diags.error(
                        "ANNOTATION_NOT_YET_SUPPORTED",
                        f"@fabricate(process: {proc.ident}) is planned but not available in this build",
                        a.span, notes=[f"available processes: {', '.join(sorted(AVAILABLE_PROCESSES))}"],
                    )
                elif proc is None:
                    scope.supported = False
                else:
                    scope.fabricate_process = proc.ident if isinstance(proc, Name) else None  # type: ignore[attr-defined]
            if not ann.is_supported(a.name):
                scope.supported = False
                edition = "first-edition, " if spec.first_edition else ""
                notes = [f"@{a.name} owns: {spec.owns}"]
                if a.name in ann.NEEDS_BACKEND:
                    notes.append(f"this build supports @{a.name} once its backend is installed: "
                                 f"{ann.NEEDS_BACKEND[a.name]}")
                self.diags.error(
                    "ANNOTATION_NOT_YET_SUPPORTED",
                    f"@{a.name} is in the catalog ({edition}planned {spec.milestone}) "
                    "but is not available in this build",
                    a.span,
                    notes=notes,
                )

    NATIVE_LISTS = {"sources": '["geom.c"]', "libraries": '["m"]', "include": '["/usr/include/eigen3"]',
                    "library_paths": '["/opt/lib"]'}

    def _check_native_args(self, a: Annotation) -> None:
        """@native (item 178j): its header and lists are written in the source; a header or source that is a file
        beside the source must be there (a "<header>" is the compiler's own)."""
        from .std_replay import resolve

        for arg in a.args:
            if arg.name == "header":
                lits = [arg.value] if isinstance(arg.value, TextLit) else None
                example = '"geom.h" (a file beside the source) or "<cmath>"'
            elif arg.name == "free":
                if not isinstance(arg.value, TextLit):
                    self.diags.error("NATIVE_ARG_INVALID", '@native(free: …) is written in the source: "gmshFree"',
                                     arg.value.span)
                continue
            elif arg.name in self.NATIVE_LISTS:
                items = arg.value.items if isinstance(arg.value, ArrayLit) else None
                lits = items if items is not None and all(isinstance(i, TextLit) for i in items) else None
                example = self.NATIVE_LISTS[arg.name]
            else:
                continue
            if lits is None:
                self.diags.error("NATIVE_ARG_INVALID", f"@native({arg.name}: …) is written in the source: {example}",
                                 arg.value.span)
                continue
            for lit in lits:
                system = lit.value.startswith("<") and lit.value.endswith(">")
                if arg.name in ("header", "sources") and not (arg.name == "header" and system):
                    resolve(self, lit, lit.value)

    def _check_native_signature(self, sym: Symbol, node) -> None:
        """A C function takes Scalar (a C double), Int (int64_t), Bool, Text (UTF-8, a const char*), or an Array of
        Scalar or Int (a pointer and a count); it gives one of those, or a record of them (its value, then what it
        writes through its pointers). Arrays and records cross only when the module names its C header (a ".h" file,
        beside the source or "<lib.h>"), from which the C function's own types are read."""
        def plain(t) -> bool:
            return (isinstance(t, (T.BoolType, T.TextType)) or t == T.SCALAR or t == T.INT)

        def numbers(t) -> bool:
            return isinstance(t, T.ArrayType) and (t.elem == T.SCALAR or t.elem == T.INT)

        def given(t) -> bool:  # what a C function can give: also arrays of arrays (an output of arrays)
            return plain(t) or numbers(t) or (isinstance(t, T.ArrayType) and numbers(t.elem))

        def result(t) -> bool:
            return given(t) or (isinstance(t, T.RecordType) and not t.targs and bool(t.fields)
                                and all(given(ft) for _, ft in t.fields))

        if node.tparams:
            self.diags.error("NATIVE_TYPE_UNSUPPORTED", f"{sym.name} is a C function, which is not generic",
                             node.name_span)
            return
        wide = False
        for (pname, pt, _), p in zip(sym.params, node.params):
            if not T.is_error(pt) and not (plain(pt) or numbers(pt)):
                self.diags.error("NATIVE_TYPE_UNSUPPORTED", f"parameter '{pname}' of C function {sym.name} is {pt}: "
                                 "a C function takes Scalar, Int, Bool, Text, or an Array of Scalar or Int",
                                 p.type_expr.span)
            wide = wide or numbers(pt)
        if sym.ret is not None and not T.is_error(sym.ret):
            if not result(sym.ret):
                self.diags.error("NATIVE_TYPE_UNSUPPORTED", f"C function {sym.name} gives {sym.ret}: a C function "
                                 "gives Scalar, Int, Bool, Text, an Array (or Array of Arrays) of Scalar or Int, or a record of them",
                                 node.ret.span)
            wide = wide or not plain(sym.ret)
        if wide and not self._native_header(sym.scope):
            self.diags.error("NATIVE_TYPE_UNSUPPORTED", f"C function {sym.name} takes or gives an array or a record, "
                             "which crosses only when the module names its C header (header: \"lib.h\")",
                             node.name_span)

    @staticmethod
    def _native_header(scope) -> bool:
        return any(arg.name == "header" and isinstance(arg.value, TextLit) and arg.value.value.rstrip(">").endswith(".h")
                   for a in scope.node.annotations if a.name == "native" for arg in a.args)

    def _check_annotation_args(self, a: Annotation, spec: ann.AnnotationSpec, ctx: Ctx) -> None:
        schema = {s.name: s for s in spec.args}
        seen: set[str] = set()
        for arg in a.args:
            assert arg.name is not None
            if arg.name in seen:
                self.diags.error("ANNOTATION_ARG_DUPLICATE", f"duplicate argument '{arg.name}'", arg.span)
                continue
            seen.add(arg.name)
            s = schema.get(arg.name)
            if s is None:
                expected = ", ".join(schema) or "no arguments"
                self.diags.error(
                    "ANNOTATION_ARG_UNKNOWN",
                    f"@{a.name} has no argument '{arg.name}' (expected: {expected})",
                    arg.span,
                )
                continue
            if s.choices:
                if not (isinstance(arg.value, Name) and arg.value.ident in s.choices):
                    self.diags.error(
                        "ANNOTATION_ARG_INVALID",
                        f"@{a.name}({s.name}: …) must be one of: {', '.join(s.choices)}",
                        arg.value.span,
                    )
            elif s.quantity is not None:
                t = self.infer(arg.value, ctx)
                if isinstance(t, T.QType):
                    problem = T.assignable(t, s.quantity)
                    if problem:
                        self.diags.error(problem[0], f"@{a.name}({s.name}: …): {problem[1]}", arg.value.span)
                elif not T.is_error(t):
                    self.diags.error("TYPE_MISMATCH", f"expected {s.quantity}, found {t}", arg.value.span)
        for s in spec.args:
            if s.required and s.name not in seen:
                hint = f" (one of: {', '.join(s.choices)})" if s.choices else ""
                self.diags.error(
                    "ANNOTATION_ARG_MISSING",
                    f"@{a.name} requires the argument '{s.name}'{hint}",
                    a.span,
                )

    # -------------------------------------------------------------- imports

    def _check_imports(self, scope: ModuleScope) -> None:
        for sym in scope.members.values():
            if sym.kind != "import":
                continue
            node: Import = sym.node  # type: ignore[assignment]
            path = ".".join(node.path)
            if node.path[0] == "std" and id(node) in self.program.imports:
                self._import_scope(sym)  # a standard-library module written in Da Ponte (src/daponte/stdlib)
            elif node.path[0] == "std":
                milestone = ann.namespace_milestone(path)
                if path in STD_MODULES:
                    needed = STD_MODULES[path][0]
                    proc_needed = PROCESS_MODULES.get(path)
                    if proc_needed and needed in scope.annotations \
                            and getattr(scope, "fabricate_process", None) != proc_needed:
                        if scope.supported:
                            self.diags.error("DOMAIN_CAPABILITY_REQUIRED",
                                             f"{path} can only be used in a @fabricate(process: {proc_needed}) module",
                                             node.span)
                        continue
                    if needed == "*":  # a library any module may use (std.visualize)
                        sym.std = path
                        continue
                    if needed not in scope.annotations:
                        self.diags.error(
                            "DOMAIN_CAPABILITY_REQUIRED",
                            f"{path} can only be used inside an @{needed} module",
                            node.span,
                            help=f"put this code in a module declared `@{needed} module …` (spec 3.2)",
                        )
                    elif ann.is_supported(needed):
                        sym.std = path
                    continue
                if milestone is None:
                    self.diags.error("MODULE_UNKNOWN", f"there is no standard module '{path}'", node.span)
                elif scope.supported:
                    # Inside unsupported modules the annotation error already explains this.
                    self.diags.error(
                        "CAPABILITY_UNSUPPORTED",
                        f"standard module '{path}' is planned for {milestone} and not available in this build",
                        node.span,
                    )
            elif id(node) in getattr(self.program, "ext_imports", {}):
                ns = self.program.ext_imports[id(node)]  # an activated extension domain (spec 14)
                needed = STD_MODULES[ns][0]
                if needed != "*" and needed not in scope.annotations:
                    self.diags.error("DOMAIN_CAPABILITY_REQUIRED", f"{path} can only be used inside an @{needed} "
                                     "module", node.span, help=f"put this code in a module declared `@{needed} module …`")
                elif needed == "*" or ann.is_supported(needed):
                    sym.std = ns
            else:
                needed = getattr(self.program, "plugin_imports", {}).get(id(node))  # a plugin written in Da Ponte
                if needed is not None and needed != "*" and needed not in scope.annotations:
                    self.diags.error("DOMAIN_CAPABILITY_REQUIRED", f"{path} can only be used inside an @{needed} "
                                     "module", node.span, help=f"put this code in a module declared `@{needed} module …`")
                self._import_scope(sym)  # file imports were loaded (or reported) by the loader

    def _import_scope(self, sym: Symbol) -> "ModuleScope | None":
        """The module scope an import refers to, following re-exports. None if unresolved."""
        if sym.module_scope is not None or sym.state == "done":
            return sym.module_scope
        if sym.state == "checking":
            return None
        sym.state = "checking"
        node: Import = sym.node  # type: ignore[assignment]
        target = self.program.imports.get(id(node))
        scope: ModuleScope | None = target.unit.scope if target else None  # type: ignore[assignment]
        for member in (target.members if target else []):
            assert scope is not None
            msym = scope.members.get(member)
            if msym is None:
                self.diags.error("MEMBER_UNDEFINED", f"module {scope.name} has no member '{member}'", node.span)
                scope = None
                break
            if not msym.exported:
                self.diags.error("PRIVATE_SYMBOL", f"'{member}' is not exported by {scope.name}", node.span,
                                 secondary=[(msym.node.name_span, "declared here without `export`")])  # type: ignore[attr-defined]
                scope = None
                break
            if msym.kind == "module":
                scope = msym.module_scope
            elif msym.kind == "import":
                scope = self._import_scope(msym)
            else:
                self.diags.error("IMPORT_INVALID", f"'{member}' is a {msym.kind}, not a module; "
                                 "import the module and refer to the member through it", node.span)
                scope = None
            if scope is None:
                break
        sym.module_scope = scope
        sym.state = "done"
        return scope

    # -------------------------------------------------------------- types

    def resolve_type(self, te: TypeExpr, ctx: Ctx) -> T.Type:
        name = te.name
        if name in PROV_WRAPPERS:
            self.diags.error("TYPE_INVALID", f"{name}<…> declares where a module constant's value comes from; use it "
                             "on constants (here, write the plain type)", te.span)
            return T.ERROR
        if name == "fn" and te.args:  # fn(A, B) -> R: the parameters, then the result
            parts = [self.resolve_type(a, ctx) for a in te.args]
            if any(T.is_error(p) for p in parts):
                return T.ERROR
            return T.FnType(tuple(parts[:-1]), parts[-1])
        tp = self._tparam(name, ctx)
        if tp is not None:
            if isinstance(tp, T.FrameParam):
                self.diags.error("TYPE_INVALID", f"'{name}' is a frame parameter; use it inside a type, "
                                 f"e.g. Point<{name}>", te.span)
                return T.ERROR
            if te.args:
                self.diags.error("TYPE_INVALID", f"type parameter '{name}' takes no type arguments", te.span)
                return T.ERROR
            return tp
        if name.startswith("[") and len(te.args) == 1 and isinstance(te.args[0], QuantityLit):  # [W/m^2/K]
            u = te.args[0].unit
            return T.QType(u.dim, u.kind)
        if name in units.QUANTITY_TYPES and not te.args:
            d, k = units.QUANTITY_TYPES[name]
            return T.QType(d, k)
        if name in units.QUANTITY_TYPES and len(te.args) == 1:  # Length<up>: which way it is measured (item 192a)
            d, k = units.QUANTITY_TYPES[name]
            way = te.args[0]
            ways = ", ".join(units.DIRECTIONS)
            if not (isinstance(way, TypeExpr) and not way.args and way.name in units.DIRECTIONS):
                self.diags.error("TYPE_INVALID", f"{name}<...> takes the direction it is measured along: one of "
                                 f"{ways}", te.span, help=f"e.g. {name}<up> for a value that is positive upward")
                return T.ERROR
            if k is not None or d == units.DIMLESS:
                self.diags.error("TYPE_INVALID", f"{name} is not measured along a direction: only a plain "
                                 "quantity (a Length, Speed, Acceleration, Force ...) is", te.span)
                return T.ERROR
            return T.QType(d, way.name)
        if name == "Bool" and not te.args:
            return T.BOOL
        if name == "Int" and not te.args:
            return T.INT
        if name == "Option":
            if len(te.args) != 1 or not isinstance(te.args[0], TypeExpr):
                self.diags.error("TYPE_INVALID", "Option takes one type: Option<Length>", te.span)
                return T.ERROR
            inner = self.resolve_type(te.args[0], ctx)
            return T.ERROR if T.is_error(inner) else T.OptionType(inner)
        if name == "Result":
            if len(te.args) != 2 or not all(isinstance(a, TypeExpr) for a in te.args):
                self.diags.error("TYPE_INVALID", "Result takes two types: Result<Value, Error>, "
                                 "e.g. Result<Length, Text>", te.span)
                return T.ERROR
            ok_t = self.resolve_type(te.args[0], ctx)  # type: ignore[arg-type]
            err_t = self.resolve_type(te.args[1], ctx)  # type: ignore[arg-type]
            return T.ERROR if T.is_error(ok_t) or T.is_error(err_t) else T.ResultType(ok_t, err_t)
        if name == "Text" and not te.args:
            return T.TEXT
        if name == "Toleranced":
            if len(te.args) != 1 or not isinstance(te.args[0], TypeExpr):
                self.diags.error("TYPE_INVALID", "Toleranced takes exactly one quantity type", te.span)
                return T.ERROR
            inner = self.resolve_type(te.args[0], ctx)
            if isinstance(inner, T.QType):
                return inner.with_tol(True)
            if not T.is_error(inner):
                self.diags.error("TYPE_INVALID", f"Toleranced<{inner}> is not a quantity type", te.span)
            return T.ERROR
        if name == "Map":
            if len(te.args) != 2 or not all(isinstance(a, TypeExpr) for a in te.args):
                self.diags.error("TYPE_INVALID", "Map takes a key type and a value type: Map<Text, Length>", te.span)
                return T.ERROR
            key = self.resolve_type(te.args[0], ctx)  # type: ignore[arg-type]
            value = self.resolve_type(te.args[1], ctx)  # type: ignore[arg-type]
            if T.is_error(key) or T.is_error(value):
                return T.ERROR
            if not _map_key(key):
                self.diags.error("TYPE_INVALID", f"a map's keys are Text, Int or an enum, not {key}", te.span)
                return T.ERROR
            return T.DictType(key, value)
        if name == "Array":
            if len(te.args) != 1 or not isinstance(te.args[0], TypeExpr):
                self.diags.error("TYPE_INVALID", "Array takes exactly one element type", te.span)
                return T.ERROR
            inner = self.resolve_type(te.args[0], ctx)
            return T.ERROR if T.is_error(inner) else T.ArrayType(inner)
        if name in ("Point", "Vector", "Direction"):
            if len(te.args) != 1 or not isinstance(te.args[0], TypeExpr):
                self.diags.error("TYPE_INVALID", f"{name} takes exactly one frame, e.g. {name}<base>", te.span)
                return T.ERROR
            frame = self._resolve_frame(te.args[0], ctx)
            return T.ERROR if frame is None else T.FramedType(name, frame)
        if name == "Transform":
            if len(te.args) != 2 or not all(isinstance(a, TypeExpr) for a in te.args):
                self.diags.error("TYPE_INVALID", "Transform takes two frames: Transform<From, To>", te.span)
                return T.ERROR
            src = self._resolve_frame(te.args[0], ctx)  # type: ignore[arg-type]
            dst = self._resolve_frame(te.args[1], ctx)  # type: ignore[arg-type]
            return T.ERROR if src is None or dst is None else T.TransformType(src, dst)
        if name == "Rotation" and not te.args:
            return T.RotationType()
        if name == "Quaternion" and not te.args:
            return T.QuaternionType()
        if name in ("Timestamp", "ClockMap"):
            n = 1 if name == "Timestamp" else 2
            if len(te.args) != n or not all(isinstance(a, TypeExpr) for a in te.args):
                self.diags.error("TYPE_INVALID", f"{name} takes {n} clock(s), e.g. "
                                 f"{'Timestamp<board>' if n == 1 else 'ClockMap<board, laptop>'}", te.span)
                return T.ERROR
            clocks = [self._resolve_frame(a, ctx, "clock") for a in te.args]  # type: ignore[arg-type]
            if any(c is None for c in clocks):
                return T.ERROR
            return T.TimestampType(clocks[0]) if n == 1 else T.ClockMapType(clocks[0], clocks[1])
        if name in ("Signal", "Event"):
            want = 2 if name == "Signal" else 1
            if len(te.args) != want or not isinstance(te.args[0], TypeExpr):
                self.diags.error("TYPE_INVALID", "write Signal<Angle, 500 Hz> or Event<Bool>", te.span)
                return T.ERROR
            inner = self.resolve_type(te.args[0], ctx)
            if T.is_error(inner):
                return T.ERROR
            if isinstance(inner, T.QType):
                inner = inner.widened()
            if name == "Event":
                return T.SignalType(inner, None)
            from .std_signal import literal_rate
            rate = literal_rate(self, Arg(None, te.args[1], te.args[1].span))  # type: ignore[arg-type]
            return T.ERROR if rate is None else T.SignalType(inner, rate)
        if name == "Measurement":
            if len(te.args) != 1 or not isinstance(te.args[0], TypeExpr):
                self.diags.error("TYPE_INVALID", "Measurement takes one quantity type, e.g. Measurement<Angle>", te.span)
                return T.ERROR
            inner = self.resolve_type(te.args[0], ctx)
            if T.is_error(inner):
                return T.ERROR
            if not isinstance(inner, T.QType):
                self.diags.error("TYPE_INVALID", f"Measurement<{inner}> is not supported; measure a quantity", te.span)
                return T.ERROR
            return T.MeasurementType(inner.widened())
        if name in ("Wrench", "Twist"):
            if len(te.args) != 1 or not isinstance(te.args[0], TypeExpr):
                self.diags.error("TYPE_INVALID", f"{name} takes exactly one frame, e.g. {name}<base>", te.span)
                return T.ERROR
            frame = self._resolve_frame(te.args[0], ctx)
            return T.ERROR if frame is None else T.SpatialType(name, frame)
        user = self._resolve_type_name(te, ctx) if "." in name or self._user_type_here(name, ctx) else None
        if user is not None:
            return user  # a user's record or enum wins over a built-in domain type of the same name
        if name == "Part" and not te.args:
            return T.PartType()
        if name == "Assembly" and not te.args:
            return T.AssemblyType()  # any assembly; its instances are known when the program runs
        if name == "PartInstance" and not te.args:
            return T.InstanceType(T.PartType(), "")  # a placed part (asm.place); its id is known when the program runs
        if name == "Robot":  # Robot<base>: a serial robot on that base frame, its joints unknown until a value comes
            if len(te.args) != 1 or not isinstance(te.args[0], TypeExpr):
                self.diags.error("TYPE_INVALID", "Robot takes its base frame, e.g. Robot<base> (or Robot<F> in a "
                                 "function generic over a frame F)", te.span)
                return T.ERROR
            frame = self._resolve_frame(te.args[0], ctx)
            return T.ERROR if frame is None else T.RobotType(frame)
        if name == "ElectricalPart" and not te.args:
            return T.ElecPartType(None)  # pins checked when the program runs
        if name == "Joint" and not te.args:
            return T.JointType("", "")  # any joint; its name and kind are known when the program runs
        if name == "Branch" and not te.args:
            return T.OpaqueType("KinBranch", "")  # a kinematic-tree branch built by a helper function
        user = self._resolve_type_name(te, ctx)
        if user is not None:
            return user
        if name in T.NAMEABLE_OPAQUE and not te.args:
            return T.OpaqueType(name)  # a domain value a helper builds or takes (a Motor); user types win
        if name in PLANNED_TYPES:
            self.diags.error(
                "TYPE_NOT_YET_SUPPORTED",
                f"{name} is specified (spec {PLANNED_TYPES[name]}) but not implemented in this build",
                te.span,
            )
            return T.ERROR
        known = list(units.QUANTITY_TYPES) + ["Int", "Bool", "Text", "Toleranced", "Array", "Map", "Option",
                                              "Result"]
        guess = difflib.get_close_matches(name, known, n=1)
        self.diags.error(
            "TYPE_UNKNOWN", f"unknown type '{name}'", te.span,
            help=f"did you mean {guess[0]}?" if guess else None,
        )
        return T.ERROR

    def _tparams(self, sym: Symbol) -> list:
        """The generic parameters of a function or record (spec 5.6), created once per declaration."""
        if sym.tparams is not None:
            return sym.tparams
        out: list = []
        seen: set[str] = set()
        reserved = set(units.QUANTITY_TYPES) | {"Int", "Bool", "Text", "Option", "Result", "Array", "Map", "Toleranced",
                                                 "Point", "Vector", "Direction", "Transform", "Rotation", "Part"}
        for tp in getattr(sym.node, "tparams", []):
            if tp.name in seen:
                self.diags.error("DUPLICATE_DECLARATION", f"type parameter '{tp.name}' is declared twice", tp.span)
                continue
            if tp.name in reserved:
                self.diags.error("TYPE_INVALID", f"'{tp.name}' is already a type; name the parameter something "
                                 "else, e.g. T or Q", tp.span)
                continue
            seen.add(tp.name)
            out.append(T.FrameParam(tp.name) if tp.bound == "frame" else T.TypeParam(tp.name, tp.bound))
        sym.tparams = out
        return out

    def _tparam(self, name: str, ctx: Ctx):
        """A type or frame parameter visible here (inside a generic fn or record), or None."""
        owner = ctx.owner
        if owner is None or owner.kind not in ("fn", "record"):
            return None
        for p in self._tparams(owner):
            if (p.name if isinstance(p, T.FrameParam) else p.pname) == name:
                return p
        return None

    def _resolve_frame(self, te: TypeExpr, ctx: Ctx, kind: str = "frame") -> Symbol | None:
        """Resolve a frame (or clock) name used as a type argument (qualified names allowed)."""
        tp = self._tparam(te.name, ctx) if kind == "frame" else None
        if isinstance(tp, T.FrameParam):
            return tp  # type: ignore[return-value]
        if tp is not None:
            self.diags.error("FRAME_UNKNOWN", f"'{te.name}' is a type parameter, not a frame", te.span,
                             help=f"declare it `{te.name}: frame` to use it as a frame")
            return None
        parts = te.name.split(".")
        sym = self._lookup(parts[0], ctx.scope)
        for part in parts[1:]:
            if sym is None:
                break
            target = self._import_scope(sym) if sym.kind == "import" else sym.module_scope
            if target is None:
                sym = None
                break
            nxt = target.members.get(part)
            if nxt is not None and not nxt.exported and not ctx.scope.is_within(target):
                self.diags.error("PRIVATE_SYMBOL", f"frame '{part}' is private to module {target.name}", te.span)
                return None
            sym = nxt
        if sym is None or sym.kind != kind:
            frames = [n for n in self._all_visible_names(ctx)
                      if (s := self._lookup(n, ctx.scope)) is not None and s.kind == kind]
            guess = difflib.get_close_matches(te.name, frames, n=1)
            what = f"is not a {kind}" if sym is not None else "is not defined"
            self.diags.error("FRAME_UNKNOWN" if kind == "frame" else "CLOCK_UNKNOWN", f"'{te.name}' {what}", te.span,
                             help=f"did you mean '{guess[0]}'?" if guess else f"declare it with `{kind} name;`")
            return None
        return sym

    def _user_type_here(self, name: str, ctx: Ctx) -> bool:
        sym = self._lookup(name, ctx.scope)
        return sym is not None and sym.kind in ("record", "enum")

    def _resolve_type_name(self, te: TypeExpr, ctx: Ctx) -> T.Type | None:
        """Look up a record/enum type by (qualified) name. None if no such symbol."""
        parts = te.name.split(".")
        sym = self._lookup(parts[0], ctx.scope)
        if sym is None:
            return None
        for part in parts[1:]:
            target = self._import_scope(sym) if sym.kind == "import" else sym.module_scope
            if sym.kind not in ("module", "import") or target is None:
                if sym.kind == "import":
                    return T.ERROR  # unresolved import, already reported
                self.diags.error("TYPE_UNKNOWN", f"'{sym.name}' is not a module", te.span)
                return T.ERROR
            nxt = target.members.get(part)
            if nxt is None:
                self.diags.error("TYPE_UNKNOWN", f"module {target.name} has no type '{part}'", te.span)
                return T.ERROR
            if not nxt.exported and not ctx.scope.is_within(target):
                self.diags.error(
                    "PRIVATE_SYMBOL", f"type '{part}' is private to module {target.name}", te.span,
                    secondary=[(nxt.node.name_span, "declared here without `export`")],  # type: ignore[attr-defined]
                )
                return T.ERROR
            sym = nxt
        if sym.kind == "record":
            tps = self._tparams(sym)
            fields = self._ensure_record(sym)
            if not tps:
                if te.args:
                    self.diags.error("TYPE_INVALID", f"record {sym.name} takes no type arguments", te.span)
                return T.RecordType(sym, tuple(fields))
            shown = ", ".join(p.name if isinstance(p, T.FrameParam) else p.pname for p in tps)
            if len(te.args) != len(tps) or not all(isinstance(a, TypeExpr) for a in te.args):
                self.diags.error("TYPE_INVALID", f"{sym.name} takes {len(tps)} type argument(s): "
                                 f"{sym.name}<{shown}>", te.span)
                return T.ERROR
            b: dict = {}
            for p, a in zip(tps, te.args):
                if isinstance(p, T.FrameParam):
                    f = self._resolve_frame(a, ctx)  # type: ignore[arg-type]
                    if f is None:
                        return T.ERROR
                    b[p] = f
                    continue
                at = self.resolve_type(a, ctx)  # type: ignore[arg-type]
                if T.is_error(at):
                    return T.ERROR
                msg = generics.bind(p, at, b, unify)
                if msg:
                    self.diags.error("GENERIC_MISMATCH", f"{sym.name}<…>: {msg}", a.span)
                    return T.ERROR
            return generics.subst(T.RecordType(sym, tuple(fields), tuple(tps)), b)
        if sym.kind == "enum":
            return T.EnumType(sym)
        if len(parts) == 1:
            return None  # e.g. a const named like a type; fall through to the unknown-type error
        self.diags.error("TYPE_INVALID", f"'{te.name}' is a {sym.kind}, not a type", te.span)
        return T.ERROR

    def _ensure_record(self, sym: Symbol) -> list[tuple[str, T.Type]]:
        if sym.fields is not None:
            return sym.fields
        node: RecordDecl = sym.node  # type: ignore[assignment]
        if sym.state == "checking":
            self.diags.error(
                "RECORD_RECURSIVE",
                f"record {sym.name} holds itself; a record cannot, even through an Option or a list",
                node.name_span, help="an enum with data may hold itself: enum Chain { link(value: Int, next: Chain), end }",
            )
            return []
        sym.state = "checking"
        assert sym.scope is not None
        ctx = Ctx(sym.scope, sym)
        fields: list[tuple[str, T.Type]] = []
        seen: set[str] = set()
        for f in node.fields:
            if f.name in seen:
                self.diags.error("DUPLICATE_DECLARATION", f"duplicate field '{f.name}' in record {sym.name}", f.span)
                continue
            seen.add(f.name)
            fields.append((f.name, self.resolve_type(f.type_expr, ctx)))
        used: set = set()
        for _, ft in fields:
            used |= generics.mentions(ft)
        for p in self._tparams(sym):
            if p not in used:
                pname = p.name if isinstance(p, T.FrameParam) else p.pname
                self.diags.error("GENERIC_PARAM_UNUSED", f"type parameter '{pname}' of record {sym.name} is not "
                                 "used by any field", node.name_span)
        if sym.fields is None:
            sym.fields = fields
        sym.state = "done"
        return sym.fields

    def _check_enum(self, sym: Symbol) -> None:
        node: EnumDecl = sym.node  # type: ignore[assignment]
        seen: set[str] = set()
        for v in node.variants:
            if v.name in seen:
                self.diags.error("DUPLICATE_DECLARATION", f"duplicate variant '{v.name}' in enum {sym.name}", v.span)
            seen.add(v.name)
        self._enum_fields(sym)
        if any(v.fields for v in node.variants) and not _buildable(T.EnumType(sym), set()):
            self.diags.error(
                "ENUM_NO_BASE", f"every variant of {sym.name} needs a {sym.name} inside it, so no value of it can "
                "ever be built", node.name_span,
                help="give it a variant that does not contain it, such as `empty` or `number(value: Scalar)`")

    def _enum_fields(self, sym: Symbol) -> dict:
        """The fields of each variant, resolved once: variant -> [(field, type)]. The enum's own name may appear in
        them: a variant holds its fields by reference, so an enum can contain itself (a tree of expressions)."""
        if sym.variant_fields is not None:
            return sym.variant_fields
        node: EnumDecl = sym.node  # type: ignore[assignment]
        out: dict = {}
        sym.variant_fields = out  # set first, so a field naming this enum finds it
        assert sym.scope is not None
        ctx = Ctx(sym.scope, sym)
        for v in node.variants:
            fields: list = []
            seen: set[str] = set()
            for f in v.fields:
                if f.name in seen:
                    self.diags.error("DUPLICATE_DECLARATION", f"duplicate field '{f.name}' in variant "
                                     f"{sym.name}.{v.name}", f.span)
                    continue
                seen.add(f.name)
                fields.append((f.name, self.resolve_type(f.type_expr, ctx)))
            out.setdefault(v.name, fields)
        return out

    # -------------------------------------------------------------- declarations

    def _ensure_const(self, sym: Symbol) -> T.Type:
        if sym.state == "done":
            return sym.type or T.ERROR
        if sym.state == "checking":
            cycle = self._stack[self._stack.index(sym):] + [sym]
            node: Const = sym.node  # type: ignore[assignment]
            self.diags.error(
                "CONST_CYCLE",
                "constant initializers form a cycle: " + " → ".join(s.qualified for s in cycle),
                node.name_span,
            )
            sym.type = T.ERROR
            return T.ERROR
        sym.state = "checking"
        self._stack.append(sym)
        node = sym.node  # type: ignore[assignment]
        assert sym.scope is not None
        ctx = Ctx(sym.scope, sym)
        te = node.type_expr
        if te is not None and te.name in PROV_WRAPPERS:
            te = self._provenance_wrapper(sym, te, ctx)
        declared = self.resolve_type(te, ctx) if te else None
        if (isinstance(declared, T.ArrayType) and isinstance(node.value, ArrayLit) and not node.value.items) or (
                isinstance(declared, T.DictType) and type(node.value).__name__ == "MapLit" and not node.value.entries):
            value_t = declared  # an empty list or map takes its types from the declaration
        else:
            value_t = self._not_a_module(self.infer(node.value, ctx), node.value.span)
        result: T.Type = value_t
        if declared is not None and self._wants_file(declared) and not T.is_error(value_t):
            from types import SimpleNamespace

            self._file_arg(SimpleNamespace(value=node.value, span=node.value.span), declared, value_t,
                           f"constant '{sym.name}'", ctx)
            result = declared
        elif declared is not None and not T.is_error(value_t) and not T.is_error(declared):
            result = self._check_declared(declared, value_t, node.value.span, allow_tol_transparent=False)
        elif declared is not None:
            result = declared
        self._stack.pop()
        if sym.state == "checking" or isinstance(node.value, Choose):
            sym.type = result
            sym.state = "done"
        return sym.type or T.ERROR

    def _not_a_module(self, t: T.Type, span) -> T.Type:
        """A constant holding a module: a module is named where its members are used, never held."""
        if isinstance(t, ModuleRef):
            name = t.scope.name
            self.diags.error("MODULE_NOT_A_VALUE", f"'{name}' is a module, not a value: a constant cannot hold it", span,
                             help=f"name its members where they are used: {name}.member")
            return T.ERROR
        if isinstance(t, StdFnRef):
            self.diags.error("MODULE_NOT_A_VALUE", f"'{t.name()}' is an operation, not a value: a constant cannot hold it",
                             span, help=f"call it where it is used: {t.name()}(...)")
            return T.ERROR
        if isinstance(t, FnRef):  # a named function held as a value: fn(A, B) -> R
            return self._fn_value(t, span)
        return t

    def _provenance_wrapper(self, sym: Symbol, te: TypeExpr, ctx: Ctx) -> TypeExpr | None:
        """`const s: Catalog<Torque> = …`: check the value as a Torque, and record that it must rest on catalog
        data (verified after checking, when the dependency graph is complete)."""
        if len(te.args) != 1 or not isinstance(te.args[0], TypeExpr):
            self.diags.error("TYPE_INVALID", f"{te.name} wraps one type, e.g. {te.name}<Torque>", te.span)
            return None
        allowed_named = {"from"} if te.name == "Fitted" else set()
        if set(te.named) - allowed_named:
            self.diags.error("TYPE_INVALID", f"{te.name}<…> takes no named argument "
                             f"{', '.join(sorted(set(te.named) - allowed_named))}", te.span)
            return None
        frm = te.named.get("from")
        if frm is not None and frm not in FITTED_FROM:
            self.diags.error("TYPE_INVALID", f"Fitted<…, from: {frm}>: from is one of {', '.join(FITTED_FROM)}", te.span)
            return None
        self.prov_decls.append((sym, te.name, frm, te.span))
        return te.args[0]  # type: ignore[return-value]

    def _check_provenance_wrappers(self) -> None:
        from . import provenance as pv

        for sym, wrapper, frm, span in self.prov_decls:
            kinds = {s.kind for s in pv.sources_of(self, sym)}
            want = wrapper.lower()
            if wrapper == "Authored":
                ok = not kinds
            elif wrapper == "Fitted":
                ok = any(k == f"fitted:{frm}" if frm else k.startswith("fitted:") for k in kinds)
            else:
                ok = want in kinds
            if ok:
                continue
            what = f"Fitted<…, from: {frm}>" if wrapper == "Fitted" and frm else f"{wrapper}<…>"
            have = pv.summary(pv.sources_of(self, sym)) or "authored values only"
            self.diags.error("PROVENANCE_MISMATCH",
                             f"{sym.qualified} is declared {what} but rests on {have}", span,
                             help=None if wrapper == "Authored" else
                             f"mark the data where it is written, e.g. {PROVENANCE_MARKERS.get(want, ('', '', ''))[2] or 'fitted(…)'}")

    def _fn_value(self, value_t: T.Type, span: Span) -> T.Type:
        """The type of a named function used as a value, fn(A, B) -> R, or ERROR (reported) when it cannot be one."""
        if not isinstance(value_t, FnRef):
            return value_t
        sym = value_t.sym
        self._ensure_signature(sym)
        why = None
        if self._tparams(sym):
            why = f"{sym.name} is generic; pass a function with definite types"
        elif sym.captures:
            why = f"{sym.name} reads values of the function around it, which a value cannot carry"
        elif getattr(sym.node, "body", 0) is None:
            why = f"{sym.name} is a C function of an @native module"
        if why is not None:
            self.diags.error("FUNCTION_VALUE_UNSUPPORTED", f"{sym.name} cannot be passed as a value: {why}", span,
                             help="wrap the call in a top-level function that takes and returns definite types")
            return T.ERROR
        if sym.ret is None or any(T.is_error(pt) for _, pt, _ in sym.params) or T.is_error(sym.ret):
            return T.ERROR
        return T.FnType(tuple(pt for _, pt, _ in sym.params), sym.ret)

    def _check_declared(self, declared: T.Type, value_t: T.Type, span: Span,
                        allow_tol_transparent: bool) -> T.Type:
        if isinstance(declared, T.FnType):
            got = self._fn_value(value_t, span)
            if T.is_error(got):
                return T.ERROR
            if not same_type(declared, got):
                self.diags.error("TYPE_MISMATCH", f"expected {declared}, found {got}", span)
                return T.ERROR
            return declared
        if isinstance(declared, T.QType) and isinstance(value_t, T.QType):
            problem = T.assignable(value_t, declared)
            if problem:
                self.diags.error(problem[0], problem[1], span)
                return T.ERROR
            if value_t.tol and not declared.tol and not allow_tol_transparent:
                self.diags.error(
                    "TOLERANCE_DROPPED",
                    f"value is {value_t} but the declared type {declared} has no tolerance",
                    span,
                    help=f"declare the type as Toleranced<{declared}> or use nominal(…) explicitly",
                )
                return T.ERROR
            if declared.tol and not value_t.tol:
                self.diags.error(
                    "TYPE_MISMATCH",
                    f"declared {declared} but the value has no tolerance",
                    span,
                    help="write the tolerance, e.g. `220 mm ± 0.1 mm`",
                )
                return T.ERROR
            return T.QType(declared.dim, declared.kind, value_t.tol, declared.integer)
        if isinstance(declared, T.OptionType) and isinstance(value_t, T.OptionType):
            if value_t.elem is None or declared.elem is None:
                return declared if declared.elem is not None else value_t
            elem = self._check_declared(declared.elem, value_t.elem, span, allow_tol_transparent)
            return T.ERROR if T.is_error(elem) else T.OptionType(elem)
        if isinstance(declared, T.ResultType) and isinstance(value_t, T.ResultType):
            parts = []
            for d, v in ((declared.ok, value_t.ok), (declared.err, value_t.err)):
                if d is None or v is None:
                    parts.append(d if d is not None else v)
                    continue
                c = self._check_declared(d, v, span, allow_tol_transparent)
                if T.is_error(c):
                    return T.ERROR
                parts.append(c)
            return T.ResultType(parts[0], parts[1])
        if (isinstance(declared, T.OpaqueType) and isinstance(value_t, T.OpaqueType) and declared.kind == value_t.kind
                and not declared.detail):
            return declared  # a declared opaque type (e.g. `Branch`) accepts any value of that kind
        if isinstance(declared, T.JointType) and isinstance(value_t, T.JointType):
            return declared if not declared.joint else value_t  # a declared `Joint` accepts any joint
        if isinstance(declared, T.SignalType) and isinstance(value_t, T.SignalType):
            if (declared.rate is None) != (value_t.rate is None):
                self.diags.error("TYPE_MISMATCH", f"expected {declared}, found {value_t}", span,
                                 help="convert explicitly: sig.sample(event, rate: …) or sig.events(signal)")
                return T.ERROR
            if declared.rate is not None and abs(declared.rate - value_t.rate) > 1e-9 * declared.rate:  # type: ignore[operator]
                self.diags.error("SIGNAL_RATE_MISMATCH", f"a {value_t.rate:g} Hz signal cannot be connected to a "
                                 f"{declared.rate:g} Hz input", span,
                                 help=f'resample it explicitly: sig.resample(s, to: {declared.rate:g} Hz, policy: '
                                      '"hold_last" | "linear" | "decimate")')
                return T.ERROR
            if T.is_error(self._check_declared(declared.elem, value_t.elem, span, allow_tol_transparent)):
                return T.ERROR
            return declared
        if isinstance(declared, T.MeasurementType) and isinstance(value_t, T.MeasurementType):
            if T.is_error(self._check_declared(declared.elem, value_t.elem, span, allow_tol_transparent)):
                return T.ERROR
            if declared.clock is not None and value_t.clock is not None and declared.clock is not value_t.clock:
                self.diags.error("CLOCK_MISMATCH", f"expected a measurement on '{declared.clock.name}', found one on "  # type: ignore[attr-defined]
                                 f"'{value_t.clock.name}'", span)  # type: ignore[attr-defined]
                return T.ERROR
            return value_t
        if isinstance(declared, T.RecordType) and isinstance(value_t, T.RecordType):
            if declared.decl is not value_t.decl:
                if not self._version_mismatch(declared, value_t, span):
                    self.diags.error("TYPE_MISMATCH", f"expected {declared}, found {value_t}", span)
                return T.ERROR
            if declared.targs:  # a generic record: Pair<Length> is not Pair<Time>
                for (_, df), (_, vf) in zip(declared.fields, value_t.fields):
                    if T.is_error(df) or T.is_error(vf):
                        continue
                    if T.is_error(self._check_declared(df, vf, span, allow_tol_transparent=True)):
                        return T.ERROR
            return value_t  # same declaration; fields were checked at construction
        if isinstance(declared, T.DictType) and isinstance(value_t, T.DictType):
            for d, v in ((declared.key, value_t.key), (declared.value, value_t.value)):
                if T.is_error(d) or T.is_error(v):
                    continue
                if isinstance(d, T.QType) != isinstance(v, T.QType) or (
                        not isinstance(d, T.QType) and unify(d, v) is None):
                    self.diags.error("TYPE_MISMATCH", f"expected {declared}, found {value_t}", span)
                    return T.ERROR
                if isinstance(d, T.QType) and T.is_error(self._check_declared(d, v, span, allow_tol_transparent)):
                    return T.ERROR
            return declared
        if isinstance(declared, T.ArrayType) and isinstance(value_t, T.JointVectorType) and value_t.plain:
            value_t = T.ArrayType(T.ANGLE)  # joint angles can be used as a plain list of angles
        if isinstance(declared, T.ArrayType) and isinstance(value_t, T.ArrayType):
            if T.is_error(declared.elem) or T.is_error(value_t.elem):
                return declared
            elem = self._check_declared(declared.elem, value_t.elem, span, allow_tol_transparent)
            return T.ERROR if T.is_error(elem) else T.ArrayType(elem)
        if not same_type(declared, value_t):
            if not self._version_mismatch(declared, value_t, span):
                self.diags.error("TYPE_MISMATCH", f"expected {declared}, found {value_t}", span)
            return T.ERROR
        return declared

    def _package_of(self, sym: Symbol):
        scope = sym.scope
        while scope is not None and scope.parent is not None:
            scope = scope.parent
        unit = getattr(scope, "unit", None)
        return unit.package if unit is not None else None  # type: ignore[union-attr]

    def _version_mismatch(self, declared: T.Type, value_t: T.Type, span: Span) -> bool:
        """L14: the same record/enum from two copies of one package (e.g. two versions) are different
        nominal types. Say so, and point at the explicit fix: a compatibility adapter."""
        kinds = (T.RecordType, T.EnumType)
        if not (isinstance(declared, kinds) and isinstance(value_t, kinds)):
            return False
        a, b = declared.decl, value_t.decl  # type: ignore[union-attr]
        pa, pb = self._package_of(a), self._package_of(b)  # type: ignore[arg-type]
        if a.name != b.name or pa is None or pb is None or pa is pb or pa.name != pb.name:  # type: ignore[attr-defined]
            return False
        self.diags.error(
            "PACKAGE_TYPE_INCOMPATIBLE",
            f"expected {a.name} from {pa.name} {pa.version}, found {b.name} from {pb.name} {pb.version}: "  # type: ignore[attr-defined]
            "these are different types",
            span, notes=["types from two copies of a package are never merged automatically (spec 12.7)"],
            help=f"declare a compatibility adapter: a function that builds one {a.name} from the other "  # type: ignore[attr-defined]
                 f"field by field")
        return True

    def _ensure_signature(self, sym: Symbol) -> None:
        if sym.ret is not None:
            return
        node: Fn = sym.node  # type: ignore[assignment]
        assert sym.scope is not None
        ctx = Ctx(sym.scope, sym)
        seen: set[str] = set()
        for p in node.params:
            if p.name in seen:
                self.diags.error("DUPLICATE_DECLARATION", f"duplicate parameter '{p.name}'", p.span)
            seen.add(p.name)
            pt = self.resolve_type(p.type_expr, ctx)
            empty = (isinstance(pt, T.ArrayType) and isinstance(p.default, ArrayLit) and not p.default.items) or (
                isinstance(pt, T.DictType) and type(p.default).__name__ == "MapLit" and not p.default.entries)
            if p.default is not None and not T.is_error(pt) and not empty:  # an empty default takes the parameter's type
                dt = self.infer(p.default, ctx)
                if not T.is_error(dt):
                    self._check_declared(pt, dt, p.default.span, allow_tol_transparent=False)
            sym.params.append((p.name, pt, p.default))
        sym.ret = self.resolve_type(node.ret, ctx)
        used: set = set()
        for _, pt, _ in sym.params:
            used |= generics.mentions(pt)
        broken = any(T.is_error(pt) for _, pt, _ in sym.params)  # already reported; don't pile on
        for tp in ([] if broken else self._tparams(sym)):
            if tp not in used:
                pname = tp.name if isinstance(tp, T.FrameParam) else tp.pname
                self.diags.error("GENERIC_PARAM_UNUSED", f"type parameter '{pname}' of {sym.name} does not appear "
                                 "in any parameter, so a call could not tell what it is", node.name_span,
                                 help=f"use {pname} in a parameter's type, or remove it")

    # -------------------------------------------------------------- interfaces (spec 13.4)

    def _interface_ops(self, scope: ModuleScope) -> list:
        """Required operations of an @interface module: its own bodyless functions plus those of every
        enclosing @interface (a nested interface is an optional capability that extends its parent)."""
        out = []
        s: ModuleScope | None = scope
        while s is not None and "interface" in s.annotations:
            out = [m for m in s.members.values() if m.kind == "fn" and m.node.body is None] + out  # type: ignore[attr-defined]
            s = s.parent
        return out

    def _check_implements(self, scope: ModuleScope) -> None:
        arg = next((x for a in scope.node.annotations if a.name in ("library", "component", "backend")
                    for x in a.args if x.name == "implements"), None)
        if arg is None:
            return
        ctx = Ctx(scope.parent or scope, None)
        items = arg.value.items if isinstance(arg.value, ArrayLit) else [arg.value]
        for item in items:
            t = self.infer(item, ctx)
            if T.is_error(t):
                continue
            if not (isinstance(t, ModuleRef) and "interface" in t.scope.annotations):
                self.diags.error("INTERFACE_NOT_AN_INTERFACE", f"implements: expects @interface modules, found {t}",
                                 item.span, help="name a module declared with @interface")
                continue
            iface = t.scope
            for op in self._interface_ops(iface):
                self._ensure_signature(op)
                got = scope.members.get(op.name)
                where = f"module {scope.name} implements {iface.name}"
                want = self._signature_text(op)
                if got is None or got.kind != "fn" or not got.exported:
                    notes = [f"required: {want}"]
                    if got is not None and got.kind == "fn":
                        notes.append(f"{op.name} exists but is not exported")
                    self.diags.error("INTERFACE_MEMBER_MISSING", f"{where}, but does not provide {op.name}",
                                     item.span, notes=notes,
                                     help=f"add: export {want} = ...;")
                    continue
                self._ensure_signature(got)
                problem = self._signature_mismatch(op, got)
                if problem:
                    self.diags.error("INTERFACE_SIGNATURE_MISMATCH", f"{where}, but {op.name} {problem}",
                                     got.node.name_span,  # type: ignore[attr-defined]
                                     notes=[f"required: {want}", f"found:    {self._signature_text(got)}"])

    @staticmethod
    def _signature_text(sym: Symbol) -> str:
        ps = ", ".join(f"{n}: {t}" for n, t, _ in sym.params)
        return f"fn {sym.name}({ps}) -> {sym.ret}"

    @staticmethod
    def _signature_mismatch(want: Symbol, got: Symbol) -> str | None:
        def same(a, b) -> bool:
            return a == b or str(a) == str(b) and (bool(generics.mentions(a)) or bool(generics.mentions(b)))

        if len(want.params) != len(got.params):
            return f"takes {len(got.params)} parameter(s) instead of {len(want.params)}"
        for (wn, wt, _), (gn, gt, _) in zip(want.params, got.params):
            if wn != gn:
                return f"names a parameter '{gn}' where the interface says '{wn}' (names are part of a call)"
            if not same(wt, gt):
                return f"takes {gn}: {gt} instead of {wt}"
        if not same(want.ret, got.ret):
            return f"returns {got.ret} instead of {want.ret}"
        return None

    def _check_fn_body(self, sym: Symbol) -> None:
        if sym.state == "done":
            return
        sym.state = "done"
        node: Fn = sym.node  # type: ignore[assignment]
        assert sym.scope is not None and sym.ret is not None
        if node.body is None:
            if "native" in sym.scope.annotations:
                self._check_native_signature(sym, node)
            elif "interface" not in sym.scope.annotations:
                self.diags.error("FUNCTION_BODY_MISSING", f"function {sym.name} has no body", node.name_span,
                                 help="write '= expression;' or a block; only an @interface module declares "
                                      "operations without a body, and an @native module C functions")
            return
        params = {name: t for name, t, _ in sym.params}
        if not isinstance(node.body, Block):
            ctx = Ctx(sym.scope, sym, dict(params), user_fn=True, local_fns=dict(sym.local_fns or {}))
            self._expect(node.body, sym.ret)
            body_t = self.infer(node.body, ctx)
            if not T.is_error(body_t) and not T.is_error(sym.ret):
                self._check_declared(sym.ret, body_t, node.body.span, allow_tol_transparent=True)
                self._note_part_body(sym, body_t)
            return
        # A `var` may start without a tolerance and later be assigned a toleranced value. Settle which
        # vars can carry a tolerance with silent passes first, so the real pass reports correctly.
        var_tol: set[str] = set()
        real_diags = self.diags
        for _ in range(4):
            self.diags = DiagnosticBag()
            before = set(var_tol)
            self._check_stmts(node.body.stmts, Ctx(sym.scope, sym, dict(params), user_fn=True,
                                                   local_fns=dict(sym.local_fns or {})), set(), var_tol)
            if var_tol == before:
                break
        self.diags = real_diags
        ctx = Ctx(sym.scope, sym, dict(params), user_fn=True, local_fns=dict(sym.local_fns or {}))
        mutable: set[str] = set()
        self._check_stmts(node.body.stmts, ctx, mutable, var_tol, keep=True)
        if node.body.result is not None:
            stmts = node.body.stmts
            if stmts and not falls_through(stmts) and falls_through(stmts[:-1]):  # else reported with the statements
                self.diags.error("STATEMENT_UNREACHABLE", "this statement never runs: the code before it always "
                                 "returns, breaks or continues", node.body.result.span,
                                 help="remove it, or move it before the return, break or continue")
            self._check_returned(node.body.result, ctx)
        elif falls_through(node.body.stmts):
            end = node.body.span
            self.diags.error("RETURN_MISSING", f"{sym.name} can reach its end without returning a value",
                             Span(end.source, end.end - 1, end.end), notes=[f"{sym.name} returns {sym.ret}"],
                             help="end the body with `return ...;`, or give the last `if` an `else` that returns")
        for inner in sym.lifted:  # the functions declared in this body, each checked once it is complete
            self._check_fn_body(inner)

    def _check_returned(self, value: Expr, ctx: Ctx) -> None:
        """A value the function returns, at its end or earlier: it must be of the declared result type."""
        sym = ctx.owner
        assert sym is not None and sym.ret is not None
        self._expect(value, sym.ret)
        body_t = self.infer(value, ctx)
        if not T.is_error(body_t) and not T.is_error(sym.ret):
            self._check_declared(sym.ret, body_t, value.span, allow_tol_transparent=True)
            self._note_part_body(sym, body_t)

    def _local_fn(self, node: Fn, ctx: Ctx, mutable: set[str]) -> None:
        """`fn name(...) -> T { ... }` inside a function body. It is lifted to the module as its own function: the
        enclosing function's parameters and constants that it reads become extra parameters, passed by every call
        (the call is written without them), so each backend sees an ordinary function. It may read constants
        only: a `var` changes, and the value it would see is not clear from the code."""
        sym = self.local_fn_syms.get(id(node))
        if sym is None:
            assert ctx.owner is not None
            sym = Symbol("fn", node.name, node, False, ctx.scope, f"{ctx.owner.qualified}.{node.name}")
            self.local_fn_syms[id(node)] = sym
            read = _names_in(node)
            own = {p.name for p in node.params}
            caps = [n for n in ctx.locals if n in read and n not in own]
            for other in ctx.local_fns.values():  # an earlier local function it calls needs that one's values too
                if other.name in read:
                    caps += [c for c in other.captures if c not in caps and c not in own]
            sym.captures = caps
            sym.generic = bool(node.tparams)
            node.tparams = []
            self.symbols.append(sym)
            ctx.owner.lifted.append(sym)
        # The body is checked in several passes, and only the last one reports: so the signature is worked out on
        # every pass (the same each time), its problems reported with the statements around it.
        if sym.generic:
            self.diags.error("LOCAL_FN_GENERIC", f"{node.name} is declared inside a function, so it cannot be "
                             "generic", node.name_span, help="declare it at module level, beside the function")
        sym.params, sym.ret = [], None
        if sym.generic:  # its type parameters are not known here: leave its types unknown, reported once above
            sym.params, sym.ret = [(p.name, T.ERROR, p.default) for p in node.params], T.ERROR
        else:
            self._ensure_signature(sym)
        sym.params += [(c, ctx.locals.get(c, T.ERROR), None) for c in sym.captures]
        if node.name in ctx.locals or node.name in ctx.local_fns and ctx.local_fns[node.name] is not sym:
            self.diags.error("DUPLICATE_DECLARATION", f"'{node.name}' is already defined in this function",
                             node.name_span, help="pick a different name; local names cannot be reused or shadowed")
        for c in sym.captures:
            if c in mutable:
                self.diags.error("LOCAL_FN_CAPTURES_VAR", f"{node.name} reads '{c}', a var of the enclosing "
                                 "function; a function inside a function reads only its parameters and constants",
                                 node.name_span, help=f"pass it in: add a parameter to {node.name}, or copy it "
                                 f"into a constant first: const {c}_now = {c};")
        ctx.local_fns[node.name] = sym
        sym.local_fns = dict(ctx.local_fns)  # the local functions declared before it, and itself

    @staticmethod
    def _note_part_body(sym: Symbol, body_t: T.Type) -> None:
        """A function declared `-> Part` returns the part its body makes: its callers see the features the body
        names (a link with its two bores), as they would if the body were written out at the call."""
        if isinstance(sym.ret, T.PartType) and not sym.ret.features and isinstance(body_t, T.PartType):
            sym.part_body = body_t

    def _check_stmts(self, stmts: list, ctx: Ctx, mutable: set[str], var_tol: set[str], keep: bool = False) -> None:
        """Check statements in order. Names declared here go out of scope at the end unless `keep`
        (the function's top-level block, whose names the final `return` can use)."""
        declared: list[str] = []
        declared_fns: list[str] = []
        ended = None  # the statement after which nothing in this list runs
        for st in stmts:
            if ended is not None and ended is not stmts:
                self.diags.error("STATEMENT_UNREACHABLE", "this statement never runs: the code before it always "
                                 "returns, breaks or continues", st.span,
                                 help="remove it, or move it before the return, break or continue")
                ended = stmts  # reported once per block
            elif ended is None and not falls_through([st]):
                ended = st
            if isinstance(st, Fn):
                self._local_fn(st, ctx, mutable)
                declared_fns.append(st.name)
            elif isinstance(st, LocalConst):
                empty = st.type_expr is not None and (
                    (isinstance(st.value, ArrayLit) and not st.value.items)
                    or (type(st.value).__name__ == "MapLit" and not st.value.entries))
                t = self.resolve_type(st.type_expr, ctx) if empty else self._not_a_module(self.infer(st.value, ctx), st.value.span)
                if st.type_expr is not None and not empty:
                    dt = self.resolve_type(st.type_expr, ctx)
                    if not T.is_error(dt) and not T.is_error(t):
                        t = self._check_declared(dt, t, st.value.span, allow_tol_transparent=st.mutable)
                if st.name in ctx.locals:
                    self.diags.error("DUPLICATE_DECLARATION", f"'{st.name}' is already defined in this function",
                                     st.span, help="pick a different name; local names cannot be reused or shadowed")
                if st.mutable and isinstance(t, T.QType) and st.name in var_tol:
                    t = t.with_tol(True)
                ctx.locals[st.name] = t
                self.local_types[id(st)] = t  # the IR uses it to type a bare `none`/ok/err initializer
                declared.append(st.name)
                if st.mutable:
                    mutable.add(st.name)
            elif isinstance(st, Assign):
                self._expect(st.value, ctx.locals.get(st.name))
                vt = self.infer(st.value, ctx)
                if st.name not in ctx.locals:
                    outer = self._lookup(st.name, ctx.scope)
                    if outer is not None:
                        self.diags.error("ASSIGN_TO_CONST", f"'{st.name}' is a module constant and cannot be changed",
                                         st.name_span, help="copy it into a local: var x = " + st.name + ";")
                    else:
                        self.diags.error("NAME_UNDEFINED", f"'{st.name}' is not defined", st.name_span,
                                         help=f"declare it first: var {st.name} = ...;")
                    continue
                if st.name not in mutable:
                    self.diags.error("ASSIGN_TO_CONST", f"'{st.name}' was declared with const (or is a parameter) "
                                     "and cannot be changed", st.name_span,
                                     help=f"declare it with var instead: var {st.name} = ...;")
                    continue
                target = ctx.locals[st.name]
                if T.is_error(vt) or T.is_error(target):
                    continue
                if isinstance(vt, T.QType) and vt.tol:
                    var_tol.add(st.name)
                self._check_declared(target, vt, st.value.span, allow_tol_transparent=True)
            elif isinstance(st, ForStmt):
                if st.items is not None:
                    it = self.infer(st.items, ctx)
                    if isinstance(it, T.JointVectorType) and it.plain:
                        it = T.ArrayType(T.ANGLE)
                    if isinstance(it, T.ArrayType):
                        loop_t: T.Type = it.elem
                    else:
                        if not T.is_error(it):
                            self.diags.error("TYPE_MISMATCH", f"`for … in` needs a list or a range a..b, found {it}",
                                             st.items.span)
                        loop_t = T.ERROR
                else:
                    loop_t = T.INT
                    for bound in (st.low, st.high):
                        bt = self.infer(bound, ctx)  # type: ignore[arg-type]
                        if not T.is_error(bt) and not T.is_int(bt):
                            self.diags.error("LOOP_BOUND_INVALID", f"loop bounds must be Int, found {bt}",
                                             bound.span,  # type: ignore[union-attr]
                                             help="write a whole number such as 0..10, or convert with round(x), "
                                                  "floor(x) or ceil(x)")
                if st.var in ctx.locals:
                    self.diags.error("DUPLICATE_DECLARATION", f"'{st.var}' is already defined in this function",
                                     st.var_span)
                ctx.locals[st.var] = loop_t
                ctx.loops += 1
                self._check_stmts(st.body, ctx, mutable, var_tol)
                ctx.loops -= 1
                ctx.locals.pop(st.var, None)
            elif isinstance(st, WhileStmt):
                ct = self.infer(st.cond, ctx)
                if not T.is_error(ct) and not isinstance(ct, T.BoolType):
                    self.diags.error("TYPE_MISMATCH", f"a `while` condition must be Bool, found {ct}", st.cond.span)
                ctx.loops += 1
                self._check_stmts(st.body, ctx, mutable, var_tol)
                ctx.loops -= 1
            elif isinstance(st, ReturnStmt):
                self._check_returned(st.value, ctx)
            elif isinstance(st, (BreakStmt, ContinueStmt)):
                if ctx.loops == 0:
                    word = "break" if isinstance(st, BreakStmt) else "continue"
                    self.diags.error("LOOP_CONTROL_OUTSIDE_LOOP", f"`{word}` is only meaningful inside a loop",
                                     st.span, help="use it inside `for` or `while`; to leave the function, return")
            elif type(st).__name__ == "Require":
                ct = self.infer(st.cond, ctx)
                if not T.is_error(ct) and not isinstance(ct, T.BoolType):
                    self.diags.error("TYPE_MISMATCH", f"require's condition must be Bool, found {ct}", st.cond.span)
                wt = self.infer(st.why, ctx)
                if not T.is_error(wt) and not isinstance(wt, T.TextType):
                    self.diags.error("TYPE_MISMATCH", f"require's reason must be Text, found {wt}", st.why.span)
                if st.code is not None:
                    from .diagnostic_codes import CODES
                    if st.code not in CODES:
                        self.diags.error("UNKNOWN_DIAGNOSTIC_CODE", f"'{st.code}' is not a diagnostic code",
                                         st.code_span, help="leave code: out to report REQUIREMENT_FAILED")
            elif type(st).__name__ == "CallStmt":
                ct = self.infer(st.call, ctx)
                if isinstance(ct, T.ResultType):
                    self.diags.error("RESULT_UNUSED", f"this call gives a {ct}, and dropping it would hide a "
                                     "failure", st.span, help="match it: match io.write_text(p, s) { ok(_) => ..., "
                                     "err(why) => ... }, or keep it: const written = ...;")
            elif isinstance(st, IfStmt):
                ct = self.infer(st.cond, ctx)
                if not T.is_error(ct) and not isinstance(ct, T.BoolType):
                    self.diags.error("TYPE_MISMATCH", f"an `if` condition must be Bool, found {ct}", st.cond.span)
                self._check_stmts(st.then, ctx, mutable, var_tol)
                if st.otherwise is not None:
                    self._check_stmts(st.otherwise, ctx, mutable, var_tol)
        if not keep:
            for name in declared:
                ctx.locals.pop(name, None)
                mutable.discard(name)
            for name in declared_fns:
                ctx.local_fns.pop(name, None)

    # -------------------------------------------------------------- name lookup

    def _lookup(self, name: str, scope: ModuleScope) -> Symbol | None:
        s: ModuleScope | None = scope
        while s is not None:
            if name in s.members:
                return s.members[name]
            s = s.parent
        return None

    def _use(self, sym: Symbol, node: Expr, ctx: Ctx) -> T.Type:
        self.resolved[id(node)] = sym
        if ctx.owner is not None and sym.kind in ("const", "fn", "record", "enum"):
            self.deps.setdefault(ctx.owner, set()).add(sym)
        if sym.kind == "const":
            return self._ensure_const(sym)
        if sym.kind == "fn":
            if getattr(sym.node, "body", 0) is None and sym.scope is not None \
                    and "interface" in sym.scope.annotations:
                self.diags.error("INTERFACE_OPERATION_CALLED", f"{sym.name} is an operation of interface "
                                 f"{sym.scope.name}, which has no implementation of its own", node.span,
                                 help="call it on a module that implements the interface")
                return T.ERROR
            self._ensure_signature(sym)
            return FnRef(sym)
        if sym.kind == "module":
            assert sym.module_scope is not None
            return ModuleRef(sym.module_scope)
        if sym.kind == "import" and sym.std is not None:
            return StdRef(sym.std)
        if sym.kind == "import":
            scope = self._import_scope(sym)
            if scope is not None:
                return ModuleRef(scope)
            return ImportRef(".".join(sym.node.path))  # type: ignore[attr-defined]
        if sym.kind == "record":
            self._ensure_record(sym)
            return RecordRef(sym)
        if sym.kind == "enum":
            return EnumRef(sym)
        if sym.kind == "frame":
            return FrameRef(sym)
        if sym.kind == "clock":
            return ClockRef(sym)
        return T.ERROR

    def _all_visible_names(self, ctx: Ctx) -> list[str]:
        names = list(ctx.locals) + list(BUILTINS)
        s: ModuleScope | None = ctx.scope
        while s is not None:
            names.extend(s.members)
            s = s.parent
        return names

    # -------------------------------------------------------------- expressions

    def infer(self, e: Expr, ctx: Ctx) -> T.Type:
        method = getattr(self, "_infer_" + type(e).__name__)
        t = method(e, ctx)
        self.node_types[id(e)] = t
        return t

    def _infer_NumberLit(self, e: NumberLit, ctx: Ctx) -> T.Type:
        if e.is_int:
            if not T.INT_MIN <= e.value <= T.INT_MAX:
                self.diags.error("INT_OVERFLOW", f"{e.value} does not fit in an Int (a signed 64-bit integer)", e.span)
                return T.ERROR
            return T.INT
        return T.SCALAR

    def _infer_QuantityLit(self, e: QuantityLit, ctx: Ctx) -> T.Type:
        # A symbol right after a number is always a unit (spec 5.2). If a name with the same
        # spelling is in scope, the reader might expect multiplication, so say which it is.
        sym = e.unit.text
        same_name = self._lookup(sym, ctx.scope)
        # Only a *value* could have been meant as a multiplier; modules, frames and types can't.
        if sym in ctx.locals or (same_name is not None and same_name.kind == "const"):
            number = e.span.text[: e.span.text.rfind(sym)].strip()
            self.diags.warning(
                "UNIT_SHADOWS_NAME",
                f"`{e.span.text}` means {number} {sym} (the unit), not {number} times the name '{sym}'",
                e.span,
                help=f"to multiply by the name, write `{number} * {sym}`",
            )
        big = "M" in sym and [s for s in _SHIFTED if re.search(rf"(?<![A-Za-z]){s}(?![A-Za-z])", sym)]
        if big and _writes_unit(e.span.source.text, _SHIFTED[big[0]][0]):
            small, much = _SHIFTED[big[0]]
            self.diags.warning("UNIT_LETTER_CASE", f"`{e.span.text}` uses {big[0]}, {much}; this file also uses {small}", e.span,
                               help=f"if {small} was meant, write it with a small m")
        k = _near_pi(e.value) if e.unit.kind == units.ANGLE and e.unit.scale == 1.0 else 0
        if k:
            name = {1: "pi/2", 2: "pi", 3: "3*pi/2", 4: "2*pi"}.get(k, f"{k}*pi/2")
            self.diags.warning("ANGLE_NEAR_PI", f"`{e.span.text}` is close to {name} but not equal to it: a rounded pi leaves a limit or a turn slightly off", e.span,
                               help=f"write it exactly: `{k * 90} deg`")
        return T.QType(e.unit.dim, e.unit.kind)

    def _infer_BoolLit(self, e: BoolLit, ctx: Ctx) -> T.Type:
        return T.BOOL

    def _infer_TextLit(self, e: TextLit, ctx: Ctx) -> T.Type:
        return T.TEXT

    def _infer_NoneLit(self, e: NoneLit, ctx: Ctx) -> T.Type:
        return T.OptionType(None)

    def _infer_Name(self, e: Name, ctx: Ctx) -> T.Type:
        if e.ident in ctx.locals:
            return ctx.locals[e.ident]
        if e.ident in ctx.local_fns:
            return self._use(ctx.local_fns[e.ident], e, ctx)
        sym = self._lookup(e.ident, ctx.scope)
        if sym is not None:
            return self._use(sym, e, ctx)
        if e.ident in BUILTINS:
            return BuiltinRef(e.ident)
        if units.is_unit_symbol(e.ident):
            self.diags.error(
                "UNIT_WITHOUT_VALUE",
                f"'{e.ident}' is a unit; a quantity needs a number",
                e.span,
                help=f"write `1 {e.ident}`",
            )
            return T.ERROR
        guess = difflib.get_close_matches(e.ident, self._all_visible_names(ctx), n=1)
        self.diags.error(
            "NAME_UNDEFINED", f"'{e.ident}' is not defined", e.span,
            help=("a power is written with ^: x ^ 3, and sqrt(x) is the square root" if e.ident == "pow"
                  else f"import it first: import {STD_ALIASES[e.ident]} as {e.ident};" if e.ident in STD_ALIASES
                  else f"did you mean '{guess[0]}'?" if guess else None),
        )
        return T.ERROR

    def _infer_Member(self, e: Member, ctx: Ctx) -> T.Type:
        t = self._member_of(e, self.infer(e.obj, ctx), ctx)
        if isinstance(t, VariantRef):
            fields = ", ".join(f"{f.name}: ..." for f in next(
                v for v in t.sym.node.variants if v.name == t.variant).fields)  # type: ignore[attr-defined]
            self.diags.error("ARGUMENT_MISSING", f"{t.sym.name}.{t.variant} carries data: give its fields, "
                             f"{t.sym.name}.{t.variant}({fields})", e.span)
            return T.ERROR
        return t

    def _member_of(self, e: Member, obj_t: T.Type, ctx: Ctx) -> T.Type:
        if T.is_error(obj_t):
            return T.ERROR
        if isinstance(obj_t, ImportRef):
            return T.ERROR  # the import was reported where it is written: what it would have held is not judged
        if isinstance(obj_t, ModuleRef):
            target = obj_t.scope
            sym = target.members.get(e.attr)
            if sym is None:
                guess = difflib.get_close_matches(e.attr, list(target.members), n=1)
                # nothing close: what the module exports, sorted, as std.cad lists its own operations
                names = sorted(n for n, s in target.members.items() if s.exported)
                self.diags.error(
                    "MEMBER_UNDEFINED", f"module {target.name} has no member '{e.attr}'", e.attr_span,
                    help=f"did you mean '{guess[0]}'?" if guess else (f"available: {', '.join(names)}" if names else None),
                )
                return T.ERROR
            if not sym.exported and not ctx.scope.is_within(target):
                decl_span = sym.node.name_span  # type: ignore[attr-defined]
                self.diags.error(
                    "PRIVATE_SYMBOL",
                    f"'{e.attr}' is private to module {target.name}",
                    e.attr_span,
                    secondary=[(decl_span, "declared here without `export`")],
                    help=f"add `export` to the declaration of '{e.attr}'",
                )
                return T.ERROR
            return self._use(sym, e, ctx)
        if isinstance(obj_t, T.RecordType):
            ft = obj_t.field(e.attr)
            rsym = obj_t.decl
            member = (rsym.scope.members.get(f"{rsym.name}.{e.attr}")  # type: ignore[attr-defined]
                      if ft is None and getattr(rsym, "scope", None) is not None else None)
            if member is not None:  # a computed member: read as a field, worked out by its function
                if ctx.owner is not None:
                    self.deps.setdefault(ctx.owner, set()).add(member)
                self._ensure_signature(member)
                self.member_calls[id(e)] = member
                return member.ret  # type: ignore[return-value]
            if ft is None:
                rnode = getattr(rsym, "node", None)
                computed = [m.name for m in getattr(rnode, "members", [])]
                names = [n for n, _ in obj_t.fields] + computed
                guess = difflib.get_close_matches(e.attr, names, n=1)
                self.diags.error(
                    "MEMBER_UNDEFINED", f"record {obj_t.name()} has no field '{e.attr}'", e.attr_span,
                    help=f"did you mean '{guess[0]}'?" if guess else f"fields: {', '.join(names)}",
                )
                return T.ERROR
            return ft
        if isinstance(obj_t, EnumRef):
            enum_node: EnumDecl = obj_t.sym.node  # type: ignore[assignment]
            names = [v.name for v in enum_node.variants]
            if e.attr not in names:
                guess = difflib.get_close_matches(e.attr, names, n=1)
                self.diags.error(
                    "MEMBER_UNDEFINED", f"enum {obj_t.sym.name} has no variant '{e.attr}'", e.attr_span,
                    help=f"did you mean '{guess[0]}'?" if guess else f"variants: {', '.join(names)}",
                )
                return T.ERROR
            if next(v for v in enum_node.variants if v.name == e.attr).fields:
                return VariantRef(obj_t.sym, e.attr)
            self.variants[id(e)] = (obj_t.sym, e.attr)
            return T.EnumType(obj_t.sym)
        if isinstance(obj_t, StdRef):
            sigs = STD_MODULES[obj_t.namespace][1]
            if e.attr in sigs:
                return StdFnRef(obj_t.namespace, e.attr)
            guess = difflib.get_close_matches(e.attr, list(sigs), n=1)
            self.diags.error("MEMBER_UNDEFINED", f"{obj_t.namespace} has no operation '{e.attr}'", e.attr_span,
                             help=f"did you mean '{guess[0]}'?" if guess else f"available: {', '.join(sigs)}")
            return T.ERROR
        if isinstance(obj_t, T.TimestampType):
            if e.attr == "time":
                return T.QType(units.dim(T=1))
            self.diags.error("MEMBER_UNDEFINED", f"a Timestamp has .time (since its clock's zero); no '{e.attr}'",
                             e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.MeasurementType):
            members = {"value": obj_t.elem, "at": T.TimestampType(obj_t.clock), "sensor": T.TEXT,
                       "calibration": T.TEXT, "sigma": T.OptionType(obj_t.elem), "bound": T.OptionType(obj_t.elem)}
            if e.attr in members:
                return members[e.attr]
            self.diags.error("MEMBER_UNDEFINED", f"a Measurement has {', '.join(members)}; no '{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.QuaternionType):
            if e.attr in ("w", "x", "y", "z"):
                return T.SCALAR
            self.diags.error("MEMBER_UNDEFINED", f"a Quaternion has w, x, y and z; no '{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.SpatialType):
            if obj_t.kind == "Wrench":
                members = {"force": T.ArrayType(T.QType(units.dim(M=1, L=1, T=-2))),
                           "moment": T.ArrayType(T.QType(units.dim(M=1, L=2, T=-2), units.TORQUE))}
            else:
                members = {"angular": T.ArrayType(T.QType(units.dim(T=-1), units.ANGULAR_VELOCITY)),
                           "linear": T.ArrayType(T.QType(units.dim(L=1, T=-1)))}
            members["about"] = T.FramedType("Point", obj_t.frame)  # type: ignore[assignment]
            if e.attr in members:
                return members[e.attr]
            self.diags.error("MEMBER_UNDEFINED", f"a {obj_t.kind} has {', '.join(members)}; no '{e.attr}'",
                             e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.JointVectorType):
            if e.attr in obj_t.names:
                return obj_t.member(e.attr)
            guess = difflib.get_close_matches(e.attr, list(obj_t.names), n=1)
            self.diags.error("MEMBER_UNDEFINED", f"this robot has no joint named '{e.attr}'", e.attr_span,
                             help=f"did you mean '{guess[0]}'?" if guess else f"joints: {', '.join(obj_t.names)}")
            return T.ERROR
        if isinstance(obj_t, T.ViewType):
            if e.attr == "features" and obj_t.view == "measured":
                return T.FeaturesType(obj_t.part)
            if e.attr == "error_bound" and obj_t.view == "collision":
                return T.OptionType(T.QType(units.dim(L=1)))
            if e.attr in ("revision", "source_revision", "approximation"):
                return T.TextType()
            have = "features, " if obj_t.view == "measured" else "error_bound, "
            self.diags.error("MEMBER_UNDEFINED", f"a {obj_t.view} view has {have}revision, source_revision and "
                             f"approximation; no '{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.SignalType):
            members = {"rate": T.QType(units.dim(T=-1), units.FREQUENCY), "latency": T.QType(units.dim(T=1)),
                       "max_age": T.OptionType(T.QType(units.dim(T=1)))}
            if e.attr in members:
                return members[e.attr]
            self.diags.error("MEMBER_UNDEFINED", f"a signal has {', '.join(members)}; no '{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.ComponentType):
            views = dict(obj_t.views)
            if e.attr in views:
                return views[e.attr]
            if e.attr == "report":
                return T.TEXT
            from .std_component import VIEWS
            if e.attr in VIEWS:
                self.diags.error("COMPONENT_VIEW_MISSING", f"component {obj_t.component} does not provide a "
                                 f"{e.attr} view", e.attr_span,
                                 notes=[f"it provides: {', '.join(views) or 'no views'}"],
                                 help="add the view to comp.define(...), or use a component that has it")
                return T.ERROR
            self.diags.error("MEMBER_UNDEFINED", f"a component has views ({', '.join(VIEWS)}) and report; no "
                             f"'{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.RunLogType):
            members = T.OPAQUE_MEMBERS["RunLogMembers"]
            if e.attr in members:
                return members[e.attr]
            self.diags.error("MEMBER_UNDEFINED", f"a run log has {', '.join(members)}; no '{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.MarkerPoseType):
            if e.attr == "position":
                return T.FramedType("Point", obj_t.frame)
            if e.attr == "normal":
                return T.FramedType("Direction", obj_t.frame)
            if e.attr == "probability":
                if not obj_t.calibrated:
                    self.diags.error("VISION_SCORE_NOT_PROBABILITY", "this detection's score is not a calibrated "
                                     "probability, so it has no .probability", e.attr_span,
                                     help='use .score, or declare score_meaning: "calibrated probability" when the '
                                          "detector has been calibrated",
                                     notes=["a detection score is not automatically a probability (spec 9.7)"])
                    return T.ERROR
                return T.SCALAR
            members = T.OPAQUE_MEMBERS["MarkerPose"]
            if e.attr in members:
                return members[e.attr]
            self.diags.error("MEMBER_UNDEFINED", f"a marker pose has position, normal, distance, reprojection_error, "
                             f"score and probability; no '{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.SnapshotType):
            members = T.OPAQUE_MEMBERS["BoardSnapshot"]
            if e.attr in members:
                return members[e.attr]
            self.diags.error("MEMBER_UNDEFINED", f"a board snapshot has {', '.join(members)}; no '{e.attr}'",
                             e.attr_span, help="mounting holes are features of cad.board(snapshot)")
            return T.ERROR
        if isinstance(obj_t, T.OpaqueType) and obj_t.kind in T.OPAQUE_MEMBERS:
            members = T.OPAQUE_MEMBERS[obj_t.kind]
            if e.attr in members:
                return members[e.attr]
            self.diags.error("MEMBER_UNDEFINED", f"a {obj_t.kind} has {', '.join(members)}; no '{e.attr}'",
                             e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.LinkType):
            if e.attr == "props":
                return T.MassPropsType()
            if e.attr in ("to_next", "joint_point"):
                if e.attr == "to_next" and not obj_t.has_next:
                    self.diags.error("MEMBER_UNDEFINED", "this link has no next: feature, so no to_next",
                                     e.attr_span, help="give next: part.features.<bore> in mech.link_from")
                    return T.ERROR
                return T.ArrayType(T.QType(units.dim(L=1), None, True))
            self.diags.error("MEMBER_UNDEFINED", f"a link has props, to_next and joint_point; no '{e.attr}'",
                             e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.MassPropsType):
            if e.attr == "mass":
                return T.QType(units.dim(M=1), None, True)
            if e.attr == "com":
                return T.ArrayType(T.QType(units.dim(L=1)))
            if e.attr == "inertia":
                return T.InertiaType()
            self.diags.error("MEMBER_UNDEFINED", f"mass properties have mass, com and inertia; no '{e.attr}'",
                             e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.InertiaType):
            if e.attr in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz"):
                return T.QType(units.dim(M=1, L=2), None, True)
            self.diags.error("MEMBER_UNDEFINED", f"an inertia tensor has ixx, iyy, izz, ixy, ixz, iyz; no '{e.attr}'",
                             e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.InstanceType):
            if e.attr == "features":
                return T.FeaturesType(obj_t.part)
            self.diags.error("MEMBER_UNDEFINED", f"a placed part has no member '{e.attr}' (try .features)",
                             e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.PartType):
            if e.attr == "features":
                return T.FeaturesType(obj_t)
            self.diags.error("MEMBER_UNDEFINED", f"a Part has no member '{e.attr}' (try .features)", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.FeaturesType):
            if e.attr in obj_t.part.features:
                return T.FeatureType(e.attr, obj_t.part.kind_of(e.attr))
            have = sorted(obj_t.part.features)
            guess = difflib.get_close_matches(e.attr, have, n=1)
            self.diags.error(
                "FEATURE_REFERENCE_INVALID",
                f"this part has no feature named '{e.attr}'",
                e.attr_span,
                notes=[f"features of this part: {', '.join(have) or 'none'}",
                       "no replacement face is selected automatically (spec 7.3)"],
                help=f"did you mean '{guess[0]}'?" if guess else None,
            )
            return T.ERROR
        if isinstance(obj_t, T.FeatureType):
            from .std_cad import FEATURE_DIMENSIONS
            have = FEATURE_DIMENSIONS.get(obj_t.kind, FEATURE_DIMENSIONS["bore"])
            if e.attr in have:
                # Feature dimensions may carry tolerances, so treat them as toleranced (conservative).
                return T.QType(units.dim(L=1), None, True)
            what = f"a {obj_t.kind}" if obj_t.kind else "a feature"
            self.diags.error("MEMBER_UNDEFINED", f"{what} has {', '.join(have)}; no '{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.ElecPartType):
            if e.attr == "pins":
                return T.PinsType(obj_t)
            self.diags.error("MEMBER_UNDEFINED", f"an electrical part has no member '{e.attr}' (try .pins)",
                             e.attr_span)
            return T.ERROR
        if isinstance(obj_t, T.PinsType):
            if obj_t.part.pins is None or e.attr in obj_t.part.pins:
                return T.PinType(e.attr)
            have = sorted(obj_t.part.pins)
            guess = difflib.get_close_matches(e.attr, have, n=1)
            self.diags.error("ELEC_PIN_UNKNOWN", f"this part has no pin named '{e.attr}'", e.attr_span,
                             notes=[f"pins: {', '.join(have) or 'none'}"],
                             help=f"did you mean '{guess[0]}'?" if guess else None)
            return T.ERROR
        if isinstance(obj_t, T.FramedType):
            if e.attr in ("x", "y", "z"):
                return T.SCALAR if obj_t.geo == "Direction" else T.QType(units.dim(L=1))
            self.diags.error("MEMBER_UNDEFINED", f"{obj_t} has components x, y, z; no '{e.attr}'", e.attr_span)
            return T.ERROR
        if isinstance(obj_t, (T.TransformType, T.RotationType)):
            kind = "Transform" if isinstance(obj_t, T.TransformType) else "Rotation"
            methods = GEOM_METHODS[kind]
            if e.attr in methods:
                self.diags.error("METHOD_NOT_CALLED", f"'{e.attr}' is a method; call it: .{e.attr}(...)", e.attr_span)
            else:
                self.diags.error("MEMBER_UNDEFINED", f"{obj_t} has no member '{e.attr}' "
                                 f"(methods: {', '.join(methods)})", e.attr_span)
            return T.ERROR
        self.diags.error("TYPE_MISMATCH", f"{obj_t} has no members", e.attr_span)
        return T.ERROR

    def _infer_MapLit(self, e, ctx: Ctx) -> T.Type:
        if not e.entries and id(e) in self.expected:
            return self.expected[id(e)]
        if not e.entries:
            self.diags.error("TYPE_INVALID", "cannot tell the key and value types of an empty map", e.span,
                             help="declare them: const m: Map<Text, Length> = [:];")
            return T.ERROR
        keys = [self.infer(k, ctx) for k, _ in e.entries]
        vals = [self.infer(v, ctx) for _, v in e.entries]
        if any(T.is_error(t) for t in keys + vals):
            return T.ERROR
        key = keys[0]
        for (k, _), t in zip(e.entries[1:], keys[1:]):
            joined = unify(key, t)
            if joined is None:
                self.diags.error("TYPE_MISMATCH", f"map keys must agree: {key} vs {t}", k.span)
                return T.ERROR
            key = joined
        if not _map_key(key):
            self.diags.error("TYPE_INVALID", f"a map's keys are Text, Int or an enum, not {key}", e.entries[0][0].span)
            return T.ERROR
        seen = {}
        for k, _ in e.entries:  # a key written twice: the second would hide the first
            lit = getattr(k, "value", None) if type(k).__name__ in ("TextLit", "NumberLit") else \
                (k.span.text if type(k).__name__ == "Member" else None)
            if lit is not None:
                if lit in seen:
                    self.diags.error("DUPLICATE_DECLARATION", f"key {k.span.text} is given twice in this map", k.span)
                    return T.ERROR
                seen[lit] = k
        value = vals[0]
        for (_, v), t in zip(e.entries[1:], vals[1:]):
            if isinstance(value, T.QType) and isinstance(t, T.QType):
                if t.dim != value.dim:
                    self.diags.error("TYPE_UNIT_MISMATCH", f"map values must agree: {value} vs {t}", v.span)
                    return T.ERROR
                value = T.QType(value.dim, value.kind, value.tol or t.tol, value.integer and t.integer)
                continue
            joined = unify(value, t)
            if joined is None:
                self.diags.error("TYPE_MISMATCH", f"map values must agree: {value} vs {t}", v.span)
                return T.ERROR
            value = joined
        return T.DictType(key, value)

    def _infer_Comprehension(self, e, ctx: Ctx) -> T.Type:
        """[elem for x in xs if cond]: x is each element of xs (or each Int of lo..hi) while elem and cond are
        checked, then goes out of scope."""
        if e.items is not None:
            it = self.infer(e.items, ctx)
            if isinstance(it, T.JointVectorType) and it.plain:
                it = T.ArrayType(T.ANGLE)
            if isinstance(it, T.ArrayType) and it.elem is not None:
                loop_t: T.Type = it.elem
            else:
                if not T.is_error(it):
                    self.diags.error("TYPE_MISMATCH", f"`for … in` needs a list or a range a..b, found {it}",
                                     e.items.span)
                return T.ERROR
        else:
            loop_t = T.INT
            for bound in (e.low, e.high):
                bt = self.infer(bound, ctx)
                if not T.is_error(bt) and not T.is_int(bt):
                    self.diags.error("LOOP_BOUND_INVALID", f"range bounds must be Int, found {bt}", bound.span,
                                     help="write a whole number such as 0..10, or convert with round(x), floor(x) "
                                          "or ceil(x)")
                    return T.ERROR
        if e.var in ctx.locals:
            self.diags.error("DUPLICATE_DECLARATION", f"'{e.var}' is already defined here", e.var_span)
            return T.ERROR
        ctx.locals[e.var] = loop_t
        try:
            if e.cond is not None:
                ct = self.infer(e.cond, ctx)
                if not T.is_error(ct) and not isinstance(ct, T.BoolType):
                    self.diags.error("TYPE_MISMATCH", f"the `if` in a list comprehension needs a Bool, found {ct}",
                                     e.cond.span)
                    return T.ERROR
            et = self.infer(e.elem, ctx)
        finally:
            ctx.locals.pop(e.var, None)
        if T.is_error(et):
            return T.ERROR
        if e.flat:  # [x for row in grid for x in row]: the inner comprehension's lists, joined
            return et
        return T.ArrayType(et)

    def _infer_text_tool(self, fn: str, e: Call, args: list) -> T.Type:
        """code, char, slice, find, starts_with, ends_with, split, join, trim, parse_int and parse_number."""
        takes, gives, usage = TEXT_BUILTINS[fn] if fn in TEXT_BUILTINS else BIT_BUILTINS[fn]
        if any(a.name is not None for a in e.args):
            self.diags.error("ARGUMENT_COUNT", f"{fn}() takes its values without names: {usage}", e.span)
            return T.ERROR
        need = len([k for k in takes if not k.endswith("?")])
        if not need <= len(args) <= len(takes):
            self.diags.error("ARGUMENT_COUNT", f"{fn}() is written {usage}", e.span)
            return T.ERROR
        ok = True
        for a, t, want in zip(e.args, args, takes):
            want = want.rstrip("?")
            if T.is_error(t):
                ok = False
                continue
            fits = {"Text": isinstance(t, T.TextType), "Int": T.is_int(t),
                    "Array<Text>": isinstance(t, T.ArrayType) and (t.elem is None or isinstance(t.elem, T.TextType))}[want]
            if not fits:
                self.diags.error("TYPE_MISMATCH", f"{fn}() takes {want} here, not {t}: {usage}", a.span)
                ok = False
        if not ok:
            return T.ERROR
        return {"Int": T.INT, "Text": T.TEXT, "Bool": T.BOOL, "Array<Text>": T.ArrayType(T.TEXT),
                "Option<Int>": T.OptionType(T.INT), "Option<Scalar>": T.OptionType(T.SCALAR)}[gives]

    def _infer_collection(self, fn: str, e: Call, args: list) -> T.Type:
        """sum, min, max, any, all, first and get over lists (roadmap item 171)."""
        if any(a.name is not None for a in e.args):
            self.diags.error("ARGUMENT_COUNT", f"{fn}() takes its values without names", e.span)
            return T.ERROR
        if any(T.is_error(t) for t in args):
            return T.ERROR
        usage = {"sum": "sum(xs)", "min": "min(xs) or min(a, b, ...)", "max": "max(xs) or max(a, b, ...)",
                 "any": "any(flags)", "all": "all(flags)", "first": "first(xs)",
                 "get": "get(xs, i) or get(map, key)", "has": "has(map, key)", "keys": "keys(map)",
                 "values": "values(map)", "put": "put(map, key, value)", "remove": "remove(map, key)"}[fn]
        want = {"get": 2, "has": 2, "remove": 2, "put": 3}.get(fn, 1)
        if fn in ("put", "remove"):  # a new map with the entry set or gone; the old map is unchanged
            if len(args) != want:
                self.diags.error("ARGUMENT_COUNT", f"{fn}() is written {usage}", e.span)
                return T.ERROR
            m = args[0]
            if not isinstance(m, T.DictType):
                self.diags.error("TYPE_MISMATCH", f"{fn}() takes a map, not {m}", e.args[0].span, help=f"write {usage}")
                return T.ERROR
            kt, at = m.key, args[1]
            if (not T.is_int(at)) if isinstance(kt, T.QType) else unify(kt, at) is None:
                self.diags.error("TYPE_MISMATCH", f"{fn}(): this map's keys are {kt}, not {at}", e.args[1].span)
                return T.ERROR
            if fn == "put" and T.is_error(self._check_declared(m.value, args[2], e.args[2].span,
                                                               allow_tol_transparent=True)):
                return T.ERROR
            return m
        if len(args) != want and not (fn in ("min", "max") and len(args) >= 2):
            self.diags.error("ARGUMENT_COUNT", f"{fn}() is written {usage}", e.span)
            return T.ERROR
        if fn in ("min", "max") and len(args) >= 2:
            first = args[0]
            for a, t in zip(e.args[1:], args[1:]):
                if not (isinstance(first, T.QType) and isinstance(t, T.QType)):
                    self.diags.error("TYPE_MISMATCH", f"{fn}() compares numbers or quantities, not {t}", a.span)
                    return T.ERROR
                if t.dim != first.dim:
                    self.diags.error("TYPE_UNIT_MISMATCH", f"{fn}() compares like with like: {first} vs {t}", a.span)
                    return T.ERROR
            tol = next((a for a, t in zip(e.args, args) if getattr(t, "tol", False)), None)
            if tol is not None:  # item 179c-7: the evaluator would pick by nominal and drop the band
                self.diags.error("TOLERANCE_DROPPED", f"{fn}() of a toleranced value has no single answer", tol.span, help=f"say which end of each tolerance counts: {fn}(upper(x), ...) or {fn}(lower(x), ...)")
                return T.ERROR
            return T.QType(first.dim, first.kind, False, all(T.is_int(t) for t in args))
        xs = args[0]
        if fn in ("get", "has", "keys", "values") and isinstance(xs, T.DictType):
            if fn in ("get", "has"):
                problem = None
                kt, at = xs.key, args[1]
                if isinstance(kt, T.QType):
                    problem = None if T.is_int(at) else f"this map's keys are Int, not {at}"
                elif unify(kt, at) is None:
                    problem = f"this map's keys are {kt}, not {at}"
                if problem:
                    self.diags.error("TYPE_MISMATCH", f"{fn}(): {problem}", e.args[1].span)
                    return T.ERROR
                return T.OptionType(xs.value) if fn == "get" else T.BOOL
            return T.ArrayType(xs.key if fn == "keys" else xs.value)
        if fn in ("has", "keys", "values"):
            self.diags.error("TYPE_MISMATCH", f"{fn}() takes a map, not {xs}", e.args[0].span, help=f"write {usage}")
            return T.ERROR
        if not isinstance(xs, T.ArrayType):
            self.diags.error("TYPE_MISMATCH", f"{fn}() takes a list, not {xs}", e.args[0].span,
                             help=f"write {usage}")
            return T.ERROR
        el = xs.elem
        if fn in ("first", "get"):
            if fn == "get" and not T.is_int(args[1]):
                self.diags.error("TYPE_MISMATCH", f"get()'s index is an Int, found {args[1]}", e.args[1].span)
                return T.ERROR
            return T.OptionType(el)
        if fn in ("any", "all"):
            if el is not None and not isinstance(el, T.BoolType):
                self.diags.error("TYPE_MISMATCH", f"{fn}() takes a list of Bool, not of {el}", e.args[0].span,
                                 help=f"write a condition for each element: {fn}([x > 0 for x in xs])")
                return T.ERROR
            return T.BOOL
        if el is not None and not isinstance(el, T.QType):
            self.diags.error("TYPE_MISMATCH", f"{fn}() takes a list of numbers or quantities, not of {el}",
                             e.args[0].span)
            return T.ERROR
        if fn in ("min", "max") and getattr(el, "tol", False):
            self.diags.error("TOLERANCE_DROPPED", f"{fn}() of a toleranced value has no single answer", e.args[0].span, help=f"say which end of each tolerance counts: {fn}(upper(x), ...) or {fn}(lower(x), ...)")
            return T.ERROR
        return el if el is not None else T.SCALAR

    def _infer_ArrayLit(self, e: ArrayLit, ctx: Ctx) -> T.Type:
        if not e.items and id(e) in self.expected:
            return self.expected[id(e)]
        if not e.items:
            self.diags.error("TYPE_INVALID", "cannot infer the element type of an empty array", e.span)
            return T.ERROR
        types = [self.infer(i, ctx) for i in e.items]
        if any(T.is_error(t) for t in types):
            return T.ERROR
        first = types[0]
        for item, t in zip(e.items[1:], types[1:]):
            if isinstance(first, T.QType) and isinstance(t, T.QType):
                if t.dim != first.dim:
                    self.diags.error(
                        "TYPE_UNIT_MISMATCH", f"array elements must agree: {first} vs {t}", item.span
                    )
                    return T.ERROR
                # [0 deg, 30, -60 deg]: a bare number among angles (or any kinds that cannot be added) is the
                # same mistake as 30 deg + 30, not an angle in radians
                kind, err = T.kind_merge(first, t)
                if err:
                    self.diags.error("TYPE_KIND_MISMATCH", f"array elements must agree: {err}", item.span,
                                     help="give every element its unit, e.g. 30 deg")
                    return T.ERROR
                first = T.QType(first.dim, kind, first.tol, first.integer and t.integer)
            else:
                joined = unify(first, t)
                if joined is None:
                    self.diags.error("TYPE_MISMATCH", f"array elements must agree: {first} vs {t}", item.span)
                    return T.ERROR
                first = joined
        if isinstance(first, T.QType):
            first = T.QType(first.dim, first.kind, any(getattr(t, "tol", False) for t in types),
                            all(T.is_int(t) for t in types))
        return T.ArrayType(first)

    def _infer_Index(self, e: Index, ctx: Ctx) -> T.Type:
        obj_t = self.infer(e.obj, ctx)
        idx_t = self.infer(e.index, ctx)
        if T.is_error(obj_t) or T.is_error(idx_t):
            return T.ERROR
        if isinstance(obj_t, T.JointVectorType) and obj_t.plain:
            obj_t = T.ArrayType(T.ANGLE)
        if isinstance(obj_t, T.JointVectorType):
            self.diags.error("TYPE_MISMATCH", f"{obj_t} mixes joint kinds, so it has no single element type",
                             e.obj.span, help=f"name the joint instead, e.g. .{obj_t.names[0]}")
            return T.ERROR
        if not isinstance(obj_t, (T.ArrayType, T.TextType)):
            self.diags.error("TYPE_MISMATCH", f"cannot index {obj_t}", e.obj.span)
            return T.ERROR
        if not T.is_int(idx_t):
            self.diags.error("TYPE_MISMATCH", f"a list index must be an Int, found {idx_t}", e.index.span,
                             help="indexes are whole numbers from 0; convert with round(x), floor(x) or ceil(x)")
            return T.ERROR
        if isinstance(obj_t, T.TextType):
            return T.TEXT  # t[i]: the character at i, as a one-character text
        return obj_t.elem

    def _infer_Unary(self, e: Unary, ctx: Ctx) -> T.Type:
        if e.op == "-" and isinstance(e.operand, NumberLit) and e.operand.is_int and e.operand.value == T.INT_MAX + 1:
            self.node_types[id(e.operand)] = T.INT  # -9223372036854775808: Int's least value, written down
            return T.INT
        t = self.infer(e.operand, ctx)
        if T.is_error(t):
            return T.ERROR
        if e.op == "-":
            if isinstance(t, T.QType) and t.kind == units.TEMPERATURE and isinstance(e.operand, QuantityLit):
                return t  # -20 degC is a temperature written down, not a temperature negated
            if isinstance(t, T.QType) and t.kind == units.TEMPERATURE:
                self.diags.error("TYPE_KIND_MISMATCH", "an absolute temperature cannot be negated", e.span,
                                 help=TEMPERATURE_HELP)
                return T.ERROR
            if isinstance(t, T.QType) and t.kind in units.DIRECTIONS:  # -x: the same value measured the other way
                return T.QType(t.dim, units.DIRECTIONS[t.kind], t.tol, t.integer)
            if isinstance(t, T.QType) or (isinstance(t, T.FramedType) and t.geo in ("Vector", "Direction")):
                return t
            if isinstance(t, T.TypeParam) and t.bound == "quantity":
                return t
            self.diags.error("TYPE_MISMATCH", f"cannot negate {t}", e.span)
        else:
            if isinstance(t, T.BoolType):
                return t
            self.diags.error("TYPE_MISMATCH", f"'!' needs a Bool, found {t}", e.span)
        return T.ERROR

    def _infer_Toleranced(self, e: Toleranced, ctx: Ctx) -> T.Type:
        owner = ctx.owner.qualified if ctx.owner else "<annotation>"
        self.tol_nodes.setdefault(owner, []).append(e)
        nom = self.infer(e.nominal, ctx)
        devs = [self.infer(e.minus, ctx)] if e.symmetric else [self.infer(e.plus, ctx), self.infer(e.minus, ctx)]
        if T.is_error(nom) or any(T.is_error(d) for d in devs):
            return T.ERROR
        if not isinstance(nom, T.QType):
            self.diags.error("TYPE_MISMATCH", f"only quantities can have tolerances, found {nom}", e.nominal.span)
            return T.ERROR
        if nom.tol:
            self.diags.error("TOLERANCE_NESTED", "the nominal value already has a tolerance", e.nominal.span,
                             help="use nominal(…) if you mean to restate the tolerance")
            return T.ERROR
        dev_exprs = [e.minus] if e.symmetric else [e.plus, e.minus]
        for d, dx in zip(devs, dev_exprs):
            if not isinstance(d, T.QType):
                self.diags.error("TYPE_MISMATCH", f"a tolerance deviation must be a quantity, found {d}", dx.span)
                return T.ERROR
            want = nom.widened().with_tol(False)
            if nom.kind == units.TEMPERATURE:  # the band around a temperature is a difference
                want = T.QType(nom.dim, units.TEMP_DIFF)
            problem = T.assignable(d, want)
            if problem:
                self.diags.error(problem[0], f"tolerance deviation: {problem[1]}", dx.span,
                                 help="a tolerance on a temperature is a difference: write e.g. ± 0.5 delta_degC"
                                 if nom.kind == units.TEMPERATURE else None)
                return T.ERROR
            if d.tol:
                self.diags.error("TOLERANCE_NESTED", "a tolerance deviation cannot itself be toleranced", dx.span)
                return T.ERROR
        return nom.with_tol(True)

    def _infer_Binary(self, e: Binary, ctx: Ctx) -> T.Type:
        if e.op in ("&&", "||"):
            for side in (e.left, e.right):
                t = self.infer(side, ctx)
                if not T.is_error(t) and not isinstance(t, T.BoolType):
                    self.diags.error("TYPE_MISMATCH", f"'{e.op}' needs Bool operands, found {t}", side.span)
            return T.BOOL
        lt = self.infer(e.left, ctx)
        if e.op == "^":
            return self._infer_power(e, lt, ctx)
        rt = self.infer(e.right, ctx)
        if T.is_error(lt) or T.is_error(rt):
            return T.ERROR
        if isinstance(lt, T.TimestampType) or isinstance(rt, T.TimestampType):
            return self._infer_time_binary(e, lt, rt)
        if isinstance(lt, T.SpatialType) or isinstance(rt, T.SpatialType):
            if (e.op == "+" and isinstance(lt, T.SpatialType) and isinstance(rt, T.SpatialType)
                    and lt.kind == rt.kind):
                if lt.frame is not rt.frame:
                    self.diags.error("FRAME_TRANSFORM_REQUIRED", f"{lt} and {rt} are in different frames", e.span,
                                     help="transform one into the other's frame first with .apply(...)")
                    return T.ERROR
                return lt
            self.diags.error("TYPE_MISMATCH", f"'{e.op}' is not defined for {lt} and {rt}", e.span,
                             help="wrenches add to wrenches and twists to twists, in one frame and about one point")
            return T.ERROR
        geo = (T.FramedType, T.RotationType, T.TransformType)
        if isinstance(lt, geo) or isinstance(rt, geo):
            if e.op in ("==", "!="):
                self.diags.error("TYPE_MISMATCH", f"{lt} cannot be compared with '{e.op}'; compare components "
                                 "or use distance()", e.span)
                return T.ERROR
            return self._infer_geom_binary(e, lt, rt)
        if isinstance(lt, T.TypeParam) or isinstance(rt, T.TypeParam):
            return self._infer_param_binary(e, lt, rt)
        if isinstance(lt, T.ArrayType) and isinstance(rt, T.ArrayType) and e.op == "+":
            # joining two lists: xs + [x] appends; an empty [] takes the other side's element type
            if lt.elem is None or rt.elem is None:
                return lt if lt.elem is not None else rt
            joined = self._check_declared(lt.elem, rt.elem, e.right.span, allow_tol_transparent=True)
            if T.is_error(joined):
                return T.ERROR
            return T.ArrayType(lt.elem if not (isinstance(rt.elem, T.QType) and rt.elem.tol) else rt.elem)
        if (isinstance(lt, T.TextType) or isinstance(rt, T.TextType)) and e.op not in ("==", "!="):
            if e.op == "+" and isinstance(lt, T.TextType) and isinstance(rt, T.TextType):
                return T.TEXT
            other = rt if isinstance(lt, T.TextType) else lt
            if e.op == "+":
                self.diags.error("TYPE_MISMATCH", f"cannot join Text and {other} with '+'", e.span,
                                 help='write it out as text first: "reach: " + text(reach)')
            else:
                self.diags.error("TYPE_MISMATCH", f"'{e.op}' is not defined for Text", e.span,
                                 help="text supports + (joining) and == / !=")
            return T.ERROR
        if e.op in ("==", "!=") and not isinstance(lt, T.QType):
            if isinstance(lt, (T.OptionType, T.ResultType)):
                self.diags.error("TYPE_MISMATCH", f"{lt} values cannot be compared with '{e.op}'; "
                                 "use match to look inside", e.span)
            elif has_data(lt) or has_data(rt):
                self.diags.error("TYPE_MISMATCH", f"{lt if has_data(lt) else rt} values carry data and cannot be "
                                 f"compared with '{e.op}'; use match to look inside", e.span)
            elif isinstance(lt, T.RecordType) and same_type(lt, rt):
                why = _not_comparable(lt, rt)  # records compare field by field
                if why is not None:
                    code, reason, help_ = why
                    self.diags.error(code, f"{lt} values cannot be compared with '{e.op}': {reason}", e.span,
                                     help=help_)
            elif isinstance(lt, (T.RecordType, T.ArrayType)) and not isinstance(rt, T.RecordType):
                self.diags.error(
                    "TYPE_MISMATCH", f"{lt} values cannot be compared with '{e.op}'; compare their fields",
                    e.span,
                )
            elif not same_type(lt, rt):
                self.diags.error("TYPE_MISMATCH", f"cannot compare {lt} with {rt}", e.span)
            return T.BOOL
        if not isinstance(lt, T.QType) or not isinstance(rt, T.QType):
            bad = e.left if not isinstance(lt, T.QType) else e.right
            self.diags.error(
                "TYPE_MISMATCH", f"'{e.op}' needs quantities, found {lt if bad is e.left else rt}", bad.span
            )
            return T.ERROR
        if e.op == "%":
            if lt.dim != rt.dim:
                self.diags.error("TYPE_UNIT_MISMATCH", f"the remainder of {lt.with_tol(False)} by "
                                 f"{rt.with_tol(False)}: both sides need the same unit", e.span,
                                 help="e.g. angle % 360 deg, or count % 2")
                return T.ERROR
            if lt.kind in units.TEMP_KINDS or rt.kind in units.TEMP_KINDS:
                self.diags.error("TYPE_KIND_MISMATCH", "a remainder of a temperature has no meaning", e.span,
                                 help=TEMPERATURE_HELP)
                return T.ERROR
            if lt.tol or rt.tol:
                self.diags.error("TOLERANCE_PROPAGATION_UNSUPPORTED", "a remainder jumps where the value crosses a "
                                 "multiple of the divisor, so it cannot carry a tolerance", e.span,
                                 help="take the nominal value first: nominal(x) % 360 deg")
                return T.ERROR
            kind, err = T.kind_merge(lt, rt)
            if err:
                self.diags.error("TYPE_KIND_MISMATCH", err, e.span)
                return T.ERROR
            return T.QType(lt.dim, kind, False, lt.integer and rt.integer)
        if e.op in ("+", "-"):
            verb = "add" if e.op == "+" else "subtract"
            if lt.dim != rt.dim:
                self.diags.error(
                    "TYPE_UNIT_MISMATCH",
                    f"cannot {verb} {lt.with_tol(False)} ({units.describe_dim(lt.dim)}) and "
                    f"{rt.with_tol(False)} ({units.describe_dim(rt.dim)})",
                    e.span,
                )
                return T.ERROR
            if lt.kind in units.TEMP_KINDS or rt.kind in units.TEMP_KINDS:
                kind, err = units.temperature_rule(e.op, lt.kind, rt.kind)
                if err:
                    self.diags.error("TYPE_KIND_MISMATCH", err, e.span, help=TEMPERATURE_HELP)
                    return T.ERROR
                return T.QType(lt.dim, kind, lt.tol or rt.tol)
            kind, err = T.kind_merge(lt, rt)
            if err:
                self.diags.error("TYPE_KIND_MISMATCH", err, e.span)
                return T.ERROR
            return T.QType(lt.dim, kind, lt.tol or rt.tol, lt.integer and rt.integer)
        if e.op in ("*", "/"):
            # x * 1 K makes a temperature from a number; 20 degC * 2 scales one from absolute zero
            if ((lt.kind == units.TEMPERATURE and rt.is_plain_scalar and not _kelvin_literal(e.left))
                    or (e.op == "*" and rt.kind == units.TEMPERATURE and lt.is_plain_scalar
                        and not _kelvin_literal(e.right))):
                self.diags.error("TYPE_KIND_MISMATCH", "an absolute temperature cannot be "
                                 + ("multiplied by a number: it scales from absolute zero, so 20 degC * 2 would be "
                                    "313.15 degC" if e.op == "*" else "divided by a number: it scales from absolute "
                                    "zero, so 20 degC / 2 would be -126.575 degC"), e.span,
                                 help=TEMPERATURE_SCALE_HELP)
                return T.ERROR
            tol = lt.tol or rt.tol
            if e.op == "*":
                d = units.dim_mul(lt.dim, rt.dim)
                kind = rt.kind if lt.is_plain_scalar else lt.kind if rt.is_plain_scalar else None
                kind = _directed(lt, rt, kind)
                if units.ANGULAR_VELOCITY in (lt.kind, rt.kind) and units.dim(T=1) in (lt.dim, rt.dim):
                    kind = units.ANGLE  # angular velocity × time = angle (rad/s × s = rad)
            else:
                d = units.dim_div(lt.dim, rt.dim)
                kind = lt.kind if rt.is_plain_scalar else None
                kind = _directed(lt, rt, kind)
                if lt.kind == units.ANGLE and rt.dim == units.dim(T=1) and rt.kind is None:
                    kind = units.ANGULAR_VELOCITY
            if kind in (units.ANGLE, units.ANGULAR_VELOCITY) and _degree_factor(_node_scale(e)):
                self.diags.warning("ANGLE_CONVERTED_BY_HAND", "this converts an angle by hand (a factor of 180/pi or pi/180), "
                                   "but an Angle already carries its unit, so the factor converts it a second time "
                                   "and the value comes out 57 times too large or too small", e.span,
                                   help="drop the factor: an angle prints in any unit, and angle / 1 deg gives the plain number of degrees")
            # Int * Int stays Int (overflow checked); "/" always gives a Scalar, so 7 / 2 is 3.5
            return T.QType(d, kind, tol, e.op == "*" and lt.integer and rt.integer)
        # comparisons
        if lt.dim != rt.dim:
            self.diags.error(
                "TYPE_UNIT_MISMATCH", f"cannot compare {lt.with_tol(False)} with {rt.with_tol(False)}", e.span
            )
            return T.ERROR
        if lt.kind in units.TEMP_KINDS or rt.kind in units.TEMP_KINDS:
            _, err = units.temperature_rule(e.op, lt.kind, rt.kind)
        else:
            _, err = T.kind_merge(lt, rt)
        if err:
            self.diags.error("TYPE_KIND_MISMATCH", err, e.span)
            return T.ERROR
        if lt.tol or rt.tol:
            self.diags.error(
                "TOLERANCE_DROPPED",
                "comparison of a toleranced value has no single answer",
                e.span,
                help="compare nominal(x), upper(x) or lower(x) explicitly (spec 6.8)",
            )
            return T.ERROR
        zero = any(isinstance(x, (NumberLit, QuantityLit)) and x.value == 0 for x in (e.left, e.right))
        if e.op in ("==", "!=") and not lt.is_plain_scalar and not zero:  # item 179c (against 0 it is exact)
            self.diags.warning("QUANTITY_EQUALITY_EXACT", f"'{e.op}' compares quantities exactly, but a quantity is kept in SI units and rounded, so two values equal on paper can differ in the last digit (100 mm + 200 mm == 300 mm is false)", e.span,
                               help="compare within a bound: abs(a - b) < 1 um")
        return T.BOOL

    def _infer_param_binary(self, e: Binary, lt: T.Type, rt: T.Type) -> T.Type:
        """Arithmetic in a generic body: only what is valid for every type the bound allows (spec 5.6)."""
        p: T.TypeParam = lt if isinstance(lt, T.TypeParam) else rt  # type: ignore[assignment]
        if p.bound != "quantity":
            self.diags.error("TYPE_MISMATCH", f"'{e.op}' is not defined for every type {p.pname}", e.span,
                             help=f"declare it `{p.pname}: quantity` to use arithmetic and comparisons")
            return T.ERROR
        same = lt is rt

        def plain(t: T.Type) -> bool:
            return isinstance(t, T.QType) and t.is_plain_scalar

        if e.op in ("+", "-", "<", "<=", ">", ">=", "==", "!="):
            if not same:
                self.diags.error("TYPE_MISMATCH", f"'{e.op}' needs two values of type {p.pname}, found {lt} and {rt}",
                                 e.span)
                return T.ERROR
            return p if e.op in ("+", "-") else T.BOOL
        other = rt if lt is p else lt
        if e.op == "*":
            if same:
                self.diags.error("TYPE_MISMATCH", f"{p.pname} * {p.pname} has a unit that depends on what {p.pname} "
                                 "is, so a generic function cannot use it", e.span,
                                 help="write a separate function for the specific quantity")
                return T.ERROR
            if plain(other):
                return p
            self.diags.error("TYPE_MISMATCH", f"a {p.pname} can only be scaled by a plain number, found {other}", e.span)
            return T.ERROR
        if e.op == "/":
            if same:
                return T.SCALAR  # a ratio of two values of the same quantity
            if lt is p and plain(rt):
                return p
            self.diags.error("TYPE_MISMATCH", f"cannot divide {lt} by {rt} in a generic function", e.span,
                             help=f"a {p.pname} can be divided by a plain number or by another {p.pname}")
            return T.ERROR
        return T.ERROR

    def _quantity_raised(self, e: Binary) -> None:
        """`0.004 m^2` is (0.004 m)^2, the number raised too: warn, unless the literal is in parentheses."""
        if not isinstance(e.left, QuantityLit):
            return
        raw = e.span.text
        lit = e.left.span.text
        num, unit = _split_literal(lit)
        if ")" in raw[:raw.rindex("^")] or num == "" or unit == "" or unit.startswith("["):
            return
        k = e.right.span.text
        self.diags.warning("QUANTITY_RAISED", f"`{raw}` raises the number with its unit: it is ({lit})^{k}, not {num} {unit}^{k}",
                           e.span, help=f"for {num} {unit}^{k} write `{num} [{unit}^{k}]`; for the power of the quantity "
                                        f"write `({lit})^{k}`")

    def _infer_power(self, e: Binary, lt: T.Type, ctx: Ctx) -> T.Type:
        self._quantity_raised(e)
        exp = e.right
        neg = False
        if isinstance(exp, Unary) and exp.op == "-":
            neg, exp = True, exp.operand
        if not isinstance(exp, NumberLit):
            et = self.infer(e.right, ctx)
            # a plain number to any plain power is a plain number: the units cannot depend on the exponent
            if (isinstance(lt, T.QType) and lt.dim == units.DIMLESS and lt.kind is None
                    and isinstance(et, T.QType) and et.dim == units.DIMLESS and et.kind is None):
                return T.QType(units.DIMLESS, None, lt.tol or et.tol)
            if T.is_error(lt) or T.is_error(et):
                return T.ERROR
            self.diags.error("EXPONENT_NOT_CONSTANT", "an exponent must be a number literal (a computed exponent "
                             "is allowed only on a plain number, whose units it cannot change)", e.right.span)
            return T.ERROR
        if T.is_error(lt):
            return T.ERROR
        if not isinstance(lt, T.QType):
            self.diags.error("TYPE_MISMATCH", f"cannot raise {lt} to a power", e.left.span)
            return T.ERROR
        n = -exp.value if neg else exp.value
        if lt.dim == units.DIMLESS:
            return T.QType(units.DIMLESS, None, lt.tol, lt.integer and exp.is_int and n >= 0)
        if n != int(n):
            self.diags.error(
                "TYPE_UNIT_MISMATCH", "a dimensioned quantity needs an integer exponent", e.right.span
            )
            return T.ERROR
        return T.QType(units.dim_pow(lt.dim, int(n)), lt.kind if n == 1 else None, lt.tol)

    def _pattern_binds(self, p, t, ctx: Ctx, out: list) -> bool:
        """Check a pattern against the type it matches, collecting the names it binds as (name, type, span)."""
        if p.kind == "wild":
            return True
        if p.kind == "bind":
            if t is None:
                self.diags.error("TYPE_INVALID", "the type of this value is not known here; declare it, e.g. "
                                 "const x: Option<Length> = none;", p.span)
                return False
            out.append((p.bind, t, p.bind_span or p.span))
            return True
        if p.kind == "variant":
            if isinstance(p.variant, Member):  # not _infer_Member: a pattern may name a variant with data bare
                vt = self._member_of(p.variant, self.infer(p.variant.obj, ctx), ctx)
                self.node_types[id(p.variant)] = vt
            else:
                vt = self.infer(p.variant, ctx)
            if isinstance(vt, VariantRef):  # a variant with data: the pattern names it, Expr.binary(...)
                self.variants[id(p.variant)] = (vt.sym, vt.variant)
                vt = T.EnumType(vt.sym)
            if T.is_error(vt):
                return False
            variant = self.variants.get(id(p.variant))
            if variant is None or not isinstance(t, T.EnumType) or variant[0] is not t.decl:
                self.diags.error("TYPE_MISMATCH", f"pattern {vt} does not fit a {t} value", p.span)
                return False
            if p.fields is None:
                return True
            fields = dict(self._enum_fields(variant[0])[variant[1]])
            what = f"{variant[0].name}.{variant[1]}"
            if not fields:
                self.diags.error("ARGUMENT_COUNT", f"{what} carries no data: write the pattern without parentheses",
                                 p.span)
                return False
            seen: set[str] = set()
            ok = True
            for fname, fspan, sub in p.fields:
                if fname not in fields:
                    guess = difflib.get_close_matches(fname, list(fields), n=1)
                    self.diags.error("ARGUMENT_UNKNOWN", f"{what} has no field '{fname}'", fspan,
                                     help=f"did you mean '{guess[0]}'?" if guess else f"fields: {', '.join(fields)}")
                    ok = False
                    continue
                if fname in seen:
                    self.diags.error("ARGUMENT_DUPLICATE", f"field '{fname}' named twice", fspan)
                    ok = False
                    continue
                seen.add(fname)
                ft = fields[fname]
                if T.is_error(ft) or not self._pattern_binds(sub, ft, ctx, out):
                    ok = False
            return ok
        fits = {"none": T.OptionType, "some": T.OptionType, "ok": T.ResultType, "err": T.ResultType}[p.kind]
        if not isinstance(t, fits):
            cases = _cases_help(t)
            self.diags.error("TYPE_MISMATCH", f"pattern '{p.kind}' does not fit a {t} value", p.span,
                             help=f"the cases of {t} are: {cases}" if cases else None)
            return False
        if p.kind == "none":
            return True
        inner = t.elem if p.kind == "some" else (t.ok if p.kind == "ok" else t.err)
        if inner is None and p.sub.kind != "wild":
            self.diags.error("TYPE_INVALID", f"the type inside {t} is not known here; declare it, e.g. "
                             "const x: Option<Length> = none;", p.span)
            return False
        return self._pattern_binds(p.sub, inner, ctx, out)

    def _infer_Match(self, e: Match, ctx: Ctx) -> T.Type:
        st = self.infer(e.subject, ctx)
        if T.is_error(st):
            for arm in e.arms:  # still check the arm bodies for their own errors
                if not _binds_any(arm.pattern):
                    self.infer(arm.body, ctx)
            return T.ERROR
        if isinstance(st, T.OptionType):
            cases, example = ["some", "none"], "some(x) => x, none => …"
        elif isinstance(st, T.ResultType):
            cases, example = ["ok", "err"], "ok(x) => x, err(why) => …"
        elif isinstance(st, T.EnumType):
            self._enum_fields(st.decl)  # type: ignore[arg-type]
            cases = [v.name for v in st.decl.node.variants]  # type: ignore[attr-defined]
            example = f"{st.decl.name}.{cases[0]} => …"  # type: ignore[attr-defined]
        else:
            self.diags.error("TYPE_MISMATCH", f"match works on Option, Result and enum values, found {st}",
                             e.subject.span, help="use if/else for other values")
            return T.ERROR
        rows: list = []  # the patterns of the arms so far, as trees, for coverage
        result: T.Type | None = None
        waiting: list = []  # arms that are only an empty [] or [:]
        ok = True
        del cases
        for arm in e.arms:
            p = arm.pattern
            binds: list = []
            if not self._pattern_binds(p, st, ctx, binds):
                ok = False
                continue
            tree = _tree(p, self.variants)
            if not _useful(rows, [tree], [st]):
                self.diags.error("MATCH_ARM_UNREACHABLE", "this arm can never run: earlier arms already cover "
                                 f"everything {_show(tree, st)} matches", p.span)
                ok = False
                continue
            rows.append([tree])
            names = [n for n, _, _ in binds]
            dup = next((b for b in binds if names.count(b[0]) > 1 or b[0] in ctx.locals), None)
            if dup is not None:
                self.diags.error("DUPLICATE_DECLARATION", f"'{dup[0]}' is already defined here", dup[2])
                ok = False
                continue
            if _empty_literal(arm.body) and result is None:
                waiting.append(arm)  # its type comes from the other arms
                continue
            self._expect(arm.body, result)
            for n, t, _ in binds:
                ctx.locals[n] = t
            try:
                bt = self.infer(arm.body, ctx)
            finally:
                for n, _, _ in binds:
                    ctx.locals.pop(n, None)
            if T.is_error(bt):
                ok = False
                continue
            if result is None:
                result = bt
                continue
            joined = unify(result, bt)
            if joined is None:
                self.diags.error("TYPE_MISMATCH", f"match arms disagree: {result} vs {bt}", arm.body.span)
                ok = False
                continue
            result = joined
        for arm in waiting:
            self._expect(arm.body, result)
            bt = self.infer(arm.body, ctx)
            if T.is_error(bt):
                ok = False
            elif result is None:
                result = bt
        if not ok:  # an arm already reported: its cases are unknown, so what is missing is too
            return T.ERROR
        missed = _all_missing(rows, st)
        if missed:
            self.diags.error("MATCH_NOT_EXHAUSTIVE", f"this match does not handle {', '.join(missed)}", e.span,
                             help=f"add an arm for each, or `_ => …` for the rest; e.g. {example}")
            return T.ERROR
        if not ok or result is None:
            return T.ERROR
        return result

    def _expect(self, value, t) -> None:
        """An empty [] or [:] written where its type is already known (a parameter, a field, a function's result,
        an assignment, the other branch) takes that type, as a bare `none` does."""
        fits = isinstance(t, T.ArrayType) if isinstance(value, ArrayLit) else isinstance(t, T.DictType)
        if t is not None and _empty_literal(value) and fits and not T.is_error(t) and not generics.mentions(t):
            self.expected[id(value)] = t

    def _expect_args(self, e: Call, callee_t: T.Type) -> None:
        """The types the arguments of a call are known to have, for its empty lists and maps."""
        if not any(_empty_literal(a.value) for a in e.args):
            return
        declared: dict = {}
        if isinstance(callee_t, FnRef):
            sym = callee_t.sym
            self._ensure_signature(sym)
            names = [n for n, _, _ in sym.params]
            types = {n: pt for n, pt, _ in sym.params}
            pos = 0
            for a in e.args:
                key = a.name if a.name is not None else (names[pos] if pos < len(names) else None)
                pos += a.name is None
                if key in types:
                    self._expect(a.value, types[key])
            return
        if isinstance(callee_t, StdFnRef) and (callee_t.namespace, callee_t.fn) == ("std.io", "run"):
            declared = {"args": T.ArrayType(T.TEXT)}  # io.run(..., args: []) runs a program with no arguments
        elif isinstance(callee_t, RecordRef) and not self._tparams(callee_t.sym):
            declared = dict(self._ensure_record(callee_t.sym))
        elif isinstance(callee_t, VariantRef):
            declared = dict(self._enum_fields(callee_t.sym)[callee_t.variant])
        for a in e.args:
            if a.name in declared:
                self._expect(a.value, declared[a.name])

    def _infer_IfExpr(self, e: IfExpr, ctx: Ctx) -> T.Type:
        ct = self.infer(e.cond, ctx)
        if not T.is_error(ct) and not isinstance(ct, T.BoolType):
            self.diags.error("TYPE_MISMATCH", f"an `if` condition must be Bool, found {ct}", e.cond.span)
        if _empty_literal(e.then) and not _empty_literal(e.otherwise):  # the other branch says what [] holds
            b = self.infer(e.otherwise, ctx)
            self._expect(e.then, b)
            a = self.infer(e.then, ctx)
        else:
            a = self.infer(e.then, ctx)
            self._expect(e.otherwise, a)
            b = self.infer(e.otherwise, ctx)
        if T.is_error(a) or T.is_error(b):
            return T.ERROR
        if isinstance(a, T.QType) and isinstance(b, T.QType):
            if a.dim != b.dim:
                self.diags.error(
                    "TYPE_UNIT_MISMATCH",
                    f"`if` branches disagree: {a.with_tol(False)} ({units.describe_dim(a.dim)}) vs "
                    f"{b.with_tol(False)} ({units.describe_dim(b.dim)})",
                    e.otherwise.span,
                    secondary=[(e.then.span, "the other branch")],
                )
                return T.ERROR
            kind, err = T.kind_merge(a, b)
            if err:
                self.diags.error("TYPE_KIND_MISMATCH", f"`if` branches disagree: {err}", e.otherwise.span)
                return T.ERROR
            return T.join_q(a, b, kind)
        joined = unify(a, b)
        if joined is None:
            self.diags.error("TYPE_MISMATCH", f"`if` branches disagree: {a} vs {b}", e.otherwise.span,
                             secondary=[(e.then.span, "the other branch")])
            return T.ERROR
        return joined

    def _infer_Choose(self, e: Choose, ctx: Ctx) -> T.Type:
        """A design value left open (spec 9.11). Checking types it; `daponte resolve` picks it."""
        from . import choices as ch

        owner = ctx.owner
        node = getattr(owner, "node", None)
        if owner is None or owner.kind != "const" or not isinstance(node, Const) or node.value is not e:
            self.diags.error("CHOICE_PLACEMENT", "`choose` must be the whole value of a module constant", e.span,
                             help="e.g. const forearm: Length = choose in 150 mm .. 250 mm minimizing …;")
            return T.ERROR
        result: T.Type | None
        if e.options is not None:
            ts = [self.infer(o, ctx) for o in e.options]
            if not ts or any(T.is_error(t) for t in ts):
                return T.ERROR
            result = ts[0]
            for o, t in zip(e.options[1:], ts[1:]):
                result = unify(result, t)
                if result is None:
                    self.diags.error("TYPE_MISMATCH", f"choose options must share one type; this one is {t}", o.span)
                    return T.ERROR
        else:
            assert e.low is not None and e.high is not None
            lo, hi = self.infer(e.low, ctx), self.infer(e.high, ctx)
            if T.is_error(lo) or T.is_error(hi):
                return T.ERROR
            if not (isinstance(lo, T.QType) and isinstance(hi, T.QType)):
                self.diags.error("TYPE_MISMATCH", f"a choose range runs between two quantities, found {lo} and {hi}",
                                 e.span)
                return T.ERROR
            if lo.dim != hi.dim:
                self.diags.error("TYPE_UNIT_MISMATCH", f"choose range bounds disagree: {lo} vs {hi}", e.span)
                return T.ERROR
            result = unify(lo, hi)
            if result is None:
                self.diags.error("TYPE_KIND_MISMATCH", f"choose range bounds disagree: {lo} vs {hi}", e.span)
                return T.ERROR
        if not self._check_choice_settings(e, result, ctx):
            return T.ERROR
        # The objective usually depends on the value being chosen (through other constants), so make
        # the constant's type visible now; the objective and constraints get their own dependency owner.
        owner.type = result
        owner.state = "done"
        pseudo = Symbol("choice", owner.name, e, False, owner.scope, owner.qualified + " (choose)")
        cctx = Ctx(ctx.scope, pseudo)
        ok = True
        if e.objective is not None:
            ot = self.infer(e.objective, cctx)
            if T.is_error(ot):
                ok = False
            elif not isinstance(ot, T.QType):
                self.diags.error("TYPE_MISMATCH", f"a choose objective must be a number or quantity, found {ot}",
                                 e.objective.span)
                ok = False
            elif ot.tol:
                self.diags.error("TOLERANCE_DROPPED", "ranking by a toleranced objective has no single answer",
                                 e.objective.span, help="minimize nominal(x), upper(x) or lower(x) explicitly")
                ok = False
        for c in e.constraints:
            ct = self.infer(c, cctx)
            if T.is_error(ct):
                ok = False  # reported where it is written: this choose is not waiting for a resolution
            if not T.is_error(ct) and not isinstance(ct, T.BoolType):
                self.diags.error("TYPE_MISMATCH", f"a constraint must be Bool, found {ct}", c.span)
                ok = False
        if ok:
            self.chooses.append(ch.ChoiceInfo(owner, e, pseudo, result))
        return result

    def _check_choice_settings(self, e: Choose, result: T.Type, ctx: Ctx) -> bool:
        ok = True
        for a in e.settings:
            if a.name == "budget":
                v = a.value
                if not (isinstance(v, NumberLit) and v.is_int and v.value >= 1):
                    self.diags.error("CHOICE_METHOD_INVALID", "budget: is a whole number of candidates, e.g. budget: 500",
                                     a.span)
                    ok = False
            elif a.name == "method":
                v = a.value
                if e.options is not None:
                    if not (isinstance(v, Name) and v.ident == "list"):
                        self.diags.error("CHOICE_METHOD_INVALID", "a choose over a list uses method: list", a.span)
                        ok = False
                    continue
                forms = {"grid": {"step"}, "random": {"samples", "seed"}, "golden": {"tolerance"}}
                if not (isinstance(v, Call) and isinstance(v.callee, Name) and v.callee.ident in forms
                        and {x.name for x in v.args} == forms[v.callee.ident]):
                    self.diags.error("CHOICE_METHOD_INVALID", "a choose over a range uses method: grid(step: …), "
                                     "random(samples: …, seed: …) or golden(tolerance: …)",
                                     a.span, help="e.g. with (method: grid(step: 5 mm))")
                    ok = False
                    continue
                if v.callee.ident == "random":
                    for x in v.args:
                        if not (isinstance(x.value, NumberLit) and x.value.is_int and x.value.value >= (1 if x.name == "samples" else 0)):
                            self.diags.error("CHOICE_METHOD_INVALID", f"random({x.name}: …) is a whole number written "
                                             "in the source", x.span)
                            ok = False
                    continue
                st = self.infer(v.args[0].value, ctx)
                if T.is_error(st):
                    ok = False
                elif not isinstance(st, T.QType) or not isinstance(result, T.QType) or st.dim != result.dim:
                    self.diags.error("TYPE_UNIT_MISMATCH", f"the {'grid step' if v.callee.ident == 'grid' else 'tolerance'} "
                                     f"must be a {result}, found {st}", v.args[0].span)
                    ok = False
            else:
                self.diags.error("ARGUMENT_UNKNOWN", f"choose settings are method: and budget:, not '{a.name}'",
                                 a.span)
                ok = False
        return ok

    def _settle_choices(self) -> None:
        """After checking: each choose reads its recorded value, unless it has none or it is stale."""
        from . import choices as ch

        if self.resolving:
            return
        for info in self.chooses:
            name = info.sym.qualified  # type: ignore[attr-defined]
            rec = self.choices_data.get(name)
            if rec is None:
                self.diags.error("CHOICE_UNRESOLVED", f"{name} has no recorded resolution", info.expr.span,  # type: ignore[attr-defined]
                                 help=f"run `daponte resolve` on this file to search the candidates and record the "
                                      f"result in {ch.FILE_NAME}")
                continue
            changed = ch.changed_inputs(rec.get("inputs", {}), ch.inputs(self, info))
            if changed:
                shown = ["the choose expression itself" if c == "<choose>" else c for c in changed]
                kept = bool(rec.get("exploratory"))
                (self.diags.warning if kept else self.diags.error)(
                    "CHOICE_STALE",
                    f"the recorded choice {name} = {rec['value']['display']} is stale: {', '.join(shown)} changed "
                    "since it was resolved" + (" (kept under the exploratory policy)" if kept else ""),
                    info.expr.span,  # type: ignore[attr-defined]
                    help=None if kept else "run `daponte resolve` again, or `daponte resolve --keep-stale` to keep this "
                                           "value under the exploratory policy")
                if not kept:
                    continue
            self.choice_values[id(info.expr)] = rec

    def _infer_Call(self, e: Call, ctx: Ctx) -> T.Type:
        if (isinstance(e.callee, Name) and e.callee.ident == "unwrap_provenance"
                and e.callee.ident not in ctx.locals and self._lookup("unwrap_provenance", ctx.scope) is None):
            return self._infer_unwrap(e, ctx)
        if isinstance(e.callee, Member):
            obj_t = self.infer(e.callee.obj, ctx)
            if isinstance(obj_t, (T.TransformType, T.RotationType, T.QuaternionType, T.SpatialType,
                                  T.ClockMapType, T.MeasurementType)):
                arg_types = [self.infer(a.value, ctx) for a in e.args]
                return self._infer_method(e, obj_t, arg_types)
            callee_t = self._member_of(e.callee, obj_t, ctx)
        else:
            callee_t = self.infer(e.callee, ctx)
        if isinstance(callee_t, FnRef) and callee_t.sym.captures and id(e) not in self.capture_calls:
            clash = next((a for a in e.args if a.name in callee_t.sym.captures), None)
            if clash is not None:  # item 179h-9: a value it reads from outside is not a parameter to name
                self.diags.error("ARGUMENT_UNKNOWN", f"{callee_t.sym.name} has no parameter '{clash.name}'", clash.span)
                return T.ERROR
            # a call to a local function passes the enclosing function's values it reads, by name
            self.capture_calls.add(id(e))
            e.args = list(e.args) + [Arg(c, Name(e.callee.span, c), e.callee.span) for c in callee_t.sym.captures]
        self._expect_args(e, callee_t)
        arg_types = [self.infer(a.value, ctx) for a in e.args]
        if T.is_error(callee_t) or isinstance(callee_t, ImportRef):
            return T.ERROR
        if isinstance(callee_t, BuiltinRef):
            if callee_t.builtin in GEOM_BUILTINS:
                return self._infer_geom_builtin(callee_t.builtin, e, arg_types)
            if callee_t.builtin in PROVENANCE_MARKERS:
                return self._infer_provenance(callee_t.builtin, e, arg_types, ctx)
            if callee_t.builtin == "text":
                return self._infer_text(e, arg_types)
            if callee_t.builtin in SPATIAL_BUILTINS:
                return self._infer_spatial(callee_t.builtin, e, arg_types)
            if callee_t.builtin in WRAPPERS:
                if any(a.name is not None for a in e.args) or len(e.args) != 1:
                    self.diags.error("ARGUMENT_COUNT", f"{callee_t.builtin}() takes exactly one value, "
                                     f"e.g. {callee_t.builtin}(12 mm)", e.span)
                    return T.ERROR
                inner = arg_types[0]
                if T.is_error(inner):
                    return T.ERROR
                if callee_t.builtin == "some":
                    return T.OptionType(inner)
                return T.ResultType(inner, None) if callee_t.builtin == "ok" else T.ResultType(None, inner)
            if callee_t.builtin == "atan2":
                return self._infer_atan2(e, arg_types)
            if callee_t.builtin in COLLECTION_BUILTINS:
                return self._infer_collection(callee_t.builtin, e, arg_types)
            if callee_t.builtin in TEXT_BUILTINS or callee_t.builtin in BIT_BUILTINS:
                return self._infer_text_tool(callee_t.builtin, e, arg_types)
            if callee_t.builtin == "len":
                if any(a.name is not None for a in e.args) or len(e.args) != 1:
                    self.diags.error("ARGUMENT_COUNT", "len() takes one list or text", e.span)
                    return T.ERROR
                if not T.is_error(arg_types[0]) and not isinstance(arg_types[0], (T.ArrayType, T.TextType,
                                                                                   T.DictType)):
                    self.diags.error("TYPE_MISMATCH", f"len() is the length of a list or a text, not {arg_types[0]}",
                                     e.args[0].span)
                    return T.ERROR
                return T.INT
            if callee_t.builtin == "verdict":
                if any(a.name is not None for a in e.args) or len(e.args) != 2:
                    self.diags.error("ARGUMENT_COUNT", 'verdict() takes a Bool and a reason: verdict(ok, "why")', e.span)
                    return T.ERROR
                a0 = arg_types[0]  # Bool, or Option<Bool>: none is an unknown verdict
                if not T.is_error(a0) and not isinstance(a0, T.BoolType) and not (
                        isinstance(a0, T.OptionType) and (a0.elem is None or isinstance(a0.elem, T.BoolType))):
                    self.diags.error("TYPE_MISMATCH", f"verdict's first argument is Bool, or Option<Bool> (none is "
                                     f"unknown), found {a0}", e.args[0].span)
                    return T.ERROR
                if not T.is_error(arg_types[1]) and not isinstance(arg_types[1], T.TextType):
                    self.diags.error("TYPE_MISMATCH", f"verdict's reason is Text, found {arg_types[1]}", e.args[1].span)
                    return T.ERROR
                return T.OpaqueType("TestResult")
            return self._infer_builtin(callee_t.builtin, e, arg_types)
        if isinstance(callee_t, RecordRef):
            return self._infer_record_ctor(callee_t.sym, e, arg_types)
        if isinstance(callee_t, VariantRef):
            return self._infer_variant_ctor(callee_t, e, arg_types)
        if (isinstance(callee_t, T.EnumType) and isinstance(e.callee, Member)
                and id(e.callee) in self.variants):
            self.diags.error("ARGUMENT_COUNT", f"{callee_t.decl.name}.{e.callee.attr} carries no data: write it "
                             f"without parentheses", e.span)
            return T.ERROR
        if isinstance(callee_t, StdFnRef):
            self.std_owner = ctx.owner  # domains may record provenance against the declaring constant
            return self._infer_std_call(callee_t, e, arg_types)
        if isinstance(callee_t, T.FnType):
            return self._call_fn_value(e, callee_t, arg_types)
        if not isinstance(callee_t, FnRef):
            self.diags.error("NOT_CALLABLE", f"{callee_t} is not a function", e.callee.span)
            return T.ERROR
        sym = callee_t.sym
        assert sym.ret is not None
        bound = self._bind_args(sym, e, arg_types)
        if bound is None:
            return T.ERROR
        params, ret = sym.params, sym.ret
        tps = self._tparams(sym)
        if tps:
            b: dict = {}
            for (pname, ptype, _), (arg, at) in zip(sym.params, bound):
                if arg is None or T.is_error(ptype) or T.is_error(at):
                    continue
                msg = generics.bind(ptype, at, b, unify)
                if msg:
                    self.diags.error("GENERIC_MISMATCH", f"argument '{pname}' of {sym.name}: {msg}", arg.span,
                                     secondary=[(self._param_span(sym, pname), "parameter declared here")])
                    return T.ERROR
            unknown = [p for p in tps if p not in b]
            if unknown and any(arg is not None and T.is_error(at) for arg, at in bound):
                return T.ERROR  # an argument was reported where it is written: nothing is said of what it would bind
            if unknown:
                names = ", ".join(p.name if isinstance(p, T.FrameParam) else p.pname for p in unknown)
                self.diags.error("GENERIC_MISMATCH", f"cannot tell what {names} is from the arguments of this call",
                                 e.span, help="give the arguments a definite type, e.g. declare a `none` as "
                                              "Option<Length> before passing it")
                return T.ERROR
            params = [(n, generics.subst(t, b), d) for n, t, d in sym.params]
            ret = generics.subst(sym.ret, b)
            self.generic_calls[id(e)] = [b[p] for p in tps]
        any_tol = False
        for (pname, ptype, _), (arg, at) in zip(params, bound):
            if arg is None or T.is_error(ptype) or T.is_error(at):
                continue
            if self._wants_file(ptype):
                self._file_arg(arg, ptype, at, f"argument '{pname}' of {sym.name}", ctx)
                continue
            if isinstance(ptype, T.OptionType) and ptype.elem is not None and not isinstance(at, T.OptionType):
                # a plain value for an optional parameter means some(value)
                inner = ptype.elem
                if isinstance(inner, T.QType) and isinstance(at, T.QType):
                    problem = T.assignable(at, inner)
                    if problem:
                        self.diags.error(problem[0], f"argument '{pname}' of {sym.name}: {problem[1]}", arg.span)
                        continue
                    any_tol = any_tol or at.tol
                elif T.is_error(self._check_declared(inner, at, arg.span, allow_tol_transparent=True)):
                    continue
                self.option_lifts.add(id(arg.value))
                continue
            if isinstance(ptype, T.QType) and isinstance(at, T.QType):
                problem = T.assignable(at, ptype)
                if problem:
                    self.diags.error(
                        problem[0], f"argument '{pname}' of {sym.name}: {problem[1]}", arg.span,
                        secondary=[(self._param_span(sym, pname), "parameter declared here")],
                    )
                any_tol = any_tol or at.tol
            elif not isinstance(ptype, T.QType) and not isinstance(at, T.QType):
                checked = self._check_declared(ptype, at, arg.span, allow_tol_transparent=True)
                if not T.is_error(checked) and _carries_tol(at):
                    any_tol = True  # a toleranced value inside a list, option or record argument
            else:
                self.diags.error("TYPE_MISMATCH", f"argument '{pname}' of {sym.name}: expected {ptype}, found {at}",
                                 arg.span)
        if isinstance(ret, T.QType) and any_tol:
            ret = ret.with_tol(True)
        if isinstance(ret, T.PartType) and not ret.features:
            if sym.state != "done":
                self._check_fn_body(sym)
            if sym.part_body is not None:
                ret = sym.part_body
        return ret

    def _call_fn_value(self, e: Call, ft: T.FnType, arg_types: list[T.Type]) -> T.Type:
        """A call of a parameter or constant of type fn(A, B) -> R: its arguments in order, without names."""
        self.node_types[id(e.callee)] = ft  # a field read as the callee (op.apply) is typed here: the IR reads it
        named = next((a for a in e.args if a.name is not None), None)
        if named is not None:
            self.diags.error("ARGUMENT_UNKNOWN", f"a function passed as a value has no parameter names: give its "
                             f"arguments in order", named.span, help=f"write the value alone, without `{named.name}:`")
            return T.ERROR
        if len(e.args) != len(ft.params):
            self.diags.error("ARGUMENT_COUNT", f"{ft} takes {len(ft.params)} argument"
                             f"{'' if len(ft.params) == 1 else 's'}, given {len(e.args)}", e.span)
            return T.ERROR
        for i, (pt, arg, at) in enumerate(zip(ft.params, e.args, arg_types)):
            if T.is_error(pt) or T.is_error(at):
                continue
            if isinstance(pt, T.QType) and isinstance(at, T.QType):
                problem = T.assignable(at, pt)
                if problem:
                    self.diags.error(problem[0], f"argument {i + 1} of {ft}: {problem[1]}", arg.span)
                    return T.ERROR
                if at.tol and not pt.tol:
                    self.diags.error("TOLERANCE_DROPPED", f"argument {i + 1} of {ft} is {at}, and a function "
                                     f"passed as a value takes {pt}", arg.span,
                                     help="pass nominal(x), or declare the parameter Toleranced<...>")
                    return T.ERROR
            elif T.is_error(self._check_declared(pt, at, arg.span, allow_tol_transparent=False)):
                return T.ERROR
        return ft.ret

    def _infer_variant_ctor(self, ref: VariantRef, e: Call, arg_types: list[T.Type]) -> T.Type:
        """Expr.binary(op: "+", left: a, right: b): every field, by name, as a record is built."""
        sym, name = ref.sym, ref.variant
        declared = dict(self._enum_fields(sym)[name])
        node = next(v for v in sym.node.variants if v.name == name)  # type: ignore[attr-defined]
        what = f"{sym.name}.{name}"
        given: dict = {}
        ok = True
        for arg, at in zip(e.args, arg_types):
            if arg.name is None:
                self.diags.error("ARGUMENT_UNNAMED", f"a variant's fields are given by name, e.g. "
                                 f"{what}({node.fields[0].name}: ...)", arg.span)
                ok = False
                continue
            if arg.name not in declared:
                guess = difflib.get_close_matches(arg.name, list(declared), n=1)
                self.diags.error("ARGUMENT_UNKNOWN", f"{what} has no field '{arg.name}'", arg.span,
                                 help=f"did you mean '{guess[0]}'?" if guess else f"fields: {', '.join(declared)}")
                ok = False
                continue
            if arg.name in given:
                self.diags.error("ARGUMENT_DUPLICATE", f"field '{arg.name}' given twice", arg.span)
                ok = False
                continue
            ft = declared[arg.name]
            given[arg.name] = True
            if T.is_error(ft) or T.is_error(at):
                continue
            if T.is_error(self._check_declared(ft, at, arg.value.span, allow_tol_transparent=True)):
                ok = False
        missing = [n for n in declared if n not in given]
        if missing and ok:
            self.diags.error("ARGUMENT_MISSING", f"{what} is missing field(s): {', '.join(missing)}", e.span)
            ok = False
        if not ok:
            return T.ERROR
        self.variant_ctors[id(e)] = (sym, name)
        return T.EnumType(sym)

    def _infer_record_ctor(self, sym: Symbol, e: Call, arg_types: list[T.Type]) -> T.Type:
        self.record_ctors[id(e)] = sym
        declared = dict(self._ensure_record(sym))
        node: RecordDecl = sym.node  # type: ignore[assignment]
        example = node.fields[0].name if node.fields else "field"
        tps = self._tparams(sym)
        tb: dict = {}
        if tps:
            for arg, at in zip(e.args, arg_types):
                ft = declared.get(arg.name or "")
                if ft is None or T.is_error(ft) or T.is_error(at):
                    continue
                msg = generics.bind(ft, at, tb, unify)
                if msg:
                    self.diags.error("GENERIC_MISMATCH", f"field '{arg.name}' of {sym.name}: {msg}", arg.span)
                    return T.ERROR
            unknown = [p for p in tps if p not in tb]
            if unknown and {a.name for a in e.args} >= set(declared):
                names = ", ".join(p.name if isinstance(p, T.FrameParam) else p.pname for p in unknown)
                self.diags.error("GENERIC_MISMATCH", f"cannot tell what {names} is from these fields", e.span,
                                 help=f"declare the type instead, e.g. const x: {sym.name}<Length> = ...")
                return T.ERROR
            declared = {n: generics.subst(t, tb) for n, t in declared.items()}
        given: dict[str, T.Type] = {}
        ok = True
        args = list(zip(e.args, arg_types))
        base = None
        if not tps and args and args[0][0].name is None:  # R(r, field: v): r with those fields changed
            base_arg, base_t = args[0]
            if isinstance(base_t, T.RecordType) and base_t.decl is sym:
                base = base_t
                args = args[1:]
                self.record_bases.add(id(e))
            elif not T.is_error(base_t) and isinstance(base_t, T.RecordType):
                self.diags.error("TYPE_MISMATCH", f"{sym.name}(r, ...) copies a {sym.name} with some fields changed; "
                                 f"r is a {base_t}", base_arg.span)
                return T.ERROR
            elif T.is_error(base_t):
                return T.ERROR
        for arg, at in args:
            if arg.name is None:
                self.diags.error(
                    "ARGUMENT_UNNAMED",
                    f"record fields are given by name, e.g. {sym.name}({example}: ...)",
                    arg.span,
                )
                ok = False
                continue
            if arg.name not in declared:
                guess = difflib.get_close_matches(arg.name, list(declared), n=1)
                self.diags.error(
                    "ARGUMENT_UNKNOWN", f"record {sym.name} has no field '{arg.name}'", arg.span,
                    help=f"did you mean '{guess[0]}'?" if guess else None,
                )
                ok = False
                continue
            if arg.name in given:
                self.diags.error("ARGUMENT_DUPLICATE", f"field '{arg.name}' given twice", arg.span)
                ok = False
                continue
            ft = declared[arg.name]
            if T.is_error(ft) or T.is_error(at):
                given[arg.name] = T.ERROR
                continue
            field_span = next(f.span for f in node.fields if f.name == arg.name)
            if isinstance(ft, T.QType) and isinstance(at, T.QType):
                problem = T.assignable(at, ft)
                if problem:
                    self.diags.error(problem[0], f"field '{arg.name}' of {sym.name}: {problem[1]}",
                                     arg.value.span, secondary=[(field_span, "field declared here")])
                    ok = False
                    continue
                given[arg.name] = T.QType(ft.dim, ft.kind or at.kind, at.tol or ft.tol, ft.integer)
            else:
                checked = self._check_declared(ft, at, arg.value.span, allow_tol_transparent=True)
                if T.is_error(checked):
                    ok = False
                given[arg.name] = checked
        if base is not None:  # the fields not given are the base's
            for n, bt in base.fields:
                given.setdefault(n, bt)
        missing = [n for n in declared if n not in given]
        if missing and ok:
            self.diags.error(
                "ARGUMENT_MISSING", f"{sym.name} is missing field(s): {', '.join(missing)}", e.span,
                notes=["every field is required in the first edition; there are no field defaults"],
            )
            ok = False
        if not ok:
            return T.ERROR
        return T.RecordType(sym, tuple((n, given[n]) for n in declared), tuple(tb.get(p, p) for p in tps))

    # -------------------------------------------------------------- geometry (spec 6.3-6.4)

    def _bind_builtin(self, name: str, e: Call, ats: list[T.Type]) -> dict[str, tuple[Arg, T.Type]] | None:
        params = GEOM_BUILTINS[name]
        out: dict[str, tuple[Arg, T.Type]] = {}
        pos = 0
        ok = True
        for arg, at in zip(e.args, ats):
            pname = arg.name
            if pname is None:
                if pos >= len(params):
                    self.diags.error("ARGUMENT_COUNT", f"{name}() takes {len(params)} argument(s): "
                                     f"{', '.join(params)}", arg.span)
                    ok = False
                    continue
                pname = params[pos]
                pos += 1
            if pname not in params:
                self.diags.error("ARGUMENT_UNKNOWN", f"{name}() has no parameter '{pname}' "
                                 f"(parameters: {', '.join(params)})", arg.span)
                ok = False
                continue
            if pname in out:
                self.diags.error("ARGUMENT_DUPLICATE", f"parameter '{pname}' given twice", arg.span)
                ok = False
                continue
            out[pname] = (arg, at)
        missing = [p for p in params if p not in out]
        if missing and ok:
            self.diags.error("ARGUMENT_MISSING", f"{name}() is missing: {', '.join(missing)}", e.span)
            ok = False
        if not ok or any(T.is_error(at) for _, at in out.values()):
            return None
        return out

    def _want_frame(self, a: tuple[Arg, T.Type], fn: str) -> Symbol | None:
        arg, at = a
        if isinstance(at, FrameRef):
            return at.sym
        self.diags.error("TYPE_MISMATCH", f"{fn}(): '{arg.name or 'frame'}' must be a frame, found {at}", arg.span)
        return None

    def _want_q(self, a: tuple[Arg, T.Type], want: T.QType, fn: str, pname: str) -> bool:
        arg, at = a
        if not isinstance(at, T.QType):
            self.diags.error("TYPE_MISMATCH", f"{fn}(): '{pname}' must be {want}, found {at}", arg.span)
            return False
        problem = T.assignable(at, want)
        if problem:
            self.diags.error(problem[0], f"{fn}(): '{pname}': {problem[1]}", arg.span)
            return False
        return True

    def _infer_geom_builtin(self, name: str, e: Call, ats: list[T.Type]) -> T.Type:
        b = self._bind_builtin(name, e, ats)
        if b is None:
            return T.ERROR
        length = T.QType(units.dim(L=1))
        if name in ("point", "vector", "direction"):
            want = T.SCALAR if name == "direction" else length
            ok = all([self._want_q(b[c], want, name, c) for c in ("x", "y", "z")])
            frame = self._want_frame(b["frame"], name)
            if not ok or frame is None:
                return T.ERROR
            return T.FramedType(name.capitalize(), frame)
        if name in ("rot_x", "rot_y", "rot_z"):
            return T.RotationType() if self._want_q(b["angle"], T.ANGLE, name, "angle") else T.ERROR
        if name == "transform":
            src = self._want_frame(b["from"], name)
            dst = self._want_frame(b["to"], name)
            rot_arg, rot_t = b["rotation"]
            tr_arg, tr_t = b["translation"]
            ok = src is not None and dst is not None
            if not isinstance(rot_t, T.RotationType):
                self.diags.error("TYPE_MISMATCH", f"transform(): 'rotation' must be a Rotation, found {rot_t}",
                                 rot_arg.span, help="build one with rot_x/rot_y/rot_z, e.g. rot_z(30 deg)")
                ok = False
            if not (isinstance(tr_t, T.FramedType) and tr_t.geo == "Vector"):
                self.diags.error("TYPE_MISMATCH", f"transform(): 'translation' must be a Vector, found {tr_t}",
                                 tr_arg.span)
                ok = False
            elif dst is not None and tr_t.frame is not dst:
                self.diags.error(
                    "FRAME_MISMATCH",
                    f"transform(): the translation is expressed in the destination frame '{dst.name}', "
                    f"but this vector is in '{tr_t.frame.name}'",  # type: ignore[attr-defined]
                    tr_arg.span, notes=["p_To = R * p_From + t, with t in To (spec 6.4)"],
                )
                ok = False
            return T.TransformType(src, dst) if ok else T.ERROR
        if name == "norm":
            arg, at = b["v"]
            if isinstance(at, T.FramedType) and at.geo == "Vector":
                return length
            self.diags.error("TYPE_MISMATCH", f"norm() needs a Vector, found {at}", arg.span,
                             help="subtract two points to get a vector" if isinstance(at, T.FramedType) else None)
            return T.ERROR
        (a_arg, at), (b_arg, bt) = b["a"], b["b"]
        if not (isinstance(at, T.FramedType) and isinstance(bt, T.FramedType)):
            bad = a_arg if not isinstance(at, T.FramedType) else b_arg
            self.diags.error("TYPE_MISMATCH", f"{name}() needs points/vectors", bad.span)
            return T.ERROR
        if at.frame is not bt.frame:
            self._frame_mismatch(e, at, bt)
            return T.ERROR
        if name == "distance":
            if at.geo != "Point" or bt.geo != "Point":
                self.diags.error("TYPE_MISMATCH", f"distance() needs two Points, found {at} and {bt}", e.span)
                return T.ERROR
            return length
        if at.geo == "Point" or bt.geo == "Point":
            self.diags.error("TYPE_MISMATCH", "dot() needs vectors or directions, not points", e.span,
                             help="subtract two points to get a vector")
            return T.ERROR
        n_len = (at.geo == "Vector") + (bt.geo == "Vector")
        return T.QType(units.dim(L=n_len)) if n_len else T.SCALAR

    @staticmethod
    def _wants_file(t) -> bool:
        from .std_tool import is_file_type

        return is_file_type(t) or (isinstance(t, T.ArrayType) and is_file_type(t.elem))

    def _file_arg(self, arg, ptype, at, what: str, ctx) -> None:
        """A File parameter (item 178i): a File, or a text literal naming a file next to the source (each item of a
        list literal for a list of Files), resolved here and hashed by builds as the constant's input."""
        from .std_replay import resolve
        from .std_tool import is_file_type

        if is_file_type(ptype):
            if is_file_type(at):
                return
            lits = [arg.value] if isinstance(arg.value, TextLit) else None
        else:
            if isinstance(at, T.ArrayType) and (at.elem is None or is_file_type(at.elem)) and not (
                    isinstance(arg.value, ArrayLit) and arg.value.items):
                return
            items = arg.value.items if isinstance(arg.value, ArrayLit) else None
            lits = items if items is not None and all(isinstance(i, TextLit) for i in items) else None
        if lits is None:
            example = '"rtl/core.v"' if is_file_type(ptype) else '["rtl/core.v", "rtl/alu.v"]'
            self.diags.error("TYPE_MISMATCH", f"{what}: expected {ptype}, found {at}", arg.span,
                             help=f"a File is a file name written in the source, next to it: {example}")
            return
        for lit in lits:
            p = resolve(self, lit, lit.value)
            if p is not None:
                self.file_lits[id(lit)] = str(p)
                if ctx.owner is not None:
                    self.file_inputs.setdefault(ctx.owner, set()).add(str(p))

    def _infer_std_call(self, ref: StdFnRef, e: Call, ats: list[T.Type]) -> T.Type:
        sig = STD_MODULES[ref.namespace][1][ref.fn]
        names = [p[0] for p in sig]
        bound: dict[str, tuple[Arg, T.Type]] = {}
        pos = 0
        ok = True
        for arg, at in zip(e.args, ats):
            pname = arg.name
            if pname is None:
                if pos >= len(names):
                    self.diags.error("ARGUMENT_COUNT", f"{ref} takes at most {len(names)} argument(s)", arg.span)
                    ok = False
                    continue
                pname = names[pos]
                pos += 1
            if pname not in names and arg.name is not None and ref.fn in getattr(
                    domains.REGISTRY[ref.namespace].module, "VARIADIC", ()):
                if pname in bound:
                    self.diags.error("ARGUMENT_DUPLICATE", f"'{pname}' given twice", arg.span)
                    ok = False
                else:
                    bound[pname] = (arg, at)  # extra named arguments: the domain checks them (e.g. mech.q)
                continue
            if pname not in names:
                self.diags.error("ARGUMENT_UNKNOWN", f"{ref} has no parameter '{pname}' "
                                 f"(parameters: {', '.join(names)})", arg.span)
                ok = False
                continue
            if pname in bound:
                self.diags.error("ARGUMENT_DUPLICATE", f"parameter '{pname}' given twice", arg.span)
                ok = False
                continue
            bound[pname] = (arg, at)
        missing = [n for n, _, req in sig if req and n not in bound]
        if missing and ok:
            self.diags.error("ARGUMENT_MISSING", f"{ref} is missing: {', '.join(missing)}", e.span)
            ok = False
        if not ok or any(T.is_error(at) for _, at in bound.values()):
            return T.ERROR
        for pname, kind, _ in sig:
            if pname in bound and not kinds.check_kind(self, ref, pname, kind, *bound[pname]):
                ok = False
        if not ok:
            return T.ERROR
        self.std_calls[id(e)] = (ref.namespace, ref.fn)
        return domains.REGISTRY[ref.namespace].module.ret_type(self, ref.fn, bound, e)

    def _frame_mismatch(self, e: Expr, a: T.FramedType, b: T.FramedType) -> None:
        self.diags.error(
            "FRAME_TRANSFORM_REQUIRED",
            f"{a} and {b} are in different frames",
            e.span,
            help=f"convert one first, e.g. with a Transform<{b.frame.name}, {a.frame.name}> and .apply(...)",  # type: ignore[attr-defined]
        )

    def _infer_method(self, e: Call, obj_t: T.Type, ats: list[T.Type]) -> T.Type:
        assert isinstance(e.callee, Member)
        attr = e.callee.attr
        if isinstance(obj_t, T.TransformType):
            kind = "Transform"
        elif isinstance(obj_t, T.RotationType):
            kind = "Rotation"
        elif isinstance(obj_t, T.QuaternionType):
            kind = "Quaternion"
        elif isinstance(obj_t, T.ClockMapType):
            kind = "ClockMap"
        elif isinstance(obj_t, T.MeasurementType):
            kind = "Measurement"
        else:
            kind = obj_t.kind  # type: ignore[attr-defined]  # Wrench | Twist
        methods = GEOM_METHODS[kind]
        if attr not in methods:
            self.diags.error("MEMBER_UNDEFINED", f"{obj_t} has no method '{attr}' (methods: {', '.join(methods)})",
                             e.callee.attr_span)
            return T.ERROR
        if len(e.args) != methods[attr] or any(a.name for a in e.args):
            self.diags.error("ARGUMENT_COUNT", f".{attr}() takes {methods[attr]} positional argument(s)", e.span)
            return T.ERROR
        if any(T.is_error(t) for t in ats):
            return T.ERROR
        self.methods[id(e)] = attr
        if isinstance(obj_t, T.QuaternionType):
            return T.RotationType()
        if isinstance(obj_t, (T.ClockMapType, T.MeasurementType)):
            if attr == "inverse":
                return T.ClockMapType(obj_t.dst, obj_t.src)  # type: ignore[union-attr]
            ts = ats[0]
            want = obj_t.src if isinstance(obj_t, T.ClockMapType) else obj_t.clock
            if not isinstance(ts, T.TimestampType):
                self.diags.error("TYPE_MISMATCH", f".{attr}() needs a Timestamp, found {ts}", e.args[0].span)
                return T.ERROR
            if want is not None and ts.clock is not None and ts.clock is not want:
                self.diags.error("CLOCK_MISMATCH", f".{attr}() needs a timestamp on '{want.name}', but this one is on "  # type: ignore[attr-defined]
                                 f"'{ts.clock.name}'", e.args[0].span)  # type: ignore[attr-defined]
                return T.ERROR
            if isinstance(obj_t, T.ClockMapType):
                return T.TimestampType(obj_t.dst)
            return T.QType(units.dim(T=1))
        if isinstance(obj_t, T.SpatialType):  # moved_to
            pt = ats[0]
            if not (isinstance(pt, T.FramedType) and pt.geo == "Point"):
                self.diags.error("TYPE_MISMATCH", f".moved_to() needs a Point, found {pt}", e.args[0].span)
                return T.ERROR
            if pt.frame is not obj_t.frame:
                self.diags.error("FRAME_MISMATCH", f"this {obj_t.kind.lower()} is in '{obj_t.frame.name}', but the point "  # type: ignore[attr-defined]
                                 f"is in '{pt.frame.name}'", e.args[0].span,  # type: ignore[attr-defined]
                                 help="move it within its own frame, or transform it first with .apply(...)")
                return T.ERROR
            return obj_t
        if isinstance(obj_t, T.RotationType):
            if attr == "to_quaternion":
                return T.QuaternionType()
            if attr == "inverse":
                return obj_t
            if not isinstance(ats[0], T.RotationType):
                self.diags.error("TYPE_MISMATCH", f"Rotation.then() needs a Rotation, found {ats[0]}", e.args[0].span)
                return T.ERROR
            return obj_t
        assert isinstance(obj_t, T.TransformType)
        if attr == "inverse":
            return T.TransformType(obj_t.dst, obj_t.src)
        other = ats[0]
        if attr == "then":
            if not isinstance(other, T.TransformType):
                self.diags.error("TYPE_MISMATCH", f".then() needs a Transform, found {other}", e.args[0].span)
                return T.ERROR
            if other.src is not obj_t.dst:
                self.diags.error(
                    "FRAME_MISMATCH",
                    f"cannot chain {obj_t} with {other}: the first ends in '{obj_t.dst.name}' "  # type: ignore[attr-defined]
                    f"but the second starts in '{other.src.name}'",  # type: ignore[attr-defined]
                    e.span, help="T_A_B.then(T_B_C) gives T_A_C; the middle frames must match (spec 6.4)",
                )
                return T.ERROR
            return T.TransformType(obj_t.src, other.dst)
        # apply
        if isinstance(other, T.SpatialType):
            if other.frame is not obj_t.src:
                self.diags.error("FRAME_MISMATCH", f"{obj_t} applies to values in '{obj_t.src.name}', but this "  # type: ignore[attr-defined]
                                 f"{other.kind.lower()} is in '{other.frame.name}'", e.args[0].span)  # type: ignore[attr-defined]
                return T.ERROR
            return T.SpatialType(other.kind, obj_t.dst)
        if not isinstance(other, T.FramedType):
            self.diags.error("TYPE_MISMATCH", f".apply() needs a Point, Vector, Direction, Wrench or Twist, "
                             f"found {other}", e.args[0].span)
            return T.ERROR
        if other.frame is not obj_t.src:
            self.diags.error(
                "FRAME_MISMATCH",
                f"{obj_t} applies to values in '{obj_t.src.name}', but this {other.geo} is in "  # type: ignore[attr-defined]
                f"'{other.frame.name}'", e.args[0].span,  # type: ignore[attr-defined]
            )
            return T.ERROR
        return T.FramedType(other.geo, obj_t.dst)

    def _infer_geom_binary(self, e: Binary, lt: T.Type, rt: T.Type) -> T.Type:
        op = e.op
        lf = lt if isinstance(lt, T.FramedType) else None
        rf = rt if isinstance(rt, T.FramedType) else None
        if op in ("+", "-") and lf and rf:
            if lf.frame is not rf.frame:
                self._frame_mismatch(e, lf, rf)
                return T.ERROR
            pair = (lf.geo, rf.geo)
            table = {
                ("+", ("Point", "Vector")): "Point", ("+", ("Vector", "Point")): "Point",
                ("+", ("Vector", "Vector")): "Vector",
                ("-", ("Point", "Point")): "Vector", ("-", ("Point", "Vector")): "Point",
                ("-", ("Vector", "Vector")): "Vector",
            }
            res = table.get((op, pair))
            if res is None:
                hint = {("+", ("Point", "Point")): "adding two points has no meaning; subtract them to get the "
                        "vector between them"}.get((op, pair), "convert directions to vectors by multiplying "
                                                   "by a length, e.g. dir * 50 mm")
                self.diags.error("GEOMETRY_INVALID", f"cannot {'add' if op == '+' else 'subtract'} {lt} and {rt}",
                                 e.span, help=hint)
                return T.ERROR
            return T.FramedType(res, lf.frame)
        if op in ("*", "/"):
            f, q = (lf, rt) if lf else (rf, lt)
            if op == "/" and not lf:
                self.diags.error("TYPE_MISMATCH", f"cannot divide by {rt}", e.span)
                return T.ERROR
            if f is not None and isinstance(q, T.QType):
                if f.geo == "Vector" and q.is_plain_scalar:
                    return f
                if f.geo == "Direction" and op == "*" and q.dim == units.dim(L=1) and q.kind is None:
                    return T.FramedType("Vector", f.frame)
            self.diags.error("TYPE_MISMATCH", f"cannot use '{op}' with {lt} and {rt}", e.span,
                             help="vectors scale by plain numbers; a direction times a length gives a vector")
            return T.ERROR
        self.diags.error("TYPE_MISMATCH", f"'{op}' is not defined for {lt} and {rt}", e.span)
        return T.ERROR

    def _param_span(self, sym: Symbol, pname: str) -> Span:
        for p in sym.node.params:  # type: ignore[attr-defined]
            if p.name == pname:
                return p.span
        return sym.node.name_span  # type: ignore[attr-defined]

    def _bind_args(self, sym: Symbol, e: Call, arg_types: list[T.Type]):
        """Return [(Arg|None, Type)] aligned with sym.params, or None on error."""
        slots: list[tuple[Arg | None, T.Type]] = [(None, T.ERROR)] * len(sym.params)
        names = [p[0] for p in sym.params]
        ok = True
        pos = 0
        for arg, at in zip(e.args, arg_types):
            if arg.name is None:
                if pos >= len(names):
                    self.diags.error("ARGUMENT_COUNT", f"{sym.name} takes {len(names)} argument(s)", arg.span)
                    ok = False
                    continue
                slots[pos] = (arg, at)
                pos += 1
            else:
                if arg.name not in names:
                    self.diags.error("ARGUMENT_UNKNOWN", f"{sym.name} has no parameter '{arg.name}'", arg.span)
                    ok = False
                    continue
                i = names.index(arg.name)
                if slots[i][0] is not None:
                    self.diags.error("ARGUMENT_DUPLICATE", f"parameter '{arg.name}' given twice", arg.span)
                    ok = False
                    continue
                slots[i] = (arg, at)
        for i, (name, ptype, default) in enumerate(sym.params):
            if slots[i][0] is None and default is None:
                self.diags.error("ARGUMENT_MISSING", f"missing argument '{name}' for {sym.name}", e.span)
                ok = False
        return slots if ok else None

    def _infer_unwrap(self, e: Call, ctx: Ctx) -> T.Type:
        """unwrap_provenance(x, reason: "…") (spec 7.7): x's provenance stops here; an Inferred step is recorded.
        x is checked under its own dependency owner, so its sources do not flow into the result."""
        self.node_types[id(e.callee)] = BuiltinRef("unwrap_provenance")
        positional = [a for a in e.args if a.name is None]
        reason = next((a for a in e.args if a.name == "reason"), None)
        if len(positional) != 1 or any(a.name not in (None, "reason") for a in e.args):
            self.diags.error("ARGUMENT_COUNT", 'write unwrap_provenance(value, reason: "why this is acceptable")', e.span)
            return T.ERROR
        if reason is None or not isinstance(reason.value, TextLit) or not reason.value.value.strip():
            self.diags.error("PROVENANCE_SOURCE_MISSING", "unwrap_provenance() needs a reason written in the code",
                             e.span, help='e.g. unwrap_provenance(x, reason: "bench value reviewed by hand")')
            return T.ERROR
        owner = ctx.owner
        cut = Symbol("unwrap", "unwrap", e, False, ctx.scope,
                     (owner.qualified if owner else "<annotation>") + " (unwrapped)")
        t = self.infer(positional[0].value, Ctx(ctx.scope, cut, ctx.locals, ctx.user_fn, ctx.local_fns))
        if owner is not None:
            self.provenance.setdefault(owner, []).append(("inferred", f"unwrapped: {reason.value.value}", e.span))
        return t

    def _infer_provenance(self, name: str, e: Call, ats: list[T.Type], ctx: Ctx) -> T.Type:
        """synthetic(x), catalog(x, source: "..."), measured(x, source: "..."): mark where a value came from.
        The value and its type pass through unchanged; the source is recorded for dependency tracking."""
        positional = [(a, t) for a, t in zip(e.args, ats) if a.name is None]
        named = {a.name: (a, t) for a, t in zip(e.args, ats) if a.name is not None}
        spec = PROVENANCE_MARKERS[name]
        required, optional, usage = spec
        bad = [n for n in named if n not in required and n not in optional]
        if len(positional) != 1 or bad:
            self.diags.error("ARGUMENT_COUNT", f"write {usage}", e.span)
            return T.ERROR
        texts: dict[str, str] = {}
        for key in required + tuple(k for k in ("from",) if k in optional and k in named):
            arg = named.get(key, (None, None))[0]
            if arg is None or not isinstance(arg.value, TextLit) or not arg.value.value.strip():
                self.diags.error("PROVENANCE_SOURCE_MISSING", f"{name}() needs {key}: written in the code, e.g. {usage}",
                                 e.span)
                return T.ERROR
            texts[key] = arg.value.value
        kind = name
        if name == "fitted":
            if texts["from"] not in FITTED_FROM:
                self.diags.error("PROVENANCE_SOURCE_MISSING", f"fitted(from: …) is one of {', '.join(FITTED_FROM)}",
                                 named["from"][0].span)
                return T.ERROR
            kind = f"fitted:{texts['from']}"
        if "at" in named and not isinstance(named["at"][1], T.QType):
            self.diags.error("TYPE_MISMATCH", "catalog(at: …) states an operating condition as a quantity, e.g. at: 7.4 V",
                             named["at"][0].span)
            return T.ERROR
        if ctx.owner is not None:
            label = texts.get("source") or texts.get("rule") or ctx.owner.qualified
            if "at" in named:
                at = named["at"][0].value
                label += f" (at {at.span.source.text[at.span.start:at.span.end]})"
            self.provenance.setdefault(ctx.owner, []).append((kind, label, e.span))
        return positional[0][1]

    def _infer_spatial(self, name: str, e: Call, ats: list[T.Type]) -> T.Type:
        """quaternion(...), euler(...), wrench(...), twist(...) (spec 6.4-6.5)."""
        params = SPATIAL_BUILTINS[name]
        names = [p for p, _ in params]
        got: dict[str, tuple[Arg, T.Type]] = {}
        pos = 0
        for arg, at in zip(e.args, ats):
            key = arg.name
            if key is None:
                if pos >= len(names):
                    self.diags.error("ARGUMENT_COUNT", f"{name}() takes at most {len(names)} arguments", arg.span)
                    return T.ERROR
                key = names[pos]
                pos += 1
            if key not in names or key in got:
                self.diags.error("ARGUMENT_UNKNOWN" if key not in names else "ARGUMENT_DUPLICATE",
                                 f"{name}() parameters are: {', '.join(names)}", arg.span)
                return T.ERROR
            got[key] = (arg, at)
        missing = [p for p, req in params if req and p not in got]
        if missing:
            self.diags.error("ARGUMENT_MISSING", f"{name}() is missing: {', '.join(missing)}", e.span,
                             help=EULER_HELP if name == "euler" and "convention" in missing else None)
            return T.ERROR
        if any(T.is_error(t) for _, t in got.values()):
            return T.ERROR
        if name == "quaternion":
            ok = all([self._want_q(got[c], T.SCALAR, name, c) for c in ("w", "x", "y", "z")])
            if "normalize" in got and not isinstance(got["normalize"][1], T.BoolType):
                self.diags.error("TYPE_MISMATCH", "normalize: is true or false", got["normalize"][0].span)
                ok = False
            return T.QuaternionType() if ok else T.ERROR
        if name == "euler":
            carg, _ = got["convention"]
            from . import spatial
            if not (isinstance(carg.value, TextLit) and spatial.parse_convention(carg.value.value)):
                self.diags.error("EULER_CONVENTION_INVALID", "an Euler rotation needs a named convention written in "
                                 "the code", carg.span, help=EULER_HELP)
                return T.ERROR
            return T.RotationType() if self._want_three(got["angles"], T.ANGLE, name, "angles") else T.ERROR
        if name in ("timestamp", "clock_map", "measurement"):
            return self._infer_time_ctor(name, got)
        about_arg, about_t = got["about"]
        if not (isinstance(about_t, T.FramedType) and about_t.geo == "Point"):
            self.diags.error("TYPE_MISMATCH", f"{name}(): 'about' is the Point the {name} is taken about, "
                             f"found {about_t}", about_arg.span,
                             help="e.g. about: point(0 mm, 0 mm, 0 mm, frame: base)")
            return T.ERROR
        torque = T.QType(units.dim(M=1, L=2, T=-2), units.TORQUE)
        if name == "wrench":
            ok = all([self._want_three(got["force"], T.QType(units.dim(M=1, L=1, T=-2)), name, "force"),
                      self._want_three(got["moment"], torque, name, "moment")])
            return T.SpatialType("Wrench", about_t.frame) if ok else T.ERROR
        ok = all([self._want_three(got["angular"], T.QType(units.dim(T=-1), units.ANGULAR_VELOCITY), name, "angular"),
                  self._want_three(got["linear"], T.QType(units.dim(L=1, T=-1)), name, "linear")])
        return T.SpatialType("Twist", about_t.frame) if ok else T.ERROR

    def _want_clock(self, b: tuple, fn: str, pname: str) -> Symbol | None:
        arg, at = b
        if isinstance(at, ClockRef):
            return at.sym
        self.diags.error("TYPE_MISMATCH", f"{fn}(): '{pname}' must be a clock, found {at}", arg.span,
                         help="declare one with `clock board;` and name it here")
        return None

    def _infer_time_ctor(self, name: str, got: dict) -> T.Type:
        time = T.QType(units.dim(T=1))
        if name == "timestamp":
            ok = self._want_q(got["time"], time, name, "time")
            clk = self._want_clock(got["clock"], name, "clock")
            return T.TimestampType(clk) if ok and clk is not None else T.ERROR
        if name == "clock_map":
            a = self._want_clock(got["from"], name, "from")
            b = self._want_clock(got["to"], name, "to")
            ok = self._want_q(got["offset"], time, name, "offset")
            if "drift" in got:
                ok = self._want_q(got["drift"], T.SCALAR, name, "drift") and ok
            if a is not None and a is b:
                self.diags.error("TYPE_MISMATCH", "a clock mapping connects two different clocks", got["to"][0].span)
                return T.ERROR
            return T.ClockMapType(a, b) if ok and a is not None and b is not None else T.ERROR
        # measurement
        varg, vt = got["value"]
        if not isinstance(vt, T.QType):
            self.diags.error("TYPE_MISMATCH", f"measurement(): 'value' must be a quantity, found {vt}", varg.span)
            return T.ERROR
        if vt.tol:
            self.diags.error("TYPE_MISMATCH", "a measured value carries its uncertainty in sigma: or bound:, not a "
                             "design tolerance", varg.span, notes=["design tolerances and measurement uncertainty are "
                                                                   "different things (spec 6.7)"])
            return T.ERROR
        aarg, att = got["at"]
        if not isinstance(att, T.TimestampType):
            self.diags.error("TYPE_MISMATCH", f"measurement(): 'at' must be a Timestamp, found {att}", aarg.span,
                             help="e.g. at: timestamp(12.5 s, clock: board)")
            return T.ERROR
        for key in ("sensor", "calibration"):
            karg, kt = got[key]
            if not isinstance(kt, T.TextType):
                self.diags.error("TYPE_MISMATCH", f"measurement(): '{key}' is text, e.g. "
                                 f'{key}: "{"shoulder encoder" if key == "sensor" else "cal-2026-11-02"}"', karg.span)
                return T.ERROR
        given = [k for k in ("sigma", "bound") if k in got]
        if len(given) != 1:
            self.diags.error("MEASUREMENT_UNCERTAINTY_INVALID",
                             "a measurement needs exactly one uncertainty: sigma: (one standard deviation, a statistical "
                             "statement) or bound: (a guaranteed ± interval)", got["value"][0].span)
            return T.ERROR
        uarg, ut = got[given[0]]
        if not self._want_q((uarg, ut), vt.widened(), "measurement", given[0]):
            return T.ERROR
        return T.MeasurementType(vt.widened(), att.clock)

    def _infer_time_binary(self, e: Binary, lt: T.Type, rt: T.Type) -> T.Type:
        def dur(t: T.Type) -> bool:
            return isinstance(t, T.QType) and t.dim == units.dim(T=1) and t.kind is None

        if isinstance(lt, T.TimestampType) and isinstance(rt, T.TimestampType):
            if lt.clock is not None and rt.clock is not None and lt.clock is not rt.clock:
                self.diags.error("CLOCK_MISMATCH", f"{lt} and {rt} are on different clocks", e.span,
                                 help=f"map one onto the other first, e.g. clock_map(from: {rt.clock.name}, "  # type: ignore[attr-defined]
                                      f"to: {lt.clock.name}, offset: …).apply(t) (spec 6.6)")  # type: ignore[attr-defined]
                return T.ERROR
            if e.op == "-":
                return T.QType(units.dim(T=1))
            if e.op in ("<", "<=", ">", ">=", "==", "!="):
                return T.BOOL
            self.diags.error("TYPE_MISMATCH", "two timestamps cannot be added; subtract them to get a Time", e.span)
            return T.ERROR
        if isinstance(lt, T.TimestampType) and e.op in ("+", "-") and dur(rt):
            return lt
        if isinstance(rt, T.TimestampType) and e.op == "+" and dur(lt):
            return rt
        self.diags.error("TYPE_MISMATCH", f"'{e.op}' is not defined for {lt} and {rt}", e.span,
                         help="a Time can be added to or subtracted from a Timestamp; two Timestamps on one clock "
                              "subtract to a Time")
        return T.ERROR

    def _want_three(self, b: tuple, want: T.QType, fn: str, pname: str) -> bool:
        """A list of three quantities of the wanted kind (x, y, z components)."""
        arg, at = b
        if not isinstance(at, T.ArrayType) or not isinstance(at.elem, T.QType):
            self.diags.error("TYPE_MISMATCH", f"{fn}(): '{pname}' is a list of three {want}s, e.g. [x, y, z]; "
                             f"found {at}", arg.span)
            return False
        problem = T.assignable(at.elem, want)
        if problem:
            self.diags.error(problem[0], f"{fn}(): '{pname}': {problem[1]}", arg.span)
            return False
        if isinstance(arg.value, ArrayLit) and len(arg.value.items) != 3:
            self.diags.error("TYPE_MISMATCH", f"{fn}(): '{pname}' needs exactly 3 values (x, y, z), "
                             f"found {len(arg.value.items)}", arg.span)
            return False
        return True

    def _infer_text(self, e: Call, ats: list[T.Type]) -> T.Type:
        """text(value) or text(value, unit: "mm", digits: 1): a value written out as Text (roadmap item 15)."""
        usage = 'write text(value), or text(value, unit: "mm", digits: 1) (decimals) or significant: 4'
        pos = [(a, t) for a, t in zip(e.args, ats) if a.name is None]
        named = {a.name: (a, t) for a, t in zip(e.args, ats) if a.name is not None}
        if "exact" in named:  # text(x, exact: true): a plain number written so parse_number reads it back exactly
            ea, et = named["exact"]
            if len(pos) != 1 or len(named) != 1 or not isinstance(ea.value, BoolLit) or not ea.value.value:
                self.diags.error("ARGUMENT_COUNT", "write text(x, exact: true), with nothing else", e.span)
                return T.ERROR
            t = pos[0][1]
            if T.is_error(t):
                return T.ERROR
            if not (isinstance(t, T.QType) and t.dim == units.DIMLESS and t.kind is None and not t.tol):
                self.diags.error("TYPE_MISMATCH", f"text(x, exact: true) writes a plain number, not {t}", pos[0][0].span)
                return T.ERROR
            return T.TEXT
        if len(pos) != 1 or any(n not in ("unit", "digits", "significant") for n in named) \
                or ("digits" in named and "significant" in named):
            self.diags.error("ARGUMENT_COUNT", usage, e.span)
            return T.ERROR
        arg, t = pos[0]
        if T.is_error(t):
            return T.ERROR
        if not isinstance(t, (T.QType, T.BoolType, T.TextType, T.EnumType)):
            self.diags.error("TYPE_MISMATCH", f"text() writes out numbers, quantities, Bool and enum values, not {t}",
                             arg.span)
            return T.ERROR
        if "unit" in named:
            ua, _ = named["unit"]
            if not isinstance(t, T.QType) or t.integer:
                self.diags.error("TYPE_MISMATCH", f"unit: only applies to quantities, not {t}", ua.span)
                return T.ERROR
            if not isinstance(ua.value, TextLit):
                self.diags.error("TYPE_MISMATCH", 'unit: is written as text in quotes, e.g. unit: "mm"', ua.span)
                return T.ERROR
            u = units.parse(ua.value.value)
            if u is None:
                self.diags.error("UNIT_UNKNOWN", f"unknown unit {ua.value.value!r}", ua.span,
                                 help='e.g. unit: "mm", unit: "deg/s" or unit: "N*m"')
                return T.ERROR
            if u.dim != t.dim:
                self.diags.error("TYPE_UNIT_MISMATCH", f"a {t.with_tol(False)} cannot be shown in {ua.value.value} "
                                 f"({units.describe_dim(u.dim)})", ua.span)
                return T.ERROR
            self.text_units[id(e)] = u
        if "significant" in named:
            sa, _ = named["significant"]
            v = sa.value
            if not (isinstance(v, NumberLit) and v.is_int and 1 <= v.value <= 12):
                self.diags.error("TYPE_MISMATCH", "significant: must be a whole number from 1 to 12 written in the "
                                 "code, e.g. significant: 4", sa.span)
                return T.ERROR
            if not isinstance(t, T.QType):
                self.diags.error("TYPE_MISMATCH", f"significant: only applies to numbers, not {t}", sa.span)
                return T.ERROR
        if "digits" in named:
            da, _ = named["digits"]
            v = da.value
            if not (isinstance(v, NumberLit) and v.is_int and 0 <= v.value <= 12):
                self.diags.error("TYPE_MISMATCH", "digits: must be a whole number from 0 to 12 written in the code, "
                                 "e.g. digits: 2", da.span)
                return T.ERROR
            if not isinstance(t, T.QType):
                self.diags.error("TYPE_MISMATCH", f"digits: only applies to numbers, not {t}", da.span)
                return T.ERROR
        return T.TEXT

    def _infer_atan2(self, e: Call, ats: list[T.Type]) -> T.Type:
        """atan2(y, x): the angle of the point (x, y), from two quantities of one dimension."""
        if any(a.name is not None for a in e.args) or len(e.args) != 2:
            self.diags.error("ARGUMENT_COUNT", "atan2() takes two positional arguments, y then x: atan2(dy, dx)",
                             e.span)
            return T.ERROR
        y, x = ats
        if T.is_error(y) or T.is_error(x):
            return T.ERROR
        if not (isinstance(y, T.QType) and isinstance(x, T.QType)) or y.dim != x.dim:
            self.diags.error("TYPE_UNIT_MISMATCH", f"atan2() needs two quantities of the same dimension, found {y} "
                             f"and {x}", e.span, help="e.g. atan2(30 mm, 40 mm) or atan2(0.6, 0.8)")
            return T.ERROR
        return T.QType(units.DIMLESS, units.ANGLE, y.tol or x.tol)

    def _infer_builtin(self, name: str, e: Call, ats: list[T.Type]) -> T.Type:
        if any(a.name is not None for a in e.args) or len(e.args) != 1:
            self.diags.error("ARGUMENT_COUNT", f"{name}() takes exactly one positional argument", e.span)
            return T.ERROR
        t = ats[0]
        if T.is_error(t):
            return T.ERROR
        span = e.args[0].span
        if isinstance(t, T.TypeParam) and t.bound == "quantity" and name in ("abs", "nominal", "upper", "lower"):
            return t
        if not isinstance(t, T.QType):
            self.diags.error("TYPE_MISMATCH", f"{name}() needs a quantity, found {t}", span)
            return T.ERROR
        if name in ("nominal", "upper", "lower"):
            return t.with_tol(False)
        if name == "abs":
            return T.QType(t.dim, None, t.tol, t.integer) if t.kind in units.DIRECTIONS else t  # a size: no sign
        if name in ("round", "floor", "ceil"):
            if not t.is_plain_scalar:
                self.diags.error("TYPE_MISMATCH", f"{name}() takes a plain number, found {t.with_tol(False)}", span,
                                 help="divide by a unit first, e.g. round(length / 1 mm)")
                return T.ERROR
            if t.tol:
                self.diags.error("TOLERANCE_DROPPED", f"{name}() of a toleranced value has no single answer", span,
                                 help=f"write {name}(nominal(x)) to round the nominal value")
                return T.ERROR
            return T.INT
        if name == "sqrt":
            half = units.dim_half(t.dim)
            if half is None:
                self.diags.error("TYPE_UNIT_MISMATCH", f"sqrt of {t} has no physical dimension", span)
                return T.ERROR
            return T.QType(half, None, t.tol)
        if name == "cbrt":
            third = units.dim_third(t.dim)
            if third is None:
                self.diags.error("TYPE_UNIT_MISMATCH", f"cbrt of {t} has no physical dimension", span,
                                 help="a cube root of a volume is a length; divide by a unit first for other values")
                return T.ERROR
            return T.QType(third, None, t.tol)
        if name in ("asin", "acos", "atan", "exp", "ln", "log", "log10"):
            if t.dim != units.DIMLESS or t.kind is not None:
                self.diags.error(
                    "TYPE_KIND_MISMATCH", f"{name}() needs a plain number, found {t.with_tol(False)}", span,
                    help=f"divide by a unit first, e.g. {name}(p / 1 bar)" if name in ("exp", "ln", "log", "log10")
                    else "e.g. asin(0.5), or asin(opposite / hypotenuse)")
                return T.ERROR
            return T.QType(units.DIMLESS, units.ANGLE if name in ("asin", "acos", "atan") else None, t.tol)
        if name in ("sin", "cos", "tan", "radians"):
            if t.kind != units.ANGLE:
                self.diags.error(
                    "TYPE_KIND_MISMATCH", f"{name}() needs an Angle, found {t.with_tol(False)}", span,
                    help="write the angle with a unit, e.g. `30 deg`",
                )
                return T.ERROR
            return T.QType(units.DIMLESS, None, t.tol)
        if name in KIND_CONSTRUCTORS:
            kind = KIND_CONSTRUCTORS[name]
            target = next(T.QType(d, k) for d, k in units.QUANTITY_TYPES.values() if k == kind)
            if t.dim != target.dim:
                self.diags.error("TYPE_UNIT_MISMATCH", f"{name}() expects {units.describe_dim(target.dim)}, "
                                 f"found {t.with_tol(False)}", span)
                return T.ERROR
            if t.kind not in (None, kind):
                self.diags.error(
                    "TYPE_KIND_MISMATCH",
                    f"{name}() cannot reinterpret {t.with_tol(False)} as {target}", span,
                    notes=["kind constructors validate dimensionless-of-kind values; they do not convert one "
                           "kind into another (spec 6.2)"],
                )
                return T.ERROR
            return T.QType(target.dim, kind, t.tol)
        raise AssertionError(name)  # pragma: no cover


# Names often given to a standard module, and the module: an undefined one is most likely a missing import.
STD_ALIASES = {"test": "std.test", "cad": "std.cad", "fea": "std.fea", "cfd": "std.cfd", "mat": "std.material",
               "asm": "std.assembly", "space": "std.space", "cnc": "std.cnc", "kin": "std.kinematics"}


def check(program: "Program", resolving: bool = False, choices_data: dict | None = None) -> Checker:
    ck = Checker(program)
    ck.limits = dict(program.entry.package.limits) if program.entry is not None else {}
    ck.resolving = resolving
    ck.choices_data = choices_data or {}
    return ck.run()


def _carries_tol(t) -> bool:
    """Does a value of this type hold a toleranced quantity anywhere inside it?"""
    if isinstance(t, T.QType):
        return t.tol
    if isinstance(t, (T.ArrayType, T.OptionType)):
        return _carries_tol(t.elem)
    if isinstance(t, T.ResultType):
        return _carries_tol(t.ok) or _carries_tol(t.err)
    if isinstance(t, T.RecordType):
        return any(_carries_tol(ft) for _, ft in t.fields)
    return False


def _map_key(t) -> bool:
    """Text, Int or an enum: the types a map can be keyed by."""
    return isinstance(t, T.TextType) or (isinstance(t, T.EnumType) and not has_data(t)) or (
        isinstance(t, T.QType) and t.integer)


def unify(a: T.Type, b: T.Type) -> T.Type | None:
    """The common type of two values that may meet in one place (if branches, match arms, list items),
    or None. Fills in unknown Option/Result parts (from a bare `none`, ok(x) or err(e))."""
    if isinstance(a, T.QType) and isinstance(b, T.QType):
        if a.dim != b.dim:
            return None
        kind, err = T.kind_merge(a, b)
        return None if err else T.join_q(a, b, kind)
    if isinstance(a, T.AssemblyType) and isinstance(b, T.AssemblyType):
        return T.AssemblyType(a.ids | b.ids)  # assemblies of different parts are still assemblies (a list of them)
    if isinstance(a, T.InstanceType) and isinstance(b, T.InstanceType):
        # a list of instances (or an if of two) has no one id: an item taken from it is looked at when it runs
        return a if a.id == b.id else T.InstanceType(a.part, "")
    if isinstance(a, T.OptionType) and isinstance(b, T.OptionType):
        if a.elem is None or b.elem is None:
            return a if a.elem is not None else b
        e = unify(a.elem, b.elem)
        return None if e is None else T.OptionType(e)
    if isinstance(a, T.ResultType) and isinstance(b, T.ResultType):
        parts = []
        for x, y in ((a.ok, b.ok), (a.err, b.err)):
            if x is None or y is None:
                parts.append(x if x is not None else y)
                continue
            u = unify(x, y)
            if u is None:
                return None
            parts.append(u)
        return T.ResultType(parts[0], parts[1])
    if isinstance(a, T.JointVectorType) and isinstance(b, T.JointVectorType):
        return a if a == b else (T.ArrayType(T.ANGLE) if a.plain and b.plain else None)
    if isinstance(a, T.JointVectorType):
        if not a.plain:
            return None
        a = T.ArrayType(T.ANGLE)
    if isinstance(b, T.JointVectorType):
        if not b.plain:
            return None
        b = T.ArrayType(T.ANGLE)
    if isinstance(a, T.ArrayType) and isinstance(b, T.ArrayType):
        e = unify(a.elem, b.elem)
        return None if e is None else T.ArrayType(e)
    if isinstance(a, T.RecordType) and isinstance(b, T.RecordType):
        if a.decl is not b.decl:
            return None
        if not a.targs:
            return a
        fields = []
        for (n, x), (_, y) in zip(a.fields, b.fields):
            u = unify(x, y)
            if u is None:
                return None
            fields.append((n, u))
        targs = []
        for x, y in zip(a.targs, b.targs):
            if isinstance(x, T.Type) and isinstance(y, T.Type):
                u = unify(x, y)
                if u is None:
                    return None
                targs.append(u)
            elif x is y:
                targs.append(x)
            else:
                return None  # two different frames
        return T.RecordType(a.decl, tuple(fields), tuple(targs))
    return a if same_type(a, b) else None


def same_type(a: T.Type, b: T.Type) -> bool:
    """Structural equality for non-quantity types (records and enums compare by declaration)."""
    if isinstance(a, T.FnType) or isinstance(b, T.FnType):  # each parameter and the result exactly
        return (isinstance(a, T.FnType) and isinstance(b, T.FnType) and len(a.params) == len(b.params)
                and all(x == y if isinstance(x, T.QType) else same_type(x, y)
                        for x, y in zip(a.params + (a.ret,), b.params + (b.ret,))))
    if isinstance(a, T.RecordType) and isinstance(b, T.RecordType):
        return a.decl is b.decl and (not a.targs or unify(a, b) is not None)
    if isinstance(a, T.EnumType) and isinstance(b, T.EnumType):
        return a.decl is b.decl
    if isinstance(a, T.FramedType) and isinstance(b, T.FramedType):
        return a.geo == b.geo and a.frame is b.frame
    if isinstance(a, T.TransformType) and isinstance(b, T.TransformType):
        return a.src is b.src and a.dst is b.dst
    if isinstance(a, T.JointType) and isinstance(b, T.JointType):
        return True  # joint names are tracked per array item, not in the element type
    if isinstance(a, T.RobotType) and isinstance(b, T.RobotType):
        return a.base is b.base
    if isinstance(a, T.ElecPartType) and isinstance(b, T.ElecPartType):
        return True
    if isinstance(a, T.OpaqueType) and isinstance(b, T.OpaqueType):
        return a.kind == b.kind
    if isinstance(a, T.ZoneType) and isinstance(b, T.ZoneType):
        return a.frame is b.frame
    if isinstance(a, T.TrajectoryType) and isinstance(b, T.TrajectoryType):
        return a.base is b.base
    if isinstance(a, T.SpatialType) and isinstance(b, T.SpatialType):
        return a.kind == b.kind and a.frame is b.frame
    if isinstance(a, T.TimestampType) and isinstance(b, T.TimestampType):
        return a.clock is b.clock or a.clock is None or b.clock is None
    if isinstance(a, T.ClockMapType) and isinstance(b, T.ClockMapType):
        return a.src is b.src and a.dst is b.dst
    if isinstance(a, T.MeasurementType) and isinstance(b, T.MeasurementType):
        return (isinstance(a.elem, T.QType) and isinstance(b.elem, T.QType) and a.elem.dim == b.elem.dim
                and (a.clock is b.clock or a.clock is None or b.clock is None))
    if isinstance(a, T.JointVectorType) and isinstance(b, T.JointVectorType):
        return a.base is b.base and a.names == b.names
    if isinstance(a, T.PartType) and isinstance(b, T.PartType):
        return True  # a declared `Part` accepts any part; features are tracked on the value
    if isinstance(a, T.AssemblyType) and isinstance(b, T.AssemblyType):
        return True  # a declared `Assembly` accepts any assembly; its instances are tracked on the value
    if isinstance(a, T.InstanceType) and isinstance(b, T.InstanceType):
        return True  # instances of different parts can share a list; each keeps its own id and features
    if isinstance(a, T.OpaqueType) and isinstance(b, T.OpaqueType) and a.kind == b.kind == "ComponentParam":
        return True  # parameters of one component share a list; each keeps its own name
    if isinstance(a, T.SeriesType) and isinstance(b, T.SeriesType):
        return True  # series of a plot share a list; viz.plot checks their units
    if isinstance(a, T.SensorStreamType) and isinstance(b, T.SensorStreamType):
        return True  # streams share a list; whoever uses it (e.g. est.kalman) checks units and clocks
    if isinstance(a, T.ArrayType) and isinstance(b, T.ArrayType):
        if isinstance(a.elem, T.QType) and isinstance(b.elem, T.QType):
            return a.elem.dim == b.elem.dim
        return same_type(a.elem, b.elem)
    if isinstance(a, (T.OptionType, T.ResultType)) and type(a) is type(b):
        return unify(a, b) is not None
    return type(a) is type(b) and a == b


def _directed(a: T.QType, b: T.QType, kind):
    """The kind of a * b or a / b when either is measured along a direction (item 192a): a down-positive speed
    times a time is a down-positive length. Two directed values give an undirected one (their signs multiply)."""
    da, db = a.kind in units.DIRECTIONS, b.kind in units.DIRECTIONS
    if da and not db and b.kind is None:
        return a.kind
    if db and not da and a.kind is None:
        return b.kind
    if da and db:
        return None
    return kind


# An Angle multiplied by 180/pi or pi/180 written out (item 192b): the angle already carries its unit.
def _degree_factor(f: float) -> bool:
    return f > 0 and (abs(f / (180 / math.pi) - 1) < 0.003 or abs(f / (math.pi / 180) - 1) < 0.003)


def _scale_of(e) -> float:
    return _node_scale(e) if isinstance(e, Binary) and e.op in ("*", "/") else 1.0


def _node_scale(e) -> float:
    """The product of the literal numbers a product or quotient multiplies and divides by (1 when none)."""
    r = _literal_value(e.right)
    if r is not None:
        return _scale_of(e.left) * r if e.op == "*" else (1.0 if r == 0 else _scale_of(e.left) / r)
    l = _literal_value(e.left)
    if l is not None and e.op == "*":
        return l * _scale_of(e.right)
    return 1.0


def _literal_value(e):
    if isinstance(e, NumberLit):
        return float(e.value)
    if isinstance(e, Unary) and e.op == "-":
        v = _literal_value(e.operand)
        return None if v is None else -v
    if isinstance(e, Binary) and e.op in ("*", "/"):
        a, b = _literal_value(e.left), _literal_value(e.right)
        if a is None or b is None or (e.op == "/" and b == 0):
            return None
        return a * b if e.op == "*" else a / b
    return None


def _near_pi(v) -> int:
    """k when an angle written in radians is within 0.1% of k*pi/2 (k from 1 to 8) without being equal to it: a
    rounded pi (3.1416, 1.5708, 6.28); 0 otherwise (item 192c)."""
    if not isinstance(v, (int, float)) or v <= 0:
        return 0
    k = math.floor(v / (math.pi / 2) + 0.5)
    exact = k * math.pi / 2
    return k if 1 <= k <= 8 and 0 < abs(v - exact) < 0.001 * exact else 0

# a unit a million times another that differs only by the shift key, with what it is in words
_SHIFTED = {"Mm": ("mm", "a million metres"), "Ms": ("ms", "a million seconds"), "MA": ("mA", "a million amps")}


def _writes_unit(text: str, unit: str) -> bool:
    """Whether a source gives a number in this unit somewhere (compiler/src/checker.dp's writes_unit)."""
    return re.search(rf"[0-9 \[]{unit}(?![A-Za-z0-9_])", text) is not None


def _split_literal(text: str) -> tuple[str, str]:
    """A quantity literal's number and unit as written: "0.004 m" -> ("0.004", "m"), "1e-3mm" -> ("1e-3", "mm")."""
    i = 0
    while i < len(text) and (text[i].isdigit() or text[i] in "._"):
        i += 1
    if i < len(text) and text[i] in "eE":
        j = i + 1
        if j < len(text) and text[j] in "+-":
            j += 1
        if j < len(text) and text[j].isdigit():
            i = j
            while i < len(text) and text[i].isdigit():
                i += 1
    return text[:i], text[i:].strip()
