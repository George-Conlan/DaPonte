"""Registry of standard-library domains (spec 14.1: domains register qualified names).

A domain is a std module (e.g. std.cad) tied to the annotation that may import it (@cad).
Its Python module provides:
    SIGNATURES                         parameter names and kinds per operation (checked by kinds.py)
    ret_type(ck, fn, bound, call)      static result type, plus domain-specific checks
    call(ev, fn, call, env, owner)     evaluation
The checker and evaluator only dispatch through REGISTRY, so adding a domain never edits them.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import ModuleType

from . import std_assembly, std_cad, std_cnc, std_dynamics, std_analysis, std_material, std_measure, std_print3d, std_laser, std_pcb, std_sensor, std_vision, std_estimate, std_record, std_visualize, std_navigate, std_component, std_signal, std_control, std_device, std_deploy, std_teleop, std_fea, std_cfd, std_kinematics, std_system, std_ftc, std_aerial, std_marine, std_engine, std_jet, std_rotor, std_vehicle, std_battery, std_motor, std_hv, std_aircraft, std_composite, std_product, std_electronics, std_replay, std_scenario, std_task, std_electrical, std_test, std_mechanics, std_motion, std_sim, std_firmware, std_bom, std_parallel, std_ik, std_balance, std_arm, std_cable, std_continuum, std_medical, std_board, std_drawing, std_fleet, std_humanoid, std_frc, std_schematic


@dataclass(frozen=True)
class Domain:
    namespace: str  # e.g. "std.cad"
    annotation: str  # the annotation whose modules may import it, e.g. "cad"
    module: ModuleType

    @property
    def signatures(self) -> dict:
        return self.module.SIGNATURES  # type: ignore[no-any-return]


REGISTRY: dict[str, Domain] = {}


def register(namespace: str, annotation: str, module: ModuleType) -> None:
    if namespace in REGISTRY:
        raise ValueError(f"domain {namespace} is already registered")  # spec 14.1: no silent replacement
    REGISTRY[namespace] = Domain(namespace, annotation, module)


register("std.cad", "cad", std_cad)
from . import std_io  # noqa: E402
register("std.io", "*", std_io)  # files and the console, for programs run by `daponte run` (item 178c)
from . import std_tool  # noqa: E402
register("std.tool", "*", std_tool)  # outside tools run from a constant, for drivers in Da Ponte (item 178i)
register("std.assembly", "cad", std_assembly)
register("std.material", "cad", std_material)
register("std.mechanics", "mechanics", std_mechanics)
register("std.dynamics", "mechanics", std_dynamics)
register("std.parallel", "mechanics", std_parallel)
register("std.ik", "mechanics", std_ik)
register("std.balance", "mechanics", std_balance)
register("std.arm", "mechanics", std_arm)
register("std.cable", "mechanics", std_cable)
register("std.continuum", "mechanics", std_continuum)
register("std.medical", "mechanics", std_medical)
register("std.board", "electrical", std_board)
register("std.schematic", "electrical", std_schematic)
register("std.drawing", "cad", std_drawing)
register("std.fleet", "navigate", std_fleet)
register("std.humanoid", "mechanics", std_humanoid)
register("std.frc", "*", std_frc)  # FRC robots: any module, like std.ftc
register("std.sim", "sim", std_sim)
register("std.motion", "motion", std_motion)
register("std.cnc", "fabricate", std_cnc)
register("std.print3d", "fabricate", std_print3d)
register("std.laser", "fabricate", std_laser)
register("std.electrical", "electrical", std_electrical)
register("std.pcb", "electrical", std_pcb)
register("std.test", "test", std_test)
register("std.task", "task", std_task)
register("std.measure", "measure", std_measure)
register("std.sensor", "sensor", std_sensor)
register("std.vision", "sensor", std_vision)
register("std.estimate", "sensor", std_estimate)
register("std.record", "record", std_record)
register("std.component", "component", std_component)
register("std.map", "navigate", std_navigate.map_module)  # type: ignore[arg-type]
register("std.navigate", "navigate", std_navigate.nav_module)  # type: ignore[arg-type]
register("std.control", "control", std_control)
register("std.driver", "device", std_device.driver_module)  # type: ignore[arg-type]
register("std.device", "device", std_device.device_module)  # type: ignore[arg-type]
register("std.deploy", "device", std_deploy)
register("std.teleop", "teleop", std_teleop)
register("std.firmware", "device", std_firmware)
register("std.fea", "test", std_fea)
register("std.cfd", "test", std_cfd)
register("std.kinematics", "mechanics", std_kinematics)
register("std.ftc", "*", std_ftc)
register("std.aerial", "*", std_aerial)  # drones: any module
register("std.marine", "*", std_marine)  # underwater vehicles: any module
register("std.engine", "*", std_engine)  # piston engines: any module
register("std.jet", "*", std_jet)  # gas turbines: any module
register("std.rotor", "*", std_rotor)  # rotordynamics: any spinning shaft
register("std.vehicle", "*", std_vehicle)  # road vehicles: any module
register("std.battery", "*", std_battery)  # traction batteries: any module
register("std.motor", "*", std_motor)  # traction motors: any module
register("std.hv", "*", std_hv)  # high-voltage systems: any module
register("std.aircraft", "*", std_aircraft)  # aircraft: any module
register("std.composite", "*", std_composite)  # laminates: any module
register("std.product", "*", std_product)
register("std.bom", "*", std_bom)  # a bill of materials: any module  # consumer products: any module
register("std.electronics", "*", std_electronics)  # boards and enclosures: any module
register("std.system", "*", std_system)  # a whole robot spans domains
register("std.signal", "*", std_signal)  # runtime streams between components of any domain (spec 6.9)
register("std.visualize", "*", std_visualize)  # no annotation: any module may plot (spec 9.10)
register("std.scenario", "sim", std_scenario)
register("std.replay", "motion", std_replay)  # replay is analysis first: no simulator needed
register("std.analysis", "test", std_analysis)  # margins and engineering checks: the same three-outcome rules
