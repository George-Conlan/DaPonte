"""std.continuum: continuum and snake robots (roadmap item 161). Robots that bend along their length (tendon-driven
backbones: surgical and inspection arms, elephant-trunk grippers) and snakes of many small joints.

    import std.continuum as cont;
    const seg = cont.segment(length: 120 mm, backbone: 1 mm, modulus: 70 GPa, strain: 0.02, tendons: 8 mm);
    export const trunk = cont.robot(segments: [seg, seg]);
    export const tip = cont.tip(trunk, bends: [[60 deg, 0 deg], [30 deg, 90 deg]]);
    export const pulls = cont.tendons(trunk, bends: [[60 deg, 0 deg], [30 deg, 90 deg]]);
    export const reach = cont.ik(trunk, target: [80 mm, 40 mm, 180 mm]);
    export const holds = cont.tension_check(trunk, bends: [[60 deg, 0 deg], [30 deg, 90 deg]],
                                            load: [0 N, 0 N, -2 N], max_tension: 60 N);
    export const slither = cont.serpenoid(joints: 12, amplitude: 40 deg, phase: 50 deg, frequency: 0.5 Hz,
                                          limit: 60 deg, max_speed: 180 [deg/s]);

Constant curvature. A segment of length L bends by an angle theta (its curvature theta / L) in the plane at angle phi
about its axis: its tip is at (r (1 - cos theta) cos phi, r (1 - cos theta) sin phi, r sin theta) with r = L / theta,
turned by Rz(phi) Ry(theta) Rz(-phi); segments chain tip to base. Three tendons (or `count:`) run at `tendons:` from
the backbone's axis, equally spaced, the first at phi = 0; bending shortens the inside ones: dl_i = -d theta
cos(phi - psi_i), which sums to zero. Holding a bend takes the backbone's elastic moment E I theta / L (a solid rod
of radius `backbone:`) plus the load's moment about the segment's base; tendons only pull, so the two either side
of the moment's direction share it. The backbone's strain r theta / L must stay within `strain:`. The shape is the
commanded one: how a load would sag it is not modelled.

Snakes. A serpenoid gait drives joint i to amplitude sin(2 pi f t + i phase) + offset: the joints swing at most
amplitude + |offset| and move at most 2 pi f amplitude; the body holds joints x phase / 360 deg waves.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units

L_ = units.dim(L=1)
FORCE = units.dim(M=1, L=1, T=-2)

T.OPAQUE_MEMBERS["Continuum"] = {"length": T.QType(L_), "report": T.TEXT}
T.OPAQUE_MEMBERS["ContinuumSegment"] = {"max_bend": T.ANGLE, "report": T.TEXT}
T.OPAQUE_MEMBERS["ContinuumIk"] = {"bends": T.ArrayType(T.ArrayType(T.ANGLE)), "reached": T.BOOL,
                                   "error": T.QType(L_), "report": T.TEXT}
T.NAMEABLE_OPAQUE.update({"Continuum", "ContinuumSegment"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "segment": (("length", "length", True), ("backbone", "length", True), ("modulus", "pressure", True),
                ("strain", "scalar", True), ("tendons", "length", True), ("count", "count", False)),
    "robot": (("segments", "any", True),),
    "tip": (("robot", "any", True), ("bends", "any", True)),
    "tendons": (("robot", "any", True), ("bends", "any", True)),
    "ik": (("robot", "any", True), ("target", "length3", True)),
    "tension_check": (("robot", "any", True), ("bends", "any", True), ("max_tension", "force", True),
                      ("load", "any", False)),
    "serpenoid": (("joints", "count", True), ("amplitude", "angle", True), ("phase", "angle", True),
                  ("frequency", "frequency", True), ("offset", "angle", False), ("limit", "angle", True),
                  ("max_speed", "angvel", True)),
}


class ContinuumError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = code, help


def _mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _mv(a, v):
    return [sum(a[i][k] * v[k] for k in range(3)) for i in range(3)]


def _rz(t):
    c, s = math.cos(t), math.sin(t)
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


def _ry(t):
    c, s = math.cos(t), math.sin(t)
    return [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]


class SegmentVal:
    def __init__(self, L, r, E, strain, d, n):
        self.L, self.r, self.E, self.strain, self.d, self.n = L, r, E, strain, d, n

    @property
    def max_bend(self) -> float:
        return self.strain * self.L / self.r

    @property
    def I(self) -> float:
        return math.pi * self.r ** 4 / 4

    def local(self, theta, phi):
        if abs(theta) < 1e-9:
            return [0.0, 0.0, self.L], _rz(0)
        rr = self.L / theta
        p = [rr * (1 - math.cos(theta)) * math.cos(phi), rr * (1 - math.cos(theta)) * math.sin(phi),
             rr * math.sin(theta)]
        return p, _mm(_mm(_rz(phi), _ry(theta)), _rz(-phi))

    def tendon_angles(self):
        return [2 * math.pi * i / self.n for i in range(self.n)]

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "max_bend":
            return Q(self.max_bend, units.DIMLESS, units.ANGLE)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        return (f"ContinuumSegment({self.L * 1000:g} mm, a {self.r * 2000:g} mm backbone bending at most "
                f"{math.degrees(self.max_bend):.3g} deg (strain {self.strain:g}), {self.n} tendons at {self.d * 1000:g} mm)")

    def daponte_key(self):
        return ("segment", self.L, self.r, self.E, self.strain, self.d, self.n)


class RobotVal:
    def __init__(self, segments):
        self.segments = segments

    def frames(self, bends):
        """[(base point, base rotation)] per segment, then the tip."""
        p, R = [0.0, 0.0, 0.0], _rz(0)
        out = []
        for seg, (th, ph) in zip(self.segments, bends):
            out.append((p, R))
            lp, lR = seg.local(th, ph)
            p = [a + b for a, b in zip(p, _mv(R, lp))]
            R = _mm(R, lR)
        return out, p, R

    def tip(self, bends):
        return self.frames(bends)[1]

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "length":
            return Q(sum(s.L for s in self.segments), L_)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        return f"Continuum({len(self.segments)} segments, {sum(s.L for s in self.segments) * 1000:g} mm)"

    def daponte_key(self):
        return ("continuum", tuple(s.daponte_key() for s in self.segments))


def _bends(a, robot):
    bends = [[x.n for x in b] for b in a["bends"]]
    if len(bends) != len(robot.segments) or any(len(b) != 2 for b in bends):
        raise ContinuumError("CONTINUUM_INVALID", f"bends is one [bend, direction] per segment ({len(robot.segments)})")
    for seg, (th, _) in zip(robot.segments, bends):
        if abs(th) > seg.max_bend + 1e-12:
            raise ContinuumError("CONTINUUM_LIMIT", f"a bend of {math.degrees(th):.3g} deg strains the backbone past "
                                 f"{seg.strain:g}: at most {math.degrees(seg.max_bend):.3g} deg",
                                 help="a thinner backbone or a longer segment bends further")
    return bends


def solve_ik(robot: RobotVal, target):
    """Damped least squares over (bend, direction) per segment, from several starting directions."""
    n = len(robot.segments)
    best = None
    for start in range(6):
        x = [v for seg in robot.segments for v in (0.5 * seg.max_bend, start * math.pi / 3)]
        for _ in range(300):
            bends = [[x[2 * i], x[2 * i + 1]] for i in range(n)]
            p = robot.tip(bends)
            e = [t - c for t, c in zip(target, p)]
            err = math.sqrt(sum(v * v for v in e))
            if err < 1e-7:
                break
            J = []
            for j in range(2 * n):
                xp = list(x)
                xp[j] += 1e-7
                pp = robot.tip([[xp[2 * i], xp[2 * i + 1]] for i in range(n)])
                J.append([(a - b) / 1e-7 for a, b in zip(pp, p)])
            lam = 1e-4
            A = [[sum(J[k][r] * J[k][c] for k in range(2 * n)) + (lam if r == c else 0) for c in range(3)] for r in range(3)]
            det = (A[0][0] * (A[1][1] * A[2][2] - A[1][2] * A[2][1]) - A[0][1] * (A[1][0] * A[2][2] - A[1][2] * A[2][0])
                   + A[0][2] * (A[1][0] * A[2][1] - A[1][1] * A[2][0]))
            if abs(det) < 1e-30:
                break
            y = []
            for c in range(3):
                M = [[e[r] if s == c else A[r][s] for s in range(3)] for r in range(3)]
                y.append((M[0][0] * (M[1][1] * M[2][2] - M[1][2] * M[2][1]) - M[0][1] * (M[1][0] * M[2][2] - M[1][2] * M[2][0])
                          + M[0][2] * (M[1][0] * M[2][1] - M[1][1] * M[2][0])) / det)
            step = [sum(J[j][r] * y[r] for r in range(3)) for j in range(2 * n)]
            big = max(abs(s) for s in step) or 1.0
            step = [s * min(1.0, 0.3 / big) for s in step]
            x = [v + s for v, s in zip(x, step)]
            for i, seg in enumerate(robot.segments):  # bends within the strain limit, folded to positive
                if x[2 * i] < 0:
                    x[2 * i], x[2 * i + 1] = -x[2 * i], x[2 * i + 1] + math.pi
                x[2 * i] = min(x[2 * i], seg.max_bend)
        bends = [[x[2 * i], (x[2 * i + 1] + math.pi) % (2 * math.pi) - math.pi] for i in range(n)]
        err = math.dist(robot.tip(bends), target)
        if best is None or err < best[1]:
            best = (bends, err)
        if err < 1e-6:
            break
    return best


def tensions_for(seg: SegmentVal, M):
    """Tendon tensions (pull only) for a bending moment vector M (x, y) about the segment's base."""
    mag = math.hypot(M[0], M[1])
    psis = seg.tendon_angles()
    t = [0.0] * seg.n
    if mag < 1e-15:
        return t
    # a tendon at angle psi, pulled with T at distance d from the axis, bends toward psi: moment d T (-sin psi, cos psi)
    want = math.atan2(M[1], M[0]) - math.pi / 2  # the tendon direction that makes this moment
    for i in range(seg.n):  # the two tendons either side of `want` share it
        a, b = psis[i], psis[(i + 1) % seg.n]
        span = (b - a) % (2 * math.pi)
        off = (want - a) % (2 * math.pi)
        if off <= span + 1e-12:
            s = math.sin(span)
            ta = mag / seg.d * math.sin(span - off) / s
            tb = mag / seg.d * math.sin(off) / s
            t[i] += ta
            t[(i + 1) % seg.n] += tb
            return t
    return t


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "segment":
        return T.OpaqueType("ContinuumSegment")
    if fn == "robot":
        t = bound["segments"][1]
        if not (isinstance(t, T.ArrayType) and isinstance(t.elem, T.OpaqueType) and t.elem.kind == "ContinuumSegment"):
            ck.diags.error("TYPE_MISMATCH", "segments is a list of cont.segment(...)", bound["segments"][0].span)
            return T.ERROR
        return T.OpaqueType("Continuum")
    if fn == "serpenoid":
        return T.OpaqueType("TestResult")
    arg, t = bound["robot"]
    if not (isinstance(t, T.OpaqueType) and t.kind == "Continuum"):
        ck.diags.error("TYPE_MISMATCH", f"std.continuum: 'robot' must be from cont.robot(...), found {t}", arg.span)
        return T.ERROR
    if "bends" in bound:
        bt = bound["bends"][1]
        if not (isinstance(bt, T.ArrayType) and isinstance(bt.elem, T.ArrayType) and isinstance(bt.elem.elem, T.QType)
                and bt.elem.elem.kind == units.ANGLE):
            ck.diags.error("TYPE_MISMATCH", "bends is one [bend, direction] per segment, e.g. [[60 deg, 0 deg]]",
                           bound["bends"][0].span)
            return T.ERROR
    if "load" in bound:
        lt = bound["load"][1]
        if not (isinstance(lt, T.ArrayType) and isinstance(lt.elem, T.QType) and lt.elem.dim == FORCE):
            ck.diags.error("TYPE_MISMATCH", "load is a force [x, y, z], e.g. [0 N, 0 N, -2 N]", bound["load"][0].span)
            return T.ERROR
    if fn == "tip":
        return T.ArrayType(T.QType(L_))
    if fn == "tendons":
        return T.ArrayType(T.QType(L_))
    if fn == "ik":
        return T.OpaqueType("ContinuumIk")
    return T.OpaqueType("TestResult")


class _Ik:
    def __init__(self, bends, err):
        self.bends, self.err = bends, err

    def daponte_member(self, name):
        from .evaluator import Q

        if name == "bends":
            return [[Q(b, units.DIMLESS, units.ANGLE) for b in pair] for pair in self.bends]
        if name == "reached":
            return self.err < 1e-5
        if name == "error":
            return Q(self.err, L_)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self):
        bs = "; ".join(f"{math.degrees(t):.4g} deg toward {math.degrees(p):.4g} deg" for t, p in self.bends)
        state = "reached" if self.err < 1e-5 else f"not reached ({self.err * 1000:.3g} mm away)"
        return f"ContinuumIk([{bs}], {state})"

    def daponte_key(self):
        return ("cik", tuple(map(tuple, self.bends)))


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "segment":
            vals = [a[k].n for k in ("length", "backbone", "modulus", "strain", "tendons")]
            n = int(a["count"].n) if "count" in a else 3
            if min(vals) <= 0 or n < 3:
                raise ContinuumError("CONTINUUM_INVALID", "sizes, modulus and strain must be positive, and at least three "
                                     "tendons (two cannot bend it every way)")
            return SegmentVal(*vals, n)
        if fn == "robot":
            segs = list(a["segments"])
            if not segs:
                raise ContinuumError("CONTINUUM_INVALID", "a continuum robot has at least one segment")
            return RobotVal(segs)
        if fn == "serpenoid":
            n = int(a["joints"].n)
            amp, ph, f, lim, vmax = a["amplitude"].n, a["phase"].n, a["frequency"].n, a["limit"].n, a["max_speed"].n
            off = a["offset"].n if "offset" in a else 0.0
            if n < 3 or amp <= 0 or f <= 0:
                raise ContinuumError("CONTINUUM_INVALID", "a serpenoid needs at least 3 joints, an amplitude and a "
                                     "frequency")
            reach = amp + abs(off)
            speed = 2 * math.pi * f * amp
            waves = n * ph / (2 * math.pi)
            lines = [f"{'✓' if reach <= lim else '✗'} joints swing to {math.degrees(reach):.3g} deg of "
                     f"{math.degrees(lim):.3g} deg",
                     f"{'✓' if speed <= vmax else '✗'} at up to {math.degrees(speed):.4g} deg/s of "
                     f"{math.degrees(vmax):.4g} deg/s"]
            st = "pass" if reach <= lim and speed <= vmax else "fail"
            note = "" if 1 <= waves <= 2 else " (snakes travel best with one to two waves along the body)"
            return TestVal(st, "\n".join([f"serpenoid gait, {n} joints, {waves:.2g} waves along the body: {st}{note}"]
                                          + ["  " + x for x in lines]))
        robot: RobotVal = a["robot"]
        if fn == "ik":
            target = tuple(c.n for c in a["target"])
            bends, err = solve_ik(robot, target)
            return _Ik(bends, err)
        bends = _bends(a, robot)
        if fn == "tip":
            return [Q(c, L_) for c in robot.tip(bends)]
        if fn == "tendons":
            out = []
            for seg, (th, ph) in zip(robot.segments, bends):
                out += [Q(-seg.d * th * math.cos(ph - psi), L_) for psi in seg.tendon_angles()]
            return out
        # tension_check
        load = tuple(c.n for c in a["load"]) if "load" in a else (0.0, 0.0, 0.0)
        frames, tip, _ = robot.frames(bends)
        worst, lines, ok = 0.0, [], True
        for k, (seg, (th, ph), (p, R)) in enumerate(zip(robot.segments, bends, frames)):
            # the backbone's elastic moment, about the bend's axis (in the segment's base frame), plus the load's
            m_el = seg.E * seg.I * th / seg.L
            axis = (-math.sin(ph), math.cos(ph))  # bending toward phi turns about this axis
            r = [a_ - b for a_, b in zip(tip, p)]
            m_load = [r[1] * load[2] - r[2] * load[1], r[2] * load[0] - r[0] * load[2], r[0] * load[1] - r[1] * load[0]]
            RT = [[R[j][i] for j in range(3)] for i in range(3)]
            ml = _mv(RT, m_load)  # into the segment's frame
            M = (m_el * axis[0] - ml[0], m_el * axis[1] - ml[1])  # what the tendons must supply
            ts = tensions_for(seg, M)
            top = max(ts)
            worst = max(worst, top)
            good = top <= a["max_tension"].n
            ok = ok and good
            lines.append(f"{'✓' if good else '✗'} segment {k + 1}: tendons " + ", ".join(f"{x:.3g}" for x in ts)
                         + f" N (elastic {m_el * 1000:.3g} N·mm, load {math.hypot(ml[0], ml[1]) * 1000:.3g} N·mm)")
        st = "pass" if ok else "fail"
        return TestVal(st, "\n".join([f"tendon tensions, at most {worst:.4g} N of {a['max_tension'].n:g} N: {st} (the "
                                      "commanded shape, held rigidly; tendon friction left out)"]
                                     + ["  " + x for x in lines]))
    except ContinuumError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
