"""std.assembly: part instances placed into assemblies (spec 7.2, 9.2; roadmap item 37).

An instance is a part definition placed with its own authored id, so two identical bearings are
two instances (identity is never taken from geometry or a source line). Placement is a rotation
about Z followed by a move, or onto a feature of an instance already placed (the part's origin
goes on that feature's axis, at the top face it was cut from). Assembly connections never create
mechanical joints; @mechanics states those explicitly.

Available inside @cad modules: `import std.assembly as asm;`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from . import typesys as T
from . import units
from .std_cad import CadError, FeatureVal, PartVal, M_TO_MM

T.NAMEABLE_OPAQUE.add("AsmJoint")  # so functions can build lists of joints

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    # orientation turns the part about its own origin first (a part modelled flat, stood up); rotate then turns it
    # about Z; then it moves to `at`
    "place": (("part", "part", True), ("id", "id", True), ("at", "position", False), ("rotate", "angle", False),
              ("orientation", "rotation", False)),
    "assembly": (("instances", "instances", True),),
    # how an assembly moves: a joint turns its parts (and everything on the joints after it) about an axis through
    # a point; joints that share a slider move together (scaled by ratio)
    "joint": (("name", "text", True), ("at", "length3", True), ("axis", "vec3", True), ("parts", "textlist", True),
              ("parent", "text", False), ("range", "angles", False), ("slider", "text", False),
              ("ratio", "scalar", False)),
    "posable": (("assembly", "assembly", True), ("joints", "asm_joints", True)),
    # the mirror image of an assembly across a plane through the origin, as it would be built: a part with a plane
    # of symmetry of its own is the same part turned; a printed part without one is mirrored; ids get the prefix
    "mirror": (("assembly", "assembly", True), ("plane", "plane_name", True), ("prefix", "name", True)),
    "move": (("assembly", "assembly", True), ("by", "length3", True)),
    "merge": (("assemblies", "assemblies", True),),
    "pose": (("assembly", "assembly", True), ("joints", "textlist", True), ("angles", "angles", True)),
    # where a point or a direction of a placed part is in the assembly: `at` and `along` are in the part's own
    # coordinates, as it was designed (a servo's cable exit, the way its plug faces)
    "point": (("assembly", "assembly", True), ("of", "text", True), ("at", "length3", True)),
    "direction": (("assembly", "assembly", True), ("of", "text", True), ("along", "vec3", True)),
    # parts made by a program (the wires of a harness), each already where it belongs: an assembly of them, their
    # ids the prefix and a number in the order given ("wire_1", "wire_2", ...)
    "group": (("parts", "parts", True), ("prefix", "name", True)),
    "clear": (("assembly", "assembly", True),),
    "overlap": (("assembly", "assembly", True),),
}


@dataclass
class InstanceVal:
    id: str
    definition: PartVal  # as designed, in its own coordinates
    placed: PartVal  # moved into assembly coordinates (features move with it)
    move_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotate_deg: float = 0.0
    oriented: bool = False  # turned by an orientation other than about Z
    matrix: tuple = None  # definition -> assembly: rows of a 3x4 transform (mm), for exports that place parts


class AssemblyVal:
    """An assembly's instances and joints, and its overlaps: (id, id, mm^3) for every pair of parts that meet.

    The overlaps are found when first asked for (a check, `overlap`, or printing the assembly), not when the
    assembly is made: intersecting every pair is the slow part, and an assembly that is only exported never needs
    it. `overlaps` may be given as a list, or as a function that finds the list."""

    def __init__(self, instances, overlaps=None, joints=None):
        self.instances = instances
        self._overlaps = overlaps if overlaps is not None else []
        self.joints = joints if joints is not None else []

    @property
    def overlaps(self) -> list:
        if callable(self._overlaps):
            self._overlaps = self._overlaps()
        return self._overlaps

    @overlaps.setter
    def overlaps(self, v) -> None:
        self._overlaps = v

    def __eq__(self, other):
        return (isinstance(other, AssemblyVal) and self.instances == other.instances
                and self.overlaps == other.overlaps and self.joints == other.joints)

    def __repr__(self):
        return f"AssemblyVal({len(self.instances)} instances)"


@dataclass
class JointVal:
    """A revolute joint of an assembly as drawn: its axis (unit) through `at` (mm), the instances it turns, the
    joint it rides on, its range from the drawn pose (radians), and the slider that drives it (x ratio)."""

    name: str
    at: tuple
    axis: tuple
    parts: tuple
    parent: str = ""
    lo: float = -math.pi
    hi: float = math.pi
    slider: str = ""
    ratio: float = 1.0

    def daponte_fmt(self) -> str:
        return f"Joint({self.name}: {len(self.parts)} parts{', on ' + self.parent if self.parent else ''})"

    def daponte_key(self):
        return ("joint", self.name, self.at, self.axis, self.parts, self.parent, self.lo, self.hi, self.slider,
                self.ratio)


# ------------------------------------------------------------------ evaluation


def _feature_top_mm(f: FeatureVal) -> float:
    # A feature's cut volume extends 1 mm above the face it was cut from (see std_cad).
    return f.tool.BoundingBox().zmax - 1.0  # type: ignore[union-attr]


def _orient(part: PartVal, rot) -> tuple[PartVal, bool]:
    """The part turned about its own origin by a Rotation (3x3 of dimensionless Q). Features turn with it: their
    centres and the direction they were cut from. Returns (part, whether anything but Z stays up)."""
    import cadquery as cq

    from .evaluator import Q, qadd, qmul

    R = [[round(c.n, 12) + 0.0 for c in row] for row in rot.m]
    if R == [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]:
        return part, False
    from OCP.gp import gp_Trsf

    t = gp_Trsf()
    t.SetValues(*R[0], 0.0, *R[1], 0.0, *R[2], 0.0)
    m = cq.Location(t)
    shape = cq.Workplane("XY").newObject([part.shape.val().moved(m)])
    feats = {}
    for n, f in part.features.items():
        x = qadd(qmul(f.x, Q(R[0][0], units.DIMLESS)), qmul(f.y, Q(R[0][1], units.DIMLESS)))
        y = qadd(qmul(f.x, Q(R[1][0], units.DIMLESS)), qmul(f.y, Q(R[1][1], units.DIMLESS)))
        axis = tuple(sum(R[i][k] * f.axis[k] for k in range(3)) for i in range(3))
        tool = f.tool.moved(m) if f.tool is not None else None
        feats[n] = replace(f, x=x, y=y, tool=tool, axis=axis)
    return PartVal(shape, feats, part.material), abs(R[2][2] - 1.0) > 1e-9


def place(part: PartVal, iid: str, at, rotate, orientation=None) -> InstanceVal:
    import cadquery as cq

    if not iid.isidentifier():
        raise CadError("FEATURE_NAME_INVALID", f"'{iid}' cannot be an instance's id: use letters, digits and _, not "
                       "starting with a digit", help='e.g. "hub_" + text(i)')

    from .evaluator import Q, qadd, qmul

    L = units.dim(L=1)
    ang = 0.0 if rotate is None else rotate.n
    oriented = False
    original = part  # as designed, in its own coordinates: what an export defines once and places
    if orientation is not None:
        part, oriented = _orient(part, orientation)
    if isinstance(at, FeatureVal):
        if at.tool is None:
            raise CadError("CAD_INVALID", f"feature '{at.name}' has no recorded geometry to place onto")
        if abs(at.axis[2] - 1.0) > 1e-9:
            raise CadError("CAD_INVALID", f"feature '{at.name}' does not face up (+Z), so it has no top to place onto",
                           help="give the position as a point instead: at: [x, y, z]")
        target = [at.x, at.y, Q(_feature_top_mm(at) / M_TO_MM, L)]
    elif at is None:
        target = [Q(0.0, L)] * 3
    else:
        target = list(at)
    move = tuple(_mm(q) for q in target)
    c, s = (round(v, 12) + 0.0 for v in (math.cos(ang), math.sin(ang)))  # exact at multiples of 90 deg
    rot = ([[round(x.n, 12) + 0.0 for x in row] for row in orientation.m] if orientation is not None
           else [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    rz = [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]
    full = [[sum(rz[i][k] * rot[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    matrix = tuple(tuple(full[i]) + (move[i],) for i in range(3))
    # the part as designed, placed by the transform: every instance shares the definition's shape (only its place
    # differs), so it is meshed once for an STL and its faces worked out once, however many copies there are
    shape = cq.Workplane("XY").newObject([original.shape.val().moved(rigid_location(matrix))])
    feats = {}
    for n, f in part.features.items():
        x = qadd(qmul(f.x, Q(c, units.DIMLESS)), qmul(f.y, Q(-s, units.DIMLESS)))
        y = qadd(qmul(f.x, Q(s, units.DIMLESS)), qmul(f.y, Q(c, units.DIMLESS)))
        tool = f.tool
        if tool is not None:
            if ang:
                tool = tool.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), math.degrees(ang))
            tool = tool.translate(cq.Vector(*move))
        feats[n] = replace(f, x=qadd(x, target[0]), y=qadd(y, target[1]), tool=tool)
        if ang:
            ax = f.axis
            feats[n] = replace(feats[n], axis=(c * ax[0] - s * ax[1], s * ax[0] + c * ax[1], ax[2]))
    return InstanceVal(iid, original, PartVal(shape, feats, part.material), move,  # type: ignore[arg-type]
                       math.degrees(ang), oriented, matrix)


def rigid_location(m):
    """A 3x4 transform (rows, mm) as a location: built from its axes, as the native compiler's mesh worker builds it
    (gp_Trsf.SetValues would find a scale a rounding off 1, which a moved shape refuses)."""
    import cadquery as cq
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf, gp_XYZ

    ax = gp_Ax3(gp_Pnt(m[0][3], m[1][3], m[2][3]), gp_Dir(m[0][2], m[1][2], m[2][2]), gp_Dir(m[0][0], m[1][0], m[2][0]))
    if ax.YDirection().XYZ().Dot(gp_XYZ(m[0][1], m[1][1], m[2][1])) < 0:
        ax.YReverse()  # a mirror image
    t = gp_Trsf()
    t.SetTransformation(ax, gp_Ax3())
    return cq.Location(t)


def make_joint(a: dict) -> JointVal:
    ax = [float(getattr(c, "n", c)) for c in a["axis"]]
    n = math.sqrt(sum(c * c for c in ax))
    if n < 1e-12:
        raise CadError("CAD_INVALID", f"joint '{a['name']}': its axis has no direction",
                       help="give the axis as three numbers, e.g. [0, 1, 0] for one along Y")
    lo, hi = -math.pi, math.pi
    if a.get("range") is not None:
        rg = [q.n for q in a["range"]]
        if len(rg) != 2 or rg[0] > rg[1]:
            raise CadError("CAD_INVALID", f"joint '{a['name']}': range is [lowest, highest], e.g. [-90 deg, 45 deg]")
        lo, hi = rg
    ratio = a["ratio"].n if a.get("ratio") is not None else 1.0
    return JointVal(a["name"], tuple(_mm(q) for q in a["at"]), tuple(c / n for c in ax), tuple(a["parts"]),
                    a.get("parent") or "", lo, hi, a.get("slider") or a["name"], ratio)


def _placed(inst: InstanceVal, iid: str, m: tuple, definition=None) -> InstanceVal:
    """An instance of the same (or the given) definition, placed by the 3x4 transform m (a proper rotation)."""
    import cadquery as cq
    from OCP.gp import gp_Trsf

    d = definition if definition is not None else inst.definition
    t = gp_Trsf()
    t.SetValues(*m[0], *m[1], *m[2])
    shape = cq.Workplane("XY").newObject([d.shape.val().moved(cq.Location(t))])
    return InstanceVal(iid, d, PartVal(shape, {}, d.material), (m[0][3], m[1][3], m[2][3]), 0.0, True, m)


def _compose(a, b) -> tuple:
    """3x4 transforms: a after b."""
    rows = []
    for i in range(3):
        r = [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
        t = sum(a[i][k] * b[k][3] for k in range(3)) + a[i][3]
        rows.append(tuple(r) + (t,))
    return tuple(rows)


_REFLECT = {"xy": (1, 1, -1), "xz": (1, -1, 1), "yz": (-1, 1, 1)}


def _symmetric_under(part: PartVal, axis: int) -> bool:
    """Is the part its own mirror image across its own plane square to `axis` (0 x, 1 y, 2 z) through its origin?"""
    s = part.shape.val()
    plane = {0: "YZ", 1: "XZ", 2: "XY"}[axis]
    m = s.mirror(plane)
    vol = s.Volume() or 1.0
    # OCC's booleans leave slivers of 1e-7..1e-5 of the volume on curved faces of a truly symmetric part; a real
    # asymmetry (a thumb, an offset bore) is tenths of it. 1e-4 tells the two apart.
    tol = 1e-4 * vol + 1e-6
    try:
        if s.cut(m).Volume() < tol and m.cut(s).Volume() < tol:
            return True
    except Exception:  # OCC cannot compare: ask the points instead
        pass
    # On lofted and filleted faces the booleans can leave slivers above that line on a part that is symmetric, so
    # a "no" is checked point by point: a grid through the part's box, each point and its mirror image classified
    # against the exact solid. A symmetric part agrees at every point not on its surface; a real asymmetry (a thumb
    # mound, an offset bore) disagrees at a share of the points about its share of the volume.
    return _points_agree(s, axis)


def _points_agree(s, axis: int, n: int = 10) -> bool:
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    from OCP.gp import gp_Pnt

    bb = s.BoundingBox()
    lo, hi = (bb.xmin, bb.ymin, bb.zmin), (bb.xmax, bb.ymax, bb.zmax)
    span = max(hi[k] - lo[k] for k in range(3))
    edge = 1e-4 * span  # a point this close to the surface is on it

    c = BRepClass3d_SolidClassifier(s.wrapped)  # loaded once, asked of every point

    def state(p):
        c.Perform(gp_Pnt(*p), edge)
        st = c.State()
        return None if st == TopAbs_ON else st == TopAbs_IN

    allowed = max(1, 0.01 * n ** 3 * 0.3)  # 1% of a part that fills about a third of its box
    inside = disagree = 0
    for i in range(n):
        for j in range(n):
            for k in range(n):
                # an offset that is not a simple fraction, so the grid misses the part's flat faces
                f = [(i + 0.5 + 0.0731) / n, (j + 0.5 + 0.0437) / n, (k + 0.5 + 0.0619) / n]
                p = [lo[d] + f[d] * (hi[d] - lo[d]) for d in range(3)]
                q = list(p)
                q[axis] = -q[axis]
                a, b = state(p), state(q)
                if a is None or b is None:
                    continue
                inside += a
                disagree += a != b
                if disagree > allowed:  # a real asymmetry shows early
                    return False
    return inside > 0 and disagree <= max(1, 0.01 * inside)


def mirror(asm: AssemblyVal, plane: str, prefix: str) -> AssemblyVal:
    """The assembly's mirror image as it would be built. A reflection M turns each instance's placement T into M T,
    which has the wrong handedness; with S a reflection of the part's own frame it is M T S, a proper placement of
    S applied to the part, which is the part itself when S is one of its symmetries. Otherwise a printed part is
    mirrored (a left-hand print), and a bought part (it has a maker's name) is refused: no one sells its mirror."""
    from .std_cad import PartVal as _PV

    sx, sy, sz = _REFLECT[plane]
    M = ((sx, 0, 0, 0.0), (0, sy, 0, 0.0), (0, 0, sz, 0.0))
    cache: dict = {}
    out = []
    for inst in asm.instances:
        if inst.matrix is None:
            raise CadError("CAD_INVALID", f"'{inst.id}' was placed before transforms were kept: rebuild it")
        key = _definition_key(inst.definition)
        if key not in cache:
            axis = next((k for k in range(3) if _symmetric_under(inst.definition, k)), None)
            if axis is None and getattr(inst.definition, "title", ""):
                raise CadError("CAD_INVALID", f"'{inst.id}' ({inst.definition.title}) has no plane of symmetry, so its "
                               "mirror image is a part no one sells", help="mirror the printed parts round it instead, "
                               "or give the bought part as it is on both sides")
            if axis is None:
                d = inst.definition
                mirrored = _PV(d.shape.mirror("YZ"), {}, d.material)
                mirrored.title = (d.title + " mirrored") if getattr(d, "title", "") else ""
                cache[key] = (0, mirrored)
            else:
                cache[key] = (axis, None)
        axis, mirrored = cache[key]
        s = [1, 1, 1]
        s[axis] = -1
        S = ((s[0], 0, 0, 0.0), (0, s[1], 0, 0.0), (0, 0, s[2], 0.0))
        out.append(_placed(inst, prefix + inst.id, _compose(_compose(M, inst.matrix), S), mirrored))
    joints = []
    for j in asm.joints:
        at = (sx * j.at[0], sy * j.at[1], sz * j.at[2])
        axis = (-sx * j.axis[0], -sy * j.axis[1], -sz * j.axis[2])  # M R(a, t) M = R(-M a, t): the same sense
        joints.append(JointVal(prefix + j.name, at, axis, tuple(prefix + p for p in j.parts),
                               prefix + j.parent if j.parent else "", j.lo, j.hi,
                               (prefix.replace("_", " ") + j.slider).strip(), j.ratio))
    return AssemblyVal(out, lambda: [(prefix + a, prefix + b, v) for a, b, v in asm.overlaps], joints)


def move(asm: AssemblyVal, by: tuple) -> AssemblyVal:
    T = ((1, 0, 0, by[0]), (0, 1, 0, by[1]), (0, 0, 1, by[2]))
    out = [_placed(i, i.id, _compose(T, i.matrix)) if i.matrix is not None else i for i in asm.instances]
    joints = [JointVal(j.name, (j.at[0] + by[0], j.at[1] + by[1], j.at[2] + by[2]), j.axis, j.parts, j.parent, j.lo,
                       j.hi, j.slider, j.ratio) for j in asm.joints]
    return AssemblyVal(out, lambda: list(asm.overlaps), joints)


def merge(assemblies: list) -> AssemblyVal:
    """Several assemblies as one: their instances and joints, and any overlap between them found (within each, the
    overlaps they already had)."""
    ids, out, joints = set(), [], []
    for a in assemblies:
        twice = ids & {i.id for i in a.instances}
        if twice:
            raise CadError("ASSEMBLY_ID_DUPLICATE", f"two of the merged assemblies have the id '{sorted(twice)[0]}'")
        ids |= {i.id for i in a.instances}
        joints += a.joints
        out += a.instances

    def find():
        overlaps = []
        for a in assemblies:
            overlaps += a.overlaps
        for k, a in enumerate(assemblies):
            for b in assemblies[k + 1:]:
                for x in a.instances:
                    for y in b.instances:
                        vol = _overlap_mm3(x.placed, y.placed)
                        if vol > 0 and vol > _least_overlap(x.placed, y.placed):
                            overlaps.append((x.id, y.id, vol))
        return overlaps
    return AssemblyVal(out, find, joints)


def posable(asm: AssemblyVal, joints: list) -> AssemblyVal:
    """The assembly with its joints, checked: every joint's parts are instances of it, each instance on at most
    one joint, each parent named before the joint that rides on it."""
    ids = {i.id for i in asm.instances}
    seen: dict = {}
    owner: dict = {}
    for j in joints:
        if j.name in seen:
            raise CadError("CAD_INVALID", f"two joints are named '{j.name}'")
        if j.parent and j.parent not in seen:
            raise CadError("CAD_INVALID", f"joint '{j.name}' rides on '{j.parent}', which is not a joint before it",
                           help="list the joints from the base outward: a joint's parent comes first")
        for pid in j.parts:
            if pid not in ids:
                raise CadError("CAD_INVALID", f"joint '{j.name}' turns '{pid}', which is not an instance of the assembly")
            if pid in owner:
                raise CadError("CAD_INVALID", f"'{pid}' is on two joints, '{owner[pid]}' and '{j.name}'",
                               help="a part belongs to one link: put it on the joint nearest the base that turns it")
            owner[pid] = j.name
        seen[j.name] = j
    return AssemblyVal(asm.instances, lambda: asm.overlaps, list(joints))


def _turn(at: tuple, axis: tuple, t: float) -> tuple:
    """3x4: a turn of t (radians, right-handed) about the axis through `at` (mm)."""
    x, y, z = axis
    c, s_, C = math.cos(t), math.sin(t), 1 - math.cos(t)
    r = ((c + x * x * C, x * y * C - z * s_, x * z * C + y * s_),
         (y * x * C + z * s_, c + y * y * C, y * z * C - x * s_),
         (z * x * C - y * s_, z * y * C + x * s_, c + z * z * C))
    return tuple(tuple(r[i]) + (at[i] - sum(r[i][k] * at[k] for k in range(3)),) for i in range(3))


def pose(asm: AssemblyVal, names: list, angles: list) -> AssemblyVal:
    """The assembly with the named joints turned by the given angles from the drawn pose (the others as drawn):
    each joint carries its own parts and every joint that rides on it. The result is posable again, its ranges
    shifted so they still end where the drawn ones did."""
    if not asm.joints:
        raise CadError("CAD_INVALID", "this assembly has no joints to turn",
                       help="give it joints first: asm.posable(parts, joints: [...])")
    if len(names) != len(angles):
        raise CadError("CAD_INVALID", f"{len(names)} joints but {len(angles)} angles: give one angle per joint")
    by = {j.name: j for j in asm.joints}
    want: dict = {}
    for n, a in zip(names, angles):
        j = by.get(n)
        if j is None:
            raise CadError("CAD_INVALID", f"the assembly has no joint '{n}'",
                           help="its joints: " + ", ".join(by))
        t = a.n
        if not j.lo - 1e-9 <= t <= j.hi + 1e-9:
            raise CadError("CAD_INVALID", f"joint '{n}' turns {math.degrees(j.lo):.4g} to {math.degrees(j.hi):.4g} "
                           f"deg from the drawn pose; {math.degrees(t):.4g} deg is outside that")
        want[n] = t
    ident = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))
    tf: dict = {}
    owner: dict = {}
    joints = []
    for j in asm.joints:
        parent = tf[j.parent] if j.parent else ident
        tf[j.name] = _compose(parent, _turn(j.at, j.axis, want.get(j.name, 0.0)))
        for pid in j.parts:
            owner[pid] = j.name
        at = tuple(sum(parent[i][k] * j.at[k] for k in range(3)) + parent[i][3] for i in range(3))
        ax = tuple(sum(parent[i][k] * j.axis[k] for k in range(3)) for i in range(3))
        t = want.get(j.name, 0.0)
        joints.append(replace(j, at=at, axis=ax, lo=j.lo - t, hi=j.hi - t))
    out = []
    for inst in asm.instances:
        jn = owner.get(inst.id)
        if jn is None or tf[jn] == ident:
            out.append(inst)
            continue
        m = inst.matrix or ident
        out.append(_placed(inst, inst.id, _compose(tf[jn], m)))
    posed = assemble(out)
    posed.joints = joints
    return posed


def assemble(instances: list[InstanceVal]) -> AssemblyVal:
    seen: set[str] = set()
    for inst in instances:
        if inst.id in seen:
            raise CadError("ASSEMBLY_ID_DUPLICATE", f"two instances have the id '{inst.id}'",
                           help="each placed part needs its own id, even when the parts are identical")
        seen.add(inst.id)
    instances = list(instances)

    def find():
        overlaps = []
        for i, a in enumerate(instances):
            for b in instances[i + 1:]:
                vol = _overlap_mm3(a.placed, b.placed)
                if vol > 0 and vol > _least_overlap(a.placed, b.placed):
                    overlaps.append((a.id, b.id, vol))
        return overlaps
    return AssemblyVal(instances, find)


def _box(part: PartVal):
    """A placed part's bounding box, found once: the quick one (it may be a little loose, which only means a pair
    whose boxes meet is intersected to be sure). The optimal box of a part with many curved faces takes long, and an
    assembly's overlap check asks for every pair. It is boxed from the faces' surfaces, not a mesh: CadQuery's quick
    box meshes the part coarsely, and an STL written after it kept that coarse mesh."""
    bb = getattr(part, "_overlap_box", None)
    if bb is None:
        from cadquery.occ_impl.geom import BoundBox
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        b = Bnd_Box()
        BRepBndLib.Add_s(part.shape.val().wrapped, b, False)
        bb = BoundBox(b)
        try:
            part._overlap_box = bb
        except AttributeError:
            pass
    return bb


def _volume_mm3(part: PartVal) -> float:
    v = part.__dict__.get("_volume_mm3")
    if v is None:
        v = part.__dict__["_volume_mm3"] = part.volume_m3() * M_TO_MM**3
    return v


def _least_overlap(a: PartVal, b: PartVal) -> float:
    """The least overlap (mm³) that counts: a millionth of a cubic millimetre, or a millionth of the smaller part
    when that is less, so two parts a micrometre across in one place overlap too."""
    return min(1e-6, 1e-6 * min(_volume_mm3(a), _volume_mm3(b)))


def _overlap_mm3(a: PartVal, b: PartVal) -> float:
    """How much two placed parts overlap, in mm³: found once for a pair (a merged assembly asks again for the
    pairs it already had)."""
    known = getattr(a, "_overlaps", None)
    if known is not None and id(b) in known and known[id(b)][0] is b:
        return known[id(b)][1]
    ba, bb = _box(a), _box(b)
    if (ba.xmax < bb.xmin or bb.xmax < ba.xmin or ba.ymax < bb.ymin or bb.ymax < ba.ymin
            or ba.zmax < bb.zmin or bb.zmax < ba.zmin):
        vol = 0.0
    else:
        from .std_cad import volume_props

        vol = float(volume_props(a.shape.val().intersect(b.shape.val())).Mass())
    try:
        if known is None:
            known = a._overlaps = {}
        known[id(b)] = (b, vol)
    except AttributeError:
        pass
    return vol


def _mm(q) -> float:
    return q.n * M_TO_MM


def _as_definition(base: PartVal, part: PartVal) -> PartVal:
    """The part `part` was moved or turned from, as the part an export defines: its shape, with the material and
    name of `part` (one object for each base, material and name, so instances of it are told apart quickly)."""
    if base is part or (base.material is part.material and base.title == part.title):
        return base
    made = base.__dict__.setdefault("_as_defined", {})
    key = (id(part.material), part.title)
    if key not in made:
        made[key] = PartVal(base.shape, {}, part.material, part.title)
    return made[key]


def exported(assembly: AssemblyVal) -> AssemblyVal:
    """The assembly as exports write it: an instance of a part that is another part moved or turned (cad.translate,
    cad.rotate, asm.group of moved copies) is that other part, placed by the two transforms together. Three copies
    of a coil moved apart are one coil part used three times, each where it stands."""
    out = []
    for inst in assembly.instances:
        if inst.matrix is None:
            out.append(inst)
            continue
        from .std_cad import compose, placed_base

        base, local = placed_base(inst.definition)
        out.append(replace(inst, definition=_as_definition(base, inst.definition),
                           matrix=compose(inst.matrix, local)))
    return AssemblyVal(out, [], list(assembly.joints))


def export(assembly: AssemblyVal, stem, formats=("stl", "step")) -> list:
    """STEP keeps one named solid per instance; STL is the merged shape."""
    import os

    import cadquery as cq

    assembly = exported(assembly)
    written = []
    for fmt in formats:
        final = stem.with_suffix("." + fmt)
        tmp = stem.with_suffix(f".{fmt}.tmp")
        if fmt == "3mf":
            raise CadError("CAD_INVALID", "3MF output is for single parts; build an assembly as STEP or STL")
        if fmt == "step":
            step_assembly(assembly, stem.name, cq).export(str(tmp), exportType="STEP")
            _name_products(tmp, assembly)
        else:
            from .std_cad import write_stl  # tied diagonals settled, as the native compiler writes it

            whole = cq.Compound.makeCompound([i.placed.shape.val() for i in assembly.instances])
            write_stl(cq.Workplane("XY").newObject([whole]), tmp, 0.01, 0.1)
        os.replace(tmp, final)
        written.append(final)
    return written


def _round(x: float, places: int) -> float:
    return math.floor(x * 10.0**places + 0.5) / 10.0**places + 0.0


def geometry_key(part: PartVal) -> tuple:
    """What tells two parts' shapes apart where they stand: the volume, the box (its corner as well as its size, so
    a moved copy is not the part it was moved from) and the centre of mass (so a turned or mirrored copy with the
    same box is not either). Found once for a part."""
    k = part.__dict__.get("_geometry_key")
    if k is None:
        from .std_cad import exact_box, volume_props

        s = part.shape.val()
        bb = exact_box(s)
        g = volume_props(s)
        c = g.CentreOfMass()
        k = (format(g.Mass() / M_TO_MM**3, ".12g"),
             tuple(format(_round(v, 6), ".12g") for v in (bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax)),
             tuple(format(_round(v, 4), ".10g") for v in (c.X(), c.Y(), c.Z())))
        part.__dict__["_geometry_key"] = k
    return k


def _definition_key(part: PartVal):
    """Parts with the same geometry where they stand, the same material and the same name are one part, however many
    times they were made."""
    return (geometry_key(part), getattr(part.material, "name", None), getattr(part, "title", ""))


def part_names(assembly: AssemblyVal) -> dict:
    """A name for each part definition (same geometry and material): the id of its first instance, less a side or number
    suffix shared by its instances ("tower_left", "tower_right" -> "tower"), unique across the assembly."""
    import re

    groups: dict = {}
    for inst in assembly.instances:
        groups.setdefault(_definition_key(inst.definition), []).append(inst.id)
    titles = {_definition_key(i.definition): getattr(i.definition, "title", "") for i in assembly.instances}
    names, used = {}, set()
    for key, ids in groups.items():
        name = titles.get(key) or ids[0]
        if len(ids) > 1 and not titles.get(key):
            stems = {re.sub(r"(_(left|right|l|r|top|bottom|front|back|inner|outer|\d+))+$", "", i) for i in ids}
            if len(stems) == 1:
                name = stems.pop()
        base, k = name, 2
        while name in used:
            name, k = f"{base}_{k}", k + 1
        used.add(name)
        names[key] = name
    return names


def step_assembly(assembly: AssemblyVal, name: str, cq):
    """The assembly as SolidWorks and Onshape read it best: each part defined once (two towers are two
    instances of one part) and placed by its transform, every instance named by its id, every part coloured as
    it looks (viewer.look, from its material)."""
    from OCP.gp import gp_Trsf

    from .viewer import look_of

    names = part_names(assembly)
    a = cq.Assembly(name=name)
    parts: dict = {}
    for inst in assembly.instances:
        key = _definition_key(inst.definition)
        rgb = [int(look_of(inst.definition.material)[0][k:k + 2], 16) / 255 for k in (1, 3, 5)]
        if key not in parts:
            parts[key] = cq.Assembly(inst.definition.shape.val(), name=names[key], color=cq.Color(*rgb))
        m = inst.matrix
        if m is None:  # placed before transforms were kept: the placed shape, at the origin
            a.add(inst.placed.shape.val(), name=inst.id, color=cq.Color(*rgb))
            continue
        t = gp_Trsf()
        t.SetValues(*m[0], *m[1], *m[2])
        a.add(parts[key], name=inst.id, loc=cq.Location(t))
    return a


def _name_products(path, assembly: AssemblyVal) -> None:
    """Name each part's PRODUCT record by the part (CadQuery names it after its first instance): SolidWorks and
    Onshape show the part's name for the part and each instance's id for the instance."""
    names = part_names(assembly)
    first: dict = {}
    for inst in assembly.instances:
        first.setdefault(_definition_key(inst.definition), inst.id)
    text = path.read_text(encoding="utf-8", errors="replace")
    for key, iid in first.items():
        name = names[key]
        if name != iid:
            text = text.replace(f"PRODUCT('{iid}','{iid}'", f"PRODUCT('{name}','{name}'", 1)
    path.write_text(text, encoding="utf-8", newline="")


def bbox_mm(assembly: AssemblyVal) -> tuple[float, float, float]:
    import cadquery as cq

    bb = cq.Compound.makeCompound([i.placed.shape.val() for i in assembly.instances]).BoundingBox()
    return bb.xlen, bb.ylen, bb.zlen


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .syntax import ArrayLit, TextLit

    if fn == "place":
        part_t = bound["part"][1]
        written = bound["id"][0].value
        # an id worked out when the program runs ("hub_" + text(i)) is "" here: checked for twins when it runs
        return T.InstanceType(part_t, written.value if isinstance(written, TextLit) else "")
    if fn == "assembly":
        arg, at = bound["instances"]
        ids: dict[str, object] = {}
        unknown = not isinstance(arg.value, ArrayLit)
        if isinstance(arg.value, ArrayLit):
            for item in arg.value.items:
                it = ck.node_types.get(id(item))
                if isinstance(it, T.InstanceType) and not it.id:
                    unknown = True
                elif isinstance(it, T.InstanceType):
                    if it.id in ids:
                        ck.diags.error("ASSEMBLY_ID_DUPLICATE", f"two instances have the id '{it.id}'", item.span,
                                       secondary=[(ids[it.id].span, "first instance with this id")],  # type: ignore[attr-defined]
                                       help="each placed part needs its own id, even when the parts are identical")
                        return T.ERROR
                    ids[it.id] = item
                else:
                    unknown = True
        # with any id not known until the program runs, the ids are all looked for then (as for asm.group)
        return T.AssemblyType(frozenset() if unknown else frozenset(ids))
    if fn == "joint":
        return T.OpaqueType("AsmJoint")
    if fn in ("posable", "pose"):
        return bound["assembly"][1]
    if fn == "move":
        return bound["assembly"][1]
    if fn == "mirror":
        prefix = bound["prefix"][0].value.value
        return T.AssemblyType(frozenset(prefix + i for i in bound["assembly"][1].ids))
    if fn == "merge":
        arg, at = bound["assemblies"]
        ids: set = set()
        items = getattr(arg.value, "items", None) or []
        for item in items:
            it = ck.node_types.get(id(item))
            if isinstance(it, T.AssemblyType):
                twice = ids & set(it.ids)
                if twice:
                    ck.diags.error("ASSEMBLY_ID_DUPLICATE", f"two of the merged assemblies have the id "
                                   f"'{sorted(twice)[0]}'", item.span,
                                   help="give one of them a prefix: asm.mirror(..., prefix: \"left_\")")
                    return T.ERROR
                ids |= set(it.ids)
        return T.AssemblyType(frozenset(ids))
    if fn == "clear":
        return T.BOOL
    if fn in ("point", "direction"):
        arg = bound["of"][0]
        ids = bound["assembly"][1].ids  # type: ignore[attr-defined]
        name = getattr(arg.value, "value", None)
        if isinstance(name, str) and ids and name not in ids:  # an assembly taken as a parameter has no ids here
            ck.diags.error("ASSEMBLY_ID_UNKNOWN", f"the assembly has no instance '{name}'", arg.span,
                           notes=[f"its instances: {', '.join(sorted(ids))}"])
            return T.ERROR
        return T.ArrayType(T.QType(units.dim(L=1)) if fn == "point" else T.SCALAR)
    if fn == "group":
        return T.AssemblyType(frozenset())  # how many parts, and so which ids, is known when the program runs
    return T.QType(units.dim(L=3))  # overlap


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail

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
    try:
        if fn == "place":
            return place(args["part"], args["id"], args.get("at"), args.get("rotate"), args.get("orientation"))
        if fn == "assembly":
            return assemble(args["instances"])
        if fn == "joint":
            return make_joint(args)
        if fn == "posable":
            return posable(args["assembly"], list(args["joints"]))
        if fn == "pose":
            return pose(args["assembly"], list(args["joints"]), list(args["angles"]))
        if fn == "mirror":
            return mirror(args["assembly"], args["plane"], args["prefix"])
        if fn == "move":
            return move(args["assembly"], tuple(_mm(q) for q in args["by"]))
        if fn == "merge":
            return merge(list(args["assemblies"]))
        if fn == "group":
            return assemble([place(p, f"{args['prefix']}{k + 1}", None, None) for k, p in enumerate(args["parts"])])
        asm: AssemblyVal = args["assembly"]
        if fn in ("point", "direction"):
            inst = next((i for i in asm.instances if i.id == args["of"]), None)
            if inst is None:
                raise CadError("ASSEMBLY_ID_UNKNOWN", f"the assembly has no instance '{args['of']}'")
            m = inst.matrix or ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))
            if fn == "point":
                p = [_mm(q) for q in args["at"]]
                return [Q((m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3]) / M_TO_MM, units.dim(L=1))
                        for i in range(3)]
            v = [q.n for q in args["along"]]
            return [Q(m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2], units.DIMLESS) for i in range(3)]
        if fn == "clear":
            return not asm.overlaps
        return Q(sum(v for _, _, v in asm.overlaps) / M_TO_MM**3, units.dim(L=3))
    except CadError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
