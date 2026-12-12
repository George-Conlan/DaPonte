"""std.medical: mechanisms that work on and with people (roadmap item 163): instruments through a port (a remote
centre of motion), and human limbs for exoskeletons and prostheses.

    import std.medical as med;
    export const q = med.through_port(arm, port: point(400 mm, 0 mm, 200 mm, frame: base),
                                      tip: point(420 mm, 30 mm, 120 mm, frame: base));
    export const keeps = med.port_check(arm, poses: [q1, q2], port: p, tolerance: 1 mm);
    export const leg = med.limb(base: hip, kind: "leg", height: 1.75 m, mass: 70 kg);
    export const helps = med.assist_check(leg, [0 deg, 30 deg, 0 deg], share: 0.5, motor: m, ratio: 50);

Through a port. A minimally invasive instrument enters the body through a small incision (the port), so its shaft
must pass through that point while its tip moves: a remote centre of motion. through_port solves the joints that put
the tool's tip on `tip` with its axis (the robot's tool_axis) along the line from the port to the tip, so the shaft
runs through the port; port_check measures, at each pose of a move and between them every 1 deg or less, how far
the shaft's line passes from the port, which the body wall would feel as a lateral force. A straight move in joint
space between two such poses does not keep the port; port_path moves the tip along straight lines in steps (2 mm by
default), each solved through the port from the one before and only from it, so the whole path does; a
step that would need a jump in the joints (a joint limit, or a wrist flip) abandons that start for the next.

Human limbs. A leg (hip, knee, ankle) or an arm (shoulder, elbow, wrist) built from a person's height and mass with
Winter's anthropometric tables (Biomechanics and Motor Control of Human Movement, table 4.1): segment lengths as a
share of height, masses as a share of body mass, centres of mass along each segment, and typical joint ranges. All
joints turn about +y (x forward, z up), standing upright at zero; a negative angle swings a segment forward, so hip
and shoulder flexion are negative and knee flexion positive. It is
a robot chain like any other, so mech.gravity_torques, arm.move_loads and mech.torque_check work on it; assist_check
sizes an exoskeleton's joint motors to supply a share of the torque the limb needs to hold a pose.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units

# Winter, table 4.1: (segment, length / height, mass / body mass, centre of mass / length from the proximal joint)
LEG = [("thigh", 0.245, 0.100, 0.433), ("shank", 0.246, 0.0465, 0.433), ("foot", 0.152, 0.0145, 0.50)]
ARM = [("upper_arm", 0.186, 0.028, 0.436), ("forearm", 0.146, 0.016, 0.430), ("hand", 0.108, 0.006, 0.506)]
# joints and typical active ranges (deg), all about +y in the sagittal plane (x forward, z up): a negative angle swings
# the segment forward. Hip flexion (thigh forward) is negative, knee flexion (heel back) positive, ankle dorsiflexion
# (toes up) negative; shoulder flexion (arm forward and up) and elbow flexion (forearm forward) negative.
LEG_JOINTS = [("hip", -120, 20), ("knee", 0, 140), ("ankle", -20, 45)]
ARM_JOINTS = [("shoulder", -180, 60), ("elbow", -145, 0), ("wrist", -80, 70)]

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "through_port": (("robot", "robot", True), ("port", "point", True), ("tip", "point", True),
                     ("seed", "angles", False)),
    "port_check": (("robot", "robot", True), ("poses", "any", True), ("port", "point", True),
                   ("tolerance", "length", True)),
    # a move of the tip along straight lines through tips, every step solved through the port
    "port_path": (("robot", "robot", True), ("port", "point", True), ("tips", "any", True), ("step", "length", False),
                  ("seed", "angles", False)),
    "limb": (("base", "frame", True), ("kind", "text_literal", True), ("height", "length", True),
             ("mass", "mass", True)),
    "assist_check": (("limb", "robot", True), ("q", "angles", True), ("share", "scalar", True),
                     ("motor", "motor", True), ("ratio", "scalar", True), ("efficiency", "scalar", False),
                     ("payload", "mass", False)),
}


def _shaft_miss(robot, q, port) -> float:
    """Distance from the port to the line of the tool's axis."""
    from .std_mechanics import fk_pose

    tip, axis = fk_pose(robot, q)
    d = [p - t for p, t in zip(port, tip)]
    along = sum(a * b for a, b in zip(d, axis))
    perp = [x - along * a for x, a in zip(d, axis)]
    return math.sqrt(sum(x * x for x in perp))


MAX_STEP_RAD = math.radians(10)  # the most any joint may turn between two poses one path step apart


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "limb":
        kind = bound["kind"][0].value.value
        if kind not in ("leg", "arm"):
            ck.diags.error("TYPE_MISMATCH", 'kind is "leg" or "arm"', bound["kind"][0].span)
            return T.ERROR
        names = tuple(n for n, _, _ in (LEG_JOINTS if kind == "leg" else ARM_JOINTS))
        return T.RobotType(bound["base"][1].sym, 3, names, ("revolute",) * 3)
    if fn == "through_port":
        return T.ArrayType(T.ANGLE)
    if fn == "port_path":
        return T.ArrayType(T.ArrayType(T.ANGLE))
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail
    from .std_mechanics import (AXIS_TOLERANCE_RAD, IK_TOLERANCE_M, JointVal, MechError, RobotVal, _solve_from,
                                check_limits, fk_pose, solve)
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "limb":
            h, m = a["height"].n, a["mass"].n
            if h <= 0 or m <= 0:
                raise MechError("MEDICAL_INVALID", "height and mass must be positive")
            segs, jts = (LEG, LEG_JOINTS) if a["kind"] == "leg" else (ARM, ARM_JOINTS)
            L = lambda x: Q(x, units.dim(L=1))  # noqa: E731
            joints, prev = [], 0.0
            for (seg, lf, mf, cf), (jn, lo, hi) in zip(segs, jts):
                length = lf * h
                # each segment hangs down -z from its joint (standing upright); the foot points forward (+x)
                com = (L(cf * length), L(0.0), L(0.0)) if seg == "foot" else (L(0.0), L(0.0), L(-cf * length))
                joints.append(JointVal(jn, "y", (L(0.0), L(0.0), L(-prev)), Q(math.radians(lo), units.DIMLESS,
                                       units.ANGLE), Q(math.radians(hi), units.DIMLESS, units.ANGLE),
                                       Q(mf * m, units.dim(M=1)), com))
                prev = length if seg != "foot" else 0.0
            last = segs[-1]
            tool = (L(last[1] * h), L(0.0), L(0.0)) if a["kind"] == "leg" else (L(0.0), L(0.0), L(-last[1] * h))
            return RobotVal(a["base"], joints, tool, "x" if a["kind"] == "leg" else "z")
        robot: RobotVal = a["robot"] if "robot" in a else a["limb"]
        if fn == "assist_check":
            from .evaluator import MECH_OPS
            from .std_mechanics import gravity_torques

            q = list(a["q"])
            check_limits(robot, q)
            need = [abs(t.n) for t in gravity_torques(robot, q, a.get("payload"), MECH_OPS)]
            share, ratio = a["share"].n, a["ratio"].n
            eff = a["efficiency"].n if "efficiency" in a else 0.8
            if not 0 < share <= 1 or ratio <= 0:
                raise MechError("MEDICAL_INVALID", "share is between 0 and 1, and the ratio positive")
            mot = a["motor"]
            lines, ok = [], True
            for j, tau in zip(robot.movable, need):
                motor_t = share * tau / (ratio * eff)
                good = motor_t <= mot.continuous.n
                ok = ok and good
                lines.append(f"{'✓' if good else '✗'} {j.name}: the limb needs {tau:.3g} N·m; the exoskeleton gives "
                             f"{share * tau:.3g} N·m, its motor {motor_t:.3g} of {mot.continuous.n:.3g} N·m")
            st = "pass" if ok else "fail"
            return TestVal(st, "\n".join([f"assisting {share:.0%} of the holding torque: {st} (static, Winter's segment "
                                          "values; the person's own muscles do the rest)"] + ["  " + x for x in lines]))
        port = tuple(c.n for c in a["port"].xyz)
        if fn == "through_port":
            tip = tuple(c.n for c in a["tip"].xyz)
            d = [t - p for t, p in zip(tip, port)]
            n = math.sqrt(sum(x * x for x in d))
            if n < 1e-9:
                raise MechError("MEDICAL_INVALID", "the tip is at the port: the shaft's direction is undefined")
            axis = tuple(x / n for x in d)
            seed = [v.n for v in a["seed"]] if "seed" in a else None
            q = solve(robot, seed, target=tip, axis=axis)
            return [Q(v, units.DIMLESS, units.ANGLE) for v in q]
        if fn == "port_path":
            tips = [tuple(c.n for c in t.xyz) for t in a["tips"]]
            if len(tips) < 2:
                raise MechError("MEDICAL_INVALID", "a path needs at least two tips")
            step = a["step"].n if "step" in a else 0.002
            # the tip positions along the path, and the shaft direction at each
            goals = []
            for k in range(len(tips) - 1):
                a_, b_ = tips[k], tips[k + 1]
                n = max(1, math.ceil(math.dist(a_, b_) / step))
                for i in range(0 if k == 0 else 1, n + 1):
                    tip = tuple(x + (y - x) * i / n for x, y in zip(a_, b_))
                    d = [t - p for t, p in zip(tip, port)]
                    nd = math.sqrt(sum(x * x for x in d))
                    if nd < 1e-9:
                        raise MechError("MEDICAL_INVALID", "the path passes through the port itself")
                    goals.append((tip, tuple(x / nd for x in d)))
            # Each pose is solved from the one before and nothing else, so the arm cannot jump to another
            # branch (a flipped wrist) between two poses a step apart. A start that runs into a joint limit
            # is abandoned, and the next distinct start (the given seed first) is tried.
            lo = [j.lower.n for j in robot.movable]
            hi = [j.upper.n for j in robot.movable]
            seeds = [[v.n for v in a["seed"]]] if "seed" in a else []
            seeds += [[l + f * (h - l) for l, h in zip(lo, hi)] for f in (0.5, 0.25, 0.75, 0.1, 0.9, 0.4, 0.6)]
            starts, worst = [], ""
            for s in seeds:
                q, pos, ang = _solve_from(robot, s, goals[0][0], goals[0][1], None)
                if pos < IK_TOLERANCE_M and ang < AXIS_TOLERANCE_RAD and \
                        all(max(abs(x - y) for x, y in zip(q, o)) > 1e-3 for o in starts):
                    starts.append(q)
            if not starts:
                q = solve(robot, None, target=goals[0][0], axis=goals[0][1])  # raises with the reason
                starts.append(q)
            for q in starts:
                path, ok = [q], True
                for g, (tip, axis) in enumerate(goals[1:], start=2):
                    nq, pos, ang = _solve_from(robot, path[-1], tip, axis, None)
                    jump = max(abs(x - y) for x, y in zip(nq, path[-1]))
                    if pos >= IK_TOLERANCE_M or ang >= AXIS_TOLERANCE_RAD or jump > MAX_STEP_RAD:
                        worst = worst or (f"pose {g} of {len(goals)} cannot be reached from pose {g - 1} without "
                                          f"a jump in the joints (a joint limit, or a flip of the wrist)")
                        ok = False
                        break
                    path.append(nq)
                if ok:
                    return [[Q(v, units.DIMLESS, units.ANGLE) for v in p] for p in path]
            raise MechError("MEDICAL_INVALID", f"no continuous path through the port: {worst}, from each of "
                            f"{len(starts)} starting pose(s)",
                            help="move the port or the tips, or start from another pose with seed:")
        poses = [[v.n for v in p] for p in a["poses"]]
        if not poses:
            raise MechError("MEDICAL_INVALID", "poses is a list of joint vectors, at least one")
        worst, where, checked = 0.0, "", 0
        for k in range(len(poses)):
            seg = [poses[k]]
            if k + 1 < len(poses):
                steps = max(1, math.ceil(max(abs(x - y) for x, y in zip(poses[k], poses[k + 1])) / math.radians(1)))
                seg = [[x + (y - x) * i / steps for x, y in zip(poses[k], poses[k + 1])] for i in range(steps)]
            for i, q in enumerate(seg):
                miss = _shaft_miss(robot, q, port)
                checked += 1
                if miss > worst:
                    worst = miss
                    where = f"pose {k + 1}" if i == 0 else f"{i}/{len(seg)} of the way from pose {k + 1} to {k + 2}"
        tol = a["tolerance"].n
        ok = worst <= tol
        return TestVal("pass" if ok else "fail",
                       f"the shaft passes at most {worst * 1000:.3g} mm from the port ({where}), "
                       f"{'within' if ok else 'beyond'} {tol * 1000:.3g} mm ({checked} configurations; a straight "
                       "joint-space move between poses does not keep a port by itself: plan through it)")
    except MechError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
