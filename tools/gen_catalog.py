"""Write compiler/src/catalog.dp: the annotation catalog and the standard modules, as Da Ponte data, from the Python
compiler's tables (roadmap item 178g). Run it when an annotation or a standard module is added:

    python tools/gen_catalog.py

The file it writes is checked in and is what the checker written in Da Ponte reads; a test checks it is current.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from daponte import annotations as ann  # noqa: E402
from daponte import checker, domains  # noqa: E402


def q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def texts(xs) -> str:
    return "[" + ", ".join(q(x) for x in xs) + "]"


def quantity(t) -> str:
    if t is None:
        return "none_type"
    d = t.dim
    return (f"some(types.Type.quantity(dim: units.Dim(m: {d[0]}, kg: {d[1]}, s: {d[2]}, a: {d[3]}, k: {d[4]}, "
            f"mol: {d[5]}, cd: {d[6]}), kind: {q(t.kind or '')}, tol: {str(t.tol).lower()}, "
            f"integer: {str(t.integer).lower()}))")


def vtype(t) -> str:
    """A type of the Python checker written as a Da Ponte types.Type; a domain value this layer does not model is
    types.Type.error, so the checker says nothing about it."""
    from daponte import typesys as T

    if isinstance(t, T.QType):
        d = t.dim
        return (f"types.Type.quantity(dim: units.Dim(m: {d[0]}, kg: {d[1]}, s: {d[2]}, a: {d[3]}, k: {d[4]}, "
                f"mol: {d[5]}, cd: {d[6]}), kind: {q(t.kind or '')}, tol: {str(t.tol).lower()}, "
                f"integer: {str(t.integer).lower()})")
    if isinstance(t, T.BoolType):
        return "types.Type.boolean"
    if isinstance(t, T.TextType):
        return "types.Type.text"
    if isinstance(t, T.ArrayType):
        return f"types.Type.array(elem: {vtype(t.elem)}, known: true)"
    if isinstance(t, T.OptionType):
        return f"types.Type.option(elem: {vtype(t.elem)}, known: true)"
    return "types.Type.error"


def render() -> str:
    out = ['''/// The annotation catalog and the standard modules, for the checker written in Da Ponte (roadmap item 178g).
/// Written by tools/gen_catalog.py from the Python compiler's tables; do not edit it by hand.
module catalog {
    import self.types as types;
    import self.units as units;

    export record ArgSpec { name: Text; required: Bool; quantity: Option<types.Type>; choices: Array<Text>; }

    export record AnnotationSpec {
        name: Text; category: Text; owns: Text; namespaces: Array<Text>; milestone: Text; first_edition: Bool;
        args: Array<ArgSpec>;
    }

    const none_type: Option<types.Type> = none;

    export const annotations: Map<Text, AnnotationSpec> = [''']
    for s in ann.CATALOG.values():
        args = ", ".join(f"ArgSpec(name: {q(a.name)}, required: {str(a.required).lower()}, quantity: {quantity(a.quantity)}, "
                         f"choices: {texts(a.choices)})" for a in s.args)
        out.append(f"        {q(s.name)}: AnnotationSpec(name: {q(s.name)}, category: {q(s.category)}, owns: {q(s.owns)}, "
                   f"namespaces: {texts(s.namespaces)}, milestone: {q(s.milestone)}, "
                   f"first_edition: {str(s.first_edition).lower()}, args: [{args}]),")
    out.append("    ];")
    out.append("")
    out.append("    /// Annotations the language has dropped, and what replaces each.")
    out.append("    export const removed: Map<Text, Text> = [")
    out += [f"        {q(k)}: {q(v)}," for k, v in ann.REMOVED.items()]
    out.append("    ];")
    out.append("")
    out.append("    /// Annotations this build implements; `cad` and `sim` also need their library installed.")
    out.append(f"    export const supported = {texts(sorted(ann.SUPPORTED_IN_THIS_BUILD))};")
    out.append("    export const needs_backend: Map<Text, Text> = [")
    out += [f"        {q(k)}: {q(v)}," for k, v in ann.NEEDS_BACKEND.items()]
    out.append("    ];")
    out.append(f"    export const fabrication_processes = {texts(ann.FABRICATION_PROCESSES)};")
    out.append(f"    export const available_processes = {texts(sorted(checker.AVAILABLE_PROCESSES))};")
    out.append("    export const process_modules: Map<Text, Text> = [")
    out += [f"        {q(k)}: {q(v)}," for k, v in checker.PROCESS_MODULES.items()]
    out.append("    ];")
    out.append("")
    out.append("    /// Every standard module the compiler provides, and the annotation a module needs to import it (* for any).")
    out.append("    export const std_modules: Map<Text, Text> = [")
    out += [f"        {q(ns)}: {q(d.annotation)}," for ns, d in domains.REGISTRY.items()]
    out.append("    ];")
    extra = [p for p in ("std.visualize", "std.signal", "std.system", "std.ftc", "std.aerial", "std.marine", "std.engine",
                         "std.jet", "std.rotor", "std.vehicle", "std.battery", "std.motor", "std.hv", "std.aircraft",
                         "std.composite", "std.product", "std.chip", "std.electronics")
             if ann.namespace_milestone(p) == "M3" and not any(p in s.namespaces for s in ann.CATALOG.values())]
    from daponte import typesys

    out.append("    /// Domain values a program can name as a type (a Motor, a Sketch), built and used by the standard modules.")
    out.append(f"    export const nameable_opaque = {texts(sorted(typesys.NAMEABLE_OPAQUE))};")
    out.append("    /// Types the specification names that this build does not implement yet, with their section.")
    out.append("    export const planned_types: Map<Text, Text> = [")
    out += [f"        {q(k)}: {q(v)}," for k, v in checker.PLANNED_TYPES.items()]
    out.append("    ];")
    out.append("    /// The built-in functions every module can call (a name of one's own wins).")
    out.append(f"    export const builtins = {texts(sorted(checker.BUILTINS))};")
    from daponte.diagnostic_codes import CODES

    out.append("    /// One parameter of a standard operation: its name, its kind (checked by the kinds rules) and whether it is required.")
    out.append("    export record StdParam { name: Text; kind: Text; required: Bool; }")
    out.append("    const no_params: Array<StdParam> = [];")
    out.append("    const no_sig: Option<Array<StdParam>> = none;")
    # one table per module, so no single constant is too large for a C++ compiler to optimize quickly
    tables = []
    for ns, d in domains.REGISTRY.items():
        table = "sigs_" + ns.replace(".", "_")
        tables.append((ns, table))
        out.append(f"    /// The operations of {ns} and their parameters.")
        out.append(f"    const {table}: Map<Text, Array<StdParam>> = [")
        for fn, sig in d.signatures.items():
            ps = ", ".join(f"StdParam(name: {q(n)}, kind: {q(k)}, required: {'true' if r else 'false'})" for n, k, r in sig)
            out.append(f"        {q(fn)}: {'[' + ps + ']' if ps else 'no_params'},")
        out.append("    ];")
    out.append("    /// A standard operation's parameters, by its module's namespace and its name; none if there is no such operation.")
    out.append("    export fn std_sig(ns: Text, op: Text) -> Option<Array<StdParam>> =")
    for i, (ns, table) in enumerate(tables):
        out.append(f"        {'if' if i == 0 else 'else if'} ns == {q(ns)} {{ get({table}, op) }}")
    out.append("        else { no_sig };")
    out.append("")
    out.append("    /// The operations of a standard module, in the order they are declared (for the help of a misspelt one).")
    out.append("    export fn std_ops(ns: Text) -> Array<Text> =")
    for i, (ns, table) in enumerate(tables):
        out.append(f"        {'if' if i == 0 else 'else if'} ns == {q(ns)} {{ keys({table}) }}")
    out.append("        else { [] };")
    from daponte.cad_shapes import EDGE_SETS, FACES, PLANES
    from daponte.std_electrical import PIN_KINDS
    from daponte.std_print3d import MATERIALS

    out.append("    /// Named edge sets, faces and planes of std.cad, the printing materials of std.print3d, the pin kinds of std.electrical.")
    out.append(f"    export const edge_sets = {texts(EDGE_SETS)};")
    out.append(f"    export const faces = {texts(FACES)};")
    out.append(f"    export const planes = {texts(PLANES)};")
    out.append(f"    export const print_materials = {texts(list(MATERIALS))};")
    out.append(f"    export const pin_kinds = {texts(PIN_KINDS)};")
    from daponte.std_material import TABLE, TABLE_SOURCE

    out.append("    /// The built-in material table's names (std.material.named), and the source its numbers are recorded under.")
    out.append(f"    export const material_names = {texts(list(TABLE))};")
    out.append(f"    export const material_source = {q(TABLE_SOURCE)};")
    from daponte.std_drive import KINDS as DRIVE_KINDS

    out.append(f"    export const drive_kinds = {texts(list(DRIVE_KINDS))};")
    from daponte.firmware import BOARDS
    from daponte.flight_fw import STICK_FIELDS
    from daponte.std_firmware import IMU_ANGLES, bus_protocols
    from daponte.std_deploy import DRIVER_KINDS
    from daponte.std_device import EVENTS, RESPONSES

    out.append("    /// Firmware boards (std.firmware) by key, with the name a message gives them; those with an ESP32 (a radio).")
    out.append("    export const fw_boards: Map<Text, Text> = [")
    out += [f"        {q(k)}: {q(v.label)}," for k, v in BOARDS.items()]
    out.append("    ];")
    out.append(f"    export const fw_esp32 = {texts(sorted(k for k, v in BOARDS.items() if v.family == 'esp32'))};")
    out.append(f"    export const stick_fields = {texts(STICK_FIELDS)};")
    from daponte.std_ftc import TABLES as FTC_TABLES
    from daponte.std_teleop import POLICIES as TELEOP_POLICIES
    from daponte.schematic import LOGIC_FAMILIES
    out.append(f"    export const logic_families = {texts(list(LOGIC_FAMILIES))};")
    out.append("    /// The parts std.ftc knows, by the operation that takes them (an encoder is its motor's).")
    out.append("    export const ftc_parts: Map<Text, Array<Text>> = [")
    out += [f"        {q(k)}: {texts(list(v))}," for k, v in FTC_TABLES.items()]
    out.append("    ];")
    out.append(f"    export const teleop_policies = {texts(list(TELEOP_POLICIES))};")
    out.append(f"    export const imu_angles = {texts(IMU_ANGLES)};")
    out.append(f"    export const bus_protocols = {texts(list(bus_protocols()))};")
    out.append(f"    export const driver_kinds = {texts(DRIVER_KINDS)};")
    out.append(f"    export const fault_events = {texts(EVENTS)};")
    out.append("    export const fault_responses: Map<Text, Array<Text>> = [")
    out += [f"        {q(k)}: {texts(v)}," for k, v in RESPONSES.items()]
    out.append("    ];")
    out.append("    /// The members of opaque domain values (a Motor's continuous, a Workspace's max_reach), in their order.")
    out.append("    export const opaque_members: Map<Text, Array<types.FieldType>> = [")
    from daponte import typesys as TS

    for kind, members in TS.OPAQUE_MEMBERS.items():
        fs = ", ".join(f"types.FieldType(name: {q(n)}, t: {vtype(mt)})" for n, mt in members.items())
        out.append(f"        {q(kind)}: [{fs}],")
    out.append("    ];")
    out.append("    /// Operations that also take named arguments of their own (checked by their module).")
    out.append(f"    export const std_variadic = {texts(sorted(ns + '.' + f for ns, d in domains.REGISTRY.items() for f in getattr(d.module, 'VARIADIC', ())))};")

    out.append("    /// Every diagnostic code (a `require` may name one with code:).")
    out.append(f"    export const diagnostic_codes = {texts(sorted(CODES))};")
    out.append("    /// Standard modules catalogued with no annotation of their own: released in M3.")
    out.append(f"    export const m3_namespaces = {texts(extra)};")
    out.append("}")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    target = ROOT / "compiler" / "src" / "catalog.dp"
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
    target.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {target}")
