"""ROS 2 message types as Da Ponte records (roadmap item 174): `daponte ros-msg FILE.msg ... --out msgs.dp`.

A .msg file is one field per line, `type name` (with `type[]` an unbounded list and `type[N]` one of N), a constant
`TYPE NAME=value`, and `#` comments. Each message becomes an exported record named for it with `Msg` after (JointState
is JointStateMsg, since Point, Quaternion, Twist and Wrench are Da Ponte's own types) and each constant an exported
constant (ArmStatus's MOVING is `armstatus_moving`); a field of another message's type becomes that
record, which must be among the files given or one of the common ones built in here (std_msgs/Header,
builtin_interfaces/Time and Duration, geometry_msgs/Vector3, Point, Quaternion, Pose, Twist, Wrench).

Types. Every integer type is an Int; float32 and float64 are Scalars; bool a Bool; string and wstring Text;
builtin_interfaces Time and Duration are Da Ponte Time (seconds). ROS's units are SI by convention (REP 103), but a
.msg does not say which field is a length and which an angle, so numbers stay Scalars: a record that uses them
states its own units. A fixed-size array becomes a list (its size noted in a comment).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

PRIMITIVES = {
    "bool": "Bool", "byte": "Int", "char": "Int", "int8": "Int", "uint8": "Int", "int16": "Int", "uint16": "Int",
    "int32": "Int", "uint32": "Int", "int64": "Int", "uint64": "Int", "float32": "Scalar", "float64": "Scalar",
    "string": "Text", "wstring": "Text",
}
TIME_TYPES = {"builtin_interfaces/Time": "Time", "builtin_interfaces/Duration": "Time", "Time": "Time",
              "Duration": "Time"}

BUILT_IN = {
    "Header": "builtin_interfaces/Time stamp\nstring frame_id\n",
    "Vector3": "float64 x\nfloat64 y\nfloat64 z\n",
    "Point": "float64 x\nfloat64 y\nfloat64 z\n",
    "Quaternion": "float64 x 0\nfloat64 y 0\nfloat64 z 0\nfloat64 w 1\n",
    "Pose": "geometry_msgs/Point position\ngeometry_msgs/Quaternion orientation\n",
    "Twist": "geometry_msgs/Vector3 linear\ngeometry_msgs/Vector3 angular\n",
    "Wrench": "geometry_msgs/Vector3 force\ngeometry_msgs/Vector3 torque\n",
}


class MsgError(Exception):
    pass


@dataclass
class Field:
    name: str
    type: str  # as written, less any array suffix
    array: int | None  # None: one value; -1: unbounded; N: fixed
    comment: str = ""


@dataclass
class Message:
    name: str
    fields: list = field(default_factory=list)
    constants: list = field(default_factory=list)  # (type, NAME, value text)
    doc: str = ""


def parse(name: str, text: str) -> Message:
    msg = Message(name)
    doc = []
    for n, raw in enumerate(text.splitlines(), 1):
        line, _, comment = raw.partition("#")
        line, comment = line.strip(), comment.strip()
        if not line:
            if comment and not msg.fields and not msg.constants:
                doc.append(comment)
            continue
        m = re.fullmatch(r"([A-Za-z0-9_/]+)(\[(\d*)\])?(?:<=\d+)?\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:=\s*(.+)|\s(.+))?",
                         line)
        if not m:
            raise MsgError(f"{name}.msg line {n}: '{line}' is not `type name` or `TYPE NAME=value`")
        typ, arr, size, fname, value, _default = m.groups()  # a default value (`float64 w 1`) is not kept
        if value is not None:
            msg.constants.append((typ, fname, value.strip()))
            continue
        array = None if arr is None else (int(size) if size else -1)
        msg.fields.append(Field(fname, typ, array, comment))
    msg.doc = " ".join(doc)
    return msg


def _base(typ: str) -> str:
    return typ.split("/")[-1]


def daponte_type(typ: str, known: set) -> str:
    if typ in PRIMITIVES:
        return PRIMITIVES[typ]
    if typ in TIME_TYPES:
        return TIME_TYPES[typ]
    base = _base(typ)
    if base in known:
        return base + "Msg"
    raise MsgError(f"type '{typ}' is not among the messages given (or the common ones built in): add its .msg")


def _value(typ: str, text: str) -> str:
    t = PRIMITIVES.get(typ)
    if t == "Bool":
        return "true" if text.strip().lower() in ("true", "1") else "false"
    if t == "Text":
        return '"' + text.strip().strip("'\"").replace('"', '\\"') + '"'
    if t == "Scalar" and "." not in text and "e" not in text.lower():
        return text.strip() + ".0"
    return text.strip()


def to_daponte(messages: list[Message], module: str = "msgs") -> str:
    """The messages as one Da Ponte module of records (dependencies first) and constants."""
    by_name = {m.name: m for m in messages}
    needed = dict(by_name)
    pending = list(messages)
    while pending:  # the built-in messages the given ones refer to
        m = pending.pop()
        for f in m.fields:
            b = _base(f.type)
            if f.type not in PRIMITIVES and f.type not in TIME_TYPES and b not in needed and b in BUILT_IN:
                needed[b] = parse(b, BUILT_IN[b])
                pending.append(needed[b])
    known = set(needed)
    order, seen = [], set()

    def visit(name, stack=()):
        if name in seen:
            return
        if name in stack:
            raise MsgError(f"message {name} contains itself: " + " -> ".join(stack + (name,)))
        for f in needed[name].fields:
            b = _base(f.type)
            if b in needed and f.type not in PRIMITIVES:
                visit(b, stack + (name,))
        seen.add(name)
        order.append(name)

    for name in needed:
        visit(name)
    out = [f"/// ROS 2 message types as Da Ponte records, generated by `daponte ros-msg` (roadmap item 174).",
           "/// Numbers are Scalars: ROS's units are SI by convention, but a message does not say which field is which.",
           f"module {module} {{"]
    for name in order:
        m = needed[name]
        out.append("")
        if m.doc:
            out.append(f"    /// {m.doc}")
        out.append(f"    export record {name}Msg {{")
        for f in m.fields:
            t = daponte_type(f.type, known)
            if f.array is not None:
                t = f"Array<{t}>"
            note = []
            if f.array is not None and f.array > 0:
                note.append(f"{f.array} of them")
            if f.comment:
                note.append(f.comment)
            out.append(f"        {f.name}: {t};" + (f"  // {'; '.join(note)}" if note else ""))
        out.append("    }")
        for typ, cname, value in m.constants:
            out.append(f"    export const {name.lower()}_{cname.lower()}: {PRIMITIVES.get(typ, 'Scalar')} = "
                       f"{_value(typ, value)};")
    out.append("}")
    return "\n".join(out) + "\n"


def convert(paths: list[Path], module: str = "msgs") -> str:
    return to_daponte([parse(p.stem, p.read_text(encoding="utf-8")) for p in paths], module)


__all__ = ["parse", "to_daponte", "convert", "MsgError"]
