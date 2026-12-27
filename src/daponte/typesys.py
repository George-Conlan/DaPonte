"""Static types for the core language (spec Section 5)."""

from __future__ import annotations

from dataclasses import dataclass

from . import units
from .units import DIMLESS, Dim


class Type:
    def name(self) -> str:  # pragma: no cover - overridden
        raise NotImplementedError

    def __str__(self) -> str:
        return self.name()


@dataclass(frozen=True)
class QType(Type):
    """A physical quantity: dimension, optional semantic kind, toleranced flag."""

    dim: Dim
    kind: str | None = None
    tol: bool = False
    # Int (spec 5.1): a whole, dimensionless number with checked overflow. An Int is usable
    # anywhere a Scalar is (it widens); a Scalar never silently becomes an Int.
    integer: bool = False

    def name(self) -> str:
        if self.integer:
            return "Int"
        base = units.type_name_for(self.dim, self.kind)
        return f"Toleranced<{base}>" if self.tol else base

    @property
    def is_plain_scalar(self) -> bool:
        return self.dim == DIMLESS and self.kind is None

    def with_tol(self, tol: bool) -> "QType":
        # a toleranced value is never an Int: its band covers values between whole numbers
        return QType(self.dim, self.kind, tol, self.integer and not tol)

    def widened(self) -> "QType":
        """The same type without the Int restriction (Int -> Scalar)."""
        return QType(self.dim, self.kind, self.tol)


@dataclass(frozen=True)
class BoolType(Type):
    def name(self) -> str:
        return "Bool"


@dataclass(frozen=True)
class TextType(Type):
    def name(self) -> str:
        return "Text"


@dataclass(frozen=True)
class ArrayType(Type):
    elem: Type

    def name(self) -> str:
        return f"Array<{self.elem}>"


@dataclass(frozen=True)
class FnType(Type):
    """fn(A, B) -> R: a function passed as a value (a parameter or a local constant)."""

    params: tuple
    ret: Type

    def name(self) -> str:
        return f"fn({', '.join(str(p) for p in self.params)}) -> {self.ret}"


@dataclass(frozen=True)
class DictType(Type):
    """Map<K, V> (roadmap item 171): keys are Text, Int or an enum's variants."""

    key: Type
    value: Type

    def name(self) -> str:
        return f"Map<{self.key}, {self.value}>"


@dataclass(frozen=True, eq=False)
class TypeParam(Type):
    """A type parameter of a generic function or record (spec 5.6), e.g. T or `Q: quantity`.
    Compared by identity: the T of one declaration is not the T of another."""

    pname: str
    bound: str  # "any" | "quantity"

    def name(self) -> str:
        return self.pname


class FrameParam:
    """A frame parameter `F: frame`; stands in for a frame symbol inside Point<F>, Transform<F, G>."""

    kind = "frame"

    def __init__(self, name: str) -> None:
        self.name = name
        self.qualified = name

    def __repr__(self) -> str:
        return f"FrameParam({self.name})"


@dataclass(frozen=True)
class OptionType(Type):
    """Option<T> (spec 5.4): a value that may be missing. elem is None for a bare `none` whose
    element type is not known yet; it takes its type from context."""

    elem: "Type | None"

    def name(self) -> str:
        return f"Option<{self.elem if self.elem is not None else '?'}>"


@dataclass(frozen=True)
class ResultType(Type):
    """Result<T, E> (spec 5.4): a success value of type T or a failure of type E.
    Either side may be None (unknown) for ok(x) or err(e) before context fixes it."""

    ok: "Type | None"
    err: "Type | None"

    def name(self) -> str:
        def show(t):
            return str(t) if t is not None else "?"

        return f"Result<{show(self.ok)}, {show(self.err)}>"


@dataclass(frozen=True)
class RecordType(Type):
    """A record value's type: its declaration plus the field types it was built with.

    Field types are per value so that a toleranced field keeps its tolerance
    (fields are tolerance-transparent, like function parameters).
    """

    decl: object  # checker.Symbol
    fields: tuple[tuple[str, "Type"], ...]
    targs: tuple = ()  # type arguments of a generic record, in parameter order

    def name(self) -> str:
        if self.targs:
            shown = ", ".join(getattr(a, "name", str(a)) if not isinstance(a, Type) else str(a) for a in self.targs)
            return f"{self.decl.name}<{shown}>"  # type: ignore[attr-defined]
        return self.decl.name  # type: ignore[attr-defined]

    def field(self, name: str) -> "Type | None":
        for n, t in self.fields:
            if n == name:
                return t
        return None


@dataclass(frozen=True)
class EnumType(Type):
    decl: object  # checker.Symbol

    def name(self) -> str:
        return self.decl.name  # type: ignore[attr-defined]


@dataclass(frozen=True)
class FramedType(Type):
    """Point<F>, Vector<F> (lengths) or Direction<F> (unit, dimensionless) in a named frame (spec 6.3)."""

    geo: str  # "Point" | "Vector" | "Direction"
    frame: object  # checker.Symbol of kind "frame"

    def name(self) -> str:
        return f"{self.geo}<{self.frame.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class RotationType(Type):
    def name(self) -> str:
        return "Rotation"


@dataclass(frozen=True)
class TimestampType(Type):
    """Timestamp<C> (spec 6.6): a time on clock C."""

    clock: object

    def name(self) -> str:
        return f"Timestamp<{self.clock.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class ClockMapType(Type):
    """ClockMap<A, B>: converts timestamps on clock A into timestamps on clock B."""

    src: object
    dst: object

    def name(self) -> str:
        return f"ClockMap<{self.src.name}, {self.dst.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class MeasurementType(Type):
    """Measurement<T> (spec 6.6). clock is None when not known statically (a declared Measurement<T>)."""

    elem: "Type"
    clock: object = None

    def name(self) -> str:
        return f"Measurement<{self.elem}>"


@dataclass(frozen=True)
class QuaternionType(Type):
    """A unit quaternion [w, x, y, z] (spec 6.4), validated when built."""

    def name(self) -> str:
        return "Quaternion"


@dataclass(frozen=True)
class SpatialType(Type):
    """Wrench<F> or Twist<F> (spec 6.5): angular and linear parts in frame F, about a reference point."""

    kind: str  # "Wrench" | "Twist"
    frame: object

    def name(self) -> str:
        return f"{self.kind}<{self.frame.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class JointVectorType(Type):
    """Joint angles for one robot (spec 6.5): ordered, named joints of that robot. Indexes like a list of
    angles, and `.elbow` names a joint. Passing it to a robot with other joints is an error."""

    base: object  # the robot's base frame symbol
    names: tuple
    kinds: tuple = ()  # per joint: "revolute" or "prismatic" (empty: all revolute)
    quantity: str = "position"  # "position" (angles/lengths) or "effort" (torques/forces)

    @property
    def plain(self) -> bool:
        """All revolute positions: usable as a plain list of angles."""
        return self.quantity == "position" and all(k == "revolute" for k in self.kinds)

    def member(self, joint: str) -> "Type":
        from . import units as _u

        k = self.kinds[self.names.index(joint)] if self.kinds else "revolute"
        if self.quantity == "effort":
            return QType(_u.dim(M=1, L=2, T=-2), _u.TORQUE) if k == "revolute" else QType(_u.dim(M=1, L=1, T=-2))
        return ANGLE if k == "revolute" else QType(_u.dim(L=1))

    def name(self) -> str:
        what = "JointEfforts" if self.quantity == "effort" else ("JointAngles" if self.plain else "JointValues")
        return f"{what}<{self.base.name}>({', '.join(self.names)})"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class TransformType(Type):
    """Transform<From, To>: maps coordinates in From into To (spec 6.4)."""

    src: object
    dst: object

    def name(self) -> str:
        return f"Transform<{self.src.name}, {self.dst.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class PartType(Type):
    """A CAD part (spec 9.2). The checker tracks which named features it has."""

    features: frozenset = frozenset()
    kinds: frozenset = frozenset()  # (feature name, kind) pairs: "bore", "pocket", "slot"
    material: str = ""  # assigned with mat.assign ("" = none yet)

    def kind_of(self, feature: str) -> str:
        return next((k for n, k in self.kinds if n == feature), "")

    def name(self) -> str:
        return "Part"


@dataclass(frozen=True)
class MaterialType(Type):
    """A material from std.material; `props` are the properties it has values for."""

    material: str
    props: frozenset = frozenset()

    def name(self) -> str:
        return f"Material({self.material})"


@dataclass(frozen=True)
class ViewType(Type):
    """A derived model view (spec 7.4): "collision" or "measured". Never usable as the design part."""

    view: str
    part: PartType

    def name(self) -> str:
        return f"{self.view.capitalize()}View"


@dataclass(frozen=True)
class InertiaType(Type):
    def name(self) -> str:
        return "Inertia"


# Members of opaque domain values, by OpaqueType.kind: {member: type}. Domains add their entries
# (e.g. std.mechanics' Workspace); the checker and evaluator read members through this table.
OPAQUE_MEMBERS: dict[str, dict[str, "Type"]] = {}


@dataclass(frozen=True)
class TreeType(Type):
    """A branching robot (std.kinematics): base frame, movable joint count and branch names when known."""

    base: object
    joints: int | None = None
    branches: tuple | None = None

    def name(self) -> str:
        return f"Tree<{self.base.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class SignalType(Type):
    """Signal<T, rate> (rate in Hz, part of the type) or, with rate None, the aperiodic Event<T> (spec 6.9)."""

    elem: Type
    rate: float | None

    def name(self) -> str:
        return f"Event<{self.elem}>" if self.rate is None else f"Signal<{self.elem}, {self.rate:g} Hz>"


@dataclass(frozen=True)
class ComponentType(Type):
    """A component (std.component) with the views it declares: ((view name, type), ...)."""

    component: str
    views: tuple = ()

    def name(self) -> str:
        return f"Component({self.component})"


@dataclass(frozen=True)
class MapType(Type):
    frame: object

    def name(self) -> str:
        return f"OccupancyMap<{self.frame.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class SeriesType(Type):
    """A plotted series (std.visualize); elem is None when its unit is only known from data."""

    elem: object = None

    def name(self) -> str:
        return "Series"


@dataclass(frozen=True)
class RunLogType(Type):
    """A run log (std.record), with the stream names its header declares."""

    streams: frozenset = frozenset()

    def name(self) -> str:
        return "RunLog"


@dataclass(frozen=True)
class EstimateType(Type):
    elem: Type
    clock: object

    def name(self) -> str:
        return f"Estimate<{self.elem}>"


@dataclass(frozen=True)
class CameraType(Type):
    frame: object

    def name(self) -> str:
        return f"Camera<{self.frame.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class MarkerPoseType(Type):
    frame: object
    calibrated: bool = False  # its score is a calibrated probability

    def name(self) -> str:
        return f"MarkerPose<{self.frame.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class SensorType(Type):
    """A sensor (std.sensor): what it measures and on which clock."""

    elem: Type
    clock: object

    def name(self) -> str:
        return f"Sensor<{self.elem}>"


@dataclass(frozen=True)
class SensorStreamType(Type):
    sensor: SensorType

    def name(self) -> str:
        return f"SensorStream<{self.sensor.elem}>"


@dataclass(frozen=True)
class SnapshotType(Type):
    """A board snapshot (std.pcb), with the IDs it was checked against."""

    board: str
    mounting: frozenset = frozenset()
    components: frozenset = frozenset()

    def name(self) -> str:
        return f"BoardSnapshot({self.board})"


@dataclass(frozen=True)
class DistributionType(Type):
    """A probability distribution over a quantity (std.scenario)."""

    elem: Type

    def name(self) -> str:
        return f"Distribution<{self.elem}>"


@dataclass(frozen=True)
class LinkType(Type):
    """A robot link taken from a CAD part (mech.link_from): mass properties about its joint bore,
    and the vector to the next bore."""

    has_next: bool = True

    def name(self) -> str:
        return "Link"


@dataclass(frozen=True)
class MassPropsType(Type):
    def name(self) -> str:
        return "MassProperties"


@dataclass(frozen=True)
class InstanceType(Type):
    """A part placed in an assembly with its own authored id (spec 7.2)."""

    part: PartType
    id: str

    def name(self) -> str:
        return f"PartInstance({self.id})"


@dataclass(frozen=True)
class AssemblyType(Type):
    ids: frozenset = frozenset()

    def name(self) -> str:
        return "Assembly"


@dataclass(frozen=True)
class FeaturesType(Type):
    part: PartType

    def name(self) -> str:
        return "Part.features"


@dataclass(frozen=True)
class FeatureType(Type):
    feature: str
    kind: str = ""  # "bore", "pocket", "slot" ("" when unknown)

    def name(self) -> str:
        return f"Feature({self.feature})"


@dataclass(frozen=True)
class JointType(Type):
    joint: str = ""
    kind: str = "revolute"  # "revolute" | "prismatic" | "fixed"

    def name(self) -> str:
        return "Joint"


@dataclass(frozen=True)
class RobotType(Type):
    """A serial robot with its base frame and (when known statically) its joint count."""

    base: object
    joints: int | None = None  # movable joints
    names: tuple | None = None  # movable joint names, in order, when known statically
    kinds: tuple | None = None  # "revolute" / "prismatic" for each name

    def name(self) -> str:
        return f"Robot<{self.base.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class ZoneType(Type):
    frame: object

    def name(self) -> str:
        return f"KeepOut<{self.frame.name}>"  # type: ignore[attr-defined]


@dataclass(frozen=True)
class TrajectoryType(Type):
    base: object
    joints: int | None = None

    def name(self) -> str:
        return f"Trajectory<{self.base.name}>"  # type: ignore[attr-defined]


# Opaque domain values that source may name as a type (in a function signature), registered by their domain.
# Only kinds whose checker detail is always empty belong here.
NAMEABLE_OPAQUE: set[str] = {"TestResult"}


@dataclass(frozen=True)
class OpaqueType(Type):
    """A domain value with no user-visible structure, e.g. a CNC Tool or Job. `detail` is static info
    the checker tracks (such as which feature a machining step cuts)."""

    kind: str
    detail: str = ""

    def name(self) -> str:
        return self.kind


@dataclass(frozen=True)
class ElecPartType(Type):
    """An electrical part; the checker tracks its pin names (like CAD features)."""

    pins: frozenset = frozenset()

    def name(self) -> str:
        return "ElectricalPart"


@dataclass(frozen=True)
class PinsType(Type):
    part: ElecPartType

    def name(self) -> str:
        return "ElectricalPart.pins"


@dataclass(frozen=True)
class PinType(Type):
    pin: str

    def name(self) -> str:
        return f"Pin({self.pin})"


@dataclass(frozen=True)
class ErrorType(Type):
    """Poison type: an error was already reported; suppress cascades."""

    def name(self) -> str:
        return "<error>"


BOOL = BoolType()
TEXT = TextType()
ERROR = ErrorType()
SCALAR = QType(DIMLESS, None)
INT = QType(DIMLESS, None, False, True)
ANGLE = QType(DIMLESS, units.ANGLE)
INT_MIN, INT_MAX = -(2**63), 2**63 - 1  # Int is a signed 64-bit integer


def is_int(t: Type) -> bool:
    return isinstance(t, QType) and t.integer


def join_q(a: QType, b: QType, kind: str | None) -> QType:
    """Common type of two quantities of equal dimension (if branches, list elements)."""
    return QType(a.dim, kind, a.tol or b.tol, a.integer and b.integer)


def is_error(t: Type) -> bool:
    return isinstance(t, ErrorType)


def kind_merge(a: QType, b: QType) -> tuple[str | None, str | None]:
    """Combine kinds for + and -. Returns (kind, error_message)."""
    if a.kind == b.kind:
        return a.kind, None
    if a.kind in units.DIRECTIONS and b.kind in units.DIRECTIONS:
        if units.DIRECTIONS[a.kind] == b.kind:
            return None, (
                f"cannot combine {a.with_tol(False)} and {b.with_tol(False)}: one is measured {a.kind}-positive and "
                f"the other {b.kind}-positive, so the same motion has opposite signs (negate one: -x turns a "
                f"{b.kind} value into {a.kind})"
            )
        return None, (
            f"cannot combine {a.with_tol(False)} and {b.with_tol(False)}: they are measured along different "
            f"directions ({a.kind} and {b.kind})"
        )
    if a.kind and b.kind:
        return None, (
            f"cannot combine {a.with_tol(False)} and {b.with_tol(False)}: "
            "they share dimensions but are different kinds of quantity"
        )
    if a.dim == DIMLESS:
        kinded = a if a.kind else b
        return None, (
            f"cannot combine {kinded.with_tol(False)} with a plain Scalar; "
            "convert explicitly (for example with radians())"
        )
    return a.kind or b.kind, None


def assignable(src: QType, dst: QType) -> tuple[str, str] | None:
    """Can a value of type src be used where dst is required (ignoring tolerance)?

    Returns None when allowed, else (diagnostic code, message).
    """
    if dst.integer and not src.integer:
        if src.dim == DIMLESS and src.kind is None:
            return ("TYPE_MISMATCH", f"expected Int (a whole number), found {src.with_tol(False)}; "
                                     "convert explicitly with round(x), floor(x) or ceil(x)")
    if src.dim != dst.dim:
        return (
            "TYPE_UNIT_MISMATCH",
            f"expected {dst.with_tol(False)} ({units.describe_dim(dst.dim)}), "
            f"found {src.with_tol(False)} ({units.describe_dim(src.dim)})",
        )
    if src.kind == dst.kind:
        return None
    if src.kind and dst.kind:
        return (
            "TYPE_KIND_MISMATCH",
            f"expected {dst.with_tol(False)}, found {src.with_tol(False)}: same dimensions "
            f"({units.describe_dim(src.dim)}) but a different kind of quantity",
        )
    if dst.kind == units.TEMPERATURE and src.kind is None:
        return ("TYPE_KIND_MISMATCH", f"expected {dst.with_tol(False)}, found a temperature with no kind: " + (
            "a temperature worked out by multiplying or dividing (power times thermal resistance, say) is a temperature "
            "difference, not an absolute temperature; declare it TemperatureDifference, or add it to a temperature "
            "(ambient + rise)"))
    if src.dim == DIMLESS:
        # Scalar <-> Angle must be converted explicitly.
        return (
            "TYPE_KIND_MISMATCH",
            f"expected {dst.with_tol(False)}, found {src.with_tol(False)}; "
            "angle/scalar conversion must be explicit",
        )
    if src.kind and not dst.kind:
        return None  # e.g. a Torque where a generic N·m quantity is expected
    return None  # kindless dimensional value takes its kind from context (spec 6.2)
