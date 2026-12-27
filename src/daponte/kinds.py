"""Argument kinds for standard-library domain operations (shared by every domain).

Each domain's SIGNATURES name a kind per parameter (e.g. "length", "angles", "pinref");
check_kind reports a diagnostic and returns False when an argument does not fit.
"""

from __future__ import annotations

from . import typesys as T
from . import units
from .syntax import ArrayLit, Expr, TextLit


def check_kind(ck, ref, pname: str, kind: str, arg, at) -> bool:
    from . import std_electrical

    length = T.QType(units.dim(L=1))
    if kind == "length" and not ck._want_q((arg, at), length, str(ref), pname):
        return False
    if kind == "density" and not ck._want_q((arg, at), T.QType(units.dim(M=1, L=-3)), str(ref), pname):
        return False
    if kind == "length3":
        if not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.QType)
                and at.elem.dim == units.dim(L=1)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be three lengths, e.g. "
                             "[120 mm, 40 mm, 8 mm]", arg.span)
            return False
        elif isinstance(arg.value, ArrayLit) and len(arg.value.items) != 3:
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' needs exactly 3 lengths (x, y, z), "
                             f"found {len(arg.value.items)}", arg.span)
            return False
    if kind in ("number", "numbers", "numbers2", "numbers3"):
        want, depth = at, {"number": 0, "numbers": 1, "numbers2": 2, "numbers3": 3}[kind]
        for _ in range(depth):
            want = want.elem if isinstance(want, T.ArrayType) else None
        if not (isinstance(want, T.QType) and want.dim == units.dim()):
            what = {"number": "a plain number", "numbers": "a list of plain numbers",
                    "numbers2": "a list of lists of plain numbers", "numbers3": "a list of triangles, each three "
                    "[x, y, z] lists of plain numbers"}[kind]
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be {what} (sizes in mm), found {at}", arg.span)
            return False
    if kind == "surface" and not (isinstance(at, T.OpaqueType) and at.kind == "Surface"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a surface from cad.surface(...), found {at}",
                         arg.span)
        return False
    if kind == "sketch" and not (isinstance(at, T.OpaqueType) and at.kind == "Sketch"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a sketch, e.g. cad.rect(40 mm, 20 mm) or "
                         f"cad.circle(5 mm), found {at}", arg.span)
        return False
    if kind == "points2":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.ArrayType) and isinstance(el.elem, T.QType) and el.elem.dim == units.dim(L=1)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of [x, y] points, e.g. "
                             "[[0 mm, 0 mm], [40 mm, 0 mm], [0 mm, 30 mm]]", arg.span)
            return False
        if isinstance(arg.value, ArrayLit):
            for item in arg.value.items:
                if isinstance(item, ArrayLit) and len(item.items) != 2:
                    ck.diags.error("TYPE_MISMATCH", f"{ref}: each point needs exactly 2 lengths (x, y), "
                                     f"found {len(item.items)}", item.span)
                    return False
    if kind == "edges":
        if isinstance(at, T.FeatureType) or (isinstance(at, T.OpaqueType) and at.kind == "Edges"):
            return True
        from .cad_shapes import EDGE_SETS

        if not (isinstance(arg.value, TextLit) and arg.value.value in EDGE_SETS):
            ck.diags.error("EDGE_SELECTION_INVALID", f"{ref}: '{pname}' must be a feature of the part "
                             "(e.g. part.features.bore), cad.edges_at(points: ...) or one of "
                             + ", ".join(f'"{x}"' for x in EDGE_SETS),
                             arg.span,
                             notes=["edges are chosen by name so a later edit cannot silently pick different ones "
                                    "(spec 7.3)"])
            return False
    if kind == "position" and not isinstance(at, T.FeatureType):
        if not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.QType) and at.elem.dim == units.dim(L=1)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a position [x, y, z] or a feature of a "
                             "placed instance, e.g. [0 mm, 0 mm, 8 mm] or base.features.bore", arg.span)
            return False
        if isinstance(arg.value, ArrayLit) and len(arg.value.items) != 3:
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' needs exactly 3 lengths (x, y, z), "
                             f"found {len(arg.value.items)}", arg.span)
            return False
    if kind == "instances" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.InstanceType)):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of placed parts from asm.place(...)",
                         arg.span)
        return False
    if kind == "assembly" and not isinstance(at, T.AssemblyType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be an assembly from asm.assembly(...), found {at}",
                         arg.span)
        return False
    if kind == "moment" and not ck._want_q((arg, at), T.QType(units.dim(M=1, L=2)), str(ref), pname):
        return False
    if kind == "inertia" and not isinstance(at, T.InertiaType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be an inertia tensor, e.g. mat.inertia(...) or "
                         f"props.inertia, found {at}", arg.span)
        return False
    if kind == "massprops" and isinstance(at, T.LinkType):
        return True
    if kind == "massprops" and not isinstance(at, T.MassPropsType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be mass properties from mat.properties(part), "
                         f"found {at}", arg.span)
        return False
    if kind == "torque" and not ck._want_q((arg, at), T.QType(units.dim(M=1, L=2, T=-2), units.TORQUE),
                                           str(ref), pname):
        return False
    if kind in ("motor", "transmission") and not (isinstance(at, T.OpaqueType) and at.kind == kind.capitalize()):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a {kind} from mech.{kind}(...), found {at}",
                         arg.span)
        return False
    if kind == "duty" and not (isinstance(arg.value, TextLit) and arg.value.value in ("continuous", "peak")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"continuous\" or \"peak\"", arg.span)
        return False
    if kind == "angacc" and not ck._want_q((arg, at), T.QType(units.dim(T=-2)), str(ref), pname):
        return False
    if kind == "angjerk" and not ck._want_q((arg, at), T.QType(units.dim(T=-3)), str(ref), pname):
        return False
    if kind in ("angvels", "angaccs"):
        want = units.dim(T=-1) if kind == "angvels" else units.dim(T=-2)
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.QType) and el.dim == want):
            example = "[0 [deg/s], 30 [deg/s]]" if kind == "angvels" else "[0 [rad/s^2], 2 [rad/s^2]]"
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of joint "
                             f"{'speeds' if kind == 'angvels' else 'accelerations'}, e.g. {example}", arg.span)
            return False
    if kind == "material_name":
        from .std_material import check_name
        return check_name(ck, ref, pname, arg)
    if kind == "material" and not isinstance(at, T.MaterialType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a material, e.g. mat.named(\"pla\"), found {at}",
                         arg.span)
        return False
    if kind == "pressure" and not ck._want_q((arg, at), T.QType(units.dim(M=1, L=-1, T=-2)), str(ref), pname):
        return False
    if kind == "view_method" and not (isinstance(arg.value, TextLit) and arg.value.value in ("mesh", "box")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"mesh\" or \"box\"", arg.span)
        return False
    if kind in ("actuator", "fault_policy", "device_system", "controller", "deploy_bundle", "deploy_target"):
        want = {"controller": ("Controller", "a controller from control.controller() in a @control module"),
                "deploy_bundle": ("DeployBundle", "deploy.bundle(...)"),
                "deploy_target": ("DeployTarget", "deploy.target(...)"),"actuator": ("Actuator", "an actuator from drv.pwm_servo/bus_servo/stepper(...)"),
                "fault_policy": ("FaultPolicy", "device.fault_policy(...)"),
                "device_system": ("DeviceSystem", "device.system(...)")}[kind]
        if not (isinstance(at, T.OpaqueType) and at.kind == want[0]):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be {want[1]}, found {at}", arg.span)
            return False
    if kind == "robot_or_tree" and not isinstance(at, (T.RobotType, T.TreeType)):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a robot from mech.chain(...) or kin.tree(...), "
                       f"found {at}", arg.span)
        return False
    if kind == "drive" and not (isinstance(at, T.OpaqueType) and at.kind == "Drive"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a drivetrain from kin.drive(...), found {at}", arg.span)
        return False
    if kind == "tree" and not isinstance(at, T.TreeType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a robot from kin.tree(...), found {at}", arg.span)
        return False
    if kind == "drivers" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.OpaqueType)
                                  and at.elem.kind == "DriverReq"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of deploy.driver(...)", arg.span)
        return False
    if kind in ("signal", "event", "stream"):
        ok = isinstance(at, T.SignalType) and (kind == "stream" or (at.rate is None) == (kind == "event"))
        if not ok:
            want = {"signal": "a periodic Signal<T, rate>", "event": "an Event<T>",
                    "stream": "a Signal or Event"}[kind]
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be {want}, found {at}", arg.span)
            return False
    if kind == "collision_view" and not (isinstance(at, T.ViewType) and at.view == "collision"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from cad.collision(...), found {at}", arg.span)
        return False
    if kind == "mech_view" and not (isinstance(at, T.OpaqueType) and at.kind == "MechView"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from comp.mechanical(...), found {at}", arg.span)
        return False
    if kind == "elecpart" and not isinstance(at, T.ElecPartType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be an electrical part, found {at}", arg.span)
        return False
    if kind == "mech_source" and not (isinstance(arg.value, TextLit) and arg.value.value in ("design", "measured")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must say where the numbers came from: \"design\" "
                         "(computed from the design geometry) or \"measured\"", arg.span)
        return False
    if kind == "comp_params" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.OpaqueType)
                                      and at.elem.kind == "ComponentParam"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of comp.param(...)", arg.span)
        return False
    if kind == "map_boxes" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.OpaqueType)
                                    and at.elem.kind == "MapBox"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of map.box(...)", arg.span)
        return False
    if kind == "occupancy_map" and not isinstance(at, T.MapType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from map.grid(...), found {at}", arg.span)
        return False
    if kind in ("nav_base", "nav_route"):
        want = {"nav_base": "NavBase", "nav_route": "Route"}[kind]
        if not (isinstance(at, T.OpaqueType) and at.kind == want):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a {want} (nav.{'base' if kind == 'nav_base' else 'route'}"
                             f"(...)), found {at}", arg.span)
            return False
    if kind == "series_list" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.SeriesType)):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of series (viz.joint, viz.stream, viz.log)",
                         arg.span)
        return False
    if kind == "series_kind" and not (isinstance(arg.value, TextLit)
                                      and arg.value.value in ("commanded", "simulated", "estimated", "measured")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must say what the values are: \"commanded\", "
                         "\"simulated\", \"estimated\" or \"measured\"", arg.span)
        return False
    if kind == "runlog" and not isinstance(at, T.RunLogType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from record.load(...), found {at}", arg.span)
        return False
    if kind == "sensor_streams" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.SensorStreamType)):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of streams from sensor.recording(...)",
                         arg.span)
        return False
    if kind == "motion_model" and not (isinstance(arg.value, TextLit)
                                       and arg.value.value in ("constant", "constant_velocity")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"constant\" or \"constant_velocity\"", arg.span)
        return False
    if kind == "estimate" and not isinstance(at, T.EstimateType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from est.kalman(...), found {at}", arg.span)
        return False
    if kind == "matrix":
        el = at.elem.elem if isinstance(at, T.ArrayType) and isinstance(at.elem, T.ArrayType) else None
        if not (isinstance(el, T.QType) and el.is_plain_scalar):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a matrix of plain numbers, e.g. [[1, 0], [0, 1]]",
                             arg.span)
            return False
    if kind == "camera" and not isinstance(at, T.CameraType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from vision.camera(...), found {at}", arg.span)
        return False
    if kind in ("pixel", "pixels4"):
        el = at.elem if isinstance(at, T.ArrayType) else None
        if kind == "pixels4":
            el = el.elem if isinstance(el, T.ArrayType) else None
        if not (isinstance(el, T.QType) and el.is_plain_scalar):
            example = "[400, 260]" if kind == "pixel" else "[[u, v], [u, v], [u, v], [u, v]]"
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be pixel coordinates (plain numbers), e.g. {example}",
                             arg.span)
            return False
    if kind == "score_meaning" and not (isinstance(arg.value, TextLit)
                                        and arg.value.value in ("detector score", "calibrated probability")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"detector score\" or \"calibrated probability\"",
                         arg.span)
        return False
    if kind == "clock" and type(at).__name__ != "ClockRef":
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a clock name declared with `clock name;`", arg.span)
        return False
    if kind == "frequency" and not ck._want_q((arg, at), T.QType(units.dim(T=-1), units.FREQUENCY), str(ref), pname):
        return False
    if kind == "range2":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not isinstance(el, T.QType):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be [low, high], e.g. [-90 deg, 90 deg]", arg.span)
            return False
        if isinstance(arg.value, ArrayLit) and len(arg.value.items) != 2:
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' needs exactly [low, high]", arg.span)
            return False
    if kind == "sensor" and not isinstance(at, T.SensorType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from sensor.define(...), found {at}", arg.span)
        return False
    if kind == "sensor_stream" and not isinstance(at, T.SensorStreamType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from sensor.recording(...), found {at}", arg.span)
        return False
    if kind == "timestamp" and not isinstance(at, T.TimestampType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a Timestamp, e.g. timestamp(1.5 s, clock: board)",
                         arg.span)
        return False
    if kind == "ports" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.OpaqueType)
                                and at.elem.kind == "BoardPort"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list from pcb.port(...)", arg.span)
        return False
    if kind == "board_view" and not (isinstance(at, T.OpaqueType) and at.kind == "BoardView"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from pcb.electrical_view(...), found {at}", arg.span)
        return False
    if kind == "check_policy" and not (isinstance(arg.value, TextLit) and arg.value.value in ("required", "exploratory")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"required\" or \"exploratory\"", arg.span)
        return False
    if kind == "facing" and not (isinstance(arg.value, TextLit) and arg.value.value in ("+x", "-x", "+y", "-y")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"+x\", \"-x\", \"+y\" or \"-y\" in the "
                         "board frame (a connector's mating direction is authored, never guessed)", arg.span)
        return False
    if kind == "snapshot" and not isinstance(at, T.SnapshotType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a board snapshot from pcb.load_snapshot(...), "
                         f"found {at}", arg.span)
        return False
    if kind == "gender" and not (isinstance(arg.value, TextLit) and arg.value.value in ("plug", "receptacle")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"plug\" or \"receptacle\"", arg.span)
        return False
    if kind in ("connector", "contact"):
        want = kind.capitalize()
        if not (isinstance(at, T.OpaqueType) and at.kind == want):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a {kind} from elec.{kind}(...), found {at}",
                             arg.span)
            return False
    if kind in ("mates", "cables"):
        want = {"mates": "Mate", "cables": "Cable"}[kind]
        if not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.OpaqueType) and at.elem.kind == want):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list from elec.{want.lower()}(...)", arg.span)
            return False
    if kind == "contactmap":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.ArrayType) and T.is_int(el.elem)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be pairs of contact numbers, e.g. [[1, 1], [2, 3]]",
                             arg.span)
            return False
        if isinstance(arg.value, ArrayLit):
            for item in arg.value.items:
                if isinstance(item, ArrayLit) and len(item.items) != 2:
                    ck.diags.error("TYPE_MISMATCH", f"{ref}: each pair is [contact at the 'from' end, contact at the "
                                     f"'to' end], found {len(item.items)} numbers", item.span)
                    return False
    if kind == "charge" and not ck._want_q((arg, at), T.QType(units.dim(I=1, T=1)), str(ref), pname):
        return False
    if kind == "phases" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.OpaqueType)
                                 and at.elem.kind == "PowerPhase"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of phases from elec.phase(...)", arg.span)
        return False
    if kind in ("plane_name", "face_name"):
        from .cad_shapes import FACES, PLANES

        allowed = PLANES if kind == "plane_name" else FACES
        if not (isinstance(arg.value, TextLit) and arg.value.value in allowed):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be one of " + ", ".join(f'"{x}"' for x in allowed),
                           arg.span)
            return False
    if kind in ("segments", "sketches"):
        want = "Segment" if kind == "segments" else "Sketch"
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.OpaqueType) and el.kind == want):
            example = ("[cad.line([40 mm, 0 mm]), cad.tangent([40 mm, 20 mm])]" if kind == "segments"
                       else '[cad.circle(20 mm), cad.on(cad.circle(10 mm), plane: "xy", at: 30 mm)]')
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of "
                           f"{'segments' if kind == 'segments' else 'sketches'}, e.g. {example}", arg.span)
            return False
    if kind == "points3":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.ArrayType) and isinstance(el.elem, T.QType) and el.elem.dim == units.dim(L=1)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of [x, y, z] points, e.g. "
                             "[[0 mm, 0 mm, 0 mm], [0 mm, 20 mm, 40 mm]]", arg.span)
            return False
        if isinstance(arg.value, ArrayLit):
            for item in arg.value.items:
                if isinstance(item, ArrayLit) and len(item.items) != 3:
                    ck.diags.error("TYPE_MISMATCH", f"{ref}: each point needs exactly 3 lengths (x, y, z), "
                                     f"found {len(item.items)}", item.span)
                    return False
    if kind == "vec3":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.QType) and el.is_plain_scalar):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be three numbers, e.g. [0, 1, 0]", arg.span)
            return False
        if isinstance(arg.value, ArrayLit) and len(arg.value.items) != 3:
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' needs exactly 3 numbers (x, y, z), "
                             f"found {len(arg.value.items)}", arg.span)
            return False
    if kind == "tangent2":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.QType) and (el.is_plain_scalar or el.dim == units.dim(L=1))):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be two numbers (a direction) or two lengths (a "
                             "derivative), e.g. [0, 1] or [0 mm, 40 mm]", arg.span)
            return False
        if isinstance(arg.value, ArrayLit) and len(arg.value.items) != 2:
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' needs exactly 2 values (x, y), "
                             f"found {len(arg.value.items)}", arg.span)
            return False
    if kind == "vec2":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.QType) and el.is_plain_scalar):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be two numbers, e.g. [0, 1]", arg.span)
            return False
        if isinstance(arg.value, ArrayLit) and len(arg.value.items) != 2:
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' needs exactly 2 numbers (x, y), "
                             f"found {len(arg.value.items)}", arg.span)
            return False
    if kind == "assemblies":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not isinstance(el, T.AssemblyType):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of assemblies", arg.span)
            return False
    if kind == "asm_joints":
        el = at.elem if isinstance(at, T.ArrayType) else None
        if not (isinstance(el, T.OpaqueType) and el.kind == "AsmJoint"):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of asm.joint(...)", arg.span)
            return False
    if kind == "length2":
        if not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.QType) and at.elem.dim == units.dim(L=1)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be two lengths, e.g. [300 mm, 200 mm]", arg.span)
            return False
        if isinstance(arg.value, ArrayLit) and len(arg.value.items) != 2:
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' needs exactly 2 lengths (x, y), found "
                             f"{len(arg.value.items)}", arg.span)
            return False
    if kind == "parts" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.PartType)):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of parts", arg.span)
        return False
    if kind in ("laser_sheet", "laser_cutter"):
        want = {"laser_sheet": "LaserSheet", "laser_cutter": "LaserCutter"}[kind]
        if not (isinstance(at, T.OpaqueType) and at.kind == want):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from laser.{kind.split('_')[1]}(...), "
                             f"found {at}", arg.span)
            return False
    if kind == "print_material":
        from .std_print3d import MATERIALS
        if not (isinstance(arg.value, TextLit) and arg.value.value in MATERIALS):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be one of {', '.join(MATERIALS)}", arg.span,
                             notes=["each material sets the slicer's temperatures and filament density"])
            return False
    if kind in ("printer", "print_settings"):
        want = {"printer": "Printer", "print_settings": "PrintSettings"}[kind]
        if not (isinstance(at, T.OpaqueType) and at.kind == want):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be from p3.{'printer' if kind == 'printer' else 'settings'}(...), "
                             f"found {at}", arg.span)
            return False
    if kind == "dialect" and not (isinstance(arg.value, TextLit) and arg.value.value in ("generic", "linuxcnc")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"generic\" or \"linuxcnc\"", arg.span)
        return False
    if kind == "calibration" and not (isinstance(at, T.OpaqueType) and at.kind == "Calibration"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a calibration from meas.fit_offsets(...)", arg.span)
        return False
    if kind == "decision_rule" and not (isinstance(arg.value, TextLit) and arg.value.value in ("guard_band", "simple")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"guard_band\" or \"simple\"", arg.span,
                         notes=["results near a tolerance limit need an explicit decision rule (spec 9.8)"])
        return False
    if kind == "distribution" and not isinstance(at, T.DistributionType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a distribution, e.g. scn.uniform(0 g, 200 g)",
                         arg.span)
        return False
    if kind == "text_literal" and not isinstance(arg.value, TextLit):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be written as text in the source, not computed",
                         arg.span, notes=["it is known before anything runs: a file the build tracks, a name "
                                          "the checker matches, or a choice from a fixed set"])
        return False
    if kind == "force" and not ck._want_q((arg, at), T.QType(units.dim(M=1, L=1, T=-2)), str(ref), pname):
        return False
    if kind == "support" and not (isinstance(arg.value, TextLit) and arg.value.value in ("cantilever", "simply_supported")):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"cantilever\" or \"simply_supported\"", arg.span)
        return False
    if kind == "failure":
        if isinstance(at, T.OpaqueType) and at.kind == "TaskStep":
            return True
        if not (isinstance(arg.value, TextLit) and arg.value.value in ("abort", "retry")):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be \"abort\", \"retry\" or a recovery step",
                             arg.span)
            return False
    if kind == "testresult" and not (isinstance(at, T.OpaqueType) and at.kind == "TestResult"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a check result (pass/fail/unknown), e.g. "
                         "motion.collision_check(...)", arg.span)
        return False
    if kind == "steps_list" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.OpaqueType)
                                     and at.elem.kind == "TaskStep"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of steps from task.step(...)", arg.span)
        return False
    if kind == "task" and not (isinstance(at, T.OpaqueType) and at.kind == "Task"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a task from task.sequence(...)", arg.span)
        return False
    if kind == "part_or_instance":
        if isinstance(at, (T.PartType, T.InstanceType)):
            return True
        kind = "part"
    if kind == "part_or_measured":
        if isinstance(at, T.PartType) or (isinstance(at, T.ViewType) and at.view == "measured"):
            return True
        kind = "part"
    if kind == "part" and isinstance(at, T.ViewType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' needs the design part, but this is a {at.view} view of it",
                         arg.span, notes=["a derived view never stands in for design geometry used for manufacturing "
                                          "or mass (spec 7.4)"],
                         help="pass the part the view was made from")
        return False
    if kind == "part" and not isinstance(at, T.PartType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a Part, found {at}", arg.span)
        return False
    if kind == "name":
        if not (isinstance(arg.value, TextLit) and arg.value.value.isidentifier()):
            ck.diags.error("FEATURE_NAME_INVALID", f"{ref}: '{pname}' must be a text literal that is "
                             'a valid name, e.g. "elbow"', arg.span,
                             notes=["names are checked before anything runs, so they must be "
                                    "written directly in the source"])
            return False
        else:
            pass
    if kind == "id":
        # an instance's id: a name written in the source, or text worked out when the program runs ("hub_" + text(i))
        if isinstance(arg.value, TextLit):
            if not arg.value.value.isidentifier():
                ck.diags.error("FEATURE_NAME_INVALID", f"{ref}: '{pname}' must be a valid name (letters, digits and _, "
                               'not starting with a digit), e.g. "elbow"', arg.span)
                return False
        elif not isinstance(at, (T.TextType, T.ErrorType)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be text, e.g. \"hub\" or \"hub_\" + text(i)", arg.span)
            return False
    if kind == "angle" and not ck._want_q((arg, at), T.ANGLE, str(ref), pname):
        return False
    if kind == "mass" and not ck._want_q((arg, at), T.QType(units.dim(M=1)), str(ref), pname):
        return False
    if kind == "axis_any":
        # "x", "y" or "z", or any direction as three numbers
        el = at.elem if isinstance(at, T.ArrayType) else None
        if isinstance(arg.value, TextLit) and arg.value.value in ("x", "y", "z"):
            return True
        if not (isinstance(el, T.QType) and el.is_plain_scalar):
            ck.diags.error("AXIS_INVALID", f'{ref}: \'{pname}\' must be "x", "y", "z" or a direction as three '
                           'numbers, e.g. [1, 1, 0]', arg.span)
            return False
        if isinstance(arg.value, ArrayLit) and len(arg.value.items) != 3:
            ck.diags.error("AXIS_INVALID", f"{ref}: '{pname}' needs exactly 3 numbers (x, y, z), "
                             f"found {len(arg.value.items)}", arg.span)
            return False
    if kind == "axis":
        if not (isinstance(arg.value, TextLit) and arg.value.value in ("x", "y", "z")):
            ck.diags.error("AXIS_INVALID", f'{ref}: \'{pname}\' must be "x", "y" or "z"', arg.span)
            return False
    if kind == "frame" and ck._want_frame((arg, at), str(ref)) is None:
        return False
    if kind == "joints":
        if not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.JointType)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of joints, "
                             "e.g. [mech.revolute(...), ...]", arg.span)
            return False
        elif isinstance(arg.value, ArrayLit):
            seen: dict[str, Expr] = {}
            for item in arg.value.items:
                jt = ck.node_types.get(id(item))
                jn = jt.joint if isinstance(jt, T.JointType) else ""
                if jn and jn in seen:
                    ck.diags.error("JOINT_DUPLICATE", f"two joints are named '{jn}'", item.span,
                                     secondary=[(seen[jn].span, "first joint with this name")])
                    return False
                seen.setdefault(jn, item)
    if kind == "robot" and not isinstance(at, T.RobotType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a robot from mech.chain(...), "
                         f"found {at}", arg.span)
        return False
    if kind == "angles":
        if isinstance(at, T.JointVectorType):
            return True  # robot identity is checked by the domain, which knows the robot
        if not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.QType)
                and at.elem.kind == units.ANGLE):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of joint angles, "
                             "e.g. [0 deg, 30 deg, 45 deg]", arg.span)
            return False
    if kind == "time" and not ck._want_q((arg, at), T.QType(units.dim(T=1)), str(ref), pname):
        return False
    if kind == "stiffness" and not ck._want_q(
            (arg, at), T.QType(units.dim(M=1, L=2, T=-2)), str(ref), pname):
        return False
    if kind == "stiffnesses":  # one stiffness for every joint, or a list with one per joint
        stiff = units.dim(M=1, L=2, T=-2)
        one = isinstance(at, T.QType) and at.dim == stiff
        each = isinstance(at, T.ArrayType) and isinstance(at.elem, T.QType) and at.elem.dim == stiff
        if not (one or each):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a stiffness, e.g. 40 [N*m/rad], or a list with "
                           "one per joint", arg.span)
            return False
    if kind == "torques":
        if not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.QType)
                and at.elem.dim == units.dim(M=1, L=2, T=-2)):
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of torques, one per "
                             "joint, e.g. [0.5 [N*m], ...]", arg.span)
            return False
    if kind == "angvel" and not ck._want_q(
            (arg, at), T.QType(units.dim(T=-1), units.ANGULAR_VELOCITY), str(ref), pname):
        return False
    if kind == "zone" and not isinstance(at, T.ZoneType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a keep-out zone from "
                         f"motion.keepout(...), found {at}", arg.span)
        return False
    if kind == "zones" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.ZoneType)):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of keep-out zones", arg.span)
        return False
    if kind == "trajectory" and not isinstance(at, T.TrajectoryType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a trajectory from "
                         f"motion.joint_path(...), found {at}", arg.span)
        return False
    if kind == "text" and not isinstance(at, T.TextType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be text, e.g. \"6061 aluminum\"", arg.span)
        return False
    if kind == "count" and not T.is_int(at):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a whole number (Int), found {at}", arg.span,
                       help=f"write it without a decimal point, e.g. {pname}: 2")
        return False
    if kind == "quantity" and not isinstance(at, T.QType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a number or quantity, found {at}", arg.span)
        return False
    if kind == "scalar" and not (isinstance(at, T.QType) and at.is_plain_scalar and not at.tol):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a plain number, found {at}", arg.span)
        return False
    if kind == "speed" and not ck._want_q((arg, at), T.QType(units.dim(L=1, T=-1)), str(ref), pname):
        return False
    if kind == "feature" and not isinstance(at, T.FeatureType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a named feature of a part, e.g. "
                         "forearm.features.elbow_bore", arg.span)
        return False
    if kind in ("tool", "stock", "machine", "job") and not (
            isinstance(at, T.OpaqueType) and at.kind == kind.capitalize()):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a {kind} from cnc.{ 'end_mill or cnc.drill_bit' if kind == 'tool' else kind}(...), found {at}", arg.span)
        return False
    if kind == "steps" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.OpaqueType)
                                  and at.elem.kind == "Step"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of machining steps", arg.span)
        return False
    if kind == "direction" and not (isinstance(at, T.FramedType) and at.geo == "Direction"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a Direction, e.g. "
                         "direction(0, 0, -1, frame: base)", arg.span)
        return False
    if kind == "pinname":
        if not (isinstance(arg.value, TextLit) and arg.value.value.isidentifier()):
            ck.diags.error("ELEC_PIN_INVALID", f"{ref}: a pin name must be a text literal that is a valid "
                             'name, e.g. "signal" or "vplus"', arg.span)
            return False
    if kind == "pinkind":
        if not (isinstance(arg.value, TextLit) and arg.value.value in std_electrical.PIN_KINDS):
            ck.diags.error("ELEC_PIN_INVALID", f"{ref}: kind must be one of "
                             f"{', '.join(std_electrical.PIN_KINDS)} (as text)", arg.span)
            return False
    if kind == "voltage" and not ck._want_q(
            (arg, at), T.QType(units.dim(M=1, L=2, T=-3, I=-1)), str(ref), pname):
        return False
    if kind == "current" and not ck._want_q((arg, at), T.QType(units.dim(I=1)), str(ref), pname):
        return False
    if kind == "pinref" and not isinstance(at, T.PinType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a pin, e.g. servo.pins.signal", arg.span)
        return False
    if kind in ("pindefs", "elecparts", "wires"):
        want = {"pindefs": "PinDef", "elecparts": None, "wires": "Wire"}[kind]
        good = isinstance(at, T.ArrayType) and (
            isinstance(at.elem, T.ElecPartType) if want is None
            else isinstance(at.elem, T.OpaqueType) and at.elem.kind == want)
        if not good:
            what = {"pindefs": "elec.pin(...) entries", "elecparts": "electrical parts",
                    "wires": "elec.wire(...) entries"}[kind]
            ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of {what}", arg.span)
            return False
    if kind == "circuit" and not (isinstance(at, T.OpaqueType) and at.kind == "Circuit"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a circuit from elec.circuit(...)",
                         arg.span)
        return False
    if kind == "point" and not (isinstance(at, T.FramedType) and at.geo == "Point"):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a Point, found {at}", arg.span)
        return False
    if kind == "rotation" and not isinstance(at, T.RotationType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a Rotation, e.g. rot_y(180 deg) or "
                       "rot_z(90 deg).then(rot_x(30 deg))", arg.span)
        return False
    if kind == "bool" and not isinstance(at, T.BoolType):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be true or false, found {at}", arg.span)
        return False
    if kind == "textlist" and not (isinstance(at, T.ArrayType) and isinstance(at.elem, T.TextType)):
        ck.diags.error("TYPE_MISMATCH", f"{ref}: '{pname}' must be a list of names in quotes, "
                       'e.g. ["pedestal"]', arg.span)
        return False
    return True
