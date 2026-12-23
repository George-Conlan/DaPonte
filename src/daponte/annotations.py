"""The revision 0.5 annotation catalog (spec Section 4).

16 domain annotations + 4 role annotations. Each entry records its standard
namespaces, the release gate that makes it available, whether it belongs to
the first edition (Section 4.4), and its argument schema.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .typesys import QType
from .units import FREQUENCY, dim


@dataclass(frozen=True)
class ArgSpec:
    name: str
    required: bool
    quantity: QType | None = None  # for quantity-valued args
    choices: tuple[str, ...] = ()  # for symbol-valued args


@dataclass(frozen=True)
class AnnotationSpec:
    name: str
    category: str  # "domain" | "role"
    owns: str
    namespaces: tuple[str, ...]
    milestone: str
    first_edition: bool = False
    args: tuple[ArgSpec, ...] = field(default_factory=tuple)


FABRICATION_PROCESSES = ("cnc", "print3d", "laser")

CATALOG: dict[str, AnnotationSpec] = {
    a.name: a
    for a in [
        # ---- domain annotations
        AnnotationSpec("cad", "domain", "parametric geometry, features, placement, materials",
                       ("std.cad", "std.assembly", "std.material"), "M2", True),
        AnnotationSpec("mechanics", "domain", "links, joints, kinematics, dynamics",
                       ("std.mechanics", "std.kinematics", "std.dynamics"), "M3", True),
        AnnotationSpec("electrical", "domain", "wiring, power budgets, optional PCB snapshots",
                       ("std.electrical", "std.power", "std.pcb"), "M6"),
        AnnotationSpec("motion", "domain", "paths, trajectories, keep-out zones",
                       ("std.motion",), "M3", True),
        AnnotationSpec("task", "domain", "sequences and state machines", ("std.task",), "M3"),
        AnnotationSpec("control", "domain", "feedback loops at a declared rate", ("std.control",),
                       "M3", args=(ArgSpec("rate", True, QType(dim(T=-1), FREQUENCY)),
                                   ArgSpec("max_input_age", False, QType(dim(T=1))))),
        AnnotationSpec("teleop", "domain", "operator input, retargeting, demonstrations",
                       ("std.teleop",), "M5", True),
        AnnotationSpec("sensor", "domain", "sensors, cameras, state estimation",
                       ("std.sensor", "std.vision", "std.estimate"), "M5"),
        AnnotationSpec("navigate", "domain", "maps and mobile navigation",
                       ("std.map", "std.navigate"), "post-M7"),
        AnnotationSpec("sim", "domain", "simulation, scenarios, replay",
                       ("std.sim", "std.scenario", "std.replay"), "M3", True),
        AnnotationSpec("test", "domain", "assertions and engineering analysis",
                       ("std.test", "std.analysis", "std.fea", "std.cfd"), "M3"),
        AnnotationSpec("optimize", "domain", "design search and choose resolution",
                       ("std.optimize",), "M6"),
        AnnotationSpec("measure", "domain", "calibration and inspection",
                       ("std.calibrate", "std.inspect"), "M6"),
        AnnotationSpec("fabricate", "domain", "CNC, 3D printing, laser cutting",
                       ("std.cnc", "std.print3d", "std.laser"), "M4",
                       args=(ArgSpec("process", True, choices=FABRICATION_PROCESSES),)),
        AnnotationSpec("device", "domain", "installed devices, drivers, deployment",
                       ("std.device", "std.driver", "std.deploy"), "M5", True),
        AnnotationSpec("record", "domain", "timestamped capture and provenance",
                       ("std.record",), "M6"),
        # ---- role annotations
        AnnotationSpec("library", "role", "reusable source-module API", (), "M1",
                       args=(ArgSpec("implements", False),)),
        AnnotationSpec("component", "role", "coordinated views of a physical component", (), "M2",
                       args=(ArgSpec("implements", False),)),
        AnnotationSpec("interface", "role", "required/provided operations and ports", (), "M3"),
        AnnotationSpec("backend", "role", "target-specific implementation", (), "M7",
                       args=(ArgSpec("implements", False),)),
        # item 178j: its body-less functions are C functions, called from native programs
        AnnotationSpec("native", "role", "C and C++ functions a native program calls", (), "M7",
                       args=(ArgSpec("header", False), ArgSpec("sources", False), ArgSpec("libraries", False),
                             ArgSpec("include", False), ArgSpec("library_paths", False), ArgSpec("free", False))),
    ]
}

# Revision 0.4 annotations removed in 0.5 → replacement text (spec Section 4.3).
REMOVED: dict[str, str] = {
    "assembly": "@cad with std.assembly",
    "material": "@cad with std.material",
    "kinematics": "@mechanics with std.kinematics",
    "dynamics": "@mechanics with std.dynamics",
    "power": "@electrical with std.power",
    "pcb": "@electrical with std.pcb",
    "vision": "@sensor with std.vision",
    "estimate": "@sensor with std.estimate",
    "map": "@navigate with std.map",
    "scenario": "@sim with std.scenario",
    "replay": "@sim with std.replay",
    "analysis": "@test with std.analysis",
    "calibrate": "@measure with std.calibrate",
    "inspect": "@measure with std.inspect",
    "cnc": "@fabricate(process: cnc)",
    "print3d": "@fabricate(process: print3d)",
    "laser": "@fabricate(process: laser)",
    "driver": "@device with std.driver",
    "deploy": "@device with std.deploy",
    "visualize": "no annotation; import std.visualize",
}

# What this build implements. Everything else in the catalog is reserved and
# must produce ANNOTATION_NOT_YET_SUPPORTED (spec 1.2, 4.4).
SUPPORTED_IN_THIS_BUILD = {"library", "mechanics", "motion", "electrical", "test", "task", "optimize", "measure", "sensor", "record", "navigate", "component", "interface", "backend", "control", "device", "teleop", "native"}

# Annotations implemented in this build but backed by an optional external library.
NEEDS_BACKEND = {"cad": "pip install cadquery", "sim": "pip install mujoco"}


def is_supported(name: str) -> bool:
    if name in SUPPORTED_IN_THIS_BUILD:
        return True
    if name == "cad":
        from . import std_cad

        return std_cad.available()
    if name == "fabricate":
        return True  # per-process availability is checked on the `process` argument
    if name == "sim":
        from . import std_sim

        return std_sim.available()
    return False


def namespace_milestone(path: str) -> str | None:
    """Release gate for a std namespace such as 'std.kinematics', if catalogued."""
    for spec in CATALOG.values():
        if path in spec.namespaces:
            return spec.milestone
    if path in ("std.visualize", "std.signal", "std.system", "std.ftc", "std.aerial", "std.marine", "std.engine", "std.jet", "std.rotor", "std.vehicle", "std.battery", "std.motor", "std.hv", "std.aircraft", "std.composite", "std.product", "std.chip", "std.electronics"):
        return "M3"
    return None


def closest(name: str) -> str | None:
    import difflib

    m = difflib.get_close_matches(name, list(CATALOG), n=1, cutoff=0.6)
    return m[0] if m else None
