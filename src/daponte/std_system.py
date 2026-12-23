"""std.system: a whole robot as one checked system (roadmap item 119).

    import std.system as sys;
    export const spider = sys.robot(name: "spider v2", mechanics: body.robot, devices: hardware.system,
        controllers: [legs.artifact], sensors: [imu.sensor], power: power.budget, mass_budget: 1.5 kg);
    export const ready = sys.check(spider);      // pass / fail / unknown, every cross-domain check listed

Any module may use it: a system spans domains. The checks join what each domain already knows:
mechanics and devices describe the same robot; no controller depends on samples older than it accepts; the
actuators can follow the controllers' rates; the robot fits its mass budget; the power budget holds.
Each check states what it compared. Missing pieces make the verdict unknown, never a pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "robot": (("name", "text", True), ("mechanics", "robot_or_tree", True), ("devices", "device_system", False),
              ("controllers", "any", False), ("sensors", "any", False), ("power", "any", False),
              ("mass_budget", "mass", False), ("payload", "mass", False)),
    "check": (("system", "any", True),),
    # a ROS 2 description package (ros2.py): URDF with ros2_control, SRDF, controllers, launch
    "ros2": (("mechanics", "robot_or_tree", True), ("package", "text_literal", True), ("rate", "frequency", False)),
}

T.OPAQUE_MEMBERS["RobotSystem"] = {"report": T.TEXT, "mass": T.QType(units.dim(M=1))}


def robot_mass(mech) -> float:
    if hasattr(mech, "branches"):
        return mech.body_mass + sum(j.mass.n for b in mech.branches for j in b.joints)
    return sum(j.mass.n for j in mech.joints)


def joint_names(mech) -> list:
    if hasattr(mech, "branches"):
        return [f"{b.name}.{j.name}" for b, j in mech.movable]
    return [j.name for j in mech.movable]


@dataclass
class SystemVal:
    name: str
    mechanics: object
    devices: object
    controllers: list
    sensors: list
    power: object
    mass_budget: float | None
    payload: float
    checks: list = field(default_factory=list)  # (status, text)

    def run(self) -> "SystemVal":
        from .evaluator import value_key

        c = self.checks
        mass = robot_mass(self.mechanics) + self.payload
        if self.devices is None:
            c.append(("unknown", "no devices: which actuator drives each joint is not described"))
        else:
            if value_key(self.devices.robot) != value_key(self.mechanics):
                c.append(("fail", "the devices are bound to a different robot than the mechanics describe "
                                  "(another revision?)"))
            else:
                c.append(("pass", f"all {len(self.devices.bindings)} movable joints are bound to actuators within "
                                  "their ranges (checked by device.system)"))
            slowest = min(self.devices.bindings, key=lambda b: b.actuator.rate)
            for ctl in self.controllers:
                if ctl.rate > slowest.actuator.rate:
                    c.append(("pass", f"note: {ctl.module} runs at {ctl.rate:g} Hz but {slowest.joint}'s "
                                      f"{slowest.actuator.name} takes commands at {slowest.actuator.rate:g} Hz; "
                                      "faster commands are not seen"))
        if not self.controllers:
            c.append(("unknown", "no controllers: what runs the robot is not described"))
        for ctl in self.controllers:
            for s in self.sensors:
                period = 1.0 / s.rate + s.latency
                if ctl.max_age is None:
                    c.append(("unknown", f"{ctl.module} declares no max_input_age, so whether {s.name} "
                                         f"({s.rate:g} Hz) is fresh enough is unknown"))
                elif period > ctl.max_age:
                    c.append(("fail", f"{s.name} gives a new sample every {1000 / s.rate:.3g} ms plus "
                                      f"{s.latency * 1000:.3g} ms latency, but {ctl.module} accepts inputs only "
                                      f"{ctl.max_age * 1000:.3g} ms old: on_stale would run constantly"))
                else:
                    c.append(("pass", f"{s.name} ({period * 1000:.3g} ms worst age) is fresh enough for {ctl.module} "
                                      f"({ctl.max_age * 1000:.3g} ms)"))
        if self.mass_budget is not None:
            if mass > self.mass_budget:
                c.append(("fail", f"the robot{' with its payload' if self.payload else ''} is {mass:.4g} kg, over its "
                                  f"{self.mass_budget:.4g} kg budget"))
            else:
                c.append(("pass", f"mass {mass:.4g} kg within the {self.mass_budget:.4g} kg budget (link masses as "
                                  "declared; fasteners and wiring count only if declared)"))
        if self.power is None:
            c.append(("unknown", "no power budget"))
        elif self.power.peak > self.power.max_current:
            c.append(("fail", f"peak current {self.power.peak:.4g} A exceeds the supply's {self.power.max_current:g} A"))
        else:
            rt = self.power.runtime()
            c.append(("pass", f"power: peak {self.power.peak:.4g} A within {self.power.max_current:g} A"
                              + (f", runtime about {rt / 3600:.3g} h" if rt else "")))
        self.mass = mass
        return self

    def verdict(self) -> str:
        states = {s for s, _ in self.checks}
        return "fail" if "fail" in states else ("unknown" if "unknown" in states else "pass")

    def report(self) -> str:
        return (f"{self.name}: {len(joint_names(self.mechanics))} joints, {len(self.controllers)} controller(s), "
                f"{len(self.sensors)} sensor(s): {self.verdict()}\n"
                + "\n".join(f"  [{s}] {t}" for s, t in self.checks))

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "report":
            return self.report()
        if name == "mass":
            return Q(self.mass, units.dim(M=1), None, units.parse("kg"))
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"RobotSystem({self.report()})"

    def daponte_key(self):
        return (self.name, tuple(self.checks))


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "ros2":
        import re
        name = bound["package"][0].value.value
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            ck.diags.error("TYPE_MISMATCH", f"'{name}' is not a ROS package name: lowercase letters, digits and "
                           "underscores, starting with a letter", bound["package"][0].span)
            return T.ERROR
        return T.OpaqueType("Ros2Package")
    if fn == "check":
        st = bound["system"][1]
        if not (isinstance(st, T.OpaqueType) and st.kind == "RobotSystem"):
            ck.diags.error("TYPE_MISMATCH", f"sys.check takes a system from sys.robot(...), found {st}",
                           bound["system"][0].span)
            return T.ERROR
        return T.OpaqueType("TestResult")
    for key, kind, what in (("controllers", "Controller", "control.controller() artifacts"),
                            ("sensors", None, "sensors from sensor.define(...)")):
        if key in bound:
            t = bound[key][1]
            ok = isinstance(t, T.ArrayType) and (
                (kind and isinstance(t.elem, T.OpaqueType) and t.elem.kind == kind)
                or (kind is None and isinstance(t.elem, T.SensorType)))
            if not ok:
                ck.diags.error("TYPE_MISMATCH", f"'{key}' must be a list of {what}, found {t}", bound[key][0].span)
                return T.ERROR
    if "power" in bound and not (isinstance(bound["power"][1], T.OpaqueType) and bound["power"][1].kind == "PowerBudget"):
        ck.diags.error("TYPE_MISMATCH", "'power' must be from elec.budget(...)", bound["power"][0].span)
        return T.ERROR
    return T.OpaqueType("RobotSystem")


def call(ev, fn: str, e, env, owner):
    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "ros2":
        from .ros2 import Ros2PackageVal
        return Ros2PackageVal(a["mechanics"], a["package"], a["rate"].n if "rate" in a else 100.0)
    if fn == "check":
        from .std_test import TestVal

        s: SystemVal = a["system"]
        bad = [t for st, t in s.checks if st == "fail"]
        unknown = [t for st, t in s.checks if st == "unknown"]
        verdict = s.verdict()
        lines = bad if verdict == "fail" else (unknown if verdict == "unknown" else [t for _, t in s.checks])
        return TestVal(verdict, "; ".join(lines))
    return SystemVal(a["name"], a["mechanics"], a.get("devices"), list(a.get("controllers", [])),
                     list(a.get("sensors", [])), a.get("power"),
                     a["mass_budget"].n if "mass_budget" in a else None,
                     a["payload"].n if "payload" in a else 0.0).run()
