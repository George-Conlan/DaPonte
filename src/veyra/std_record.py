"""std.record: run logs as values (spec 9.10; roadmap item 67).

Inside a `@record` module:

    import std.record as rec;   // "record" is a reserved word, so the import needs a name
    export const bench = rec.load(file: "runs/bench.vlog");    // header read when the program is checked
    export const replayed = rec.trajectory(bench, m.arm);       // needs q_<joint> streams, no gaps
    // bench.model_revision, bench.calibration, bench.duration, bench.report

A joint stream with a recorded missing interval or lost records cannot become a trajectory: a gap is
reported, never bridged. Which streams exist is known before anything runs.
"""

from __future__ import annotations

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "load": (("file", "text_literal", True),),
    "trajectory": (("log", "runlog", True), ("robot", "robot", True)),
}


def _register_members() -> None:
    T.OPAQUE_MEMBERS["RunLogMembers"] = {"model_revision": T.TEXT, "controller_revision": T.TEXT,
                                         "calibration": T.TEXT, "duration": T.QType(units.dim(T=1)), "report": T.TEXT}


_register_members()


def trajectory(log, robot):
    from .std_mechanics import MechError
    from .std_motion import TrajVal

    names = robot.names
    missing = [n for n in names if f"q_{n}" not in log.streams]
    if missing:
        raise MechError("REPLAY_STREAM_MISSING", f"{log.path.name} has no stream for joint(s) "
                        f"{', '.join('q_' + n for n in missing)}")
    streams = [log.streams[f"q_{n}"] for n in names]
    for s in streams:
        if s.missing:
            t0, t1, why = s.missing[0]
            raise MechError("REPLAY_STREAM_MISSING", f"{s.name} is missing from {t0:g} s to {t1:g} s"
                            + (f" ({why})" if why else "") + "; a gap is never bridged")
        if s.lost:
            raise MechError("REPLAY_STREAM_MISSING", f"{s.name} lost {s.lost} record(s) (sequence gaps)")
        if s.unit != "rad":
            raise MechError("REPLAY_INVALID", f"{s.name} is in {s.unit}; joint streams are in rad")
    times = streams[0].times
    if any(s.times != times for s in streams[1:]):
        raise MechError("REPLAY_INVALID", "the joint streams were not sampled at the same times")
    if len(times) < 2:
        raise MechError("REPLAY_INVALID", "a trajectory needs at least two samples")
    qs = [[float(s.values[k]) for s in streams] for k in range(len(times))]
    rel = [t - times[0] for t in times]
    return TrajVal(robot, qs[0], qs[-1], rel[-1], qs, "replay", "recorded", rel)


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .runlog import LogError, read_header
    from .std_replay import resolve

    if fn == "load":
        p = resolve(ck, e, bound["file"][0].value.value)
        if p is None:
            return T.ERROR
        try:
            header = read_header(p)
        except LogError as err:
            ck.diags.error(err.code, str(err), e.span)
            return T.ERROR
        owner = getattr(ck, "std_owner", None)
        if owner is not None:
            ck.file_inputs.setdefault(owner, set()).add(str(p))
        ck.replay_files[id(e)] = p
        return T.RunLogType(frozenset(s["name"] for s in header["streams"]))
    log_t = bound["log"][1]
    robot_t = bound["robot"][1]
    if robot_t.names:  # type: ignore[attr-defined]
        missing = [n for n in robot_t.names if f"q_{n}" not in log_t.streams]  # type: ignore[attr-defined]
        if missing:
            ck.diags.error("REPLAY_STREAM_MISSING", f"the log has no stream for joint(s) "
                           f"{', '.join('q_' + n for n in missing)}", bound["log"][0].span,
                           notes=[f"streams in the log: {', '.join(sorted(log_t.streams))}"])  # type: ignore[attr-defined]
            return T.ERROR
    return T.TrajectoryType(robot_t.base, robot_t.joints)  # type: ignore[attr-defined]


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .runlog import LogError, read
    from .std_mechanics import MechError

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "load":
            return read(ev.ck.replay_files[id(e)])
        return trajectory(a["log"], a["robot"])
    except (LogError, MechError) as err:
        raise _fail(err.code, str(err), e.span) from None
