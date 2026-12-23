"""Build targets from daponte.toml (spec 12.3, 15.4).

    [targets.forearm]
    kind = "manufacturing"          # cad | simulation | manufacturing | firmware
    entry = "src/project.dp"       # optional: defaults to the package entry
    export = "fabrication.forearm_job"
    provenance = "release"          # optional: the [provenance.*] policy this target must meet

The export path starts inside the entry's root module (its own name is left out) and must be
exported at every module boundary. The value must be what the kind builds: a Part (cad), a robot
(simulation), a CNC job (manufacturing), or a module whose functions and constants become C++
(firmware).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .diagnostics import Diagnostic, Severity


@dataclass
class Resolved:
    name: str
    kind: str
    symbol: object  # checker.Symbol: a const, or a module for firmware
    value: object = None


def find_package(path: Path):
    """The package a path belongs to (a folder or any file in it), with loader diagnostics."""
    from .loader import Loader

    loader = Loader()
    start = path if path.is_dir() else path.parent
    return loader.find_package(start.resolve()), loader.diags


def resolve_export(result, name: str, target: dict) -> tuple[Resolved | None, list[Diagnostic]]:
    """Walk the export path from the entry's root module, checking `export` at every boundary."""
    root = result.checker.root
    parts = target["export"].split(".")
    scope = root
    sym = None
    where = f"target '{name}': export \"{target['export']}\""
    for i, part in enumerate(parts):
        member = scope.members.get(part)
        if member is None:
            have = sorted(n for n, s in scope.members.items() if s.exported)
            return None, [Diagnostic("TARGET_EXPORT_INVALID", Severity.ERROR,
                                     f"{where}: module {scope.name} has no member '{part}'", None,
                                     notes=[f"exported members of {scope.name}: {', '.join(have) or 'none'}"])]
        if not member.exported:
            return None, [Diagnostic("TARGET_EXPORT_INVALID", Severity.ERROR,
                                     f"{where}: '{part}' is not exported from module {scope.name}",
                                     member.node.name_span,  # type: ignore[attr-defined]
                                     help=f"add `export` to '{part}' (targets reach only exported members)")]
        sym = member
        if i < len(parts) - 1:
            if member.kind != "module" or member.module_scope is None:
                return None, [Diagnostic("TARGET_EXPORT_INVALID", Severity.ERROR,
                                         f"{where}: '{part}' is a {member.kind}, not a module", None)]
            scope = member.module_scope
    assert sym is not None
    want = "module" if target["kind"] == "firmware" else "const"
    if sym.kind != want:
        return None, [Diagnostic("TARGET_KIND_MISMATCH", Severity.ERROR,
                                 f"{where}: a {target['kind']} target exports {_what(target['kind'])}, but "
                                 f"'{target['export']}' is a {sym.kind}", None)]
    return Resolved(name, target["kind"], sym), []


def kind_of_type(t) -> str | None:
    """Which target kind builds a value of this static type (None: not an artifact)."""
    from . import typesys as T

    if isinstance(t, (T.PartType, T.AssemblyType)) or (isinstance(t, T.ViewType) and t.view == "collision"):
        return "cad"
    if isinstance(t, (T.RobotType, T.TreeType)) or (isinstance(t, T.OpaqueType) and t.kind in ("SimRun", "TeleopRun", "Walk")):
        return "simulation"
    if isinstance(t, T.OpaqueType) and t.kind == "Ros2Package":
        return "ros"
    if isinstance(t, T.OpaqueType) and t.kind in ("FtcOpMode", "FrcConstants"):
        return "ftc"
    if isinstance(t, T.OpaqueType) and t.kind in ("ArmFirmware", "GloveFirmware", "BodyFirmware", "FlightFirmware",
                                                         "EngineFirmware"):
        return "platformio"
    if isinstance(t, T.OpaqueType) and t.kind in ("Drawing", "SystemDiagram", "Blueprint", "DrawingSet", "AssemblyDrawing", "WiringMap"):
        return "drawing"
    if isinstance(t, T.OpaqueType) and t.kind == "Schematic":
        return "schematic"
    if isinstance(t, T.OpaqueType) and t.kind == "Board":
        return "pcb"
    if isinstance(t, T.OpaqueType) and t.kind == "Bom":
        return "bom"
    if isinstance(t, T.OpaqueType) and t.kind in ("Plot", "Topology"):
        return "visualization"
    if isinstance(t, T.OpaqueType) and t.kind in ("Job", "PrintJob", "PrintBuild", "LaserJob"):
        return "manufacturing"
    from .extensions import BACKENDS, daponte_backend

    if isinstance(t, T.OpaqueType) and t.kind in BACKENDS:
        return "extension"
    if daponte_backend(t) is not None:
        return "extension"
    return None


def check_static(res: Resolved, target: dict) -> list[Diagnostic]:
    """The export's static type must be what the target kind builds (checked before evaluating)."""
    if res.kind == "firmware" or kind_of_type(res.symbol.type) == res.kind:  # type: ignore[attr-defined]
        return []
    return [Diagnostic("TARGET_KIND_MISMATCH", Severity.ERROR,
                       f"target '{res.name}': a {res.kind} target builds {_what(res.kind)}, but "
                       f"'{target['export']}' is {res.symbol.type}", None)]  # type: ignore[attr-defined]


def check_value(res: Resolved, value, target: dict) -> list[Diagnostic]:
    from .std_assembly import AssemblyVal
    from .std_cad import PartVal, ViewVal
    from .std_cnc import Job, Program
    from .std_mechanics import RobotVal
    from .std_laser import LaserJobVal
    from .std_print3d import PrintBuildVal, PrintJobVal
    from .std_sim import SimRunVal
    from .std_teleop import RunVal as TeleopRunVal
    from .std_kinematics import TreeVal

    if res.kind in ("extension", "ros", "ftc", "platformio", "bom", "pcb", "drawing", "schematic", "visualization"):
        return []  # the extension backend validates its own values (spec 14.3)
    want = {"cad": (PartVal, AssemblyVal, ViewVal), "simulation": (RobotVal, SimRunVal, TeleopRunVal, TreeVal),
            "manufacturing": (Job, Program, PrintJobVal, PrintBuildVal, LaserJobVal)}[res.kind]
    if isinstance(value, want):
        return []
    return [Diagnostic("TARGET_KIND_MISMATCH", Severity.ERROR,
                       f"target '{res.name}': a {res.kind} target builds {_what(res.kind)}, but "
                       f"'{target['export']}' is {type(value).__name__.replace('Val', '')}", None)]


def module_symbols(result, module_sym) -> list:
    """Functions and constants declared in a module (and its submodules), for a firmware target."""
    scope = module_sym.module_scope
    return [s for s in result.checker.symbols if s.kind in ("fn", "const") and s.scope is not None
            and s.scope.is_within(scope)]


def _what(kind: str) -> str:
    return {"cad": "a Part or Assembly", "simulation": "a robot", "manufacturing": "a CNC job", "firmware": "a module",
            "extension": "a value an extension backend lowers", "ros": "a ROS 2 package from sys.ros2(...)",
            "ftc": "an FTC OpMode from ftc.opmode(...)",
            "platformio": "firmware from fw.arm(...) or fw.glove(...)",
            "bom": "a bill of materials from bom.list(...)",
            "pcb": "a circuit board from brd.board(...)",
            "drawing": "a drawing from drw.drawing(...), drw.blueprint(...), drw.drawing_set(...) or sch.system(...)",
            "schematic": "a schematic from sch.schematic(...)"}[kind]
