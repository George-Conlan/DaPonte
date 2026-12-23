"""`daponte teach` and `daponte diff` (spec 11.7, 16.7; roadmap item 80).

teach: a recorded demonstration (a `daponte.run-log/1` file with one joint stream per robot joint, named
`target_<joint>` for retargeted operator targets or `q_<joint>`) becomes a new, reviewable source file:

  1. segment at pauses longer than the dwell threshold;
  2. fit waypoints so that linear interpolation between them stays within a joint-space tolerance of every
     recorded sample, and report the largest and RMS deviation (also as tool distance through the model);
  3. check every waypoint against the robot's joint limits: a failure stops at that waypoint unless draft
     mode is chosen, and a draft says so in its header;
  4. write a new file holding the waypoints as `measured(...)` data that names the recording. An existing
     file is never overwritten.

diff: two run logs of the same task (typically a simulation and a recording) compared joint by joint after
an explicit alignment, with the tolerance that decides pass or fail, missing streams reported as missing,
and the robot/controller revisions required to match unless a labelled cross-revision comparison is asked for.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from . import runlog


class TeachError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None, notes: list | None = None):
        super().__init__(message)
        self.code = code
        self.help = help
        self.notes = notes or []


# ------------------------------------------------------------------ shared


def joint_streams(log: runlog.RunLog, names: list[str]) -> tuple[str, dict]:
    """The demonstration's joint streams: retargeted targets if present, else joint values."""
    for prefix in ("target_", "q_"):
        if all(prefix + n in log.streams for n in names):
            return prefix, {n: log.streams[prefix + n] for n in names}
    have = sorted(log.streams)
    raise TeachError("TEACH_INPUT_INVALID", f"{log.path.name} has no complete set of joint streams for "
                     f"{', '.join(names)}", notes=[f"streams in the log: {', '.join(have) or 'none'}"],
                     help="record target_<joint> (retargeted targets) or q_<joint> for every joint")


def _interp(times: list, values: list, t: float) -> float:
    if t <= times[0]:
        return values[0]
    if t >= times[-1]:
        return values[-1]
    lo, hi = 0, len(times) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if times[mid] <= t:
            lo = mid
        else:
            hi = mid
    f = (t - times[lo]) / (times[hi] - times[lo])
    return values[lo] + f * (values[hi] - values[lo])


def _samples(streams: dict, names: list[str]) -> tuple[list, list]:
    """Common time base (the first joint's) and the joint vector at each time."""
    base = streams[names[0]]
    times = list(base.times)
    qs = [[_interp(streams[n].times, streams[n].values, t) for n in names] for t in times]
    return times, qs


# ------------------------------------------------------------------ teach


@dataclass
class Segment:
    times: list
    waypoints: list  # joint vectors, rad
    max_dev: float  # rad
    rms_dev: float
    max_tool_dev: float  # m


def segments(times: list, qs: list, dwell: float, still_speed: float = math.radians(1.0)) -> list:
    """Index ranges of the moving parts between pauses of at least `dwell` seconds."""
    n = len(times)
    still = [False] * n
    for i in range(1, n):
        dt = times[i] - times[i - 1]
        if dt > 0 and max(abs(a - b) for a, b in zip(qs[i], qs[i - 1])) / dt < still_speed:
            still[i - 1] = still[i] = True  # both ends of a still step
    pauses = []
    i = 0
    while i < n:
        if still[i]:
            j = i
            while j + 1 < n and still[j + 1]:
                j += 1
            if times[j] - times[i] >= dwell:
                pauses.append((i, j))
            i = j + 1
        else:
            i += 1
    out, start = [], 0
    for a, b in pauses:
        if a > start:
            out.append((start, a))
        start = b
    if start < n - 1:
        out.append((start, n - 1))
    return out or [(0, n - 1)]


def fit(times: list, qs: list, tol: float) -> list[int]:
    """Indices of waypoints such that linear interpolation (in time) stays within tol of every sample."""
    keep = {0, len(times) - 1}
    stack = [(0, len(times) - 1)]
    while stack:
        a, b = stack.pop()
        worst, at = 0.0, None
        for i in range(a + 1, b):
            f = (times[i] - times[a]) / (times[b] - times[a]) if times[b] > times[a] else 0.0
            d = max(abs(qs[a][k] + f * (qs[b][k] - qs[a][k]) - qs[i][k]) for k in range(len(qs[i])))
            if d > worst:
                worst, at = d, i
        if at is not None and worst > tol:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return sorted(keep)


def deviation(times: list, qs: list, idx: list[int], robot) -> tuple[float, float, float]:
    from .std_mechanics import fk_float

    devs, tool = [], 0.0
    for s in range(len(idx) - 1):
        a, b = idx[s], idx[s + 1]
        for i in range(a, b + 1):
            f = (times[i] - times[a]) / (times[b] - times[a]) if times[b] > times[a] else 0.0
            q_fit = [qs[a][k] + f * (qs[b][k] - qs[a][k]) for k in range(len(qs[i]))]
            devs.append(max(abs(x - y) for x, y in zip(q_fit, qs[i])))
            tool = max(tool, math.dist(fk_float(robot, q_fit), fk_float(robot, qs[i])))
    rms = math.sqrt(sum(d * d for d in devs) / len(devs)) if devs else 0.0
    return (max(devs) if devs else 0.0), rms, tool


def teach(log_path: Path, robot, robot_name: str, robot_rev: str, into: Path, tol: float, dwell: float,
          draft: bool = False, cross_revision: bool = False) -> tuple[str, list]:
    """Generated source text and the check failures (empty when every check passed)."""
    if into.exists():
        raise TeachError("TEACH_OUTPUT_EXISTS", f"{into} already exists; teach writes new files only",
                         help="choose a new --into path (the existing file is yours and stays unchanged)")
    try:
        log = runlog.read(log_path)
    except runlog.LogError as err:
        raise TeachError(err.code, str(err)) from None
    rec_rev = log.revisions.get("model")
    if rec_rev not in (None, robot_rev) and not cross_revision:
        raise TeachError("MODEL_REVISION_MISMATCH", f"the demonstration was recorded with model revision {rec_rev}, "
                         f"but {robot_name} is now revision {robot_rev}",
                         help="record it again on this revision, or pass --cross-revision to fit it anyway (labelled)")
    names = robot.names
    prefix, streams = joint_streams(log, names)
    times, qs = _samples(streams, names)
    if len(times) < 2:
        raise TeachError("TEACH_INPUT_INVALID", f"{log_path.name} has fewer than two samples")
    segs = []
    for a, b in segments(times, qs, dwell):
        t, q = times[a:b + 1], qs[a:b + 1]
        idx = fit(t, q, tol)
        mx, rms, tool = deviation(t, q, idx, robot)
        segs.append(Segment([t[i] for i in idx], [q[i] for i in idx], mx, rms, tool))
    failures = []
    for si, s in enumerate(segs, 1):
        for wi, w in enumerate(s.waypoints, 1):
            for j, v in zip(robot.movable, w):
                if not (j.lower.n - 1e-9 <= v <= j.upper.n + 1e-9):
                    failures.append(f"segment {si} waypoint {wi} (t = {s.times[wi - 1]:.3f} s): {j.name} "
                                    f"{math.degrees(v):.4g} deg is outside {math.degrees(j.lower.n):g}.."
                                    f"{math.degrees(j.upper.n):g} deg")
    if failures and not draft:
        return "", failures
    return _source(into.stem, log, log_path, prefix, robot_name, robot_rev, rec_rev, tol, dwell, segs, failures,
                   cross_revision and rec_rev not in (None, robot_rev), names, into.parent), failures


def _source(module: str, log, log_path: Path, prefix: str, robot_name: str, robot_rev: str, rec_rev, tol: float,
            dwell: float, segs: list, failures: list, cross: bool, names: list, module_dir: Path = Path(".")) -> str:
    mod = "".join(c if c.isalnum() or c == "_" else "_" for c in module)
    if not (mod[:1].isalpha() or mod[:1] == "_"):
        mod = "taught_" + mod
    import os

    try:  # the recording as seen from the generated file, so the pair can move together
        src = Path(os.path.relpath(log_path.resolve(), Path(module_dir).resolve())).as_posix()
    except ValueError:  # another drive
        src = log_path.as_posix()

    def deg(v: float) -> str:
        d = math.degrees(v)
        return f"{0.0 if abs(d) < 5e-5 else d:.4f} deg"

    def small(v: float) -> str:
        return "0" if abs(v) < 1e-9 else f"{v:.3g}"
    lines = []
    if failures:
        lines += ["// DRAFT: generated with failed checks (daponte teach --draft). Do not run this on hardware",
                  "// until every waypoint below passes:"] + [f"//   {f}" for f in failures]
    lines += [f"// Generated by daponte teach from {src} (run {log.header.get('run_id', '?')}, streams {prefix}<joint>)",
              f"// Robot: {robot_name} rev {robot_rev}"
              + (f"; CROSS-REVISION: recorded with rev {rec_rev}" if cross else ""),
              f"// Fit: joint space, tolerance {math.degrees(tol):g} deg; pauses over {dwell:g} s split segments"]
    for i, s in enumerate(segs, 1):
        lines.append(f"//   segment {i}: {len(s.waypoints)} waypoints, max deviation {small(math.degrees(s.max_dev))} deg, "
                     f"RMS {small(math.degrees(s.rms_dev))} deg (tool within {small(s.max_tool_dev * 1000)} mm)")
    lines.append("// Checks: joint limits " + ("FAILED (see above)" if failures else "pass") +
                 "; speed, keep-out and collision checks belong to the path you build from these waypoints")
    lines += ["// Use: motion.joint_waypoints(robot: <the robot>, waypoints: "
              f"{mod}.segment_1, times: {mod}.segment_1_times)", f"@motion module {mod} {{"]
    for i, s in enumerate(segs, 1):
        rows = ",\n        ".join("[" + ", ".join(deg(v) for v in w) + "]" for w in s.waypoints)
        lines.append(f"    /// Segment {i} of the demonstration: [{', '.join(names)}] at each waypoint.")
        lines.append(f"    export const segment_{i} = measured([\n        {rows}\n    ], source: \"{src} segment {i}\");")
        t0 = s.times[0]
        lines.append(f"    export const segment_{i}_times = ["
                     + ", ".join(f"{t - t0:.4f} s" for t in s.times) + "];")
    lines.append("}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ diff


@dataclass
class JointDiff:
    joint: str
    status: str  # "ok" | "exceeds" | "missing in model" | "missing in recording" | "gap"
    max_abs: float = 0.0
    rms: float = 0.0
    lag: float = 0.0
    note: str = ""


def lag_of(ta: list, va: list, tb: list, vb: list, window: float = 0.2, step: float = 0.001) -> float:
    """Shift of b against a (s) that best matches them (least squares over a grid): a cross-correlation estimate."""
    best, at = math.inf, 0.0
    k = -int(window / step)
    while k <= int(window / step):
        shift = k * step
        err, n = 0.0, 0
        for t, v in zip(ta, va):
            ts = t + shift
            if tb[0] <= ts <= tb[-1]:
                err += (v - _interp(tb, vb, ts)) ** 2
                n += 1
        if n > 0 and err / n < best - 1e-15:
            best, at = err / n, shift
        k += 1
    return at


def diff(model: runlog.RunLog, rec: runlog.RunLog, tol: float, cross_revision: bool = False) -> tuple[list, list]:
    """Per-joint comparison and the header lines. Raises MODEL_REVISION_MISMATCH unless cross_revision."""
    head = []
    for key, what in (("model", "robot model"), ("controller", "controller")):
        a, b = model.revisions.get(key), rec.revisions.get(key)
        if a is not None and b is not None and a != b:
            if not cross_revision:
                raise TeachError("MODEL_REVISION_MISMATCH", f"the two traces come from different {what} revisions "
                                 f"({a} vs {b}), so their difference would mix two designs",
                                 help="compare traces of the same revision, or pass --cross-revision (labelled)")
            head.append(f"CROSS-REVISION COMPARISON: {what} {a} vs {b}")
    r = model.revisions
    head.append(f"model rev {r.get('model', '?')} · controller {r.get('controller', '?')} · calibration "
                f"{rec.revisions.get('calibration', r.get('calibration', '?'))}")
    head.append("alignment: first sample of each log (t = 0); lag is estimated per joint by least-squares shift")
    joints = sorted({n[2:] for log in (model, rec) for n in log.streams if n.startswith("q_")})
    out = []
    for j in joints:
        a, b = model.streams.get("q_" + j), rec.streams.get("q_" + j)
        if a is None or not a.times:
            out.append(JointDiff(j, "missing in model"))
            continue
        if b is None or not b.times:
            out.append(JointDiff(j, "missing in recording"))
            continue
        ta = [t - a.times[0] for t in a.times]
        tb = [t - b.times[0] for t in b.times]
        d = [abs(v - _interp(tb, b.values, t)) for t, v in zip(ta, a.values) if t <= tb[-1]]
        mx = max(d) if d else 0.0
        rms = math.sqrt(sum(x * x for x in d) / len(d)) if d else 0.0
        jd = JointDiff(j, "ok" if mx <= tol else "exceeds", mx, rms, lag_of(ta, a.values, tb, b.values))
        gaps = b.missing + a.missing
        if gaps:
            jd.status = "gap"
            jd.note = "; ".join(f"no data {g[0]:g}..{g[1]:g} s ({g[2]})" for g in gaps)
        out.append(jd)
    return out, head


def render_diff(rows: list, head: list, tol: float) -> str:
    lines = list(head) + ["", f"{'joint':<12} {'max |Δposition|':>16} {'RMS Δ':>9} {'lag':>9}   status"]
    for r in rows:
        if r.status.startswith("missing"):
            lines.append(f"{r.joint:<12} {'-':>16} {'-':>9} {'-':>9}   ✗ {r.status} (not a zero difference)")
            continue
        mark = {"ok": "✓", "exceeds": f"✗ exceeds tolerance {math.degrees(tol):g}°", "gap": "✗ " + r.note}[r.status]
        lines.append(f"{r.joint:<12} {math.degrees(r.max_abs):>15.3g}° {math.degrees(r.rms):>8.3g}° "
                     f"{r.lag * 1000:>6.3g} ms   {mark}")
    lines += ["", "hypotheses: not computed in this version (they need model parameter sensitivities); "
              "diff never changes model parameters"]
    return "\n".join(lines) + "\n"
