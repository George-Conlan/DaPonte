"""Reading a URDF into a `std.mechanics` robot (roadmap item 174): `mech.from_urdf(file: "arm.urdf", base: world)`.

The chain. A URDF is a tree of links joined by joints; a Da Ponte robot is a chain, so the importer follows the joints
from the root link to `tip` (the URDF's one leaf when it has only one). Revolute and continuous joints become
revolute joints, prismatic joints prismatic, fixed joints fixed; floating and planar joints are refused by name.

The frames. A URDF joint has an origin (xyz, then a fixed rotation rpy) and an axis in its child's frame; a Da Ponte
joint has an offset and turns about x, y or z of its link, with no fixed rotation between links. The importer
pushes each fixed rotation down the chain: with C the product of the rotations so far, a joint's offset becomes
C·xyz and its axis C·axis, and the links' masses, centres and inertias turn with them. The robot is the same robot,
its links expressed in the base's axes. This needs each turned axis to lie along x, y or z (as in nearly every
URDF, whose rotations are quarter turns); one along -x, -y or -z turns about the positive axis with its limits
swapped and its angle negated, which the report says. An axis at any other angle is refused by name.

Masses come from each link's <inertial> (mass, origin, inertia about the centre of mass); a link without one is
massless. The tool point is the tip link's origin, or `tool:` in the tip link's frame.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field


class UrdfError(Exception):
    def __init__(self, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = "URDF_INVALID", help


@dataclass
class ImportedJoint:
    name: str
    kind: str  # revolute | prismatic | fixed
    axis: str  # x | y | z
    flipped: bool  # the URDF axis was the negative of `axis`
    offset: tuple  # m, in the base's axes
    lower: float  # rad or m, in Da Ponte's sense (negated and swapped when flipped)
    upper: float
    mass: float
    com: tuple  # m, in the base's axes, from the joint
    inertia: list | None  # 3x3 kg m^2 about the centre of mass, in the base's axes


@dataclass
class ImportedRobot:
    name: str
    joints: list
    tool: tuple
    notes: list = field(default_factory=list)
    turn: tuple = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))  # base <- the tip link's own axes


def _floats(text: str | None, n: int, default: float = 0.0) -> list:
    if text is None:
        return [default] * n
    vals = [float(x) for x in text.split()]
    if len(vals) != n:
        raise UrdfError(f"'{text}' should be {n} numbers")
    return vals


def _rpy(r, p, y):
    """URDF's fixed-axis roll, pitch, yaw: R = Rz(y) Ry(p) Rx(r)."""
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return ((cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr),
            (sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr),
            (-sp, cp * sr, cp * cr))


def _mm(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def _mv(a, v):
    return tuple(sum(a[i][k] * v[k] for k in range(3)) for i in range(3))


def _cardinal(v, joint: str):
    """(axis letter, flipped) for a unit vector along ±x, ±y or ±z."""
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    v = [c / n for c in v]
    k = max(range(3), key=lambda i: abs(v[i]))
    if abs(abs(v[k]) - 1) > 1e-6:
        raise UrdfError(f"joint '{joint}' turns about ({', '.join(f'{c:.3g}' for c in v)}) in the base's axes: "
                        "a Da Ponte chain's joints turn about x, y or z",
                        help="the importer handles rotations between links that are quarter turns; this one is not")
    return "xyz"[k], v[k] < 0


def read(text: str, tip: str | None = None) -> ImportedRobot:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as err:
        raise UrdfError(f"the file is not well-formed XML ({err})") from None
    if root.tag != "robot":
        raise UrdfError(f"the top element is <{root.tag}>, not <robot>")
    links = {ln.get("name"): ln for ln in root.findall("link")}
    joints = root.findall("joint")
    by_child = {}
    for j in joints:
        parent, child = j.find("parent"), j.find("child")
        if parent is None or child is None:
            raise UrdfError(f"joint '{j.get('name')}' needs a <parent> and a <child>")
        by_child[child.get("link")] = j
    roots = [n for n in links if n not in by_child]
    if len(roots) != 1:
        raise UrdfError(f"a robot has one root link; this file has {len(roots)} ({', '.join(roots) or 'none'})")
    parents = {j.find("parent").get("link") for j in joints}
    leaves = [n for n in links if n not in parents and n in by_child]
    if tip is None:
        if len(leaves) != 1:
            raise UrdfError(f"the robot branches into {len(leaves)} tips ({', '.join(sorted(leaves))})",
                            help='name the one the chain ends at: tip: "' + (sorted(leaves) or ['tool'])[0] + '"')
        tip = leaves[0]
    if tip not in links:
        raise UrdfError(f"there is no link '{tip}' (links: {', '.join(sorted(links))})")
    path = []
    at = tip
    while at in by_child:
        j = by_child[at]
        path.append(j)
        at = j.find("parent").get("link")
    path.reverse()
    if not path:
        raise UrdfError(f"'{tip}' is the root link: there is no chain to it")

    C = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))  # the child frames' rotation so far, base <- link
    out, notes = [], []
    for j in path:
        name, jtype = j.get("name"), j.get("type")
        kind = {"revolute": "revolute", "continuous": "revolute", "prismatic": "prismatic", "fixed": "fixed"}.get(jtype)
        if kind is None:
            raise UrdfError(f"joint '{name}' is {jtype}: a Da Ponte chain has revolute, prismatic and fixed joints")
        origin = j.find("origin")
        xyz = _floats(origin.get("xyz") if origin is not None else None, 3)
        rpy = _floats(origin.get("rpy") if origin is not None else None, 3)
        offset = _mv(C, xyz)
        C = _mm(C, _rpy(*rpy))
        axis_el = j.find("axis")
        a_urdf = _floats(axis_el.get("xyz") if axis_el is not None else None, 3) if axis_el is not None else [1, 0, 0]
        letter, flipped = ("z", False) if kind == "fixed" else _cardinal(_mv(C, a_urdf), name)
        lim = j.find("limit")
        if kind == "fixed":
            lo = hi = 0.0
        elif jtype == "continuous" or lim is None:
            if kind == "prismatic":
                raise UrdfError(f"prismatic joint '{name}' has no <limit lower upper>: a slide needs its travel")
            lo, hi = -math.pi, math.pi
            if jtype != "continuous":
                notes.append(f"joint '{name}' gives no limits: taken as ±180°")
        else:
            lo, hi = float(lim.get("lower", "0")), float(lim.get("upper", "0"))
        if flipped:
            lo, hi = -hi, -lo
            notes.append(f"joint '{name}' turns about -{letter} in the URDF: in Da Ponte it turns about +{letter}, so "
                         "its value is the URDF's negated")
        mass, com, inertia = 0.0, (0.0, 0.0, 0.0), None
        link = links.get(j.find("child").get("link"))
        inertial = link.find("inertial") if link is not None else None
        if inertial is not None:
            m_el = inertial.find("mass")
            mass = float(m_el.get("value", "0")) if m_el is not None else 0.0
            io = inertial.find("origin")
            ixyz = _floats(io.get("xyz") if io is not None else None, 3)
            irpy = _floats(io.get("rpy") if io is not None else None, 3)
            com = _mv(C, ixyz)
            ie = inertial.find("inertia")
            if ie is not None:
                g = {k: float(ie.get(k, "0")) for k in ("ixx", "ixy", "ixz", "iyy", "iyz", "izz")}
                I_local = ((g["ixx"], g["ixy"], g["ixz"]), (g["ixy"], g["iyy"], g["iyz"]),
                           (g["ixz"], g["iyz"], g["izz"]))
                R = _mm(C, _rpy(*irpy))  # base <- the inertia's own axes
                Rt = tuple(tuple(R[k][i] for k in range(3)) for i in range(3))
                inertia = [list(r) for r in _mm(_mm(R, I_local), Rt)]
        out.append(ImportedJoint(name, kind, letter, flipped, offset, lo, hi, mass, com, inertia))
    return ImportedRobot(root.get("name") or "robot", out, (0.0, 0.0, 0.0), notes, C)


def to_robot(imp: ImportedRobot, base, tool=None):
    """A std.mechanics RobotVal of the imported chain (tool: three lengths in the tip link's axes, else its origin)."""
    from . import units
    from .evaluator import Q
    from .std_material import InertiaVal
    from .std_mechanics import JointVal, RobotVal

    L = units.dim(L=1)

    def length(x):
        return Q(x, L, None, units.lookup("mm"))

    joints = []
    for j in imp.joints:
        lim = (lambda x: Q(x, units.DIMLESS, units.ANGLE)) if j.kind == "revolute" else length
        inertia = None
        if j.inertia is not None:
            inertia = InertiaVal([[Q(v, units.dim(M=1, L=2)) for v in row] for row in j.inertia])
        joints.append(JointVal(j.name, j.axis, tuple(length(c) for c in j.offset), lim(j.lower), lim(j.upper),
                               Q(j.mass, units.dim(M=1)), tuple(length(c) for c in j.com), 0.0, inertia, j.kind))
    if tool is not None:  # given in the tip link's own axes: turned into the base's, as the links were
        tool_t = tuple(length(c) for c in _mv(imp.turn, [q.n for q in tool]))
    else:
        tool_t = tuple(length(0.0) for _ in range(3))
    return RobotVal(base, joints, tool_t, "z", 0.0)


__all__ = ["read", "to_robot", "UrdfError", "ImportedRobot", "ImportedJoint"]
