"""@teleop: calibrated glove input retargeted to the arm, rehearsed in simulation (spec 11.5; roadmap item 79).

    @teleop module glove {
        import std.teleop as tp;
        export const hand = tp.glove(name: "flex glove v1", calibration: "glove-2026-11-20", smoothing: 0.5,
            channels: [tp.channel("wrist_yaw", raw: [100, 900], value: [-60 deg, 60 deg]),
                       tp.channel("index", raw: [180, 860], value: [0 deg, 90 deg]),
                       tp.channel("clutch", raw: [0, 1023], value: [0, 1])]);
        export const map = tp.retarget(glove: hand, robot: m.arm, clutch: "clutch", infeasible: "hold",
            joints: [tp.follow("shoulder", channel: "wrist_yaw", scale: 1, offset: 0 deg),
                     tp.follow("elbow", channel: "index", scale: -1, offset: 0 deg)],
            keepouts: [cell.table]);
        export const rehearsal = tp.rehearse(map, frames: [[500, 180, 1000], ...], rate: 50 Hz);
    }

Each channel maps raw counts to a value through two calibration points, and readings outside its valid raw
range (by default the calibrated range) are invalid input. Every movable joint either follows one channel
with an explicit scale and offset (the coordinate convention) or is fixed. The clutch gates sending. A target
outside the joint limits or with the tool inside a keep-out zone is handled by the chosen policy: "reject"
(stop sending until the operator releases and re-engages the clutch), "hold" (keep the last valid target)
or "clamp" (project onto the joint limits, flagged as projected; a keep-out cannot be clamped and is held).
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units

POLICIES = {"reject": "stop sending until the clutch is released and engaged again",
            "hold": "keep the last valid target",
            "clamp": "project onto the joint limits and flag the target as projected"}

T.OPAQUE_MEMBERS["TeleopRun"] = {"report": T.TEXT, "projected": T.INT, "rejected": T.INT, "held": T.INT,
                                 "invalid": T.INT, "sent": T.INT}


class TeleopError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


class _Plain:
    def daponte_fmt(self) -> str:
        return f"{type(self).__name__.replace('Val', '')}({', '.join(f'{k}: {v}' for k, v in vars(self).items())})"

    def daponte_key(self):
        return (type(self).__name__, repr(sorted(vars(self).items(), key=lambda kv: kv[0])))


class ChannelVal(_Plain):
    def __init__(self, name, raw_lo, raw_hi, v_lo, v_hi, valid_lo, valid_hi, angle: bool):
        self.name, self.raw_lo, self.raw_hi, self.v_lo, self.v_hi = name, raw_lo, raw_hi, v_lo, v_hi
        self.valid_lo, self.valid_hi, self.angle = valid_lo, valid_hi, angle

    def value(self, raw: float) -> float:
        return self.v_lo + (raw - self.raw_lo) / (self.raw_hi - self.raw_lo) * (self.v_hi - self.v_lo)

    def daponte_fmt(self) -> str:
        import math

        show = (lambda v: f"{math.degrees(v):.4g} deg") if self.angle else (lambda v: f"{v:.4g}")
        return f"{self.name}: raw {self.raw_lo:g}..{self.raw_hi:g} -> {show(self.v_lo)}..{show(self.v_hi)}"


class GloveVal(_Plain):
    def __init__(self, name, calibration, channels: list, smoothing: float):
        self.name, self.calibration, self.channels, self.smoothing = name, calibration, channels, smoothing

    def daponte_fmt(self) -> str:
        return (f"Glove({self.name}, calibration {self.calibration}: " + "; ".join(c.daponte_fmt() for c in self.channels)
                + ")")

    def daponte_key(self):
        return (self.name, self.calibration, tuple(c.daponte_key() for c in self.channels), self.smoothing)


class FollowVal(_Plain):
    def __init__(self, joint, channel, scale, offset, fixed=None, imu=None):
        self.joint, self.channel, self.scale, self.offset, self.fixed = joint, channel, scale, offset, fixed
        self.imu = imu  # (ArmImusVal, k): the k-th of the seven joint angles from three IMUs

    def short(self) -> str:
        if self.fixed is not None:
            return f"{self.joint} fixed at {math.degrees(self.fixed):.4g} deg"
        if self.imu is not None:
            return f"{self.joint} <- IMU angle {self.imu[1] + 1}"
        return (f"{self.joint} <- {self.channel} x {self.scale:.4g}"
                + (f" + {math.degrees(self.offset):.4g} deg" if self.offset else ""))

    def daponte_fmt(self) -> str:
        return f"JointMapping({self.short()})"

    def daponte_key(self):
        return ("follow", self.joint, self.channel, self.scale, self.offset, self.fixed,
                None if self.imu is None else (self.imu[0].daponte_key(), self.imu[1]))


class ArmImusVal(_Plain):
    """Seven arm joints from three IMUs (tp.arm_imus): the IMU channels are <sensor>_qw, _qx, _qy, _qz."""

    def __init__(self, upper, forearm, hand, joints, side="right"):
        self.upper, self.forearm, self.hand, self.joints, self.side = upper, forearm, hand, list(joints), side

    def channels(self) -> list:
        return [f"{s}_{c}" for s in (self.upper, self.forearm, self.hand) for c in ("qw", "qx", "qy", "qz")]

    def daponte_fmt(self) -> str:
        return (f"JointMapping(IMUs {self.upper}, {self.forearm}, {self.hand} -> {', '.join(self.joints)}; "
                f"{self.side} arm)")

    def daponte_key(self):
        return ("arm_imus", self.upper, self.forearm, self.hand, tuple(self.joints), self.side)


# ---- the arm from three IMUs: quaternions (w, x, y, z) and the joint angles they give

def _qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2)


def _qinv(q):
    return (q[0], -q[1], -q[2], -q[3])


def _qnorm(q):
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    return tuple(c / n for c in q)


def _qmat(q):
    w, x, y, z = q
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]


def _clamp1(v):
    return max(-1.0, min(1.0, v))


def mirror_left(q):
    """A left arm's IMU orientation as the matching right arm's: reflected across the body's middle (the XZ plane,
    y -> -y). A rotation's axis is a pseudovector, so (w, x, y, z) becomes (w, -x, y, -z); the left robot arm, the
    right one mirrored with mirrored joints, then takes the same joint angles as the right does for the reflected
    motion."""
    return (q[0], -q[1], q[2], -q[3])


def arm_angles(upper, forearm, hand, cal) -> list:
    """The seven joint angles from three IMU orientations and their orientations at calibration (all unit quaternions,
    each IMU's x along its limb toward the hand and z up when the arm is held straight out, palm down: the robot's
    straight-out pose). U, F, H are each limb's turn since calibration; the shoulder is U split yaw-pitch-roll (Z-Y-X),
    the elbow and forearm roll U^-1 F split pitch-roll (its Z-Y-X pitch and roll), the wrist F^-1 H split
    pitch-yaw (Y-Z-X)."""
    U = _qmul(_qinv(cal[0]), upper)
    F = _qmul(_qinv(cal[1]), forearm)
    H = _qmul(_qinv(cal[2]), hand)
    u = _qmat(U)
    e = _qmat(_qmul(_qinv(U), F))
    w = _qmat(_qmul(_qinv(F), H))
    return [math.atan2(u[1][0], u[0][0]), -math.asin(_clamp1(u[2][0])), math.atan2(u[2][1], u[2][2]),
            -math.asin(_clamp1(e[2][0])), math.atan2(e[2][1], e[2][2]),
            math.atan2(-w[2][0], w[0][0]), math.asin(_clamp1(w[1][0]))]


class MapVal(_Plain):
    def __init__(self, glove, robot, follows: list, clutch: str, policy: str, keepouts: list):
        self.glove, self.robot, self.follows, self.clutch, self.policy, self.keepouts = (
            glove, robot, follows, clutch, policy, keepouts)

    def daponte_fmt(self) -> str:
        zones = f", {len(self.keepouts)} keep-out{'s' if len(self.keepouts) != 1 else ''}" if self.keepouts else ""
        return (f"TeleopMap({self.glove.name}: {'; '.join(f.short() for f in self.follows)}; clutch {self.clutch}, "
                f"infeasible {self.policy}{zones})")

    def daponte_key(self):
        return (self.glove.daponte_key(), tuple(f.daponte_key() for f in self.follows), self.clutch, self.policy)


class RunVal:
    """A rehearsal: per frame the status and the target sent (None when nothing was sent)."""

    def __init__(self, mapping: MapVal, rate: float, rows: list):
        self.mapping, self.rate, self.rows = mapping, rate, rows  # rows: (t, status, target or None, note)

    def count(self, status: str) -> int:
        return sum(1 for r in self.rows if r[1] == status)

    def report(self) -> str:
        parts = [f"{len(self.rows)} frames at {self.rate:g} Hz", f"policy {self.mapping.policy}"]
        for s in ("sent", "projected", "held", "rejected", "invalid", "disengaged"):
            n = self.count(s)
            if n:
                parts.append(f"{s} {n}")
        notes = sorted({r[3] for r in self.rows if r[3]})
        return "; ".join(parts) + (f" ({'; '.join(notes[:3])})" if notes else "")

    def daponte_member(self, name: str):
        if name == "report":
            return self.report()
        if name == "sent":
            return self.count("sent") + self.count("projected")
        if name in ("projected", "rejected", "held", "invalid"):
            return self.count(name)
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"TeleopRun({self.report()})"

    def daponte_key(self):
        return (self.mapping.daponte_key(), self.rate, tuple((t, s, tuple(q) if q else None) for t, s, q, _ in self.rows))


def rehearse(m: MapVal, frames: list, rate: float) -> RunVal:
    from .std_mechanics import fk_float

    chans = {c.name: (i, c) for i, c in enumerate(m.glove.channels)}
    joints = m.robot.movable
    smooth: dict = {}
    last = None  # last target sent
    latched = False  # "reject": stopped until the clutch is released
    imus = next((f.imu[0] for f in m.follows if f.imu is not None), None)
    cal = None  # the IMUs' orientations when the clutch was engaged: the straight-out pose
    rows = []
    for k, raw in enumerate(frames):
        t = k / rate
        if len(raw) != len(m.glove.channels):
            raise TeleopError("TELEOP_MAPPING_INVALID", f"frame {k + 1} has {len(raw)} readings for "
                              f"{len(m.glove.channels)} channels")
        bad = [c.name for c, r in zip(m.glove.channels, raw) if not (c.valid_lo <= r <= c.valid_hi)]
        if bad:
            rows.append((t, "invalid", last, f"invalid reading on {', '.join(bad)}: held"))
            continue
        for c, r in zip(m.glove.channels, raw):
            v = c.value(r)
            smooth[c.name] = v if c.name not in smooth else smooth[c.name] + m.glove.smoothing * (v - smooth[c.name])
        engaged = smooth[m.clutch] >= 0.5
        if not engaged:
            latched = False
            cal = None
            rows.append((t, "disengaged", last, ""))
            continue
        arm = None
        if imus is not None:
            quats = [_qnorm(tuple(smooth[f"{s}_{c}"] for c in ("qw", "qx", "qy", "qz")))
                     for s in (imus.upper, imus.forearm, imus.hand)]
            if imus.side == "left":
                quats = [mirror_left(q) for q in quats]
            if cal is None:
                cal = quats  # engaging the clutch calibrates: the arm is held straight out, palm down
            arm = arm_angles(*quats, cal)
        if latched:
            rows.append((t, "rejected", last, "re-engage the clutch to resume"))
            continue
        q = [f.fixed if f.fixed is not None else (f.scale * arm[f.imu[1]] + f.offset if f.imu is not None
                                                  else f.scale * smooth[f.channel] + f.offset) for f in m.follows]
        outside = [(j, v) for j, v in zip(joints, q) if not (j.lower.n <= v <= j.upper.n)]
        zone = None
        if not outside:
            tip = fk_float(m.robot, q)
            zone = next((z for z in m.keepouts if all(abs(p - c) <= h for p, c, h in zip(tip, z.center, z.half))), None)
        if not outside and zone is None:
            last = q
            rows.append((t, "sent", q, ""))
            continue
        why = (f"{outside[0][0].name} {math.degrees(outside[0][1]):.3g} deg outside its limits" if outside
               else f"tool inside keep-out {zone.label}")
        if m.policy == "clamp" and zone is None:
            q2 = [min(max(v, j.lower.n), j.upper.n) for j, v in zip(joints, q)]
            tip = fk_float(m.robot, q2)
            if not any(all(abs(p - c) <= h for p, c, h in zip(tip, z.center, z.half)) for z in m.keepouts):
                last = q2
                rows.append((t, "projected", q2, why + ": projected onto the limits"))
                continue
            why += "; the projection enters a keep-out"
        if m.policy == "reject":
            latched = True
            rows.append((t, "rejected", last, why))
        else:
            rows.append((t, "held", last, why + ": last valid target held"))
    return RunVal(m, rate, rows)


# ------------------------------------------------------------------ checker and evaluator hooks

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "channel": (("name", "text_literal", True), ("raw", "any", True), ("value", "any", True), ("valid", "any", False)),
    "glove": (("name", "text", True), ("calibration", "text", True), ("channels", "any", True),
              ("smoothing", "scalar", False)),
    "follow": (("joint", "text_literal", True), ("channel", "text_literal", True), ("scale", "scalar", True),
               ("offset", "angle", True)),
    "fixed": (("joint", "text_literal", True), ("at", "angle", True)),
    # seven arm joints from three IMUs: base yaw, shoulder pitch, upper-arm roll, elbow, forearm roll, wrist pitch
    # and wrist yaw, in that order, named as the robot names them
    "arm_imus": (("upper", "text_literal", True), ("forearm", "text_literal", True), ("hand", "text_literal", True),
                 ("joints", "textlist", True), ("side", "text_literal", False)),
    "retarget": (("glove", "any", True), ("robot", "robot", True), ("joints", "any", True),
                 ("clutch", "text_literal", True), ("infeasible", "text_literal", True), ("keepouts", "zones", False)),
    "rehearse": (("map", "any", True), ("frames", "any", True), ("rate", "frequency", True)),
}


def _opaque(ck, bound, name, kind, what) -> bool:
    t = bound[name][1]
    if isinstance(t, T.OpaqueType) and t.kind == kind:
        return True
    ck.diags.error("TYPE_MISMATCH", f"'{name}' must be {what}, found {t}", bound[name][0].span)
    return False


def _list_of(ck, bound, name, kind, what) -> bool:
    t = bound[name][1]
    if isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind in kind:
        return True
    ck.diags.error("TYPE_MISMATCH", f"'{name}' must be a list of {what}, found {t}", bound[name][0].span)
    return False


def _pair(ck, bound, name, want: str) -> T.Type | None:
    t = bound[name][1]
    if isinstance(t, T.ArrayType) and isinstance(t.elem, T.QType):
        items = getattr(bound[name][0].value, "items", None)
        if items is None or len(items) == 2:
            return t.elem
    ck.diags.error("TYPE_MISMATCH", f"'{name}' must be two {want}, e.g. [180, 860]", bound[name][0].span)
    return None


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "channel":
        raw = _pair(ck, bound, "raw", "raw readings")
        val = _pair(ck, bound, "value", "calibrated values (angles or plain numbers)")
        if raw is None or val is None or ("valid" in bound and _pair(ck, bound, "valid", "raw readings") is None):
            return T.ERROR
        if raw.dim != units.DIMLESS or raw.kind is not None:
            ck.diags.error("TYPE_MISMATCH", "raw readings are plain numbers (sensor counts)", bound["raw"][0].span)
            return T.ERROR
        if not (val.kind == units.ANGLE or (val.dim == units.DIMLESS and val.kind is None)):
            ck.diags.error("TYPE_MISMATCH", "a channel's calibrated value is an angle or a plain number (a clutch)",
                           bound["value"][0].span)
            return T.ERROR
        return T.OpaqueType("GloveChannel")
    if fn == "glove":
        return T.OpaqueType("Glove") if _list_of(ck, bound, "channels", ("GloveChannel",), "tp.channel(...)") else T.ERROR
    if fn in ("follow", "fixed", "arm_imus"):
        return T.OpaqueType("JointMapping")
    if fn == "retarget":
        ok = _opaque(ck, bound, "glove", "Glove", "a glove from tp.glove(...)") and \
            _list_of(ck, bound, "joints", ("JointMapping",), "tp.follow(...) or tp.fixed(...)")
        pol = bound["infeasible"][0]
        if ok and pol.value.value not in POLICIES:
            ck.diags.error("TELEOP_MAPPING_INVALID", "infeasible must name the policy: "
                           + ", ".join(f'"{p}"' for p in POLICIES), pol.span,
                           notes=[f"{k}: {v}" for k, v in POLICIES.items()])
            return T.ERROR
        return T.OpaqueType("TeleopMap") if ok else T.ERROR
    if not _opaque(ck, bound, "map", "TeleopMap", "a mapping from tp.retarget(...)"):
        return T.ERROR
    ft = bound["frames"][1]
    if not (isinstance(ft, T.ArrayType) and isinstance(ft.elem, T.ArrayType) and isinstance(ft.elem.elem, T.QType)
            and ft.elem.elem.dim == units.DIMLESS):
        ck.diags.error("TYPE_MISMATCH", "frames is a list of raw readings per frame, e.g. [[500, 180, 1000], ...]",
                       bound["frames"][0].span)
        return T.ERROR
    return T.OpaqueType("TeleopRun")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "channel":
            (r0, r1), (v0, v1) = [x.n for x in a["raw"]], [x.n for x in a["value"]]
            if r0 == r1:
                raise TeleopError("TELEOP_CALIBRATION_INVALID", f"channel {a['name']}: the two raw calibration "
                                  "readings are equal, so no value can be derived")
            lo, hi = ([x.n for x in a["valid"]] if "valid" in a else (min(r0, r1), max(r0, r1)))
            return ChannelVal(a["name"], r0, r1, v0, v1, lo, hi, a["value"][0].kind == units.ANGLE)
        if fn == "glove":
            names = [c.name for c in a["channels"]]
            if len(set(names)) != len(names):
                raise TeleopError("TELEOP_MAPPING_INVALID", "channel names must be unique")
            sm = a["smoothing"].n if "smoothing" in a else 1.0
            if not 0 < sm <= 1:
                raise TeleopError("TELEOP_MAPPING_INVALID", "smoothing is the weight of each new reading, in (0, 1]; "
                                  "1 means no smoothing")
            return GloveVal(a["name"], a["calibration"], list(a["channels"]), sm)
        if fn == "follow":
            return FollowVal(a["joint"], a["channel"], a["scale"].n, a["offset"].n)
        if fn == "fixed":
            return FollowVal(a["joint"], None, 0.0, 0.0, a["at"].n)
        if fn == "arm_imus":
            if len(a["joints"]) != 7:
                raise TeleopError("TELEOP_MAPPING_INVALID", f"three IMUs give seven joints (base yaw, shoulder pitch, "
                                  f"upper-arm roll, elbow, forearm roll, wrist pitch, wrist yaw), not "
                                  f"{len(a['joints'])}")
            side = a.get("side") or "right"
            if side not in ("right", "left"):
                raise TeleopError("TELEOP_MAPPING_INVALID", f"side must be \"right\" or \"left\", not \"{side}\"")
            return ArmImusVal(a["upper"], a["forearm"], a["hand"], a["joints"], side)
        if fn == "retarget":
            glove, robot = a["glove"], a["robot"]
            chans = {c.name: c for c in glove.channels}
            if a["clutch"] not in chans:
                raise TeleopError("TELEOP_MAPPING_INVALID", f"the glove has no channel '{a['clutch']}' for the clutch")
            by_joint = {}
            mappings = []
            for f in a["joints"]:
                if isinstance(f, ArmImusVal):
                    if any(isinstance(g, ArmImusVal) for g in mappings):
                        raise TeleopError("TELEOP_MAPPING_INVALID", "one arm from IMUs per map")
                    lost = [c for c in f.channels() if c not in chans]
                    if lost:
                        raise TeleopError("TELEOP_MAPPING_INVALID", f"the IMUs' quaternion channels are missing: "
                                          f"{', '.join(lost)}", help="each IMU sends <name>_qw, _qx, _qy and _qz")
                    angled = [c for c in f.channels() if chans[c].angle]
                    if angled:
                        raise TeleopError("TELEOP_MAPPING_INVALID", f"{angled[0]} is a quaternion component: a plain "
                                          "number, value: [-1, 1]")
                    mappings += [FollowVal(j, None, 1.0, 0.0, imu=(f, k)) for k, j in enumerate(f.joints)]
                else:
                    mappings.append(f)
            for f in mappings:
                if isinstance(f, ArmImusVal):
                    continue
                if f.joint in by_joint:
                    raise TeleopError("TELEOP_MAPPING_INVALID", f"{f.joint} is mapped twice")
                if f.channel is not None:
                    c = chans.get(f.channel)
                    if c is None:
                        raise TeleopError("TELEOP_MAPPING_INVALID", f"{f.joint} follows '{f.channel}', which the glove "
                                          f"does not have (channels: {', '.join(chans)})")
                    if not c.angle:
                        raise TeleopError("TELEOP_MAPPING_INVALID", f"{f.joint} follows '{f.channel}', which is not an "
                                          "angle channel")
                by_joint[f.joint] = f
            names = robot.names
            extra = [j for j in by_joint if j not in names]
            missing = [j for j in names if j not in by_joint]
            if extra or missing:
                raise TeleopError("TELEOP_MAPPING_INVALID",
                                  (f"the robot has no joint {', '.join(extra)}" if extra else
                                   f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not mapped"),
                                  help="map every movable joint: tp.follow(...) or tp.fixed(joint, at: 0 deg)")
            return MapVal(glove, robot, [by_joint[n] for n in names], a["clutch"], a["infeasible"],
                          list(a.get("keepouts", [])))
        frames = [[x.n for x in f] for f in a["frames"]]
        if a["rate"].n <= 0:
            raise TeleopError("TELEOP_MAPPING_INVALID", "rate must be positive")
        return rehearse(a["map"], frames, a["rate"].n)
    except TeleopError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None


def run_log(r: RunVal, robot_rev: str) -> tuple[dict, list]:
    """A rehearsal as `daponte.run-log/1`: raw readings (as given) and the retargeted targets sent."""
    m = r.mapping
    chans = [c.name for c in m.glove.channels]
    joints = m.robot.names
    streams = ([{"name": f"target_{n}", "kind": "commanded", "unit": "rad", "clock": "teleop"} for n in joints]
               + [{"name": "projected", "kind": "commanded", "unit": "1", "clock": "teleop"}])
    header = {"run_id": f"teleop-{robot_rev}", "clocks": ["teleop"], "streams": streams,
              "revisions": {"model": robot_rev, "controller": f"teleop retarget ({m.policy})",
                            "device": m.glove.name, "calibration": m.glove.calibration},
              "assumptions": [f"glove channels: {', '.join(chans)}", "rehearsal in simulation: no device was used"]}
    records = []
    seq = {s["name"]: 0 for s in streams}
    for t, status, q, _ in r.rows:
        if q is None:
            continue
        for n, v in zip(joints, q):
            records.append({"s": f"target_{n}", "seq": seq[f"target_{n}"], "t": t, "v": v})
            seq[f"target_{n}"] += 1
        records.append({"s": "projected", "seq": seq["projected"], "t": t, "v": 1 if status == "projected" else 0})
        seq["projected"] += 1
    return header, records
