"""std.deploy: deployment bundles and installed targets (spec 11.6, 7.7; roadmap item 77).

    @device module deployment {
        import std.deploy as deploy;
        export const bench = deploy.bundle(name: "arm-bench", controller: behavior.shoulder.artifact,
            system: bus.system, calibration: "bench-2026-11-20",
            drivers: [deploy.driver("pwm", version: "^1.2"), deploy.driver("bus", version: "^2.0")]);
        export const desk_arm = deploy.target(name: "desk-arm", board: "esp32-devkitc",
            robot_revision: "3f2a9c1b7d4e", calibration: "bench-2026-11-20",
            drivers: [deploy.driver("pwm", version: "1.3.0"), deploy.driver("bus", version: "2.1.4")]);
        export const ok = deploy.compatible(bench, desk_arm);     // Result: what would be activated, or why not
    }

A bundle is what is intended (controller revision, robot model revision, bindings, calibration revision,
driver requirements); a target is what is installed (the arm's build revision, calibration, driver versions).
`daponte deploy` builds, installs and activates as separate steps, and only after the compatibility and
provenance checks pass. This build has no device transport: activation is recorded, nothing is sent.
"""

from __future__ import annotations

import hashlib
import json

from . import typesys as T

DRIVER_KINDS = ("pwm", "bus", "stepper", "dc", "can")

T.OPAQUE_MEMBERS["DeployBundle"] = {"report": T.TEXT, "id": T.TEXT}
T.OPAQUE_MEMBERS["DeployTarget"] = {"report": T.TEXT}


class DeployError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


class DriverReq:
    def __init__(self, kind: str, version: str):
        self.kind, self.version = kind, version

    def daponte_fmt(self) -> str:
        return f"Driver({self.kind} {self.version})"

    def daponte_key(self):
        return (self.kind, self.version)


class BundleVal:
    def __init__(self, name, controller, system, calibration, drivers):
        from .std_cad import revision

        self.name, self.controller, self.system = name, controller, system
        self.calibration, self.drivers = calibration, drivers
        self.robot_revision = revision(system.robot)

    def manifest(self) -> dict:
        import math

        return {
            "schema": "daponte.deploy-bundle/1",
            "name": self.name,
            "controller": {"module": self.controller.module, "rate_hz": self.controller.rate,
                           "revision": self.controller.revision,
                           "max_input_age_s": self.controller.max_age, "on_stale": self.controller.on_stale},
            "robot_revision": self.robot_revision,
            "bindings": [{"joint": b.joint, "actuator": b.actuator.name, "driver": b.actuator.driver,
                          "channel": b.channel, "direction": b.direction, "zero_deg": math.degrees(b.zero)}
                         for b in self.system.bindings],
            "fault_policy": dict(self.system.policy.responses),
            "calibration": self.calibration,
            "drivers": {d.kind: d.version for d in self.drivers},
        }

    @property
    def id(self) -> str:
        return hashlib.sha256(json.dumps(self.manifest(), sort_keys=True).encode()).hexdigest()[:16]

    def report(self) -> str:
        c = self.controller
        return (f"{self.name} ({self.id}): controller {c.module} rev {c.revision} at {c.rate:g} Hz; robot rev "
                f"{self.robot_revision}; {len(self.system.bindings)} bindings; calibration {self.calibration}; drivers "
                + ", ".join(f"{d.kind} {d.version}" for d in self.drivers))

    def daponte_member(self, name: str):
        if name == "report":
            return self.report()
        if name == "id":
            return self.id
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"DeployBundle({self.report()})"

    def daponte_key(self):
        return ("bundle", self.id)


class TargetVal:
    def __init__(self, name, board, robot_revision, calibration, drivers):
        self.name, self.board, self.robot_revision = name, board, robot_revision
        self.calibration, self.drivers = calibration, drivers

    def report(self) -> str:
        return (f"{self.name} on {self.board}: robot rev {self.robot_revision}, calibration {self.calibration}, "
                "drivers " + ", ".join(f"{d.kind} {d.version}" for d in self.drivers))

    def daponte_member(self, name: str):
        if name == "report":
            return self.report()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"DeployTarget({self.report()})"

    def daponte_key(self):
        return (self.name, self.board, self.robot_revision, self.calibration,
                tuple(d.daponte_key() for d in self.drivers))


def problems(bundle: BundleVal, target: TargetVal) -> list:
    """Every mismatch between what the bundle needs and what the target has installed: [(code, message)]."""
    from . import deps

    out = []
    if bundle.robot_revision != target.robot_revision:
        out.append(("DEPLOY_ROBOT_MISMATCH", f"bundle {bundle.name} is for robot model revision "
                    f"{bundle.robot_revision}, but {target.name} was built from revision {target.robot_revision}"))
    if bundle.calibration != target.calibration:
        out.append(("DEPLOY_CALIBRATION_MISMATCH", f"bundle {bundle.name} needs calibration {bundle.calibration}, "
                    f"but {target.name} has {target.calibration} installed"))
    have = {d.kind: d.version for d in target.drivers}
    for d in bundle.drivers:
        if d.kind not in have:
            out.append(("DEPLOY_DRIVER_MISSING", f"{target.name} has no {d.kind} driver installed (bundle needs "
                        f"{d.version})"))
        elif not deps.satisfies(have[d.kind], d.version):
            out.append(("DEPLOY_DRIVER_INCOMPATIBLE", f"{target.name} has {d.kind} driver {have[d.kind]}, but bundle "
                        f"{bundle.name} needs {d.version}"))
    return out


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "driver": (("kind", "text_literal", True), ("version", "text", True)),
    "bundle": (("name", "text", True), ("controller", "controller", True), ("system", "device_system", True),
               ("calibration", "text", True), ("drivers", "drivers", True)),
    "target": (("name", "text", True), ("board", "text", True), ("robot_revision", "text", True),
               ("calibration", "text", True), ("drivers", "drivers", True)),
    "compatible": (("bundle", "deploy_bundle", True), ("target", "deploy_target", True)),
}


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "driver":
        k = bound["kind"][0].value.value
        if k not in DRIVER_KINDS:
            ck.diags.error("TYPE_MISMATCH", f"driver kind is one of: {', '.join(DRIVER_KINDS)}", bound["kind"][0].span)
            return T.ERROR
        return T.OpaqueType("DriverReq")
    if fn == "bundle":
        return T.OpaqueType("DeployBundle")
    if fn == "target":
        return T.OpaqueType("DeployTarget")
    return T.ResultType(T.TEXT, T.TEXT)


def call(ev, fn: str, e, env, owner):
    from . import deps
    from .evaluator import ResVal, _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "driver":
            return DriverReq(a["kind"], a["version"])
        if fn in ("bundle", "target"):
            drivers = list(a["drivers"])
            kinds = [d.kind for d in drivers]
            if len(set(kinds)) != len(kinds):
                raise DeployError("DEPLOY_INVALID", "each driver kind is listed once")
            for d in drivers:
                ok = deps.parse_requirement(d.version) if fn == "bundle" else deps.parse_version(d.version)
                if ok is None:
                    raise DeployError("DEPLOY_INVALID", f"{d.kind} driver version '{d.version}' must be "
                                      + ("a requirement such as \"^1.2\"" if fn == "bundle" else "an exact version "
                                         "such as \"1.3.0\" (what is installed)"))
            if fn == "target":
                return TargetVal(a["name"], a["board"], a["robot_revision"], a["calibration"], drivers)
            needed = sorted({b.actuator.driver for b in a["system"].bindings} - set(kinds))
            if needed:
                raise DeployError("DEPLOY_DRIVER_MISSING", f"bundle {a['name']} uses {', '.join(needed)} actuators "
                                  "but names no driver version for them",
                                  help=", ".join(f'deploy.driver("{k}", version: "^1.0")' for k in needed))
            return BundleVal(a["name"], a["controller"], a["system"], a["calibration"], drivers)
        found = problems(a["bundle"], a["target"])
        if found:
            return ResVal(False, "; ".join(m for _, m in found))
        return ResVal(True, f"{a['bundle'].name} ({a['bundle'].id}) fits {a['target'].name}")
    except DeployError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
